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
