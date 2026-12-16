"""Pure chat-classification logic for «پاکسازی اکانت» (Edit 53).

Edit 52 called this «پاکسازی چنل» and listed only 7 categories, so
normal channels / normal bots / normal PVs were invisible and the
counts never added up to the account.  Edit 53 is a full census:
EVERY dialog lands in exactly one primary bucket, so the primary
counts sum to the number of classified dialogs, per type and overall.

No Telegram imports, stdlib only — main.py/helper.py feed this module
plain dicts (or objects) built from Telethon dialogs and render the
panel from the result.  Nothing here deletes, leaves, or talks to
the network.

Categories (exact panel order, Ali's labels):

    lowuse          چنل های کم استفاده   channel, not porn, >10000 msgs
    porn_channel    چنل های پورن
    normal_channel  چنل های معمولی       channel, not porn, not lowuse
    group           گپ ها                group/supergroup, NOT porn
    porn_group      گپ های پورن
    bot             بات ها               AGGREGATE: porn_bot+normal_bot
    porn_bot        بات های پورن
    normal_bot      بات های معمولی        bot, not porn
    old_pv          پیوی های قدیمی        PV idle > 30 days / deleted acct
    normal_pv       پیوی های معمولی       every other PV

Why «بات ها» is an aggregate and not a primary bucket: Ali's list
contains بات ها AND its two halves (بات های پورن / بات های معمولی).
Counting all three as primary buckets would count every bot twice
and break the census sum, so `bot` is derived (porn_bot ∪ normal_bot)
for display and for its cleanup button, and is EXCLUDED from every
total.  The 9 primary categories partition the account:

    channel = lowuse + porn_channel + normal_channel
    group   = group + porn_group
    bot     = porn_bot + normal_bot        (= aggregate «بات ها»)
    pv      = old_pv + normal_pv
    census  = channel + group + bot + pv   (classified dialogs)

`group` keeps its Edit 52 semantics (non-porn groups only); there is
no گپ های معمولی because گپ ها already is that bucket.  The Edit 52
key `bot` meant "non-porn bot" — that bucket is now `normal_bot`,
and classify_dialog never returns `bot` anymore.  summarize() still
accepts legacy `bot` entries and reads them as normal_bot (see its
docstring), but verify_census() flags a stored `bot` category as an
error, because in a census record it can only be a double-count.

Data model: classify_record() classifies each dialog ONCE into
{peer_id, type, category, protected, flags, dialog}; category lists,
counts and the scan dict are all derived from those records.
classify_dialog() is the old (category, protected) tuple wrapper.

Protection: protected=True means "counted in the census, excluded
from cleanup lists".  That covers owner/admin chats, self (Saved
Messages) and the helper/Teror bot.  Edit 52 did not count self /
helper at all; Edit 53 counts them (in their normal bucket —
normal_pv / normal_bot — regardless of age or title, since they are
infrastructure, not cleanup candidates) so the census is exact.
Unknown-kind dialogs cannot be bucketed: category=None, type=
'unknown', and build_scan()/verify_census() report them separately
as excluded so total_dialogs still reconciles:
    total_dialogs == census_total + excluded_count

Decisions worth knowing:
  * Deleted-account PVs are old_pv regardless of last-message age.
  * is_contact does NOT exempt a PV from old_pv.
  * supergroup/megagroup counts as group; the caller decides
    channel vs supergroup (broadcast flag) via `kind`, but a raw
    kind='Channel' with megagroup=True is also read as group.
  * A user with is_bot=True is a bot even when kind == 'user'.
    A username ending in "bot" is NOT treated as a bot flag.
  * Boundaries are strict: exactly 10000 messages is NOT lowuse
    (it is normal_channel), exactly 30 days idle is NOT old_pv
    (it is normal_pv), exactly 100 in a category is style
    'success' (danger starts at 101).
  * messages_count=None never qualifies as lowuse; last_message_ts
    =None never qualifies as old_pv (unknown age != old).  Both
    still land in their normal bucket — nothing is uncounted.
  * «کم استفاده» semantics are unchanged from Edit 52: the proxy is
    the last message id > 10000, i.e. a channel with a large
    history.  Message ids are monotonic per channel, so this
    approximates ">10000 messages ever posted" (deletions and
    service messages inflate it slightly); it says nothing about
    how recently or how often the user reads the channel.  There
    is no better field on a Telethon dialog without extra API
    calls per channel, so the proxy stays and is documented here.
"""

import re
import time
import unicodedata

# ------------------------------------------------------------------
# Categories
# ------------------------------------------------------------------

CATEGORIES = (
    ("lowuse", "چنل های کم استفاده"),
    ("porn_channel", "چنل های پورن"),
    ("normal_channel", "چنل های معمولی"),
    ("group", "گپ ها"),
    ("porn_group", "گپ های پورن"),
    ("bot", "بات ها"),
    ("porn_bot", "بات های پورن"),
    ("normal_bot", "بات های معمولی"),
    ("old_pv", "پیوی های قدیمی"),
    ("normal_pv", "پیوی های معمولی"),
)
CATEGORY_ORDER = tuple(key for key, _label in CATEGORIES)
CATEGORY_LABELS = dict(CATEGORIES)

# Aggregate (derived) categories: displayed + cleanable as a whole,
# never counted in totals.  «بات ها» = porn bots + normal bots.
AGGREGATE_CATEGORIES = {
    "bot": ("porn_bot", "normal_bot"),
}
PRIMARY_CATEGORIES = tuple(
    (key, label) for key, label in CATEGORIES
    if key not in AGGREGATE_CATEGORIES)
PRIMARY_CATEGORY_ORDER = tuple(key for key, _label in PRIMARY_CATEGORIES)

# Which dialog type each primary category belongs to.
CATEGORY_TYPE = {
    "lowuse": "channel",
    "porn_channel": "channel",
    "normal_channel": "channel",
    "group": "group",
    "porn_group": "group",
    "porn_bot": "bot",
    "normal_bot": "bot",
    "old_pv": "pv",
    "normal_pv": "pv",
}
TYPE_CATEGORIES = {
    "channel": ("lowuse", "porn_channel", "normal_channel"),
    "group": ("group", "porn_group"),
    "bot": ("porn_bot", "normal_bot"),
    "pv": ("old_pv", "normal_pv"),
}
DIALOG_TYPES = tuple(TYPE_CATEGORIES)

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
# کسی / کسان / داغون / Essex / sexton / سکسکه (hiccup!) / analysis /
# Dickens / cocktail therefore stay clean.
#
# Evasions handled (Edit 53 additions marked *):
#   * spacing / separators: پ و ر ن, p.o.r.n, s_e_x, and a spaced
#     short keyword inside a longer title («کانال س ک س چت»)
#   * ZWNJ/ZWJ as word breaks: صیغه‌یابی, کس‌کش
#   * Arabic ي/ك/ة/ى/ؤ/ئ, آ/إ/أ, Kurdish/Urdu letter variants,
#     diacritics and tatweel dropped: صيغه, كس, كير, سكسي
#   * repeated letters: پورررن, سکسسس, pooorn, ssexx, صییغه
#   * leetspeak: p0rn, s3x
#   * NFKC folding: fullwidth ｐｏｒｎ, styled 𝗽𝗼𝗿𝗻, Arabic
#     presentation forms
#   * Cyrillic/Greek homoglyphs: pоrn (Cyrillic о), sеx
#   * spaced age mark: + 1 8 / ۱ ۸ +
#
# Known, accepted false positives (the spec lists these words):
# a bare token داغ («چای داغ», «خبر داغ»), هوس or هرزه, a spaced
# «ک س» that is really initials, and English adult / xxx / naked
# used innocently, will flag.  جنسی alone deliberately does NOT
# flag (آموزش جنسی / پزشکی), and neither does a bare 18 without
# the plus («کلاس ۱۸» is fine, «+۱۸» is not).  Plain profanity
# (fuck) does NOT flag: swearing is not porn.

_STRONG_FA = (
    "پورن", "صیغه", "فاحشه", "جنده", "شهوت", "برهنه", "سکسی",
    "اروتیک", "شهوانی", "هوسران", "گایید", "گاییدن", "روسپی",
    "تنفروش",   # تن فروش / تن‌فروش squash to this
)
_STRONG_EN = (
    "porn", "xxx", "nude", "adult", "erotic", "milf", "hentai",
    "onlyfans", "nsfw", "sexy", "sexting", "xvideos", "pornhub",
    "xnxx", "fetish", "bdsm", "blowjob", "pussy", "naked",
    "camgirl", "sighe", "sigheh", "hardcore", "handjob",
    "stripper", "striptease", "xhamster", "redtube", "brazzers",
    "fansly", "chaturbate", "gangbang",
)

# keyword -> allowed suffixes.  A 1-char suffix must be the whole
# remainder (کسی must not match کس+ی, so ی is absent for کس on
# purpose); a longer suffix may itself carry more ending
# (کسکشها = کس + کش + ها).  سکسکه must stay clean, so که is absent
# for سکس on purpose.
_SHORT_FA = {
    "سکس": ("ی", "ها", "ش", "چت", "بازی", "کش"),
    "کس": ("ها", "ش", "م", "ت", "کش", "چت", "بازی", "ده"),
    "کص": ("ها", "ش", "کش", "چت"),
    "کیر": ("ی", "ها", "ش", "خور", "کلفت"),
    "کون": ("ی", "ها", "ش", "گشاد", "ده"),
    "لخت": ("ی", "ها", "ش", "شدن", "شده"),
    "هوس": ("ها", "ش", "ران", "باز"),
    "داغ": ("ه", "ی", "ها", "تر", "ترین"),
    "هرزه": ("ها", "ی", "گرد"),
    "جق": ("ی", "ها", "زن"),
    "خایه": ("ها", "ش"),
}
_SHORT_EN = {
    "sex": ("y", "ting", "chat", "tape", "shop", "toy", "toys",
            "video", "cam", "live", "club", "doll", "worker"),
    "anal": ("s",),
    "dick": ("s",),
    "cock": ("s",),
    "boobs": (),
    "tits": (),
    "escort": ("s",),
}
# Username segments ending in a short keyword only count behind a
# known prefix (hotsex, livesex) — never bare, so essex stays clean.
_USERNAME_SEX_PREFIXES = ("hot", "live", "free", "cam", "chat", "real",
                          "my", "best", "top")

_CHAR_MAP = {
    # Arabic / Kurdish / Urdu letter variants -> Persian forms
    "ي": "ی", "ك": "ک", "ة": "ه", "ؤ": "و", "إ": "ا", "أ": "ا",
    "آ": "ا", "ٱ": "ا", "ى": "ی", "ئ": "ی", "ە": "ه", "ڕ": "ر",
    "ڵ": "ل", "ێ": "ی", "ۆ": "و", "ے": "ی", "ھ": "ه", "ٹ": "ت",
    "ڈ": "د", "ڑ": "ر", "ں": "ن",
    # Cyrillic / Greek homoglyphs -> Latin (pоrn, sеx evasions)
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x",
    "у": "y", "к": "k", "м": "m", "н": "h", "т": "t", "в": "b",
    "α": "a", "ε": "e", "ο": "o", "ρ": "p", "χ": "x", "ν": "v",
    # Persian + Arabic-Indic digits -> ASCII (for +18 detection)
    **{chr(0x06F0 + i): str(i) for i in range(10)},
    **{chr(0x0660 + i): str(i) for i in range(10)},
}
# Diacritics (incl. shadda), superscript alef, tatweel, soft hyphen
# and BOM: dropped.  ZWNJ/ZWJ/ZWSP become token boundaries so
# صیغه‌یابی / کس‌کش tokenize as their parts.
# NOTE: str.translate keys must be ordinals, not characters — the
# Edit 52 version used character keys, so diacritics/tatweel were
# silently never dropped.  Keep the ord() here.
_DROP = dict.fromkeys(
    list(range(0x064B, 0x0660)) + list(range(0x06D6, 0x06EE))
    + [0x0640, 0x0670, 0x00AD, 0xFEFF], None)
_LEET = str.maketrans({"0": "o", "3": "e", "1": "i", "4": "a",
                       "5": "s", "7": "t", "$": "s", "@": "a",
                       "€": "e"})
# +18 / 18+, including spaced-out digits (+ 1 8).  A bare 18 and
# arithmetic like 18+5 stay clean.
_AGE_RE = re.compile(
    r"(?<![0-9])(\+\s*1\s*8|1\s*8\s*\+)(?![0-9])")
_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)  # _ separates too
_REPEAT_RE = re.compile(r"(.)\1+", re.DOTALL)


def _normalize(text):
    if not text:
        return ""
    # NFKC folds fullwidth / styled Latin and Arabic presentation
    # forms back to plain letters before anything else runs.
    t = unicodedata.normalize("NFKC", str(text)).lower()
    t = "".join(_CHAR_MAP.get(ch, ch) for ch in t)
    t = t.translate(_DROP)
    return (t.replace("\u200c", " ").replace("\u200d", " ")
             .replace("\u200b", " "))


def _tokens(normalized):
    return [tok for tok in _NON_WORD_RE.split(normalized) if tok]


def _squash(normalized):
    """Remove every separator (spaces, _ - . | / ...) for matching."""
    return _NON_WORD_RE.sub("", normalized)


def _collapse(text):
    """Collapse repeated letters: پورررن->پورن, pooorn->porn,
    ssexx->sex.  Applied as an EXTRA check beside the original, so
    xxx (which collapses to x) is still caught by the first pass."""
    return _REPEAT_RE.sub(r"\1", text)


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


def _strong_hit(squashed):
    for kw in _STRONG_FA + _STRONG_EN:
        if kw in squashed:
            return True
    return False


def is_porn_text(title, username=""):
    """True when a chat title / username looks porn/adult.

    Normalization: NFKC, lowercasing, Arabic ي/ك/ة/ى -> Persian
    ی/ک/ه/ی, diacritics and tatweel dropped, ZWNJ treated as a word
    break, Persian digits folded to ASCII, Cyrillic/Greek
    homoglyphs folded to Latin.  Strong keywords match as
    substrings of the separator-free text (catches p.o.r.n,
    onlyfans_ir, صیغه‌یابی, پ و ر ن), also after collapsing
    repeated letters (پورررن, pooorn) and folding leetspeak
    (p0rn, s3x).  Short keywords need a whole token or
    keyword+known-suffix (کسکش yes, کسی/عکس/داغون/Essex/سکسکه no),
    a spaced-out run of single letters («کانال س ک س چت», s.e.x),
    or a repeated-letter spelling of the token (سکسسس, ssexx).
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
    if _strong_hit(squashed):
        return True
    collapsed = _collapse(squashed)
    if collapsed != squashed and _strong_hit(collapsed):
        return True
    leet = squashed.translate(_LEET)
    if leet != squashed:
        if _strong_hit(leet) or _strong_hit(_collapse(leet)):
            return True
        if _short_hit(leet, _SHORT_EN) or \
                _short_hit(_collapse(leet), _SHORT_EN):
            return True
    # Spaced-out short keyword as the whole text («س ک س») squashes
    # to the keyword itself; exact equality only, so کسی can never
    # sneak in here.
    if squashed in _SHORT_FA or squashed in _SHORT_EN:
        return True
    if collapsed in _SHORT_FA or collapsed in _SHORT_EN:
        return True

    tokens = _tokens(norm)
    for token in tokens:
        if _short_hit(token, _SHORT_FA) or _short_hit(token, _SHORT_EN):
            return True
        folded = _collapse(token)
        if folded != token and (_short_hit(folded, _SHORT_FA)
                                or _short_hit(folded, _SHORT_EN)):
            return True
        leet_token = token.translate(_LEET)
        if leet_token != token and _short_hit(leet_token, _SHORT_EN):
            return True

    # Spaced-out short keyword inside a longer title: a run of
    # single-letter tokens («کانال س ک س چت», «s e x chat», ک.س.ک.ش).
    run = []
    for token in tokens + [""]:
        if len(token) == 1:
            run.append(token)
            continue
        if len(run) >= 2:
            joined = "".join(run)
            if _short_hit(joined, _SHORT_FA) \
                    or _short_hit(joined, _SHORT_EN) \
                    or _short_hit(_collapse(joined), _SHORT_FA) \
                    or _short_hit(_collapse(joined), _SHORT_EN):
                return True
        run = []

    # Username-only: hotsex / livesex style segments.
    user_norm = _normalize(str(username or "").lstrip("@"))
    for segment in _tokens(user_norm):
        seg = _collapse(segment.rstrip("0123456789"))
        for prefix in _USERNAME_SEX_PREFIXES:
            if seg == prefix + "sex":
                return True
    return False


# ------------------------------------------------------------------
# Classification
# ------------------------------------------------------------------

def _get(d, *names, default=None):
    """Read the first present field from a dict or an object, so
    callers may pass plain dicts (main.py) or Telethon-like objects
    without this module importing Telegram types."""
    if d is None:
        return default
    for name in names:
        if isinstance(d, dict):
            if name in d and d[name] is not None:
                return d[name]
        else:
            value = getattr(d, name, None)
            if value is not None:
                return value
    return default


def _as_int(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None


def _as_epoch(value):
    if value is None or isinstance(value, bool):
        return None
    if hasattr(value, "timestamp"):       # datetime
        try:
            return float(value.timestamp())
        except Exception:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def is_protected(d):
    """True when the dialog must be excluded from cleanup lists:
    self, helper/Teror bot, or an owner/admin chat.  Protected
    dialogs are still counted in the census."""
    if not d:
        return False
    return bool(_get(d, "is_self") or _get(d, "is_helper_or_teror")
                or _get(d, "is_owner_or_admin"))


def _epoch(now):
    if now is None:
        return time.time()
    epoch = _as_epoch(now)
    return time.time() if epoch is None else epoch


_KIND_ALIASES = {
    "channel": "channel", "broadcast": "channel",
    # Edit 56 — forbidden entities still sit in the dialog list
    # (kicked/left/banned): ChannelForbidden is a channel (or a
    # supergroup when megagroup is set), ChatForbidden a basic
    # group.  The old map missed both, so they fell through to
    # the caller's "user" default and inflated پیوی counts.
    "channelforbidden": "channel", "channel_forbidden": "channel",
    "group": "group", "supergroup": "group", "megagroup": "group",
    "chat": "group", "basic_group": "group", "basicgroup": "group",
    "chatforbidden": "group", "chat_forbidden": "group",
    "bot": "bot",
    "user": "pv", "pv": "pv", "private": "pv",
    "userempty": "pv", "user_empty": "pv",
}


def _dialog_type(d):
    """channel | group | bot | pv | unknown, from kind + flags.

    Precedence (Edit 56 audit): an explicit channel/group kind
    wins, EXCEPT megagroup=True always means supergroup (group)
    and broadcast=True always means channel — those two flags are
    the entity's own truth and beat a sloppy kind='user'/'channel'
    from the caller.  The bot flag beats pv/unknown, never a
    channel/group.  A raw Telethon-entity-shaped object (no kind,
    but broadcast/megagroup/first_name attributes) classifies by
    shape instead of landing in unknown."""
    kind = str(_get(d, "kind", "type", default="") or "").strip().lower()
    dtype = _KIND_ALIASES.get(kind)
    megagroup = bool(_get(d, "megagroup", "is_megagroup",
                          "is_supergroup"))
    broadcast = bool(_get(d, "broadcast", "is_broadcast"))
    if megagroup and dtype in (None, "channel", "pv"):
        dtype = "group"
    elif broadcast and dtype in (None, "pv"):
        dtype = "channel"
    if dtype is None:
        if _get(d, "is_channel"):
            dtype = "channel"
        elif _get(d, "is_group"):
            dtype = "group"
        elif _get(d, "is_self"):
            dtype = "pv"
        elif _get(d, "is_helper_or_teror"):
            dtype = "bot"
        elif _get(d, "first_name", "last_name") is not None:
            dtype = "pv"
    # The bot flag wins over a user kind (Telethon sometimes
    # surfaces bots that way); it never demotes a channel/group.
    if _get(d, "is_bot", "bot") and dtype in (None, "pv"):
        dtype = "bot"
    return dtype or "unknown"


def _peer_id(d):
    peer_id = _as_int(_get(d, "peer_id", "entity_id", "chat_id",
                           "user_id", "id"))
    return peer_id if peer_id else None     # 0 / missing = unknown


def classify_record(d, now=None):
    """Classify one dialog ONCE -> record dict:

        {'dialog': d, 'peer_id': int|None,
         'type': 'channel'|'group'|'bot'|'pv'|'unknown',
         'category': primary key|None, 'protected': bool,
         'flags': {'porn': bool, 'lowuse': bool, 'old_pv': bool,
                   'deleted_account': bool, 'normal': bool}}

    d keys (dict or object attributes): kind ('channel'|'group'|
    'supergroup'|'user'|'bot', aliases accepted), title, username,
    messages_count (or last_message_id / top_message_id /
    message_count), last_message_ts (or last_message_date / date,
    epoch or datetime), is_self, is_owner_or_admin,
    is_helper_or_teror, is_contact, is_deleted_account (or
    deleted), is_bot, and a peer id under peer_id/entity_id/
    chat_id/user_id/id.  Bad types never raise: an unparseable
    count/date is treated as unknown.  `now` is epoch seconds (or
    a datetime); defaults to time.time().

    Flags are raw signals; the category applies precedence:
    porn beats lowuse (a porn channel with 50000 messages is
    porn_channel, flags still show lowuse=True), and a PV's
    category is by age even when its title looks porn.
    """
    if not d:
        return {"dialog": d, "peer_id": None, "type": "unknown",
                "category": None, "protected": False,
                "flags": {"porn": False, "lowuse": False,
                          "old_pv": False, "deleted_account": False,
                          "normal": False}}
    protected = is_protected(d)
    dtype = _dialog_type(d)
    porn = is_porn_text(_get(d, "title", "name", default=""),
                        _get(d, "username", default="") or "")
    count = _as_int(_get(d, "messages_count", "message_count",
                         "last_message_id", "top_message_id",
                         "max_message_id"))
    lowuse = count is not None and count > LOWUSE_MIN_MESSAGES
    deleted = bool(_get(d, "is_deleted_account", "deleted"))
    ts = _as_epoch(_get(d, "last_message_ts", "last_message_date",
                        "last_activity_ts", "date"))
    old = dtype == "pv" and (
        deleted or (ts is not None
                    and ts < _epoch(now) - OLD_PV_SECONDS))

    if dtype == "channel":
        category = ("porn_channel" if porn
                    else "lowuse" if lowuse else "normal_channel")
    elif dtype == "group":
        category = "porn_group" if porn else "group"
    elif dtype == "bot":
        category = "porn_bot" if porn else "normal_bot"
    elif dtype == "pv":
        category = "old_pv" if old else "normal_pv"
    else:
        category = None

    # Self / helper / Teror are infrastructure: always their normal
    # bucket (never old_pv / porn_bot), always protected.
    if _get(d, "is_self") or _get(d, "is_helper_or_teror"):
        protected = True
        if dtype == "pv":
            category = "normal_pv"
        elif dtype == "bot":
            category = "normal_bot"
        elif dtype == "channel":
            category = "normal_channel"
        elif dtype == "group":
            category = "group"

    return {
        "dialog": d,
        "peer_id": _peer_id(d),
        "type": dtype,
        "category": category,
        "protected": protected,
        "flags": {
            "porn": bool(porn),
            "lowuse": bool(lowuse),
            "old_pv": bool(old),
            "deleted_account": deleted,
            "normal": category in ("normal_channel", "group",
                                   "normal_bot", "normal_pv"),
        },
    }


def classify_dialog(d, now=None):
    """Classify one dialog dict -> (category_key_or_None, protected).

    Edit 52 compatible wrapper over classify_record().  Changes vs
    Edit 52: normal channels/bots/PVs now return normal_channel /
    normal_bot / normal_pv instead of None / bot / None, and self /
    helper dialogs return their normal bucket with protected=True
    instead of (None, True).  Only unknown-kind dialogs return None.
    """
    record = classify_record(d, now=now)
    return (record["category"], record["protected"])


def classify_many(dialogs, now=None):
    """Classify a list of dialogs into records (see classify_record),
    keeping the dialog attached.  Unbucketable dialogs are included
    with category None / type 'unknown'; filter as needed.  `now`
    is resolved once so every dialog shares the same cutoff."""
    now_epoch = _epoch(now)
    return [classify_record(d, now=now_epoch) for d in dialogs or []]


# ------------------------------------------------------------------
# Derived lists, counts, verify (double-check), scan result
# ------------------------------------------------------------------

def _record_category_type(item):
    """(category, type, protected, peer_id) from a record dict, a
    classify_dialog tuple, or a bare category string."""
    if item is None:
        return (None, "unknown", False, None)
    if isinstance(item, str):
        category = item
        return (category, CATEGORY_TYPE.get(category, "unknown"),
                False, None)
    if isinstance(item, dict):
        category = item.get("category")
        dtype = item.get("type") or CATEGORY_TYPE.get(
            category, "unknown")
        peer_id = item.get("peer_id")
        if peer_id is None and item.get("dialog") is not None:
            peer_id = _peer_id(item["dialog"])
        return (category, dtype, bool(item.get("protected")), peer_id)
    category = item[0] if len(item) > 0 else None
    protected = bool(item[1]) if len(item) > 1 else False
    return (category, CATEGORY_TYPE.get(category, "unknown"),
            protected, None)


def category_peer_ids(classified, key, include_protected=False):
    """Peer ids for one category's cleanup action, derived from the
    classified records, de-duplicated in dialog order.  The
    aggregate key 'bot' returns porn_bot ∪ normal_bot; records with
    no peer id are skipped (verify_census reports how many).
    Protected dialogs are excluded unless include_protected."""
    if key in AGGREGATE_CATEGORIES:
        wanted = set(AGGREGATE_CATEGORIES[key])
    elif key in CATEGORY_TYPE:
        wanted = {key}
    else:
        raise ValueError("unknown category: %r" % (key,))
    out = []
    seen = set()
    for item in classified or []:
        category, _dtype, protected, peer_id = \
            _record_category_type(item)
        if category == "bot":            # legacy Edit 52 record
            category = "normal_bot"
        if category not in wanted or peer_id is None:
            continue
        if protected and not include_protected:
            continue
        if peer_id not in seen:
            seen.add(peer_id)
            out.append(peer_id)
    return out


def census_counts(classified):
    """Counts re-derived from classified records:
    {'counts': {all 10 keys, bot = aggregate}, 'primary_counts':
    {9 keys}, 'protected_counts': {10 keys}, 'deletable_counts':
    {10 keys}, 'type_totals': {channel/group/bot/pv},
    'census_total': int, 'excluded_count': int,
    'protected_count': int, 'deletable_total': int}.
    Census counts include protected dialogs; deletable counts are
    what a cleanup button can actually remove."""
    primary = {key: 0 for key in PRIMARY_CATEGORY_ORDER}
    protected_counts = {key: 0 for key in PRIMARY_CATEGORY_ORDER}
    excluded = 0
    for item in classified or []:
        category, _dtype, protected, _peer = \
            _record_category_type(item)
        if category == "bot":            # legacy Edit 52 record
            category = "normal_bot"
        if category is None:
            excluded += 1
            continue
        if category not in primary:
            raise ValueError("unknown category: %r" % (category,))
        primary[category] += 1
        if protected:
            protected_counts[category] += 1

    def with_aggregate(per_primary):
        out = {}
        for key in CATEGORY_ORDER:
            if key in AGGREGATE_CATEGORIES:
                out[key] = sum(per_primary[sub]
                               for sub in AGGREGATE_CATEGORIES[key])
            else:
                out[key] = per_primary[key]
        return out

    deletable_primary = {key: primary[key] - protected_counts[key]
                         for key in PRIMARY_CATEGORY_ORDER}
    return {
        "counts": with_aggregate(primary),
        "primary_counts": primary,
        "protected_counts": with_aggregate(protected_counts),
        "deletable_counts": with_aggregate(deletable_primary),
        "type_totals": {
            dtype: sum(primary[key] for key in keys)
            for dtype, keys in TYPE_CATEGORIES.items()},
        "census_total": sum(primary.values()),
        "excluded_count": excluded,
        "protected_count": sum(protected_counts.values()),
        "deletable_total": sum(deletable_primary.values()),
    }


def verify_census(classified, total_dialogs=None, strict=True):
    """Double-check a classified list: re-derive every count from
    the records and assert the census arithmetic.

    Checks: every known-type record has a primary category of its
    own type; unknown-type records have none; no record stores the
    aggregate 'bot' as its category (that is how double-counts
    sneak in); no peer id appears twice; per-type category sums
    equal the per-type record totals; primary counts sum to the
    census total; census + excluded == total_dialogs (when given,
    else the list length).

    Returns a report dict {'ok', 'errors', 'total_dialogs',
    'census_total', 'excluded_count', 'counts', 'primary_counts',
    'type_totals', 'protected_count', 'deletable_total',
    'missing_peer_id_count', 'checks'}.  With strict=True (the
    default) any inconsistency raises ValueError instead of
    returning ok=False — a wrong census must never render quietly.
    """
    classified = list(classified or [])
    errors = []
    type_records = {dtype: 0 for dtype in DIALOG_TYPES}
    seen_peers = {}
    missing_peer_ids = 0
    for index, item in enumerate(classified):
        category, dtype, _protected, peer_id = \
            _record_category_type(item)
        if peer_id is None:
            if category is not None:
                missing_peer_ids += 1
        elif peer_id in seen_peers:
            errors.append(
                "duplicate peer_id %r (records %d and %d)"
                % (peer_id, seen_peers[peer_id], index))
        else:
            seen_peers[peer_id] = index
        if category == "bot":
            errors.append(
                "record %d stores aggregate category 'bot'; "
                "use porn_bot/normal_bot" % index)
            continue
        if category is not None and category not in CATEGORY_TYPE:
            errors.append("record %d has unknown category %r"
                          % (index, category))
            continue
        if dtype in type_records:
            type_records[dtype] += 1
            if category is None:
                errors.append(
                    "record %d is type %r but has no category"
                    % (index, dtype))
            elif CATEGORY_TYPE[category] != dtype:
                errors.append(
                    "record %d is type %r but category %r is %r"
                    % (index, dtype, category,
                       CATEGORY_TYPE[category]))
        elif category is not None:
            errors.append(
                "record %d is type %r but has category %r"
                % (index, dtype, category))

    try:
        derived = census_counts(
            [item for item in classified
             if _record_category_type(item)[0] != "bot"])
    except ValueError as exc:
        derived = None
        errors.append(str(exc))

    if total_dialogs is None:
        total_dialogs = len(classified)
    checks = {}
    if derived is not None:
        checks["type_sums"] = all(
            derived["type_totals"][dtype] == type_records[dtype]
            for dtype in DIALOG_TYPES)
        if not checks["type_sums"]:
            errors.append(
                "per-type category sums %r != per-type record "
                "totals %r" % (derived["type_totals"], type_records))
        checks["primary_sum"] = (
            sum(derived["primary_counts"].values())
            == derived["census_total"])
        checks["aggregate_bot"] = (
            derived["counts"]["bot"]
            == derived["counts"]["porn_bot"]
            + derived["counts"]["normal_bot"]
            == derived["type_totals"]["bot"])
        checks["reconciles"] = (
            derived["census_total"] + derived["excluded_count"]
            == total_dialogs == len(classified))
        if not checks["reconciles"]:
            errors.append(
                "census %d + excluded %d != total_dialogs %r "
                "(%d records)" % (derived["census_total"],
                                  derived["excluded_count"],
                                  total_dialogs, len(classified)))

    report = {
        "ok": not errors,
        "errors": errors,
        "total_dialogs": total_dialogs,
        "census_total": derived["census_total"] if derived else 0,
        "excluded_count": derived["excluded_count"] if derived else 0,
        "counts": derived["counts"] if derived else {},
        "primary_counts": derived["primary_counts"] if derived else {},
        "type_totals": derived["type_totals"] if derived else {},
        "protected_count": derived["protected_count"] if derived else 0,
        "deletable_total": derived["deletable_total"] if derived else 0,
        "missing_peer_id_count": missing_peer_ids,
        "checks": checks,
    }
    if errors and strict:
        raise ValueError("census verify failed: " + "; ".join(errors))
    return report


def build_scan(dialogs, now=None):
    """Full scan result for the panel, derived from one classify
    pass plus a verify pass.  JSON-serializable (peer ids are ints).

        {'categories': {primary key: [deletable peer ids]},
         'aggregate_categories': {'bot': [deletable peer ids]},
         'counts': {10 keys, census incl. protected, bot=aggregate},
         'deletable_counts': {10 keys}, 'protected_counts': {10},
         'protected': [peer ids], 'total': deletable primary sum,
         'census_total': classified dialogs,
         'total_dialogs': every dialog seen,
         'excluded_count': unknown-kind dialogs,
         'type_totals': {'channel','group','bot','pv'},
         'verify': verify_census report, 'ts': epoch int}

    'categories' holds PRIMARY keys only, so «پاکسازی کامل» over
    categories.values() can never process a bot twice; the بات ها
    button uses aggregate_categories['bot'].  Display the census
    from 'counts' (protected included) and label cleanup buttons
    with 'deletable_counts' so a button never promises to remove a
    protected chat.  Check scan['verify']['ok'] before rendering:
    build_scan itself does not raise on a failed verify, so the
    caller can show an error instead of hanging on loading.
    """
    dialogs = list(dialogs or [])
    now_epoch = _epoch(now)
    records = classify_many(dialogs, now=now_epoch)
    report = verify_census(records, total_dialogs=len(dialogs),
                           strict=False)
    derived = census_counts(records)
    categories = {key: category_peer_ids(records, key)
                  for key in PRIMARY_CATEGORY_ORDER}
    return {
        "categories": categories,
        "aggregate_categories": {
            key: category_peer_ids(records, key)
            for key in AGGREGATE_CATEGORIES},
        "counts": derived["counts"],
        "deletable_counts": derived["deletable_counts"],
        "protected_counts": derived["protected_counts"],
        "protected": [r["peer_id"] for r in records
                      if r["protected"] and r["peer_id"] is not None],
        "total": derived["deletable_total"],
        "census_total": derived["census_total"],
        "total_dialogs": len(dialogs),
        "excluded_count": derived["excluded_count"],
        "type_totals": derived["type_totals"],
        "verify": report,
        "ts": int(now_epoch),
    }


# ------------------------------------------------------------------
# Summary + button labels
# ------------------------------------------------------------------

def _iter_classified(classified):
    """Yield (category, protected) from any accepted summarize input:
    classify_dialog tuples, classify_many records, bare category
    strings, or a {category: count-or-iterable} mapping."""
    if classified is None:
        return
    if isinstance(classified, dict):
        for key, value in classified.items():
            if isinstance(value, int) and not isinstance(value, bool):
                for _ in range(value):
                    yield (key, False)
            else:
                for item in value or []:
                    if isinstance(item, dict):
                        yield (key, bool(item.get("protected")))
                    else:
                        yield (key, False)
        return
    for item in classified:
        if item is None:
            continue
        category, _dtype, protected, _peer = \
            _record_category_type(item)
        yield (category, protected)


def summarize(classified):
    """Ordered per-category summary for the panel.

    Input: iterable of classify_dialog results / classify_many
    records / category strings, or a {category: count} mapping of
    PRIMARY counts.  None entries (unbucketable dialogs) are
    skipped; an unknown category raises ValueError so caller bugs
    surface instead of silently vanishing.

    Legacy Edit 52 input: a bare 'bot' entry meant non-porn bot, so
    it is read as normal_bot.  A mapping that contains 'bot'
    TOGETHER with BOTH porn_bot and normal_bot is read as census
    counts (bot = aggregate, as build_scan()['counts'] produces)
    and the aggregate is validated, not added — either way bots
    are never double-counted.  Do not pass build_scan()['counts']
    here expecting protected counts; use census_counts()/
    build_scan() for that.

    Returns (rows, total): rows always has all 10 categories in
    panel order — filter count==0 in the UI if empty buttons should
    hide — each {'key', 'label', 'count', 'protected_count',
    'deletable_count', 'style', 'type', 'aggregate'} with style
    'danger' when count > 100 else 'success'.  The بات ها row is
    the aggregate (porn_bot + normal_bot, aggregate=True).  total
    is the PRIMARY sum (aggregate excluded), protected included;
    sum deletable_count over primary rows for the cleanup size.
    """
    counts = {key: 0 for key in PRIMARY_CATEGORY_ORDER}
    protected_counts = {key: 0 for key in PRIMARY_CATEGORY_ORDER}
    aggregate_bot = None
    if isinstance(classified, dict) and "bot" in classified and (
            "porn_bot" in classified and "normal_bot" in classified):
        aggregate_bot = classified["bot"]
        classified = {key: value for key, value in classified.items()
                      if key != "bot"}
    for category, protected in _iter_classified(classified):
        if category is None:
            continue
        if category == "bot":            # legacy Edit 52 entry
            category = "normal_bot"
        if category not in counts:
            raise ValueError("unknown category: %r" % (category,))
        counts[category] += 1
        if protected:
            protected_counts[category] += 1
    if aggregate_bot is not None:
        expected = counts["porn_bot"] + counts["normal_bot"]
        given = aggregate_bot if isinstance(aggregate_bot, int) \
            else len(aggregate_bot or [])
        if given != expected:
            raise ValueError(
                "aggregate bot count %r != porn_bot + normal_bot %r"
                % (given, expected))
    rows = []
    for key, label in CATEGORIES:
        if key in AGGREGATE_CATEGORIES:
            subs = AGGREGATE_CATEGORIES[key]
            count = sum(counts[sub] for sub in subs)
            protected = sum(protected_counts[sub] for sub in subs)
            dtype = "bot"
        else:
            count = counts[key]
            protected = protected_counts[key]
            dtype = CATEGORY_TYPE[key]
        rows.append({
            "key": key,
            "label": label,
            "count": count,
            "protected_count": protected,
            "deletable_count": count - protected,
            "style": "danger" if count > DANGER_COUNT else "success",
            "type": dtype,
            "aggregate": key in AGGREGATE_CATEGORIES,
        })
    return (rows, sum(counts.values()))


def cleanup_button_label(key, count):
    """«پاکسازی <label> (<count>)» for one category (including the
    aggregate 'bot' = بات ها); key 'total' (or 'all'/None) gives
    the «پاکسازی کامل (<total>)» button.  Pass deletable_count if
    protected chats are excluded, and the primary total (never a
    sum that includes the بات ها aggregate) for 'total'."""
    if key in (None, "total", "all"):
        return "پاکسازی کامل (%d)" % int(count)
    if key not in CATEGORY_LABELS:
        raise ValueError("unknown category: %r" % (key,))
    return "پاکسازی %s (%d)" % (CATEGORY_LABELS[key], int(count))


def total_button_label(total):
    return cleanup_button_label("total", total)
