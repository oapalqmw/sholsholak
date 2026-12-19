"""Pure helpers for the self attacker (سلف اتکر) — no Telethon import,
so tests/test_selfbot.py can import this without a Telegram connection.
"""

import re
import urllib.error
import urllib.request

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
    if n.startswith("00"):  # Edit 69: 00244... intl form
        n = "+" + n[2:]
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
    """'ریسنت روشن' -> (True, ('pv', True));
    'ریسنت گروه روشن' -> (True, ('group', True));
    'ریسنت چنل خاموش' -> (True, ('channel', False)). Edit 53 —
    group/channel recent are separate toggles beside PV recent."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    for base, kind in (("ریسنت گروه", "group"),
                       ("ریسنت چنل", "channel"),
                       ("ریسنت", "pv")):
        if t == base + " روشن":
            return (True, (kind, True))
        if t == base + " خاموش":
            return (True, (kind, False))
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
    """'دانلود <t.me link>' -> (True, link); anything else -> (False, None).

    Edit 36 — strict: the rest must be a VALID t.me message link.
    "دانلود کردی؟" used to parse as a download of "کردی؟" and the
    self answered "لینک درست نیست" in the middle of a chat with a
    friend. A non-link rest is not a command at all now."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    # "دانلود" must be its own word — "دانلودم کن" is not the command.
    if t == "دانلود" or not t.startswith("دانلود "):
        return (False, None)
    rest = t[len("دانلود"):].strip()
    if not rest:
        return (False, None)
    if parse_message_link(rest) is None:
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


_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"


def to_persian_digits(text):
    """'3:11' -> '۳:۱۱' (Edit 46 — the photo panel clock). Only
    ASCII digits are converted; everything else passes through."""
    return "".join(
        _PERSIAN_DIGITS[int(ch)] if ch.isascii() and ch.isdigit() else ch
        for ch in str(text)
    )


# Python weekday(): Monday=0 .. Sunday=6. Persian week starts شنبه.
_TEHRAN_WEEKDAYS_FA = {
    5: "شنبه", 6: "یکشنبه", 0: "دوشنبه", 1: "سه‌شنبه",
    2: "چهارشنبه", 3: "پنجشنبه", 4: "جمعه",
}


def tehran_weekday_fa(ts=None):
    """The Persian weekday name in Tehran time (شنبه … جمعه) —
    Edit 46, drawn under the clock on the photo panel."""
    import datetime

    if ts is None:
        ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    dt = datetime.datetime.fromtimestamp(
        ts, datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
    )
    return _TEHRAN_WEEKDAYS_FA[dt.weekday()]


# Jalali month names (Edit 47 — the photo panel date line).
_JALALI_MONTHS_FA = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)


def gregorian_to_jalali(gy, gm, gd):
    """(jy, jm, jd) for a Gregorian date — the standard arithmetic
    (jalaali) conversion, pure Python: jdatetime is not installed
    on Railway and the panel must not grow a dependency for one
    date line (Edit 47). Exact for the whole range the panel will
    ever see (the 33-year leap cycle approximation only drifts
    centuries out)."""
    g_d_m = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 - 80 + gd + g_d_m[gm - 1])
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def tehran_jalali_fa(ts=None):
    """The Jalali date in Tehran time as '۲۱ آذر' (Persian digits,
    month name, no year — Edit 47, drawn next to the weekday on
    the photo panel: «شنبه، ۲۱ آذر»)."""
    import datetime

    if ts is None:
        ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    dt = datetime.datetime.fromtimestamp(
        ts, datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
    )
    _jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return "%s %s" % (to_persian_digits(jd), _JALALI_MONTHS_FA[jm - 1])


def tehran_weekday_date_fa(ts=None):
    """«شنبه، ۲۱ آذر» — weekday + Jalali date, the photo panel's
    second top-right line (Edit 47)."""
    return "%s، %s" % (tehran_weekday_fa(ts), tehran_jalali_fa(ts))


def strip_clock_suffix(name):
    """'Rudi 6:50' -> 'Rudi'; 'Rudi 𝟔:𝟓𝟎' -> 'Rudi' too (a styled
    clock suffix from the font clock). A plain name stays as-is.
    Edit 41 — strips REPEATED suffixes in a loop ('Rudi 6:50 6:49'
    -> 'Rudi'): a name that already carries two times is cleaned
    in full, not left with one stale time."""
    if not isinstance(name, str):
        return ""
    digits = "".join(CLOCK_FONTS)
    pat = r"\s+[" + re.escape(digits) + r"]{1,2}:[" + re.escape(digits) + r"]{2}$"
    out = name.strip()
    while True:
        new = re.sub(pat, "", out)
        if new == out:
            return new
        out = new


def strip_bio_clock_prefix(about):
    """Edit 37 — '14:30 my bio' -> 'my bio'; styled digits too
    ('𝟏𝟒:𝟑𝟎 my bio'). A bio with no leading time is unchanged.
    The bio clock writes '<time> <original bio>', so stripping the
    leading '<time> ' recovers the original bio.
    Edit 41 — two fixes. (1) A bio that IS only the time ('19:57'
    — exactly what an empty bio becomes while the clock is on) was
    never stripped: the old pattern demanded whitespace AFTER the
    time, so the bare time survived as the 'base' and the next tick
    prepended a second time ('19:58 19:57'). A time at the end of
    the string (no following space) is now stripped too. (2)
    Repeated leading times are stripped in a loop ('19:57 19:56 my
    bio' -> 'my bio'), so a bio that is already doubled is cleaned
    in full instead of keeping one stale time forever."""
    if not isinstance(about, str):
        return ""
    digits = "".join(CLOCK_FONTS)
    pat = r"^[" + re.escape(digits) + r"]{1,2}:[" + re.escape(digits) + r"]{2}(?:\s+|$)"
    out = about.strip()
    while True:
        new = re.sub(pat, "", out, count=1)
        if new == out:
            return new.strip()
        out = new


SPAM_MAX = 1000  # the most messages one self-spam may send.

# Persian/Arabic digits -> ASCII (a panel count reply may be typed
# in Persian digits: "۵۰۰" is 500).
_PANEL_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_panel_spam_count(text):
    """A panel spam-count reply: a bare integer (Persian/Arabic
    digits are fine), or None when the text is not a clean integer.
    The 5..1000 range is checked by the caller (it owns the panel
    note for an out-of-range number)."""
    if not isinstance(text, str):
        return None
    t = text.strip().translate(_PANEL_DIGITS)
    if not re.match(r"^\d+$", t):
        return None
    try:
        return int(t)
    except ValueError:
        return None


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


def seconds_until_next_minute(ts=None, epsilon=0.0):
    """Seconds from ts until the next whole minute (minute boundaries
    are the same in every timezone; Tehran's +3:30 offset is a whole
    number of minutes, so its boundary is the UTC boundary too).
    Edit 48 — `epsilon` is added AFTER the boundary: waking exactly
    on it (or a hair early, which asyncio's monotonic sleep vs the
    wall clock can do) made the tick read the PREVIOUS minute and
    then sleep a whole minute, so the name/bio clock lagged a full
    minute behind. The clock loop passes a small epsilon and
    recomputes the delay from the wall clock every tick, so no
    processing time ever accumulates as drift."""
    import time

    if ts is None:
        ts = time.time()
    return 60.0 - (ts % 60.0) + float(epsilon or 0.0)


# ---- Edit 31: clock fonts (10 digit styles, cycled every minute) ----
# Each entry is the digits 0-9 in one Unicode style. Index 0 is plain.
CLOCK_FONTS = [
    "0123456789",  # plain
    "𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗",  # mathematical bold
    "𝟘𝟙𝟚𝟛𝟜𝟝𝟞𝟟𝟠𝟡",  # double-struck
    "𝟢𝟣𝟤𝟥𝟦𝟧𝟨𝟩𝟪𝟫",  # sans-serif
    "𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵",  # sans-serif bold
    "𝟶𝟷𝟸𝟹𝟺𝟻𝟼𝟽𝟾𝟿",  # monospace
    "０１２３４５６７８９",  # fullwidth
    "⓪①②③④⑤⑥⑦⑧⑨",  # circled
    "⁰¹²³⁴⁵⁶⁷⁸⁹",  # superscript
    "₀₁₂₃₄₅₆₇₈₉",  # subscript
]


def style_clock_digits(hhmm, font_index):
    """Render 'H:MM' in one of the CLOCK_FONTS (':' stays plain)."""
    font = CLOCK_FONTS[int(font_index) % len(CLOCK_FONTS)]
    table = {ord("0123456789"[i]): font[i] for i in range(10)}
    return str(hhmm).translate(table)


def parse_font_clock_command(text):
    """'فونت ساعت روشن' -> (True, True); 'فونت ساعت خاموش' -> (True, False)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "فونت ساعت روشن":
        return (True, True)
    if t == "فونت ساعت خاموش":
        return (True, False)
    return (False, None)


def parse_bio_clock_command(text):
    """Edit 37 — 'ساعت بیو روشن' -> (True, True);
    'ساعت بیو خاموش' -> (True, False). Exact match only."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "ساعت بیو روشن":
        return (True, True)
    if t == "ساعت بیو خاموش":
        return (True, False)
    return (False, None)


def parse_font_bio_clock_command(text):
    """Edit 37 — 'فونت ساعت بیو روشن' -> (True, True);
    'فونت ساعت بیو خاموش' -> (True, False). Exact match only."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "فونت ساعت بیو روشن":
        return (True, True)
    if t == "فونت ساعت بیو خاموش":
        return (True, False)
    return (False, None)


def parse_set_helper_command(text):
    """Edit 38 — "ست هلپر <token>" -> (True, token); the token must
    look like a Telegram bot token (<digits>:<30+ base64url chars>).
    A bare "ست هلپر" or a malformed token -> (False, None): silent
    (strict rule — the token is required, there is nothing to do
    without one)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "ست هلپر":
        return (False, None)
    if not t.startswith("ست هلپر "):
        return (False, None)
    token = t[len("ست هلپر"):].strip()
    if re.match(r"^\d+:[A-Za-z0-9_-]{30,}$", token or ""):
        return (True, token)
    return (False, None)


def parse_delete_helper_command(text):
    """Edit 39 — exact "ست هلپر حذف" -> (True, None); it is the
    second form of command 20 (no new command number). Anything
    after it ("ست هلپر حذف x") or a bare "ست هلپر" stays silent:
    a removal must be deliberate and exact."""
    if not isinstance(text, str):
        return (False, None)
    return (True, None) if text.strip() == "ست هلپر حذف" else (False, None)


def parse_video_link_command(text):
    """Edit 38 — exact "تبدیل به لینک" -> (True, None); anything
    else -> (False, None). Edit 51 — Ali shortened the command
    (was «تبدیل ویدیو به لینک»); the old long form stays as a
    working alias, every display shows the short form."""
    if not isinstance(text, str):
        return (False, None)
    return (True, None) if text.strip() in (
        "تبدیل به لینک", "تبدیل ویدیو به لینک") else (False, None)


def parse_save_command(text):
    """Edit 37 — 'سیو' -> (True, None); 'سیو <id>' -> (True, id).
    The id is a numeric Telegram id (5+ digits, a leading '-' is
    allowed for groups) or a username (with or without @). Anything
    else after سیو (e.g. 'سیو کردی؟') is not the command at all —
    the self stays silent. The id is returned as an int for numeric
    ids, or the bare username (no @) for username form."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "سیو":
        return (True, None)
    if not t.startswith("سیو "):
        return (False, None)
    rest = t[len("سیو"):].strip()
    if not rest or " " in rest:
        return (False, None)
    m = re.match(r"^-?\d{5,}$", rest)
    if m:
        return (True, int(rest))
    m = re.match(r"^@?([\w]{3,32})$", rest)
    if m:
        return (True, m.group(1))
    return (False, None)


def parse_enemy_command(text):
    """'تنظیم دشمن' -> (True, 'set'); 'حذف دشمن' -> (True, 'remove');
    'لیست دشمنان' -> (True, 'list'); 'پاکسازی دشمنان' -> (True, 'clear')."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "تنظیم دشمن":
        return (True, "set")
    if t == "حذف دشمن":
        return (True, "remove")
    if t == "لیست دشمنان":
        return (True, "list")
    if t == "پاکسازی دشمنان":
        return (True, "clear")
    return (False, None)


def parse_manager_command(text):
    """'تنظیم مدیر' -> (True, 'set'); 'حذف مدیر' -> (True, 'remove');
    'لیست مدیران' -> (True, 'list'); 'پاکسازی مدیران' -> (True, 'clear')."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "تنظیم مدیر":
        return (True, "set")
    if t == "حذف مدیر":
        return (True, "remove")
    if t == "لیست مدیران":
        return (True, "list")
    if t == "پاکسازی مدیران":
        return (True, "clear")
    return (False, None)


def parse_downloader_command(text):
    """'دانلودر روشن' -> (True, True); 'دانلودر خاموش' -> (True, False)."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "دانلودر روشن":
        return (True, True)
    if t == "دانلودر خاموش":
        return (True, False)
    return (False, None)


# ---- Edit 50: حذف (delete own messages) + پیوی (PV guard) ----
DELETE_MAX = 1000  # the most own messages one حذف run may delete.


def parse_delete_command(text):
    """'حذف' -> (True, None) — the REPLY form (delete the command +
    the replied message; without a reply it stays silent).
    'حذف <n>' -> (True, n) with n in 1..1000 (Persian/Arabic digits
    fine). 'حذف دشمن' / 'حذف مدیر' / 'حذف سکوت' are NOT this command
    (their own parsers run first in parse_command); anything else
    after حذف ('حذف کردی؟') is not a command at all."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "حذف":
        return (True, None)
    m = re.match(r"^حذف\s+(\d+)$", t.translate(_PANEL_DIGITS))
    if not m:
        return (False, None)
    n = int(m.group(1))
    if n < 1 or n > DELETE_MAX:
        return (False, None)
    return (True, n)


def parse_pv_command(text):
    """The پیوی (PV guard) typed commands, exact match only:
    'قفل پیوی روشن/خاموش' -> (True, ('lock', on));
    'پیوی بلاک روشن/خاموش' -> (True, ('block', on));
    'سکوت' / 'سکوت ۱۰ دقیقه' -> (True, ('mute', seconds|None))
    — mute that user (reply or inside their PV), timed or
    forever (Edit 54; None = دائمی);
    'حذف سکوت' -> (True, ('unmute', None));
    'بن پیوی' / 'بن پیوی ۱ روز' -> (True, ('ban', seconds|None))
    — block that user (timed = auto-unblock, Edit 54);
    'حذف بن پیوی' -> (True, ('unban', None))."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    table = {
        "قفل پیوی روشن": ("lock", True),
        "قفل پیوی خاموش": ("lock", False),
        "پیوی بلاک روشن": ("block", True),
        "پیوی بلاک خاموش": ("block", False),
        "سکوت": ("mute", None),
        "حذف سکوت": ("unmute", None),
        "بن پیوی": ("ban", None),
        "حذف بن پیوی": ("unban", None),
    }
    if t in table:
        return (True, table[t])
    for base, action in (("بن پیوی", "ban"), ("سکوت", "mute")):
        if t.startswith(base + " "):
            rest = t[len(base):].strip()
            if rest in ("دائمی", "همیشگی", "برای همیشه"):
                return (True, (action, None))
            seconds = parse_duration_seconds(rest)
            if seconds is not None:
                return (True, (action, seconds))
            return (False, None)
    return (False, None)


# ---- Edit 52: متفرقه / پروکسی / گروه / چت / بازی / اتو کلیکر ----
# All unnumbered (like سرگرمی/حذف/پیوی), owner-only, exact-match
# strict: a near-miss stays silent.
PRESENCE_COMMANDS = {
    "نمایش آنلاین بودن": "presence_online",
    "نمایش آفلاین بودن": "presence_offline",
    "نمایش درحال تایپ": "presence_typing",
    "نمایش درحال ارسال ویدیو": "presence_video",
    "نمایش درحال بازی": "presence_game",
}

# Edit 53 — دستورات گروه guards: typed base -> action key. Each
# is a PER-GROUP toggle enforced on incoming group messages.
GROUP_GUARD_COMMANDS = {
    "ضد لینک گروه": "guard_link",
    "ضد فوروارد گروه": "guard_forward",
    "قفل مدیا گروه": "guard_media",
    "قفل استیکر گروه": "guard_sticker",
    "خوش آمدگویی گروه": "guard_welcome",
}
GROUP_GUARD_KEYS = tuple(GROUP_GUARD_COMMANDS.values())


def presence_exclusivity(key, on):
    """Edit 53 — the state writes for one presence toggle flip,
    enforcing exclusivity CENTRALLY (typed command, helper panel
    and mini app all go through this): آنلاین vs آفلاین are
    mutually exclusive; تایپ/ارسال ویدیو/بازی one at a time.
    Returns {state_key: bool} including the flipped key itself.
    Ali: «یه گزینه رو که انتخاب میکنی اون یکی خاموش بشه — چطور
    ممکنه همشون روشن باشن؟» (the panel/mini toggles used to flip
    raw state and bypass the typed-command exclusivity)."""
    writes = {key: bool(on)}
    if on:
        if key == "presence_online":
            writes["presence_offline"] = False
        elif key == "presence_offline":
            writes["presence_online"] = False
        elif key in ("presence_typing", "presence_video",
                     "presence_game"):
            for other in ("presence_typing", "presence_video",
                          "presence_game"):
                if other != key:
                    writes[other] = False
    return writes

CHAT_FORMAT_COMMANDS = {
    "پیام بولد": "msg_bold",
    "پیام کپی شونده": "msg_copy",
    "پیام خط خورده": "msg_strike",
    # Edit 53 — ادیت پیام (default ON): on = send then quickly
    # edit into the formatted form; off = delete + resend.
    "ادیت پیام": "msg_edit",
}


def _on_off(t, base):
    """'<base> روشن' -> True, '<base> خاموش' -> False, else None."""
    if t == base + " روشن":
        return True
    if t == base + " خاموش":
        return False
    return None


def parse_misc_command(text):
    """متفرقه typed commands:
    'نمایش آنلاین بودن روشن/خاموش' etc -> (True, ('presence', key, on))
    'نرخ ارز' -> (True, ('currency', None, None))
    'چک لست سین @user' -> (True, ('lastseen', 'user', True));
    'چک لست سین خاموش' -> (True, ('lastseen', None, False))
    'شمارش پیام روشن/خاموش' -> (True, ('counter', None, on))"""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    for base, key in PRESENCE_COMMANDS.items():
        on = _on_off(t, base)
        if on is not None:
            return (True, ("presence", key, on))
    if t == "نرخ ارز":
        return (True, ("currency", None, None))
    if t == "چک لست سین خاموش":
        return (True, ("lastseen", None, False))
    m = re.match(r"^چک لست سین\s+@([\w]{3,32})"
                 r"(?:\s+(سیو مسیج|هلپر بات|هلپر))?$", t)
    if m:
        if m.group(2):
            dest = "saved" if m.group(2) == "سیو مسیج" else "helper"
            return (True, ("lastseen", m.group(1), True, dest))
        return (True, ("lastseen", m.group(1), True))
    on = _on_off(t, "شمارش پیام")
    if on is not None:
        return (True, ("counter", None, on))
    return (False, None)


def parse_proxy_command(text):
    """'پروکسی' exact -> (True, None)."""
    if not isinstance(text, str):
        return (False, None)
    return (True, None) if text.strip() == "پروکسی" else (False, None)


def parse_clicker100_command(text):
    """Edit 100 autoclicker builder commands:
    'شروع' / 'شروع <نام>' (reply) -> ('start', name)
    'کلیکرها' -> ('list', None); 'کلیکر جدید' -> ('new', None)
    'کلیکر توقف <نام>' / 'کلیکر حذف <نام>' / 'کلیکر تست <نام>'
    'کلیکر ویرایش <نام>'"""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "شروع":
        return (True, ("start", ""))
    if t.startswith("شروع "):
        return (True, ("start", t[5:].strip()))
    if t in ("کلیکرها", "لیست کلیکرها"):
        return (True, ("list", None))
    if t == "کلیکر جدید":
        return (True, ("new", None))
    for word, act in (("توقف", "stop"), ("حذف", "delete"),
                      ("تست", "test"), ("ویرایش", "edit"),
                      ("اجرا", "run")):
        if t == "کلیکر " + word:
            return (True, (act, ""))
        if t.startswith("کلیکر " + word + " "):
            return (True, (act, t[len(word) + 7:].strip()))
    return (False, None)


def parse_autoclicker_command(text):
    """'شناسایی جوین اجباری' exact -> (True, None). Used as a reply
    to a bot message / with a bot link in the replied message."""
    if not isinstance(text, str):
        return (False, None)
    return (True, None) if text.strip() == "شناسایی جوین اجباری" \
        else (False, None)


_DURATION_UNITS = {
    "ثانیه": 1, "دقیقه": 60, "ساعت": 3600, "روز": 86400,
    "هفته": 7 * 86400, "ماه": 30 * 86400,
}


_DURATION_WORDS = {"یک": 1, "دو": 2, "سه": 3, "چهار": 4,
                   "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8,
                   "نه": 9, "ده": 10, "نیم": 0}


def parse_duration_seconds(text):
    """'۱۰ دقیقه' / '1 روز' / '۲ ساعت' / 'یک روز' /
    '۱ روز و ۱۲ ساعت' -> seconds (int), else None.
    Persian/Arabic digits fine. Zero/negative -> None.
    'نیم ساعت' = 30 minutes."""
    if not isinstance(text, str):
        return None
    t = text.strip().translate(_PANEL_DIGITS)
    if t == "نیم ساعت":
        return 1800
    total = 0
    parts = [p.strip() for p in re.split(r"\s+و\s+", t) if p.strip()]
    if not parts or len(parts) > 3:
        return None
    for part in parts:
        m = re.match(
            r"^(\d+|یک|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده)"
            r"\s*(ثانیه|دقیقه|ساعت|روز|هفته|ماه)$", part)
        if not m:
            return None
        n = (int(m.group(1)) if m.group(1).isdigit()
             else _DURATION_WORDS[m.group(1)])
        if n <= 0:
            return None
        total += n * _DURATION_UNITS[m.group(2)]
    return total or None


def format_duration_fa(seconds):
    """Seconds -> a human Persian duration with the day
    equivalent spelled out (Edit 54: «۲۴ ساعت = یک روز»):
    86400 -> '1 روز (24 ساعت)'; 172800 -> '2 روز (48 ساعت)';
    5400 -> '1 ساعت و 30 دقیقه'; 45 -> '45 ثانیه';
    None/0 -> 'دائمی' (forever)."""
    try:
        seconds = int(seconds or 0)
    except (TypeError, ValueError):
        seconds = 0
    if seconds <= 0:
        return "دائمی"
    if seconds < 60:
        return "%d ثانیه" % seconds
    units = ((30 * 86400, "ماه"), (7 * 86400, "هفته"),
             (86400, "روز"), (3600, "ساعت"), (60, "دقیقه"),
             (1, "ثانیه"))
    pieces = []
    rest = seconds
    for unit, name in units:
        if rest >= unit:
            pieces.append("%d %s" % (rest // unit, name))
            rest %= unit
        if len(pieces) == 2:
            break
    out = " و ".join(pieces)
    if seconds % 86400 == 0 and seconds >= 86400:
        out += " (%d ساعت)" % (seconds // 3600)
    return out


def parse_edit54_command(text):
    """Edit 54 typed commands (Edit 56: گوگل درایو removed —
    OAuth cannot complete cleanly in the Telegram webview, so
    the typed forms are gone and stay silent):
    'اسپم با اکانت' -> ('spam_method', 'account');
    'اسپم با هلپر' -> ('spam_method', 'helper');
    'دیلیت اکانت' -> ('delete_account', None) — the double
    confirm flow runs in the helper panel / mini app, never
    a bare typed delete."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    table = {
        "اسپم با اکانت": ("spam_method", "account"),
        "اسپم با هلپر": ("spam_method", "helper"),
        "دیلیت اکانت": ("delete_account", None),
    }
    if t in table:
        return (True, table[t])
    return (False, None)


def parse_group_command(text):
    """دستورات گروه typed commands. Returns (True, (action, seconds,
    target_ref)) where target_ref is '@user'/numeric-id string or
    None (= the replied message's sender):
    'بن' / 'بن @user' / 'بن ۱۰ دقیقه' / 'بن @user ۱ روز'
    'حذف بن' (+ optional @user/id)
    'سکوت ۱۰ دقیقه' / 'سکوت @user ۱ ساعت' (bare سکوت stays پیوی)
    'حذف سکوت @user' (bare حذف سکوت stays پیوی)
    'پین' (reply form) / 'حذف پین' / 'آنپین'
    'حذف پیام' (reply form: delete the replied message)"""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    # Edit 53 — group guards (per-group toggles, enforced on
    # incoming group messages): ضد لینک / ضد فوروارد / قفل مدیا /
    # قفل استیکر / خوش آمدگویی, each '<base> روشن/خاموش'.
    for base, action in GROUP_GUARD_COMMANDS.items():
        on = _on_off(t, base)
        if on is not None:
            return (True, (action, on, None))
    # Edit 53 — فیلتر کلمه گروه (per-group word filter).
    if t == "لیست فیلتر کلمه گروه":
        return (True, ("gfilter_list", None, None))
    if t == "پاکسازی فیلتر کلمه گروه":
        return (True, ("gfilter_clear", None, None))
    if t.startswith("حذف فیلتر کلمه گروه "):
        word = t[len("حذف فیلتر کلمه گروه "):].strip()
        return (True, ("gfilter_del", word, None)) if word \
            else (False, None)
    if t.startswith("فیلتر کلمه گروه "):
        word = t[len("فیلتر کلمه گروه "):].strip()
        return (True, ("gfilter_add", word, None)) if word \
            else (False, None)
    if t == "پین":
        return (True, ("pin", None, None))
    if t in ("حذف پین", "آنپین"):
        return (True, ("unpin", None, None))
    if t == "حذف پیام":
        return (True, ("delmsg", None, None))
    for base, action in (("حذف بن", "unban"), ("بن", "ban"),
                         ("حذف سکوت", "unmute"), ("سکوت", "mute")):
        if t == base:
            if action in ("ban", "unban"):
                return (True, (action, None, None))
            continue  # bare سکوت/حذف سکوت = پیوی forms
        if not t.startswith(base + " "):
            continue
        rest = t[len(base):].strip()
        target = None
        m = re.match(r"^(@[\w]{3,32}|-?\d{5,})(?:\s+(.+))?$", rest)
        if m:
            target = m.group(1)
            rest = (m.group(2) or "").strip()
        seconds = None
        if rest and rest not in ("دائمی", "همیشگی", "برای همیشه"):
            seconds = parse_duration_seconds(rest)
            if seconds is None:
                return (False, None)
        if action in ("unban", "unmute") and seconds is not None:
            return (False, None)
        return (True, (action, seconds, target))
    return (False, None)


def parse_chat_command(text):
    """چت typed commands:
    'پیام بولد روشن/خاموش' (also کپی شونده / خط خورده)
      -> (True, ('format', key, on))
    'فیلتر کلمه <word>' -> (True, ('filter_add', word, None))
    'حذف فیلتر کلمه <word>' -> (True, ('filter_del', word, None))
    'لیست فیلتر کلمه' -> (True, ('filter_list', None, None))
    'پاکسازی فیلتر کلمه' -> (True, ('filter_clear', None, None))"""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    for base, key in CHAT_FORMAT_COMMANDS.items():
        on = _on_off(t, base)
        if on is not None:
            return (True, ("format", key, on))
    if t == "لیست فیلتر کلمه":
        return (True, ("filter_list", None, None))
    if t == "پاکسازی فیلتر کلمه":
        return (True, ("filter_clear", None, None))
    if t.startswith("حذف فیلتر کلمه "):
        word = t[len("حذف فیلتر کلمه "):].strip()
        return (True, ("filter_del", word, None)) if word else (False, None)
    if t.startswith("فیلتر کلمه "):
        word = t[len("فیلتر کلمه "):].strip()
        return (True, ("filter_add", word, None)) if word else (False, None)
    return (False, None)


def parse_game_command(text):
    """'دوز' exact -> (True, 'ttt'). The dice games start from the
    بازی page (rounds picker); سرگرمی keeps the cheat forms."""
    if not isinstance(text, str):
        return (False, None)
    return (True, "ttt") if text.strip() == "دوز" else (False, None)


# ---- Edit 53: currency (Chand widget cards) ----
# Ali's selectable panel currencies, in his order. Feed keys are
# tgju ajax.json `current` rows; prices there are RIAL — تومان is
# rial/10 (live-verified 2026-12-14: price_dollar_rl 2,852,000
# rial = 285,200 تومان, crypto-tether-irr 2,916,940 rial =
# 291,694 تومان, sekee 2,486,850,000 rial = 248,685,000 تومان).
# Edit 52 printed the rial number as تومان (10x too big — Ali's
# «هزارتا صفر بیخود» complaint).
CURRENCIES = (
    # key, fa label, widget name, widget code, tgju feed key
    ("usd", "دلار", "US Dollar", "USD", "price_dollar_rl"),
    ("eur", "یورو", "Euro", "EUR", "price_eur"),
    ("usdt", "تتر", "Tether USDT", "USDT", "crypto-tether-irr"),
    ("coin", "سکه", "Coin", "COIN", "sekee"),
)
CURRENCY_KEYS = tuple(c[0] for c in CURRENCIES)


def parse_currency_selection(raw):
    """'usd,coin' -> ['usd', 'coin'] (Ali's order, unique, known
    keys only). Empty/garbage -> []."""
    picked = {p.strip() for p in str(raw or "").split(",")}
    return [k for k in CURRENCY_KEYS if k in picked]


def format_toman(value):
    """285200 -> '285,200'. Widget style: comma separators, no
    ریال, no extra zeros (Ali's exact ask)."""
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return ""


def format_price_card(value):
    """The big card price: full comma form while it fits a card,
    the widget's M-suffix for the coin (248,685,000 -> '248.685M',
    like Chand's 55.023M)."""
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return ""
    if v >= 100_000_000:
        return ("%.3f" % (v / 1_000_000.0)).rstrip("0").rstrip(".") + "M"
    return f"{v:,}"


def format_change_card(change_toman):
    """The small change indicator: '↓525' / '↑1.129K' / '↓69K'
    (Chand style: K suffix from 1000 up, sign becomes the arrow).
    0/unknown -> ''."""
    try:
        v = int(round(float(change_toman)))
    except (TypeError, ValueError):
        return ""
    if v == 0:
        return ""
    arrow = "↓" if v < 0 else "↑"
    a = abs(v)
    if a >= 1000:
        s = ("%.3f" % (a / 1000.0)).rstrip("0").rstrip(".") + "K"
    else:
        s = str(a)
    return arrow + s


def parse_currency_feed(current):
    """tgju `current` dict -> {key: {'price': تومان int,
    'change': تومان int (signed), 'dir': 'low'|'high'|''}} for
    the four panel currencies + gold (نرخ ارز text keeps طلا).
    Missing/garbage rows are simply absent — never invented."""
    out = {}
    if not isinstance(current, dict):
        return out
    # Edit 56 — Decimal, not float: rial/10 must round the SAME
    # way on every render (float + round() banker's rounding on
    # x.5 تومان values was one flicker source between the text
    # command, the panel cards and the composed-photo cache).
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

    def _dec(value):
        try:
            return Decimal(str(value or "").replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None

    def _toman(rial):
        return int((rial / 10).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))

    rows = [(c[0], c[4]) for c in CURRENCIES] + [("gold", "geram18")]
    for key, feed_key in rows:
        row = current.get(feed_key) or {}
        price_rial = _dec(row.get("p"))
        if price_rial is None or price_rial <= 0:
            continue
        change_rial = _dec(row.get("d")) or Decimal(0)
        direction = str(row.get("dt") or "").strip().lower()
        # tgju: d is the unsigned move; the SIGN is dp (percent) —
        # live check 2026-12-14: dt='low' on every row while dp
        # was positive (price near the day low, still up on the
        # day), so dt alone would flip every arrow wrong.
        try:
            dp = float(row.get("dp"))
        except (TypeError, ValueError):
            dp = None
        if dp is not None:
            signed = -abs(change_rial) if dp < 0 else abs(change_rial)
        else:
            signed = -abs(change_rial) if direction == "low" \
                else abs(change_rial)
        out[key] = {
            "price": _toman(price_rial),
            "change": _toman(signed),
            "dir": direction,
        }
    return out


# ---- Edit 53: forced-join button/timer matching ----
# The Morphin example (Ali's screenshots): channels live ONLY in
# URL buttons; the confirm callback reads «تایید عضویت | دانلود ✅»
# while the text says «عضوم شدم رو بزن». Match broadly.
_CONFIRM_BUTTON_WORDS = (
    "تایید عضویت", "تأیید عضویت", "عضوم شدم", "عضو شدم",
    "جوین شدم", "بررسی عضویت", "چک عضویت", "دانلود", "joined",
    "i joined", "check membership", "verify",
)
_REACTION_BUTTON_WORDS = (
    "ری اکشن زدم", "ری‌اکشن زدم", "بازدید کردم", "ویو زدم",
    "انجام شد", "done",
)


def _button_text_norm(text):
    return " ".join(str(text or "").replace("‌", " ").split()).lower()


def is_confirm_button(text):
    """A forced-join confirm callback button label?"""
    t = _button_text_norm(text)
    return any(w in t for w in _CONFIRM_BUTTON_WORDS)


def is_reaction_button(text):
    t = _button_text_norm(text)
    return any(w in t for w in _REACTION_BUTTON_WORDS)


def parse_timer_seconds(text):
    """The album timer message: «مدیای ارسال شده پس از [30] ثانیه
    حذف خواهد شد» -> 30. Bracketed or bare 'N ثانیه'; Persian
    digits fine. None when no timer is stated."""
    if not isinstance(text, str):
        return None
    t = text.translate(_PANEL_DIGITS)
    m = re.search(r"\[\s*(\d{1,4})\s*\]\s*ثانیه", t)
    if not m:
        m = re.search(r"پس از\s*(\d{1,4})\s*ثانیه", t)
    if not m:
        return None
    n = int(m.group(1))
    return n if 0 < n <= 3600 else None


def valid_session_string(raw):
    """Telethon StringSession shape check (the ورود با سشن paste):
    version char '1' + base64url payload, plausible length. This
    is a FORMAT gate only — the self still validates by actually
    connecting before anything is stored as the session.
    Edit 55 — ALL whitespace is stripped first: a session copied
    from the downloaded file / a chat bubble often arrives with
    line breaks or spaces inside it, and the old strip() only
    trimmed the ends, so a perfectly good session was rejected
    as «معتبر نیست»."""
    if not isinstance(raw, str):
        return False
    s = re.sub(r"\s+", "", raw)
    if not (100 <= len(s) <= 2000) or not s.startswith("1"):
        return False
    return re.fullmatch(r"1[A-Za-z0-9_\-=]+", s) is not None


def clean_session_string(raw):
    """The pasted session with every whitespace character removed
    (Edit 55) — the exact string handed to StringSession()."""
    return re.sub(r"\s+", "", raw or "")


# ---- Edit 50: clock font selection (پروفایل font pickers) ----
# The user picks 1..10 of the CLOCK_FONTS; the clock rotates through
# the SELECTED set, switching every minute (one selected = always
# that font). No selection stored = the legacy behaviour (rotate
# through all 10), so old accounts see no change until they pick.
def parse_font_selection(raw):
    """'0,3,7' -> [0, 3, 7] (sorted, unique, 0..9 only).
    Empty/garbage -> [] (= no selection, legacy rotation)."""
    out = []
    for part in str(raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            i = int(part)
        except ValueError:
            continue
        if 0 <= i < len(CLOCK_FONTS) and i not in out:
            out.append(i)
    return sorted(out)


def font_index_for_minute(selected, minute):
    """Which CLOCK_FONTS index minute `minute` uses: rotate through
    the selected set (selected[minute % len]); no selection = the
    legacy minute % 10 rotation."""
    sel = [i for i in (selected or []) if 0 <= int(i) < len(CLOCK_FONTS)]
    if not sel:
        return int(minute) % len(CLOCK_FONTS)
    return sel[int(minute) % len(sel)]


def clock_font_label(index):
    """The picker button label for font `index` (0-based): its
    1-based NUMBER rendered in that font ('1' plain, '𝟐' math bold,
    '₁₀' subscript...), so the user sees the style before picking."""
    i = int(index) % len(CLOCK_FONTS)
    return style_clock_digits(str(i + 1), i)


# Instagram + TikTok + YouTube Shorts links (the downloader,
# command 15 — only these). Edit 35 — vt.tiktok.com (the short
# share link, e.g. the one the TikTok app copies) was missing, so
# those links were never detected at all while Instagram worked
# fine. Edit 37 — the scheme is optional now (a pasted bare
# instagram.com/... link was missed) and the m. subdomain is
# allowed (m.instagram.com / m.tiktok.com were missed too); the
# path after the host is still required, so a bare mention of a
# host name is not a link. YouTube Shorts are matched separately:
# ONLY youtube.com/shorts/<id> — a regular watch/channel/live
# link must never trigger the downloader.
# Edit 39 — youtu.be/<id> is a Shorts link too (the YouTube app's
# share link): it was never detected, so handle_media_link
# returned False before doing anything — the link was NOT deleted
# and NO "دانلود نشد" ever came (total silence).
_MEDIA_LINK_RE = re.compile(
    r"(?<![\w.])(?:https?://)?(?:www\.|m\.)?(?:instagram\.com|tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)/\S+",
    re.IGNORECASE,
)
_SHORTS_LINK_RE = re.compile(
    r"(?<![\w.])(?:https?://)?(?:(?:www\.|m\.)?youtube\.com/shorts/|(?:www\.)?youtu\.be/)[\w-]+",
    re.IGNORECASE,
)


def normalize_shorts_url(url):
    """Edit 39 — a youtu.be/<id> Shorts link becomes the canonical
    https://www.youtube.com/shorts/<id> form before it is sent to
    the gfwdev API (the API's acceptance of a raw youtu.be URL is
    unverified — don't rely on it). Any other URL is returned
    unchanged."""
    if not isinstance(url, str):
        return url
    m = re.match(
        r"^(?:https?://)?(?:www\.)?youtu\.be/([\w-]+)", url.strip(),
        re.IGNORECASE,
    )
    if m:
        return "https://www.youtube.com/shorts/" + m.group(1)
    return url


def find_media_link(text):
    """First Instagram/TikTok/YouTube-Shorts link in a message, or None."""
    if not isinstance(text, str):
        return None
    m = _MEDIA_LINK_RE.search(text)
    if m:
        return m.group(0).rstrip(").,")
    m = _SHORTS_LINK_RE.search(text)
    return m.group(0).rstrip(").,") if m else None


def is_shorts_url(url):
    """True for a YouTube Shorts link (youtube.com/shorts/<id> or
    youtu.be/<id> — Edit 39)."""
    u = (url or "").lower()
    return bool(_SHORTS_LINK_RE.search(u))


# TikTok short links (vt/vm.tiktok.com) redirect to the canonical
# tiktok.com URL and may not download as-is — resolve them first.
_SHORT_MEDIA_HOSTS = ("vt.tiktok.com", "vm.tiktok.com")


def is_short_media_link(url):
    """True for a TikTok short link (vt/vm.tiktok.com)."""
    u = (url or "").lower()
    return any(h in u for h in _SHORT_MEDIA_HOSTS)


def resolve_short_media_link(url, urlopen=None):
    """Follow a short TikTok link to its canonical tiktok.com URL.
    The body is never read — urlopen returns after the headers, and
    geturl() is the final URL after redirects. Returns the input
    unchanged when it is not a short link or the resolve fails.
    `urlopen` is injectable so tests can stub it (no real network)."""
    if not is_short_media_link(url):
        return url
    open_fn = urlopen or urllib.request.urlopen
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0"}, method=method,
            )
            with open_fn(req, timeout=10) as r:
                final = r.geturl()
            return final or url
        except Exception:
            continue
    return url


# ---- Edit 38: video-to-link helpers + uptime persistence ----
VIDEO_LINK_MAX_BYTES = 500 * 1024 * 1024  # subscribers: 500 MB per conversion; the owner has no limit
UPTIME_RESTART_WINDOW = 600  # seconds: a deploy restart takes ~1-2 min; a longer gap means the self was really down


def sanitize_dl_filename(name, default_ext=""):
    """A safe filename for the dl/ dir (command 21): no directory
    part (path traversal), no control/weird characters, capped
    length, a safe extension kept (or default_ext when there is
    none). Returns the fallback when nothing usable is left."""
    if not isinstance(name, str):
        name = ""
    # Drop any directory part and control characters.
    base = name.replace("\\", "/").split("/")[-1].strip()
    base = "".join(ch for ch in base if ch.isprintable())
    # Keep letters/digits/space/dot/dash/underscore/brackets; the
    # rest becomes an underscore, runs of spaces collapse.
    base = re.sub(r"[^\w\s.\-()\[\]]+", "_", base, flags=re.UNICODE)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base:
        return "video." + default_ext if default_ext else "video"
    if "." in base:
        stem, ext = base.rsplit(".", 1)
        if not re.match(r"^[A-Za-z0-9]{1,10}$", ext):
            stem, ext = base, ""
    else:
        stem, ext = base, ""
    stem = stem[:100].rstrip(" .") or "video"
    if ext:
        return stem + "." + ext
    if default_ext:
        return stem + "." + default_ext
    return stem


def format_file_size(n):
    """Bytes as a short human size ('12.3 مگابایت')."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "—"
    if n >= 1024 ** 3:
        return "%.2f گیگابایت" % (n / 1024 ** 3)
    if n >= 1024 ** 2:
        return "%.1f مگابایت" % (n / 1024 ** 2)
    if n >= 1024:
        return "%d کیلوبایت" % (n // 1024)
    return "%d بایت" % n


def resolve_uptime_start(stored_since, last_beat, now, window=UPTIME_RESTART_WINDOW):
    """Edit 38 — the uptime start to use after a (re)start: keep the
    stored start when the last heartbeat was recent (a deploy
    restart is ~1-2 min), otherwise the self was down for real and
    the uptime restarts now. Returns the start timestamp (seconds)."""
    try:
        since = float(stored_since or 0)
    except (TypeError, ValueError):
        since = 0
    try:
        beat = float(last_beat) if last_beat is not None else 0
    except (TypeError, ValueError):
        beat = 0
    if since and 0 < since <= now and beat and now - beat <= window:
        return since
    return now


# ---- Edit 33: one parser for every command, shared by the owner
# dispatch and the manager dispatch (managers use a dot prefix). ----
# Keys: panel, guide, ping, install, clock, font_clock, bio_clock,
# font_bio_clock, recent, download, spam, enemy, update, sticker,
# gif, manager, downloader, specs, id, video_note, save, set_helper,
# delete_helper, video_link.
# The payload is whatever the handler needs (n / on / link / action /
# (fast, n, body) / username / target id / helper token).
def parse_command(text):
    """Parse a command text (no dot — strip it before calling).
    Returns (key, payload) or (None, None).
    Edit 36 — strict: a message that is not a well-formed command
    parses to (None, None) and the self stays silent. "دانلود کردی؟"
    is not a download, "اسپم کردی؟" is not a spam."""
    if not isinstance(text, str):
        return (None, None)
    t = text.strip()
    if not t:
        return (None, None)
    if is_panel_command(t):
        return ("panel", None)
    if is_guide_command(t):
        return ("guide", None)
    if is_ping_command(t):
        return ("ping", None)
    ok, n = parse_install_command(t)
    if ok:
        return ("install", n)
    ok, on = parse_clock_command(t)
    if ok:
        return ("clock", on)
    ok, on = parse_bio_clock_command(t)
    if ok:
        return ("bio_clock", on)
    ok, on = parse_recent_command(t)
    if ok:
        return ("recent", on)
    ok, link = parse_download_command(t)
    if ok:
        return ("download", link)
    ok, on = parse_font_clock_command(t)
    if ok:
        return ("font_clock", on)
    ok, on = parse_font_bio_clock_command(t)
    if ok:
        return ("font_bio_clock", on)
    ok, action = parse_enemy_command(t)
    if ok:
        return ("enemy", action)
    ok, username = parse_update_command(t)
    if ok:
        return ("update", username)
    if t == "ساخت استیکر":
        return ("sticker", None)
    if t == "تبدیل به گیف":
        return ("gif", None)
    ok, fast, n, body = parse_spam_command(t)
    if ok:
        return ("spam", (fast, n, body))
    ok, action = parse_manager_command(t)
    if ok:
        return ("manager", action)
    ok, on = parse_downloader_command(t)
    if ok:
        return ("downloader", on)
    if t == "مشخصات":
        return ("specs", None)
    if t == "آیدی":
        return ("id", None)
    if t == "تبدیل به ویدیو مسیج":
        return ("video_note", None)
    # Edit 36 — exact match only: "سیو کردی؟" / "سیو کن" are not
    # the save command.
    # Edit 37 — "سیو <id>" forwards to that id instead of Saved
    # Messages (parse_save_command validates the id).
    ok, target = parse_save_command(t)
    if ok:
        return ("save", target)
    # Edit 38 — ست هلپر needs a token now (a bare "ست هلپر" is
    # silent: there is nothing to do without a token), and
    # تبدیل به لینک is command 21.
    # Edit 39 — "ست هلپر حذف" is the second form of command 20
    # (delete_helper): exact match only, no new command number.
    ok, _none = parse_delete_helper_command(t)
    if ok:
        return ("delete_helper", None)
    ok, token = parse_set_helper_command(t)
    if ok:
        return ("set_helper", token)
    ok, _none = parse_video_link_command(t)
    if ok:
        return ("video_link", None)
    # Edit 54 — اسپم با اکانت|هلپر / دیلیت اکانت.
    ok, e54 = parse_edit54_command(t)
    if ok:
        return e54
    # Edit 50 — پیوی guard + حذف. These run AFTER enemy/manager/save
    # so «حذف دشمن» / «حذف مدیر» keep their own meaning; «حذف سکوت»
    # (unmute) is claimed by the PV parser before bare حذف sees it.
    # Owner-only (not in MANAGER_COMMANDS), unnumbered like سرگرمی.
    ok, pv = parse_pv_command(t)
    if ok:
        return ("pv", pv)
    ok, n = parse_delete_command(t)
    if ok:
        return ("delete", n)
    # Edit 49 — سرگرمی: exact match only («تاس بنداز» is not a
    # command). NOT one of the numbered 21 commands.
    if t in FUN_COMMANDS:
        return ("fun", FUN_COMMANDS[t])
    # Edit 52 — متفرقه / پروکسی / اتو کلیکر / گروه / چت / دوز.
    # Group forms run after pv/delete so «حذف سکوت» bare stays the
    # پیوی unmute and «حذف <n>» stays حذف; dispatch decides by chat
    # kind for the bare سکوت/حذف سکوت forms.
    ok, misc = parse_misc_command(t)
    if ok:
        return ("misc", misc)
    ok, _none = parse_proxy_command(t)
    if ok:
        return ("proxy", None)
    ok, _none = parse_autoclicker_command(t)
    if ok:
        return ("autoclicker", None)
    ok, ck = parse_clicker100_command(t)
    if ok:
        return ("clicker100", ck)
    ok, grp = parse_group_command(t)
    if ok:
        return ("group", grp)
    ok, chat = parse_chat_command(t)
    if ok:
        return ("chat", chat)
    ok, game = parse_game_command(t)
    if ok:
        return ("game", game)
    # Edit 56 — .فور is an ATTACKER (main bot) command, NOT a
    # self command: the self must silently ignore it (no
    # execute, no error, no delete) so the main bot owns it.
    return (None, None)



# Edit 49 — سرگرمی (the entertainment page): typed word -> the
# animated emoji Telegram renders when it is sent on its own.
FUN_COMMANDS = {
    "تاس": "🎲",
    "فوتبال": "⚽",
    "دارت": "🎯",
    "بولینگ": "🎳",
}
FUN_EMOJIS = ["🎲", "⚽", "🎯", "🎳"]
# Edit 50 — سرگرمی cheat: the BEST value Telegram can roll for each
# emoji (Bot API dice values: 🎲/🎯/🎳 roll 1..6, ⚽ rolls 1..5).
# 6 = dice six / dart bullseye / bowling strike; 5 = football goal
# (the top value). The self re-rolls until the best value lands.
FUN_BEST = {"🎲": 6, "🎯": 6, "⚽": 5, "🎳": 6}


# Commands a self-bot manager (مدیر) may use (dot-prefixed):
# 1-4 (پنل، راهنما، پینگ، نصب اتکرها), 8-10 (دانلود، اسپم، دشمن),
# 12-13 (ساخت استیکر، تبدیل به گیف). NOT clock, font clock,
# bio clock, font bio clock, recent, update, manager, downloader,
# specs, id, video_note, save, set_helper, video_link (20 spends
# the owner's helper, 21 spends the owner's unlimited quota).
MANAGER_COMMANDS = {
    "panel", "guide", "ping", "install",
    "download", "spam", "enemy",
    "sticker", "gif",
}


def parse_update_command(text):
    """'آپدیت' -> (True, None); 'آپدیت @user' -> (True, 'user').
    Edit 36 — strict: the username form NEEDS the @. "آپدیت کردی"
    used to parse as an update for user "کردی" and the self answered
    "اون یوزرنیم پیدا نشد" in the chat."""
    if not isinstance(text, str):
        return (False, None)
    t = text.strip()
    if t == "آپدیت":
        return (True, None)
    m = re.match(r"^آپدیت\s+@([\w]{3,32})$", t)
    if not m:
        return (False, None)
    return (True, m.group(1))
