"""Pure helpers for the self attacker (سلف اتکر) — no Telethon import,
so tests/test_selfbot.py can import this without a Telegram connection.
"""

import re

# Country codes offered in the mini app phone step.
COUNTRY_CODES = ["+98", "+1", "+44", "+90", "+49", "+971", "+7", "+33", "+39"]


def normalize_phone(raw, prefix="+98"):
    """Normalize a phone number to E.164.

    Rules (same as the mini app + PHP side):
    - strip spaces, dashes, parentheses;
    - "+98912..." stays as-is;
    - "0912..." -> strip the leading 0, prepend the prefix;
    - "912..." -> prepend the prefix;
    - "+98" + "912..." (prefix typed twice) is not possible here —
      the caller passes the raw number only.
    Returns the E.164 number, or "" when it is not a plausible phone.
    """
    if raw is None:
        return ""
    n = re.sub(r"[\s\-()]", "", str(raw))
    if not n:
        return ""
    if n.startswith("+"):
        digits = n[1:]
    elif n.startswith("0"):
        digits = prefix.lstrip("+") + n[1:]
    elif n.startswith(prefix.lstrip("+")):
        digits = n
    else:
        digits = prefix.lstrip("+") + n
    if not digits.isdigit() or not (7 <= len(digits) <= 15):
        return ""
    return "+" + digits


def parse_install_command(text):
    """Parse a Saved Messages install command.

    "نصب اتکرها" -> (True, None)   : all attackers
    "نصب اتکر 2"  -> (True, 2)     : main + 2 more
    "نصب اتکرها 3" -> (True, 3)    : main + 3 more
    anything else -> (False, None)
    The count is the number of RELAY attackers besides the main one.
    """
    if text is None:
        return (False, None)
    t = str(text).strip()
    m = re.match(r"^نصب اتکر(ها)?(?:\s+(\d+))?$", t)
    if not m:
        return (False, None)
    n = m.group(2)
    return (True, int(n) if n is not None else None)


def is_panel_command(text):
    """Exact 'پنل' (no dot — پنل with a dot is the attacker's own)."""
    return isinstance(text, str) and text.strip() == "پنل"


def is_ping_command(text):
    return isinstance(text, str) and text.strip() == "پینگ"


def is_guide_command(text):
    """Exact 'راهنما' — shows the same command list as پنل."""
    return isinstance(text, str) and text.strip() == "راهنما"


def parse_clock_command(text):
    """'ساعت روشن' -> (True, True); 'ساعت خاموش' -> (True, False)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "ساعت روشن":
        return (True, True)
    if t == "ساعت خاموش":
        return (True, False)
    return (False, None)


def parse_recent_command(text):
    """'ریسنت روشن' -> (True, True); 'ریسنت خاموش' -> (True, False)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "ریسنت روشن":
        return (True, True)
    if t == "ریسنت خاموش":
        return (True, False)
    return (False, None)


_LINK_RE = re.compile(
    r"(?:https?://)?t\.me/(?:c/(\d+)|([\w]+))/(\d+)(?:\?.*)?$"
)


def parse_message_link(link):
    """Parse a t.me message link into (chat_ref, msg_id).

    t.me/channel/123 -> ("channel", 123)
    t.me/c/1234567890/123 -> (-1001234567890, 123)  (private chat)
    anything else -> None
    """
    if not isinstance(link, str):
        return None
    m = _LINK_RE.match(link.strip())
    if not m:
        return None
    msg_id = int(m.group(3))
    if m.group(1):
        return (int("-100" + m.group(1)), msg_id)
    return (m.group(2), msg_id)


def parse_download_command(text):
    """'دانلود <link>' -> (True, link); anything else -> (False, None)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    # "دانلود" must be its own word — "دانلودم کن" is not the command.
    if t == "دانلود" or not t.startswith("دانلود "):
        return (False, None)
    rest = t[len("دانلود"):].strip()
    if not rest:
        return (False, None)
    return (True, rest)


TEHRAN_OFFSET = 3 * 3600 + 30 * 60  # Iran is UTC+3:30 year-round (no DST).


def tehran_hhmm(ts=None):
    """Tehran time as 'H:MM' (no leading zero on the hour: '6:50')."""
    import datetime

    if ts is None:
        ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    dt = datetime.datetime.fromtimestamp(
        ts, datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
    )
    return "%d:%02d" % (dt.hour, dt.minute)


def tehran_stamp(ts=None):
    """Tehran date+time as 'YYYY-MM-DD HH:MM' for the recent header."""
    import datetime

    if ts is None:
        ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    dt = datetime.datetime.fromtimestamp(
        ts, datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
    )
    return "%04d-%02d-%02d %02d:%02d" % (dt.year, dt.month, dt.day, dt.hour, dt.minute)


def strip_clock_suffix(name):
    """'Rudi 6:50' -> 'Rudi'; a plain name stays as-is."""
    if not isinstance(name, str):
        return ""
    return re.sub(r"\s+\d{1,2}:\d{2}$", "", name.strip())


SPAM_MAX = 1000  # the most messages one self-spam may send.


def parse_spam_command(text):
    """Parse a self-spam command.

    'اسپم 10 سلام'        -> (True, False, 10, 'سلام')
    'اسپم سرعتی 10 سلام'  -> (True, True, 10, 'سلام')
    count must be 1..1000 and a text is required.
    anything else -> (False, False, None, None)
    """
    if not isinstance(text, str):
        return (False, False, None, None)
    t = text.strip()
    m = re.match(r"^اسپم(?:\s+سرعتی)?\s+(\d+)\s+([\s\S]+)$", t)
    if not m:
        return (False, False, None, None)
    fast = "سرعتی" in t[: t.find(m.group(1))]
    n = int(m.group(1))
    body = m.group(2).strip()
    if not body or n < 1 or n > SPAM_MAX:
        return (False, False, None, None)
    return (True, fast, n, body)


def seconds_until_next_minute(ts=None):
    """Seconds from ts until the next whole minute (minute boundaries
    are the same in every timezone, so UTC is fine)."""
    import time

    if ts is None:
        ts = time.time()
    return 60.0 - (ts % 60.0)
