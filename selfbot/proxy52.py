#!/usr/bin/env python3
"""MTProto proxy extraction + checking (Edit 52).

Stdlib only, plus ``pyaes`` when available (it ships as a Telethon
dependency, so it is present in the Railway image).  Without pyaes the
module still imports and works at a reduced check level -- see
``CHECK_LEVEL``.

Extraction
----------
``extract_proxies(text, entities=None)`` finds proxy links in three
places/forms:

* visible links in the text: ``https://t.me/proxy?server=X&port=Y&secret=Z``,
  ``tg://proxy?...``, bare ``t.me/proxy?...`` (also ``http://``,
  ``www.``, ``telegram.me``);
* hidden links: message entities (Bot API dicts
  ``{'type': 'text_link', 'url': ...}`` or Telethon-like objects with a
  ``.url`` attribute, e.g. ``MessageEntityTextUrl``) whose URL is a
  proxy link -- this is how proxy channels post, with the link hidden
  under the word «پروکسی».

Results are dicts ``{'server', 'port', 'secret', 'url'}`` (port is an
int, server/secret lower-cased, ``url`` the normalized
``https://t.me/proxy?...`` link), de-duplicated by
``(server, port, secret)`` with order preserved (text matches and
entities are merged by their position in the message when the entity
carries an offset).

Secret forms accepted: plain hex, ``dd`` + hex (padded), ``ee`` + hex
(fake-TLS), where an ``ee`` secret may carry a domain suffix after the
hex key, either hex-encoded (the usual t.me form) or as a plain domain
(``ee<32 hex>example.com``).  At least 16 hex chars are required after
an optional ``dd``/``ee`` prefix; plain/``dd`` secrets must be even
length hex.

Checking -- exactly what level is implemented
---------------------------------------------
``check_proxy(server, port, secret, timeout=4.0)`` never raises.

* ``ee`` (fake-TLS) secrets: TCP connect, send a minimal TLS
  ClientHello with SNI taken from the secret's domain part (when
  present), alive iff the reply starts with a TLS handshake record
  (``0x16 0x03``).  This does NOT do the fake-TLS HMAC-in-random
  authentication, so a masking front answering instead of the proxy
  also counts as alive -- i.e. it proves host:port speaks TLS like a
  fake-TLS proxy/front, nothing more.  Needs no AES, so it runs even
  without pyaes.
* plain/``dd`` secrets, pyaes available: a real obfuscated2
  handshake (64-byte init, abridged tag ``0xefefefef``, dc_id 2,
  AES-256-CTR with key ``SHA256(init[8:40] + secret_bytes)`` and
  ``iv = init[40:56]`` -- the standard MTProxy key derivation; a raw
  ``key + secret`` concatenation is 48 bytes and cannot be an AES-256
  key), then an encrypted abridged ``req_pq_multi`` and verification
  of the decrypted reply: ``auth_key_id == 0``, resPQ constructor
  ``0x05162463`` and our nonce echoed back.  Garbage replies, wrong
  secrets and silent servers all return False.
* plain/``dd`` secrets, pyaes missing: TCP-connect-only fallback.

Prefix detection is length-aware, as in real clients: a 32-hex-char
secret is plain even if it happens to start with ``dd``/``ee``; ``dd``
means 34+ hex chars starting ``dd``, ``ee`` means longer than 32 chars
starting ``ee``.

``CHECK_LEVEL`` is a human-readable string describing the level above
for the current environment; ``HAS_PYAES`` is the boolean.
"""

import asyncio
import hashlib
import ipaddress
import os
import re
import struct
import time
from urllib.parse import parse_qs, quote

try:
    import pyaes
except Exception:  # pragma: no cover - depends on environment
    pyaes = None

HAS_PYAES = pyaes is not None
if HAS_PYAES:
    CHECK_LEVEL = (
        "full: ee=fake-TLS ClientHello/ServerHello-record, "
        "plain/dd=obfuscated2 + req_pq_multi + resPQ/nonce verify (pyaes)"
    )
else:
    CHECK_LEVEL = (
        "reduced (pyaes missing): ee=fake-TLS ClientHello/ServerHello-record, "
        "plain/dd=TCP-connect-only"
    )

__all__ = [
    "HAS_PYAES",
    "CHECK_LEVEL",
    "EMPTY_MESSAGE",
    "extract_proxies",
    "check_proxy",
    "check_proxies",
    "render_proxy_message",
]

EMPTY_MESSAGE = "پروکسی سالمی پیدا نشد"

# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

_LINK_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])"
    r"(?:(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/proxy|tg://proxy)"
    r"\?[^\s<>\"'\)\]\}|\\]+",
    re.IGNORECASE,
)
_HEX_RE = re.compile(r"^[0-9a-f]+$")
_HOST_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)


def _valid_hostname(host):
    return (
        bool(host)
        and len(host) <= 253
        and _HOST_RE.match(host) is not None
    )


def _normalize_server(raw):
    """Return the normalized server string, or None if invalid."""
    if not isinstance(raw, str):
        return None
    server = raw.strip().lower().rstrip(".")
    if not server or len(server) > 253:
        return None
    if server.startswith("[") and server.endswith("]"):
        server = server[1:-1]
    if ":" in server:  # IPv6 literal
        try:
            return str(ipaddress.IPv6Address(server))
        except ValueError:
            return None
    if not _valid_hostname(server):
        return None
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", server):
        try:
            ipaddress.IPv4Address(server)
        except ValueError:
            return None
    return server


def _ee_parts(secret):
    """Split an ee secret into (key_hex, domain_or_None).

    The standard form is ``ee`` + 32 hex chars (16-byte key) + domain,
    the domain either hex-encoded or plain.  Shorter keys (>= 16 hex
    chars) with a plain domain suffix are also recognised.
    Returns (None, None) when the secret is not a plausible ee secret.
    """
    s = secret
    if not s.startswith("ee") or len(s) <= 32:
        return None, None
    rest = s[2:]
    # Standard: 32 hex chars of key, then an optional domain suffix.
    if len(rest) >= 32 and _HEX_RE.match(rest[:32]):
        suffix = rest[32:]
        if not suffix:
            return rest[:32], None
        if len(suffix) % 2 == 0 and _HEX_RE.match(suffix):
            try:
                domain = bytes.fromhex(suffix).decode("ascii").lower()
            except (ValueError, UnicodeDecodeError):
                domain = None
            if domain and _valid_hostname(domain):
                return rest[:32], domain
            # All-hex suffix that is not a domain: it is just more hex
            # key material; the whole secret is hex (handled by caller).
            return None, None
        if _valid_hostname(suffix):
            return rest[:32], suffix
        return None, None
    # Non-standard shorter key + plain domain suffix.  Prefer the
    # longest even hex key that leaves a dotted hostname behind.
    for split in range(len(rest) - 1, 15, -1):
        if split % 2:
            continue
        key, suffix = rest[:split], rest[split:]
        if (
            _HEX_RE.match(key)
            and "." in suffix
            and _valid_hostname(suffix)
        ):
            return key, suffix
    return None, None


def _normalize_secret(raw):
    """Return the normalized (lower-cased) secret, or None if invalid."""
    if not isinstance(raw, str):
        return None
    secret = raw.strip().lower()
    if not secret or len(secret) > 512 or any(c.isspace() for c in secret):
        return None
    if _HEX_RE.match(secret):
        # Plain, dd+hex, or ee+hex(+hex-encoded domain): all hex.
        # Require >= 16 hex chars after an optional dd/ee prefix and
        # an even total length (whole bytes).
        body = secret[2:] if secret[:2] in ("dd", "ee") else secret
        if len(secret) % 2 == 0 and len(body) >= 16:
            return secret
        return None
    if secret.startswith("ee"):
        key, domain = _ee_parts(secret)
        if key is not None and domain is not None and len(key) >= 16:
            return secret
    return None


def _normalized_url(server, port, secret):
    return (
        "https://t.me/proxy?server=%s&port=%d&secret=%s"
        % (quote(server, safe=""), port, quote(secret, safe=""))
    )


def _parse_candidate(candidate):
    """Parse one proxy-link candidate string into a proxy dict/None."""
    if not isinstance(candidate, str):
        return None
    candidate = candidate.strip().rstrip(".,;:!?")
    if "?" not in candidate:
        return None
    query = candidate.split("?", 1)[1].split("#", 1)[0]
    query = query.replace("&amp;", "&").replace(";", "&")
    try:
        params = parse_qs(query, keep_blank_values=True)
    except ValueError:
        return None
    flat = {}
    for key, values in params.items():
        if values:
            flat.setdefault(key.lower(), values[0])
    server = _normalize_server(flat.get("server", ""))
    secret = _normalize_secret(flat.get("secret", ""))
    port_raw = str(flat.get("port", "")).strip()
    if server is None or secret is None or not port_raw.isdigit():
        return None
    port = int(port_raw)
    if not 1 <= port <= 65535:
        return None
    return {
        "server": server,
        "port": port,
        "secret": secret,
        "url": _normalized_url(server, port, secret),
    }


def _entity_url(entity):
    """URL carried by an entity (dict or Telethon-like object), or None.

    Bot API text_link dicts and Telethon MessageEntityTextUrl objects
    are the real carriers; any entity that does carry a ``url`` is
    accepted here and the URL itself must still parse as a proxy link,
    so stray entities cannot produce false proxies.
    """
    if isinstance(entity, dict):
        url = entity.get("url")
    else:
        url = getattr(entity, "url", None)
    return url if isinstance(url, str) and url else None


def _entity_offset(entity):
    if isinstance(entity, dict):
        offset = entity.get("offset")
    else:
        offset = getattr(entity, "offset", None)
    return offset if isinstance(offset, int) and offset >= 0 else None


def extract_proxies(text, entities=None):
    """Extract MTProto proxies from message text + entities.

    Returns a list of ``{'server', 'port', 'secret', 'url'}`` dicts,
    de-duplicated by (server, port, secret), order preserved.
    """
    if not isinstance(text, str):
        text = ""
    found = []  # (position, sequence, proxy dict)
    seq = 0
    for match in _LINK_RE.finditer(text):
        proxy = _parse_candidate(match.group(0))
        if proxy is not None:
            found.append((match.start(), seq, proxy))
            seq += 1
    for entity in entities or []:
        url = _entity_url(entity)
        if not url:
            continue
        match = _LINK_RE.search(url)
        proxy = _parse_candidate(match.group(0)) if match else None
        if proxy is None:
            continue
        offset = _entity_offset(entity)
        position = offset if offset is not None else len(text) + seq
        found.append((position, seq, proxy))
        seq += 1
    found.sort(key=lambda item: (item[0], item[1]))
    seen = set()
    result = []
    for _pos, _seq, proxy in found:
        key = (proxy["server"], proxy["port"], proxy["secret"])
        if key in seen:
            continue
        seen.add(key)
        result.append(proxy)
    return result


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------


def _secret_kind(secret):
    """'plain' | 'dd' | 'ee' -- length-aware, as in real clients."""
    if len(secret) > 32 and secret.startswith("dd"):
        return "dd"
    if len(secret) > 32 and secret.startswith("ee"):
        return "ee"
    return "plain"


def _ee_domain(secret):
    _key, domain = _ee_parts(secret)
    return domain


def _secret_bytes(secret):
    """Raw secret bytes for the obfuscated2 key derivation, or None."""
    kind = _secret_kind(secret)
    hexpart = secret[2:] if kind == "dd" else secret
    try:
        return bytes.fromhex(hexpart)
    except ValueError:
        return None


def _ctr_cipher(key_material, secret_bytes, iv):
    """AES-256-CTR cipher for obfuscated2 (key = SHA256(material+secret))."""
    key = hashlib.sha256(key_material + secret_bytes).digest()
    counter = pyaes.Counter(initial_value=int.from_bytes(iv, "big"))
    return pyaes.AESModeOfOperationCTR(key, counter=counter)


_RESERVED_FIRST4 = {
    b"HEAD", b"POST", b"GET ", b"OPTI",
    b"\xee\xee\xee\xee", b"\xdd\xdd\xdd\xdd", b"\xef\xef\xef\xef",
}


def _make_init(secret_bytes, dc_id=2):
    """Build the obfuscated2 init.

    Returns (wire_init, encryptor, decryptor).  The encryptor has
    already consumed the 64 init bytes of keystream, so payload
    encryption continues the stream exactly as the proxy expects.
    """
    while True:
        init = bytearray(os.urandom(64))
        if init[0] == 0xEF or bytes(init[:4]) in _RESERVED_FIRST4:
            continue
        break
    init[56:60] = b"\xef\xef\xef\xef"  # abridged transport tag
    init[60:62] = struct.pack("<h", dc_id)
    encryptor = _ctr_cipher(bytes(init[8:40]), secret_bytes, bytes(init[40:56]))
    encrypted = encryptor.encrypt(bytes(init))
    wire = bytes(init[:56]) + encrypted[56:64]
    rev = bytes(init)[::-1]
    decryptor = _ctr_cipher(rev[8:40], secret_bytes, rev[40:56])
    return wire, encryptor, decryptor


def _build_req_pq(nonce):
    """Abridged-framed unencrypted req_pq_multi MTProto message."""
    body = struct.pack("<I", 0xBE7E8EF1) + nonce  # req_pq_multi + nonce
    message_id = int(time.time()) << 32
    payload = struct.pack("<qqi", 0, message_id, len(body)) + body
    # Abridged length prefix: payload length / 4 in one byte (< 0x7f).
    assert len(payload) % 4 == 0 and len(payload) // 4 < 0x7F
    return bytes([len(payload) // 4]) + payload


def _res_pq_ok(plain, nonce):
    """Decide from decrypted reply bytes: True/False/None(need more)."""
    if not plain:
        return None
    first = plain[0]
    if first == 0x7F:
        if len(plain) < 4:
            return None
        payload_len = int.from_bytes(plain[1:4], "little") * 4
        header = 4
    else:
        payload_len = first * 4
        header = 1
    if payload_len < 40 or payload_len > (1 << 20):
        return False
    if len(plain) < header + 40:
        return None
    payload = plain[header:header + 40]
    if payload[0:8] != b"\x00" * 8:  # auth_key_id must be 0
        return False
    constructor = struct.unpack("<I", payload[20:24])[0]
    if constructor != 0x05162463:  # resPQ
        return False
    return payload[24:40] == nonce


def _build_client_hello(sni):
    """Minimal TLS 1.2 ClientHello record, with SNI when given."""
    extensions = b""
    if sni:
        try:
            host = sni.encode("idna")
        except (UnicodeError, ValueError):
            host = sni.encode("ascii", "ignore")
        if host:
            server_name = b"\x00" + struct.pack(">H", len(host)) + host
            name_list = struct.pack(">H", len(server_name)) + server_name
            extensions += b"\x00\x00" + struct.pack(">H", len(name_list)) + name_list
    # supported_groups: x25519, secp256r1, secp384r1
    groups = b"\x00\x1d\x00\x17\x00\x18"
    extensions += b"\x00\x0a" + struct.pack(">H", len(groups) + 2)
    extensions += struct.pack(">H", len(groups)) + groups
    # ec_point_formats: uncompressed
    extensions += b"\x00\x0b\x00\x02\x01\x00"
    # signature_algorithms
    sigalgs = b"\x04\x03\x08\x04\x04\x01\x05\x03\x08\x05\x05\x01\x08\x06\x06\x01"
    extensions += b"\x00\x0d" + struct.pack(">H", len(sigalgs) + 2)
    extensions += struct.pack(">H", len(sigalgs)) + sigalgs
    # ALPN: http/1.1
    alpn = b"\x08http/1.1"
    extensions += b"\x00\x10" + struct.pack(">H", len(alpn) + 2)
    extensions += struct.pack(">H", len(alpn)) + alpn

    ciphers = (
        b"\x13\x01\x13\x02\x13\x03"          # TLS 1.3 suites
        b"\xc0\x2f\xc0\x2b\xcc\xa9"          # ECDHE+AESGCM/CHACHA
        b"\xc0\x30\xc0\x2c\xcc\xa8"
        b"\xc0\x13\xc0\x14\x00\x9c\x00\x9d\x00\x2f\x00\x35"
    )
    body = (
        b"\x03\x03"                          # client_version TLS 1.2
        + os.urandom(32)                     # random
        + b"\x20" + os.urandom(32)           # session id
        + struct.pack(">H", len(ciphers)) + ciphers
        + b"\x01\x00"                        # compression: null
        + struct.pack(">H", len(extensions)) + extensions
    )
    handshake = b"\x01" + len(body).to_bytes(3, "big") + body
    return b"\x16\x03\x01" + struct.pack(">H", len(handshake)) + handshake


async def _read_some(reader, deadline):
    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        return b""
    return await asyncio.wait_for(reader.read(4096), remaining)


async def _check_connected(reader, writer, secret, deadline):
    kind = _secret_kind(secret)
    if kind == "ee":
        writer.write(_build_client_hello(_ee_domain(secret)))
        await writer.drain()
        data = b""
        while len(data) < 2:
            chunk = await _read_some(reader, deadline)
            if not chunk:
                return False
            data += chunk
        return data[:2] == b"\x16\x03"
    if not HAS_PYAES:
        return True  # TCP-connect-only fallback
    secret_bytes = _secret_bytes(secret)
    if not secret_bytes:
        return False
    wire_init, encryptor, decryptor = _make_init(secret_bytes)
    nonce = os.urandom(16)
    packet = _build_req_pq(nonce)
    writer.write(wire_init + encryptor.encrypt(packet))
    await writer.drain()
    plain = b""
    while True:
        verdict = _res_pq_ok(plain, nonce)
        if verdict is not None:
            return verdict
        chunk = await _read_some(reader, deadline)
        if not chunk:
            return False
        plain += decryptor.decrypt(chunk)
        if len(plain) > (1 << 20):
            return False


async def check_proxy(server, port, secret, timeout=4.0):
    """Check one MTProto proxy.  Returns True/False, never raises.

    See the module docstring for exactly what is verified per secret
    kind.  ``timeout`` bounds the whole check (connect + handshake).
    """
    writer = None
    try:
        if isinstance(secret, (bytes, bytearray)):
            secret = bytes(secret).decode("ascii", "ignore")
        secret = str(secret).strip().lower()
        server = str(server).strip()
        port = int(port)
        if not server or not secret or not 1 <= port <= 65535:
            return False
        if _secret_kind(secret) != "ee" and _secret_bytes(secret) is None:
            return False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.05, float(timeout))
        remaining = deadline - loop.time()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(server, port), remaining
        )
        return bool(await _check_connected(reader, writer, secret, deadline))
    except Exception:
        return False
    finally:
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), 1.0)
            except Exception:
                pass


async def check_proxies(proxies, limit=36, timeout=4.0, concurrency=10):
    """Check all given proxies; return the working ones (max ``limit``).

    Input order is preserved among the working proxies.  Every given
    proxy is checked (the caller caps the input); ``concurrency``
    bounds how many checks run at once.
    """
    proxies = list(proxies or [])
    semaphore = asyncio.Semaphore(max(1, int(concurrency)))

    async def _one(proxy):
        if not isinstance(proxy, dict):
            return False
        async with semaphore:
            return await check_proxy(
                proxy.get("server", ""),
                proxy.get("port", 0),
                proxy.get("secret", ""),
                timeout=timeout,
            )

    results = await asyncio.gather(
        *(_one(proxy) for proxy in proxies), return_exceptions=True
    )
    working = [
        proxy
        for proxy, ok in zip(proxies, results)
        if ok is True
    ]
    if limit is not None:
        working = working[:max(0, int(limit))]
    return working


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_proxy_message(working):
    """Render working proxies as the «پروکسی های جدید و سالم:» message.

    Header with the honest count, one blank line, then rows of
    6 «پروکسی» HTML links separated by « | », at most 6 rows
    (36 proxies, Edit 53 — Ali asked 9 -> 36, scanning older
    posts too).  Zero working proxies renders ``EMPTY_MESSAGE``.
    """
    links = []
    for proxy in working or []:
        if not isinstance(proxy, dict):
            continue
        url = proxy.get("url")
        if not url and proxy.get("server") and proxy.get("port") \
                and proxy.get("secret"):
            url = _normalized_url(
                str(proxy["server"]), int(proxy["port"]), str(proxy["secret"])
            )
        if not url:
            continue
        href = str(url).replace('"', "%22").replace("<", "%3C").replace(">", "%3E")
        links.append('<a href="%s">پروکسی</a>' % href)
        if len(links) >= 36:
            break
    if not links:
        return EMPTY_MESSAGE
    rows = [
        " | ".join(links[i:i + 6])
        for i in range(0, len(links), 6)
    ]
    return ("پروکسی های جدید و سالم (%d):\n\n" % len(links)
            + "\n".join(rows))
