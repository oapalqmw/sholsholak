"""Pure chat-classification logic for «پاکسازی چنل» (Edit 52).

No Telegram imports, stdlib only — main.py/helper.py feed this module
plain dicts built from Telethon dialogs and render the panel from the
result.  Nothing here deletes, leaves, or talks to the network.

Categories (exact panel order):

    lowuse        چنل های کم استفاده   non-porn channels, >10000 messages
    porn_channel  چنل های پورن
    group         گپ ها
    porn_group    گپ های پورن
    bot           بات ها
    porn_bot      بات های پورن
    old_pv        پیوی های قدیمی        PVs idle > 30 days (+ deleted accts)

A dialog lands in exactly ONE category (or None = not listed at all).
The porn variant of a kind always wins over the plain variant, so a
porn channel with 50000 messages is porn_channel, never lowuse.

Safeguard: classify_dialog returns (category, protected).
protected=True means "listed, but excluded from cleanup unless the
user explicitly opts it in".  That covers owner/admin chats
(is_owner_or_admin) and — as a belt-and-braces default for callers
that forget to check category=None — self / helper / Teror dialogs,
which are never listed at all.  is_protected(d) exposes the same flag
without classifying.

Decisions worth knowing:
  * Deleted-account PVs are old_pv regardless of last-message age:
    the account is gone, the chat can never be used again.  (Still
    protected if somehow flagged owner/admin.)
  * is_contact does NOT exempt a PV from old_pv.  Only owner/admin
    protection does; contacts are listed like everyone else.
  * supergroup counts as group.  The caller decides channel vs
    supergroup (broadcast flag); this module trusts `kind`.
  * A user dict with is_bot=True is treated as a bot even when
    kind == 'user' (Telethon sometimes surfaces bots that way).
  * Boundaries are strict: exactly 10000 messages is NOT lowuse,
    exactly 30 days idle is NOT old_pv, exactly 100 in a category
    is style 'success' (danger starts at 101).
  * messages_count=None never qualifies as lowuse; last_message_ts
    =None never qualifies as old_pv (unknown age != old).
"""

import re
import time

# ------------------------------------------------------------------
# Categories
# ------------------------------------------------------------------

CATEGORIES = (
    ("lowuse", "چنل های کم استفاده"),
    ("porn_channel", "چنل های پورن"),
    ("group", "گپ ها"),
    ("porn_group", "گپ های پورن"),
    ("bot", "بات ها"),
    ("porn_bot", "بات های پورن"),
    ("old_pv", "پیوی های قدیمی"),
)
CATEGORY_ORDER = tuple(key for key, _label in CATEGORIES)
CATEGORY_LABELS = dict(CATEGORIES)

LOWUSE_MIN_MESSAGES = 10000          # strictly greater than this
OLD_PV_SECONDS = 30 * 24 * 60 * 60   # strictly older than this
DANGER_COUNT = 100                   # style danger when count > this

# ------------------------------------------------------------------
# Porn / adult keyword detection
# ------------------------------------------------------------------
# Two tiers, because naive substring matching is a false-positive
# machine in Persian: «کس» hides inside کسی / کسان / عکس / عکاسی /
# کسالت, «داغ» inside داغون / داغستان, English "sex" inside Essex.
#
# STRONG keywords are long/unambiguous enough for substring matching
# on the squashed text (separators removed), which also catches
# obfuscation like p.o.r.n, صیغه‌یابی, onlyfans_ir, پ و ر ن.
#
# SHORT keywords only match a whole token, or a token that is the
# keyword plus a known suffix (کسکش, کونی, لختی, sexy, sexting).
# کسی / کسان / داغون / Essex / sexton therefore stay clean.
#
# Known, accepted false positives (the spec lists these words):
# a bare token داغ («چای داغ», «خبر داغ») or هوس, and English
# adult / xxx used innocently, will flag.  جنسی alone deliberately
# does NOT flag (آموزش جنسی / پزشکی), and neither does a bare 18
# without the plus («کلاس ۱۸» is fine, «+۱۸» is not).

_STRONG_FA = (
    "پورن", "صیغه", "فاحشه", "جنده", "شهوت", "برهنه", "سکسی",
    "اروتیک", "شهوانی", "هوسران", "گایید", "گاییدن",
)
_STRONG_EN = (
    "porn", "xxx", "nude", "adult", "erotic", "milf", "hentai",
    "onlyfans", "nsfw", "sexy", "sexting", "xvideos", "pornhub",
    "xnxx", "fetish", "bdsm", "blowjob", "pussy", "naked",
    "camgirl", "sighe", "sigheh",
)

# keyword -> allowed suffixes.  A 1-char suffix must be the whole
# remainder (کسی must not match کس+ی, so ی is absent for کس on
# purpose); a longer suffix may itself carry more ending
# (کسکشها = کس + کش + ها).
_SHORT_FA = {
    "سکس": ("ی", "ها", "ش", "چت", "بازی", "کش"),
    "کس": ("ها", "ش", "م", "ت", "کش", "چت", "بازی", "ده"),
    "کص": ("ها", "ش", "کش", "چت"),
    "کیر": ("ی", "ها", "ش", "خور", "کلفت"),
    "کون": ("ی", "ها", "ش", "گشاد", "ده"),
    "لخت": ("ی", "ها", "ش", "شدن", "شده"),
    "هوس": ("ها", "ش", "ران", "باز"),
    "داغ": ("ه", "ی", "ها", "تر", "ترین"),
}
_SHORT_EN = {
    "sex": ("y", "ting", "chat", "tape", "shop", "toy", "toys"),
    "anal": ("s",),
    "dick": ("s",),
    "cock": ("s",),
    "boobs": (),
    "tits": (),
    "escort": ("s",),
}
# Username segments ending in a short keyword only count behind a
# known prefix (hotsex, livesex) — never bare, so essex stays clean.
_USERNAME_SEX_PREFIXES = ("hot", "live", "free", "cam", "chat", "real")

_CHAR_MAP = {
    "ي": "ی", "ك": "ک", "ة": "ه", "ؤ": "و", "إ": "ا", "أ": "ا",
    "ى": "ی", "ئ": "ی",
    # Persian + Arabic-Indic digits -> ASCII (for +18 detection)
    **{chr(0x06F0 + i): str(i) for i in range(10)},
    **{chr(0x0660 + i): str(i) for i in range(10)},
}
# diacritics, tatweel: dropped.  ZWNJ/ZWJ become token boundaries so
# صیغه‌یابی / کس‌کش tokenize as their parts.
_DROP = dict.fromkeys(
    [chr(c) for c in range(0x064B, 0x0653)] + ["ـ"], None)
_LEET = str.maketrans({"0": "o", "3": "e", "1": "i", "4": "a",
                       "5": "s", "7": "t", "$": "s", "@": "a"})
_AGE_RE = re.compile(r"(?<![0-9])(\+\s*18|18\s*\+)(?![0-9])")
_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)  # _ separates too


def _normalize(text):
    if not text:
        return ""
    t = str(text).lower()
    t = "".join(_CHAR_MAP.get(ch, ch) for ch in t)
    t = t.translate(_DROP)
    return t.replace("\u200c", " ").replace("\u200d", " ")


def _tokens(normalized):
    return [tok for tok in _NON_WORD_RE.split(normalized) if tok]


def _squash(normalized):
    """Remove every separator (spaces, _ - . | / ...) for matching."""
    return _NON_WORD_RE.sub("", normalized)


def _short_hit(token, table):
    # Trailing digits are decoration: sex69, سکس2.
    token = token.rstrip("0123456789")
    if not token:
        return False
    for kw, suffixes in table.items():
        if token == kw:
            return True
        if token.startswith(kw):
            rest = token[len(kw):]
            for suf in suffixes:
                if rest == suf or (len(suf) >= 2
                                   and rest.startswith(suf)):
                    return True
    return False


def is_porn_text(title, username=""):
    """True when a chat title / username looks porn/adult.

    Normalization: lowercasing, Arabic ي/ك/ة/ى -> Persian ی/ک/ه/ی,
    diacritics and tatweel dropped, ZWNJ treated as a word break,
    Persian digits folded to ASCII.  Strong keywords match as
    substrings of the separator-free text (catches p.o.r.n,
    onlyfans_ir, صیغه‌یابی); short keywords need a whole token or
    keyword+known-suffix (کسکش yes, کسی/عکس/داغون/Essex no).
    Leet spellings (p0rn, s3x) are folded before the English check.
    """
    raw = "%s %s" % (title or "", username or "")
    if "🔞" in raw:
        return True
    norm = _normalize(raw)
    if not norm.strip():
        return False
    if _AGE_RE.search(norm):
        return True

    squashed = _squash(norm)
    for kw in _STRONG_FA + _STRONG_EN:
        if kw in squashed:
            return True
    leet = squashed.translate(_LEET)
    if leet != squashed:
        for kw in _STRONG_EN:
            if kw in leet:
                return True
        if _short_hit(leet, _SHORT_EN):
            return True
    # Spaced-out short keyword («س ک س») squashes to the keyword
    # itself; exact equality only, so کسی can never sneak in here.
    if squashed in _SHORT_FA or squashed in _SHORT_EN:
        return True

    for token in _tokens(norm):
        if _short_hit(token, _SHORT_FA) or _short_hit(token, _SHORT_EN):
            return True

    # Username-only: hotsex / livesex style segments.
    user_norm = _normalize(str(username or "").lstrip("@"))
    for segment in _tokens(user_norm):
        seg = segment.rstrip("0123456789")
        for prefix in _USERNAME_SEX_PREFIXES:
            if seg == prefix + "sex":
                return True
    return False


# ------------------------------------------------------------------
# Classification
# ------------------------------------------------------------------

def is_protected(d):
    """True when the dialog must be excluded from cleanup by default:
    self, helper/Teror bot, or an owner/admin chat."""
    if not d:
        return False
    return bool(d.get("is_self") or d.get("is_helper_or_teror")
                or d.get("is_owner_or_admin"))


def _epoch(now):
    if now is None:
        return time.time()
    if hasattr(now, "timestamp"):       # datetime
        return now.timestamp()
    return float(now)


def classify_dialog(d, now=None):
    """Classify one dialog dict -> (category_key_or_None, protected).

    d keys: kind ('channel'|'group'|'supergroup'|'user'|'bot'),
    title, username, messages_count (int|None), last_message_ts
    (epoch|None), is_self, is_owner_or_admin, is_helper_or_teror,
    is_contact, is_deleted_account, and optionally is_bot.
    `now` is epoch seconds (or a datetime); defaults to time.time().
    """
    if not d:
        return (None, False)
    protected = is_protected(d)
    if d.get("is_self") or d.get("is_helper_or_teror"):
        return (None, True)

    kind = str(d.get("kind") or "").strip().lower()
    if kind == "user" and d.get("is_bot"):
        kind = "bot"
    porn = is_porn_text(d.get("title"), d.get("username") or "")

    if kind == "channel":
        if porn:
            return ("porn_channel", protected)
        count = d.get("messages_count")
        if count is not None and count > LOWUSE_MIN_MESSAGES:
            return ("lowuse", protected)
        return (None, protected)
    if kind in ("group", "supergroup"):
        return ("porn_group" if porn else "group", protected)
    if kind == "bot":
        return ("porn_bot" if porn else "bot", protected)
    if kind == "user":
        if d.get("is_deleted_account"):
            return ("old_pv", protected)
        ts = d.get("last_message_ts")
        if ts is not None and float(ts) < _epoch(now) - OLD_PV_SECONDS:
            return ("old_pv", protected)
        return (None, protected)
    return (None, protected)


def classify_many(dialogs, now=None):
    """Classify a list of dialog dicts, keeping the dialog attached:
    [{'dialog': d, 'category': key|None, 'protected': bool}, ...].
    Unlisted dialogs (category None) are included; filter as needed.
    `now` is resolved once so every dialog shares the same cutoff."""
    now_epoch = _epoch(now)
    out = []
    for d in dialogs or []:
        category, protected = classify_dialog(d, now=now_epoch)
        out.append({"dialog": d, "category": category,
                    "protected": protected})
    return out


# ------------------------------------------------------------------
# Summary + button labels
# ------------------------------------------------------------------

def _iter_classified(classified):
    """Yield (category, protected) from any accepted summarize input:
    classify_dialog tuples, classify_many dicts, bare category
    strings, or a {category: count-or-iterable} mapping."""
    if classified is None:
        return
    if isinstance(classified, dict):
        for key, value in classified.items():
            if isinstance(value, int):
                for _ in range(value):
                    yield (key, False)
            else:
                for _item in value or []:
                    yield (key, False)
        return
    for item in classified:
        if item is None:
            continue
        if isinstance(item, str):
            yield (item, False)
        elif isinstance(item, dict):
            yield (item.get("category"), bool(item.get("protected")))
        else:                            # (category, protected) tuple
            category = item[0] if len(item) > 0 else None
            protected = bool(item[1]) if len(item) > 1 else False
            yield (category, protected)


def summarize(classified):
    """Ordered per-category summary for the panel.

    Input: iterable of classify_dialog results / classify_many dicts /
    category strings, or a {category: count} mapping.  None entries
    (unlisted dialogs) are skipped; an unknown category raises
    ValueError so caller bugs surface instead of silently vanishing.

    Returns (rows, total): rows always has all 7 categories in panel
    order — filter count==0 in the UI if empty buttons should hide —
    each {'key', 'label', 'count', 'protected_count',
    'deletable_count', 'style'} with style 'danger' when count > 100
    else 'success'.  total counts every listed dialog, protected
    included; sum deletable_count for the actual cleanup size.
    """
    counts = {key: 0 for key in CATEGORY_ORDER}
    protected_counts = {key: 0 for key in CATEGORY_ORDER}
    for category, protected in _iter_classified(classified):
        if category is None:
            continue
        if category not in counts:
            raise ValueError("unknown category: %r" % (category,))
        counts[category] += 1
        if protected:
            protected_counts[category] += 1
    rows = []
    for key, label in CATEGORIES:
        count = counts[key]
        rows.append({
            "key": key,
            "label": label,
            "count": count,
            "protected_count": protected_counts[key],
            "deletable_count": count - protected_counts[key],
            "style": "danger" if count > DANGER_COUNT else "success",
        })
    return (rows, sum(counts.values()))


def cleanup_button_label(key, count):
    """«پاکسازی <label> (<count>)» for one category; key 'total'
    (or 'all'/None) gives the «پاکسازی کامل (<total>)» button.
    Pass deletable_count if protected chats are excluded."""
    if key in (None, "total", "all"):
        return "پاکسازی کامل (%d)" % int(count)
    if key not in CATEGORY_LABELS:
        raise ValueError("unknown category: %r" % (key,))
    return "پاکسازی %s (%d)" % (CATEGORY_LABELS[key], int(count))


def total_button_label(total):
    return cleanup_button_label("total", total)
