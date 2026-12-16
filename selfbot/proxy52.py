#!/usr/bin/env python3
"""MTProto proxy extraction + checking (Edit 52; Edit 54 scan).

Edit 54 — why Ali still got 9, then 8, instead of 36, and the fix:
(1) extraction never looked at inline URL BUTTONS (main.py promised
«button URLs» in a docstring but passed only text+entities), so
button-only proxy posts were invisible; (2) the scan depth capped
at 300 messages/channel in main.py with batches of 60 checked at
concurrency 10 / timeout 4s, and stopped with whatever that shallow
window yielded.  ``collect_working_proxies`` now pages backward up
to 1000 messages/channel, extracts text+entities+buttons, checks
newest-first in concurrent batches (24-way, 3s), retries failures
once at 8s, and only reports a short count when history is truly
exhausted.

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
    "DEFAULT_CHANNELS",
    "TARGET_COUNT",
    "extract_proxies",
    "extract_proxies_from_message",
    "check_proxy",
    "check_proxies",
    "collect_working_proxies",
    "render_proxy_message",
]

# Edit 54: Ali asked for 36 working proxies (6x6); the two source
# channels are fixed by his spec — ONLY these two, ever.
DEFAULT_CHANNELS = ("iMTProto", "mtpproxyirani")
TARGET_COUNT = 36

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



def _button_urls(buttons):
    """Flatten inline-button rows into their URL strings.

    Accepts nested lists/tuples of: URL strings, Bot-API dicts
    (``{'url': ...}``), Telethon-like objects (``.url``), and
    Telethon ``KeyboardButtonRow``-likes (``.buttons``)."""
    urls = []
    if buttons is None:
        return urls
    if isinstance(buttons, str):
        return [buttons]
    if isinstance(buttons, dict):
        url = buttons.get("url")
        if isinstance(url, str) and url:
            urls.append(url)
        for key in ("inline_keyboard", "rows", "buttons"):
            urls.extend(_button_urls(buttons.get(key)))
        return urls
    url = getattr(buttons, "url", None)
    if isinstance(url, str) and url:
        urls.append(url)
    rows = getattr(buttons, "rows", None)
    if rows:
        urls.extend(_button_urls(list(rows)))
    inner = getattr(buttons, "buttons", None)
    if inner:
        urls.extend(_button_urls(list(inner)))
    if isinstance(buttons, (list, tuple)):
        for item in buttons:
            urls.extend(_button_urls(item))
    return urls


def _msg_attr(msg, *names):
    for name in names:
        if isinstance(msg, dict):
            value = msg.get(name)
        else:
            value = getattr(msg, name, None)
        if value:
            return value
    return None


def extract_proxies_from_message(msg):
    """All proxies in one message (Edit 54): visible text, hidden
    text_link entities AND inline URL buttons.

    Works on Telethon messages (``.text``/``.message``,
    ``.entities``, ``.reply_markup.rows[].buttons[].url``,
    ``.buttons``) and Bot-API dicts (``text``/``caption``,
    ``entities``, ``reply_markup.inline_keyboard``)."""
    if msg is None:
        return []
    text = _msg_attr(msg, "text", "message", "caption", "raw_text") or ""
    entities = _msg_attr(msg, "entities", "caption_entities")
    buttons = []
    markup = _msg_attr(msg, "reply_markup")
    if markup is not None:
        buttons.append(markup)
    msg_buttons = _msg_attr(msg, "buttons")
    if msg_buttons:
        buttons.append(msg_buttons)
    return extract_proxies(text, entities, buttons=buttons)


def _message_ts(msg):
    """Message timestamp (float seconds) or 0 when unknown."""
    date = _msg_attr(msg, "date", "ts", "timestamp")
    if date is None:
        return 0.0
    if isinstance(date, (int, float)):
        return float(date)
    try:
        return float(date.timestamp())
    except Exception:
        return 0.0


def _message_id(msg):
    raw = _msg_attr(msg, "id", "message_id")
    try:
        return int(raw) if raw else 0
    except (TypeError, ValueError):
        return 0


def extract_proxies(text, entities=None, buttons=None):
    """Extract MTProto proxies from text + entities + buttons.

    ``buttons`` (Edit 54) is any nesting of inline-button rows:
    URL strings, Bot-API dicts ``{'text':…, 'url':…}``, or
    Telethon-like button objects with a ``.url`` attribute.  This
    was the Edit 53 hole: main.py's docstring promised «button
    URLs» but nothing ever passed them, so every proxy posted
    ONLY as an inline URL button was invisible to the scan and
    the candidate pool ran dry at 8-9 working proxies.

    Returns a list of ``{'server', 'port', 'secret', 'url'}`` dicts,
    de-duplicated by (server, port, secret), order preserved
    (text/entity matches by position, then buttons in row order).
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
    for url in _button_urls(buttons):
        match = _LINK_RE.search(url)
        proxy = _parse_candidate(match.group(0)) if match else None
        if proxy is None:
            continue
        found.append((len(text) + seq, seq, proxy))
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


async def _check_connected(reader, writer, secret, deadline,
                           server=""):
    kind = _secret_kind(secret)
    if kind == "ee":
        # SNI: the secret's domain; when the secret carries none,
        # fall back to the server hostname itself (fake-TLS fronts
        # commonly require SOME plausible SNI and stay silent
        # without one — a false "dead" in Edit 53).
        sni = _ee_domain(secret)
        if not sni and server and _valid_hostname(str(server).lower()):
            try:
                ipaddress.ip_address(str(server))
            except ValueError:
                sni = str(server).lower()
        writer.write(_build_client_hello(sni))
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
        return bool(await _check_connected(reader, writer, secret,
                                           deadline, server=server))
    except Exception:
        return False
    finally:
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), 1.0)
            except Exception:
                pass


async def _check_batch(proxies, timeout, concurrency, checker=None):
    """Check one batch concurrently; returns a list of bools in
    input order.  ``checker(proxy, timeout)`` (sync or async) is
    injectable for tests; default is the real handshake check.
    Every check is bounded by ``timeout`` (the real checker) or
    by the injected checker's own contract, and at most
    ``concurrency`` run at once, so slow/dead proxies cannot
    stall the scan beyond ceil(n/concurrency) * timeout."""
    semaphore = asyncio.Semaphore(max(1, int(concurrency)))

    async def _one(proxy):
        if not isinstance(proxy, dict):
            return False
        async with semaphore:
            try:
                if checker is not None:
                    result = checker(proxy, timeout)
                    if asyncio.iscoroutine(result):
                        result = await result
                    return bool(result)
                return await check_proxy(
                    proxy.get("server", ""),
                    proxy.get("port", 0),
                    proxy.get("secret", ""),
                    timeout=timeout,
                )
            except Exception:
                return False

    results = await asyncio.gather(
        *(_one(proxy) for proxy in proxies), return_exceptions=True)
    return [result is True for result in results]


async def check_proxies(proxies, limit=36, timeout=3.0, concurrency=24,
                        retry_timeout=None, checker=None):
    """Check all given proxies; return the working ones (max ``limit``).

    Input order is preserved among the working proxies.  Every given
    proxy is checked (the caller caps the input); ``concurrency``
    bounds how many checks run at once.  Edit 54 defaults:
    timeout 3.0s (was 4.0) with concurrency 24 (was 10) — a batch
    of silent proxies now costs ~3s per 24 instead of ~4s per 10.
    When ``retry_timeout`` is set, first-pass failures are
    re-checked once with that longer timeout (slow-but-alive
    proxies on filtered routes) before giving up on them.
    """
    proxies = list(proxies or [])
    verdicts = await _check_batch(proxies, timeout, concurrency,
                                  checker=checker)
    if retry_timeout:
        failed = [proxy for proxy, ok in zip(proxies, verdicts)
                  if not ok]
        if failed:
            retry = await _check_batch(failed, retry_timeout,
                                       concurrency, checker=checker)
            retry_iter = iter(retry)
            verdicts = [ok or next(retry_iter) for ok in verdicts]
    working = [
        proxy
        for proxy, ok in zip(proxies, verdicts)
        if ok
    ]
    if limit is not None:
        working = working[:max(0, int(limit))]
    return working


async def collect_working_proxies(
        fetch_page, channels=DEFAULT_CHANNELS, target=TARGET_COUNT,
        max_messages_per_channel=1000, page_size=100, batch_size=72,
        timeout=3.0, retry_timeout=8.0, concurrency=24,
        checker=None, on_progress=None):
    """Scan channel history backward until ``target`` WORKING
    proxies are collected (Edit 54 — the 36 fix).

    ``fetch_page(channel, offset_id, limit)`` (sync or async)
    returns up to ``limit`` messages NEWEST FIRST, older than
    ``offset_id`` (0 = from the latest).  Integrator wiring with
    Telethon::

        async def fetch_page(channel, offset_id, limit):
            return await client.get_messages(
                channel, limit=limit, offset_id=offset_id)

    The scan interleaves the channels page by page, extracts
    proxies from text + hidden entities + inline URL BUTTONS
    (extract_proxies_from_message), de-duplicates by
    (server, port, secret), and checks candidates newest-first
    in concurrent batches.  It keeps paging deeper (up to
    ``max_messages_per_channel`` per channel) until ``target``
    valid proxies are in hand or both histories are exhausted;
    only then is the count honest-but-short.  First-pass failures
    get ONE retry pass at ``retry_timeout`` before the scan
    admits defeat.  A channel whose fetch raises is marked
    exhausted and the other channel keeps going.

    Returns working proxy dicts NEWEST FIRST, at most ``target``.
    ``on_progress(dict)`` (sync or async) fires after every page
    and batch with {phase, working, checked, candidates,
    fetched: {channel: n}, exhausted: [channel, ...]}.
    """
    target = max(0, int(target))
    if target == 0:
        return []
    page_size = max(1, int(page_size))
    batch_size = max(1, int(batch_size))
    max_per = max(0, int(max_messages_per_channel))
    state = {
        channel: {"offset_id": 0, "fetched": 0,
                  "seen_ids": set(), "exhausted": max_per == 0}
        for channel in channels
    }
    seen_keys = set()
    pending = []        # (ts, order, proxy) unchecked, newest first
    failed = []         # (ts, order, proxy) first-pass failures
    working = []        # (ts, order, proxy)
    order = 0
    checked = 0

    async def progress(phase):
        if on_progress is None:
            return
        info = {
            "phase": phase,
            "working": len(working),
            "checked": checked,
            "candidates": len(seen_keys),
            "fetched": {c: state[c]["fetched"] for c in channels},
            "exhausted": [c for c in channels
                          if state[c]["exhausted"]],
        }
        try:
            result = on_progress(info)
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            pass

    def sort_key(entry):
        return (-entry[0], entry[1])

    while len(working) < target:
        if not pending:
            if all(state[c]["exhausted"] for c in channels):
                break
            # One deeper page from every channel that still has
            # history, merged newest-first.
            fresh = []
            for channel in channels:
                chan = state[channel]
                if chan["exhausted"]:
                    continue
                limit = min(page_size, max_per - chan["fetched"])
                if limit <= 0:
                    chan["exhausted"] = True
                    continue
                try:
                    page = fetch_page(channel, chan["offset_id"],
                                      limit)
                    if asyncio.iscoroutine(page):
                        page = await page
                    page = list(page or [])
                except Exception:
                    chan["exhausted"] = True
                    continue
                new_msgs = []
                for msg in page:
                    mid = _message_id(msg)
                    if mid and mid in chan["seen_ids"]:
                        continue
                    if mid:
                        chan["seen_ids"].add(mid)
                    new_msgs.append(msg)
                chan["fetched"] += len(new_msgs)
                if page:
                    last_id = _message_id(page[-1])
                    if last_id:
                        chan["offset_id"] = last_id
                if len(page) < limit or not new_msgs \
                        or chan["fetched"] >= max_per:
                    chan["exhausted"] = True
                for msg in new_msgs:
                    ts = _message_ts(msg)
                    for proxy in extract_proxies_from_message(msg):
                        key = (proxy["server"], proxy["port"],
                               proxy["secret"])
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        fresh.append((ts, order, proxy))
                        order += 1
            fresh.sort(key=sort_key)
            pending.extend(fresh)
            await progress("page")
            if not pending and all(state[c]["exhausted"]
                                   for c in channels):
                break
            continue
        batch = pending[:batch_size]
        del pending[:batch_size]
        verdicts = await _check_batch(
            [entry[2] for entry in batch], timeout, concurrency,
            checker=checker)
        checked += len(batch)
        for entry, ok in zip(batch, verdicts):
            if ok:
                working.append(entry)
            else:
                failed.append(entry)
        working.sort(key=sort_key)
        await progress("batch")

    if len(working) < target and retry_timeout and failed:
        # Slow-but-alive second chance, newest failures first.
        failed.sort(key=sort_key)
        index = 0
        while len(working) < target and index < len(failed):
            batch = failed[index:index + batch_size]
            index += len(batch)
            verdicts = await _check_batch(
                [entry[2] for entry in batch], retry_timeout,
                concurrency, checker=checker)
            checked += len(batch)
            for entry, ok in zip(batch, verdicts):
                if ok:
                    working.append(entry)
            working.sort(key=sort_key)
            await progress("retry")

    working.sort(key=sort_key)
    await progress("done")
    return [proxy for _ts, _order, proxy in working[:target]]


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
