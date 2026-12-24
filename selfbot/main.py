#!/usr/bin/env python3
"""Self attacker (سلف اتکر) — Telethon MTProto user client.

Runs next to the PHP webhook bot in the same Railway container and
acts as Ali's own Telegram account. The PHP panel cannot do any of
this (a Bot API bot cannot log in as a user, write to Saved Messages,
or promote bots) — this process is the part that can.

Login is driven from the mini app (phone -> code -> 2FA password):
the PHP side writes one row to self_login; this process polls it.
- code_requested -> send_code_request -> code_sent
- verifying       -> sign_in(code) -> active | needs_password
- verifying_password -> sign_in(password) -> active | failed
On a fresh login it sends a welcome message to Saved Messages and
starts watching Ali's OWN outgoing messages in EVERY chat for the
commands (Edit 29 — they used to work only in Saved Messages).
Every command is answered with a REPLY to the message that used it.

Commands (see COMMANDS_TEXT): پنل / راهنما (the command list),
پینگ (the ping as a number, in ms), نصب اتکرها [N] (promotes, in
the set spam group, the main bot full admin then the relay bots in
Tokens list order message-only, 3s apart; no number = all relays),
ساعت روشن/خاموش (Tehran clock next to the account name, updated
every minute), ریسنت روشن/خاموش (deleted PV messages are saved to
Saved Messages), دانلود <link> (fetch a linked message — video
messages and timed photos included — and save it to Saved Messages).

The clock and recent flags live in selfbot_state; deleted-message
evidence is cached in selfbot_recent (text in the DB, media files
under <db-dir>/selfbot_cache, pruned to 500 rows / 7 days).

The session string lives in self_accounts (same /data volume as the
PHP bot) — never in git. TELETHON_API_ID / TELETHON_API_HASH come
from the container env (Railway variables) or from the mini app
(masked inputs, stored in self_login) — see get_api_creds().
Without them the mini app login asks for them first.
"""

import asyncio
import base64
import datetime
import hashlib
import hmac
import mimetypes
import html
import json
import os
import random
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# Edit 102 RAM (983MB/1GB, 7 selves + helper + PHP): heavy
# imports are LAZY. helper.py imports this module for state/DB
# code, so every module-level import here also sat in the
# helper's RSS forever — telethon+requests+curl_cffi+ai+gfw
# were ~half the helper process for code it never calls.
# requests (Edit 39, gfwdev Shorts JSON only) loads on first
# use; tests may still monkeypatch main.requests to stub it.
requests = None
_requests_tried102 = False


def _load_requests102():
    global requests, _requests_tried102
    if requests is not None or _requests_tried102:
        return requests
    _requests_tried102 = True
    try:
        import requests as _r102
        requests = _r102
    except ImportError:  # urllib is the fallback
        requests = None
    return requests


# Edit 41 — curl-cffi lets yt-dlp impersonate Chrome. Only its
# PRESENCE matters here (yt-dlp loads it in its own process);
# find_spec checks that without importing the native lib.
import importlib.util as _ilu102  # noqa: E402
_HAS_CURL_CFFI = _ilu102.find_spec("curl_cffi") is not None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


class _LazyModule102:
    """Import-on-first-attribute module proxy (ai/gfw tools are
    used minutes a day; their code need not sit in 8 processes
    forever). except-clauses (_gfw69.GfwError) resolve the real
    class on first use, same as a direct import would."""

    def __init__(self, name):
        object.__setattr__(self, "_name102", name)
        object.__setattr__(self, "_mod102", None)

    def _load102(self):
        mod = object.__getattribute__(self, "_mod102")
        if mod is None:
            import importlib
            mod = importlib.import_module(
                object.__getattribute__(self, "_name102"))
            object.__setattr__(self, "_mod102", mod)
        return mod

    def __getattr__(self, item):
        return getattr(self._load102(), item)


_ai61 = _LazyModule102("ai_assistant")
_gfw69 = _LazyModule102("gfw_ai")
from util import (  # noqa: E402
    CHAT_FORMAT_COMMANDS,
    clean_session_string,
    CLOCK_FONTS,
    clock_font_label,
    CURRENCIES,
    CURRENCY_KEYS,
    DELETE_MAX,
    find_media_link,
    font_index_for_minute,
    format_change_card,
    format_price_card,
    format_toman,
    FUN_BEST,
    FUN_COMMANDS,
    FUN_EMOJIS,
    format_duration_fa,
    format_file_size,
    GROUP_GUARD_COMMANDS,
    GROUP_GUARD_KEYS,
    is_confirm_button,
    is_guide_command,
    is_panel_command,
    is_ping_command,
    is_reaction_button,
    is_shorts_url,
    MANAGER_COMMANDS,
    normalize_phone,
    normalize_shorts_url,
    parse_autoclicker_command,
    parse_bio_clock_command,
    parse_chat_command,
    parse_clock_command,
    parse_command,
    parse_currency_feed,
    parse_currency_selection,
    parse_delete_helper_command,
    parse_duration_seconds,
    parse_edit54_command,
    parse_download_command,
    parse_downloader_command,
    parse_enemy_command,
    parse_font_bio_clock_command,
    parse_font_clock_command,
    parse_game_command,
    parse_group_command,
    parse_install_command,
    parse_manager_command,
    parse_message_link,
    parse_font_selection,
    parse_misc_command,
    parse_panel_spam_count,
    parse_proxy_command,
    parse_recent_command,
    parse_save_command,
    parse_set_helper_command,
    parse_spam_command,
    parse_timer_seconds,
    parse_update_command,
    parse_video_link_command,
    presence_exclusivity,
    PRESENCE_COMMANDS,
    resolve_short_media_link,
    resolve_uptime_start,
    sanitize_dl_filename,
    seconds_until_next_minute,
    TEHRAN_OFFSET,
    strip_bio_clock_prefix,
    strip_clock_suffix,
    style_clock_digits,
    tehran_hhmm,
    tehran_stamp,
    tehran_weekday_date_fa,
    tehran_weekday_fa,
    to_persian_digits,
    valid_session_string,
    VIDEO_LINK_MAX_BYTES,
)

# Edit 102 RAM: Telethon classes are lazy proxies — importing
# telethon at module level put its whole TL schema in the
# HELPER process too (helper imports main for DB/state code
# and never speaks MTProto). A self loads telethon on first
# client/exception use; the helper never does. Proxies keep
# every existing use site unchanged: calling constructs the
# real class, isinstance/except resolve the real class.
class _LazyClass102:
    def __init__(self, module, attr):
        object.__setattr__(self, "_m102", module)
        object.__setattr__(self, "_a102", attr)
        object.__setattr__(self, "_real102", None)

    def _load102(self):
        real = object.__getattribute__(self, "_real102")
        if real is None:
            import importlib
            real = getattr(importlib.import_module(
                object.__getattribute__(self, "_m102")),
                object.__getattribute__(self, "_a102"))
            object.__setattr__(self, "_real102", real)
        return real

    def __call__(self, *a, **k):
        # First real use (client creation in a self): swap ALL
        # lazy globals for the real classes, so except-clauses
        # (except FloodWaitError) see real exception classes —
        # a proxy instance cannot be caught. The helper never
        # calls any of these, so it never loads telethon.
        _activate_telethon102()
        return self._load102()(*a, **k)

    def __instancecheck__(self, obj):
        return isinstance(obj, self._load102())

    def __subclasscheck__(self, cls):
        return issubclass(cls, self._load102())

    def __getattr__(self, item):
        return getattr(self._load102(), item)


class _LazyEvents102:
    """telethon.events proxy (events.NewMessage(...) etc.)."""

    def __getattr__(self, item):
        _activate_telethon102()
        import importlib
        return getattr(importlib.import_module("telethon"),
                       "events").__getattribute__(item)


_telethon_active102 = False


def _activate_telethon102():
    global _telethon_active102
    if _telethon_active102:
        return
    _telethon_active102 = True
    for _name102, _val102 in list(globals().items()):
        if isinstance(_val102, _LazyClass102):
            try:
                globals()[_name102] = _val102._load102()
            except Exception:
                pass


events = _LazyEvents102()
TelegramClient = _LazyClass102("telethon", "TelegramClient")
AuthKeyDuplicatedError = _LazyClass102("telethon.errors", "AuthKeyDuplicatedError")
AuthKeyUnregisteredError = _LazyClass102("telethon.errors", "AuthKeyUnregisteredError")
ChatAdminRequiredError = _LazyClass102("telethon.errors", "ChatAdminRequiredError")
FloodWaitError = _LazyClass102("telethon.errors", "FloodWaitError")
PhoneCodeExpiredError = _LazyClass102("telethon.errors", "PhoneCodeExpiredError")
PhoneCodeInvalidError = _LazyClass102("telethon.errors", "PhoneCodeInvalidError")
SendCodeUnavailableError = _LazyClass102("telethon.errors", "SendCodeUnavailableError")
SessionPasswordNeededError = _LazyClass102("telethon.errors", "SessionPasswordNeededError")
UserNotParticipantError = _LazyClass102("telethon.errors", "UserNotParticipantError")
StringSession = _LazyClass102("telethon.sessions", "StringSession")
PingRequest = _LazyClass102("telethon.tl.functions", "PingRequest")
DeleteAccountRequest = _LazyClass102("telethon.tl.functions.account", "DeleteAccountRequest")
GetPasswordRequest = _LazyClass102("telethon.tl.functions.account", "GetPasswordRequest")
GetPrivacyRequest = _LazyClass102("telethon.tl.functions.account", "GetPrivacyRequest")
SetPrivacyRequest = _LazyClass102("telethon.tl.functions.account", "SetPrivacyRequest")
UpdateProfileRequest = _LazyClass102("telethon.tl.functions.account", "UpdateProfileRequest")
UpdateStatusRequest = _LazyClass102("telethon.tl.functions.account", "UpdateStatusRequest")
BlockRequest = _LazyClass102("telethon.tl.functions.contacts", "BlockRequest")
GetContactsRequest = _LazyClass102("telethon.tl.functions.contacts", "GetContactsRequest")
UnblockRequest = _LazyClass102("telethon.tl.functions.contacts", "UnblockRequest")
ChannelDeleteMessagesRequest = _LazyClass102("telethon.tl.functions.channels", "DeleteMessagesRequest")
EditAdminRequest = _LazyClass102("telethon.tl.functions.channels", "EditAdminRequest")
EditBannedRequest = _LazyClass102("telethon.tl.functions.channels", "EditBannedRequest")
InviteToChannelRequest = _LazyClass102("telethon.tl.functions.channels", "InviteToChannelRequest")
LeaveChannelRequest = _LazyClass102("telethon.tl.functions.channels", "LeaveChannelRequest")
AddChatUserRequest = _LazyClass102("telethon.tl.functions.messages", "AddChatUserRequest")
MessageDeleteMessagesRequest = _LazyClass102("telethon.tl.functions.messages", "DeleteMessagesRequest")
MessageGetMessagesRequest = _LazyClass102("telethon.tl.functions.messages", "GetMessagesRequest")
DeleteHistoryRequest = _LazyClass102("telethon.tl.functions.messages", "DeleteHistoryRequest")
ForwardMessagesRequest = _LazyClass102("telethon.tl.functions.messages", "ForwardMessagesRequest")
SetTypingRequest = _LazyClass102("telethon.tl.functions.messages", "SetTypingRequest")
UpdatePinnedMessageRequest = _LazyClass102("telethon.tl.functions.messages", "UpdatePinnedMessageRequest")
GetFullUserRequest = _LazyClass102("telethon.tl.functions.users", "GetFullUserRequest")
AuthSendCodeRequest = _LazyClass102("telethon.tl.functions.auth", "SendCodeRequest")
ChatAdminRights = _LazyClass102("telethon.tl.types", "ChatAdminRights")
ChatBannedRights = _LazyClass102("telethon.tl.types", "ChatBannedRights")
CodeSettings = _LazyClass102("telethon.tl.types", "CodeSettings")
DocumentAttributeAnimated = _LazyClass102("telethon.tl.types", "DocumentAttributeAnimated")
DocumentAttributeSticker = _LazyClass102("telethon.tl.types", "DocumentAttributeSticker")
InputPrivacyKeyStatusTimestamp = _LazyClass102("telethon.tl.types", "InputPrivacyKeyStatusTimestamp")
InputChannel = _LazyClass102("telethon.tl.types", "InputChannel")
InputPrivacyValueAllowAll = _LazyClass102("telethon.tl.types", "InputPrivacyValueAllowAll")
InputPrivacyValueAllowChatParticipants = _LazyClass102("telethon.tl.types", "InputPrivacyValueAllowChatParticipants")
InputPrivacyValueAllowContacts = _LazyClass102("telethon.tl.types", "InputPrivacyValueAllowContacts")
InputPrivacyValueAllowPremium = _LazyClass102("telethon.tl.types", "InputPrivacyValueAllowPremium")
InputPrivacyValueAllowUsers = _LazyClass102("telethon.tl.types", "InputPrivacyValueAllowUsers")
InputPrivacyValueDisallowAll = _LazyClass102("telethon.tl.types", "InputPrivacyValueDisallowAll")
InputPrivacyValueDisallowChatParticipants = _LazyClass102("telethon.tl.types", "InputPrivacyValueDisallowChatParticipants")
InputPrivacyValueDisallowContacts = _LazyClass102("telethon.tl.types", "InputPrivacyValueDisallowContacts")
InputPeerChannel = _LazyClass102("telethon.tl.types", "InputPeerChannel")
InputPeerChat = _LazyClass102("telethon.tl.types", "InputPeerChat")
InputPeerSelf = _LazyClass102("telethon.tl.types", "InputPeerSelf")
InputPeerUser = _LazyClass102("telethon.tl.types", "InputPeerUser")
InputPrivacyValueDisallowUsers = _LazyClass102("telethon.tl.types", "InputPrivacyValueDisallowUsers")
InputUser = _LazyClass102("telethon.tl.types", "InputUser")
InputMediaDice = _LazyClass102("telethon.tl.types", "InputMediaDice")
InputStickerSetEmpty = _LazyClass102("telethon.tl.types", "InputStickerSetEmpty")
SendMessageGamePlayAction = _LazyClass102("telethon.tl.types", "SendMessageGamePlayAction")
SendMessageTypingAction = _LazyClass102("telethon.tl.types", "SendMessageTypingAction")
SendMessageUploadVideoAction = _LazyClass102("telethon.tl.types", "SendMessageUploadVideoAction")
UserStatusOffline = _LazyClass102("telethon.tl.types", "UserStatusOffline")
UserStatusOnline = _LazyClass102("telethon.tl.types", "UserStatusOnline")


DB_PATH = os.environ.get("DB_PATH", "/data/attack.db")
if not os.path.exists(DB_PATH):
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "attack.db")
# Edit 33 (self-maker): the MAIN db holds the shared PHP-bot data
# (bot_tokens, scheduler, enemy_texts, selfbot_accounts). A
# subscriber's process uses its OWN db file for its state (session,
# login, clock, recent, enemies, managers) and reads the shared data
# from MAIN_DB_PATH. For Ali's own process both are the same file.
MAIN_DB_PATH = os.environ.get("MAIN_DB_PATH", "") or DB_PATH
OWNER_ID = 8966326173  # Ali (Rudi @YVYRUDI) — the main owner (same as config.php OWNER_ID)
# Edit 50 — the hardcoded admins, mirroring security.php
# getStaticAdminIds() exactly (OWNER_ID appears in both lists
# there too). Used with the DB owners/admins tables to decide who
# may see the Railway trial numbers in مشخصات.
STATIC_ADMIN_IDS = frozenset((
    OWNER_ID,
    8280083249,
    8182242056,
    8966326173,
    8507731793,
    7167723099,
))
# The account this process acts as: Ali by default; a subscriber's
# subprocess is started with SELFBOT_OWNER_ID=<their Telegram id>.
SELFBOT_OWNER_ID = int(os.environ.get("SELFBOT_OWNER_ID", str(OWNER_ID)) or OWNER_ID)
MAIN_BOT_ID = 9165375223  # teror6449bot — the "اتکر اصلی" (same as config.php BOT_ID)
MAIN_BOT_USERNAME = "teror6449bot"
POLL_SECONDS = 5
HEARTBEAT_SECONDS = 30
SPAM_BATCH = 5  # normal spam rests 2s after every 5 messages
SPAM_REST_SECONDS = 2.0
# Edit 42 — the helper panel (glass menu): the self polls the
# helper_actions queue this often for panel-driven work. Edit 47 —
# 2s -> 0.5s: the home<->menu swaps (گزینه ها / بازگشت) and
# بستن پنل run through this queue, and at 2s the tap felt dead.
# The poll is one indexed SELECT per process (owner + subscribers)
# on the local SQLite file — 0.5s is still negligible load.
HELPER_ACTION_POLL_SECONDS = 0.5
# Edit 70 — پنل must ALWAYS answer. Root cause of Ali's
# «پنل 3 بار زدم نیومد، پینگ کار کرد»: پنل is the only command
# serialized behind a per-account summon lock + a per-chat
# task chain, and several legs inside it were UNBOUNDED
# Telethon calls (get_input_chat, get_entity in
# _resolve_chat_entity, get_messages in _record_panel /
# _delete_panel_message). One hung leg (or a hung panel
# menu/home swap holding the lock) ate that پنل AND every
# later پنل queued behind it, with no deadline and no
# fallback — while پینگ, which takes no lock and answers via
# the bounded helper-inline path, worked between them. Now:
# every leg is bounded, the whole summon has a deadline, the
# lock wait is bounded and a stale lock holder is cancelled,
# and any timeout returns False so dispatch sends the text
# panel instead of silence.
PANEL_SUMMON_TIMEOUT = 30.0   # whole typed-پنل summon
PANEL_LOCK_WAIT = 12.0        # waiting for the summon lock
PANEL_LEG_TIMEOUT = 5.0       # one Telethon leg inside it
# Edit 77 — پنل still sometimes died silently. Log evidence:
# «panel failed ConnectionError Cannot send requests while
# disconnected» and entity resolve «PeerUser not found». The
# summon never checked is_connected() (the run loop only
# re-checks every 30s), so a dropped client failed every leg
# AND the text fallback reply, which rides the same client —
# silence. And _resolve_chat_entity only tried get_entity for
# a bare POSITIVE id, returning the raw id on failure (and
# always for groups/channels), so inline_query/click raised
# «Could not find the input entity for PeerUser(...)». Now:
# reconnect the EXISTING client before summoning (same session
# + entity cache; a fresh client would lose the cache and make
# PeerUser worse), resolve via get_input_entity -> get_entity
# -> dialogs search (access_hash-bearing peer or nothing),
# retry the summon ONCE on a disconnected/entity failure
# (pre-click failures only — a click timeout is ambiguous and
# never retried), and the text fallback reconnects + sends via
# the resolved entity instead of dying with the same error.
PANEL_RECONNECT_TIMEOUT = 10.0  # client.connect() before summon
PANEL_DIALOGS_LIMIT = 200       # dialogs searched for the peer


def _panel_is_disconnected_error(e):
    """True for Telethon's disconnected-client failure (the
    Edit 77 log line), however it surfaces."""
    if isinstance(e, ConnectionError):
        return True
    text = str(e or "").lower()
    return ("cannot send requests while disconnected" in text
            or "client is disconnected" in text
            or type(e).__name__ in (
                "ConnectionError", "DisconnectedError"))


def _panel_is_entity_error(e):
    """True for Telethon's uncached-peer failure («Could not
    find the input entity for PeerUser(user_id=...)»)."""
    text = str(e or "").lower()
    return ("could not find the input entity" in text
            or "cannot find any entity" in text
            or "peeruser" in text or "peerchannel" in text
            or "peerchat" in text
            or ("no user has" in text and "as username" in text))


def _err_detail101(e):
    """Edit 101: type + message (repr when message empty), capped.
    «inline query failed» with no detail was undebuggable."""
    try:
        text = str(e or "").strip() or repr(e)
    except Exception:
        text = "?"
    return ("%s: %s" % (type(e).__name__, text))[:300]


def _panel_fail_reason(e):
    """Classify a summon-leg failure for the retry decision:
    'disconnected' / 'entity' are retryable (nothing was
    clicked into the chat yet, or the click request was never
    sent); everything else is not."""
    if _panel_is_disconnected_error(e):
        return "disconnected"
    if _panel_is_entity_error(e):
        return "entity"
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return "timeout"
    return "error"
PANEL_SPAM_MIN_COUNT = 5  # a panel spam sends 5..1000 messages
PANEL_SPAM_MAX_COUNT = 1000
CACHE_MAX_ROWS = 300  # recent cache: at most 500 messages / 7 days
CACHE_MAX_AGE = 3 * 24 * 3600
# Edit 38 — the per-file arrival cap is 500 MB now (it was 50 MB:
# a 400 MB video was skipped at arrival, so on deletion there was
# no file to send — a deleted message cannot be fetched afterwards).
# Edit 60 — a 500 MB per-file recent cap on a 500 MB volume was the
# outage: one big arrival download filled the disk (webhook 500
# «database or disk is full»). Recent media is now capped well
# under the volume and checked against ACTUAL free space first.
MEDIA_MAX_BYTES = 100 * 1024 * 1024
# Edit 38 — the cache dir shares the Railway volume with the DB and
# the dl/ files. Edit 52 — the volume is only 500 MB TOTAL (verified
# on the dashboard: 301 MB used, Errno 28 still firing), so every cap
# is sized to the real volume now: recent caches together <= 120 MB,
# dl/ <= 150 MB, 40 MB reserve — DBs + temp downloads keep the rest.
# ensure_storage_space also works off the ACTUAL free bytes
# (shutil.disk_usage/statvfs), evicting oldest dl/recent until the
# incoming file fits, so a big conversion frees its own room.
CACHE_MAX_BYTES = 80 * 1024 * 1024
# Edit 38 — how long on_deleted waits for a still-running arrival
# download before deciding the media is unrecoverable (a 400-500 MB
# arrival download at Railway speed takes minutes; the wait is
# bounded so a stuck download cannot hang the handler forever).
ON_DELETED_WAIT_SECONDS = 300
# Edit 52 — dl/ retention: 6 HOURS for normal users, 24 HOURS for
# the main owner (Ali: «هفت روز زیاده»). The owner of each file is
# ledgered at conversion time (dl_ledger in the main db state);
# files with no ledger entry (pre-Edit-52) get the 6h rule.
DL_RETENTION_SECONDS = 2 * 3600
DL_RETENTION_OWNER_SECONDS = 6 * 3600
# Edit 51 — the /data volume filled up («No space left on device» on
# a 282 MB conversion): dl/ had NO total cap and every account's
# recent cache had its own 2 GB cap, so owner + subscribers could
# jointly blow the volume. Now dl/ is capped in total (oldest links
# first), ALL recent caches together are capped, stale temp files
# are swept, and a conversion first cleans up / evicts oldest files
# until the file fits with headroom — the volume self-heals.
# Edit 52 — caps sized to the real 500 MB volume (see above).
DL_MAX_BYTES = 100 * 1024 * 1024
CACHE_GLOBAL_MAX_BYTES = 80 * 1024 * 1024
STORAGE_RESERVE_BYTES = 40 * 1024 * 1024
TEMP_MAX_AGE_SECONDS = 900
# Edit 105 — Ali asked for the manual پاکسازی فضای ذخیره on a
# 30-minute timer. Protect only the last 2 minutes (in-flight
# download/panel temp); everything older disposable goes.
AUTO_WIPE105_INTERVAL_SECONDS = 900  # Edit 114: wipe junk every 15m
AUTO_WIPE105_PROTECT_SECONDS = 120
# Edit 60 — emergency headroom: cleanup evicts oldest dl/cache
# until at least this much of the volume is free again, so DB
# writes (webhook dedupe, state, sessions) never hit a full disk.
EMERGENCY_MIN_FREE_BYTES = 100 * 1024 * 1024
EMERGENCY_FREE_TARGET_BYTES = 160 * 1024 * 1024
# Edit 38 — a restart keeps the stored uptime start when the last
# heartbeat was this recent (a deploy restart is ~1-2 min).
UPTIME_RESTART_WINDOW = 600
# Deleted-message evidence: media files next to the DB (on Railway
# that is /data/selfbot_cache, on the same volume as attack.db).
# A subscriber's db file (selfbot_<uid>.db) gets its own cache dir.
def cache_dir_for(db_path):
    d = os.path.dirname(os.path.abspath(db_path))
    base = os.path.basename(db_path)
    if base.startswith("selfbot_") and base.endswith(".db"):
        return os.path.join(d, "selfbot_cache_" + base[len("selfbot_"):-3])
    return os.path.join(d, "selfbot_cache")


CACHE_DIR = cache_dir_for(DB_PATH)

LOG_TAG = "[selfbot]" if SELFBOT_OWNER_ID == OWNER_ID else "[selfbot:%d]" % SELFBOT_OWNER_ID


def log(*a):
    print(LOG_TAG, *a, flush=True)


_DB_WAL_DONE96 = set()
_DB_WAL_LOCK96 = threading.Lock()


def db(path=None):
    conn = sqlite3.connect(path or DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        # Edit 61 — many processes share these files (owner,
        # subscribers, helper, PHP). Delete-journal mode made
        # every writer block every reader; a lease BEGIN
        # IMMEDIATE could then fail/timing-out and the waiter
        # logged "lease held" forever. WAL + busy_timeout lets
        # readers/writers coexist; autocheckpoint bounds -wal.
        # Edit 96 ROOT («پنل بالا نمیاد، دستورات کار نمیکنن»):
        # journal_mode=WAL on EVERY connection is a write-ish
        # operation that queues behind any active writer for up
        # to busy_timeout — and db() is called synchronously on
        # the event loop (get_state in every command handler),
        # so one locked DB wedged commands+panel together.
        # WAL is persistent in the file: set it once per path
        # per process; per-connection pragmas stay cheap.
        _key96 = os.path.abspath(path or DB_PATH)
        with _DB_WAL_LOCK96:
            _first96 = _key96 not in _DB_WAL_DONE96
            if _first96:
                _DB_WAL_DONE96.add(_key96)
        if _first96:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA wal_autocheckpoint=256")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-256")  # Edit 115: 256KB/conn
        conn.execute("PRAGMA temp_store=FILE")  # Edit 102: temp b-trees on disk, not RAM
    except Exception:
        pass
    return conn


def user_db_path(uid):
    """The per-user db file for a subscriber (<db-dir>/selfbot_<uid>.db)."""
    return os.path.join(
        os.path.dirname(os.path.abspath(MAIN_DB_PATH)), "selfbot_%d.db" % int(uid)
    )


def get_login_row(path=None):
    try:
        with db(path) as c:
            r = c.execute("SELECT * FROM self_login WHERE id = 1").fetchone()
            return dict(r) if r else None
    except Exception as e:  # table missing until setup_database runs
        log("login row read failed:", e)
        return None


def get_api_creds(path=None):
    """(api_id, api_hash). Ali's process: Railway env vars win,
    otherwise the values Ali entered in the mini app (masked inputs,
    stored in self_login). A SUBSCRIBER's process (Edit 34 — the
    shared pair): their own mini-app pair wins if they entered one,
    otherwise Ali's Railway env pair is used as the default, so a
    subscriber only has to enter their phone number and gets the
    code — the self fetches the api id/hash itself. Read at use time,
    not import time — the creds may arrive after this process started."""
    env_id = os.environ.get("TELETHON_API_ID", "") or ""
    env_hash = os.environ.get("TELETHON_API_HASH", "") or ""
    is_sub = SELFBOT_OWNER_ID != OWNER_ID
    if is_sub:
        row = get_login_row(path)
        if row and (row.get("api_id") or "") and (row.get("api_hash") or ""):
            try:
                return int(row.get("api_id") or 0), row.get("api_hash") or ""
            except (TypeError, ValueError):
                pass
        # No own pair — fall back to Ali's shared pair: the Railway
        # env vars first, then the pair Ali entered in the mini app
        # (stored in the main DB's self_login row — PHP skips the API
        # step on that basis, so Python must read it too, or a
        # subscriber whose pair lives only in the main DB would be
        # told they are configured while the process has no pair).
        if env_id and env_hash:
            return int(env_id), env_hash
        if MAIN_DB_PATH and MAIN_DB_PATH != (path or DB_PATH):
            row = get_login_row(MAIN_DB_PATH)
            if row and (row.get("api_id") or "") and (row.get("api_hash") or ""):
                try:
                    return int(row.get("api_id") or 0), row.get("api_hash") or ""
                except (TypeError, ValueError):
                    pass
        return 0, ""
    if env_id and env_hash:
        return int(env_id), env_hash
    row = get_login_row(path)
    if row:
        try:
            return int(row.get("api_id") or 0), row.get("api_hash") or ""
        except (TypeError, ValueError):
            return 0, ""
    return 0, ""


def set_login(state=None, path=None, **fields):
    # Two steps, not an UPSERT: the INSERT of an UPSERT only sets the
    # columns in its own VALUES list, so on a FRESH row every field
    # (e.g. the phone) was silently dropped and the login failed with
    # "invalid number". Ensure the row, then UPDATE it.
    try:
        with db(path) as c:
            now = int(time.time())
            c.execute(
                "INSERT OR IGNORE INTO self_login (id, state, updated_at) "
                "VALUES (1, 'idle', ?)",
                (now,),
            )
            cols = []
            vals = []
            if state is not None:
                cols.append("state = ?")
                vals.append(state)
            for k, v in fields.items():
                cols.append(k + " = ?")
                vals.append(v)
            # Edit 83: monotonic login_seq — sync must never
            # overwrite a newer login state (verifying -> stale
            # code_sent loop: «کد رو وارد می‌کنی باز کد می‌خواد»).
            try:
                c.execute("ALTER TABLE self_login ADD COLUMN "
                          "login_seq INTEGER DEFAULT 0")
            except Exception:
                pass
            cols.append("login_seq = COALESCE(login_seq,0) + 1")
            cols.append("updated_at = ?")
            vals.append(now)
            c.execute(
                "UPDATE self_login SET " + ", ".join(cols) + " WHERE id = 1",
                vals,
            )
    except Exception as e:
        log("login row write failed:", e)


def get_session(path=None):
    # There is only one self account, so any stored session is the one.
    try:
        with db(path) as c:
            r = c.execute(
                "SELECT session_string FROM self_accounts "
                "WHERE session_string != '' AND session_string IS NOT NULL LIMIT 1"
            ).fetchone()
            return r[0] if r else ""
    except Exception as e:
        log("session read failed:", e)
        return ""


def save_session(user_id, first_name, username, session_string, path=None):
    with db(path) as c:
        c.execute(
            "INSERT OR REPLACE INTO self_accounts "
            "(user_id, first_name, username, activated_at, session_string) "
            "VALUES (?, ?, ?, ?, ?)",
            (int(user_id), first_name or "", username or "", int(time.time()), session_string),
        )


def clear_session(path=None):
    try:
        with db(path) as c:
            c.execute("DELETE FROM self_accounts")
    except Exception as e:
        log("session clear failed:", e)


# Edit 86: AUTH_KEY_DUPLICATED / AUTH_KEY_UNREGISTERED is
# DEFINITIVE — the stored session is dead and every reconnect
# retry just logs «connect failed» forever (subs after the
# two-server overlap). It can surface at connect(), get_me() or
# sign_in(), not only around is_user_authorized() (which swallows
# RPC errors into False). Detect by type AND by name/message so
# wrapped/duplicated errors from any layer count.
_REVOKED_SESSION_MARKERS = (
    "AUTH_KEY_DUPLICATED", "AUTH_KEY_UNREGISTERED",
    "AuthKeyDuplicated", "AuthKeyUnregistered",
    "SESSION_REVOKED", "SessionRevoked",
)


def is_revoked_session_error(e):
    if isinstance(e, (AuthKeyDuplicatedError,
                      AuthKeyUnregisteredError)):
        return True
    text = type(e).__name__ + " " + str(e)
    return any(m in text for m in _REVOKED_SESSION_MARKERS)


def login_error_fa(e):
    """Edit 86: every login failure gets a clear Persian reason —
    never a silent loop or a generic dead end."""
    if isinstance(e, SendCodeUnavailableError) or \
            "SEND_CODE_UNAVAILABLE" in str(e) or \
            "all options" in str(e):
        return ("کد قبلاً فرستاده شده و ارسال دوباره ممکن نیست — "
                "همون کد رو وارد کن یا چند دقیقه صبر کن")
    if isinstance(e, PhoneCodeExpiredError):
        return "کد منقضی شده — دوباره ارسال کد رو بزن"
    if isinstance(e, PhoneCodeInvalidError):
        return "کد اشتباهه — دوباره چک کن"
    if isinstance(e, FloodWaitError):
        return ("تلگرام موقتاً محدود کرده — %d ثانیه دیگه "
                "دوباره تلاش کن" % int(getattr(e, "seconds", 60)))
    if is_revoked_session_error(e):
        return "سشن باطل شده — دوباره لاگین کن"
    return "ورود نشد — دوباره تلاش کن"


# Edit 49 — the single-instance lease (the 02:02 logout). During a
# Railway deploy the OLD and NEW containers overlap, and both used
# to connect the SAME Telethon session: Telegram then duplicates/
# revokes the auth key, one process saw "not authorized" and
# clear_session() DELETED the stored session — the user had to log
# in again with phone+code. The lease makes that impossible: one
# row in the account's OWN db (shared /data volume, so it works
# across containers), claimed atomically, renewed while running,
# taken over only after it expires (the holder died). A process
# that cannot claim it WAITS — it never connects the session.
SESSION_LEASE_TTL = 30  # Edit 61: renewed by a THREAD every 5s
LEASE_HEARTBEAT_STALE = 45  # holder silent this long = wedged/dead


def _ensure_lease_table(c):
    c.execute(
        "CREATE TABLE IF NOT EXISTS self_lease"
        "(id INTEGER PRIMARY KEY CHECK (id = 1), token TEXT, "
        "expires_at INTEGER, pid INTEGER, boot_id TEXT, "
        "heartbeat_at INTEGER)"
    )
    for col in ("pid INTEGER", "boot_id TEXT",
                "heartbeat_at INTEGER"):
        try:
            c.execute("ALTER TABLE self_lease ADD COLUMN " + col)
        except Exception:
            pass


def lease_info(path=None):
    """Current lease row as dict, or None. Never raises."""
    try:
        with db(path) as c:
            _ensure_lease_table(c)
            r = c.execute(
                "SELECT * FROM self_lease WHERE id = 1").fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("lease read failed:", e)
        return None


def _lease_holder_dead(row, uid=None, now=None):
    """Edit 61 — True when the recorded holder cannot be a live
    process in THIS container: boot id from a previous
    container, pid dead, pid recycled by a non-subscriber
    process, or heartbeat stale (renewal thread beats every
    5s; 45s of silence = wedged/deadlocked/disk-stuck).
    Legacy rows (no pid/boot/heartbeat, pre-61) fall back to
    expiry only — never steal a live legacy holder early."""
    now = int(time.time()) if now is None else int(now)
    if not row or not row.get("token"):
        return True
    boot = str(row.get("boot_id") or "")
    if boot and boot != _boot_id():
        # Edit 96 ROOT: a foreign boot_id is NOT proof of death
        # during a Railway deploy overlap — the OLD container
        # (different boot) is still connected with the SAME
        # session while the new one starts. Instant takeover
        # here connected the session twice -> AUTH_KEY_DUPLICATED
        # -> Telegram revoked it -> «پنل بالا نمیاد، دستورات کار
        # نمیکنن» until a manual re-login. A foreign holder is
        # dead only when its heartbeat is stale (renewal thread
        # beats every 5s) — otherwise wait for lease expiry.
        _beat96 = int(row.get("heartbeat_at") or 0)
        return bool(_beat96 and now - _beat96
                    > LEASE_HEARTBEAT_STALE)
    pid = int(row.get("pid") or 0)
    if pid and boot and boot == _boot_id():
        # Same container: the pid must be alive AND (for a
        # subscriber) really that account's self process.
        if uid is not None and int(uid) != OWNER_ID:
            if not _process_is_subscriber(pid, int(uid)):
                return True
        else:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
    beat = int(row.get("heartbeat_at") or 0)
    if beat and now - beat > LEASE_HEARTBEAT_STALE:
        return True
    return False


def acquire_session_lease(token, ttl=SESSION_LEASE_TTL, now=None,
                          path=None, uid=None):
    """Claim (or renew, when token already holds it) the lease.
    True when this process may connect the session. Atomic via
    BEGIN IMMEDIATE so two containers cannot both win.
    Edit 61 — takeover is no longer expiry-only: a holder that
    is dead/foreign/recycled/stale-heartbeat (the 2026-12-17
    deadlock: adopted waiters stuck on a lease whose holder
    never connected and never released) is taken over at once,
    with the reason logged. Renewal runs on a dedicated thread
    (see _lease_renewal_thread) so a busy/blocked event loop
    (sync Bot API HTTP, panel compose) can no longer starve
    the 20s TTL and flap the session every ~21s."""
    now = int(time.time()) if now is None else int(now)
    try:
        conn = db(path)
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            _ensure_lease_table(conn)
            row = conn.execute(
                "SELECT * FROM self_lease WHERE id = 1").fetchone()
            row = dict(row) if row else None
            if row and row.get("token") \
                    and row["token"] != token \
                    and int(row.get("expires_at") or 0) > now \
                    and not _lease_holder_dead(row, uid=uid,
                                               now=now):
                conn.execute("ROLLBACK")
                return False
            if row and row.get("token") \
                    and row["token"] != token:
                log("session lease takeover: previous holder "
                    "pid=%s boot=%s heartbeat_age=%ss "
                    "expires_in=%ss"
                    % (row.get("pid"),
                       str(row.get("boot_id") or "")[:8],
                       now - int(row.get("heartbeat_at") or now),
                       int(row.get("expires_at") or 0) - now))
            conn.execute(
                "INSERT INTO self_lease (id, token, expires_at, "
                "pid, boot_id, heartbeat_at) VALUES "
                "(1, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "token = excluded.token, "
                "expires_at = excluded.expires_at, "
                "pid = excluded.pid, boot_id = excluded.boot_id, "
                "heartbeat_at = excluded.heartbeat_at",
                (str(token), now + int(ttl), os.getpid(),
                 _boot_id(), now),
            )
            conn.execute("COMMIT")
            return True
        finally:
            conn.close()
    except Exception as e:
        # A lease read/write failure must not wedge the self
        # forever; log loudly (disk-full/locked look exactly
        # like "held" to the waiter — name the real reason).
        log("session lease failed:", e)
        return False


def release_session_lease(token, path=None):
    """Give the lease up (clean exit) — only our own token."""
    try:
        with db(path) as c:
            _ensure_lease_table(c)
            c.execute(
                "DELETE FROM self_lease WHERE id = 1 AND token = ?",
                (str(token),),
            )
    except Exception as e:
        log("session lease release failed:", e)


def get_group_and_relays(path=None):
    """(scheduler group id, [relay bot ids in Tokens list order]).
    Shared data (Ali's attacker bots) — read from the MAIN db."""
    with db(path or MAIN_DB_PATH) as c:
        g = c.execute("SELECT chat_id FROM scheduler WHERE id = 1").fetchone()
        group = int(g[0]) if g and g[0] else 0
        # Edit 93: enabled NULL counts (Edit 92 fixed PHP only;
        # install list still excluded those relays, so other
        # attackers never connected). Dedupe, skip main bot.
        rows = c.execute(
            "SELECT bot_id FROM bot_tokens "
            "WHERE enabled = 1 OR enabled IS NULL "
            "ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        seen93, relays93 = set(), []
        for r in rows:
            bid93 = int(r[0] or 0)
            if bid93 and bid93 not in seen93:
                seen93.add(bid93); relays93.append(bid93)
        return group, relays93


def heartbeat(path=None, connected=None):
    """Edit 37 — the beat now also records whether the client is
    actually connected AND logged in (connected=1) or not (0), so
    the mini app can tell a live self from a logged-out/disconnected
    one instead of trusting the heartbeat alone. `connected` is
    passed by run(); when it is None the previous value is kept.
    The `connected` column is added by migration (old rows have no
    column — the ALTER is a no-op once it exists)."""
    try:
        with db(path) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS selfbot_status"
                "(id INTEGER PRIMARY KEY, last_beat INTEGER)"
            )
            try:
                c.execute("ALTER TABLE selfbot_status ADD COLUMN connected INTEGER DEFAULT 0")
            except Exception:
                pass
            if connected is None:
                c.execute(
                    "INSERT INTO selfbot_status (id, last_beat) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET last_beat = excluded.last_beat",
                    (int(time.time()),),
                )
            else:
                c.execute(
                    "INSERT INTO selfbot_status (id, last_beat, connected) VALUES (1, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET last_beat = excluded.last_beat, "
                    "connected = excluded.connected",
                    (int(time.time()), 1 if connected else 0),
                )
    except Exception as e:
        log("heartbeat failed:", e)


def get_last_beat(path=None):
    """The last heartbeat timestamp, or None (Edit 38 — the uptime
    restore needs it to tell a deploy restart from a real stop)."""
    try:
        with db(path) as c:
            r = c.execute(
                "SELECT last_beat FROM selfbot_status WHERE id = 1"
            ).fetchone()
            return int(r[0]) if r and r[0] else None
    except Exception:
        return None


_STATE_TABLE_DONE96 = set()


def _ensure_state_table96(c, path=None):
    """Edit 96: CREATE TABLE IF NOT EXISTS on every get_state
    took a write lock per read — dozens per پنل/command, all
    synchronous on the event loop, each able to block the full
    busy_timeout behind another writer. Once per path/process
    is enough; the table is also created by setup_database."""
    _key96 = os.path.abspath(path or DB_PATH)
    if _key96 in _STATE_TABLE_DONE96:
        return
    c.execute(
        "CREATE TABLE IF NOT EXISTS selfbot_state"
        "(key TEXT PRIMARY KEY, value TEXT)"
    )
    _STATE_TABLE_DONE96.add(_key96)


_PANEL_STATE_KEYS97 = ("panel_pending_token", "panel_photo_minute",
                      "inline_outbox", "panel_instances")


def _is_panel_state_key97(key):
    k = str(key or "")
    # Edit 104: per-account panel keys (panel_pending_token_<uid>,
    # panel_photo_minute_<uid>, panel_photo_meta104_<uid>,
    # panel_summon104_<uid>, panel_instances_<uid>) — the old
    # un-namespaced keys mirrored into the MAIN db let every
    # account overwrite every other account's token/minute, so a
    # fresh stamp from one account marked another's stale photo
    # current (screenshot: 11:36 summon, 11:24 photo).
    return k in _PANEL_STATE_KEYS97 or k.startswith((
        "inline_reg_", "panel_pending_token_",
        "panel_photo_minute_", "panel_photo_meta104_",
        "panel_summon104_", "panel_instances_"))


def panel_key104(name, uid=None):
    """Per-account panel state key (Edit 104)."""
    try:
        uid = SELFBOT_OWNER_ID if uid is None else int(uid)
    except (TypeError, ValueError):
        uid = SELFBOT_OWNER_ID
    return "%s_%d" % (name, uid)


def panel_pending_token104(uid=None, path=None):
    """This account's pending panel token (namespaced; legacy
    un-namespaced key only from the caller's own db, never the
    shared main db where another account may have written)."""
    v = get_state(panel_key104("panel_pending_token", uid),
                  "", path=path)
    if v:
        return v
    try:
        with db(path) as c:
            _ensure_state_table96(c, path)
            r = c.execute(
                "SELECT value FROM selfbot_state WHERE key = ?",
                ("panel_pending_token",)).fetchone()
        return str(r[0] or "") if r else ""
    except Exception:
        return ""


def panel_instances104(uid=None, path=None):
    """This account's panel instances dict (namespaced, with
    the same own-db-only legacy fallback)."""
    raw = get_state(panel_key104("panel_instances", uid),
                    "", path=path)
    if not raw:
        try:
            with db(path) as c:
                _ensure_state_table96(c, path)
                r = c.execute(
                    "SELECT value FROM selfbot_state "
                    "WHERE key = ?", ("panel_instances",)
                ).fetchone()
            raw = str(r[0] or "") if r else ""
        except Exception:
            raw = ""
    try:
        data = json.loads(raw or "{}")
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def panel_photo_minute104(uid=None, path=None):
    meta = None
    try:
        meta = panel_photo_meta104(uid, path=path)
    except Exception:
        meta = None
    if meta is not None:
        return int(meta.get("minute") or 0)
    try:
        return int(get_state(
            panel_key104("panel_photo_minute", uid), "0",
            path=path) or 0)
    except (TypeError, ValueError):
        return 0


def _panel_state_paths104(path=None):
    """Every db a panel key may live in, de-duplicated:
    the caller's path first, then this process's db, then main.
    Edit 104: helper calls pass path=<discovered db>; the old
    code then read/wrote ONLY that db while the self merged
    own+main, so divergence (and the stale photo) perpetuated."""
    out = []
    for pth in (path, DB_PATH, MAIN_DB_PATH):
        if not pth:
            continue
        try:
            ap = os.path.abspath(pth)
        except Exception:
            ap = str(pth)
        if ap not in [os.path.abspath(x) for x in out]:
            out.append(pth)
    return out


def get_state(key, default="", path=None):
    try:
        with db(path) as c:
            _ensure_state_table96(c, path)
            r = c.execute("SELECT value FROM selfbot_state WHERE key = ?", (key,)).fetchone()
            if r and r[0] not in (None, ""):
                return r[0]
            if r and not _is_panel_state_key97(key):
                return r[0]
        # Edit 97/104: panel keys may live in any of own/main/
        # discovered db — check them all (per-account keys make
        # this safe across accounts) before declaring empty.
        if _is_panel_state_key97(key):
            _seen = {os.path.abspath(path or DB_PATH)}
            for _pth in _panel_state_paths104(path):
                if os.path.abspath(_pth) in _seen:
                    continue
                _seen.add(os.path.abspath(_pth))
                try:
                    with db(_pth) as _c:
                        _ensure_state_table96(_c, _pth)
                        _r = _c.execute(
                            "SELECT value FROM selfbot_state "
                            "WHERE key = ?", (key,)).fetchone()
                    if _r and _r[0] not in (None, ""):
                        return _r[0]
                except Exception:
                    pass
        return r[0] if r else default
    except Exception as e:
        log("state read failed:", e)
        return default


def set_state(key, value, path=None):
    try:
        with db(path) as c:
            _ensure_state_table96(c, path)
            c.execute(
                "INSERT INTO selfbot_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )
    except Exception as e:
        log("state write failed:", e)
    # Edit 97/104: mirror panel keys to EVERY panel db
    # (own + main + discovered), whoever wrote them — a
    # path-scoped write was how stale state survived.
    if _is_panel_state_key97(key):
        _seen = {os.path.abspath(path or DB_PATH)}
        for _pth in _panel_state_paths104(path):
            if os.path.abspath(_pth) in _seen:
                continue
            _seen.add(os.path.abspath(_pth))
            try:
                with db(_pth) as _c:
                    _ensure_state_table96(_c, _pth)
                    _c.execute(
                        "INSERT INTO selfbot_state (key, value) "
                        "VALUES (?, ?) ON CONFLICT(key) DO UPDATE "
                        "SET value = excluded.value",
                        (str(key), str(value)))
            except Exception:
                pass



def get_join_gap(path=None):
    """Edit 74/77: user-chosen forced-join gap 3-20s, default 5
    (was 10 until Edit 77; an explicitly saved value is kept)."""
    try:
        return max(3, min(20, int(float(
            get_state("join_gap_seconds", "5", path=path) or 5))))
    except (TypeError, ValueError):
        return 5


def set_join_gap(seconds, path=None):
    gap = max(3, min(20, int(seconds)))
    set_state("join_gap_seconds", str(gap), path=path)
    return gap


def get_join_safe(path=None):
    """Edit 78: «جوین امن» per account, default OFF (Ali).  ON = the
    selectable 3-20s escalating pacing + daily-cap ask; OFF =
    one join every exactly 5s, no escalation, no daily-cap
    ask (FloodWait is still honoured by the engine).  Stored
    in the account's own db like join_gap_seconds, so each
    self account keeps its own switch."""
    raw = str(get_state("join_safe", "0", path=path) or "0") \
        .strip().lower()
    return raw not in ("0", "false", "off", "no")


def set_join_safe(on, path=None):
    safe = bool(on)
    set_state("join_safe", "1" if safe else "0", path=path)
    return safe


# Edit 57 — global feature switches (main-owner kill-switches):
# every panel option + mini-app control option, stored in the
# MAIN db so one tap disables the feature for ALL users.
GLOBAL_FEATURES = (
    ("profile", "پروفایل"),
    ("downloader", "دانلودر"),
    ("recent", "ریسنت"),
    ("spam", "اسپم"),
    ("enemy", "دشمن"),
    ("ping", "پینگ"),
    ("specs", "مشخصات"),
    ("id", "آیدی"),
    ("install", "نصب اتکرها"),
    ("manager", "مدیر"),
    ("download", "دانلود"),
    ("update", "آپدیت"),
    ("sticker", "ساخت استیکر"),
    ("gif", "تبدیل به گیف"),
    ("videonote", "تبدیل به ویدیو مسیج"),
    ("videolink", "تبدیل به لینک"),
    ("fun", "سرگرمی"),
    ("save", "سیو"),
    ("sethelper", "ست هلپر"),
    ("delete", "حذف"),
    ("pv", "پیوی"),
    ("panelopts", "گزینه\u200cهای پنل"),
    ("misc", "متفرقه"),
    ("proxy", "پروکسی"),
    ("autoclicker", "شناسایی جوین اجباری"),
    ("group", "دستورات گروه"),
    ("games", "بازی"),
    ("cleanup", "پاکسازی اکانت"),
    ("chat", "چت"),
    ("autoclicker_soon", "اتو کلیکر"),
    ("ai", "هوش مصنوعی"),
    ("delete_account", "دیلیت اکانت"),
    ("guide", "راهنما"),
    ("clock_on", "ساعت"),
    ("font_clock_on", "فونت ساعت"),
    ("bio_clock_on", "ساعت بیو"),
    ("font_bio_clock_on", "فونت ساعت بیو"),
    ("recent_group_on", "ریسنت گروه"),
    ("recent_channel_on", "ریسنت چنل"),
    ("helper_on", "هلپر"),
    ("pv_lock", "قفل پیوی"),
    ("pv_block", "پیوی بلاک"),
    ("panel_specs", "مشخصات پنل"),
    ("panel_currency", "قیمت ارز پنل"),
    ("panel_bio", "بیوگرافی پنل"),
    ("panel_color", "رنگ پنل"),
    ("presence_online", "نمایش آنلاین"),
    ("presence_offline", "نمایش آفلاین"),
    ("presence_typing", "درحال تایپ"),
    ("presence_video", "ارسال ویدیو"),
    ("presence_game", "درحال بازی"),
    ("msg_bold", "پیام بولد"),
    ("msg_copy", "پیام کپی شونده"),
    ("msg_strike", "پیام خط خورده"),
    ("msg_edit", "ادیت پیام"),
    ("spam_method", "انتخاب روش اسپم"),
    ("counter", "شمارش پیام"),
    ("lastseen", "چک لست سین"),
    ("currency", "نرخ ارز"),
    ("group_guards", "گاردهای گروه"),
)
GLOBAL_FEATURE_KEYS = tuple(k for k, _ in GLOBAL_FEATURES)
_global_features_cache = {"at": 0.0, "disabled": frozenset()}


def global_disabled_features(path=None):
    """Disabled feature keys (5s cache; missing table = none)."""
    import time as _time
    now = _time.time()
    if path is None and now - _global_features_cache["at"] < 5:
        return _global_features_cache["disabled"]
    disabled = set()
    try:
        with db(path or MAIN_DB_PATH) as c:
            rows = c.execute(
                "SELECT feature_key FROM global_feature_switches "
                "WHERE enabled = 0").fetchall()
            disabled = {str(r[0]) for r in rows}
    except Exception:
        disabled = set()
    out = frozenset(disabled)
    if path is None:
        _global_features_cache["at"] = now
        _global_features_cache["disabled"] = out
    return out


def global_feature_enabled(key, path=None):
    return str(key) not in global_disabled_features(path)


def clock_is_on(path=None):
    return global_feature_enabled("clock_on") and get_state("clock_on", "0", path) == "1"


def font_clock_is_on(path=None):
    return global_feature_enabled("font_clock_on") and get_state("font_clock_on", "0", path) == "1"


def bio_clock_is_on(path=None):
    """Edit 37 — the bio clock (ساعت بیو) is on."""
    return global_feature_enabled("bio_clock_on") and get_state("bio_clock_on", "0", path) == "1"


def font_bio_clock_is_on(path=None):
    """Edit 37 — the bio clock font is on."""
    return global_feature_enabled("font_bio_clock_on") and get_state("font_bio_clock_on", "0", path) == "1"


def recent_is_on(path=None):
    return global_feature_enabled("recent") and get_state("recent_on", "0", path) == "1"


def recent_group_is_on(path=None):
    """Edit 53 — ریسنت گروه (deleted group messages), default OFF."""
    return global_feature_enabled("recent_group_on") and get_state("recent_group_on", "0", path) == "1"


def recent_channel_is_on(path=None):
    """Edit 53 — ریسنت چنل (deleted channel posts), default OFF."""
    return global_feature_enabled("recent_channel_on") and get_state("recent_channel_on", "0", path) == "1"


def msg_edit_is_on(path=None):
    """Edit 53 — ادیت پیام: DEFAULT ON (the Edit 52 behaviour:
    send, then quickly edit into the formatted form). Off =
    delete the original and resend formatted."""
    return global_feature_enabled("msg_edit") and get_state("msg_edit", "1", path) == "1"


def spam_method(path=None):
    """Edit 54 — انتخاب روش اسپم: 'account' (default) | 'helper'.
    Helper mode applies ONLY to normal (5-by-5) spam; fast spam
    and media spam always go through the account."""
    return "helper" if get_state("spam_method", "account",
                                  path) == "helper" else "account"


def lastseen_dest(path=None):
    """Edit 54 — چک لست سین destination: 'saved' (default,
    Saved Messages) | 'helper' (the helper bot's PV — the one
    place helper-PV delivery is wanted)."""
    return "helper" if get_state("lastseen_dest", "saved",
                                  path) == "helper" else "saved"


# Edit 56 — رنگ پنل: the photo-panel color theme. State key
# `panel_color` in selfbot_state, one of PANEL_COLORS, default
# purple (the original artwork). The helper پنل page and the
# mini app (mini action `panel_color`, payload {"color": key})
# both write this one key; compose reads it per summon.
PANEL_COLORS = ("blue", "yellow", "christmas", "purple",
                "red", "white")
PANEL_COLOR_EMOJI = {"blue": "🔵", "yellow": "🟡",
                     "christmas": "❄", "purple": "🟣",
                     "red": "🔴", "white": "⚪️"}


def panel_color(path=None):
    """Selected panel theme (Edit 112 Christmas ❄ default once).

    First read after Edit 112: previous explicit pick is stored
    in panel_color_prev112, christmas becomes selected and flag
    panel_color_christmas112 is set. Any later explicit pick
    (helper/mini-app, which also set the flag) sticks forever."""
    value = str(get_state("panel_color", "", path)
                or "").strip().lower()
    if str(get_state("panel_color_christmas112", "", path)
           or "") != "1":
        prev = value if value in PANEL_COLORS else "purple"
        try:
            set_state("panel_color_prev112", prev, path)
            set_state("panel_color", "christmas", path)
            set_state("panel_color_christmas112", "1", path)
        except Exception:
            pass
        return "christmas"
    if value in PANEL_COLORS:
        return value
    try:
        set_state("panel_color", "purple", path)
    except Exception:
        pass
    return "purple"


def christmas_scene(ts=None):
    """Edit 112 schedule (Tehran): 06-11 sleigh morning,
    12-17 standing day, 18-05 night."""
    import datetime as _dt
    import time as _t
    hour = _dt.datetime.fromtimestamp(
        _t.time() if ts is None else ts,
        _dt.timezone(_dt.timedelta(seconds=TEHRAN_OFFSET))).hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "day"
    return "night"


def panel_currencies(path=None):
    """Edit 53 — the ticked قیمت ارز currencies for the photo
    panel box (دلار/یورو/تتر/سکه), Ali's order. [] = no box."""
    return parse_currency_selection(
        get_state("panel_currencies", "", path))


def group_guards(chat_id, path=None):
    """Edit 53 — per-group دستورات گروه guard state:
    {'guard_link': bool, ..., 'words': [..]} for ONE group."""
    try:
        data = json.loads(get_state("group_guards", "", path)
                          or "{}")
    except Exception:
        data = {}
    row = data.get(str(int(chat_id))) or {}
    out = {k: bool(row.get(k)) for k in GROUP_GUARD_KEYS}
    out["words"] = [str(w) for w in (row.get("words") or [])
                    if str(w).strip()]
    return out


def group_guards_save(chat_id, row, path=None):
    try:
        data = json.loads(get_state("group_guards", "", path)
                          or "{}")
    except Exception:
        data = {}
    clean = {k: bool(row.get(k)) for k in GROUP_GUARD_KEYS}
    clean["words"] = [str(w) for w in (row.get("words") or [])
                      if str(w).strip()]
    if any(clean[k] for k in GROUP_GUARD_KEYS) or clean["words"]:
        data[str(int(chat_id))] = clean
    else:
        data.pop(str(int(chat_id)), None)
    set_state("group_guards", json.dumps(data, ensure_ascii=False),
              path=path)
    return clean


def downloader_is_on(path=None):
    return global_feature_enabled("downloader") and get_state("downloader_on", "0", path) == "1"


def self_is_on(path=None):
    """Edit 48 — وضعیت سلف (the master on/off): default ON (a
    missing key = the self works as before). While OFF only پنل
    and راهنما answer; every automatic behaviour is paused."""
    return get_state("self_enabled", "1", path) == "1"


def helper_is_on(path=None):
    """Edit 41 — the helper toggle (کنترل گزینه‌ها): when off, پنل
    never summons the helper even when one is set — the text panel
    is used instead. Default ON (a missing key = the Edit 41
    behaviour)."""
    return global_feature_enabled("helper_on") and get_state("helper_on", "1", path) == "1"


def ai_assistant_is_on(path=None):
    """Edit 62 — دستیار سلف (ترور) is ON by DEFAULT (Ali: «پیش‌فرض
    روشن»): a missing ai_assistant_on key means on; only an
    explicit "0" (panel/mini-app toggle) turns it off. Edit 61
    defaulted it OFF, so the assistant looked dead until toggled."""
    return get_state("ai_assistant_on", "1", path) != "0"


def ai_api_key(path=None):
    """The دستیار سلف API key (mini-app entered, server-side only).
    Read per call, never logged, never returned to any client."""
    return (get_state("ai_api_key", "", path) or "").strip()


def _server_info_value(info, *keys):
    for k in keys:
        v = info.get(k)
        if v is not None and str(v).strip() not in ("", "None"):
            return v
    return None


def _server_volume_text(value):
    """Volume usage/limit from railway_server_info: bytes (big
    number) render human, MB-sized numbers keep their unit, strings
    pass through as the migration wrote them."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value >= 10 * 1024 * 1024:
            return format_file_size(int(value))
        return "%g مگابایت" % value
    return str(value).strip()


def railway_server_info_lines(path=None):
    """Edit 62 — مشخصات سلف after a Railway transfer: the migration
    writes selfbot_state['railway_server_info'] (JSON: account
    name, service, domain, volume usage/limit, active target).
    Present -> the NEW server's lines; absent/corrupt -> [] and
    مشخصات keeps its current behaviour exactly. Values are
    HTML-escaped (they land in an HTML message)."""
    try:
        raw = get_state("railway_server_info", "", path) or ""
        info = json.loads(raw) if raw.strip() else None
    except Exception:
        return []
    if not isinstance(info, dict) or not info:
        return []
    account = _server_info_value(
        info, "account", "account_name", "accountName", "workspace")
    service = _server_info_value(
        info, "service", "service_name", "serviceName", "project")
    domain = _server_info_value(info, "domain", "url", "public_domain")
    used = _server_volume_text(_server_info_value(
        info, "volume_used", "volume_usage", "used", "usage",
        "volume_used_bytes", "used_bytes"))
    limit = _server_volume_text(_server_info_value(
        info, "volume_limit", "volume_total", "limit", "total",
        "volume_limit_bytes", "limit_bytes"))
    target = _server_info_value(
        info, "active_target", "target", "active", "active_account")
    lines = []
    if account is not None:
        lines.append("☁️ اکانت ریلوی: <b>%s</b>"
                     % html.escape(str(account)))
    if service is not None:
        lines.append("🧩 سرویس: <b>%s</b>"
                     % html.escape(str(service)))
    if domain is not None:
        lines.append("🌐 دامنه: <code>%s</code>"
                     % html.escape(str(domain)))
    if used or limit:
        vol = used + (" از " + limit if used and limit else limit)
        lines.append("💾 حجم سرور: <b>%s</b>" % html.escape(vol))
    if target is not None:
        lines.append("🎯 سرور فعال: <b>%s</b>"
                     % html.escape(str(target)))
    if not lines:
        return []
    return ["", "<b>🖥 مشخصات سرور جدید:</b>"] + lines



# ---- Edit 70: two servers — identity, load split, sync, failover ----
# Both Railway services keep running after a transfer. Webhook +
# mini-app + attacker are single-active (state['active']); self
# accounts are partitioned by the assignment table so no account
# runs on both. Volumes are NOT shared, so the non-active
# supervisor polls the active instance's server_sync endpoint
# (HMAC from the shared bot token) and caches the assignment
# locally; the active supervisor computes it from the split config
# the main owner sets in تنظیمات ریلوی. Mirror of the PHP side in
# railway_migrate.php — keep the hash/ranking identical.
SPLIT_FAILOVER_AFTER_SEC = 300
SPLIT_HEARTBEAT_FRESH_SEC = 120
# Edit 75 — SAFE HANDOVER. Root cause of «تقسیم ۵۰٪ گذاشتم باز
# خاموش شد» (ALL selves dead, not just owner): enabling split
# instantly rewrote the assignment cache, so the source server
# terminated every moved account BEFORE the target had proved
# it could connect (session/api-creds/helper/lease on the peer
# volume), and the owner was pinned to webhook-active=new while
# his live session/home is old. Now desired != effective: an
# account moves only through a bounded trial; target must report
# connected in its heartbeat, otherwise effective assignment
# automatically FAILS BACK to the source for EVERY account.
# Owner NEVER moves with split: home is the original (old)
# server; only confirmed failover (old unreachable) runs him
# elsewhere.
OWNER_HOME_SERVER = "old"
# Edit 92 FULL ROLLBACK: single server (old) only. Split/sync/
# proxy/standby machinery below is DISABLED, not merely off:
# identity never reports a peer, no bundle exchange ever runs,
# no account/helper/login is ever gated to another server.
# (Panel broke ~every minute while the 120s sync tick applied
# peer bundles over local panel/helper state; attacker/miniapp
# suffered the proxy hop + diverging DB copies.)
SINGLE_SERVER92 = True
SPLIT_TRIAL_SEC = 120
SPLIT_FAILBACK_COOLDOWN_SEC = 300
SPLIT_CONNECTED_GRACE_SEC = 180


def _clean_domain(d):
    d = re.sub(r"^https?://", "", str(d or "").strip())
    d = d.split("/")[0]
    return re.sub(r":\d+$", "", d).rstrip(".")


def _main_state_get(key, default="", path=None):
    try:
        with db(path or MAIN_DB_PATH) as c:
            c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                      "(key TEXT PRIMARY KEY, value TEXT)")
            r = c.execute("SELECT value FROM selfbot_state "
                          "WHERE key = ?", (key,)).fetchone()
            return r[0] if r else default
    except Exception:
        return default


def _main_state_set(key, value):
    try:
        with db(MAIN_DB_PATH) as c:
            c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                      "(key TEXT PRIMARY KEY, value TEXT)")
            c.execute("INSERT INTO selfbot_state (key, value) "
                      "VALUES (?, ?) ON CONFLICT(key) DO UPDATE "
                      "SET value = excluded.value",
                      (str(key), str(value)))
    except Exception as e:
        log("split state write failed:", e)


def migration_state(path=None):
    """The railway_migration row from the LOCAL main DB copy."""
    try:
        with db(path or MAIN_DB_PATH) as c:
            r = c.execute("SELECT state_json FROM railway_migration "
                          "WHERE id = 1").fetchone()
            state = json.loads(r[0]) if r and r[0] else None
            return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def server_identity(state=None, path=None):
    # Edit 92: ALWAYS single old server, whatever env/state say
    # (TEROR_SERVER_ID=new, stale migration copy, webhook cache).
    _own92 = _clean_domain(os.environ.get("RAILWAY_PUBLIC_DOMAIN", ""))
    _st92 = state if isinstance(state, dict) else {}
    _old92 = _own92 or _clean_domain(
        os.environ.get("TEROR_OLD_DOMAIN", "")) or _clean_domain(
        _st92.get("old_domain"))
    return {
        "this_server": "old",
        "this_label_fa": "سرور اصلی (قبلی)",
        "this_domain": _old92,
        "active_server": "old",
        "active_label_fa": "سرور اصلی (قبلی)",
        "is_active_server": True,
        "peer_server": "new",
        "peer_domain": "",
        "old_domain": _old92,
        "new_domain": "",
        "has_peer": False,
        "region": (os.environ.get("RAILWAY_REPLICA_REGION", "")
                   or os.environ.get("RAILWAY_REGION", "") or None),
        "single_server92": True,
    }
    state = migration_state(path) if state is None else state
    # Edit 80: env domains win over a stale migration-state copy;
    # TEROR_SERVER_ID (set on the new service) is authoritative.
    old_domain = _clean_domain(os.environ.get("TEROR_OLD_DOMAIN", "")) \
        or _clean_domain(state.get("old_domain"))
    new_domain = _clean_domain(os.environ.get("TEROR_NEW_DOMAIN", "")) \
        or _clean_domain(state.get("domain"))
    peer_env_domain = _clean_domain(
        os.environ.get("TEROR_PEER_DOMAIN", ""))
    own = _clean_domain(os.environ.get("RAILWAY_PUBLIC_DOMAIN", ""))
    sid = (os.environ.get("TEROR_SERVER_ID", "") or "").strip().lower()
    if sid not in ("old", "new"):
        # Edit 81: a stale migration copy can record the OLD
        # domain as state['domain'] (new_domain == old_domain);
        # that made the OLD server identify as "new", gate the
        # owner self/helper off, and kill owner پنل while subs
        # on the real new server worked.
        sid = "new" if own and new_domain and own == new_domain \
            and new_domain != old_domain else "old"
    active = "new" if state.get("active") == "new" else "old"
    # Edit 71 — ROOT CAUSE of «پنل اصلا کار نمیکنه» after Edit 70:
    # state['active'] lives in each volume's OWN railway_migration
    # copy and the copies DIVERGE on switch/rollback (switch sets
    # active=new on the OLD copy; rollback sets active=old on the
    # NEW copy). Both instances then believed the OTHER was
    # webhook-active, each cached an assignment giving every
    # account to the peer, and BOTH disconnected the owner self
    # and stood their helpers down — پنل dead everywhere. The
    # only authority both sides can agree on is Telegram itself:
    # getWebhookInfo's URL domain. refresh_split probes it and
    # caches webhook_active_server; a fresh cache (<10 min) wins
    # over the diverging state copy here.
    try:
        _wa = _main_state_get("webhook_active_server", "", path)
        _wa_at = float(_main_state_get(
            "webhook_active_at", "0", path) or 0)
        if _wa in ("old", "new") and time.time() - _wa_at < 600:
            active = _wa
    except Exception:
        pass
    peer = "old" if sid == "new" else "new"
    return {
        "this_server": sid,
        "this_label_fa": "سرور جدید" if sid == "new"
        else "سرور اصلی (قبلی)",
        "this_domain": own or (new_domain if sid == "new" else old_domain),
        "active_server": active,
        "active_label_fa": "سرور جدید" if active == "new"
        else "سرور اصلی (قبلی)",
        "is_active_server": sid == active,
        "peer_server": peer,
        "peer_domain": (peer_env_domain or (
            old_domain if peer == "old" else new_domain))
        if (peer_env_domain or (
            old_domain if peer == "old" else new_domain)) != own
        else "",
        "old_domain": old_domain,
        "new_domain": new_domain,
        # TEROR_SERVER_ID=new alone proves a peer exists (the
        # original), even if this volume's migration-state copy
        # predates the domain being recorded — otherwise the new
        # server would think it is single and double-run.
        "has_peer": bool(peer_env_domain or new_domain
                         or (sid == "old" and old_domain
                             and own and own != old_domain))
        or sid == "new",
        "region": (os.environ.get("RAILWAY_REPLICA_REGION", "")
                   or os.environ.get("RAILWAY_REGION", "") or None),
    }


def split_config():
    # Edit 92: split can never turn on again from stored state.
    return {"mode": "off", "explicit": False, "explicit87": False,
            "ratio_new": 0, "epoch": 0, "updated_at": 0,
            "single_server92": True}
    mode = _main_state_get("split_mode", "off")
    # Edit 72: split only when Ali EXPLICITLY enabled it via
    # تنظیمات ریلوی (split_explicit=1, set by railway_split_set).
    # A split_mode left over from tests/sync must never gate the
    # owner self — that is what kept پنل dead after Edit 71.
    # Edit 87 SAFE ROLLBACK: a split_explicit=1 stored before
    # Edit 87 (the enable that killed every account moved to
    # the new server) must NEVER take effect again. Split is
    # forced OFF until Ali explicitly re-enables it AFTER
    # Edit 87, which sets split_explicit87=1 (railway_split_set
    # via rm_split_config_set). Stale bundles/configs from a
    # pre-87 peer carry no explicit87 and stay off.
    if _main_state_get("split_explicit", "0") != "1" \
            or _main_state_get("split_explicit87", "0") != "1":
        mode = "off"
    try:
        ratio = int(_main_state_get("split_ratio_new", "50") or 50)
    except (TypeError, ValueError):
        ratio = 50
    try:
        epoch = int(_main_state_get("split_epoch", "0") or 0)
    except (TypeError, ValueError):
        epoch = 0
    try:
        updated = int(_main_state_get("split_updated_at", "0") or 0)
    except (TypeError, ValueError):
        updated = 0
    return {"mode": "split" if mode == "split" else "off",
            "explicit": mode == "split",
            "explicit87": mode == "split",
            "ratio_new": max(0, min(100, ratio)), "epoch": epoch,
            "updated_at": updated}


def compute_assignment(uids, mode, ratio_new, active_id,
                       owner_id=OWNER_ID, known_on=None):
    """Identical partition to rm_compute_assignment (PHP)."""
    uids = sorted({int(u) for u in uids})
    assignment, stranded = {}, []
    # Edit 92: every account home = old, even if called split.
    return {u: OWNER_HOME_SERVER for u in uids}, stranded
    if mode != "split":
        # Edit 80: split OFF = peer is standby sync-only; every
        # account's home is the old server (owner included), so
        # nothing double-runs. Failover is the only exception.
        return {u: OWNER_HOME_SERVER for u in uids}, stranded
    subs = []
    for u in uids:
        if owner_id and u == int(owner_id):
            assignment[u] = OWNER_HOME_SERVER  # Edit75: never moves
        else:
            subs.append(u)
    subs.sort(key=lambda u: hashlib.sha256(
        ("teror-split:%d" % u).encode()).hexdigest())
    k = int(round(len(subs) * max(0, min(100, int(ratio_new))) / 100.0))
    for i, u in enumerate(subs):
        target = "new" if i < k else "old"
        if known_on and target in known_on \
                and u not in known_on[target]:
            stranded.append(u)
            target = active_id
        assignment[u] = target
    return assignment, stranded


def assignment_cache_save(assignment, epoch):
    try:
        with db(MAIN_DB_PATH) as c:
            c.execute("CREATE TABLE IF NOT EXISTS server_assignment"
                      "(user_id INTEGER PRIMARY KEY, "
                      "server_id TEXT NOT NULL, "
                      "epoch INTEGER NOT NULL DEFAULT 0, "
                      "updated_at INTEGER NOT NULL DEFAULT 0)")
            c.execute("DELETE FROM server_assignment")
            c.executemany(
                "INSERT INTO server_assignment "
                "(user_id, server_id, epoch, updated_at) "
                "VALUES (?, ?, ?, ?)",
                [(int(u), "new" if sid == "new" else "old",
                  int(epoch), int(time.time()))
                 for u, sid in assignment.items()])
    except Exception as e:
        log("assignment cache save failed:", e)


def assignment_cache_load(path=None):
    try:
        with db(path or MAIN_DB_PATH) as c:
            rows = c.execute("SELECT user_id, server_id "
                             "FROM server_assignment").fetchall()
            return {int(r[0]): r[1] for r in rows}
    except Exception:
        return {}


def _handover_load(path=None):
    try:
        raw = _main_state_get("split_handover_json", "{}", path)
        data = json.loads(raw or "{}")
        return {int(k): v for k, v in data.items()
                if isinstance(v, dict)}
    except Exception:
        return {}


def _handover_save(handover):
    _main_state_set("split_handover_json", json.dumps(
        {str(k): v for k, v in handover.items()},
        ensure_ascii=False))


def connected_uids_local(uids):
    """Accounts PROVED connected on THIS volume: fresh heartbeat
    with connected=1 (owner: main DB, subs: own DB)."""
    out = []
    now = time.time()
    for uid in uids:
        uid = int(uid)
        path = MAIN_DB_PATH if uid == OWNER_ID else user_db_path(uid)
        try:
            with db(path) as c:
                r = c.execute(
                    "SELECT last_beat, connected FROM "
                    "selfbot_status WHERE id=1").fetchone()
            if r and int(r[1] or 0) == 1 \
                    and now - int(r[0] or 0) <= 45:
                out.append(uid)
        except Exception:
            continue
    return out


def account_prereqs(uid):
    """Boolean-only diagnostics for a trial target (never values):
    session present, API creds resolvable, helper token present."""
    uid = int(uid)
    path = MAIN_DB_PATH if uid == OWNER_ID else user_db_path(uid)
    sess = api = helper = False
    try:
        with db(path) as c:
            r = c.execute("SELECT session_string FROM self_accounts "
                          "WHERE session_string != '' LIMIT 1").fetchone()
            sess = bool(r and r[0])
    except Exception:
        pass
    try:
        # get_api_creds reads SELFBOT_OWNER_ID for sub fallback;
        # in supervisor (owner process) check own row + main row.
        row = get_login_row(path) or {}
        main_row = get_login_row(MAIN_DB_PATH) or {}
        api = bool((row.get("api_id") and row.get("api_hash"))
                   or (main_row.get("api_id")
                       and main_row.get("api_hash"))
                   or (os.environ.get("TELETHON_API_ID")
                       and os.environ.get("TELETHON_API_HASH")))
    except Exception:
        pass
    # Edit 76: column is `token` (not bot_token — that typo made
    # helper=False for EVERY account and blocked every trial);
    # subscriber helper may live in own DB and/or main DB.
    for _hp in (path, MAIN_DB_PATH):
        try:
            with db(_hp) as c:
                _cols = [r[1] for r in c.execute(
                    "PRAGMA table_info(self_helper)")]
                _col = "token" if "token" in _cols else (
                    "bot_token" if "bot_token" in _cols else None)
                if _col:
                    r = c.execute(
                        "SELECT %s FROM self_helper WHERE user_id=?"
                        % _col, (uid,)).fetchone()
                    helper = helper or bool(r and r[0])
        except Exception:
            pass
    return {"session": sess, "api_creds": api, "helper": helper}


def effective_assignment(desired, prev, connected_by, handover,
                         now=None, epoch=0, prereq_ok=None,
                         target_fresh=None, running_by=None):
    """Edit 75 pure handover state machine (all accounts).
    desired: split partition. prev: effective cache. connected_by:
    {server:[uids proved connected]}. Returns (effective,
    handover, events). Trial authorizes target for SPLIT_TRIAL_SEC;
    connected proof commits; expiry/missing prereqs fail back to
    source + cooldown. Committed-but-disconnected > grace also
    fails back. Owner always OWNER_HOME_SERVER."""
    now = int(time.time()) if now is None else int(now)
    connected_by = connected_by or {}
    handover = {int(k): dict(v) for k, v in (handover or {}).items()}
    handover_in = {k: dict(v) for k, v in handover.items()}
    effective, events = {}, []
    for uid, want in desired.items():
        uid = int(uid)
        if uid == OWNER_ID:
            effective[uid] = OWNER_HOME_SERVER
            handover.pop(uid, None)
            continue
        rec = handover.get(uid) or {}
        # Trial authorization writes effective=target, so prev
        # alone would look "committed". The handover record's
        # `from` is the true source until connected proof.
        if rec.get("status") == "trial" and rec.get("from"):
            was = rec["from"]
        elif rec.get("status") == "failback" and rec.get("to"):
            was = rec["to"]
        else:
            was = prev.get(uid) or (
                "old" if want == "new" else "new")
        connected_want = uid in (connected_by.get(want) or [])
        connected_was = uid in (connected_by.get(was) or [])
        if want == was:
            # Committed here; if this side is fresh-heartbeating
            # yet account never connects past grace, fail back.
            since = int(rec.get("since") or 0)
            if rec.get("status") == "committed" and since \
                    and now - since > SPLIT_CONNECTED_GRACE_SEC \
                    and not connected_want \
                    and uid not in ((running_by or {}).get(want)
                                    or []) \
                    and (target_fresh is None
                         or target_fresh.get(want, True)):
                other = "old" if want == "new" else "new"
                effective[uid] = other
                handover[uid] = {
                    "status": "failback", "from": want,
                    "to": other, "epoch": epoch,
                    "cooldown_until": now
                    + SPLIT_FAILBACK_COOLDOWN_SEC, "since": now}
                events.append(
                    "split failback uid=%d %s->%s (committed but "
                    "not connected >%ds)" % (
                        uid, want, other,
                        SPLIT_CONNECTED_GRACE_SEC))
            else:
                effective[uid] = want
                if connected_want and rec.get("status") != "committed":
                    handover[uid] = {"status": "committed",
                                     "since": now, "epoch": epoch}
                    events.append(
                        "split handover committed uid=%d on %s "
                        "(connected proof)" % (uid, want))
                elif not rec:
                    handover[uid] = {"status": "committed",
                                     "since": now, "epoch": epoch}
            continue
        # want != was: a move is requested.
        if int(rec.get("cooldown_until") or 0) > now:
            effective[uid] = was
            continue
        if connected_want:
            effective[uid] = want
            handover[uid] = {"status": "committed", "since": now,
                             "epoch": epoch}
            events.append(
                "split handover committed uid=%d %s->%s "
                "(connected proof)" % (uid, was, want))
            continue
        trial = rec.get("status") == "trial" \
            and rec.get("to") == want and rec.get("from") == was
        if trial and now <= int(rec.get("deadline") or 0):
            if prereq_ok is not None and not prereq_ok.get(uid, True):
                effective[uid] = was
                handover[uid] = {
                    "status": "failback", "from": want, "to": was,
                    "epoch": epoch, "since": now,
                    "cooldown_until": now
                    + SPLIT_FAILBACK_COOLDOWN_SEC}
                events.append(
                    "split failback uid=%d %s->%s (target missing "
                    "session/api/helper)" % (uid, want, was))
            else:
                effective[uid] = want  # trial authorization
            continue
        if trial and connected_was:
            # Edit 82 handover wait: source still running the
            # session; target connect-gate waits for peer stop.
            # Extend trial instead of failback-flapping.
            effective[uid] = want
            rec["deadline"] = now + 60
            handover[uid] = rec
            continue
        if trial:  # expired without connected proof
            effective[uid] = was
            handover[uid] = {
                "status": "failback", "from": want, "to": was,
                "epoch": epoch, "since": now,
                "cooldown_until": now + SPLIT_FAILBACK_COOLDOWN_SEC}
            events.append(
                "split failback uid=%d %s->%s (no connected proof "
                "in %ds; source resumes)" % (
                    uid, want, was, SPLIT_TRIAL_SEC))
            continue
        if target_fresh is not None \
                and not target_fresh.get(want, False):
            effective[uid] = was  # target not even heartbeating
            continue
        # Start bounded trial. Source stops only now, and only
        # until proof or deadline — never permanently.
        effective[uid] = want
        handover[uid] = {"status": "trial", "from": was,
                         "to": want, "epoch": epoch,
                         "started": now,
                         "deadline": now + SPLIT_TRIAL_SEC}
        events.append(
            "split handover trial uid=%d %s->%s (proof within "
            "%ds or failback)" % (uid, was, want, SPLIT_TRIAL_SEC))
    # Edit 81: monotonic seq per record so handover merge never
    # lets an equal-timestamp stale copy overwrite a newer
    # transition (flapping between the two supervisors).
    for _uid, _rec in handover.items():
        _old = (handover_in.get(_uid) or {})
        if _rec != _old:
            _rec["seq"] = int(_old.get("seq") or 0) + 1
    return effective, handover, events


def account_assigned_here(uid, identity=None, path=None):
    """May THIS instance run account uid? No peer / no cached
    assignment yet = yes (single-server behaviour unchanged).
    Failover (peer confirmed down) = yes for everyone."""
    return True  # Edit 92 single server: run here, always.
    identity = identity or server_identity(path=path)
    if not identity["has_peer"]:
        return True
    # Edit 87: failover exemption ONLY after a post-87 explicit
    # split enable. In safe rollback the new server NEVER runs
    # a session/helper/login — not even if old looks down
    # (that "helpful" takeover is what revoked sessions).
    if _main_state_get("split_failover", "0", path) == "1" \
            and _main_state_get("split_explicit87", "0", path) == "1":
        return True
    if int(uid) == OWNER_ID:
        # Edit 75: owner home is old regardless of split/active.
        return identity["this_server"] == OWNER_HOME_SERVER
    if _main_state_get("split_mode", "off", path) != "split" \
            or _main_state_get("split_explicit", "0", path) != "1" \
            or _main_state_get("split_explicit87", "0", path) != "1":
        # Edit 80 ROOT (owner پنل dead, subs fine): split OFF
        # used to mean NO gate — BOTH servers ran every self and
        # polled every helper token (getUpdates Conflict, owner
        # helper inline empty, stale panel photo). Now split
        # OFF = home server (old) runs everything, peer is
        # standby sync-only until explicit split or failover.
        return identity["this_server"] == OWNER_HOME_SERVER
    assignment = assignment_cache_load(path)
    if int(uid) not in assignment:
        # Unknown account: only the active server adopts it (it
        # was created there via the mini-app); the peer waits for
        # the next sync instead of double-running it.
        return identity["is_active_server"]
    return assignment[int(uid)] == identity["this_server"]


def peer_running_uid(uid, hb, now=None):
    """Edit 82 hard single-runner lease: peer heartbeat fresh
    (<=90s) AND uid in peer running/connected = peer owns the
    session right now; connecting here too = AUTH_KEY_DUPLICATED
    = Telegram revokes the session (accounts logged out)."""
    return False  # Edit 92: no peer, no lease gate.
    now = time.time() if now is None else now
    if not isinstance(hb, dict):
        return False
    if now - float(hb.get("at") or 0) > 90:
        return False
    uids = list(hb.get("running_uids") or []) + \
        list(hb.get("connected_uids") or [])
    return int(uid) in [int(u) for u in uids]


def login_pinned_here(uid, identity=None, path=None):
    """Edit 82: login state machine runs on ONE server only —
    the account's assigned server. Both polling the replicated
    self_login row raced send_code/sign_in with different
    clients/hashes, so entered codes never worked."""
    return True  # Edit 92 single server: login here, always.
    identity = identity or server_identity(path=path)
    if not identity["has_peer"]:
        return True
    # Edit 85: login is pinned to the ACTIVE (webhook/mini-app)
    # server, NOT the split assignment. The mini app writes
    # code_requested into the active server's DB; pinning to the
    # assigned peer meant nobody consumed it (peer DB lagged by
    # sync, process_up read stale) — «در حال راه‌اندازیه» forever.
    # After login the session replicates and assignment/lease
    # hands the account to its split server.
    # Edit 87 SAFE ROLLBACK supersedes Edit 85: login ONLY on
    # the OLD server, wherever the webhook/mini-app landed.
    # Mini-app api.php on the new server proxies to old, so
    # code_requested is written in old's DB and consumed here;
    # a session created on new died with every moved account.
    return identity["this_server"] == OWNER_HOME_SERVER


def known_session_uids(uids):
    """Which of these accounts hold a session copy on THIS volume."""
    known = []
    for uid in uids:
        uid = int(uid)
        path = MAIN_DB_PATH if uid == OWNER_ID else user_db_path(uid)
        if not os.path.exists(path):
            continue
        try:
            with db(path) as c:
                r = c.execute(
                    "SELECT session_string FROM self_accounts "
                    "WHERE session_string != '' "
                    "AND session_string IS NOT NULL LIMIT 1").fetchone()
                if r and r[0]:
                    known.append(uid)
        except Exception:
            continue
    return known


def _sync_signature(bot_token, ts, body=b""):
    """Edit 73 v2: HMAC over ts + sha256(body) so the payload
    (encrypted bundles) is authenticated too. Empty body keeps
    the legacy v1 signature for transition."""
    key = hashlib.sha256(
        ("teror-server-sync-key:" + str(bot_token)).encode()).digest()
    msg = "teror-server-sync:%d" % int(ts)
    if body:
        msg += ":" + hashlib.sha256(body).hexdigest()
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


# ---- Edit 73: real replication between the two servers ----
# Why peer accounts never worked (Ali: «سرور جدید عملا هیچکارس»):
# sessions/helper tokens/per-account DBs lived only on ONE volume,
# assignment alone cannot move them, server_sync only flowed
# peer->active, and its HTTPError was logged without the status
# code (peer running older code answers 401/404 on the heavy
# miniapp/api.php route). Now BOTH supervisors POST every tick to
# the peer's lightweight /server_sync.php (legacy api.php fallback)
# carrying encrypted account bundles; each side applies the other's
# bundles (last-writer-wins per account by changed_at+fingerprint),
# so an account assigned to either server actually has its session,
# helper token and state there. Split stays explicit opt-in.
# Crypto (stdlib-only, mirrored in railway_migrate.php):
# encrypt-then-MAC HMAC-CTR, keys derived from the bot token both
# instances hold; values are never logged.
SYNC_MAIN_TABLES = ("selfbot_accounts", "self_helper")
SYNC_USER_TABLES = ("self_accounts", "self_login", "self_helper",
                    "selfbot_state", "helper_panel_state",
                    "selfbot_enemies", "selfbot_managers",
                    "global_feature_switches")
_SYNC_STATE_SKIP = ("split_", "server_", "webhook_", "sync_",
                    "lease", "heartbeat", "panel_result_",
                    "panel_pending_token", "inline_outbox",
                    "railway_server_info")


def _sync_encrypt(bot_token, plaintext):
    enc_key = hashlib.sha256(
        ("teror-sync-enc:" + str(bot_token)).encode()).digest()
    mac_key = hashlib.sha256(
        ("teror-sync-mac:" + str(bot_token)).encode()).digest()
    nonce = secrets.token_bytes(16)
    pt = plaintext if isinstance(plaintext, bytes) \
        else str(plaintext).encode()
    ct = bytearray()
    for i in range(0, len(pt), 32):
        block = hmac.new(enc_key, nonce + (i // 32).to_bytes(4, "big"),
                         hashlib.sha256).digest()
        ct.extend(a ^ b for a, b in zip(pt[i:i + 32], block))
    tag = hmac.new(mac_key, b"teror-sync-v2" + nonce + bytes(ct),
                   hashlib.sha256).digest()
    b64 = lambda b: base64.b64encode(b).decode()
    return {"v": 2, "nonce": b64(nonce), "tag": b64(tag),
            "ct": b64(bytes(ct))}


def _sync_decrypt(bot_token, env):
    if not isinstance(env, dict) or env.get("v") != 2:
        raise ValueError("bad sync envelope")
    enc_key = hashlib.sha256(
        ("teror-sync-enc:" + str(bot_token)).encode()).digest()
    mac_key = hashlib.sha256(
        ("teror-sync-mac:" + str(bot_token)).encode()).digest()
    nonce = base64.b64decode(env["nonce"])
    ct = base64.b64decode(env["ct"])
    tag = base64.b64decode(env["tag"])
    want = hmac.new(mac_key, b"teror-sync-v2" + nonce + ct,
                    hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError("sync envelope tag mismatch")
    pt = bytearray()
    for i in range(0, len(ct), 32):
        block = hmac.new(enc_key, nonce + (i // 32).to_bytes(4, "big"),
                         hashlib.sha256).digest()
        pt.extend(a ^ b for a, b in zip(ct[i:i + 32], block))
    return bytes(pt)


def _sync_table_rows(conn, table, uid=None):
    try:
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(%s)" % table)]
        if not cols:
            return None
        sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name=?", (table,)).fetchone()
        where, args = "", []
        if uid is not None and "user_id" in cols:
            where, args = " WHERE user_id=?", [int(uid)]
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM %s%s LIMIT 2000" % (table, where), args)]
        if table == "selfbot_state":
            rows = [r for r in rows if not str(
                r.get("key") or "").startswith(_SYNC_STATE_SKIP)]
        return {"sql": sql_row[0] if sql_row else "",
                "rows": rows}
    except Exception:
        return None


def sync_export_bundle(uid, main_path=None, user_path=None):
    uid = int(uid)
    main_path = main_path or MAIN_DB_PATH
    user_path = user_path or (
        main_path if uid == OWNER_ID else user_db_path(uid))
    bundle = {"uid": uid, "exported_at": int(time.time()),
              "main": {}, "user": {}}
    try:
        with db(main_path) as c:
            for t in SYNC_MAIN_TABLES:
                got = _sync_table_rows(c, t, uid)
                if got:
                    bundle["main"][t] = got
    except Exception:
        pass
    if os.path.exists(user_path):
        try:
            with db(user_path) as c:
                for t in SYNC_USER_TABLES:
                    got = _sync_table_rows(
                        c, t, uid if t != "self_login" else None)
                    if got:
                        bundle["user"][t] = got
        except Exception:
            pass
    # Edit 76: mirror helper row into BOTH sections and fill
    # shared API creds into subscriber self_login, so peer readers
    # (prereqs/helper/panel/get_api_creds) find them wherever they
    # look. Encrypted on wire; never logged.
    try:
        _mh = (bundle["main"].get("self_helper") or {}).get("rows") or []
        _uh = (bundle["user"].get("self_helper") or {}).get("rows") or []
        if _mh and not _uh:
            bundle["user"]["self_helper"] = bundle["main"]["self_helper"]
        elif _uh and not _mh:
            bundle["main"]["self_helper"] = bundle["user"]["self_helper"]
        if uid != OWNER_ID:
            _main_login = get_login_row(main_path) or {}
            if _main_login.get("api_id") and _main_login.get("api_hash"):
                _spec = bundle["user"].setdefault("self_login", {
                    "sql": "CREATE TABLE IF NOT EXISTS self_login "
                           "(id INTEGER PRIMARY KEY, api_id TEXT, "
                           "api_hash TEXT, session_string TEXT)",
                    "rows": []})
                if not _spec.get("rows"):
                    _spec["rows"] = [{"id": 1}]
                for _r in _spec["rows"]:
                    if not (_r.get("api_id") and _r.get("api_hash")):
                        _r["api_id"] = _main_login["api_id"]
                        _r["api_hash"] = _main_login["api_hash"]
    except Exception:
        pass
    # Fingerprint spec shared with PHP (rm_bundle_fingerprint):
    # canonical JSON of {main:{table:rows},user:{table:rows}},
    # rows sorted by canonical string, sql excluded.
    def _canon(section):
        return {t: sorted(
            (spec.get("rows") or []),
            key=lambda r: json.dumps(r, sort_keys=True,
                                     ensure_ascii=False,
                                     default=str))
            for t, spec in sorted(section.items())}
    raw = json.dumps(
        {"main": _canon(bundle["main"]),
         "user": _canon(bundle["user"])},
        sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), default=str).encode()
    bundle["fingerprint"] = hashlib.sha256(raw).hexdigest()
    # changed_at only moves when content actually changes, so the
    # 30s tick does not ping-pong stale copies over fresh ones.
    meta = {}
    try:
        meta = json.loads(_main_state_get(
            "sync_meta_%d" % uid, "", main_path) or "{}")
    except Exception:
        meta = {}
    if meta.get("fingerprint") == bundle["fingerprint"]:
        bundle["changed_at"] = int(meta.get("changed_at") or 0)
    else:
        bundle["changed_at"] = int(time.time())
        try:
            with db(main_path) as c:
                c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                          "(key TEXT PRIMARY KEY, value TEXT)")
                c.execute(
                    "INSERT INTO selfbot_state (key,value) VALUES "
                    "(?,?) ON CONFLICT(key) DO UPDATE SET "
                    "value=excluded.value",
                    ("sync_meta_%d" % uid, json.dumps({
                        "fingerprint": bundle["fingerprint"],
                        "changed_at": bundle["changed_at"]})))
        except Exception:
            pass
    return bundle


def _sync_apply_tables(conn, tables, allow):
    applied = 0
    for table, spec in (tables or {}).items():
        if table not in allow or not isinstance(spec, dict):
            continue
        ddl = str(spec.get("sql") or "")
        if ddl.upper().startswith("CREATE TABLE"):
            try:
                conn.execute(ddl.replace(
                    "CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1)
                    if "IF NOT EXISTS" not in ddl.upper() else ddl)
            except Exception:
                pass
        cols = [r[1] for r in conn.execute(
            "PRAGMA table_info(%s)" % table)]
        if not cols:
            continue
        for row in spec.get("rows") or []:
            if not isinstance(row, dict):
                continue
            use = [c for c in cols if c in row]
            if not use:
                continue
            if table == "selfbot_state" and str(
                    row.get("key") or "").startswith(
                        _SYNC_STATE_SKIP):
                continue
            if table == "self_login":
                # Edit 83: newer local login_seq wins; stale peer
                # row must not reset verifying/needs_password.
                try:
                    cur = conn.execute(
                        "SELECT login_seq FROM self_login "
                        "WHERE id=1").fetchone()
                except Exception:
                    cur = None
                if cur and int(cur[0] or 0) > int(
                        row.get("login_seq") or 0):
                    continue
            if table == "helper_panel_state":
                # Edit 81: panel photo file_id/pending are LOCAL
                # runtime state of the helper polling HERE;
                # a peer bundle overwriting them mid-summon
                # emptied the inline result (پنل نمیاد).
                try:
                    cur = conn.execute(
                        "SELECT panel_photo_file_id, "
                        "panel_photo_pending FROM "
                        "helper_panel_state WHERE user_id=?",
                        (row.get("user_id"),)).fetchone()
                except Exception:
                    cur = None
                if cur and cur[0]:
                    row = dict(row)
                    row["panel_photo_file_id"] = cur[0]
                    row["panel_photo_pending"] = cur[1]
            conn.execute(
                "INSERT OR REPLACE INTO %s (%s) VALUES (%s)"
                % (table, ",".join(use),
                   ",".join("?" * len(use))),
                [row.get(c) for c in use])
            applied += 1
    return applied


def sync_apply_bundle(bundle, main_path=None, user_path=None):
    # Edit 92: peer bundles NEVER apply over local state again.
    return 0
    """Apply a peer bundle; returns rows applied (0 = skipped as
    stale/identical). Never logs values."""
    if not isinstance(bundle, dict):
        return 0
    uid = int(bundle.get("uid") or 0)
    if not uid:
        return 0
    main_path = main_path or MAIN_DB_PATH
    user_path = user_path or (
        main_path if uid == OWNER_ID else user_db_path(uid))
    meta = {}
    try:
        meta = json.loads(_main_state_get(
            "sync_meta_%d" % uid, "", main_path) or "{}")
    except Exception:
        meta = {}
    if meta.get("fingerprint") == bundle.get("fingerprint"):
        log("server_sync: skipped bundle uid=%d reason=same" % uid)
        return 0
    local_changed = int(meta.get("changed_at") or 0)
    remote_changed = int(bundle.get("changed_at") or 0)
    # Edit 78 ROOT: fresh peer has local rows (empty login/state
    # from setup) but NO session; changed_at/meta made it look
    # "newer/pre-replication" and every real bundle was skipped
    # forever (owner session=False, zero selves on new server).
    # A bundle carrying a session ALWAYS wins over a local copy
    # without one, regardless of clocks.
    def _bundle_has_session(b):
        for tbl in ("self_accounts", "self_login"):
            for r in ((b.get("user") or {}).get(tbl) or {}).get(
                    "rows") or []:
                if str(r.get("session_string") or "").strip():
                    return True
        return False
    _local_has_session = uid in known_session_uids([uid]) \
        if os.path.exists(user_path) else False
    if local_changed and remote_changed <= local_changed \
            and not (_bundle_has_session(bundle)
                     and not _local_has_session):
        log("server_sync: skipped bundle uid=%d reason=stale "
            "local_changed=%d remote_changed=%d"
            % (uid, local_changed, remote_changed))
        return 0
    applied = 0
    for _p in (main_path, user_path):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(_p)),
                        exist_ok=True)
        except Exception:
            pass
    with db(main_path) as c:
        applied += _sync_apply_tables(
            c, bundle.get("main"), SYNC_MAIN_TABLES)
        c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                  "(key TEXT PRIMARY KEY, value TEXT)")
        c.execute(
            "INSERT INTO selfbot_state (key,value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("sync_meta_%d" % uid, json.dumps({
                "fingerprint": bundle.get("fingerprint") or "",
                "changed_at": remote_changed})))
    if user_path != main_path or True:
        with db(user_path) as c:
            applied += _sync_apply_tables(
                c, bundle.get("user"), SYNC_USER_TABLES)
    # Edit 78: supervisor spawns from selfbot_accounts rows; a
    # bundle with a session but no account row (export race /
    # schema drift) must still create the row on the peer.
    if uid != OWNER_ID:
        try:
            with db(main_path) as c:
                c.execute("CREATE TABLE IF NOT EXISTS "
                          "selfbot_accounts (user_id INTEGER "
                          "PRIMARY KEY, expires_at INTEGER "
                          "DEFAULT 0, status TEXT DEFAULT 'active')")
                cols = [r[1] for r in c.execute(
                    "PRAGMA table_info(selfbot_accounts)")]
                if not c.execute("SELECT 1 FROM selfbot_accounts "
                                 "WHERE user_id=?", (uid,)).fetchone():
                    use = [x for x in ("user_id", "expires_at",
                                       "status") if x in cols]
                    vals = {"user_id": uid, "expires_at": 0,
                            "status": "active"}
                    c.execute("INSERT INTO selfbot_accounts (%s) "
                              "VALUES (%s)" % (",".join(use),
                              ",".join("?" * len(use))),
                              [vals[x] for x in use])
                    applied += 1
                    log("server_sync: created account row uid=%d"
                        % uid)
        except Exception as e:
            log("server_sync: account row create failed uid=%d %s"
                % (uid, e.__class__.__name__))
    log("server_sync: applied bundle uid=%d rows=%d"
        % (uid, applied))
    return applied


def _peer_health_ok(domain, timeout=5):
    """Any HTTP answer = alive; only a transport failure counts
    as down (a 404/500 still proves the peer process exists)."""
    if not domain:
        return False
    try:
        req = urllib.request.Request(
            "https://" + domain + "/",
            headers={"User-Agent": "teror-server-sync"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def _resolve_webhook_active(identity):
    """Edit 71: ask Telegram which domain holds the webhook —
    the one fact both diverging DB copies must agree on.
    Cached 60s in selfbot_state; on success also self-heals the
    local railway_migration copy's active flag. Returns
    'old'/'new'/None (probe failed / domain unknown)."""
    return "old"  # Edit 92: no webhook probe, single server.
    now = time.time()
    try:
        cached = _main_state_get("webhook_active_server", "")
        cached_at = float(_main_state_get(
            "webhook_active_at", "0") or 0)
    except Exception:
        cached, cached_at = "", 0
    if cached in ("old", "new") and now - cached_at < 60:
        return cached
    token = os.environ.get("BOT_TOKEN", "") or ""
    if not token:
        return cached if cached in ("old", "new") else None
    try:
        req = urllib.request.Request(
            "https://api.telegram.org/bot%s/getWebhookInfo" % token,
            headers={"User-Agent": "teror-server-sync"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        url = ((data.get("result") or {}).get("url") or "")
        domain = _clean_domain(url)
    except Exception as e:
        log("webhook probe failed (keeping last known active):",
            e.__class__.__name__)
        return cached if cached in ("old", "new") else None
    resolved = None
    if domain and domain == identity.get("old_domain"):
        resolved = "old"
    elif domain and domain == identity.get("new_domain"):
        resolved = "new"
    elif domain and domain == identity.get("this_domain"):
        resolved = identity["this_server"]
    if not resolved:
        return cached if cached in ("old", "new") else None
    _main_state_set("webhook_active_server", resolved)
    _main_state_set("webhook_active_at", str(int(now)))
    st = migration_state()
    if st.get("active") != resolved:
        log("split: local migration copy said active=%s, "
            "Telegram webhook says %s — self-healing"
            % (st.get("active"), resolved))
        st["active"] = resolved
        try:
            with db(MAIN_DB_PATH) as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS railway_migration "
                    "(id INTEGER PRIMARY KEY CHECK (id = 1), "
                    "state_json TEXT NOT NULL, "
                    "updated_at INTEGER NOT NULL)")
                c.execute(
                    "INSERT INTO railway_migration "
                    "(id, state_json, updated_at) VALUES (1, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET "
                    "state_json = excluded.state_json, "
                    "updated_at = excluded.updated_at",
                    (json.dumps(st, ensure_ascii=False), int(now)))
        except Exception as e:
            log("migration active self-heal failed:", e)
    return resolved


def _peer_sync_exchange(identity, running_uids, live_uids, cfg,
                        known, state):
    """Edit 73: POST heartbeat + encrypted bundles to the PEER's
    /server_sync.php (both directions — the active side used to
    never call out, so accounts created on the old volume never
    reached the new one). Falls back to legacy /miniapp/api.php
    on 404 (peer still on old code). Returns response dict/None;
    logs the real HTTP status (the old bare 'HTTPError' hid
    401-vs-404 for a day)."""
    return None  # Edit 92: sync exchange disabled.
    token = os.environ.get("BOT_TOKEN", "") or ""
    peer_domain = identity.get("peer_domain") or ""
    if not token or not peer_domain:
        return None
    # Edit 90 ROOT («همه‌چی سنگین شده»): every 30s tick exported
    # + encrypted + POSTed the FULL bundle set (~214KB) and the
    # peer applied it under write locks — panel/ping DB writes
    # queued behind it. Delta now: skip bundles whose
    # fingerprint matches what we last successfully sent;
    # force a full resend every 10 min (peer-reset safety).
    bundles = []
    _force_full90 = (time.time()
                     - float(state.get("sync_full_at") or 0) > 600)
    _sent_fp90 = state.setdefault("sync_sent_fp", {})
    for uid in live_uids:
        try:
            _b90 = sync_export_bundle(int(uid))
            if (not _force_full90
                    and _sent_fp90.get(int(uid))
                    == _b90.get("fingerprint")):
                continue
            bundles.append(_b90)
        except Exception as e:
            log("server_sync: bundle export failed uid=%s: %s"
                % (uid, e.__class__.__name__))
    payload = {
        "action": "server_sync", "v": 2, "sync_v": 115,
        "token_fp": hashlib.sha256(token.encode()).hexdigest()[:12],
        "ts": int(time.time()),
        "server_id": identity["this_server"],
        "domain": identity["this_domain"],
        "region": identity["region"],
        "running_uids": [int(u) for u in running_uids],
        "connected_uids": connected_uids_local(live_uids),
        "known_uids": known,
        "handover": {str(k): v for k, v in
                     _handover_load().items()},
        "effective_assignment": {str(k): v for k, v in
                                 assignment_cache_load().items()},
        "failover": bool(state.get("failover")),
        "epoch_seen": cfg["epoch"],
        "split": cfg,
        "known_fingerprints": {
            str(u): (json.loads(_main_state_get(
                "sync_meta_%d" % int(u), "", MAIN_DB_PATH)
                or "{}").get("fingerprint") or "")
            for u in live_uids},
        "bundles_enc": _sync_encrypt(
            token, json.dumps(bundles, ensure_ascii=False)),
    }
    # sig covers ts + sha256(bundles ct) — canonical across
    # Python/PHP JSON encoders (see server_sync.php).
    payload["sig"] = _sync_signature(
        token, payload["ts"],
        str(payload["bundles_enc"].get("ct") or "").encode())
    body = json.dumps(payload).encode()
    def _safe_prefix(raw):
        txt = raw.decode("utf-8", "replace") if isinstance(
            raw, (bytes, bytearray)) else str(raw or "")
        txt = re.sub(r"(?i)(bot)?token[^\s\"']*|sig[\"']?\s*[:=]\s*[\"'][^\"']+",
                     "[redacted]", txt)
        txt = "".join(ch if ch.isprintable() else " " for ch in txt)
        return " ".join(txt.split())[:160]
    for path in ("/server_sync.php", "/miniapp/api.php"):
        try:
            req = urllib.request.Request(
                "https://" + peer_domain + path, data=body,
                headers={"Content-Type": "application/json",
                         "User-Agent": "teror-server-sync"})
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    status, raw = resp.status, resp.read()
            except urllib.error.HTTPError as e:
                status, raw = e.code, e.read()
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                # Edit 76 root: peer fatal/HTML/old-code 200 used to
                # raise JSONDecodeError and NEVER try fallback.
                log("server_sync failed: HTTP %s non-JSON on %s%s "
                    "body=%r" % (status, peer_domain, path,
                                 _safe_prefix(raw)))
                continue
            if isinstance(data, dict) and data.get("ok"):
                for _b90 in bundles:
                    _sent_fp90[int(_b90.get("uid") or 0)] = \
                        _b90.get("fingerprint")
                if _force_full90:
                    state["sync_full_at"] = time.time()
                if not data.get("bundles_enc"):
                    log("server_sync: peer %s ok but no bundles "
                        "(old code? sync_v=%s) — redeploy peer"
                        % (path, data.get("sync_v")))
                enc = data.get("bundles_enc")
                if enc:
                    try:
                        remote = json.loads(_sync_decrypt(
                            token, enc).decode("utf-8", "replace"))
                        _rows = sum(sync_apply_bundle(b)
                                    for b in remote or [])
                        log("server_sync: peer bundles=%d "
                            "applied_rows=%d peer_applied=%s "
                            "peer_skipped=%s peer_rejected=%s"
                            % (len(remote or []), _rows,
                               data.get("applied"),
                               data.get("skipped"),
                               data.get("rejected")))
                    except Exception as e:
                        log("server_sync: bundle apply failed:",
                            e.__class__.__name__)
                return data
            log("server_sync failed: HTTP %s on %s%s error=%s body=%r"
                % (status, peer_domain, path,
                   (data or {}).get("error"), _safe_prefix(raw)))
            if status == 401 or (data or {}).get("error") in (
                    "sync auth failed", "token_mismatch"):
                # Edit 78: BOT_TOKEN differs between servers (or
                # clock skew) — fail LOUDLY, record for UI, and
                # do NOT double-post to legacy api.php (that was
                # the mystery 401 alongside every sync 200).
                _mine = hashlib.sha256(
                    token.encode()).hexdigest()[:12]
                _peer = str((data or {}).get("token_fp") or "?")
                log("server_sync: AUTH FAILED — BOT_TOKEN "
                    "mismatch? mine_fp=%s peer_fp=%s; bundles "
                    "NOT applied, selves cannot start on peer"
                    % (_mine, _peer))
                try:
                    _main_state_set("sync_auth_error", json.dumps({
                        "at": int(time.time()), "mine_fp": _mine,
                        "peer_fp": _peer}))
                except Exception:
                    pass
                return None
            if status in (404, 405, 500, 502, 503):
                continue
            return None
        except Exception as e:
            log("server_sync failed:", e.__class__.__name__, path)
            continue
    return None

def _live_uids_from_db():
    """Live subscriber uids currently in main DB (post-bundle)."""
    out = set()
    try:
        with db(MAIN_DB_PATH) as c:
            for r in c.execute("SELECT * FROM selfbot_accounts"):
                row = dict(r)
                if subscription_live(row):
                    out.add(int(row["user_id"]))
    except Exception:
        pass
    return out


def refresh_split(running_uids, live_uids, state):
    """One supervisor split tick (blocking; call via to_thread).

    state: the supervisor's mutable dict {last_peer_ok, failover,
    started_at}. Returns {identity, mode, assignment, failover,
    peer_ok}. On the active server: compute + persist assignment,
    write own heartbeat, peer_ok = peer heartbeat fresh. On the
    peer: sync from the active server, cache everything; a failed
    sync keeps the last-known partition (never guesses). Failover
    only after SPLIT_FAILOVER_AFTER_SEC unseen AND health probe
    failing — a partition can still double-run, see the UI note.
    """
    # Edit 92: local-only tick. No peer exchange, no bundle
    # apply, no webhook probe, no assignment gating — the
    # 120s sync tick overwriting panel/helper state is gone.
    state["failover"] = False
    try:
        _main_state_set("split_failover", "0")
        _main_state_set("split_mode", "off")
        _main_state_set("split_explicit", "0")
        _main_state_set("split_explicit87", "0")
    except Exception:
        pass
    _ident92 = server_identity()
    _assign92 = {int(u): "old" for u in live_uids}
    return {"identity": _ident92, "mode": "off",
            "assignment": _assign92, "desired": _assign92,
            "failover": False, "peer_ok": True}
    identity = server_identity()
    if identity["has_peer"]:
        # Edit 71: resolve active from Telegram's webhook before
        # deciding who runs what (diverging state copies made
        # BOTH sides peer and killed پنل everywhere).
        if _resolve_webhook_active(identity):
            identity = server_identity()
    now = time.time()
    state.setdefault("started_at", now)
    state.setdefault("last_peer_ok", state["started_at"])
    peer_ok = True
    assignment = assignment_cache_load()
    cfg = split_config()
    if not identity["has_peer"]:
        state["failover"] = False
        _main_state_set("split_failover", "0")
        return {"identity": identity, "mode": "off",
                "assignment": {int(u): identity["this_server"]
                               for u in live_uids},
                "failover": False, "peer_ok": True}
    known = known_session_uids(live_uids)
    prev_effective = assignment_cache_load()
    # Exchange first (bundles + heartbeat + handover), then decide.
    data73 = _peer_sync_exchange(identity, running_uids,
                                 live_uids, cfg, known, state)
    peer_ok = bool(data73)
    # Edit 76: bundles just applied may have created account rows
    # on an empty peer — include them THIS tick, not next minute.
    live_uids = sorted(set(int(u) for u in live_uids)
                       | _live_uids_from_db() | {OWNER_ID})
    heartbeats = {}
    if data73:
        for sid, hb in (data73.get("heartbeats") or {}).items():
            if isinstance(hb, dict):
                heartbeats[sid] = hb
                _main_state_set("server_hb_" + sid,
                                json.dumps(hb, ensure_ascii=False))
        # Edit 75: config adoption ONLY strictly newer, both
        # directions — the old "non-active always adopts" let a
        # stale peer response flip epoch/ratio back and forth.
        _r_at = int(data73.get("split_updated_at") or 0)
        _r_epoch = int(data73.get("epoch") or 0)
        if (_r_at > cfg.get("updated_at", 0)
                or (_r_at == cfg.get("updated_at", 0)
                    and _r_epoch > cfg.get("epoch", 0))):
            _exp87 = bool(data73.get("explicit87"))
            cfg = {"mode": (data73.get("mode") or "off")
                   if _exp87 else "off",
                   "explicit": bool(data73.get("explicit"))
                   and _exp87,
                   "explicit87": _exp87,
                   "ratio_new": int(data73.get("ratio_new") or 50),
                   "epoch": _r_epoch, "updated_at": _r_at}
            _main_state_set("split_mode", cfg["mode"])
            _main_state_set("split_explicit",
                            "1" if cfg["explicit"] else "0")
            _main_state_set("split_explicit87",
                            "1" if _exp87 else "0")
            _main_state_set("split_ratio_new", str(cfg["ratio_new"]))
            _main_state_set("split_epoch", str(cfg["epoch"]))
            _main_state_set("split_updated_at",
                            str(cfg.get("updated_at", 0)))
            log("split: adopted newer config epoch=%d mode=%s "
                "ratio=%d" % (cfg["epoch"], cfg["mode"],
                              cfg["ratio_new"]))
        # Merge peer handover records (newer since/started wins).
        remote_ho = data73.get("handover") or {}
        if isinstance(remote_ho, dict) and remote_ho:
            local_ho = _handover_load()
            changed = False
            for k, v in remote_ho.items():
                if not isinstance(v, dict):
                    continue
                uid = int(k)
                cur = local_ho.get(uid) or {}
                if (int(v.get("seq") or 0),
                        int(v.get("since") or v.get("started") or 0)) > \
                        (int(cur.get("seq") or 0),
                         int(cur.get("since")
                             or cur.get("started") or 0)):
                    local_ho[uid] = v
                    changed = True
            if changed:
                _handover_save(local_ho)
    # Heartbeats from state (peer written by server_sync too).
    for sid in ("old", "new"):
        if sid not in heartbeats:
            try:
                hb = json.loads(_main_state_get(
                    "server_hb_" + sid, "") or "null")
            except Exception:
                hb = None
            if isinstance(hb, dict):
                heartbeats[sid] = hb
    this = identity["this_server"]
    peer = identity["peer_server"]
    connected_by = {this: connected_uids_local(live_uids)}
    target_fresh = {this: True, peer: False}
    hb_peer = heartbeats.get(peer) or {}
    if hb_peer:
        target_fresh[peer] = (
            now - float(hb_peer.get("at") or 0)
            <= SPLIT_HEARTBEAT_FRESH_SEC)
        if isinstance(hb_peer.get("connected_uids"), list):
            connected_by[peer] = [int(u) for u in
                                  hb_peer["connected_uids"]]
        if not peer_ok and target_fresh[peer]:
            peer_ok = True
    desired, _stranded = compute_assignment(
        live_uids, cfg["mode"], cfg["ratio_new"],
        identity["active_server"], known_on=None)
    if cfg["mode"] != "split":
        # Split off: effective = desired (owner old, subs active);
        # gate is off anyway except owner-home protection.
        assignment = desired
        _handover_save({})
    else:
        # Prereq diagnostics only where trial target is THIS
        # server (we can inspect our own volume truthfully).
        prereq_ok = {}
        for uid, want in desired.items():
            if want == this and uid != OWNER_ID:
                pr = account_prereqs(uid)
                # Edit 81: helper is OPTIONAL (some accounts
                # legitimately have none — panel text fallback).
                # Requiring it failback-looped helperless
                # accounts every cooldown, forever.
                prereq_ok[uid] = bool(pr.get("session")
                                      and pr.get("api_creds"))
                if not prereq_ok[uid]:
                    log("split trial prereqs uid=%d session=%s "
                        "api_creds=%s helper=%s" % (
                            uid, pr["session"], pr["api_creds"],
                            pr["helper"]))
        assignment, handover, events = effective_assignment(
            desired, prev_effective, connected_by,
            _handover_load(), now=int(now), epoch=cfg["epoch"],
            prereq_ok=prereq_ok, target_fresh=target_fresh,
            running_by={this: [int(u) for u in running_uids],
                        peer: [int(u) for u in
                               (hb_peer.get("running_uids")
                                or [])]})
        for ev in events:
            log(ev)
        _handover_save(handover)
    assignment_cache_save(assignment, cfg["epoch"])
    _main_state_set("split_desired_json", json.dumps(
        {str(k): v for k, v in desired.items()}))
    _main_state_set("server_hb_" + this, json.dumps({
        "server_id": this, "at": int(now),
        "domain": identity["this_domain"],
        "region": identity["region"],
        "running_uids": [int(u) for u in running_uids],
        "connected_uids": connected_by[this],
        "known_uids": known,
        "failover": bool(state.get("failover")),
        "epoch_seen": cfg["epoch"],
    }, ensure_ascii=False))
    if peer_ok:
        state["last_peer_ok"] = now
        if state.get("failover"):
            log("split: peer is back — leaving failover")
        state["failover"] = False
    elif cfg["mode"] == "split" and not state.get("failover") \
            and now - state.get("last_peer_ok", now) \
            > SPLIT_FAILOVER_AFTER_SEC \
            and not _peer_health_ok(identity["peer_domain"]):
        # Edit 87: no failover in safe rollback (cfg off).
        state["failover"] = True
        log("split: peer unreachable for >%ds and health probe "
            "failed — FAILOVER: running all accounts here"
            % SPLIT_FAILOVER_AFTER_SEC)
    _main_state_set("split_failover",
                    "1" if state.get("failover") else "0")
    return {"identity": identity, "mode": cfg["mode"],
            "assignment": assignment, "desired": desired,
            "failover": bool(state.get("failover")),
            "peer_ok": peer_ok}


def server_specs_lines(owner_view=False):
    """Edit 70 مشخصات: which server THIS account runs on, which
    holds webhook/mini-app/attacker, split + peer state. Always
    shown (single server = one honest line)."""
    identity = server_identity()
    lines = ["", "<b>🖥 سرور:</b>",
             "این سلف روی: <b>%s</b>" % identity["this_label_fa"]]
    # Domain/region are infra detail: owners/admins only (the
    # mini-app domain is not public). Everyone gets the label.
    if owner_view and identity["this_domain"]:
        lines.append("🌐 دامنه این سرور: <code>%s</code>"
                     % html.escape(identity["this_domain"]))
    if owner_view and identity["region"]:
        lines.append("📍 ریجن: <b>%s</b>"
                     % html.escape(str(identity["region"])))
    if not identity["has_peer"]:
        lines.append("سرور دومی وجود نداره؛ همه‌چیز روی همین سروره.")
        return lines
    lines.append("وبهوک + مینی‌اپ + اتکر روی: <b>%s</b>"
                 % identity["active_label_fa"])
    cfg = split_config()
    if cfg["mode"] == "split":
        lines.append("⚖️ تقسیم بار: <b>%d٪</b> سلف‌ها روی سرور جدید، "
                     "بقیه روی سرور اصلی" % cfg["ratio_new"])
    else:
        lines.append("⚖️ تقسیم بار: خاموش (همه‌ی سلف‌ها روی سرور اصلی، سرور جدید آماده‌باش)")
    if _main_state_get("split_failover", "0") == "1":
        lines.append("🚨 سرور مقابل در دسترس نیست؛ این سرور موقتاً "
                     "همه‌ی اکانت‌ها رو اجرا می‌کنه (فیل‌اوور).")
    else:
        try:
            hb = json.loads(_main_state_get(
                "server_hb_" + identity["peer_server"], "") or "null")
        except Exception:
            hb = None
        if isinstance(hb, dict) and hb.get("at"):
            age = max(0, int(time.time() - float(hb["at"])))
            lines.append("سرور مقابل: %s (آخرین ضربان %d ثانیه پیش)"
                         % ("آنلاین ✅" if age <= SPLIT_HEARTBEAT_FRESH_SEC
                            else "آفلاین/بی‌ضربان ⚠️", age))
    return lines


def video_link_is_on(path=None):
    """Edit 41 — the تبدیل به لینک toggle (کنترل گزینه‌ها):
    when off the command stays silent, like downloader-off.
    Default ON (a missing key = the command works as before)."""
    return global_feature_enabled("videolink") and get_state("video_link_on", "1", path) == "1"


# ---- Edit 50: پیوی guard / پنل photo options / clock font sets ----
# All persisted per account in selfbot_state (the account's own DB),
# so the panel toggles and the typed commands always mirror each
# other and survive restarts/deploys. Defaults are OFF (a missing
# key = the feature never ran), exactly like the clock toggles.
def pv_lock_is_on(path=None):
    """قفل پیوی: incoming PV messages are deleted for both sides."""
    return global_feature_enabled("pv_lock") and global_feature_enabled("pv") and get_state("pv_lock_on", "0", path) == "1"


def pv_block_is_on(path=None):
    """پیوی بلاک: anyone messaging in PV is deleted + blocked."""
    return global_feature_enabled("pv_block") and global_feature_enabled("pv") and get_state("pv_block_on", "0", path) == "1"


def _pv_user_set(key, path=None):
    """A persisted set of user ids (JSON list in selfbot_state)."""
    try:
        data = json.loads(get_state(key, "", path) or "[]")
        return {int(x) for x in data if int(x) > 0}
    except Exception:
        return set()


def _pv_user_set_save(key, ids, path=None):
    set_state(key, json.dumps(sorted(int(x) for x in ids)), path=path)


def _pv_expiry_map(key, path=None):
    """{uid: expires_at} for timed PV mute/ban (Edit 54);
    0/absent = دائمی. Aged Edit 53 state has only the id list,
    which means forever — preserved exactly."""
    try:
        data = json.loads(get_state(key, "", path) or "{}")
        return {int(k): int(v or 0) for k, v in data.items()
                if int(k) > 0}
    except Exception:
        return {}


def _pv_expiry_save(key, mapping, path=None):
    set_state(key, json.dumps(
        {str(int(k)): int(v or 0) for k, v in mapping.items()
         if int(k) > 0}), path=path)


def _pv_active_users(list_key, exp_key, path=None, now=None):
    now = int(time.time()) if now is None else int(now)
    ids = _pv_user_set(list_key, path)
    exp = _pv_expiry_map(exp_key, path)
    return {uid for uid in ids
            if not exp.get(uid) or exp[uid] > now}


def pv_muted_users(path=None):
    """سکوت پیوی: users whose PV messages auto-delete silently
    (timed mutes drop out at expiry, Edit 54)."""
    return _pv_active_users("pv_muted", "pv_muted_exp", path)


def pv_banned_users(path=None):
    """بن پیوی: users blocked via the self (kept for the panel;
    timed bans drop out at expiry and auto-unblock)."""
    return _pv_active_users("pv_banned", "pv_banned_exp", path)


def touch_panel_instance(token, chat_id, msg_id, inline_id,
                         path=None, uid=None):
    """Edit 54 — panel idle auto-close: refresh the tapped
    panel instance's last-activity ts. Token first, then the
    instance matching chat/message, then the newest instance
    (inline callbacks carry no chat/message ids)."""
    try:
        data = panel_instances104(uid, path=path)
        if not isinstance(data, dict) or not data:
            return False
        now = int(time.time())
        target = None
        if token and isinstance(data.get(token), dict):
            target = token
        elif chat_id and msg_id:
            for tok, inst in data.items():
                if int((inst or {}).get("chat_id") or 0) == \
                        int(chat_id) and int(
                        (inst or {}).get("message_id") or 0) == \
                        int(msg_id):
                    target = tok
                    break
        if target is None:
            target = max(data.items(),
                         key=lambda kv: (kv[1] or {}).get(
                             "ts", 0))[0]
        data[target]["ts"] = now
        data[target]["last_tap"] = now
        set_state(panel_key104("panel_instances", uid),
                  json.dumps(data), path=path)
        return True
    except Exception:
        return False


def pv_lock_notified_users(path=None):
    """Users already told «پیوی قفل شده...» once (first message)."""
    return _pv_user_set("pv_lock_notified", path)


# پنل page (Edit 50): what the PHOTO panel shows. مشخصات / قیمت ارز
# are toggles only for now (Ali: «بعدا کامل میکنیم» — persisted, no
# photo element yet); بیوگرافی draws the bio box under آنلاین.
PANEL_OPTION_KEYS = ("panel_opt_specs", "panel_opt_currency",
                     "panel_opt_bio")


def panel_option_is_on(key, path=None):
    feat = {"panel_opt_specs": "panel_specs",
            "panel_opt_currency": "panel_currency",
            "panel_opt_bio": "panel_bio"}.get(key, "panelopts")
    return (global_feature_enabled("panelopts")
            and global_feature_enabled(feat)
            and get_state(key, "0", path) == "1")


def clock_font_selection(path=None):
    """The selected ساعت fonts (پروفایل picker); [] = legacy."""
    return parse_font_selection(get_state("clock_fonts", "", path))


def bio_clock_font_selection(path=None):
    """The selected ساعت بیو fonts (independent set); [] = legacy."""
    return parse_font_selection(get_state("bio_clock_fonts", "", path))


# ---- Edit 52: متفرقه / چت state (all default OFF) ----
PRESENCE_KEYS = tuple(PRESENCE_COMMANDS.values())
CHAT_FORMAT_KEYS = tuple(CHAT_FORMAT_COMMANDS.values())


def presence_is_on(key, path=None):
    return (global_feature_enabled("misc")
            and global_feature_enabled(key)
            and get_state(key, "0", path) == "1")


def chat_format_is_on(key, path=None):
    return (global_feature_enabled("chat")
            and global_feature_enabled(key)
            and get_state(key, "0", path) == "1")


def word_filter_words(path=None):
    """فیلتر کلمه list (JSON in selfbot_state)."""
    try:
        data = json.loads(get_state("word_filter", "", path) or "[]")
        return [str(w) for w in data if str(w).strip()]
    except Exception:
        return []


def word_filter_save(words, path=None):
    seen = []
    for w in words or []:
        w = str(w).strip()
        if w and w not in seen:
            seen.append(w)
    set_state("word_filter", json.dumps(seen, ensure_ascii=False),
              path=path)
    return seen


def lastseen_watch(path=None):
    """چک لست سین target: {'user_id','username','name','online'}."""
    try:
        data = json.loads(get_state("lastseen_watch", "", path) or "{}")
        return data if isinstance(data, dict) and data.get("user_id") \
            else {}
    except Exception:
        return {}


def counter_state_save(counter, path=None):
    """Persist شمارش پیام (chat, count, counter-message id,
    via_helper) so a restart resumes the SAME counter instead of
    silently dropping it (Edit 52 fix)."""
    if not counter:
        set_state("counter_on", "0", path=path)
        set_state("counter_state", "", path=path)
        return
    set_state("counter_on", "1", path=path)
    set_state("counter_chat", str(int(counter.get("chat_id") or 0)),
              path=path)
    set_state("counter_state", json.dumps({
        "chat_id": int(counter.get("chat_id") or 0),
        "count": int(counter.get("count") or 0),
        "msg_id": int(counter.get("msg_id") or 0),
        "via_helper": bool(counter.get("via_helper")),
        "inline_message_id": str(
            counter.get("inline_message_id") or ""),
        "reg": str(counter.get("reg") or ""),
        "started_at": int(counter.get("started_at") or 0),
    }), path=path)


def counter_state_load(path=None):
    """The persisted counter dict, or None when off/absent."""
    if get_state("counter_on", "0", path) != "1":
        return None
    try:
        data = json.loads(get_state("counter_state", "", path) or "{}")
    except Exception:
        data = {}
    if not isinstance(data, dict) or not data.get("chat_id") \
            or not (data.get("msg_id")
                    or data.get("inline_message_id")):
        # Edit 105 ROOT («یهو وسط چت میاد پیام های شمارش شده رو
        # میفرسته»): a persisted counter with NO edit target
        # (pre-fix row / start send failed / message deleted)
        # used to RECREATE its message on the next chat message
        # — a surprise send mid-chat, possibly days later after
        # a restart. No target = dead counter: clear it, never
        # send. Only an explicit شمارش پیام روشن sends one.
        counter_state_save(None, path=path)
        return None
    return {
        "chat_id": int(data.get("chat_id") or 0),
        "count": int(data.get("count") or 0),
        "msg_id": int(data.get("msg_id") or 0),
        "via_helper": bool(data.get("via_helper")),
        "inline_message_id": str(data.get("inline_message_id") or ""),
        "reg": str(data.get("reg") or ""),
        "started_at": int(data.get("started_at") or 0),
    }


def reset_all_user_data(uid, path=None, main_path=None):
    """Edit 52 — «حذف کامل اطلاعات»: wipe EVERYTHING stored for one
    user so an old account behaves exactly like a brand-new one:
    helper row, panel state + pending actions, ALL selfbot_state
    (toggles/presence/filters/pv lists/font sets/panel options/
    counters/watches), enemies, managers, recent rows + cache
    files, dl/ files ledgered to them, and the SESSION (they log
    in fresh). Also drops a stale self_helper row for this uid in
    the MAIN db (pre-Edit-39 leftover that shadowed the real row).
    The subscription row (selfbot_accounts) stays. Returns a small
    stats dict. Never raises."""
    uid = int(uid)
    stats = {"files": 0, "bytes": 0}
    db_path = path or DB_PATH
    # Cache files first (paths from the recent rows + the dir).
    try:
        cache_dir = cache_dir_for(db_path)
        for _mtime, fpath, size in _dir_entries(cache_dir):
            try:
                os.remove(fpath)
                stats["files"] += 1
                stats["bytes"] += size
            except OSError:
                pass
    except Exception as e:
        log("reset_all: cache wipe failed:", e)
    # dl/ files ledgered to this user.
    try:
        base = _storage_base_dir()
        ledger = _dl_ledger(main_path)
        keep = {}
        for name, meta in ledger.items():
            if int((meta or [0, 0])[1] or 0) == uid:
                fpath = os.path.join(base, "dl", name)
                try:
                    size = os.path.getsize(fpath)
                    os.remove(fpath)
                    stats["files"] += 1
                    stats["bytes"] += size
                except OSError:
                    pass
            else:
                keep[name] = meta
        _dl_ledger_save(keep, main_path)
    except Exception as e:
        log("reset_all: dl wipe failed:", e)
    for table in ("self_helper", "helper_panel_state",
                  "helper_actions", "selfbot_state", "selfbot_enemies",
                  "selfbot_managers", "selfbot_recent", "self_accounts",
                  "self_lease", "gdrive_tokens"):
        try:
            with db(db_path) as c:
                if table in ("self_helper", "helper_panel_state",
                             "helper_actions"):
                    c.execute(
                        "DELETE FROM %s WHERE user_id = ?" % table,
                        (uid,))
                else:
                    c.execute("DELETE FROM %s" % table)
        except Exception:
            pass  # table may not exist on a fresh db
    # Stale helper row in the MAIN db (old accounts): the helper
    # process used to prefer it over the user's own row.
    main_db = main_path or MAIN_DB_PATH
    if os.path.abspath(main_db) != os.path.abspath(db_path):
        try:
            with db(main_db) as c:
                c.execute(
                    "DELETE FROM self_helper WHERE user_id = ?", (uid,))
        except Exception:
            pass
    # Edit 52 fix — the login row goes too (phone/code/password
    # AND the stored API ID/Hash): a fresh account has no row.
    try:
        with db(db_path) as c:
            c.execute("DELETE FROM self_login")
    except Exception:
        pass
    log("reset_all: wiped user %d (%s)" % (uid, stats))
    return stats


def ensure_recent_table(path=None):
    with db(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_recent"
            "(chat_id INTEGER, msg_id INTEGER, sender_id INTEGER, "
            "sender_name TEXT, sender_username TEXT, date INTEGER, "
            "text TEXT, media_type TEXT, media_path TEXT, "
            "PRIMARY KEY (chat_id, msg_id))"
        )
        # Edit 33 — is_ttl marks timed media (the mini app counts
        # "تایم‌دارها" from it). Old rows have no column; add it.
        try:
            c.execute("ALTER TABLE selfbot_recent ADD COLUMN is_ttl INTEGER DEFAULT 0")
        except Exception:
            pass
        # Edit 53 — ریسنت گروه/چنل: which kind of chat + its title
        # (old rows: '' = PV, the only kind cached before).
        for col in ("chat_kind TEXT DEFAULT ''",
                    "chat_title TEXT DEFAULT ''"):
            try:
                c.execute("ALTER TABLE selfbot_recent ADD COLUMN "
                          + col)
            except Exception:
                pass


def cache_message(chat_id, msg_id, sender_id, sender_name, sender_username,
                  date, text, media_type, media_path, is_ttl=False, path=None,
                  chat_kind="", chat_title=""):
    try:
        ensure_recent_table(path)
        with db(path) as c:
            c.execute(
                "INSERT OR REPLACE INTO selfbot_recent "
                "(chat_id, msg_id, sender_id, sender_name, sender_username, "
                "date, text, media_type, media_path, is_ttl, chat_kind, "
                "chat_title) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(chat_id), int(msg_id), int(sender_id or 0),
                 sender_name or "", sender_username or "", int(date or 0),
                 text or "", media_type or "", media_path or "",
                 1 if is_ttl else 0, chat_kind or "", chat_title or ""),
            )
    except Exception as e:
        log("recent cache failed:", e)


def update_cached_path(chat_id, msg_id, media_path, path=None):
    """Edit 38 — a background arrival download finished: point the
    cached row at the file it produced (the row was cached first
    with an empty path, so the row always exists by now)."""
    try:
        ensure_recent_table(path)
        with db(path) as c:
            c.execute(
                "UPDATE selfbot_recent SET media_path = ? "
                "WHERE chat_id = ? AND msg_id = ?",
                (media_path or "", int(chat_id), int(msg_id)),
            )
    except Exception as e:
        log("recent path update failed:", e)


def get_cached(chat_id, msg_id, path=None):
    try:
        ensure_recent_table(path)
        with db(path) as c:
            r = c.execute(
                "SELECT * FROM selfbot_recent WHERE chat_id = ? AND msg_id = ?",
                (int(chat_id), int(msg_id)),
            ).fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("recent read failed:", e)
        return None


def get_cached_any(msg_id, path=None):
    """Most recent cached row with this message id, any chat.

    Edit 30 — the bug that broke recent: Telegram's
    updateDeleteMessages (private chats) carries NO peer, so
    Telethon's MessageDeleted event has chat_id=None there. The old
    code looked the row up by (None, msg_id) and always missed it.
    Message ids are per-chat, so two chats can share one id; the
    most recent row is the best guess and the cache is small."""
    try:
        ensure_recent_table(path)
        with db(path) as c:
            r = c.execute(
                "SELECT * FROM selfbot_recent WHERE msg_id = ? "
                "ORDER BY date DESC LIMIT 1",
                (int(msg_id),),
            ).fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("recent any-read failed:", e)
        return None


def get_cached_private(msg_id, path=None):
    """Edit 53 — the ONLY safe fallback for a peer-less delete
    event (updateDeleteMessages = private chats): rows from
    PRIVATE chats (chat_id > 0) with this message id, newest
    first. The old any-chat fallback matched group/channel
    deletes against cached PV rows with a colliding id and
    "recovered" old PV messages nobody deleted — the flood Ali
    reported."""
    try:
        ensure_recent_table(path)
        with db(path) as c:
            r = c.execute(
                "SELECT * FROM selfbot_recent WHERE msg_id = ? "
                "AND chat_id > 0 ORDER BY date DESC LIMIT 1",
                (int(msg_id),),
            ).fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("recent private-read failed:", e)
        return None


def delete_cached(chat_id, msg_id, remove_file=True, path=None):
    row = get_cached(chat_id, msg_id, path)
    try:
        with db(path) as c:
            c.execute(
                "DELETE FROM selfbot_recent WHERE chat_id = ? AND msg_id = ?",
                (int(chat_id), int(msg_id)),
            )
    except Exception as e:
        log("recent delete failed:", e)
    if remove_file and row and row.get("media_path"):
        try:
            os.remove(row["media_path"])
        except OSError:
            pass


def cache_dir_size(cache_dir=None):
    """Total bytes of the files in the recent cache dir (Edit 38 —
    the disk guard: no new arrival download starts over the cap)."""
    d = cache_dir or CACHE_DIR
    total = 0
    try:
        for name in os.listdir(d):
            try:
                total += os.path.getsize(os.path.join(d, name))
            except OSError:
                pass
    except OSError:
        pass
    return total


def _dir_entries(directory):
    """[(mtime, path, size)] recursively (Edit 101: nested cache
    media was invisible to cleanup, so emergency freed 0)."""
    entries = []
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = [d for d in dirnames
                       if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                if os.path.islink(path):
                    continue
                st = os.stat(path)
                entries.append((st.st_mtime, path, st.st_size))
            except OSError:
                pass
    return entries


def _clear_recent_media_path(media_path, db_path):
    try:
        with db(db_path) as c:
            c.execute(
                "UPDATE selfbot_recent SET media_path = '' "
                "WHERE media_path = ?",
                (media_path,),
            )
    except Exception:
        pass


def prune_cache(path=None, max_bytes=None, max_rows=None, now=None):
    """Keep the recent cache bounded: 7 days / 500 rows, OLDEST
    first, plus a total-size cap (oldest files first; their rows'
    media_path is cleared so a later deletion never points at a
    file that is gone).
    Edit 51 — the row-cap query used ORDER BY date ASC ... OFFSET
    500, which selects the NEWEST rows past the cap and deleted
    those, keeping the oldest 500 forever. It now deletes exactly
    the oldest excess. Returns a small stats dict for tests/logs."""
    db_path = path if isinstance(path, str) else DB_PATH
    cap = CACHE_MAX_BYTES if max_bytes is None else int(max_bytes)
    rows_cap = CACHE_MAX_ROWS if max_rows is None else int(max_rows)
    now = int(time.time()) if now is None else int(now)
    stats = {"rows": 0, "files": 0, "bytes": 0}
    try:
        ensure_recent_table(path)
        with db(path) as c:
            old = c.execute(
                "SELECT chat_id, msg_id, media_path FROM selfbot_recent "
                "WHERE date < ?",
                (now - CACHE_MAX_AGE,),
            ).fetchall()
            c.execute(
                "DELETE FROM selfbot_recent WHERE date < ?",
                (now - CACHE_MAX_AGE,),
            )
            count = c.execute(
                "SELECT COUNT(*) FROM selfbot_recent").fetchone()[0]
            excess = max(0, int(count) - rows_cap)
            over = []
            if excess:
                over = c.execute(
                    "SELECT chat_id, msg_id, media_path FROM selfbot_recent "
                    "ORDER BY date ASC, rowid ASC LIMIT ?",
                    (excess,),
                ).fetchall()
                c.execute(
                    "DELETE FROM selfbot_recent WHERE rowid IN "
                    "(SELECT rowid FROM selfbot_recent "
                    "ORDER BY date ASC, rowid ASC LIMIT ?)",
                    (excess,),
                )
        stats["rows"] = len(old) + len(over)
        for row in list(old) + list(over):
            media_path = row[2] if len(row) > 2 else None
            if media_path:
                try:
                    size = os.path.getsize(media_path)
                    os.remove(media_path)
                    stats["files"] += 1
                    stats["bytes"] += size
                except OSError:
                    pass
        # Total-size cap: oldest files first.
        entries = sorted(_dir_entries(cache_dir_for(db_path)))
        total = sum(e[2] for e in entries)
        for _mtime, file_path, size in entries:
            if total <= cap:
                break
            try:
                os.remove(file_path)
            except OSError:
                continue
            total -= size
            stats["files"] += 1
            stats["bytes"] += size
            _clear_recent_media_path(file_path, db_path)
    except Exception as e:
        log("recent prune failed:", e)
    return stats


# Edit 51 — whole-volume storage hygiene. Writers on /data: the
# DBs (small), dl/ (converted links, 7 days, previously NO total
# cap), and one recent-cache dir per account (each capped at 2 GB
# alone — owner + subscribers together could fill the volume),
# plus temp downloads that live in those cache dirs. cleanup_
# storage() is the self-heal: expired dl files, dl total cap, stale
# temp files, and a GLOBAL cap across all cache dirs, oldest first.
_TEMP_PREFIXES = (
    "panel_", "id_", "vn_", "dl_", "upd_", "stk_", "gif_",
    "ac_", "save_",
)


def _storage_base_dir(base_dir=None):
    if base_dir:
        return os.path.abspath(base_dir)
    return os.path.dirname(os.path.abspath(MAIN_DB_PATH))


def _cache_dirs(base_dir):
    dirs = []
    try:
        for name in sorted(os.listdir(base_dir)):
            path = os.path.join(base_dir, name)
            # Edit 101: anon_cache_<owner> thumbs/media are
            # disposable too — excluding them freed 0 in emergency.
            if name == "selfbot_cache" or name.startswith(
                    ("selfbot_cache_", "anon_cache_")):
                if os.path.isdir(path):
                    dirs.append(path)
    except OSError:
        pass
    return dirs


def _db_path_for_cache_dir(cache_dir, base_dir):
    name = os.path.basename(cache_dir.rstrip(os.sep))
    if name == "selfbot_cache":
        return os.path.join(base_dir, os.path.basename(MAIN_DB_PATH))
    if not name.startswith("selfbot_cache_"):
        return None
    uid = name[len("selfbot_cache_"):]
    if uid.isdigit():
        return os.path.join(base_dir, "selfbot_%s.db" % uid)
    return None


def _evict_oldest(entries, bytes_to_free, base_dir=None,
                  protect_newer_than=None):
    """Delete oldest (mtime, path, size) entries until bytes_to_free
    is reclaimed. Cache files clear their recent row. Returns the
    bytes actually freed."""
    freed = 0
    for mtime, path, size in sorted(entries):
        if freed >= bytes_to_free:
            break
        if protect_newer_than is not None and mtime > protect_newer_than:
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        freed += size
        if base_dir:
            db_path = _db_path_for_cache_dir(os.path.dirname(path), base_dir)
            if db_path:
                _clear_recent_media_path(path, db_path)
    return freed


_DISPOSABLE_ROOT_SUFFIXES101 = (".log", ".tmp", ".part", ".crdownload")
_DISPOSABLE_ROOT_PREFIXES101 = _TEMP_PREFIXES + (
    "anon_save_", "tmp", "temp_")


def _disposable_entries101(base):
    """Every store-nothing file cleanup may evict: dl/, all
    selfbot/anon caches (recursive) + root temp/log/media leftovers.
    DBs, sessions, pidfiles and state are NEVER included."""
    entries = _dir_entries(os.path.join(base, "dl"))
    for cache_dir in _cache_dirs(base):
        entries.extend(_dir_entries(cache_dir))
    try:
        for name in os.listdir(base):
            path = os.path.join(base, name)
            low = name.lower()
            if os.path.isfile(path) and not os.path.islink(path) and (
                    low.endswith(_DISPOSABLE_ROOT_SUFFIXES101)
                    or name.startswith(_DISPOSABLE_ROOT_PREFIXES101)):
                try:
                    st = os.stat(path)
                    entries.append((st.st_mtime, path, st.st_size))
                except OSError:
                    pass
            elif name == "__pycache__" and os.path.isdir(path):
                entries.extend(_dir_entries(path))
    except OSError:
        pass
    # Dedupe by path (dl/cache cannot overlap root, be safe anyway)
    seen = {}
    for e in entries:
        seen[e[1]] = e
    return list(seen.values())


def cleanup_storage(base_dir=None, now=None, dl_max_bytes=None,
                    cache_max_bytes=None, free_override=None):
    """Edit 51 — startup + periodic whole-volume cleanup (the
    self-heal for a full /data): expired dl/ files and the dl/
    total cap (prune_dl_dir), stale temp downloads in every cache
    dir, and the global recent-cache cap across ALL accounts,
    oldest first. Safe to run repeatedly; every step is best-effort
    so a locked DB or a vanished file never blocks startup."""
    base = _storage_base_dir(base_dir)
    now = time.time() if now is None else float(now)
    stats = {"dl_files": 0, "dl_bytes": 0, "cache_files": 0,
             "cache_bytes": 0, "temp_files": 0, "temp_bytes": 0}
    try:
        dl_stats = prune_dl_dir(
            os.path.join(base, "dl"), now=now,
            max_bytes=DL_MAX_BYTES if dl_max_bytes is None else dl_max_bytes)
        stats["dl_files"] = dl_stats["files"]
        stats["dl_bytes"] = dl_stats["bytes"]
    except Exception as e:
        log("storage cleanup: dl prune failed:", e)
    cache_cap = (CACHE_GLOBAL_MAX_BYTES if cache_max_bytes is None
                 else int(cache_max_bytes))
    entries = []
    for cache_dir in _cache_dirs(base):
        for mtime, path, size in _dir_entries(cache_dir):
            name = os.path.basename(path)
            if name.startswith(_TEMP_PREFIXES) \
                    and now - mtime > TEMP_MAX_AGE_SECONDS:
                try:
                    os.remove(path)
                    stats["temp_files"] += 1
                    stats["temp_bytes"] += size
                    continue
                except OSError:
                    pass
            entries.append((mtime, path, size))
    total = sum(e[2] for e in entries)
    if total > cache_cap:
        before = total
        freed = _evict_oldest(entries, total - cache_cap, base_dir=base)
        stats["cache_bytes"] = freed
        stats["cache_files"] = -1  # counted below from the byte delta
        total = before - freed
    if stats["cache_files"] < 0:
        # Re-count cheaply: files that vanished from the entry list.
        stats["cache_files"] = sum(
            1 for _m, path, _s in entries if not os.path.exists(path))
    # Edit 101: DB/WAL prune BEFORE measuring free (Edit 61) store-nothing: done/failed helper_actions and
    # seen-update rows accumulated forever in every db (the
    # overnight disk climb). Prune >1 day, checkpoint WAL.
    try:
        stats["db_rows"] = prune_old_db_rows(base, now=now)
    except Exception as e:
        log("storage cleanup: db prune failed:", e)
    # Edit 60 — emergency headroom pass. Caps alone (dl 150 +
    # cache 120) do not guarantee free space once DBs/temp/in-
    # flight downloads are counted, and a single oversized
    # download used to fill the volume between hourly cleanups.
    # If free space is under the floor, evict oldest dl/ links
    # then oldest cache files (protecting the last 5 minutes —
    # an in-flight download) until the target is reached. Only
    # dl/ + selfbot_cache* files are ever touched: DBs, sessions
    # and helper state live outside those dirs and are safe.
    try:
        if free_override is not None:
            # Tests simulate free space BEFORE this cleanup ran.
            free = int(free_override) + stats["dl_bytes"] \
                + stats["cache_bytes"] + stats["temp_bytes"]
        else:
            free = shutil.disk_usage(base).free
    except OSError:
        free = None
    if free is not None and free < EMERGENCY_MIN_FREE_BYTES:
        # Edit 101 ROOT («free 21.3MB, emergency freed 0»): only
        # dl/+selfbot_cache were scanned and fresh cache files
        # were protected forever, while anon_cache/root temp/log/
        # nested media held the volume. Evict ALL disposable
        # oldest-first; second pass drops the 5-min protection
        # (store-nothing) keeping only 30s for in-flight writes.
        need = EMERGENCY_FREE_TARGET_BYTES - free
        freed_total = 0
        for protect in (now - 300, now - 30):
            if need <= 0:
                break
            freed = _evict_oldest(
                _disposable_entries101(base), need, base_dir=base,
                protect_newer_than=protect)
            freed_total += freed
            need -= freed
        stats["cache_bytes"] += freed_total
        stats["emergency_freed"] = freed_total
        try:
            free_after = (free + freed_total if free_override is not None
                          else shutil.disk_usage(base).free)
        except OSError:
            free_after = free + freed_total
        log("storage cleanup EMERGENCY: free was %.1f MB, "
            "freed %.1f MB, free now %.1f MB, report %s"
            % (free / 1048576.0, freed_total / 1048576.0,
               free_after / 1048576.0, storage_report(base)))
    if any(stats.values()):
        log("storage cleanup:", stats)
    return stats


def auto_storage_wipe105(base_dir=None, now=None,
                         protect_seconds=None):
    """Edit 105 — automatic پاکسازی فضای ذخیره every 30 min
    (Ali: manual tap freed 466 files / 60.3 MB and he kept
    doing it by hand). Same disposable set as the manual wipe
    (dl/ + every selfbot/anon cache recursive + root temp/log),
    with ONE safety difference: files touched in the last
    AUTO_WIPE105_PROTECT_SECONDS are kept, so an in-flight
    download/conversion/panel temp is never pulled mid-write.
    DBs, sessions, pidfiles and state are never included
    (_disposable_entries101). Recent rows pointing at deleted
    cache files have media_path cleared; the dl ledger is
    pruned to files that still exist. Returns (files, bytes)."""
    base = _storage_base_dir(base_dir)
    now = time.time() if now is None else float(now)
    protect = (AUTO_WIPE105_PROTECT_SECONDS
               if protect_seconds is None
               else float(protect_seconds))
    files = 0
    freed = 0
    for mtime, fpath, size in _disposable_entries101(base):
        if mtime > now - protect:
            continue
        try:
            os.remove(fpath)
        except OSError:
            continue
        files += 1
        freed += size
        db_path = _db_path_for_cache_dir(
            os.path.dirname(fpath), base)
        if db_path:
            _clear_recent_media_path(fpath, db_path)
    try:
        ledger = _dl_ledger()
        live = {k: v for k, v in ledger.items()
                if os.path.exists(os.path.join(base, "dl", k))}
        if len(live) != len(ledger):
            _dl_ledger_save(live)
    except Exception:
        pass
    if files:
        log("auto storage wipe105: %d files, %.1f MB freed"
            % (files, freed / 1048576.0))
    return files, freed


def prune_old_db_rows(base_dir=None, now=None):
    """Edit 61 — delete bookkeeping rows older than a day from
    the main + per-user dbs (done/failed helper_actions,
    helper_seen_updates) and checkpoint WAL files so they do
    not grow unbounded. Sessions/settings/state untouched.
    Returns rows deleted."""
    base = _storage_base_dir(base_dir)
    now = int(time.time() if now is None else now)
    cutoff = now - 86400
    deleted = 0
    try:
        names = [n for n in os.listdir(base)
                 if n.endswith(".db")]
    except OSError:
        return 0
    for name in names:
        path = os.path.join(base, name)
        try:
            with db(path) as c:
                for sql in (
                        "DELETE FROM helper_actions WHERE "
                        "status != 'pending' AND created_at < ?",
                        "DELETE FROM helper_seen_updates WHERE "
                        "processed_at < ?"):
                    try:
                        cur = c.execute(sql, (cutoff,))
                        deleted += max(0, cur.rowcount or 0)
                    except Exception:
                        pass
                try:
                    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except Exception:
                    pass
        except Exception as e:
            log("db prune failed for", name, e)
    return deleted


def storage_report(base_dir=None):
    """Edit 61 diagnostics: bytes by area (dl, caches, dbs,
    wal) so the next disk climb names its culprit in logs."""
    base = _storage_base_dir(base_dir)
    report = {"dl": 0, "cache": 0, "db": 0, "wal": 0,
              "other": 0}
    try:
        for root, _dirs, files in os.walk(base):
            for name in files:
                path = os.path.join(root, name)
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                rel = os.path.relpath(path, base)
                if rel.startswith("dl" + os.sep):
                    report["dl"] += size
                elif "selfbot_cache" in rel or "anon_cache_" in rel:
                    report["cache"] += size
                elif name.endswith(("-wal", "-shm", "-journal")):
                    report["wal"] += size
                elif name.endswith(".db"):
                    report["db"] += size
                else:
                    report["other"] += size
    except OSError:
        pass
    return report


def ensure_storage_space(required_bytes, base_dir=None, reserve=None):
    """Edit 51 — make room for a download of required_bytes on the
    volume: run the cleanup, then (only if still short) evict the
    oldest dl/ links and then the oldest cache files (protecting
    anything touched in the last hour — an in-flight download or a
    panel temp). True when required + reserve fits afterwards."""
    base = _storage_base_dir(base_dir)
    required = max(0, int(required_bytes or 0))
    reserve = STORAGE_RESERVE_BYTES if reserve is None else int(reserve)
    cleanup_storage(base_dir=base)
    try:
        free = shutil.disk_usage(base).free
    except OSError:
        return False
    if free >= required + reserve:
        return True
    short = required + reserve - free
    freed = _evict_oldest(_dir_entries(os.path.join(base, "dl")), short)
    short -= freed
    if short > 0:
        entries = []
        for cache_dir in _cache_dirs(base):
            entries.extend(_dir_entries(cache_dir))
        freed = _evict_oldest(
            entries, short, base_dir=base,
            protect_newer_than=time.time() - 600)
        short -= freed
    if short <= 0:
        return True
    try:
        return shutil.disk_usage(base).free >= required + reserve
    except OSError:
        return False


# ---- Edit 33: self enemies + managers (own lists, NOT the PHP
# bot's `enemies` table — Ali wants self enemies separate) ----
def ensure_self_lists(path=None):
    with db(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_enemies"
            "(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, "
            "added_at INTEGER)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_managers"
            "(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, "
            "added_at INTEGER)"
        )


def get_self_enemies(path=None):
    try:
        ensure_self_lists(path)
        with db(path) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM selfbot_enemies ORDER BY added_at ASC"
                ).fetchall()
            ]
    except Exception as e:
        log("self enemies read failed:", e)
        return []


def is_self_enemy(user_id, path=None):
    try:
        ensure_self_lists(path)
        with db(path) as c:
            return c.execute(
                "SELECT 1 FROM selfbot_enemies WHERE user_id = ?", (int(user_id),)
            ).fetchone() is not None
    except Exception:
        return False


def add_self_enemy(user_id, username, first_name, path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute(
            "INSERT OR REPLACE INTO selfbot_enemies "
            "(user_id, username, first_name, added_at) VALUES (?, ?, ?, ?)",
            (int(user_id), username or "", first_name or "", int(time.time())),
        )


def remove_self_enemy(user_id, path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute("DELETE FROM selfbot_enemies WHERE user_id = ?", (int(user_id),))


def clear_self_enemies(path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute("DELETE FROM selfbot_enemies")


def get_self_managers(path=None):
    try:
        ensure_self_lists(path)
        with db(path) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM selfbot_managers ORDER BY added_at ASC"
                ).fetchall()
            ]
    except Exception as e:
        log("self managers read failed:", e)
        return []


def is_self_manager(user_id, path=None):
    try:
        ensure_self_lists(path)
        with db(path) as c:
            return c.execute(
                "SELECT 1 FROM selfbot_managers WHERE user_id = ?", (int(user_id),)
            ).fetchone() is not None
    except Exception:
        return False


def add_self_manager(user_id, username, first_name, path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute(
            "INSERT OR REPLACE INTO selfbot_managers "
            "(user_id, username, first_name, added_at) VALUES (?, ?, ?, ?)",
            (int(user_id), username or "", first_name or "", int(time.time())),
        )


def remove_self_manager(user_id, path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute("DELETE FROM selfbot_managers WHERE user_id = ?", (int(user_id),))


def clear_self_managers(path=None):
    ensure_self_lists(path)
    with db(path) as c:
        c.execute("DELETE FROM selfbot_managers")


def get_enemy_texts(path=None):
    """The saved attacker texts (the PHP bot's enemy_texts table,
    shared) — the self enemy auto-reply uses ONLY these."""
    try:
        with db(path or MAIN_DB_PATH) as c:
            return [
                r[0]
                for r in c.execute("SELECT text FROM enemy_texts").fetchall()
                if r[0]
            ]
    except Exception as e:
        log("enemy texts read failed:", e)
        return []


def get_account_row(user_id, path=None):
    """One selfbot_accounts row (the self-maker registry, shared)."""
    try:
        with db(path or MAIN_DB_PATH) as c:
            r = c.execute(
                "SELECT * FROM selfbot_accounts WHERE user_id = ?", (int(user_id),)
            ).fetchone()
            return dict(r) if r else None
    except Exception:
        return None


def subscription_live(row, now=None):
    """Edit 61 — THE old-subscriber root cause. An unlimited /
    legacy subscription carries expires_at = 0 or NULL. PHP
    selfSubscriptionLive() and helper.is_active_subscriber()
    both treat 0 as LIVE (unlimited), but _check_subscription
    used `expires_at <= now`, so every old unlimited account
    was flipped to status='expired', disconnected, and never
    respawned (the supervisor only spawns 'active' rows) — no
    panel, no commands, forever. New subscribers always get a
    future expires_at, so they were fine. One rule everywhere:
    no row = not live; expires_at 0/NULL = unlimited = live;
    otherwise live until expires_at. Status is NOT consulted:
    a stale 'expired' status on a live row is repaired by the
    supervisor / _check_subscription, never trusted."""
    if not row:
        return False
    try:
        expires = int(row.get("expires_at") or 0)
    except (TypeError, ValueError, AttributeError):
        expires = 0
    if not expires:
        return True
    return expires > int(time.time() if now is None else now)


def repair_subscription_status(uid, row=None, now=None,
                               path=None):
    """Edit 61 self-healing: a live row stuck at status='expired'
    (written by the pre-61 expiry bug) is flipped back to
    'active'. Returns True when a repair was written."""
    row = get_account_row(uid, path=path) if row is None else row
    if not subscription_live(row, now=now):
        return False
    if (row.get("status") or "") == "active":
        return False
    try:
        with db(path or MAIN_DB_PATH) as c:
            c.execute(
                "UPDATE selfbot_accounts SET status = 'active' "
                "WHERE user_id = ?", (int(uid),))
        log("subscription: repaired stale status for", uid,
            "(was %r, expires_at=%r — live row)"
            % (row.get("status"), row.get("expires_at")))
        return True
    except Exception as e:
        log("subscription status repair failed for", uid, e)
        return False


def is_owner_or_admin(user_id, path=None):
    """Edit 50 — True when this account is the main owner, an owner
    (DB `owners`, .تنظیم مالک) or an admin (hardcoded
    STATIC_ADMIN_IDS or DB `admins`, .تنظیم مدیر) — the same rule
    as security.php isOwner()/isAdmin(). The owners/admins tables
    live in the MAIN db, so a subscriber process reads them via
    MAIN_DB_PATH. Gates the Railway trial block in مشخصات: Ali
    asked that only owners/admins who have a self see the trial
    numbers; regular subscribers never do. Any read failure is
    False (fail closed — the numbers stay hidden)."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    if uid == OWNER_ID or uid in STATIC_ADMIN_IDS:
        return True
    try:
        with db(path or MAIN_DB_PATH) as c:
            for table in ("owners", "admins"):
                try:
                    r = c.execute(
                        "SELECT 1 FROM %s WHERE user_id = ? LIMIT 1" % table,
                        (uid,),
                    ).fetchone()
                except Exception:
                    r = None  # table not created yet (old db)
                if r:
                    return True
    except Exception as e:
        log("owner/admin check failed:", e)
    return False


# ---- Edit 38: helper bot (command 20 — ست هلپر) ----
# Edit 39 — the helper is PER USER, not global: one row per
# Telegram user id (user_id PRIMARY KEY) in that user's own db
# (the main db for Ali, selfbot_<uid>.db for a subscriber). The
# old global shape (one row, id=1) is migrated on sight: its row
# becomes the row of the account that owns the db file. The token
# is stored, never logged.
def _helper_migration_uid(path=None):
    """The account a db file belongs to: its selfbot_<uid>.db name,
    else the process's own account (SELFBOT_OWNER_ID)."""
    p = path or DB_PATH
    m = re.match(r"^selfbot_(\d+)\.db$", os.path.basename(p or ""))
    if m:
        return int(m.group(1))
    return SELFBOT_OWNER_ID


def ensure_helper_table(path=None):
    with db(path) as c:
        cols = [r[1] for r in c.execute(
            "PRAGMA table_info(self_helper)").fetchall()]
        if cols and "user_id" not in cols:
            # Old global shape (id=1): rebuild per-user, carrying
            # the one row over to the account that owns this db.
            uid = _helper_migration_uid(path)
            c.execute(
                "CREATE TABLE IF NOT EXISTS self_helper_new"
                "(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, "
                "bot_id INTEGER, username TEXT, set_at INTEGER)"
            )
            c.execute(
                "INSERT OR IGNORE INTO self_helper_new"
                "(user_id, token, bot_id, username, set_at) "
                "SELECT ?, token, bot_id, username, set_at "
                "FROM self_helper WHERE id = 1",
                (uid,),
            )
            c.execute("DROP TABLE self_helper")
            c.execute("ALTER TABLE self_helper_new RENAME TO self_helper")
            return
        c.execute(
            "CREATE TABLE IF NOT EXISTS self_helper"
            "(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, "
            "bot_id INTEGER, username TEXT, set_at INTEGER)"
        )


def _helper_row_one(uid, path):
    ensure_helper_table(path)
    with db(path) as c:
        r = c.execute(
            "SELECT * FROM self_helper WHERE user_id = ?",
            (uid,)).fetchone()
        return dict(r) if r else None


def get_helper(user_id=None, path=None):
    """The stored helper row. Edit 97: rows can exist in BOTH the
    own db and the main db (oldest/main-owner accounts) with
    different tokens — the self summoned one helper while the
    poller answered another, so inline never landed. Newest
    set_at wins and is mirrored into the other db (self-heal)."""
    uid = SELFBOT_OWNER_ID if user_id is None else int(user_id)
    if path is not None:
        try:
            return _helper_row_one(uid, path)
        except Exception as e:
            log("helper read failed:", e)
            return None
    rows = []
    for pth in _panel_db_paths(None):
        try:
            row = _helper_row_one(uid, pth)
            if row and (row.get("token") or ""):
                rows.append((int(row.get("set_at") or 0), pth, row))
        except Exception as e:
            log("helper read failed:", e)
    if not rows:
        return None
    rows.sort(key=lambda t: t[0])
    _ts, _pth, best = rows[-1]
    if len(rows) > 1 and len({r[2].get("token") for r in rows}) > 1:
        log("panel: divergent helper rows healed "
            "(newest @%s wins)" % (best.get("username") or "?"))
        for _t, pth, _r in rows:
            try:
                ensure_helper_table(pth)
                with db(pth) as c:
                    c.execute(
                        "INSERT OR REPLACE INTO self_helper "
                        "(user_id, token, bot_id, username, set_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (uid, best.get("token"),
                         best.get("bot_id"),
                         best.get("username") or "",
                         int(best.get("set_at") or time.time())))
            except Exception:
                pass
    return best


def set_helper_row(token, bot_id, username, user_id=None, path=None):
    uid = SELFBOT_OWNER_ID if user_id is None else int(user_id)
    old = None
    try:
        old = get_helper(uid, path=path)
    except Exception:
        pass
    for pth in _panel_db_paths(path):
        ensure_helper_table(pth)
        with db(pth) as c:
            c.execute(
                "INSERT OR REPLACE INTO self_helper "
                "(user_id, token, bot_id, username, set_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (uid, token, int(bot_id) if bot_id else None,
                 username or "", int(time.time())))
    # Edit 97: a DIFFERENT helper bot invalidates the stored
    # panel photo file_id (file_ids are per-bot) — answering
    # inline with it is rejected forever. Clear it on change.
    if old and (old.get("token") or "") != (token or ""):
        try:
            clear_panel_photo104(uid)
            log("panel: helper changed — stale photo cleared")
        except Exception:
            pass


def delete_helper_row(user_id=None, path=None):
    uid = SELFBOT_OWNER_ID if user_id is None else int(user_id)
    deleted = False
    for pth in _panel_db_paths(path):
        try:
            ensure_helper_table(pth)
            with db(pth) as c:
                cur = c.execute(
                    "DELETE FROM self_helper WHERE user_id = ?",
                    (uid,))
                deleted = deleted or cur.rowcount > 0
        except Exception as e:
            log("helper delete failed:", e)
    if deleted:
        try:
            clear_panel_photo104(uid)
        except Exception:
            pass
    return deleted


# ---- Edit 42: the helper panel state + actions (glass menu) ----
# The panel message (chat_id, message_id) is recorded here by the
# self at summon time AND by the Python helper (selfbot/helper.py)
# on every callback; the reply capture and the action executors
# edit THAT message via the helper Bot API. Edit 44 —
# inline_message_id: the panel is sent via inline mode, so its
# taps carry inline_message_id (no message) and edits must use it;
# the helper records it on the first callback, the self clears it
# on re-summon. Edit 46 — the PHOTO panel: panel_kind is 'photo'
# when the summon clicked the composed TERROR image (caption
# edits) and 'text' for the article fallback (text edits);
# panel_photo_file_id is the Bot API file_id of the freshly
# composed image (handed over self -> helper at summon time),
# panel_photo_pending is the unix time the self started waiting
# for that handoff (0 = not waiting). Edit 47 — panel_kind also
# takes 'menu': the TEXT options menu reached from the photo home
# (گزینه ها deletes the photo and summons the menu article;
# بازگشت from there deletes the menu and summons a FRESH photo).
# 'text' stays the article fallback, whose navigation edits in
# place. The helper queues the swaps as helper_actions and the
# self polls (helper_action_loop, every 0.5s).
# `awaiting` values: '' | spam_text | spam_count | download_link |
# update_user | enemy_set | enemy_del | manager_set | manager_del |
# save_link | media_sticker | media_gif | media_videonote |
# media_videolink. `spam_text_kind`: '' | text | sticker | gif.
_PANEL_STATE_FIELDS = (
    "panel_chat_id", "panel_message_id", "inline_message_id", "page",
    "spam_mode",
    "spam_text_kind", "spam_text", "spam_media_path", "spam_count",
    "awaiting", "spam_running", "spam_job_id", "updated_at",
    "panel_photo_file_id", "panel_photo_pending", "panel_kind",
)
_PANEL_STATE_DEFAULTS = {
    "panel_chat_id": 0, "panel_message_id": 0, "inline_message_id": "",
    "page": "menu",
    "spam_mode": "", "spam_text_kind": "", "spam_text": "",
    "spam_media_path": "", "spam_count": 0, "awaiting": "",
    "spam_running": 0, "spam_job_id": 0, "updated_at": 0,
    "panel_photo_file_id": "", "panel_photo_pending": 0,
    "panel_kind": "text",
}
_PANEL_STATE_INT_FIELDS = (
    "panel_chat_id", "panel_message_id", "spam_count",
    "spam_running", "spam_job_id", "panel_photo_pending",
)


def _ensure_panel_tables(path=None):
    """The Edit 42 panel tables (the same DDL as
    ensure_selfbot_schema above, functions.php ensureSelfbotSchema
    and setup_database.php). Edit 44 — inline_message_id: the panel
    is sent via inline mode, so its taps carry inline_message_id
    (no message) and edits must use it; the helper records it on
    the first callback. Edit 46 — panel_photo_file_id /
    panel_photo_pending / panel_kind for the photo panel. The
    ALTERs below migrate live DBs whose table was created before
    those edits (CREATE TABLE IF NOT EXISTS alone never adds a
    column); each is a no-op once the column exists, the same
    pattern as heartbeat/ensure_recent_table. ALTER order matters:
    they run AFTER the CREATE, never before."""
    with db(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS helper_panel_state"
            "(user_id INTEGER PRIMARY KEY, panel_chat_id INTEGER DEFAULT 0, "
            "panel_message_id INTEGER DEFAULT 0, "
            "inline_message_id TEXT DEFAULT '', page TEXT DEFAULT 'menu', "
            "spam_mode TEXT DEFAULT '', spam_text_kind TEXT DEFAULT '', "
            "spam_text TEXT DEFAULT '', spam_media_path TEXT DEFAULT '', "
            "spam_count INTEGER DEFAULT 0, awaiting TEXT DEFAULT '', "
            "spam_running INTEGER DEFAULT 0, spam_job_id INTEGER DEFAULT 0, "
            "updated_at INTEGER DEFAULT 0, "
            "panel_photo_file_id TEXT DEFAULT '', "
            "panel_photo_pending INTEGER DEFAULT 0, "
            "panel_kind TEXT DEFAULT 'text')"
        )
        for _ddl in (
            "ALTER TABLE helper_panel_state "
            "ADD COLUMN inline_message_id TEXT DEFAULT ''",
            "ALTER TABLE helper_panel_state "
            "ADD COLUMN panel_photo_file_id TEXT DEFAULT ''",
            "ALTER TABLE helper_panel_state "
            "ADD COLUMN panel_photo_pending INTEGER DEFAULT 0",
            "ALTER TABLE helper_panel_state "
            "ADD COLUMN panel_kind TEXT DEFAULT 'text'",
        ):
            try:
                c.execute(_ddl)
            except Exception:
                pass
        c.execute(
            "CREATE TABLE IF NOT EXISTS helper_actions"
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
            "action TEXT NOT NULL, payload TEXT DEFAULT '{}', "
            "status TEXT DEFAULT 'pending', created_at INTEGER DEFAULT 0)"
        )


def _panel_db_paths(path=None):
    """Edit 97 ROOT (panel dead ONLY for the two main owners):
    panel state lived in TWO places — the account's own db (self
    writes panel_photo_file_id / clears it on retry) and the MAIN
    db (helper discovered from a main-db helper row reads/writes
    THERE). For the oldest accounts (Rudi + the added main owner)
    the rows diverged: the helper kept answering inline with a
    stale/invalid photo file_id from the main db, Telegram
    rejected every answer, and the self's clear/retry wrote the
    OTHER db — a loop that could never heal, while newer users
    (single consistent db) were fine. Now every panel-state
    read merges both dbs and every write mirrors to both, so
    divergence is impossible going forward and legacy divergence
    self-heals on the first summon."""
    # Edit 104: ALWAYS all panel dbs, even when a path is
    # given (helper discovered-row path) — path-scoped panel
    # state was the stale-photo perpetuator.
    return _panel_state_paths104(path)


def _get_panel_state_one(uid, path):
    _ensure_panel_tables(path)
    with db(path) as c:
        r = c.execute(
            "SELECT * FROM helper_panel_state WHERE user_id = ?",
            (uid,)).fetchone()
    if not r:
        return None
    state = dict(_PANEL_STATE_DEFAULTS)
    for k in _PANEL_STATE_FIELDS:
        if k in r.keys() and r[k] is not None:
            state[k] = r[k]
    state["_updated_at"] = int(r["updated_at"] or 0) \
        if "updated_at" in r.keys() else 0
    return state


def get_panel_state(user_id=None, path=None):
    """Merged panel state across own+main db (newest row wins;
    a legacy non-empty photo survives a newer empty one until a
    mirrored clear lands in both)."""
    uid = SELFBOT_OWNER_ID if user_id is None else int(user_id)
    rows = []
    for pth in _panel_db_paths(path):
        try:
            row = _get_panel_state_one(uid, pth)
            if row:
                rows.append(row)
        except Exception as e:
            log("panel state read failed:", e)
    if not rows:
        return dict(_PANEL_STATE_DEFAULTS)
    rows.sort(key=lambda r: r.get("_updated_at", 0))
    state = dict(rows[-1])
    # Edit 104: the photo is chosen by its own metadata
    # (compose minute/ts), never by whichever row an unrelated
    # page/awaiting write touched last — that let an 11:24
    # file_id in one db beat the fresh 11:36 one in the other.
    meta = panel_photo_meta104(uid, path=path)
    if meta is not None:
        state["panel_photo_file_id"] = str(
            meta.get("file_id") or "")
    elif not str(state.get("panel_photo_file_id") or ""):
        for row in reversed(rows[:-1]):
            if str(row.get("panel_photo_file_id") or ""):
                state["panel_photo_file_id"] = \
                    row["panel_photo_file_id"]
                break
    state.pop("_updated_at", None)
    return state


def set_panel_state(user_id=None, path=None, **fields):
    """Upsert panel state, mirrored to own+main db (Edit 97)."""
    uid = SELFBOT_OWNER_ID if user_id is None else int(user_id)
    fields = {k: v for k, v in fields.items()
              if k in _PANEL_STATE_FIELDS}
    if not fields:
        return
    for k in _PANEL_STATE_INT_FIELDS:
        if k in fields:
            try:
                fields[k] = int(fields[k])
            except (TypeError, ValueError):
                fields[k] = 0
    for pth in _panel_db_paths(path):
        try:
            _ensure_panel_tables(pth)
            with db(pth) as c:
                cols = list(fields.keys())
                placeholders = ", ".join("?" for _ in cols)
                sets = ", ".join(
                    "%s = excluded.%s" % (k, k)
                    for k in cols + ["updated_at"])
                c.execute(
                    "INSERT INTO helper_panel_state "
                    "(user_id, %s, updated_at) VALUES (?, %s, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET %s"
                    % (", ".join(cols), placeholders, sets),
                    [uid] + [fields[k] for k in cols]
                    + [int(time.time() * 1000)])
        except Exception as e:
            log("panel state write failed:", e)


def panel_photo_meta104(uid=None, path=None):
    """Edit 104 photo metadata {file_id, minute, ts, bot_id}
    for one account, or None when never recorded. Stored under
    a per-account key mirrored to every panel db."""
    try:
        uid = SELFBOT_OWNER_ID if uid is None else int(uid)
    except (TypeError, ValueError):
        return None
    raw = get_state(panel_key104("panel_photo_meta104", uid),
                    "", path=path)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def set_panel_photo_meta104(uid, file_id, minute, ts=None,
                            bot_id=0, path=None):
    """Record a panel photo ONLY if it is not older than the
    recorded one (monotonic): a late-processed old handoff
    (minute loop vs summon race) must never overwrite the
    fresh photo — the 11:24-on-11:36 screenshot. Returns the
    winning metadata."""
    uid = int(uid)
    ts = float(ts if ts is not None else time.time())
    minute = int(minute or 0)
    cur = panel_photo_meta104(uid, path=path) or {}
    cur_ts = float(cur.get("ts") or 0)
    cur_min = int(cur.get("minute") or 0)
    if cur.get("file_id") and (minute, ts) < (cur_min, cur_ts):
        log("panel photo: ignoring stale handoff "
            "(minute %s < %s)" % (minute, cur_min))
        return cur
    meta = {"file_id": str(file_id or ""), "minute": minute,
            "ts": ts, "bot_id": int(bot_id or 0)}
    set_state(panel_key104("panel_photo_meta104", uid),
              json.dumps(meta), path=path)
    set_state(panel_key104("panel_photo_minute", uid),
              str(minute), path=path)
    return meta


def clear_panel_photo104(uid, path=None):
    """Clear photo + metadata everywhere (helper changed /
    stale file_id rejected): the empty meta stops the legacy
    row-merge resurrecting the cleared photo."""
    uid = int(uid)
    set_state(panel_key104("panel_photo_meta104", uid),
              json.dumps({"file_id": "", "minute": 0,
                          "ts": time.time(), "bot_id": 0}),
              path=path)
    set_state(panel_key104("panel_photo_minute", uid), "0",
              path=path)
    set_panel_state(uid, path=path, panel_photo_file_id="",
                    panel_photo_pending=0)


def panel_summon_record104(uid, summon_id, token, file_id,
                           minute, chat_id=0, cmd_id=0,
                           kind="photo", path=None):
    """Edit 104: the exact panel ONE summon must answer —
    {summon_id, token, file_id, minute, chat, cmd, kind, ts}
    under a per-account key. The helper answers THIS record
    for query 'پنل:<summon_id>', never whatever panel state
    happens to hold when the inline query lands (the race
    behind fresh-then-stale panels seconds apart)."""
    uid = int(uid)
    rec = {"summon_id": str(summon_id), "token": str(token),
           "file_id": str(file_id or ""),
           "minute": int(minute or 0),
           "chat_id": int(chat_id or 0),
           "cmd_id": int(cmd_id or 0), "kind": str(kind),
           "ts": time.time()}
    set_state(panel_key104("panel_summon104", uid),
              json.dumps(rec), path=path)
    return rec


def get_panel_summon104(uid, summon_id, path=None):
    """The summon record iff it matches summon_id and is
    fresh (<10 min); else None (helper answers empty and the
    self retries pre-click with a new record)."""
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return None
    raw = get_state(panel_key104("panel_summon104", uid),
                    "", path=path)
    if not raw:
        return None
    try:
        rec = json.loads(raw)
    except Exception:
        return None
    if not isinstance(rec, dict) \
            or str(rec.get("summon_id") or "") != str(summon_id):
        return None
    if time.time() - float(rec.get("ts") or 0) > 600:
        return None
    return rec


def clear_panel_spam(user_id=None, path=None):
    """Reset the panel spam flow (mode/text/kind/path/count +
    awaiting + the running flag/job). The running task owns
    spam_running while it runs — callers must not clear it under a
    live task (summon_helper_panel skips the clear while one runs)."""
    set_panel_state(
        user_id, path, spam_mode="", spam_text_kind="", spam_text="",
        spam_media_path="", spam_count=0, awaiting="",
        spam_running=0, spam_job_id=0,
    )


def queue_helper_action(user_id, action, payload=None, path=None):
    """Insert one helper_actions row (the panel flow + tests; the
    PHP side writes its own rows directly). Returns the row id."""
    _ensure_panel_tables(path)
    with db(path) as c:
        cur = c.execute(
            "INSERT INTO helper_actions "
            "(user_id, action, payload, status, created_at) "
            "VALUES (?, ?, ?, 'pending', ?)",
            (int(user_id), action,
             json.dumps(payload or {}, ensure_ascii=False), int(time.time())),
        )
        return cur.lastrowid


def take_pending_helper_actions(user_id, path=None):
    """Pending helper_actions rows for one user, oldest first."""
    try:
        _ensure_panel_tables(path)
        with db(path) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM helper_actions WHERE user_id = ? "
                    "AND status = 'pending' ORDER BY id ASC",
                    (int(user_id),),
                ).fetchall()
            ]
    except Exception as e:
        log("helper actions read failed:", e)
        return []



def mark_helper_action(action_id, status, path=None):
    """Mark one helper_actions row done/failed."""
    try:
        _ensure_panel_tables(path)
        with db(path) as c:
            c.execute(
                "UPDATE helper_actions SET status = ? WHERE id = ?",
                (status, int(action_id)),
            )
    except Exception as e:
        log("helper action mark failed:", e)


def claim_helper_action106(action_id, path=None):
    """Edit 106 — atomically claim ONE pending row
    (pending -> running). Only the claimer may execute it.
    Before this, the in-memory _action_row_ids set was the only
    guard, so a duplicate process for the same account (adopted
    + freshly spawned) executed the same mini_anon_save row in
    parallel, and a process killed mid-save (OOM/watchdog)
    left the row 'pending' for the respawn to re-execute from
    the first owner — the main owner kept receiving the same
    5 videos while the last owner never got anything."""
    try:
        _ensure_panel_tables(path)
        with db(path) as c:
            cur = c.execute(
                "UPDATE helper_actions SET status = 'running' "
                "WHERE id = ? AND status = 'pending'",
                (int(action_id),))
            return cur.rowcount == 1
    except Exception as e:
        log("helper action claim failed:", e)
        return False


def reset_running_helper_actions106(user_id, path=None):
    """Edit 106 — a freshly started action loop re-queues rows
    a dead predecessor claimed but never finished. Safe with
    the atomic claim + per-send save progress: the re-run
    resumes where the dead run stopped instead of resending."""
    try:
        _ensure_panel_tables(path)
        with db(path) as c:
            cur = c.execute(
                "UPDATE helper_actions SET status = 'pending' "
                "WHERE user_id = ? AND status = 'running'",
                (int(user_id),))
            if cur.rowcount:
                log("helper actions: %d interrupted row(s) "
                    "re-queued" % cur.rowcount)
            return cur.rowcount
    except Exception as e:
        log("helper action reset failed:", e)
        return 0


def helper_action_active106(user_id, action, path=None):
    """Edit 106 — True while `action` is pending OR running
    (panel-swap dedupe must see claimed rows too)."""
    try:
        _ensure_panel_tables(path)
        with db(path) as c:
            r = c.execute(
                "SELECT 1 FROM helper_actions WHERE user_id = ? "
                "AND action = ? AND status IN "
                "('pending', 'running') LIMIT 1",
                (int(user_id), action)).fetchone()
            return r is not None
    except Exception:
        return False


def _panel_button(text, callback_data, style=None):
    """One inline button (Bot API 9.4 inline-button "style":
    "primary" = blue, "danger" = red — the same styles the helper
    uses for its panel)."""
    b = {"text": text, "callback_data": callback_data}
    if style:
        b["style"] = style
    return b


def panel_count_keyboard():
    """The spam count page: 50/100/150/200 (primary) + back to the
    spam page (danger)."""
    return [
        [_panel_button("50", "hs:count:50", "primary"),
         _panel_button("100", "hs:count:100", "primary")],
        [_panel_button("150", "hs:count:150", "primary"),
         _panel_button("200", "hs:count:200", "primary")],
        [_panel_button("بازگشت", "hm:spam", "danger")],
    ]


def panel_start_keyboard():
    """The spam start page: start (primary) + back to the count
    page (danger)."""
    return [
        [_panel_button("شروع اسپم", "hs:start", "primary")],
        [_panel_button("بازگشت", "hs:back", "danger")],
    ]


def panel_running_keyboard():
    """The running spam page: only the stop button (danger)."""
    return [[_panel_button("استپ اسپم", "hs:stop", "danger")]]


def _ttt_keyboard(game, token):
    """دوز board keyboard — Edit 54: games52 is the single
    source of truth (styled ❌/⭕ cells, blank empties, بازگشت
    row, inert hg:noop cells once finished/cancelled)."""
    import games52
    return games52.ttt_keyboard(game, token)


def cleanup_dialog_record(dialog, owner_id, protected_ids=()):
    """One Telethon dialog -> the plain dict cleanup52 classifies.

    Edit 56 accuracy fixes (the census math in cleanup52 was
    already exact; the FEEDING was not):
    * peer_id is the MARKED dialog id (user +, basic group -id,
      channel/supergroup -100id). The old code stored the raw
      entity.id for everything, so a channel and a user with the
      same numeric id collided (verify duplicate-peer failures)
      and cleanup_run's get_entity(positive) resolved channels
      as USERS — leaving the wrong chat or failing.
    * ChannelForbidden / ChatForbidden (kicked/left chats still
      in the dialog list) classify as channel/group, not PV.
    * Dialog.is_group is checked before is_channel (Telethon
      reports is_channel=True for supergroups too — the same
      trap that broke ریسنت گروه in Edit 54); broadcast/megagroup
      flags are passed through for cleanup52's precedence.
    * Title is dialog.title (first+last for users), username
      falls back to the collectible usernames list.
    Returns None for a dialog with no entity/id."""
    entity = getattr(dialog, "entity", None)
    if entity is None:
        return None
    eid = int(getattr(entity, "id", 0) or 0)
    if not eid:
        return None
    kind = type(entity).__name__
    is_bot = bool(getattr(entity, "bot", False))
    megagroup = bool(getattr(entity, "megagroup", False))
    broadcast = bool(getattr(entity, "broadcast", False))
    if getattr(dialog, "is_group", False) or kind in (
            "Chat", "ChatForbidden") or megagroup:
        dkind = "group"
    elif kind in ("Channel", "ChannelForbidden") or broadcast \
            or getattr(dialog, "is_channel", False):
        dkind = "channel"
    elif is_bot:
        dkind = "bot"
    else:
        dkind = "user"
    peer_id = int(getattr(dialog, "id", 0) or 0)
    if not peer_id:
        if kind in ("Channel", "ChannelForbidden"):
            peer_id = -1000000000000 - eid
        elif dkind == "group":
            peer_id = -eid
        else:
            peer_id = eid
    username = getattr(entity, "username", "") or ""
    if not username:
        for extra in getattr(entity, "usernames", None) or []:
            username = getattr(extra, "username", "") or ""
            if username:
                break
    top = getattr(dialog, "message", None)
    date = getattr(dialog, "date", None) or getattr(top, "date", None)
    return {
        "id": peer_id,
        "peer_id": peer_id,
        "entity_id": eid,
        "kind": dkind,
        "megagroup": megagroup,
        "broadcast": broadcast,
        "title": getattr(dialog, "title", "") or
                 getattr(dialog, "name", "") or
                 getattr(entity, "title", "") or
                 " ".join(x for x in (
                     getattr(entity, "first_name", "") or "",
                     getattr(entity, "last_name", "") or "") if x),
        "username": username,
        "messages_count": int(getattr(top, "id", 0) or 0) or None,
        "last_message_ts": int(date.timestamp())
                           if date is not None and hasattr(
                               date, "timestamp") else None,
        "is_self": eid == int(owner_id or 0),
        "is_owner_or_admin": bool(
            getattr(entity, "creator", False)
            or getattr(entity, "admin_rights", None)),
        "is_helper_or_teror": eid in set(protected_ids or ()),
        "is_contact": bool(getattr(entity, "contact", False)),
        "is_deleted_account": bool(getattr(entity, "deleted", False)),
        "is_bot": is_bot,
    }


def _cleanup_result_page(scan):
    """پاکسازی اکانت results (Edit 53 census): exact counts in
    Ali's order — display counts are the full census (protected
    included), button counts are deletable only — then one
    cleanup button per category (style by count: >100 danger,
    else success) + «پاکسازی کامل» with the deletable TOTAL
    last. The بات ها row is the aggregate of its two halves."""
    import cleanup52
    scan = scan or {}
    categories = scan.get("categories") or {}
    counts = scan.get("counts") or {}
    deletable = scan.get("deletable_counts") or {}
    lines = ["<b>🧹 پاکسازی اکانت — نتیجه شناسایی:</b>", ""]
    keyboard = []
    for key, label in cleanup52.CATEGORIES:
        # Edit 56 — a real 0 renders as 0 (the old
        # `or len(...)` fallback promised protected
        # chats on the cleanup button).
        count = int(counts[key]) if key in counts \
            else len(categories.get(key) or [])
        del_count = int(deletable[key]) \
            if key in deletable else len(
                categories.get(key) or [])
        lines.append("• %s: <b>%d</b>" % (label, count))
        keyboard.append([{
            "text": cleanup52.cleanup_button_label(key, del_count),
            "callback_data": "hcl:run:" + key,
            "style": "danger" if del_count > 100 else "success"}])
    total = int(scan.get("total") or 0)
    census = int(scan.get("census_total") or 0)
    if census:
        lines.append("")
        lines.append("📊 کل چت‌ها: <b>%d</b> — دقیق شمرده شد"
                     % census)
    protected = len(scan.get("protected") or [])
    if protected:
        lines.append("🔒 %d چت محافظت‌شده (مالک/ادمین/هلپر/ترور) "
                     "دست نمی‌خوره" % protected)
    keyboard.append([{
        "text": "پاکسازی کامل (%d)" % total,
        "callback_data": "hcl:run:all",
        "style": "danger" if total > 100 else "success"}])
    keyboard.append(panel_back_keyboard()[0])
    return "\n".join(lines), keyboard


def panel_back_keyboard():
    """A lone back-to-menu button (danger) for outcome edits."""
    return [[_panel_button("بازگشت", "hm:menu", "danger")]]


# ---- Edit 50: حذف panel pages (the self renders its own copies
# for the reply-capture / progress edits; helper.py renders the
# same pages for taps — keep the two in sync) ----
def panel_delete_page_text(count):
    text = ("<b>🗑️ حذف:</b>\n\n<code>حذف [عدد]</code>\n\n"
            "پیام‌های خودت توی همین چت حذف میشن (از جدید به قدیم، "
            "۱ تا ۱۰۰۰ تا، هر ۵۰ تا یه استراحت).")
    if count:
        text += "\n\nتعداد انتخاب‌شده: %d" % int(count)
    return text


def panel_delete_page_keyboard(count):
    kb = []
    if count:
        kb.append([_panel_button("شروع حذف", "hd:start", "primary")])
    kb.append([_panel_button("انتخاب عدد", "hd:count", "success")])
    kb.append([_panel_button("↩️ بازگشت", "hm:menu", "danger")])
    return kb


def panel_delete_count_keyboard():
    """Glass numbers 50/150/200/250 (primary) + back to حذف."""
    return [
        [_panel_button("50", "hd:count:50", "primary"),
         _panel_button("150", "hd:count:150", "primary")],
        [_panel_button("200", "hd:count:200", "primary"),
         _panel_button("250", "hd:count:250", "primary")],
        [_panel_button("↩️ بازگشت", "hm:delete", "danger")],
    ]


def panel_delete_progress_text(done, count, finished=False,
                               found=None):
    """«حذف شروع شد» + count + a percentage progress bar."""
    count = int(count or 0)
    done = int(done or 0)
    pct = int(done * 100 / count) if count else 100
    pct = max(0, min(100, pct))
    filled = pct // 10
    bar = "█" * filled + "░" * (10 - filled)
    if finished:
        head = "✅ حذف تموم شد"
        if found is not None and int(found) < count:
            head += " (فقط %d پیام از خودت بود)" % int(found)
    else:
        head = "🗑️ حذف شروع شد"
    return "%s\n\nتعداد: %d\nحذف‌شده: %d\n%s %d%%" % (
        head, count, done, bar, pct)


def panel_spam_summary(state):
    """The spam subject line for the panel pages: «متن: ...» for
    text, «استیکر» / «گیف» for media (user text HTML-escaped)."""
    state = state or {}
    kind = state.get("spam_text_kind") or ""
    if kind == "sticker":
        return "استیکر"
    if kind == "gif":
        return "گیف"
    return "متن: %s" % html.escape(state.get("spam_text") or "")


def panel_spam_count_text(state):
    """The count page: the subject + the reply-a-number note."""
    return "%s\n\nیا عدد رو به همین پیام ریپلای کن (۵ تا ۱۰۰۰)" % (
        panel_spam_summary(state))


def panel_spam_start_text(state, note=""):
    """The start page: an optional outcome line, then the subject,
    the count and the mode."""
    state = state or {}
    mode = "سرعتی" if (state.get("spam_mode") or "") == "fast" else "معمولی"
    lines = []
    if note:
        lines.append(note)
        lines.append("")
    lines.append(panel_spam_summary(state))
    lines.append("تعداد: %d" % int(state.get("spam_count") or 0))
    lines.append("حالت: %s" % mode)
    return "\n".join(lines)


def _split_panel_text(text, limit=4096):
    """Split a long panel text into chunks of at most `limit` chars,
    on line boundaries (the specs executor sends the overflow as
    follow-up messages). A single overlong line is hard-split."""
    if len(text) <= limit:
        return [text]
    chunks = []
    cur = ""
    for line in text.split("\n"):
        add = line + "\n"
        if cur and len(cur) + len(add) > limit:
            chunks.append(cur.rstrip("\n"))
            cur = ""
        while len(add) > limit:
            chunks.append(add[:limit])
            add = add[limit:]
        cur += add
    if cur.strip():
        chunks.append(cur.rstrip("\n"))
    return chunks or [text]


# ---- Edit 46: the PHOTO panel home (Ali's TERROR image) ----
# پنل now summons a PHOTO: Ali's horizontal TERROR image with the
# account's profile photo circular-cropped in the middle (over the
# eclipse), a green online dot on its corner, the display name and
# a green «آنلاین» under it, and the Tehran time + Persian weekday
# top-right — composed FRESH on every summon, so the profile, name
# and clock are always current. The composed file is handed to the
# helper bot (the self sends it to the helper's chat, the helper's
# poller stores the Bot API file_id in helper_panel_state), and the
# inline result becomes a cached photo with three glass buttons
# (گزینه ها / مینی اپ / بستن پنل). Any failure in the chain falls
# back to the Edit 44/45 text article — the panel always appears.
# Edit 47 — the circle is a touch smaller and lower, the top-right
# line carries the Jalali date too («شنبه، ۲۱ آذر»), and the empty
# top-LEFT corner gets the subscription box, mirroring the mini
# app's «مدت زمان اشتراک» box exactly.
PANEL_ASSETS_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets")
PANEL_BG_PATH = os.path.join(PANEL_ASSETS_DIR, "panel_bg.png")

# Edit 56 — رنگ پنل themes. Every variant keeps the SAME dark
# artwork (like the mini app's terror-bg-{blue,yellow,red}.jpg:
# dark scene, colored glow) — panel_bg_<color>.png is panel_bg.png
# hue-rotated programmatically (see recolor_panel_bg), so the
# TERROR logo / eclipse / angel are untouched, only their color
# moves (saved as panel_bg_<color>.jpg, JPEG like the
# original panel_bg.png actually is). White = silver/desaturated glow on the same dark scene
# (a literally white background would wash the artwork out and
# need a full light redesign; silver-on-dark keeps contrast for
# the white name/price text — verified in the Edit 56 previews).
# Purple values are byte-identical to the pre-Edit-56 hard-coded
# colors, so the default panel does not change at all.
PANEL_THEMES = {
    "purple": {
        "glow": (168, 0, 255, 190), "glow2": (210, 80, 255, 220),
        "ring": ((150, 0, 255, 160), (196, 90, 255, 255),
                 (235, 190, 255, 255)),
        "placeholder": (96, 44, 180, 255),
        "box_fill": (12, 6, 24, 165), "box_fill_soft": (12, 6, 24, 150),
        "card_fill": (14, 7, 28, 175),
        "box_soft": (150, 0, 255), "box_core": (205, 110, 255, 255),
        "label": (232, 190, 255), "label_soft": (220, 200, 245),
        "clock_stroke": (120, 0, 210, 255),
        "date_stroke": (90, 0, 160, 255),
        "name_stroke": (5, 2, 12, 255), "id_fill": (165, 168, 178),
        "code_fill": (170, 165, 185),
    },
    "blue": {
        "glow": (0, 90, 255, 190), "glow2": (60, 160, 255, 220),
        "ring": ((0, 110, 255, 160), (70, 170, 255, 255),
                 (190, 230, 255, 255)),
        "placeholder": (30, 80, 190, 255),
        "box_fill": (6, 14, 32, 165), "box_fill_soft": (6, 14, 32, 150),
        "card_fill": (7, 16, 36, 175),
        "box_soft": (0, 110, 255), "box_core": (90, 180, 255, 255),
        "label": (190, 225, 255), "label_soft": (200, 222, 250),
        "clock_stroke": (0, 70, 200, 255),
        "date_stroke": (0, 50, 150, 255),
        "name_stroke": (2, 6, 18, 255), "id_fill": (165, 180, 200),
        "code_fill": (165, 185, 210),
    },
    "yellow": {
        "glow": (255, 190, 0, 190), "glow2": (255, 220, 80, 220),
        "ring": ((255, 180, 0, 160), (255, 210, 60, 255),
                 (255, 245, 190, 255)),
        "placeholder": (190, 140, 20, 255),
        "box_fill": (30, 24, 4, 175), "box_fill_soft": (30, 24, 4, 160),
        "card_fill": (34, 27, 5, 185),
        "box_soft": (255, 180, 0), "box_core": (255, 215, 80, 255),
        "label": (255, 240, 190), "label_soft": (250, 232, 195),
        "clock_stroke": (150, 105, 0, 255),
        "date_stroke": (110, 78, 0, 255),
        "name_stroke": (18, 14, 2, 255), "id_fill": (205, 195, 165),
        "code_fill": (210, 198, 165),
    },
    "red": {
        "glow": (255, 0, 40, 190), "glow2": (255, 70, 90, 220),
        "ring": ((255, 0, 50, 160), (255, 80, 105, 255),
                 (255, 200, 210, 255)),
        "placeholder": (185, 35, 55, 255),
        "box_fill": (32, 6, 12, 165), "box_fill_soft": (32, 6, 12, 150),
        "card_fill": (36, 7, 14, 175),
        "box_soft": (255, 0, 50), "box_core": (255, 110, 130, 255),
        "label": (255, 205, 215), "label_soft": (250, 205, 212),
        "clock_stroke": (180, 0, 35, 255),
        "date_stroke": (130, 0, 28, 255),
        "name_stroke": (18, 3, 6, 255), "id_fill": (200, 170, 175),
        "code_fill": (205, 175, 182),
    },
    "white": {
        "glow": (195, 202, 218, 190), "glow2": (238, 243, 252, 220),
        "ring": ((165, 175, 195, 160), (222, 230, 244, 255),
                 (255, 255, 255, 255)),
        "placeholder": (95, 102, 118, 255),
        "box_fill": (16, 18, 26, 175), "box_fill_soft": (16, 18, 26, 160),
        "card_fill": (18, 20, 30, 185),
        "box_soft": (190, 198, 215), "box_core": (238, 243, 252, 255),
        "label": (242, 246, 252), "label_soft": (228, 233, 242),
        "clock_stroke": (70, 78, 95, 255),
        "date_stroke": (55, 62, 78, 255),
        "name_stroke": (8, 9, 13, 255), "id_fill": (185, 190, 200),
        "code_fill": (190, 196, 208),
    },
}
PANEL_THEMES["christmas"] = dict(
    PANEL_THEMES["red"],
    glow=(255, 30, 60, 190), glow2=(255, 190, 60, 220),
    placeholder=(150, 20, 35, 255),
    box_fill=(45, 5, 10, 190), box_fill_soft=(45, 5, 10, 175),
    card_fill=(50, 6, 12, 195),
    box_soft=(255, 60, 70), box_core=(255, 190, 80, 255),
    label=(255, 220, 150), label_soft=(255, 235, 200),
    clock_stroke=(160, 0, 40, 255), date_stroke=(90, 20, 0, 255))
# Target hue (degrees) each variant rotates the purple artwork
# (~275°) to. White has no hue: desaturate + lift instead.
_PANEL_HUE_TARGET = {"blue": 215, "yellow": 48,
                     "purple": 275, "red": 350, "white": None,
                     "christmas": None}


def panel_bg_path(color):
    """assets/panel_bg_<color>.png (purple = the original file
    when the variant is absent)."""
    color = color if color in PANEL_THEMES else "purple"
    for ext in (".jpg", ".png"):
        path = os.path.join(PANEL_ASSETS_DIR,
                            "panel_bg_%s%s" % (color, ext))
        if os.path.exists(path):
            return path
    return PANEL_BG_PATH


def recolor_panel_bg(img, color):
    """Hue-rotate the panel artwork to `color`, keeping every
    shape/shadow (HSV: hue shifts, saturation/value preserved;
    yellow/red/blue get a small saturation lift so the glow
    reads as vivid as the purple). White desaturates to silver
    and lifts bright pixels. Returns a new RGB image."""
    from PIL import Image
    color = color if color in PANEL_THEMES else "purple"
    if color == "purple":
        return img.convert("RGB")
    hsv = img.convert("RGB").convert("HSV")
    h, s, v = hsv.split()
    target = _PANEL_HUE_TARGET[color]
    # 256-entry LUTs, never per-pixel lambdas (1672x941).
    if target is None:  # white / silver
        s = s.point([int(x * 0.10) for x in range(256)])
        v = v.point([min(255, int(x * 1.12) + 6) if x > 40 else x
                     for x in range(256)])
    else:
        shift = int(round((target - 275) * 255 / 360.0)) % 256
        h = h.point([(x + shift) % 256 for x in range(256)])
        s = s.point([min(255, int(x * 1.08)) for x in range(256)])
    return Image.merge("HSV", (h, s, v)).convert("RGB")


def load_panel_bg(color, ts=None):
    """The background image for `color`: the bundled variant
    file when present, else panel_bg.png recolored in memory
    (so a missing asset can never break the panel)."""
    from PIL import Image
    color = color if color in PANEL_THEMES else "purple"
    if color == "christmas":
        path = os.path.join(
            PANEL_ASSETS_DIR,
            "panel_bg_christmas_%s.jpg" % christmas_scene(ts))
        if not os.path.exists(path):
            path = PANEL_BG_PATH
    else:
        path = panel_bg_path(color)
    _raw = Image.open(path)
    if _raw.size != (1672, 941):
        # Draft-decode oversized masters at half size so compose
        # memory stays bounded (Edit 98), canvas stays 1672x941.
        # Edit 115 verified: Christmas assets are exactly
        # 1672x941 RGB, so draft is a no-op for them; the win is
        # avoiding convert("RGB")'s second full-canvas copy
        # (~4.7MB transient per compose) when already RGB.
        _raw.draft("RGB", (1672, 941))
    if _raw.mode == "RGB" and _raw.size == (1672, 941):
        _raw.load()
        img = _raw
    else:
        img = _raw.convert("RGB")
        _raw.close()
        if img.size != (1672, 941):
            _resized115 = img.resize((1672, 941), Image.LANCZOS)
            img.close()
            img = _resized115
    if color != "purple" and os.path.abspath(path) == \
            os.path.abspath(PANEL_BG_PATH):
        _recolored115 = recolor_panel_bg(img, color)
        img.close()
        img = _recolored115
    return img

# Vazirmatn (the mini app's font), arabic+latin subsets merged into
# one TTF so Persian AND Latin names both render. Persian shaping
# needs libraqm, which the official Pillow wheels bundle.
PANEL_FONT_700 = os.path.join(PANEL_ASSETS_DIR, "vazirmatn-700.ttf")
PANEL_FONT_900 = os.path.join(PANEL_ASSETS_DIR, "vazirmatn-900.ttf")
# Edit 49 — bundled fallback fonts for the styled clock digits
# (util.CLOCK_FONTS): Vazirmatn has none of them, so the old
# composer DROPPED the clock time from the name entirely (Ali:
# owner with clock on showed plain «Rudi», no time). clock-digits
# covers the math-bold / double-struck / sans / sans-bold /
# monospace ranges + circled + super/subscript digits;
# clock-fullwidth covers the fullwidth digits. Subsets of Noto
# Sans Math / Symbols / Sans / Sans CJK (OFL), ~21 KB total.
PANEL_FONT_CLOCK = os.path.join(PANEL_ASSETS_DIR, "clock-digits.ttf")
PANEL_FONT_FULLWIDTH = os.path.join(
    PANEL_ASSETS_DIR, "clock-fullwidth.ttf")
# Edit 50 — styled LETTERS: an account named «𝙰𝙻𝙸» (mathematical
# sans-bold letters) had every letter dropped by the old cleaning
# (only styled DIGITS were covered), leaving «𝟷𝟶:𝟹𝟻» alone — or
# nothing at all without the clock, hence the «سلف اتکر» fallback
# Ali kept seeing for @Ali112287888 (and why ریست سلف changed
# nothing: the name was fetched fine, then cleaned away).
# styled-letters.ttf is a subset of Noto Sans Math (OFL) covering
# the whole mathematical alphanumeric block (U+1D400–U+1D6A3: bold,
# italic, script, fraktur, double-struck, sans, sans-bold, mono…)
# + letterlike symbols (U+2100–U+214F: ℂ ℍ ℕ ℙ ℚ ℝ ℤ ℯ ℓ …).
PANEL_FONT_STYLED = os.path.join(PANEL_ASSETS_DIR, "styled-letters.ttf")
# Edit 51 — COLOR emoji for the bio box (Ali: his bio emojis did
# not show at all, and he wants the iPhone-style look). Apple Color
# Emoji is proprietary and cannot be bundled. Twemoji is the
# closest legal iPhone-like color set, but Pillow/FreeType cannot
# rasterize its COLR color glyphs (they draw as nothing — verified
# in the preview), and a Noto Color Emoji subset with ligatures is
# ~10 MB. So emoji-atlas.png is a pre-rendered sprite atlas of
# every Twemoji Mozilla glyph + ligature sequence (3716 cells,
# 64px, palette-quantized to 2.3 MB; CC-BY 4.0 graphics — see
# emoji-atlas-LICENSE.md), indexed by emoji-atlas.json.
PANEL_EMOJI_ATLAS = os.path.join(PANEL_ASSETS_DIR, "emoji-atlas.png")
PANEL_EMOJI_MAP = os.path.join(PANEL_ASSETS_DIR, "emoji-atlas.json")
_emoji_atlas_cache = {}
# Exact cmap coverage of the bundled emoji font (hex ranges), so an
# emoji newer than the font is dropped silently instead of tofu.
_EMOJI_COVERAGE = "23,2a,30-39,a9,ae,200d,203c,2049,20e3,2122,2139,2194-2199,21a9-21aa,231a-231b,2328,23cf,23e9-23f3,23f8-23fa,24c2,25aa-25ab,25b6,25c0,25fb-25fe,2600-2604,260e,2611,2614-2615,2618,261d,2620,2622-2623,2626,262a,262e-262f,2638-263a,2640,2642,2648-2653,265f-2660,2663,2665-2666,2668,267b,267e-267f,2692-2697,2699,269b-269c,26a0-26a1,26a7,26aa-26ab,26b0-26b1,26bd-26be,26c4-26c5,26c8,26ce-26cf,26d1,26d3-26d4,26e9-26ea,26f0-26f5,26f7-26fa,26fd,2702,2705,2708-270d,270f,2712,2714,2716,271d,2721,2728,2733-2734,2744,2747,274c,274e,2753-2755,2757,2763-2764,2795-2797,27a1,27b0,27bf,2934-2935,2b05-2b07,2b1b-2b1c,2b50,2b55,3030,303d,3297,3299,e50a,fe0f,1f004,1f0cf,1f170-1f171,1f17e-1f17f,1f18e,1f191-1f19a,1f1e6-1f1ff,1f201-1f202,1f21a,1f22f,1f232-1f23a,1f250-1f251,1f300-1f321,1f324-1f393,1f396-1f397,1f399-1f39b,1f39e-1f3f0,1f3f3-1f3f5,1f3f7-1f4fd,1f4ff-1f53d,1f549-1f54e,1f550-1f567,1f56f-1f570,1f573-1f57a,1f587,1f58a-1f58d,1f590,1f595-1f596,1f5a4-1f5a5,1f5a8,1f5b1-1f5b2,1f5bc,1f5c2-1f5c4,1f5d1-1f5d3,1f5dc-1f5de,1f5e1,1f5e3,1f5e8,1f5ef,1f5f3,1f5fa-1f64f,1f680-1f6c5,1f6cb-1f6d2,1f6d5-1f6d7,1f6dd-1f6e5,1f6e9,1f6eb-1f6ec,1f6f0,1f6f3-1f6fc,1f7e0-1f7eb,1f7f0,1f90c-1f93a,1f93c-1f945,1f947-1f9ff,1fa70-1fa74,1fa78-1fa7c,1fa80-1fa86,1fa90-1faac,1fab0-1faba,1fac0-1fac5,1fad0-1fad9,1fae0-1fae7,1faf0-1faf6,e0062-e0063,e0065,e0067,e006c,e006e,e0073-e0074,e0077,e007f"
_EMOJI_RANGES = tuple(
    (int(part.split("-")[0], 16),
     int(part.split("-")[-1], 16))
    for part in _EMOJI_COVERAGE.split(","))

# Codepoints the clock fonts use, split by which fallback draws
# them (plain digits + ':' stay in Vazirmatn).
_CLOCK_DIGIT_CPS = frozenset(
    ord(ch) for font in CLOCK_FONTS[1:6] + CLOCK_FONTS[7:]
    for ch in font)
_FULLWIDTH_DIGIT_CPS = frozenset(ord(ch) for ch in CLOCK_FONTS[6])
_STYLED_CPS = frozenset(range(0x1D400, 0x1D6A4)) | frozenset(
    range(0x2100, 0x2150))
# How long the self waits for the helper to store the file_id.
PANEL_PHOTO_WAIT_SECONDS = 10.0
# The pending flag is honoured by the helper only this long (a
# photo arriving later is just a photo, never a panel image).
PANEL_PHOTO_PENDING_TTL = 30


def _panel_char_kind(ch):
    """Which bundled font draws `ch`: 'main' (Vazirmatn), 'clock'
    (clock-digits), 'full' (fullwidth) or 'styled' (styled-letters,
    Edit 50); None when no bundled font covers it (emoji & co. —
    drawing those would tofu)."""
    o = ord(ch)
    if o in _CLOCK_DIGIT_CPS:
        return "clock"
    if o in _FULLWIDTH_DIGIT_CPS:
        return "full"
    if o in _STYLED_CPS:
        return "styled"
    if o < 0x250 or 0x600 <= o <= 0x6FF or 0xFB50 <= o <= 0xFDFF \
            or 0xFE70 <= o <= 0xFEFF or o == 0x200C:
        return "main"
    return None


def _panel_text_clean(text):
    """Text as the panel fonts can actually draw it (Edit 50):
    Vazirmatn (Latin + Arabic), the clock-digit fallbacks AND the
    styled-letter fallback keep a name like «𝙰𝙻𝙸 𝟷𝟶:𝟹𝟻» whole.
    A character no font covers is NFKC-transliterated when that
    yields drawable text (Ⓐ→A, Ａ→A, ⒜→(a), Arabic presentation
    forms→standard), so a real name is never emptied by cleaning;
    only true emoji/symbols are dropped, gaps collapsed."""
    import unicodedata

    kept = []
    for ch in str(text or ""):
        if _panel_char_kind(ch) is not None:
            kept.append(ch)
            continue
        nfkc = unicodedata.normalize("NFKC", ch)
        if nfkc != ch and nfkc and all(
                _panel_char_kind(c) is not None for c in nfkc):
            kept.append(nfkc)
    return " ".join("".join(kept).split())


def _panel_name_clean(name):
    """The display name for the photo: cleaned to drawable text;
    the «سلف اتکر» fallback now only fires for a name that is
    genuinely empty/emoji-only, never for a styled-letter name."""
    return _panel_text_clean(name) or "سلف اتکر"


def _panel_name_runs(name):
    """Split the cleaned name into (text, kind) runs for drawing:
    kind 'main' (Vazirmatn), 'clock' (clock-digits fallback),
    'full' (fullwidth fallback) or 'styled' (styled-letters).
    Consecutive same-kind characters stay one run, so Persian
    shaping inside a run is untouched."""
    runs = []
    for ch in str(name or ""):
        kind = _panel_char_kind(ch) or "main"
        if runs and runs[-1][1] == kind:
            runs[-1][0] += ch
        else:
            runs.append([ch, kind])
    return [(t, k) for t, k in runs]


def _is_emoji_cp(cp):
    return any(lo <= cp <= hi for lo, hi in _EMOJI_RANGES)


def _panel_bio_tokens(text):
    """Edit 51 — split a bio into drawable (text, kind) tokens:
    'emoji' tokens (whole sequences: ZWJ chains, flags, keycaps,
    skin tones, variation selectors) for the color emoji font,
    plus the usual main/clock/full/styled text runs. An emoji the
    bundled font does not cover is dropped silently (never tofu);
    other undrawable symbols are dropped by the text cleaning.
    Whitespace collapses to single spaces. The bio is shown AS-IS
    — including a leading bio-clock time (Edit 50 stripped it and
    Ali reported the ساعت بیو time missing from the box)."""
    text = " ".join(str(text or "").split())
    tokens = []
    buf = []

    def flush():
        if buf:
            cleaned = _panel_text_clean("".join(buf))
            # _panel_text_clean collapses spaces; keep one leading/
            # trailing space so words around an emoji stay apart.
            raw = "".join(buf)
            if cleaned:
                if raw[:1].isspace() and tokens:
                    cleaned = " " + cleaned
                if raw[-1:].isspace():
                    cleaned = cleaned + " "
                tokens.extend(_panel_name_runs(cleaned))
            elif raw.strip() == "" and tokens:
                tokens.append((" ", "main"))
            buf.clear()

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        cp = ord(ch)
        # Keycap sequence: digit/#/* + optional VS16 + U+20E3.
        if ch in "0123456789#*" and i + 1 < n and (
                text[i + 1] == "⃣" or (
                    text[i + 1] == "️" and i + 2 < n
                    and text[i + 2] == "⃣")):
            end = i + 2 if text[i + 1] == "⃣" else i + 3
            flush()
            tokens.append((text[i:end], "emoji"))
            i = end
            continue
        # Regional-indicator flag pair.
        if 0x1F1E6 <= cp <= 0x1F1FF and i + 1 < n \
                and 0x1F1E6 <= ord(text[i + 1]) <= 0x1F1FF:
            flush()
            tokens.append((text[i:i + 2], "emoji"))
            i += 2
            continue
        if cp >= 0x2000 and _is_emoji_cp(cp):
            # One emoji sequence: base + VS16/skin-tone/tag chars,
            # then any ZWJ-joined components with their modifiers.
            end = i + 1
            supported = True
            while True:
                while end < n and (
                        ord(text[end]) in (0xFE0F, 0x20E3)
                        or 0x1F3FB <= ord(text[end]) <= 0x1F3FF
                        or 0xE0020 <= ord(text[end]) <= 0xE007F):
                    end += 1
                if end + 1 < n and ord(text[end]) == 0x200D:
                    nxt = ord(text[end + 1])
                    if not _is_emoji_cp(nxt):
                        supported = False
                    end += 2
                    continue
                break
            flush()
            if supported:
                tokens.append((text[i:end], "emoji"))
            i = end
            continue
        if cp >= 0x1F000 or 0x2600 <= cp <= 0x27BF:
            # Emoji-like but not covered by the bundled font: drop
            # it (and its modifiers) silently — never tofu.
            i += 1
            while i < n and (ord(text[i]) in (0xFE0F, 0x20E3)
                             or 0x1F3FB <= ord(text[i]) <= 0x1F3FF):
                i += 1
            continue
        buf.append(ch)
        i += 1
    flush()
    # Trim edge spaces.
    while tokens and tokens[0][0].strip() == "":
        tokens.pop(0)
    while tokens and tokens[-1][0].strip() == "":
        tokens.pop()
    return tokens


def _emoji_atlas():
    """(None, cell, cols, map) for the color emoji atlas.
    Edit 62 (OOM 137 loop): the full atlas decodes to ~62 MB
    RGBA and was cached FOREVER in every self process (7
    selves = ~430 MB).  Now only the map is kept; glyphs are
    cropped from per-row strip files (emoji-rows/rowNN.png,
    ~1 MB decoded each) with a 4-row LRU.  None on failure."""
    if "data" not in _emoji_atlas_cache:
        try:
            import json as _json

            with open(PANEL_EMOJI_MAP, encoding="utf-8") as f:
                meta = _json.load(f)
            _emoji_atlas_cache["data"] = (
                None, int(meta["cell"]), int(meta["cols"]),
                meta["map"])
            _emoji_atlas_cache["rows"] = {}
        except Exception as e:
            log("panel photo: emoji atlas load failed:", e)
            _emoji_atlas_cache["data"] = None
    return _emoji_atlas_cache["data"]


def _emoji_glyph(idx):
    """One 64x64 emoji glyph image, or None.  Loads only its
    atlas row strip; Edit 98: at most ONE strip cached (~1 MB)
    per process — 7 selves x 4 strips was ~28 MB of permanent
    RSS for glyphs used seconds per summon."""
    data = _emoji_atlas()
    if not data:
        return None
    _none, cell, cols, _map = data
    row = idx // cols
    rows = _emoji_atlas_cache.setdefault("rows", {})
    img = rows.get(row)
    if img is None:
        try:
            from PIL import Image as _Image
            path = os.path.join(
                PANEL_ASSETS_DIR, "emoji-rows",
                "row%02d.png" % row)
            if os.path.exists(path):
                img = _Image.open(path).convert("RGBA")
                img.load()
            else:
                # Fallback: crop from the full atlas, do not keep it.
                full = _Image.open(PANEL_EMOJI_ATLAS).convert("RGBA")
                img = full.crop((0, row * cell, full.width,
                                 (row + 1) * cell))
                full.close()
        except Exception as e:
            log("panel photo: emoji row load failed:", e)
            return None
        while len(rows) >= 1:  # Edit 98: single-strip cache
            _old = rows.pop(next(iter(rows)))
            try:
                _old.close()
            except Exception:
                pass
        rows[row] = img
    x = (idx % cols) * cell
    return img.crop((x, 0, x + cell, cell))


def _emoji_cells(token):
    """Atlas indices for one emoji token: the exact sequence when
    the atlas has it (flags, ZWJ families, keycaps, skin tones),
    else its ZWJ components side by side, else []."""
    data = _emoji_atlas()
    if not data:
        return []
    _img, _cell, _cols, mapping = data

    def key(text):
        return "-".join("%x" % ord(c) for c in text)

    if key(token) in mapping:
        return [mapping[key(token)]]
    stripped = token.replace("️", "")
    if key(stripped) in mapping:
        return [mapping[key(stripped)]]
    cells = []
    for part in token.split("‍"):
        if not part:
            continue
        if key(part) in mapping:
            cells.append(mapping[key(part)])
        elif key(part.replace("️", "")) in mapping:
            cells.append(mapping[key(part.replace("️", ""))])
    return cells


def subscription_box_value(uid, row, now=None):
    """The subscription box VALUE exactly as the mini app renders
    it (index.html renderSelfBoxes + functions.php selfSummary):
    the main owner — and anyone with no selfbot_accounts row — is
    «نامحدود»; an expired subscription is «تموم شده»; under 24h
    left is the HH:MM:SS countdown (at compose time; the image is
    static, the next summon recomposes it); otherwise
    «{days} مونده — تا {Y/M/D}» with days rounded UP and the
    expiry date in Tehran time. Latin digits, like the mini app.
    Pure given (uid, row, now) so tests pin every branch."""
    if now is None:
        now = int(time.time())
    if int(uid) == OWNER_ID or not row:
        return "نامحدود"
    try:
        expires = int(row.get("expires_at") or 0)
    except (TypeError, ValueError, AttributeError):
        expires = 0
    if not expires:
        return "نامحدود"  # Edit 61: legacy unlimited row
    left = expires - int(now)
    if left <= 0:
        return "تموم شده"
    if left < 86400:
        return "%02d:%02d:%02d" % (
            left // 3600, (left % 3600) // 60, left % 60)
    days = -(-left // 86400)  # ceil, like the mini app
    exp = datetime.datetime.fromtimestamp(
        expires,
        datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET)))
    return "%d مونده — تا %d/%d/%d" % (
        days, exp.year, exp.month, exp.day)


def _profile_circle(photo_path, diameter):
    """Edit 62 (Ali idea): cached profile-photo circle merged
    once, reused every summon.  Keyed by the profile file's
    content hash + diameter, so it re-renders ONLY when the
    profile photo actually changed; a corrupt/torn profile
    file returns None (placeholder) instead of breaking compose.
    Cache lives beside the profile file; old circles pruned."""
    try:
        _h = hashlib.sha256()  # Edit 98: stream, never whole file
        with open(photo_path, "rb") as f:
            for _chunk in iter(lambda: f.read(65536), b""):
                _h.update(_chunk)
        digest = _h.hexdigest()[:16]
    except Exception:
        return None
    cache = os.path.join(
        os.path.dirname(os.path.abspath(photo_path)),
        "panel_circle_%s_%d.png" % (digest, diameter))
    try:
        if os.path.exists(cache) and os.path.getsize(cache) > 0:
            from PIL import Image
            img = Image.open(cache).convert("RGBA")
            img.load()
            if img.size == (diameter, diameter):
                return img
    except Exception:
        pass
    try:
        from PIL import Image, ImageDraw
        photo = Image.open(photo_path)
        # Edit 98: profile photos can be 1600px+ (~10 MB decoded);
        # draft() makes libjpeg decode at reduced scale, then
        # thumbnail caps it before any full-size copy exists.
        try:
            photo.draft("RGB", (diameter * 2, diameter * 2))
        except Exception:
            pass
        photo.load()
        if max(photo.size) > diameter * 2:
            photo.thumbnail((diameter * 2, diameter * 2),
                            Image.LANCZOS)
        if photo.mode != "RGB":
            photo = photo.convert("RGB")
        side = min(photo.size)
        photo = photo.crop(
            ((photo.width - side) // 2, (photo.height - side) // 2,
             (photo.width + side) // 2,
             (photo.height + side) // 2)).resize(
                (diameter, diameter), Image.LANCZOS)
        mask = Image.new("L", (diameter, diameter), 0)
        ImageDraw.Draw(mask).ellipse(
            [0, 0, diameter, diameter], fill=255)
        circle = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        circle.paste(photo, (0, 0), mask)
        try:
            tmp = cache + ".tmp%d" % os.getpid()
            circle.save(tmp, "PNG")
            os.replace(tmp, cache)
            for name in os.listdir(os.path.dirname(cache)):
                if name.startswith("panel_circle_") and \
                        os.path.join(os.path.dirname(cache), name) != cache:
                    try:
                        os.remove(os.path.join(
                            os.path.dirname(cache), name))
                    except OSError:
                        pass
        except Exception:
            pass
        return circle
    except Exception:
        return None

_panel_compose_local_lock98 = threading.Lock()


def _panel_compose_global_lock98(timeout=6.0):
    """Edit 98 (OOM 137 at پنل, main owners): ONE panel compose
    in the whole container at a time. 7 self processes each
    composing on summon/warmup stacked several full-canvas
    buffers per process and the kernel killed the owner at
    23:52:39/23:53:31 exactly on panel receipt. Cross-process
    flock on /tmp (shared by every self in the container);
    bounded wait — on timeout return None and the caller
    summons the cached photo instead of piling up memory.
    Returns an open fd to close, or None if not acquired.
    Falls back to the in-process lock where flock is absent."""
    import fcntl
    deadline = time.time() + timeout
    while True:
        fd = None
        try:
            fd = os.open("/tmp/teror-panel-compose.lock",
                         os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if time.time() >= deadline:
                return None
            time.sleep(0.05)


def compose_panel_image(photo_path, name, out_path, ts=None,
                        **_kw98):
    """Edit 98 wrapper: global compose semaphore = 1 (see
    _panel_compose_global_lock98), buffers freed + gc/malloc_trim
    after every compose, emoji row cache dropped so no self
    process sits on atlas strips between summons."""
    if not _panel_compose_local_lock98.acquire(timeout=6.0):
        log("panel photo: compose busy (local), cached fallback")
        return None
    fd = None
    try:
        try:
            fd = _panel_compose_global_lock98(timeout=6.0)
        except Exception:
            fd = -1  # no flock: local lock still serializes us
        if fd is None:
            log("panel photo: compose busy (global), "
                "cached fallback")
            return None
        return _compose_panel_image_inner98(
            photo_path, name, out_path, ts=ts, **_kw98)
    finally:
        if fd is not None and fd >= 0:
            try:
                os.close(fd)  # closing releases the flock
            except OSError:
                pass
        _panel_compose_local_lock98.release()
        try:
            _rows = _emoji_atlas_cache.get("rows") or {}
            for _img in list(_rows.values()):
                try:
                    _img.close()
                except Exception:
                    pass
            _rows.clear()
            # Edit 102: the 3716-entry map goes too — it sat in
            # every self forever for seconds of use per summon;
            # reloading the JSON on next compose is milliseconds.
            _emoji_atlas_cache.pop("data", None)
        except Exception:
            pass
        try:
            import gc as _gc98
            _gc98.collect()
            import ctypes as _ct98
            _ct98.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def _compose_panel_image_inner98(photo_path, name, out_path, ts=None,
                        sub_value=None, user_id=None, self_on=True,
                        bio=None, currencies=None, specs=None,
                        panel_color="purple"):
    """Compose the Edit 46 panel photo (1672x941 JPEG) from
    panel_bg.png: profile circle + green online dot in the middle,
    name + «id: N» + «آنلاین»/«آفلاین» under it, Tehran time +
    «شنبه، ۲۱ آذر» top-right, and (Edit 47) the subscription box
    top-left when sub_value is given. photo_path may be
    None/missing (a purple placeholder circle with the name's
    first letter is drawn instead). Returns out_path on success,
    None on any failure — the caller then summons the text article
    as before. Persian text is shaped by libraqm (direction="rtl");
    without raqm the letters would render disconnected, so that
    case fails cleanly to the fallback instead of shipping a
    broken image."""
    try:
        import math

        from PIL import Image, ImageDraw, ImageFilter, ImageFont, features
        if not features.check("raqm"):
            log("panel photo: libraqm missing, text fallback")
            return None
        # Edit 56 — رنگ پنل theme: variant background + matching
        # neon/box/accent colors (purple = the original values).
        theme = PANEL_THEMES.get(panel_color) \
            or PANEL_THEMES["purple"]
        bg = load_panel_bg(panel_color, ts)
        width, height = bg.size
        # Edit 53 — emoji in the name render in COLOR from the
        # Twemoji atlas (same tokenizer as the bio); «سلف اتکر»
        # only when the name has nothing drawable at all.
        name_tokens = [t for t in _panel_bio_tokens(name or "")
                       if t[1] != "emoji" or _emoji_cells(t[0])]
        if not name_tokens:
            name_tokens = [("سلف اتکر", "main")]
        name = "".join(t for t, _k in name_tokens)
        # Edit 98: keep the canvas RGB (4.7 MB, not 6.3) and draw
        # with ImageDraw "RGBA" blending on it — no full-canvas
        # RGBA copy and no convert("RGB") copy at save time.
        img = bg if bg.mode == "RGB" else bg.convert("RGB")
        del bg
        cx = width // 2
        # Profile circle over the eclipse (the glow becomes its
        # halo). Edit 47 — a touch smaller (300 -> 272) and a bit
        # lower than the middle (cy 462 -> 492), per Ali.
        _xmas = panel_color == "christmas"
        diameter = 300 if _xmas else 272
        cy = 478 if _xmas else 492
        # Edit 48 — vivid neon halo (Ali: prettier + more saturated).
        # Edit 98: halo glow on a small region only — the old
        # full-canvas glow + blur + alpha_composite held ~4
        # full-frame RGBA buffers (~25 MB) for a 380px circle.
        _gr = diameter // 2 + 26 + 66  # + blur spread
        _gx0, _gy0 = cx - _gr, cy - _gr
        glow = Image.new("RGBA", (_gr * 2, _gr * 2), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse(
            [_gr - diameter // 2 - 26, _gr - diameter // 2 - 26,
             _gr + diameter // 2 + 26, _gr + diameter // 2 + 26],
            fill=theme["glow"])
        gd.ellipse(
            [_gr - diameter // 2 - 12, _gr - diameter // 2 - 12,
             _gr + diameter // 2 + 12, _gr + diameter // 2 + 12],
            fill=theme["glow2"])
        glow = glow.filter(ImageFilter.GaussianBlur(22))
        img.paste(glow, (_gx0, _gy0), glow)
        del glow, gd
        draw = ImageDraw.Draw(img, "RGBA")
        draw.ellipse(
            [cx - diameter // 2 - 7, cy - diameter // 2 - 7,
             cx + diameter // 2 + 7, cy + diameter // 2 + 7],
            fill=(10, 6, 20, 255))
        # Edit 62: cached merged profile circle (re-rendered
        # only when the profile photo hash changes).
        photo = None
        if photo_path and os.path.exists(photo_path) \
                and os.path.getsize(photo_path) > 0:
            photo = _profile_circle(photo_path, diameter)
        if photo is not None:
            img.paste(photo, (cx - diameter // 2,
                              cy - diameter // 2), photo)
            draw = ImageDraw.Draw(img, "RGBA")
        else:
            draw.ellipse(
                [cx - diameter // 2, cy - diameter // 2,
                 cx + diameter // 2, cy + diameter // 2],
                fill=theme["placeholder"])
            letter = (name or "").strip()[:1] or "?"
            if name_tokens and name_tokens[0][1] == "emoji":
                # Edit 53 — emoji-only name: the emoji itself is
                # the placeholder portrait.
                data = _emoji_atlas()
                cells = _emoji_cells(name_tokens[0][0])
                if data and cells:
                    atlas, cell, cols, _map = data
                    idx = cells[0]
                    glyph = _emoji_glyph(idx).resize(
                        (150, 150), Image.LANCZOS)
                    img.paste(glyph, (cx - 75, cy - 75), glyph)
                    draw = ImageDraw.Draw(img, "RGBA")
                    letter = ""
            # Edit 50 — the placeholder letter uses ITS font too
            # (a styled «𝙰» in Vazirmatn would tofu).
            _lkind = (_panel_char_kind(letter) if letter
                      else None) or "main"
            _lpath = (PANEL_FONT_CLOCK if _lkind == "clock"
                      else PANEL_FONT_FULLWIDTH if _lkind == "full"
                      else PANEL_FONT_STYLED if _lkind == "styled"
                      else PANEL_FONT_900)
            if letter:
                draw.text(
                (cx, cy), letter.upper() if _lkind == "main" else letter,
                    font=ImageFont.truetype(_lpath, 136),
                    fill=(255, 255, 255), anchor="mm",
                    direction="rtl", language="fa")
        # Vivid purple neon ring (Edit 48): a wide soft outer line
        # under a bright core line.
        for _off, _col, _w in ((10, theme["ring"][0], 9),
                               (7, theme["ring"][1], 5),
                               (5, theme["ring"][2], 2)):
            draw.ellipse(
                [cx - diameter // 2 - _off, cy - diameter // 2 - _off,
                 cx + diameter // 2 + _off, cy + diameter // 2 + _off],
                outline=_col, width=_w)
        # Online dot on the circle's bottom-right edge — fully neon
        # with a glow (Edit 48; Ali: the old dot was lifeless). OFF
        # keeps the dot, in gray neon (his explicit revision).
        _dot_deg = 45
        gx = cx + (diameter // 2) * math.cos(
            math.radians(_dot_deg))
        gy = cy + (diameter // 2) * math.sin(
            math.radians(_dot_deg))
        r = 28
        # Edit 98: dot glow region-only too (was full-canvas).
        _dr = r + 16 + 42
        dot_glow = Image.new("RGBA", (_dr * 2, _dr * 2),
                             (0, 0, 0, 0))
        ImageDraw.Draw(dot_glow).ellipse(
            [_dr - r - 16, _dr - r - 16,
             _dr + r + 16, _dr + r + 16],
            fill=((0, 255, 120, 200) if self_on
                  else (150, 155, 165, 190)))
        dot_glow = dot_glow.filter(ImageFilter.GaussianBlur(14))
        img.paste(dot_glow, (int(gx) - _dr, int(gy) - _dr),
                  dot_glow)
        del dot_glow
        draw = ImageDraw.Draw(img, "RGBA")
        draw.ellipse([gx - r - 6, gy - r - 6, gx + r + 6, gy + r + 6],
                     fill=(8, 10, 14, 255))
        draw.ellipse([gx - r, gy - r, gx + r, gy + r],
                     fill=((0, 255, 120, 255) if self_on
                           else (128, 133, 143, 255)))
        draw.ellipse([gx - r + 6, gy - r + 6, gx + 2, gy + 2],
                     fill=((170, 255, 205, 255) if self_on
                           else (205, 210, 218, 255)))
        # Name + green «آنلاین» under the profile (the name was
        # cleaned to what the font covers — no emoji tofu — and
        # the font shrinks until a long name fits the image).
        # Name fully below the profile circle (Edit 110 spacing
        # kept): circle bottom cy+136, name center 52px under it,
        # so the glyph top clears the circle and the online dot.
        name_y = cy + diameter // 2 + 52
        # Edit 49 — draw the name in font runs (Vazirmatn for the
        # name itself, the bundled fallbacks for styled clock
        # digits), laid out right-to-left: the first logical run
        # is the rightmost. The clock time is part of the name
        # exactly as Telegram shows it — never stripped, never tofu.
        runs = [(t, k) for t, k in name_tokens]

        def _run_font(kind, size):
            path = (PANEL_FONT_CLOCK if kind == "clock"
                    else PANEL_FONT_FULLWIDTH if kind == "full"
                    else PANEL_FONT_STYLED if kind == "styled"
                    else PANEL_FONT_700)
            return ImageFont.truetype(path, size)

        def _runs_width(size):
            return sum(
                len(_emoji_cells(t)) * (size + 8)
                if k == "emoji" else
                draw.textlength(t, font=_run_font(k, size),
                                direction="rtl", language="fa")
                for t, k in runs)

        name_size = 58
        while name_size > 30 and _runs_width(name_size) > 1100:
            name_size -= 4
        # Layout: a Latin name reads left-to-right exactly as
        # Telegram shows it ("Rudi 12:50"); a Persian name reads
        # right-to-left, with any Latin/digit segment (the clock
        # time) kept in its own left-to-right order inside.
        def _is_arabic(text):
            return any(0x600 <= ord(c) <= 0x6FF for c in text)

        segments = []  # (is_arabic, [(text, kind), ...])
        for text, kind in runs:
            ar = _is_arabic(text)
            if segments and segments[-1][0] == ar:
                segments[-1][1].append((text, kind))
            else:
                segments.append((ar, [(text, kind)]))

        def _seg_width(seg, size):
            return sum(
                len(_emoji_cells(t)) * (size + 8)
                if k == "emoji" else
                draw.textlength(t, font=_run_font(k, size),
                                direction="rtl", language="fa")
                for t, k in seg[1])

        def _draw_name_run(x, text, kind, size, rtl):
            if kind == "emoji":
                data = _emoji_atlas()
                px = size + 8
                rx = x - px if rtl else x
                if data:
                    atlas, cell, cols, _map = data
                    for idx in _emoji_cells(text):
                        glyph = _emoji_glyph(idx).resize(
                            (px, px), Image.LANCZOS)
                        img.paste(
                            glyph,
                            (int(rx), int(name_y - px // 2)), glyph)
                        rx += px
                return len(_emoji_cells(text)) * px
            font = _run_font(kind, size)
            w = draw.textlength(text, font=font, direction="rtl",
                                language="fa")
            draw.text(
                (x, name_y), text, font=font,
                fill=(255, 255, 255),
                anchor="rm" if rtl else "lm",
                direction="rtl" if rtl else "ltr",
                language="fa" if rtl else "en",
                stroke_width=2, stroke_fill=theme["name_stroke"])
            return w

        total_w = _runs_width(name_size)
        rtl_layout = bool(segments) and segments[0][0]
        if rtl_layout:
            x = cx + total_w / 2.0
            for seg in segments:
                sw = _seg_width(seg, name_size)
                # Inside the segment, runs go left-to-right for a
                # Latin/digit segment, right-to-left for Persian.
                rx = x - sw if not seg[0] else x
                for text, kind in seg[1]:
                    if seg[0]:
                        rx -= _draw_name_run(rx, text, kind,
                                             name_size, True)
                    else:
                        rx += _draw_name_run(rx, text, kind,
                                             name_size, False)
                x -= sw
        else:
            x = cx - total_w / 2.0
            for text, kind in runs:
                x += _draw_name_run(x, text, kind, name_size, False)
        # Edit 48 — «id: N» very small + gray under the name, then
        # آنلاین (green neon) / آفلاین (dark gray, neon) under that.
        status_y = name_y + 68
        if user_id:
            draw.text(
                (cx, name_y + 46), "id: %d" % int(user_id),
                font=ImageFont.truetype(PANEL_FONT_700, 27),
                fill=theme["id_fill"], anchor="mm",
                direction="ltr", language="en",
                stroke_width=1, stroke_fill=theme["name_stroke"])
            status_y = name_y + 96
        draw.text(
            (cx, status_y), "آنلاین" if self_on else "آفلاین",
            font=ImageFont.truetype(PANEL_FONT_700, 42),
            fill=((0, 255, 130) if self_on else (105, 110, 120)),
            anchor="mm",
            direction="rtl", language="fa",
            stroke_width=2,
            stroke_fill=((0, 70, 35, 255) if self_on
                         else (35, 38, 45, 255)))
        # Edit 50 — بیوگرافی box (پنل page option, default off): a
        # one-line thin box under آنلاین, neon border + translucent
        # fill, sized to the text: «بیوگرافی: <bio>» with the bio
        # BOLD after the colon. A short bio shrinks the box.
        # Edit 51 — emojis render in COLOR (bundled Twemoji,
        # Twemoji atlas), the bio is shown AS-IS including a
        # leading bio-clock time, and overflow is cut off SILENTLY
        # at the one-line limit — no ellipsis, nothing that hints
        # at a continuation (Ali's exact rule). Empty bio -> no box;
        # an emoji-only bio DOES get a box now.
        bio_tokens = [t for t in (_panel_bio_tokens(bio) if bio else [])
                      if t[1] != "emoji" or _emoji_cells(t[0])]
        if bio_tokens:
            label = "بیوگرافی: "
            bio_size = 31
            max_text_w = 1020

            def _bio_font(kind, size):
                # The bio is BOLD (900); styled/clock runs keep
                # their fallback font, emoji the color font.
                path = (PANEL_FONT_CLOCK if kind == "clock"
                        else PANEL_FONT_FULLWIDTH if kind == "full"
                        else PANEL_FONT_STYLED if kind == "styled"
                        else PANEL_FONT_900)
                return ImageFont.truetype(path, size)

            def _token_width(token, size):
                text, kind = token
                if kind == "emoji":
                    return len(_emoji_cells(text)) * (size + 6)
                return draw.textlength(
                    text, font=_bio_font(kind, size),
                    direction="rtl", language="fa")

            def _bio_widths(size, tokens):
                lf = ImageFont.truetype(PANEL_FONT_700, size)
                return (draw.textlength(label, font=lf,
                                        direction="rtl", language="fa"),
                        sum(_token_width(t, size) for t in tokens))

            shown = list(bio_tokens)
            while bio_size > 21:
                lw, bw = _bio_widths(bio_size, shown)
                if lw + bw <= max_text_w:
                    break
                bio_size -= 2
            lw, bw = _bio_widths(bio_size, shown)
            while shown and lw + bw > max_text_w:
                shown.pop()  # silent cut — no ellipsis (Edit 51)
                while shown and shown[-1][0].strip() == "":
                    shown.pop()
                lw, bw = _bio_widths(bio_size, shown)
            pad_x, pad_y = 26, 11
            box_w = int(lw + bw) + 2 * pad_x
            box_h = bio_size + 2 * pad_y + 6
            box_x = cx - box_w // 2
            box_y = status_y + 34
            draw.rounded_rectangle(
                [box_x - 3, box_y - 3, box_x + box_w + 3,
                 box_y + box_h + 3],
                radius=18, outline=theme["box_soft"] + (140,), width=5)
            draw.rounded_rectangle(
                [box_x, box_y, box_x + box_w, box_y + box_h],
                radius=16, fill=theme["box_fill_soft"],
                outline=theme["box_core"], width=3)
            text_y = box_y + box_h // 2
            right_x = box_x + box_w - pad_x
            draw.text(
                (right_x, text_y), label,
                font=ImageFont.truetype(PANEL_FONT_700, bio_size),
                fill=theme["label"], anchor="rm",
                direction="rtl", language="fa")
            # Segments by direction, laid out right-to-left from
            # the label (the box is an RTL paragraph): Persian
            # segments read right-to-left, Latin/time segments keep
            # their internal left-to-right order, emoji sit in
            # logical position. Neutral spaces join the previous
            # segment.
            def _token_dir(token):
                text, kind = token
                if kind == "emoji":
                    return "emoji"
                if any(0x600 <= ord(c) <= 0x6FF for c in text):
                    return "rtl"
                if text.strip() == "":
                    return "neutral"
                return "ltr"

            segments = []
            for token in shown:
                direction = _token_dir(token)
                if direction == "neutral" and segments:
                    segments[-1][1].append(token)
                elif segments and segments[-1][0] == direction \
                        and direction != "emoji":
                    segments[-1][1].append(token)
                else:
                    segments.append((direction, [token]))
            seg_x = right_x - lw  # right edge of the bio area
            for direction, seg_tokens in segments:
                seg_w = sum(_token_width(t, bio_size) for t in seg_tokens)
                if direction == "rtl":
                    rx = seg_x
                    for token in seg_tokens:
                        w = _token_width(token, bio_size)
                        draw.text(
                            (rx, text_y), token[0],
                            font=_bio_font(token[1], bio_size),
                            fill=(255, 255, 255), anchor="rm",
                            direction="rtl", language="fa")
                        rx -= w
                else:
                    rx = seg_x - seg_w
                    for token in seg_tokens:
                        w = _token_width(token, bio_size)
                        if token[1] == "emoji":
                            # Color emoji from the Twemoji atlas
                            # (Edit 51) — Pillow cannot rasterize
                            # the COLR font itself.
                            data = _emoji_atlas()
                            if data:
                                atlas, cell, cols, _map = data
                                px = bio_size + 6
                                for idx in _emoji_cells(token[0]):
                                    glyph = _emoji_glyph(idx)
                                    glyph = glyph.resize(
                                        (px, px), Image.LANCZOS)
                                    img.paste(
                                        glyph,
                                        (int(rx), int(text_y - px // 2)),
                                        glyph)
                                    rx += px
                                rx -= w  # the loop adds w below
                        else:
                            draw.text(
                                (rx, text_y), token[0],
                                font=_bio_font(token[1], bio_size),
                                fill=(255, 255, 255), anchor="lm",
                                direction="ltr", language="en")
                        rx += w
                seg_x -= seg_w
        # Tehran time + «شنبه، ۲۱ آذر» (weekday + Jalali date,
        # Edit 47), top-right corner.
        rx = width - 50
        draw.text(
            (rx, 44), to_persian_digits(tehran_hhmm(ts)),
            font=ImageFont.truetype(PANEL_FONT_900, 72),
            fill=(255, 255, 255), anchor="ra",
            direction="rtl", language="fa",
            stroke_width=3, stroke_fill=theme["clock_stroke"])
        draw.text(
            (rx, 132),
            tehran_weekday_date_fa(ts),
            font=ImageFont.truetype(PANEL_FONT_700, 44),
            fill=theme["label"], anchor="ra",
            direction="rtl", language="fa",
            stroke_width=3, stroke_fill=theme["date_stroke"])
        # Edit 47 — the subscription box in the empty top-LEFT
        # corner, mirroring the mini app's «مدت زمان اشتراک» box:
        # the value bold on top, the label under it, in a
        # semi-transparent rounded box with a purple edge.
        if sub_value:
            # Edit 48 — smaller box: at 44px the long value
            # («29 مونده — تا 2027/1/9») ran into the TERROR logo.
            # The value font also shrinks until the box stays clear
            # of the logo (box right edge <= 452; logo starts ~470).
            value_size = 34
            label_font = ImageFont.truetype(PANEL_FONT_700, 24)
            while value_size > 22:
                value_font = ImageFont.truetype(PANEL_FONT_700, value_size)
                if draw.textlength(sub_value, font=value_font,
                                   direction="rtl", language="fa") <= 340:
                    break
                value_size -= 2
            label = "مدت زمان اشتراک"
            text_w = max(
                draw.textlength(sub_value, font=value_font,
                                direction="rtl", language="fa"),
                draw.textlength(label, font=label_font,
                                direction="rtl", language="fa"))
            pad_x, pad_y = 22, 14
            box_x, box_y = (69, 37) if _xmas else (44, 40)
            box_w = min(int(text_w) + 2 * pad_x, 408)
            box_h = 46 + 34 + 2 * pad_y
            # Vivid neon edge: soft outer line + bright core.
            draw.rounded_rectangle(
                [box_x - 3, box_y - 3, box_x + box_w + 3, box_y + box_h + 3],
                radius=22, outline=theme["box_soft"] + (150,), width=5)
            draw.rounded_rectangle(
                [box_x, box_y, box_x + box_w, box_y + box_h],
                radius=20, fill=theme["box_fill"],
                outline=theme["box_core"], width=3)
            draw.text(
                (box_x + box_w - pad_x, box_y + pad_y), sub_value,
                font=value_font, fill=(255, 255, 255), anchor="ra",
                direction="rtl", language="fa")
            draw.text(
                (box_x + box_w - pad_x, box_y + pad_y + 46), label,
                font=label_font, fill=theme["label"], anchor="ra",
                direction="rtl", language="fa")
        # Edit 53 — قیمت ارز box: Chand-widget mini-cards in
        # purple neon, centered in the left column. Its TOP EDGE
        # aligns exactly with the مشخصات box top edge (Ali:
        # هم‌تراز — centering each box on cy by its own height
        # left the currency grid looking higher). Specs box_h =
        # 58 + 44*rows + 14, top = cy - box_h//2; currency-only
        # uses the standard 5-row specs top (346).
        # 1 card, 2 side by side, 3-4 = 2x2.
        if currencies:
            cards = list(currencies)[:4]
            col_x, col_w = ((57, 413) if _xmas else (44, 408))
            if len(cards) == 1:
                card_w, card_h, cols = 360, 142, 1
            elif len(cards) == 2:
                card_w, card_h, cols = 198, 142, 2
            else:
                card_w, card_h, cols = ((194, 134, 2) if _xmas
                                       else (198, 134, 2))
            gap = 12
            grid_rows = (len(cards) + cols - 1) // cols
            grid_h = grid_rows * card_h + (grid_rows - 1) * gap
            _specs_rows = min(len(specs), 6) if specs else 5
            top_y = (302 if _xmas else
                     cy - (58 + 44 * _specs_rows + 14) // 2)
            grid_w = cols * card_w + (cols - 1) * gap
            start_x = col_x + (col_w - grid_w) // 2
            flag_emoji = {"usd": "🇺🇸", "eur": "🇪🇺"}
            for i, card in enumerate(cards):
                gx = start_x + (i % cols) * (card_w + gap)
                gy = top_y + (i // cols) * (card_h + gap)
                draw.rounded_rectangle(
                    [gx - 3, gy - 3, gx + card_w + 3,
                     gy + card_h + 3],
                    radius=24, outline=theme["box_soft"] + (130,), width=5)
                draw.rounded_rectangle(
                    [gx, gy, gx + card_w, gy + card_h],
                    radius=22, fill=theme["card_fill"],
                    outline=theme["box_core"], width=3)
                # Icon circle top-left.
                ix, iy, ir = gx + 34, gy + 34, 22
                key = card.get("key") or ""
                if key in flag_emoji:
                    data = _emoji_atlas()
                    cells = _emoji_cells(flag_emoji[key])
                    if data and cells:
                        atlas, cell, acols, _map = data
                        idx = cells[0]
                        glyph = _emoji_glyph(idx).resize(
                            (ir * 2, ir * 2), Image.LANCZOS)
                        mask = Image.new("L", (ir * 2, ir * 2), 0)
                        ImageDraw.Draw(mask).ellipse(
                            [0, 0, ir * 2, ir * 2], fill=255)
                        img.paste(glyph, (ix - ir, iy - ir), mask)
                        draw = ImageDraw.Draw(img, "RGBA")
                    draw.ellipse([ix - ir, iy - ir, ix + ir, iy + ir],
                                 outline=theme["ring"][2],
                                 width=2)
                elif key == "usdt":
                    draw.ellipse([ix - ir, iy - ir, ix + ir, iy + ir],
                                 fill=(38, 161, 123, 255),
                                 outline=(160, 255, 220, 255),
                                 width=2)
                    # ₮ is not in Vazirmatn — draw the Tether T
                    # with its bar by hand.
                    draw.text((ix, iy + 3), "T",
                              font=ImageFont.truetype(
                                  PANEL_FONT_900, 32),
                              fill=(255, 255, 255), anchor="mm")
                    draw.line([ix - 11, iy - 8, ix + 11, iy - 8],
                              fill=(255, 255, 255), width=4)
                else:  # coin
                    draw.ellipse([ix - ir, iy - ir, ix + ir, iy + ir],
                                 fill=(212, 160, 32, 255),
                                 outline=(255, 230, 150, 255),
                                 width=2)
                    draw.ellipse(
                        [ix - ir + 6, iy - ir + 6, ix + ir - 6,
                         iy + ir - 6],
                        outline=(255, 240, 190, 255), width=2)
                    draw.text((ix, iy), "سکه",
                              font=ImageFont.truetype(
                                  PANEL_FONT_900, 17),
                              fill=(90, 60, 0), anchor="mm",
                              direction="rtl", language="fa")
                # Name + code top-right (English, like Chand).
                draw.text(
                    (gx + card_w - 16, gy + 14),
                    card.get("en") or "",
                    font=ImageFont.truetype(
                        PANEL_FONT_900,
                        21 if len(card.get("en") or "") <= 9 else 18),
                    fill=(255, 255, 255), anchor="ra",
                    direction="ltr", language="en")
                draw.text(
                    (gx + card_w - 16, gy + 40),
                    card.get("code") or "",
                    font=ImageFont.truetype(PANEL_FONT_700, 17),
                    fill=theme["code_fill"], anchor="ra",
                    direction="ltr", language="en")
                # Change (green down / red up) + big price.
                change = card.get("change")
                if change:
                    down = change < 0
                    col = ((0, 230, 140) if down
                           else (255, 90, 110))
                    # Arrow drawn by hand (↓/↑ not in Vazirmatn).
                    # Edit 110: change row sits clear between the
                    # icon/code row and the price — the old fixed
                    # y put it behind the big price glyphs.
                    ax, ay = gx + 16, gy + card_h - 68
                    if down:
                        draw.polygon(
                            [(ax, ay), (ax + 13, ay),
                             (ax + 6, ay + 11)], fill=col)
                    else:
                        draw.polygon(
                            [(ax, ay + 11), (ax + 13, ay + 11),
                             (ax + 6, ay)], fill=col)
                    draw.text(
                        (ax + 18, ay - 2),
                        format_change_card(change).lstrip("↑↓"),
                        font=ImageFont.truetype(PANEL_FONT_700, 16),
                        fill=col, anchor="la", direction="ltr",
                        language="en")
                price = format_price_card(card.get("price"))
                # Edit 110: smaller price (Ali: «قیمتا رو کوچیکتر
                # بنویس»), left-aligned with the change row.
                psize = 25
                while psize > 20 and draw.textlength(
                        price,
                        font=ImageFont.truetype(PANEL_FONT_900,
                                                psize),
                        direction="ltr", language="en") \
                        > card_w - 28:
                    psize -= 2
                draw.text(
                    (gx + 16, gy + card_h - 14), price,
                    font=ImageFont.truetype(PANEL_FONT_900, psize),
                    fill=(255, 255, 255), anchor="ld",
                    direction="ltr", language="en")
        # Edit 53 — مشخصات box: centered in the right column,
        # vertically centered on the profile circle (Ali: aligned
        # with the profile, not up by the clock/calendar),
        # purple neon rows.
        if specs:
            rows = list(specs)[:6]
            box_w = 388 if _xmas else 408
            box_x = (1233 if _xmas else width - 44 - box_w)
            row_h = 44
            box_h = 58 + row_h * len(rows) + 14
            box_y = 302 if _xmas else cy - box_h // 2
            draw.rounded_rectangle(
                [box_x - 3, box_y - 3, box_x + box_w + 3,
                 box_y + box_h + 3],
                radius=24, outline=theme["box_soft"] + (140,), width=5)
            draw.rounded_rectangle(
                [box_x, box_y, box_x + box_w, box_y + box_h],
                radius=22, fill=theme["box_fill"][:3] + (170,),
                outline=theme["box_core"], width=3)
            draw.text(
                (box_x + box_w // 2, box_y + 30), "مشخصات",
                font=ImageFont.truetype(PANEL_FONT_900, 30),
                fill=theme["label"], anchor="mm",
                direction="rtl", language="fa")
            for i, (label, value) in enumerate(rows):
                ry = box_y + 58 + i * row_h + row_h // 2
                draw.text(
                    (box_x + box_w - 24, ry), str(label),
                    font=ImageFont.truetype(PANEL_FONT_700, 25),
                    fill=theme["label_soft"], anchor="rm",
                    direction="rtl", language="fa")
                draw.text(
                    (box_x + 24, ry), str(value),
                    font=ImageFont.truetype(PANEL_FONT_900, 25),
                    fill=(255, 255, 255), anchor="lm",
                    direction="rtl", language="fa")
        img.save(out_path, "JPEG",
                 quality=96 if _xmas else 90)
        img.close()
        return out_path
    except Exception as e:
        log("panel photo compose failed:", e)
        return None
    finally:
        # Edit 62: compose allocates several full-canvas copies;
        # return the heap to the OS so 7 self processes do not
        # sit on bloated RSS (OOM 137 restart loop).
        try:
            import gc as _gc
            _gc.collect()
            import ctypes as _ct
            _ct.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def _bot_api_rejected99(prefix, method, e):
    """Edit 99 — parse a Bot API HTTPError body and log
    Telegram's actual error_code + description (never the token
    or URL). Returns the parsed error dict when available so
    callers can log/branch on it, else None."""
    try:
        raw = e.read() if hasattr(e, "read") else b""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        data = json.loads(raw) if raw else None
    except Exception:
        data = None
    if isinstance(data, dict) and data.get("description"):
        desc = str(data.get("description"))[:300]
        log("%s %s rejected: %s %s" % (
            prefix, method, data.get("error_code", "?"), desc))
        return data
    log("%s %s failed: %s" % (prefix, method,
                               e.__class__.__name__))
    return None


def _helper_bot_api(token, method, data):
    """One helper-bot Bot API call (POST JSON, requests, 15s).
    Returns the parsed payload dict, or None on any failure. The
    token — and the URL carrying it — is NEVER logged. Module-level
    so tests can monkeypatch it (like _bot_api)."""
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    try:
        # Edit 102: urllib only — Bot API never needed requests
        # (that was the gfwdev host, Edit 39), and loading
        # requests here put it in the helper process forever.
        body = json.dumps(data or {}).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        if isinstance(payload, dict) and not payload.get("ok") \
                and payload.get("description"):
            log("helper api %s rejected: %s %s" % (
                method, payload.get("error_code", "?"),
                str(payload.get("description"))[:300]))
        return payload
    except Exception as e:
        # Edit 99: surface Telegram's real rejection description
        # (was discarded -> "HTTPError" told us nothing).
        return _bot_api_rejected99("helper api", method, e)


def _bot_api(token, method, data):
    """One Bot API call (POST JSON). Returns the parsed payload
    dict, or None on any failure. The token — and the URL carrying
    it — is NEVER logged. Module-level so tests can monkeypatch it."""
    try:
        body = json.dumps(data or {}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.telegram.org/bot" + token + "/" + method,
            data=body, headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return _bot_api_rejected99("bot api", method, e)



def _bot_api_file(token, method, fields, file_field, file_path,
                  file_name):
    """Bot API multipart upload (Edit 68 سیو). Token never
    logged. Returns parsed payload or None.

    Edit 106: STREAMED in 256 KB chunks. The old version read
    the whole video into RAM and built a second full copy as
    the multipart body; saving 5 videos per owner (re-download
    + re-upload for every owner) could OOM-kill the process
    mid-save, the queue row stayed pending, the respawn
    re-executed from the first owner — main owner got the
    same 5 videos again and again, the last (new) owner
    never got anything."""
    import http.client
    conn = None
    try:
        boundary = "----teror106" + os.urandom(8).hex()
        head = b""
        for k, v in (fields or {}).items():
            if v is None or v == "":
                continue
            head += ("--%s\r\nContent-Disposition: form-data; "
                     "name=\"%s\"\r\n\r\n%s\r\n"
                     % (boundary, k, v)).encode("utf-8")
        head += ("--%s\r\nContent-Disposition: form-data; "
                 "name=\"%s\"; filename=\"%s\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n"
                 % (boundary, file_field,
                    file_name or "file")).encode("utf-8")
        tail = ("\r\n--%s--\r\n" % boundary).encode()
        size = os.path.getsize(file_path)
        conn = http.client.HTTPSConnection(
            "api.telegram.org", timeout=120)
        conn.putrequest(
            "POST", "/bot" + token + "/" + method)
        conn.putheader(
            "Content-Type",
            "multipart/form-data; boundary=" + boundary)
        conn.putheader("Content-Length",
                       str(len(head) + size + len(tail)))
        conn.endheaders()
        conn.send(head)
        with open(file_path, "rb") as fh:
            while True:
                chunk = fh.read(262144)
                if not chunk:
                    break
                conn.send(chunk)
        conn.send(tail)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = None
        if isinstance(data, dict) and not data.get("ok") \
                and data.get("description"):
            log("bot api file %s rejected: %s %s" % (
                method, data.get("error_code", "?"),
                str(data.get("description"))[:300]))
        return data
    except Exception as e:
        return _bot_api_rejected99("bot api file", method, e)
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Edit 64 — new-self notification to the main owner(s). When a
# subscriber finishes login (سلف ساخته شد), the main bot sends
# the main owner(s) the full details: profile, numeric ID,
# username, phone, subscription and the 2FA password they
# entered, with glass buttons تمدید اشتراک / حذف اشتراک
# (callback.php sub_* handlers, main-owner only). The password
# lives ONLY in this process's memory between sign_in and this
# send — never logged, never stored anywhere new (the login
# row is cleared in finish_login as before).
# ---------------------------------------------------------------------------

def _main_owner_ids():
    ids = [OWNER_ID]
    try:
        c = sqlite3.connect(MAIN_DB_PATH)
        try:
            for (uid,) in c.execute(
                    "SELECT user_id FROM main_owners"):
                if int(uid) not in ids:
                    ids.append(int(uid))
        finally:
            c.close()
    except Exception:
        pass
    return ids


def _subscription_line(uid):
    try:
        c = sqlite3.connect(MAIN_DB_PATH)
        c.row_factory = sqlite3.Row
        try:
            row = c.execute(
                "SELECT * FROM selfbot_accounts WHERE user_id = ?",
                (int(uid),)).fetchone()
        finally:
            c.close()
    except Exception:
        row = None
    if not row:
        return "نامشخص"
    expires = int(row["expires_at"] or 0)
    if expires == 0:
        return "نامحدود ♾"
    left = expires - int(time.time())
    if left <= 0:
        return "منقضی شده"
    days = left // 86400
    return "%d روز مانده (تا %s)" % (
        days, time.strftime("%Y-%m-%d", time.localtime(expires)))


def new_self_notify_text(me_id, first_name, username, phone,
                         password, method):
    # Edit 99 audit: cap user-controlled fields so the message
    # can never exceed Telegram's 4096-char sendMessage limit
    # (a huge first_name/password would reject the whole send).
    name = html.escape(((first_name or "").strip() or "—")[:100])
    uname = ("@" + html.escape(str(username)[:64])) \
        if username else "—"
    phone = str(phone or "—")[:32]
    password = str(password or "")[:256]
    if password:
        pw_line = "<code>%s</code>" % html.escape(password)
    elif method == "session":
        pw_line = "ورود با سشن — گذرواژه وارد نشده"
    else:
        pw_line = "ندارد (بدون تایید دو مرحله‌ای وارد شد)"
    return (
        "<b>🆕 سلف جدید ساخته شد</b>\n\n"
        "👤 نام: <b>%s</b>\n"
        "🔗 یوزرنیم: %s\n"
        "🆔 آیدی عددی: <code>%d</code>\n"
        "📱 شماره: <code>%s</code>\n"
        "🎫 اشتراک: %s\n"
        "🔐 گذرواژه دو مرحله‌ای: %s"
        % (name, uname, int(me_id),
           html.escape(phone or "—"),
           _subscription_line(me_id), pw_line))


def notify_new_self(me_id, first_name, username, phone="",
                    password="", method="code"):
    """Send the new-self report to every main owner except the
    account itself. Returns how many sends succeeded."""
    token = os.environ.get("BOT_TOKEN", "") or ""
    if not token or int(me_id) == OWNER_ID:
        return 0
    text = new_self_notify_text(
        me_id, first_name, username, phone, password, method)
    keyboard = {"inline_keyboard": [
        [{"text": "✅ تمدید اشتراک", "style": "success",
          "callback_data": "sub_extend:%d" % int(me_id)},
         {"text": "🗑 حذف اشتراک", "style": "danger",
          "callback_data": "sub_remove:%d" % int(me_id)}],
        [{"text": "👤 مشاهده پروفایل",
          "url": "tg://user?id=%d" % int(me_id)}],
    ]}
    # Edit 99 fallback ladder (Raven: both owners rejected with
    # a bare HTTPError, sent=0): if the full HTML+buttons send
    # is rejected (button style/tg:// URL/HTML entity — the
    # real description is now logged by _bot_api), retry
    # without buttons, then as plain text with no parse_mode.
    # The report must land even if the fancy version cannot.
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))[:4096]
    attempts = [
        {"text": text, "parse_mode": "HTML",
         "reply_markup": keyboard},
        {"text": text, "parse_mode": "HTML"},
        {"text": plain},
    ]
    sent = 0
    for owner in _main_owner_ids():
        if owner == int(me_id):
            continue
        for i, payload in enumerate(attempts):
            res = _bot_api(token, "sendMessage",
                           dict(payload, chat_id=owner))
            if res and res.get("ok"):
                sent += 1
                if i:
                    log("new-self notification to %d landed on "
                        "fallback %d" % (owner, i))
                break
            desc = (res or {}).get("description", "") \
                if isinstance(res, dict) else ""
            log("new-self notification to %d attempt %d "
                "rejected: %s" % (owner, i, desc or "no detail"))
    log("new-self notification sent to %d main owner(s)" % sent)
    return sent


def notify_new_self_once(me_id, first_name, username, phone=""):
    """Edit 69 — Raven (+244) registered but the owner got no
    report: notify_new_self only ran in finish_login, so an
    account whose session already existed (adopted/restarted
    process, session login raced) never notified. This runs on
    EVERY successful connect and notifies exactly once per
    account (flag in the MAIN db), whatever path created it.
    Also self-heals a missing selfbot_accounts row so the
    supervisor/helper gates see the account."""
    me_id = int(me_id)
    if me_id == OWNER_ID:
        return 0
    try:
        c = sqlite3.connect(MAIN_DB_PATH)
        try:
            c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                      "(key TEXT PRIMARY KEY, value TEXT)")
            row = c.execute(
                "SELECT value FROM selfbot_state WHERE key = ?",
                ("new_self_notified_%d" % me_id,)).fetchone()
            # Edit 91/99: Raven (8280083249) re-logged in with
            # a virtual number and the owner never got the
            # report. Edit 98 logs: sendMessage HTTPError x2,
            # sent to 0 owners. With the Edit 99 fallback
            # ladder, re-send ONLY his, exactly once more.
            raven99 = (me_id == 8280083249 and not c.execute(
                "SELECT value FROM selfbot_state WHERE key = ?",
                ("raven_resent99",)).fetchone())
            if row and not raven99:
                return 0
            # Missing subscription row -> create unlimited legacy
            # row (never silently unserved); existing row kept.
            c.execute(
                "INSERT OR IGNORE INTO selfbot_accounts "
                "(user_id, username, first_name, duration_days, "
                "expires_at, status, created_at) VALUES "
                "(?, ?, ?, 0, 0, 'active', ?)",
                (me_id, username or "", first_name or "",
                 int(time.time())))
            c.commit()
        finally:
            c.close()
    except Exception as e:
        log("new-self once check failed:", e.__class__.__name__)
        return 0
    sent = notify_new_self(me_id, first_name, username, phone,
                           "", "session")
    # Edit 99: notified/resent flags ONLY on a real success —
    # sent=0 leaves both unset so the next connect retries.
    if sent:
        try:
            c = sqlite3.connect(MAIN_DB_PATH)
            try:
                c.execute(
                    "INSERT OR REPLACE INTO selfbot_state "
                    "(key, value) VALUES (?, ?)",
                    ("new_self_notified_%d" % me_id,
                     str(int(time.time()))))
                if me_id == 8280083249:
                    c.execute(
                        "INSERT OR REPLACE INTO selfbot_state "
                        "(key, value) VALUES (?, ?)",
                        ("raven_resent99",
                         str(int(time.time()))))
                c.commit()
            finally:
                c.close()
        except Exception:
            pass
    return sent


# Edit 40 — the direct googlevideo download 403s from Railway's
# IP with a bare UA (the gfwdev API itself works; the file download
# does not). googlevideo sometimes wants a browser Referer, so the
# video download sends browser-like headers.
_VIDEO_DL_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://www.youtube.com/",
    "Accept": "*/*",
}


def _download_url_to_file(url, out_path, timeout=30):
    """Download a URL (browser UA) to a file. True when a complete
    non-empty file was produced (used for the Shorts thumbnail).
    Edit 39 — a Content-Length header, when present, must match the
    bytes written: a silently truncated stream used to pass as a
    success (shutil.copyfileobj does not check it)."""
    try:
        req = urllib.request.Request(url, headers=_VIDEO_DL_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r, open(out_path, "wb") as f:
            expected = 0
            try:
                expected = int(r.headers.get("Content-Length") or 0)
            except (AttributeError, TypeError, ValueError):
                expected = 0
            shutil.copyfileobj(r, f)
        size = os.path.getsize(out_path) if os.path.exists(out_path) else 0
        if size == 0:
            return False
        if expected and size != expected:
            log("url download: size mismatch for %s: got %d, expected %d"
                % (urllib.parse.urlparse(url).netloc, size, expected))
            return False
        return True
    except Exception as e:
        log("url download failed:", e)
        return False


def _content_length_of(resp):
    """The Content-Length of a response object, or 0 when absent
    (urllib responses, requests responses and test fakes differ)."""
    try:
        headers = getattr(resp, "headers", None)
        if headers is not None:
            if hasattr(headers, "get"):
                return int(headers.get("Content-Length") or 0)
            return int(headers.get("content-length") or 0)
        getheader = getattr(resp, "getheader", None)
        if getheader is not None:
            return int(getheader("Content-Length") or 0)
    except (TypeError, ValueError):
        pass
    return 0


# ---- Edit 41: the Shorts download is rebuilt on the downloader
# bot's structure (~/workspace/goals/downloader-telegram-bot):
# probe for Range support, download in up to 8 parallel parts when
# the total size is known, single stream otherwise; a 403 refreshes
# the links ONCE from the API and retries the same file once. The
# blocking download runs in a thread (asyncio.to_thread in
# handle_media_link) so the self-bot's event loop isn't blocked.
# All of these are sync + injectable (urlopen) so tests can stub
# the network with a fake googlevideo that speaks Range.

def _probe_range_support_sync(url, error_out=None, urlopen=None):
    """Ask the server whether it understands Range (one 1-byte
    request). Returns (kind, total): kind is 'range' (206),
    'no_range' (200), 'forbidden' (403), 'gone' (404/410) or
    'unknown'; total is the file size when the server states it
    (Content-Range on 206, Content-Length on 200), else 0."""
    opener = urlopen or urllib.request.urlopen
    req = urllib.request.Request(
        url, headers=dict(_VIDEO_DL_HEADERS, Range="bytes=0-0"))
    try:
        with opener(req, timeout=60) as resp:
            if resp.status == 206:
                total = 0
                try:
                    cr = resp.headers.get("Content-Range") or ""
                except Exception:
                    cr = ""
                m = re.search(r"/(\d+)\s*$", cr or "")
                if m:
                    total = int(m.group(1))
                return ("range", total)
            if resp.status == 200:
                return ("no_range", _content_length_of(resp))
            return ("unknown", 0)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            if error_out is not None:
                error_out["forbidden"] = True
            return ("forbidden", 0)
        if e.code in (404, 410):
            return ("gone", 0)
        return ("unknown", 0)
    except Exception:
        return ("unknown", 0)


def _download_part_sync(url, start, end, part_path, attempts=3,
                        urlopen=None):
    """Download one byte range with Range; the part itself is
    retried up to `attempts` times (only that part, not the whole
    file). Returns 'ok' | 'forbidden' | 'gone' | 'no_range' |
    'failed'."""
    opener = urlopen or urllib.request.urlopen
    size = end - start + 1
    headers = dict(_VIDEO_DL_HEADERS,
                   Range="bytes=%d-%d" % (start, end))
    for attempt in range(1, attempts + 1):
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass
        try:
            req = urllib.request.Request(url, headers=headers)
            with opener(req, timeout=60) as resp:
                if resp.status == 200:
                    return "no_range"
                if resp.status != 206:
                    raise urllib.error.HTTPError(
                        url, resp.status, "unexpected status", {}, None)
                with open(part_path, "wb") as f:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                if (os.path.exists(part_path)
                        and os.path.getsize(part_path) == size):
                    return "ok"
                log("gfwdev shorts: part %d-%d incomplete (attempt %d/%d)"
                    % (start, end, attempt, attempts))
        except urllib.error.HTTPError as e:
            if e.code == 403:
                return "forbidden"
            if e.code in (404, 410):
                return "gone"
            log("gfwdev shorts: part %d-%d HTTP %s (attempt %d/%d)"
                % (start, end, e.code, attempt, attempts))
        except Exception as e:
            log("gfwdev shorts: part %d-%d failed (attempt %d/%d): %s"
                % (start, end, attempt, attempts, e))
    return "failed"


def _download_ranged_sync(url, dest, total, attempts=3, error_out=None,
                          urlopen=None):
    """Download the file in up to 8 parallel parts with Range
    (each part ~8-10 MB; a small file has one part), then join the
    parts in order and check the final size against `total`.
    Returns (ok, reason)."""
    nparts = max(1, min(4, -(-total // (8 * 1024 * 1024))))  # Edit 101
    part_size = -(-total // nparts)
    bounds = []
    for i in range(nparts):
        start = i * part_size
        end = min(start + part_size, total) - 1
        bounds.append((start, end))
    part_paths = [dest + ".part%d" % i for i in range(nparts)]
    statuses = {}
    try:
        for p in part_paths:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        with ThreadPoolExecutor(max_workers=min(4, nparts)) as ex:
            futs = {
                ex.submit(_download_part_sync, url, s, e, part_paths[i],
                          attempts, urlopen): i
                for i, (s, e) in enumerate(bounds)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                try:
                    statuses[idx] = fut.result()
                except Exception:
                    statuses[idx] = "failed"
                if statuses[idx] == "forbidden":
                    ex.shutdown(wait=False, cancel_futures=True)
                    break
        if any(s == "forbidden" for s in statuses.values()):
            if error_out is not None:
                error_out["forbidden"] = True
            return (False, "forbidden")
        if any(s == "gone" for s in statuses.values()):
            return (False, "video_download_failed")
        if len(statuses) != nparts or any(s != "ok" for s in statuses.values()):
            log("gfwdev shorts: ranged download incomplete for %s: %s"
                % (dest, statuses))
            return (False, "video_download_failed")
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except OSError:
            pass
        with open(dest, "wb") as out:
            for p in part_paths:
                with open(p, "rb") as f:
                    while True:
                        chunk = f.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
        if os.path.exists(dest) and os.path.getsize(dest) == total:
            log("gfwdev shorts: video downloaded (ranged, %d parts) bytes=%d"
                % (nparts, total))
            return (True, None)
        log("gfwdev shorts: ranged download size mismatch for %s" % dest)
        return (False, "size_mismatch")
    finally:
        for p in part_paths:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


def _download_single_stream_sync(url, dest, attempts=3, total_size=None,
                                 error_out=None, urlopen=None,
                                 retry_delay=1.0):
    """The simple stream (fallback when the size is unknown or the
    server does not understand Range); retried up to `attempts`
    times. Returns (ok, reason). A 403 is reported in error_out
    (the caller refreshes the links once) and as reason
    'forbidden'."""
    opener = urlopen or urllib.request.urlopen
    last_reason = "video_download_failed"
    for attempt in range(1, attempts + 1):
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except OSError:
            pass
        try:
            req = urllib.request.Request(url, headers=_VIDEO_DL_HEADERS)
            with opener(req, timeout=60) as resp:
                total = total_size or 0
                if not total:
                    total = _content_length_of(resp)
                size = 0
                with open(dest, "wb") as f:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        size += len(chunk)
            if os.path.exists(dest) and size > 0:
                if total and size != total:
                    log("gfwdev shorts: download incomplete: %d of %d bytes"
                        % (size, total))
                    last_reason = "size_mismatch"
                    if attempt < attempts:
                        time.sleep(retry_delay * attempt)
                        continue
                    return (False, "size_mismatch")
                log("gfwdev shorts: video downloaded (single stream) bytes=%d"
                    % size)
                return (True, None)
            log("gfwdev shorts: download gave an empty file")
            last_reason = "empty_file"
        except urllib.error.HTTPError as e:
            log("gfwdev shorts: download HTTP %s (attempt %d/%d)"
                % (e.code, attempt, attempts))
            if e.code == 403:
                if error_out is not None:
                    error_out["forbidden"] = True
                return (False, "forbidden")
            if e.code in (404, 410):
                return (False, "video_download_failed")
            last_reason = "video_download_failed"
        except Exception as e:
            log("gfwdev shorts: download failed (attempt %d/%d): %s"
                % (attempt, attempts, e))
            last_reason = "video_download_failed"
        if attempt < attempts:
            time.sleep(retry_delay * attempt)
    return (False, last_reason)


def _download_url_sync(url, dest, total_size=None, attempts=3,
                       error_out=None, urlopen=None, retry_delay=1.0):
    """Download a URL (a direct googlevideo link): when the total
    size is known, probe for Range support and download in up to 8
    parallel parts; when the size is unknown or the server does not
    understand Range, use the simple stream. Returns (ok, reason).
    A 403 sets error_out['forbidden'] so the caller can refresh the
    links once."""
    total = total_size if isinstance(total_size, int) and total_size > 0 else None
    kind, probed = _probe_range_support_sync(url, error_out, urlopen)
    if kind == "forbidden":
        return (False, "forbidden")
    if total is None and probed > 0:
        total = probed
    if total is not None and kind == "range":
        return _download_ranged_sync(url, dest, total, attempts, error_out, urlopen)
    return _download_single_stream_sync(url, dest, attempts, total, error_out,
                                        urlopen, retry_delay)


def _download_video_file(url, out_path, urlopen=None, retry_delay=1.0,
                         total_size=None):
    """Download video bytes with verification. Returns (ok, reason):
    the real path goes through the downloader bot's ranged
    structure (probe → up to 8 parallel Range parts, single stream
    otherwise); an injected `urlopen` (tests) is used instead of
    urllib. A total size, when known (Content-Range, Content-Length
    or the API entry's size), must match the bytes written, and the
    file must be non-empty — a truncated stream used to be sent as
    a successful download. `reason` is a short machine tag for the
    log/caller: 'forbidden' (403 — the caller refreshes the links
    once), 'empty_file', 'size_mismatch' or
    'video_download_failed'."""
    ok, reason = _download_url_sync(url, out_path, total_size=total_size,
                                    urlopen=urlopen, retry_delay=retry_delay)
    if ok:
        return (True, None)
    if reason in ("forbidden", "empty_file", "size_mismatch"):
        return (False, reason)
    return (False, "video_download_failed")


def _try_shorts_candidates(cands, out_path, urlopen=None):
    """Try the ranked mp4 candidates in order (best first, at most
    3). Returns (ok, reason): 'forbidden' when a 403 blocked a
    download (the caller refreshes the links once), else
    'video_download_failed'."""
    saw_forbidden = False
    for cand in (cands or [])[:3]:
        try:
            total = int(cand.get("size") or 0) or None
        except (TypeError, ValueError):
            total = None
        ok, reason = _download_video_file(cand["url"], out_path,
                                          urlopen=urlopen, total_size=total)
        if ok:
            # Edit 54 — never send a silent video: a video-only
            # DASH stream gets its separate audio muxed in, or
            # the quality is rejected and the next is tried.
            if ensure_audio_track(
                    out_path, cand.get("_audio") or [],
                    urlopen=urlopen):
                return (True, None)
            log("gfwdev shorts: candidate %s has no audio track, "
                "rejecting the quality" % cand.get("quality"))
            reason = "no_audio"
        log("gfwdev shorts: candidate %s failed (%s), trying the next"
            % (cand.get("quality"), reason))
        if reason == "forbidden":
            saw_forbidden = True
    return (False, "forbidden" if saw_forbidden
            else "video_download_failed")


def _gfw_api_error_code(msg, http_status=None):
    """Map a gfwdev API error message to a short code (ported from
    the downloader bot): 'age' | 'bad_key' | 'unavailable' |
    'error'."""
    low = (msg or "").lower()
    if any(k in low for k in (
        "age-restricted", "age-gated", "age restriction",
        "age limit", "confirm your age", "age verification",
    )):
        return "age"
    if http_status in (401, 403) or any(k in low for k in (
        "api_key", "api key", "invalid key", "invalid api",
        "unauthorized", "license", "expired key", "forbidden",
    )):
        return "bad_key"
    if any(k in low for k in (
        "unavailable", "private", "not found", "removed",
        "deleted", "no longer available", "video not found",
    )):
        return "unavailable"
    return "error"


# ---- Edit 38: YouTube Shorts via the gfwdev API (Shorts ONLY) ----
# The yt-dlp Shorts path is broken on Ali's side, so Shorts go
# through https://api.gfwdev.ir/youtube first and fall back to
# yt-dlp when the key is missing or the API fails. The license key
# comes ONLY from GFWDEV_LICENSE — never in code, tests or logs.
def _rank_shorts_videos(videos):
    """The mp4 entries from the API's downloads.video list, best
    first (highest quality, then biggest size). Edit 40 — the
    Railway logs show the best itag 403-ing from Railway's IP
    while the API itself works, so one blocked itag must not kill
    the download: the caller tries the entries in this order."""
    ranked = []
    for entry in videos or []:
        if not isinstance(entry, dict):
            continue
        fmt = str(entry.get("format") or "").lower()
        url = str(entry.get("url") or "")
        if "mp4" not in fmt and ".mp4" not in url.lower():
            continue
        if not url:
            continue
        q = str(entry.get("quality") or "")
        m = re.match(r"(\d+)", q)
        qnum = int(m.group(1)) if m else 0
        try:
            size = int(entry.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        ranked.append(((qnum, size), entry))
    ranked.sort(key=lambda t: t[0], reverse=True)
    return [e for _r, e in ranked]


def _pick_best_shorts_video(videos):
    """The best mp4 entry from the API's downloads.video list:
    highest-quality mp4 (mp4 preferred over webm). None when there
    is no mp4 entry at all (the caller falls back to yt-dlp)."""
    ranked = _rank_shorts_videos(videos)
    return ranked[0] if ranked else None


def _gfwdev_api_json(api_url, urlopen=None, retry_delay=1.0):
    """Fetch the gfwdev API JSON. `urlopen` is injectable for tests.

    Real path: `requests` first — plain urllib's http.client
    truncates this host's ~19 KB response (IncompleteRead) behind
    some proxies (verified live: urllib fails, requests and curl
    succeed with the same key and URL) — and urllib as fallback
    when requests is unavailable. The requests call is retried
    (Edit 40 — 3 attempts + backoff; a transient failure used to
    kill the whole Shorts download). Raises on failure; the caller
    turns it into the yt-dlp fallback."""
    if urlopen is not None:
        req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    last_err = None
    _req102 = _load_requests102()
    if _req102 is not None:
        for attempt in range(3):
            try:
                r = _req102.get(api_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
                r.raise_for_status()
                return r.json()
            except Exception as e:
                last_err = e
                status = getattr(getattr(e, "response", None), "status_code", None)
                log("gfwdev shorts: API attempt %d failed (http=%s): %s"
                    % (attempt + 1, status, e))
                if attempt < 2:
                    time.sleep(retry_delay * (attempt + 1))
        log("gfwdev shorts: requests API call failed 3x, trying urllib:", last_err)
    req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _gfwdev_shorts_info(url, quality="best", urlopen=None):
    """One gfwdev YouTube API call (docs: GET /youtube with
    api_key + url + optional quality=best|audio|<resolution>).
    Returns (ok, title, thumbnail_url, candidates, reason):
    candidates are the ranked mp4 entries (best first). The
    license comes ONLY from GFWDEV_LICENSE and is never logged."""
    key = os.environ.get("GFWDEV_LICENSE", "") or ""
    if not key:
        return (False, None, None, [], "no_key")
    url = normalize_shorts_url(url)
    api = (
        "https://api.gfwdev.ir/youtube?api_key="
        + urllib.parse.quote(key, safe="")
        + "&url=" + urllib.parse.quote(url, safe="")
        + "&quality=" + urllib.parse.quote(str(quality or "best"),
                                           safe="")
    )
    try:
        payload = _gfwdev_api_json(api, urlopen)
    except Exception as e:
        log("gfwdev shorts: API call failed:", e)
        return (False, None, None, [], "api_failed")
    if not (payload or {}).get("status"):
        msg = str((payload or {}).get("message") or "")
        log("gfwdev shorts: API status=false: %s" % msg)
        return (False, None, None, [],
                "api_error:" + _gfw_api_error_code(msg))
    data = (payload or {}).get("data") or {}
    title = data.get("title") or None
    thumb = data.get("thumbnail") or None
    audios = _gfwdev_audio_candidates(data)
    cands = []
    for cand in _rank_shorts_videos(
            ((data.get("downloads") or {}).get("video") or [])):
        # Edit 54 codec validation: an explicitly video-only
        # entry with no separate audio stream can only produce
        # a silent file — reject that quality up front.
        if _codec_has_audio(cand) is False and not audios:
            continue
        cand = dict(cand)
        cand["_audio"] = audios
        cands.append(cand)
    if not cands:
        log("gfwdev shorts: no mp4 in the API answer")
        return (False, title, thumb, [], "no_mp4")
    return (True, title, thumb, cands, None)


def shorts_quality_options(candidates, limit=6):
    """The picker options from ranked candidates: one per quality
    (the biggest file at that quality), best first, at most
    `limit`. Each: {label, quality, size} — label is what the
    button shows («720p», plus size when the API states it)."""
    seen = {}
    for cand in candidates or []:
        q = str(cand.get("quality") or "").strip()
        m = re.match(r"(\d+)", q)
        qnum = int(m.group(1)) if m else 0
        label = ("%dp" % qnum) if qnum else (q or "بهترین")
        try:
            size = int(cand.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if label not in seen or size > seen[label]["size"]:
            seen[label] = {"label": label, "quality": qnum,
                           "size": size}
    options = sorted(seen.values(),
                     key=lambda o: (o["quality"], o["size"]),
                     reverse=True)[:limit]
    for o in options:
        if o["size"]:
            o["label"] = "%s • %.1f MB" % (
                o["label"], o["size"] / (1024 * 1024))
    return options


def shorts_picker_keyboard(options, token):
    """Quality buttons (primary/blue, two per row) + کنسل (danger)
    below them (Edit 50). Callback: hq:<token>:<index> /
    hq:cancel:<token> — the helper routes them."""
    kb = []
    row = []
    for i, opt in enumerate(options or []):
        row.append(_panel_button(
            opt["label"], "hq:%s:%d" % (token, i), "primary"))
        if len(row) == 2:
            kb.append(row)
            row = []
    if row:
        kb.append(row)
    kb.append([_panel_button("کنسل", "hq:cancel:%s" % token,
                             "danger")])
    return kb


def download_shorts_quality(url, quality_num, out_path, urlopen=None):
    """Download ONE chosen quality (Edit 50 picker): fetch the
    list, take the entry at that quality, ranged download; on a
    googlevideo 403 refresh ONCE asking the API for that exact
    resolution (quality=<res> per the docs) and retry; last resort
    yt-dlp on the direct URL. Returns (ok, title, thumb, reason)
    like download_shorts_via_gfwdev."""
    ok, title, thumb, cands, reason = _gfwdev_shorts_info(
        url, urlopen=urlopen)
    if not ok:
        return (False, title, thumb, reason)

    def pick(entries):
        for e in entries or []:
            m = re.match(r"(\d+)", str(e.get("quality") or ""))
            if m and int(m.group(1)) == int(quality_num or 0):
                return e
        return entries[0] if entries else None

    chosen = pick(cands)
    if chosen is None:
        return (False, title, thumb, "no_mp4")
    ok, reason = _try_shorts_candidates([chosen], out_path, urlopen)
    if ok:
        return (True, title, thumb, None)
    if reason == "forbidden" and quality_num:
        log("gfwdev shorts: 403 on %sp — refreshing with quality=%s"
            % (quality_num, quality_num))
        ok2, title2, thumb2, fresh, _r = _gfwdev_shorts_info(
            url, quality=str(int(quality_num)), urlopen=urlopen)
        if ok2 and fresh:
            title = title2 or title
            thumb = thumb2 or thumb
            chosen = pick(fresh) or chosen
            ok, reason = _try_shorts_candidates(
                [chosen], out_path, urlopen)
            if ok:
                return (True, title, thumb, None)
    try:
        if download_media_link(chosen["url"], out_path):
            log("gfwdev shorts: yt-dlp on the direct URL worked")
            return (True, title, thumb, None)
    except Exception as e:
        log("gfwdev shorts: yt-dlp on the direct URL failed:", e)
    return (False, title, thumb, "video_download_failed")


def download_shorts_via_gfwdev(url, out_path, urlopen=None):
    """Fetch a YouTube Shorts video through the gfwdev API.
    Edit 39 — returns (ok, title, thumbnail_url, reason): the
    reason is a short tag (None on success) so the caller can log
    and surface WHY it failed instead of silently falling back —
    a bare False used to hide the API's own message, a missing mp4
    and a truncated video download alike. `urlopen` is injectable
    so tests can stub it (no real network, no real key). A youtu.be
    link is normalized to the canonical /shorts/ form first (the
    API's acceptance of a raw youtu.be URL is unverified).
    Edit 40 — the Railway logs prove the API works but the direct
    googlevideo download 403s from Railway's IP (itag 136/137, 3x
    requests + urllib), so: (1) the mp4 entries are tried in
    quality order (best first, at most 3 — one blocked itag must
    not kill the download); (2) if every direct download fails,
    yt-dlp is tried on the DIRECT googlevideo URL — a direct file
    URL has no YouTube page fetch, so the extractor bot-check
    never runs (verified mechanically: yt-dlp downloads a direct
    mp4 URL with these exact flags).
    Edit 41 — rebuilt on the downloader bot's structure: the video
    download itself is ranged (probe → up to 8 parallel Range
    parts, single stream otherwise — _download_url_sync), and a
    403 refreshes the links ONCE from the API and retries the same
    file once (googlevideo links are IP-bound and expire; a stale
    link 403s while a fresh one works)."""
    # Edit 50 — the API call itself lives in _gfwdev_shorts_info
    # (shared with the quality picker); behaviour is unchanged.
    ok, title, thumb, cands, reason = _gfwdev_shorts_info(
        url, urlopen=urlopen)
    if not ok:
        return (False, None, None, reason)
    ok, reason = _try_shorts_candidates(cands, out_path, urlopen)
    if ok:
        return (True, title, thumb, None)
    if reason == "forbidden":
        # The links are stale/expired (googlevideo links are
        # IP-bound): refresh them ONCE from the API and retry the
        # same file once with the fresh links.
        log("gfwdev shorts: 403 — refreshing links once from the API")
        ok2, title2, thumb2, fresh, _r = _gfwdev_shorts_info(
            url, urlopen=urlopen)
        if ok2 and fresh:
            title = title2 or title
            thumb = thumb2 or thumb
            ok, reason = _try_shorts_candidates(fresh, out_path, urlopen)
            if ok:
                return (True, title, thumb, None)
    # Every direct download failed — try yt-dlp on the DIRECT
    # googlevideo URL (best candidate first).
    try:
        if download_media_link(cands[0]["url"], out_path):
            log("gfwdev shorts: yt-dlp on the direct URL worked")
            return (True, title, thumb, None)
    except Exception as e:
        log("gfwdev shorts: yt-dlp on the direct URL failed:", e)
    return (False, None, None, "video_download_failed")


def _shorts_fail_notice(reason):
    """A short Persian failure notice for a Shorts download, carrying
    the specific reason (Edit 40 — the old hardcoded 'یوتیوب جواب
    نداد' blamed YouTube for every failure, including a missing
    license and a blocked video download)."""
    if not reason:
        return "دانلود نشد"
    if reason == "no_key":
        return "دانلود نشد: لایسنس شورت ست نیست"
    if reason == "api_failed":
        return "دانلود نشد: سرویس شورت جواب نداد"
    if reason.startswith("api_error:"):
        msg = reason[len("api_error:"):].strip()
        # Edit 41 — the API message is mapped to a short code
        # (ported from the downloader bot); an unmapped message is
        # shown as-is, like before.
        mapped = {
            "bad_key": "کلید شورت نامعتبره",
            "unavailable": "ویدیو در دسترس نیست",
            "age": "ویدیو محدودیت سنی داره",
            "error": "سرویس شورت خطا داد",
        }
        if msg in mapped:
            return "دانلود نشد: " + mapped[msg]
        return "دانلود نشد: " + msg[:80] if msg else "دانلود نشد: سرویس شورت خطا داد"
    if reason == "no_mp4":
        return "دانلود نشد: ویدیویی پیدا نشد"
    if reason in ("video_download_failed", "empty_file", "size_mismatch",
                  "forbidden"):
        return "دانلود نشد: دانلود ویدیو کامل نشد"
    return "دانلود نشد"


# ---- Edit 38: dl/ dir (command 21 — تبدیل به لینک) ----
# Edit 39 — dl/ lives NEXT TO THE DB (on Railway /data/dl, on the
# persistent volume), NOT under the project root: /app is the image
# filesystem, so every redeploy/restart used to wipe dl/ and all
# issued links 404ed. router.php (php -S) resolves the same dir,
# so the links keep working. DL_DIR overrides it (tests point it
# at a temp dir).
def dl_dir_for():
    override = os.environ.get("DL_DIR", "") or ""
    if override:
        return os.path.abspath(override)
    return os.path.abspath(
        os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "dl")
    )


def unique_dl_path(dl_dir, filename):
    """A path in dl/ that does not collide: an existing name gets a
    short numeric suffix (name-2.mp4, name-3.mp4, ...)."""
    cand = os.path.join(dl_dir, filename)
    if not os.path.exists(cand):
        return cand
    stem, ext = os.path.splitext(filename)
    n = 2
    while True:
        cand = os.path.join(dl_dir, "%s-%d%s" % (stem, n, ext))
        if not os.path.exists(cand):
            return cand
        n += 1


def _dl_ledger(path=None):
    """Edit 52 — dl/ ownership ledger {filename: [ts, uid]} in the
    MAIN db state: retention is 6h for normal users, 24h for the
    main owner, and پاکسازی فضای ذخیره wipes only the tapper's
    files. Files with no entry (pre-Edit-52) get the 6h rule."""
    try:
        data = json.loads(
            get_state("dl_ledger", "", path or MAIN_DB_PATH) or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _dl_ledger_save(ledger, path=None):
    try:
        set_state("dl_ledger", json.dumps(ledger or {}),
                  path=path or MAIN_DB_PATH)
    except Exception as e:
        log("dl ledger write failed:", e)


def record_dl_file(filename, uid, path=None, now=None):
    ledger = _dl_ledger(path)
    ledger[os.path.basename(filename)] = [
        int(time.time() if now is None else now), int(uid)]
    _dl_ledger_save(ledger, path)


def storage_free_bytes(base_dir=None):
    """(free, total) bytes of the volume (statvfs via disk_usage)."""
    try:
        usage = shutil.disk_usage(_storage_base_dir(base_dir))
        return int(usage.free), int(usage.total)
    except OSError:
        return 0, 0


def wipe_user_storage(uid, base_dir=None, path=None):
    """Edit 52 — پاکسازی فضای ذخیره for ONE user: their dl/ files
    (ledgered) + their recent-cache files + recent rows. Returns
    (files, bytes). The main owner's tap wipes EVERYTHING stored
    (all dl/ + all caches) — decided + reported to Ali."""
    uid = int(uid)
    base = _storage_base_dir(base_dir)
    files = 0
    freed = 0
    if uid == OWNER_ID:
        for directory in [os.path.join(base, "dl")] + _cache_dirs(base):
            for _m, fpath, size in _dir_entries(directory):
                try:
                    os.remove(fpath)
                    files += 1
                    freed += size
                except OSError:
                    pass
        _dl_ledger_save({}, path)
        # Edit 52 fix — every cache file just went, so every
        # recent ROW pointing at one must go too: the main db
        # AND each subscriber db on the volume (their rows used
        # to survive and point at deleted files).
        db_paths = []
        if path:
            db_paths.append(path)
        main_db = os.path.join(base, os.path.basename(MAIN_DB_PATH))
        if main_db not in db_paths:
            db_paths.append(main_db)
        try:
            for name in sorted(os.listdir(base)):
                if name.startswith("selfbot_") and name.endswith(".db"):
                    cand = os.path.join(base, name)
                    if cand not in db_paths:
                        db_paths.append(cand)
        except OSError:
            pass
        for db_path in db_paths:
            try:
                with db(db_path) as c:
                    c.execute("DELETE FROM selfbot_recent")
            except Exception:
                pass
        return files, freed
    ledger = _dl_ledger()
    keep = {}
    for name, meta in ledger.items():
        if int((meta or [0, 0])[1] or 0) == uid:
            fpath = os.path.join(base, "dl", name)
            try:
                size = os.path.getsize(fpath)
                os.remove(fpath)
                files += 1
                freed += size
            except OSError:
                pass
        else:
            keep[name] = meta
    _dl_ledger_save(keep)
    db_path = path or DB_PATH
    for _m, fpath, size in _dir_entries(cache_dir_for(db_path)):
        try:
            os.remove(fpath)
            files += 1
            freed += size
        except OSError:
            pass
    try:
        with db(db_path) as c:
            c.execute("DELETE FROM selfbot_recent")
    except Exception:
        pass
    return files, freed


def prune_dl_dir(dl_dir=None, max_age=None, now=None,
                 max_bytes=None):
    """Delete dl/ files past their retention (Edit 52: 6 hours for
    normal users, 24 hours for the main owner — was 7 days; the
    volume is only 500 MB). An explicit max_age overrides the
    per-file rule (tests). Plus the TOTAL cap (oldest first).
    Returns {"files": n, "bytes": n}."""
    d = dl_dir or dl_dir_for()
    now = time.time() if now is None else float(now)
    cap = DL_MAX_BYTES if max_bytes is None else int(max_bytes)
    ledger = _dl_ledger() if max_age is None else {}
    stats = {"files": 0, "bytes": 0}
    entries = []
    for mtime, path, size in _dir_entries(d):
        if max_age is not None:
            limit = float(max_age)
        else:
            meta = ledger.get(os.path.basename(path)) or [0, 0]
            limit = (DL_RETENTION_OWNER_SECONDS
                     if int(meta[1] or 0) == OWNER_ID
                     else DL_RETENTION_SECONDS)
        if now - mtime > limit:
            try:
                os.remove(path)
                stats["files"] += 1
                stats["bytes"] += size
                continue
            except OSError:
                pass
        entries.append((mtime, path, size))
    total = sum(e[2] for e in entries)
    if total > cap:
        freed = _evict_oldest(entries, total - cap)
        stats["bytes"] += freed
        stats["files"] += sum(
            1 for _m, path, _s in entries if not os.path.exists(path))
    if max_age is None and ledger:
        live = {os.path.basename(p) for _m, p, _s in entries
                if os.path.exists(p)}
        pruned = {k: v for k, v in ledger.items() if k in live}
        if len(pruned) != len(ledger):
            _dl_ledger_save(pruned)
    return stats


def _pidfile_path(uid):
    """Edit 37 — one pidfile per subscriber process, next to the DB:
    <db-dir>/selfbot_<uid>.pid. The supervisor uses it to notice a
    child that is already running (e.g. after Ali's own process
    restarted — the child survives the restart, and without this
    the supervisor spawned a SECOND process for the same user with
    the same session, which made the self terribly slow).
    Edit 51 — the pidfile lives on the shared /data volume and
    SURVIVES deploys, so in a fresh container its pid can belong to
    a completely different process (the helper, another subscriber,
    anything). The old check only asked for "selfbot" anywhere in
    the cmdline — selfbot/helper.py and every other subscriber's
    selfbot/main.py both match — so the supervisor ADOPTED a
    stranger (pid 31) and never started @Ali112287888's self: no
    panel, no commands, dead from the start. Identity is now exact
    (see _process_is_subscriber) and the pidfile records the boot
    id + process start time, so a previous container's pidfile can
    never validate."""
    return os.path.join(
        os.path.dirname(os.path.abspath(MAIN_DB_PATH)),
        "selfbot_%d.pid" % int(uid),
    )


def _boot_id(proc_root="/proc"):
    try:
        with open(os.path.join(proc_root, "sys/kernel/random/boot_id")) as f:
            return f.read().strip()
    except OSError:
        return ""


def _proc_start_time(pid, proc_root="/proc"):
    """Field 22 of /proc/<pid>/stat (start time in clock ticks) —
    with the pid it uniquely identifies one process incarnation."""
    try:
        with open(os.path.join(proc_root, str(int(pid)), "stat"), "rb") as f:
            data = f.read().decode("utf-8", "replace")
        # comm (field 2) may contain spaces/parens; fields after the
        # final ')' start at field 3, so start_time is index 19.
        return data.rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


def _process_is_subscriber(pid, uid, proc_root="/proc"):
    """Edit 51 — True ONLY when pid is really uid's self process:
    alive, cmdline runs selfbot/main.py (not helper.py, not a test,
    not a shell), and its environment carries SELFBOT_OWNER_ID=uid
    (and DB_PATH = that user's db when present). Fail-closed: an
    unreadable /proc entry is NOT adoptable."""
    try:
        pid = int(pid)
        uid = int(uid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if proc_root == "/proc":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
    try:
        with open(os.path.join(proc_root, str(pid), "cmdline"), "rb") as f:
            args = [a.decode("utf-8", "replace")
                    for a in f.read().split(b"\0") if a]
        with open(os.path.join(proc_root, str(pid), "environ"), "rb") as f:
            env = {}
            for item in f.read().split(b"\0"):
                if b"=" in item:
                    k, v = item.split(b"=", 1)
                    env[k.decode("utf-8", "replace")] = \
                        v.decode("utf-8", "replace")
    except OSError:
        return False
    script_ok = False
    for arg in args:
        norm = arg.replace("\\", "/")
        if norm == os.path.abspath(__file__).replace("\\", "/") \
                or norm.endswith("/selfbot/main.py") \
                or norm == "selfbot/main.py":
            script_ok = True
        if norm.endswith("/selfbot/helper.py"):
            return False
    if not script_ok:
        return False
    if env.get("SELFBOT_OWNER_ID") != str(uid):
        return False
    db_path = env.get("DB_PATH", "")
    if db_path and os.path.abspath(db_path) != \
            os.path.abspath(user_db_path(uid)):
        return False
    return True


def _read_pid(uid, proc_root="/proc"):
    """The pid of uid's already-running self process, or None.
    A stale/foreign pidfile (dead pid, recycled pid, previous
    container's boot id, another account's process) is DISCARDED
    so the supervisor starts the child instead of adopting a
    stranger and leaving the account dead (Edit 51)."""
    path = _pidfile_path(uid)
    try:
        with open(path, "r") as f:
            raw = (f.read() or "").strip()
    except OSError:
        return None
    pid = 0
    boot_id = ""
    start_time = ""
    try:
        data = json.loads(raw)
        pid = int(data.get("pid") or 0)
        boot_id = str(data.get("boot_id") or "")
        start_time = str(data.get("start_time") or "")
        if int(data.get("uid") or uid) != int(uid):
            pid = 0
    except (ValueError, TypeError, AttributeError):
        try:
            pid = int(raw)  # pre-Edit-51 plain pidfile: identity
            # is still verified exactly below before any adoption.
        except ValueError:
            pid = 0
    valid = pid > 0 and _process_is_subscriber(pid, uid, proc_root)
    if valid and boot_id and boot_id != _boot_id(proc_root):
        valid = False
    if valid and start_time \
            and start_time != _proc_start_time(pid, proc_root):
        valid = False
    if not valid:
        log("supervisor: discarding stale pidfile for", uid,
            "(pid %s is not that account's self process)" % (pid or "?"))
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return pid


def _write_pidfile(uid):
    try:
        with open(_pidfile_path(uid), "w") as f:
            json.dump({
                "pid": os.getpid(),
                "uid": int(uid),
                "boot_id": _boot_id(),
                "start_time": _proc_start_time(os.getpid()),
            }, f)
    except OSError as e:
        log("pidfile write failed:", e)


def _remove_pidfile(uid, force=False):
    """Remove the pidfile ONLY when it still names this process —
    a duplicate/waiting process must not delete the live child's
    pidfile on its way out (Edit 51). The supervisor passes
    force=True after it has terminated that child itself."""
    path = _pidfile_path(uid)
    try:
        with open(path, "r") as f:
            raw = (f.read() or "").strip()
        try:
            pid = int(json.loads(raw).get("pid") or 0)
        except (ValueError, TypeError, AttributeError):
            pid = int(raw or 0)
    except (OSError, ValueError):
        return
    if pid != os.getpid() and not force:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _kill_pid(pid):
    """SIGTERM, then SIGKILL if it is still alive a moment later."""
    try:
        os.kill(pid, 15)
    except OSError:
        return
    for _ in range(10):
        time.sleep(0.2)
        try:
            os.kill(pid, 0)
        except OSError:
            return
    try:
        os.kill(pid, 9)
    except OSError:
        pass


class _AdoptedProc:
    """A child process the supervisor did not spawn itself (it
    outlived a restart) — tracked by pid so the supervisor can
    still poll it and terminate it, just like a Popen object.
    Edit 51 — poll() re-verifies the process IDENTITY every time:
    if the child died and its pid was recycled by a stranger, the
    supervisor must see 'exited' (and respawn), never keep
    'adopting' the stranger; terminate() likewise refuses to kill
    a process that is no longer that account's self."""

    def __init__(self, pid, uid=None):
        self.pid = int(pid)
        self.uid = int(uid) if uid is not None else None

    def poll(self):
        if self.uid is not None:
            return None if _process_is_subscriber(self.pid, self.uid) else 0
        try:
            os.kill(self.pid, 0)
        except OSError:
            return 0
        return None

    def terminate(self):
        if self.uid is not None \
                and not _process_is_subscriber(self.pid, self.uid):
            return
        _kill_pid(self.pid)


def db_integrity_ok(path=None):
    """Edit 61 — PRAGMA quick_check on one db file. True when
    healthy (or the file does not exist yet); False only on a
    real corruption report / unreadable header. Never raises."""
    p = path or DB_PATH
    if not os.path.exists(p):
        return True
    try:
        conn = sqlite3.connect(p, timeout=10)
        try:
            rows = conn.execute("PRAGMA quick_check").fetchall()
        finally:
            conn.close()
        return bool(rows) and all(
            str(r[0]).lower() == "ok" for r in rows)
    except Exception as e:
        log("db integrity check failed for", p, e)
        return False


# Tables whose contents must survive a corrupt-db salvage:
# session/settings/helper/panel — never the recent-media cache.
_SALVAGE_TABLES = (
    "self_accounts", "self_login", "selfbot_state",
    "self_helper", "helper_panel_state", "selfbot_enemies",
    "selfbot_managers",
)


def salvage_corrupt_db(path=None):
    """Edit 61 — disk-full aftermath: if a per-user db is
    corrupt, quarantine it (rename, never delete) and rebuild a
    fresh db carrying over every salvageable session/settings
    row, table by table, ignoring per-table failures. The
    recent-media cache is dropped (it is re-cacheable); the
    session and settings are preserved whenever readable.
    Returns True when a salvage happened. Healthy db: no-op."""
    p = path or DB_PATH
    if db_integrity_ok(p):
        return False
    log("db corrupt, salvaging session/settings from", p)
    salvaged = {}
    try:
        conn = sqlite3.connect(p, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            for table in _SALVAGE_TABLES:
                try:
                    cols = [r[1] for r in conn.execute(
                        "PRAGMA table_info(%s)" % table)]
                    if not cols:
                        continue
                    rows = [dict(r) for r in conn.execute(
                        "SELECT * FROM %s" % table)]
                    salvaged[table] = (cols, rows)
                except Exception as e:
                    log("salvage: table", table, "unreadable:", e)
        finally:
            conn.close()
    except Exception as e:
        log("salvage: corrupt db unreadable:", e)
    quarantine = "%s.corrupt-%d" % (p, int(time.time()))
    try:
        os.rename(p, quarantine)
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                os.rename(p + suffix, quarantine + suffix)
            except OSError:
                pass
    except OSError as e:
        log("salvage: quarantine rename failed:", e)
        return False
    log("salvage: corrupt db quarantined as", quarantine)
    try:
        ensure_selfbot_schema(p)
        with db(p) as c:
            for table, (cols, rows) in salvaged.items():
                have = [r[1] for r in c.execute(
                    "PRAGMA table_info(%s)" % table)]
                use = [col for col in cols if col in have]
                if not use or not rows:
                    continue
                sql = ("INSERT OR IGNORE INTO %s (%s) VALUES (%s)"
                       % (table, ",".join(use),
                          ",".join("?" * len(use))))
                for row in rows:
                    try:
                        c.execute(sql, [row.get(col)
                                        for col in use])
                    except Exception:
                        pass
        log("salvage: rebuilt", p, "tables:",
            {t: len(r) for t, (_c, r) in salvaged.items()})
    except Exception as e:
        log("salvage: rebuild failed:", e)
    return True


def ensure_selfbot_schema(path=None):
    """Create every table a self-bot process needs in its own db."""
    with db(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS self_accounts"
            "(user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT, "
            "activated_at INTEGER, session_string TEXT DEFAULT '')"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS self_login"
            "(id INTEGER PRIMARY KEY, phone TEXT DEFAULT '', "
            "phone_code_hash TEXT DEFAULT '', code TEXT DEFAULT '', "
            "password TEXT DEFAULT '', state TEXT DEFAULT 'idle', "
            "error TEXT DEFAULT '', updated_at INTEGER DEFAULT 0, "
            "api_id TEXT DEFAULT '', api_hash TEXT DEFAULT '', "
            "session_string TEXT DEFAULT '')"
        )
        # Edit 53 — ورود با سشن: the pasted session string waits
        # here (server-side only) until poll_login consumes and
        # clears it. Old DBs get the column by ALTER.
        try:
            c.execute("ALTER TABLE self_login ADD COLUMN "
                      "session_string TEXT DEFAULT ''")
        except Exception:
            pass
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_status"
            "(id INTEGER PRIMARY KEY, last_beat INTEGER)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_state"
            "(key TEXT PRIMARY KEY, value TEXT)"
        )
        ensure_recent_table(path)
        ensure_self_lists(path)
        ensure_helper_table(path)
        # Edit 42 — the helper panel state + actions (the DDL is
        # identical in functions.php ensureSelfbotSchema and
        # setup_database.php; they live in the SELF's own DB).
        _ensure_panel_tables(path)


def _is_tiktok_url(url):
    u = (url or "").lower()
    return "tiktok.com" in u or "vm.tiktok.com" in u


def _download_tiktok_via_tikwm(url, out_path):
    """TikTok fallback (Edit 34): datacenter IPs are blocked or
    throttled by TikTok, so yt-dlp often fails there. The free
    tikwm API fetches the video from its own servers and returns a
    direct tiktokcdn play URL — download that instead. Returns True
    when a non-empty file was produced."""
    try:
        api = "https://www.tikwm.com/api/?url=" + urllib.parse.quote(url, safe="")
        req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        play = ((data or {}).get("data") or {}).get("play") or ""
        if not play:
            return False
        req = urllib.request.Request(
            play,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
                "Referer": "https://www.tiktok.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as r, open(out_path, "wb") as f:
            shutil.copyfileobj(r, f)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception as e:
        log("tikwm download failed:", e)
        return False


def fetch_railway_trial():
    """Railway trial status (Edit 34, command 16 — مشخصات): POST
    the workspace query to Railway's GraphQL API with the
    RAILWAY_API_TOKEN env var. Ali creates the token himself in
    Railway (Account Settings -> Tokens) and adds it as a service
    variable; it is never sent to Muse. Returns the customer dict
    (creditBalance = the TOTAL trial credit $, currentUsage = used $,
    remainingUsageCreditBalance = the REMAINING $,
    trialDaysRemaining, isTrialing) or None when the token is
    missing or the call fails.

    Railway's API sits behind Cloudflare, and its edge (error
    1010) rejects plain urllib requests from datacenter IPs with
    HTTP 403 — the token is fine, the request never reaches the
    API. A browser User-Agent + a couple of retries get past it
    (the block is intermittent per request). The query path is
    two steps: `apiToken { workspaces { id name } }` lists the
    token's workspaces, then `workspace(workspaceId: ...)` reads
    the customer. `me { workspace }` and `me { workspaces }` are
    NOT valid paths for an account token (the API answers them
    with HTTP 400), and a bare `workspace` without an id returns
    null. GraphQL errors in a 200 payload are logged instead of
    being silently swallowed, and the body of an HTTP error is
    logged too, so a bad query is diagnosable from the logs."""
    token = os.environ.get("RAILWAY_API_TOKEN", "") or ""
    if not token:
        return None
    fields = (
        "customer { creditBalance currentUsage isTrialing "
        "trialDaysRemaining remainingUsageCreditBalance "
        "billingPeriod { start end } }"
    )
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
    }
    # Step 1 — list the token's workspaces.
    ws_ids = []
    for host in ("backboard.railway.com", "backboard.railway.app"):
        for attempt in range(3):
            try:
                body = json.dumps(
                    {"query": "query { apiToken { workspaces { id name } } }"}
                ).encode("utf-8")
                req = urllib.request.Request(
                    "https://%s/graphql/v2" % host,
                    data=body,
                    headers=headers,
                )
                with urllib.request.urlopen(req, timeout=15) as r:
                    payload = json.loads(r.read().decode("utf-8", "replace"))
                data = (payload or {}).get("data") or {}
                errs = (payload or {}).get("errors")
                if errs:
                    log("railway trial: GraphQL errors:", str(errs)[:300])
                for ws in ((data.get("apiToken") or {}).get("workspaces") or []):
                    wid = (ws or {}).get("id")
                    if wid:
                        ws_ids.append(wid)
                # Got an answer (even an empty list) — no retry.
                break
            except urllib.error.HTTPError as e:
                _log_http_error(host, e)
                if e.code != 403 or attempt >= 2:
                    break
                time.sleep(2)
            except Exception as e:
                log("railway trial fetch failed (%s):" % host, e)
                break
        if ws_ids:
            break
    if not ws_ids:
        return None
    # Step 2 — the trial/customer info lives on the workspace.
    for wid in ws_ids:
        for host in ("backboard.railway.com", "backboard.railway.app"):
            for attempt in range(3):
                try:
                    q = (
                        'query { workspace(workspaceId: "%s") { %s } }'
                        % (wid, fields)
                    )
                    body = json.dumps({"query": q}).encode("utf-8")
                    req = urllib.request.Request(
                        "https://%s/graphql/v2" % host,
                        data=body,
                        headers=headers,
                    )
                    with urllib.request.urlopen(req, timeout=15) as r:
                        payload = json.loads(r.read().decode("utf-8", "replace"))
                    data = (payload or {}).get("data") or {}
                    errs = (payload or {}).get("errors")
                    if errs:
                        log("railway trial: GraphQL errors:", str(errs)[:300])
                    cust = ((data.get("workspace") or {}).get("customer")) or None
                    if cust:
                        return cust
                    break
                except urllib.error.HTTPError as e:
                    _log_http_error(host, e)
                    if e.code != 403 or attempt >= 2:
                        break
                    time.sleep(2)
                except Exception as e:
                    log("railway trial fetch failed (%s):" % host, e)
                    break
    return None


def _log_http_error(host, e):
    """Log an HTTPError from the Railway API with its response
    body (truncated) — a 400 body names the exact GraphQL problem,
    which a bare status code never does."""
    try:
        body = e.read().decode("utf-8", "replace")[:300]
    except Exception:
        body = ""
    if body:
        log("railway trial fetch failed (%s): HTTP %s: %s" % (host, e.code, body))
    else:
        log("railway trial fetch failed (%s): HTTP %s" % (host, e.code))


def trial_remaining(trial):
    """Edit 37 — the REMAINING trial credit in $ (or None).
    `remainingUsageCreditBalance` IS the remaining amount; when the
    API does not send it, fall back to total - used. The old code
    showed `creditBalance` (the TOTAL credit) as the remaining,
    which was wrong whenever anything had been used."""
    if not trial:
        return None
    left = trial.get("remainingUsageCreditBalance")
    if left is not None:
        try:
            return float(left)
        except (TypeError, ValueError):
            return None
    total = trial.get("creditBalance")
    used = trial.get("currentUsage")
    if total is not None and used is not None:
        try:
            return float(total) - float(used)
        except (TypeError, ValueError):
            return None
    return None


def _trial_number(value):
    """A trial field as a float, or None (never raises — a
    non-numeric field from the API must not crash مشخصات)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def trial_has_numbers(trial):
    """True when a trial payload carries at least one usable
    number. An all-empty payload used to render the trial header
    with no lines under it — مشخصات looked «reset» (Edit 50)."""
    if not trial:
        return False
    return any(
        _trial_number(trial.get(k)) is not None
        for k in ("currentUsage", "remainingUsageCreditBalance",
                  "creditBalance", "trialDaysRemaining")
    )


def cache_railway_trial(trial, path=None):
    """Edit 50 — remember the last successful trial fetch in
    selfbot_state, so a later failed fetch (Railway's edge 403s
    intermittently) shows the last known numbers instead of an
    empty-looking block. Only the numbers are stored, never the
    token."""
    try:
        set_state("railway_trial_cache",
                  json.dumps({"trial": trial, "at": int(time.time())}),
                  path)
    except Exception as e:
        log("railway trial cache write failed:", e)


def cached_railway_trial(path=None):
    """(trial dict, fetched_at) from cache_railway_trial, or
    (None, 0) when there is no usable cache."""
    try:
        raw = get_state("railway_trial_cache", "", path)
        data = json.loads(raw) if raw else None
        trial = (data or {}).get("trial")
        at = int((data or {}).get("at") or 0)
        if trial_has_numbers(trial):
            return trial, at
    except Exception:
        pass
    return None, 0


# ---- Edit 50: تبدیل به لینک 500 MB usage ledger ----
# The 500 MB cap is enforced PER CONVERSION (VIDEO_LINK_MAX_BYTES);
# Ali asked مشخصات to show how much of the 500 MB remains as a bar
# + percentage, so successful conversions are ledgered per account
# (own db, selfbot_state) and an entry expires with its dl/ file
# (DL_RETENTION_SECONDS, 7 days) — the pool refills as links die.
def _video_link_ledger(path=None, now=None):
    """Live [timestamp, bytes] conversion entries (expired pruned)."""
    if now is None:
        now = int(time.time())
    try:
        raw = get_state("video_link_usage", "", path)
        rows = json.loads(raw) if raw else []
    except Exception:
        rows = []
    out = []
    for row in rows if isinstance(rows, list) else []:
        try:
            ts, nbytes = int(row[0]), int(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if nbytes > 0 and now - ts < DL_RETENTION_SECONDS:
            out.append([ts, nbytes])
    return out


def record_video_link_usage(nbytes, path=None, now=None):
    """Ledger one successful conversion's real file size."""
    if now is None:
        now = int(time.time())
    try:
        nbytes = int(nbytes)
    except (TypeError, ValueError):
        return
    if nbytes <= 0:
        return
    rows = _video_link_ledger(path, now)
    rows.append([int(now), nbytes])
    try:
        set_state("video_link_usage", json.dumps(rows), path)
    except Exception as e:
        log("video_link usage write failed:", e)


def video_link_remaining(path=None, now=None):
    """(remaining_bytes, percent_remaining) of the 500 MB pool:
    the cap minus the live ledger, clamped to [0, cap] / [0, 100]."""
    used = sum(n for _ts, n in _video_link_ledger(path, now))
    remaining = max(0, VIDEO_LINK_MAX_BYTES - used)
    pct = int(round(remaining * 100.0 / VIDEO_LINK_MAX_BYTES))
    return remaining, max(0, min(100, pct))


def video_link_bar(pct):
    """The حذف progress-bar style: 10 cells, filled = pct // 10."""
    pct = max(0, min(100, int(pct)))
    filled = pct // 10
    return "█" * filled + "░" * (10 - filled)


# Edit 56 — currency flicker root cause: the tgju feed itself
# moves every few seconds (tether row ts updates per second,
# live-verified 2026-12-16), and THREE paths kept re-fetching it
# live and overwriting the shared cache: نرخ ارز text (live=True
# on every tap, Edit 54), the panel background refresh (live
# fetch after EVERY summon), and any stale-cache panel render.
# So consecutive پنل summons seconds apart showed different
# prices, and a text tap changed the next panel. Fix: ONE
# snapshot, single source (tgju), refreshed at most once per
# CURRENCY_SNAPSHOT_TTL; every render inside the window — panel
# cards, نرخ ارز text, mini app — shows the identical last
# price. Refresh is lock-guarded with a double-checked re-read
# so concurrent summons cannot race two snapshots into the
# cache, and the cache write is change-only for the DATA (an
# unchanged feed only touches the timestamp, values identical).
CURRENCY_SNAPSHOT_TTL = 600
_currency_lock = threading.Lock()


def _currency_cache_read():
    try:
        cached = json.loads(get_state("currency_cache", "") or "{}")
        if cached.get("data"):
            return cached["data"], int(cached.get("ts") or 0)
    except Exception:
        pass
    return {}, 0


def currency_snapshot(now=None):
    """(data, ts, fresh): the current stable snapshot WITHOUT
    fetching — the photo panel renders exactly this."""
    now = int(time.time()) if now is None else int(now)
    data, ts = _currency_cache_read()
    return data, ts, bool(data and now - ts < CURRENCY_SNAPSHOT_TTL)


def fetch_currency_data(now=None, urlopen=None, live=False,
                        timeout=6):
    """Structured currency prices (تومان) from tgju's public
    ajax feed: {key: {'price','change','dir'}}.

    Edit 56 — stable snapshot semantics for EVERY caller (the
    `live` argument is kept for call-site compatibility and no
    longer forces a fetch): inside the TTL window the cached
    snapshot is returned as-is, so the price cannot flicker
    between renders; past it, one locked fetch replaces the
    snapshot. {} on failure with no cache — never invented."""
    data, _ts, _stale = fetch_currency_data_meta(
        now=now, urlopen=urlopen, live=live, timeout=timeout)
    return data


def fetch_currency_data_meta(now=None, urlopen=None, live=False,
                             timeout=6):
    """(data, snapshot_ts, stale): stale=True only when the
    snapshot is past its TTL and the refresh fetch failed (the
    last price is still shown, with its honest timestamp)."""
    now = int(time.time()) if now is None else int(now)
    cached, cached_ts = _currency_cache_read()
    if cached and now - cached_ts < CURRENCY_SNAPSHOT_TTL:
        return cached, cached_ts, False
    with _currency_lock:
        # Double-check under the lock: another thread may have
        # refreshed while we waited — its snapshot wins, no
        # second fetch, no alternating values.
        cached, cached_ts = _currency_cache_read()
        if cached and now - cached_ts < CURRENCY_SNAPSHOT_TTL:
            return cached, cached_ts, False
        opener = urlopen or urllib.request.urlopen
        try:
            req = urllib.request.Request(
                "https://call1.tgju.org/ajax.json",
                headers={"User-Agent": "Mozilla/5.0"})
            with opener(req, timeout=timeout) as resp:
                payload = json.loads(
                    resp.read().decode("utf-8", "replace"))
            parsed = parse_currency_feed(
                payload.get("current") or {})
            if not parsed:
                raise ValueError("no prices in feed")
            # Change-only data write: identical prices keep the
            # exact same data dict (only ts moves), so composed-
            # photo cache keys and renders stay byte-stable.
            data = cached if parsed == cached else parsed
            set_state("currency_cache",
                      json.dumps({"ts": now, "data": data},
                                 ensure_ascii=False))
            return data, now, False
        except Exception as e:
            log("currency fetch failed:", e)
            if cached:
                return cached, cached_ts, True
            return {}, 0, True


def fetch_currency_text(now=None, urlopen=None):
    """نرخ ارز: دلار/یورو/تتر/طلای ۱۸/سکه in تومان from the ONE
    stable snapshot (Edit 56 — same numbers the photo panel
    shows, refreshed at most every 10 minutes; the timestamp
    line is the snapshot time, never a fake 'now'). With no
    snapshot at all it says so instead of inventing."""
    now = int(time.time()) if now is None else int(now)
    data, fetched_ts, stale = fetch_currency_data_meta(
        now=now, urlopen=urlopen, live=True)
    rows = [
        ("💵 دلار", "usd"),
        ("💶 یورو", "eur"),
        ("💲 تتر", "usdt"),
        ("🥇 طلای ۱۸ عیار (گرم)", "gold"),
        ("🪙 سکه امامی", "coin"),
    ]
    lines = ["<b>💱 نرخ ارز:</b>", ""]
    for label, key in rows:
        row = data.get(key) or {}
        if row.get("price"):
            lines.append("%s: <b>%s</b> تومان"
                         % (label, format_toman(row["price"])))
    if len(lines) == 2:
        return ("<b>💱 نرخ ارز:</b>\n\n"
                "الان نتونستم نرخ‌ها رو بگیرم — چند دقیقه دیگه دوباره تلاش کن.")
    lines.append("")
    if stale and fetched_ts:
        lines.append("⚠️ نرخ جدید نیومد — آخرین نرخ ذخیره‌شده:")
    if fetched_ts:
        lines.append("🕐 " + tehran_stamp(fetched_ts))
    return "\n".join(lines)


def _duration_fa(seconds):
    """Seconds as a Persian duration with the day equivalent
    (Edit 54: 86400 -> '1 روز (24 ساعت)')."""
    return format_duration_fa(seconds)


def _message_links(msg):
    """Every URL in a message: text + url/text_link entities +
    inline button URLs."""
    urls = []
    text = getattr(msg, "text", None) or ""
    urls.extend(re.findall(r"https?://[^\s]+|t\.me/[^\s]+", text))
    for ent in getattr(msg, "entities", None) or []:
        url = getattr(ent, "url", None)
        if url:
            urls.append(url)
    markup = getattr(msg, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        for btn in getattr(row, "buttons", None) or []:
            url = getattr(btn, "url", None)
            if url:
                urls.append(url)
    return urls


def _parse_bot_link(link):
    """t.me/<bot>?start=<param> -> (bot_username, start_param).
    ('', '') when it is not a bot link."""
    m = re.search(r"(?:t\.me|telegram\.me)/([A-Za-z0-9_]{3,})"
                  r"(?:\?start=([A-Za-z0-9_\-]+))?", link or "")
    if not m:
        return "", ""
    name = m.group(1)
    if not name.lower().endswith("bot"):
        return "", ""
    return name, m.group(2) or ""


def _extract_bot_link(msg):
    for url in _message_links(msg):
        if _parse_bot_link(url)[0]:
            return url
    return ""


def _extract_channel_links(msg):
    """Channel usernames/invites a forced-join bot demands:
    t.me/<chan> links (not the bot itself), @mentions in text,
    and join buttons."""
    channels = []
    bot = _parse_bot_link(_extract_bot_link(msg))[0].lower()
    for url in _message_links(msg):
        m = re.search(r"(?:t\.me|telegram\.me)/(\+?[A-Za-z0-9_\-]{3,})",
                      url)
        if not m:
            continue
        name = m.group(1)
        if name.lower() == bot or name.lower().endswith("bot"):
            continue
        if name.lower() in ("proxy", "socks", "addstickers",
                            "addtheme", "share", "iv", "joinchat",
                            "setlanguage", "bg", "boost"):
            continue
        if name not in channels:
            channels.append(name)
    text = getattr(msg, "text", None) or ""
    for name in re.findall(r"@([A-Za-z0-9_]{4,})", text):
        if name.lower() != bot and not name.lower().endswith("bot") \
                and name not in channels:
            channels.append(name)
    return channels


def _find_button(msg, labels):
    """The inline button text matching one of labels (substring)."""
    markup = getattr(msg, "reply_markup", None)
    for row in getattr(markup, "rows", None) or []:
        for btn in getattr(row, "buttons", None) or []:
            text = getattr(btn, "text", "") or ""
            if any(label in text for label in labels):
                return text
    return None


def _log_url(url):
    """A log-safe short form of a download URL. For a googlevideo
    (signed videoplayback) URL only the host + itag are logged —
    the full signed URL never goes into the logs. Other links are
    logged whole (they are public links)."""
    try:
        p = urllib.parse.urlparse(url or "")
        host = p.netloc or ""
        if "googlevideo" in host:
            q = urllib.parse.parse_qs(p.query or "")
            itag = (q.get("itag") or [None])[0]
            return host + (" (itag %s)" % itag if itag else "")
        return url or ""
    except Exception:
        return (url or "")[:80]


def download_media_link(url, out_path):
    """Download an Instagram/TikTok/YouTube video with yt-dlp.
    For TikTok, when yt-dlp fails (datacenter IP blocked/
    throttled), fall back to the tikwm API. Returns True when a
    non-empty file was produced.

    Edit 54 AUDIO FIX: the old selector could pick a video-only
    DASH stream and the file played SILENT. YouTube now uses
    bv[height<=720][vcodec^=avc]+ba[acodec^=mp4a]/bv+ba/b
    (Shorts: width<=720), merge_output_format mp4 (ffmpeg in
    the Dockerfile), and the result is ffprobe-checked for an
    audio stream; a silent result retries with the progressive
    format, and a still-silent file is rejected. Direct
    googlevideo/other URLs keep the generic selector but get
    the same audio assertion for YouTube-origin files."""
    low = str(url or "").lower()
    is_yt = ("youtube.com" in low or "youtu.be" in low
             or "googlevideo.com" in low)
    if is_shorts_url(url):
        selectors = [
            "bv[width<=720][vcodec^=avc]+ba[acodec^=mp4a]/"
            "bv[width<=720]+ba/b[width<=720]/b",
            "b[width<=720]/b",
        ]
    elif is_yt:
        selectors = [
            "bv[height<=720][vcodec^=avc]+ba[acodec^=mp4a]/"
            "bv[height<=720]+ba/b[height<=720]/b",
            "b[height<=720]/b",
        ]
    else:
        selectors = ["bv*[height<=720]+ba/b[height<=720]/b"]
    for selector in selectors:
        try:
            argv = [
                "yt-dlp", "-f", selector,
                "--no-playlist", "--merge-output-format", "mp4",
                "--remux-video", "mp4",
            ]
            if _HAS_CURL_CFFI:
                argv += ["--impersonate", "chrome"]
            argv += ["-o", out_path, "--", url]
            r = subprocess.run(
                argv, capture_output=True, text=True, timeout=90)
            if r.returncode == 0:
                if not (os.path.exists(out_path)
                        and os.path.getsize(out_path) > 0):
                    for cand in (out_path + ".webm",
                                 out_path + ".mkv",
                                 out_path + ".mov"):
                        if cand != out_path \
                                and os.path.exists(cand) \
                                and os.path.getsize(cand) > 0:
                            try:
                                os.replace(cand, out_path)
                            except OSError as e:
                                log("yt-dlp rename failed:", e)
                            break
                if os.path.exists(out_path) \
                        and os.path.getsize(out_path) > 0:
                    if is_yt and ffprobe_has_audio(
                            out_path) is False:
                        log("yt-dlp: silent (video-only) file "
                            "from %s — retrying progressive"
                            % _log_url(url))
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                        continue
                    return True
            log("yt-dlp download failed for %s: %s"
                % (_log_url(url), (r.stderr or "")[:500]))
        except Exception as e:
            log("yt-dlp download failed:", e)
    if _is_tiktok_url(url):
        return _download_tiktok_via_tikwm(url, out_path)
    return False


# Edit 56 — گوگل درایو removed entirely (coordinator decision:
# OAuth cannot complete cleanly inside the Telegram webview).
# تبدیل به لینک is local-link only again; no Drive option is
# visible anywhere self-side. The legacy gdrive_tokens table
# is still wiped by reset_all_user_data if it exists.


# ---- Edit 54: YouTube audio (the silent-video fix) ----
# Root cause: the gfwdev/yt-dlp pick could be a video-only DASH
# stream (no audio track) — the file played silent. Now every
# candidate's codecs are validated; a separate audio stream is
# downloaded and muxed with ffmpeg (-c copy); a video-only
# candidate with no audio available is REJECTED, and the final
# file is ffprobe-checked for an audio stream before sending.
def _codec_has_audio(entry):
    """True/False/None(unknown) from a gfwdev entry's codec
    fields (acodec / audioCodec / codecs / format strings)."""
    if not isinstance(entry, dict):
        return None
    for key in ("acodec", "audio_codec", "audioCodec"):
        val = str(entry.get(key) or "").strip().lower()
        if val:
            return val not in ("none", "no", "false")
    codecs = str(entry.get("codecs") or "").lower()
    if codecs:
        return any(a in codecs for a in
                   ("mp4a", "aac", "opus", "vorbis", "mp3"))
    fmt = str(entry.get("format") or "").lower()
    if "video only" in fmt or "video-only" in fmt:
        return False
    if "audio" in fmt and "video" not in fmt:
        return True
    return None


def _codec_has_video(entry):
    if not isinstance(entry, dict):
        return None
    for key in ("vcodec", "video_codec", "videoCodec"):
        val = str(entry.get(key) or "").strip().lower()
        if val:
            return val not in ("none", "no", "false")
    codecs = str(entry.get("codecs") or "").lower()
    if codecs:
        return any(v in codecs for v in
                   ("avc", "h264", "vp9", "vp09", "av01", "mp4v"))
    return None


def _gfwdev_audio_candidates(payload_data):
    """Separate audio entries from a gfwdev payload
    (downloads.audio), best (largest) first."""
    downloads = (payload_data or {}).get("downloads") or {}
    audios = []
    for entry in downloads.get("audio") or []:
        if isinstance(entry, dict) and entry.get("url"):
            try:
                size = int(entry.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            audios.append((size, entry))
    audios.sort(key=lambda t: t[0], reverse=True)
    return [e for _s, e in audios]


def ffprobe_has_audio(path, runner=None):
    """True when the file has an audio stream, False when it
    definitely has none, None when ffprobe is unavailable /
    inconclusive (caller then trusts the codec validation)."""
    run = runner or subprocess.run
    try:
        res = run(
            ["ffprobe", "-v", "error", "-select_streams", "a",
             "-show_entries", "stream=codec_type",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    if getattr(res, "returncode", 1) != 0:
        return None
    return "audio" in (getattr(res, "stdout", "") or "")


def mux_audio_video(video_path, audio_path, out_path,
                    runner=None):
    """ffmpeg -c copy mux (H264+AAC fast path; re-encode audio
    to AAC only if copy fails). True on a non-empty output."""
    run = runner or subprocess.run
    for audio_args in (["-c:a", "copy"],
                       ["-c:a", "aac", "-b:a", "160k"]):
        try:
            res = run(
                ["ffmpeg", "-y", "-i", video_path,
                 "-i", audio_path, "-c:v", "copy"] + audio_args
                + ["-movflags", "+faststart", "-shortest",
                   out_path],
                capture_output=True, timeout=300)
        except Exception as e:
            log("ffmpeg mux failed:", e.__class__.__name__)
            return False
        if getattr(res, "returncode", 1) == 0 \
                and os.path.exists(out_path) \
                and os.path.getsize(out_path) > 0:
            return True
    return False


def ensure_audio_track(out_path, audio_candidates=None,
                       urlopen=None):
    """Post-download audio guarantee (Edit 54): if the file
    already has audio -> True. If it is video-only and a
    separate audio candidate exists -> download + mux -> True.
    Video-only with nothing to mux -> False (reject the
    quality; never send a silent video). Unknown (no ffprobe)
    -> True only when no candidate says video-only... the
    caller validates codecs before download; here unknown
    passes so a missing ffprobe cannot break downloads."""
    has = ffprobe_has_audio(out_path)
    if has is True:
        return True
    if has is None:
        return True
    for cand in (audio_candidates or [])[:2]:
        audio_path = out_path + ".audio"
        try:
            ok, _reason = _download_video_file(
                cand["url"], audio_path, urlopen=urlopen)
            if not ok:
                continue
            muxed = out_path + ".muxed.mp4"
            if mux_audio_video(out_path, audio_path, muxed) \
                    and ffprobe_has_audio(muxed) is not False:
                os.replace(muxed, out_path)
                return True
            try:
                os.remove(muxed)
            except OSError:
                pass
        except Exception as e:
            log("audio mux attempt failed:", e)
        finally:
            try:
                os.remove(audio_path)
            except OSError:
                pass
    log("youtube: video-only file with no usable audio — "
        "rejecting the quality instead of sending silence")
    return False


# ---- Edit 54: presence privacy rules (preserve exceptions) ----
# setPrivacy REPLACES the whole rule list — Edit 53's آفلاین
# wiped Ali's allow-list. The helpers below classify the
# CURRENT rules into base + exceptions and rebuild a list that
# keeps every exception; an exception whose access_hash cannot
# be resolved aborts the toggle instead of dropping it.
_PRESENCE_BASE_KINDS = {
    "PrivacyValueAllowAll": "allow_all",
    "PrivacyValueDisallowAll": "disallow_all",
    "PrivacyValueAllowContacts": "allow_contacts",
    "PrivacyValueDisallowContacts": "disallow_contacts",
    "PrivacyValueAllowPremium": "allow_premium",
    "PrivacyValueAllowBots": "allow_bots",
    "PrivacyValueDisallowBots": "disallow_bots",
    "PrivacyValueAllowCloseFriends": "allow_close_friends",
}
_PRESENCE_EXCEPTION_KINDS = {
    "PrivacyValueAllowUsers": "allow_users",
    "PrivacyValueDisallowUsers": "disallow_users",
    "PrivacyValueAllowChatParticipants": "allow_chats",
    "PrivacyValueDisallowChatParticipants": "disallow_chats",
}


def classify_privacy_rules(rules, users=(), chats=()):
    """(base_kind, exceptions, unresolved) from a getPrivacy
    result. exceptions: [{'kind','users':[(id,hash)],
    'chats':[(id,hash)]}]; unresolved=True when an exception
    id has no access_hash in the users/chats vectors (the
    caller must abort rather than drop that exception)."""
    user_hash = {}
    for u in users or []:
        try:
            user_hash[int(u.id)] = int(
                getattr(u, "access_hash", 0) or 0)
        except Exception:
            continue
    chat_hash = {}
    for c in chats or []:
        try:
            chat_hash[int(c.id)] = int(
                getattr(c, "access_hash", 0) or 0)
        except Exception:
            continue
    base = ""
    exceptions = []
    unresolved = False
    for rule in rules or []:
        kind_name = type(rule).__name__
        if kind_name in _PRESENCE_BASE_KINDS:
            if not base:
                base = _PRESENCE_BASE_KINDS[kind_name]
            continue
        kind = _PRESENCE_EXCEPTION_KINDS.get(kind_name)
        if kind is None:
            # Unknown rule kind: never silently drop it.
            unresolved = True
            continue
        entry = {"kind": kind, "users": [], "chats": []}
        for uid in getattr(rule, "users", None) or []:
            uid = int(getattr(uid, "user_id", uid) or 0)
            ah = user_hash.get(uid, 0)
            if not ah:
                unresolved = True
            entry["users"].append([uid, ah])
        for cid in getattr(rule, "chats", None) or []:
            cid = int(getattr(cid, "channel_id", cid) or 0)
            ah = chat_hash.get(cid, 0)
            if not ah:
                unresolved = True
            entry["chats"].append([cid, ah])
        if entry["users"] or entry["chats"]:
            exceptions.append(entry)
    return base, exceptions, unresolved


def _presence_base_rule(base_kind):
    return {
        "allow_all": InputPrivacyValueAllowAll,
        "disallow_all": InputPrivacyValueDisallowAll,
        "allow_contacts": InputPrivacyValueAllowContacts,
        "disallow_contacts": InputPrivacyValueDisallowContacts,
        "allow_premium": InputPrivacyValueAllowPremium,
    }.get(base_kind, InputPrivacyValueAllowContacts)()


def _presence_exception_rules(exceptions, only_prefix=None):
    rules = []
    for entry in exceptions or []:
        kind = entry.get("kind") or ""
        if only_prefix and not kind.startswith(only_prefix):
            continue
        users = [InputUser(user_id=int(u[0]),
                           access_hash=int(u[1]))
                 for u in entry.get("users") or []
                 if int(u[0] or 0) and int(u[1] or 0)]
        chats = [InputChannel(channel_id=int(c[0]),
                              access_hash=int(c[1]))
                 for c in entry.get("chats") or []
                 if int(c[0] or 0) and int(c[1] or 0)]
        if kind == "allow_users" and users:
            rules.append(InputPrivacyValueAllowUsers(users=users))
        elif kind == "disallow_users" and users:
            rules.append(
                InputPrivacyValueDisallowUsers(users=users))
        elif kind == "allow_chats" and chats:
            rules.append(InputPrivacyValueAllowChatParticipants(
                chats=chats))
        elif kind == "disallow_chats" and chats:
            rules.append(
                InputPrivacyValueDisallowChatParticipants(
                    chats=chats))
    return rules


def merge_presence_exceptions(*lists):
    """Union of exception lists (by kind, ids deduped; a known
    access_hash wins over 0). Used to heal Edit 53's wiped
    allow-list from its backup on first Edit 54 apply."""
    by_kind = {}
    for lst in lists:
        for entry in lst or []:
            kind = entry.get("kind") or ""
            cur = by_kind.setdefault(
                kind, {"kind": kind, "users": [], "chats": []})
            for field in ("users", "chats"):
                seen = {int(x[0]): x for x in cur[field]}
                for item in entry.get(field) or []:
                    iid, ah = int(item[0] or 0), int(item[1] or 0)
                    if not iid:
                        continue
                    if iid not in seen or (
                            ah and not int(seen[iid][1] or 0)):
                        seen[iid] = [iid, ah]
                cur[field] = [seen[k] for k in sorted(seen)]
    return [e for e in by_kind.values()
            if e["users"] or e["chats"]]


def build_presence_rules(mode, base_kind, exceptions):
    """The SetPrivacy rule list for a presence mode:
    online  = [AllowAll] + preserved DISALLOW exceptions
    offline = [DisallowAll] + preserved ALLOW exceptions
    restore = [original base] + ALL current exceptions."""
    if mode == "online":
        return [InputPrivacyValueAllowAll()] + \
            _presence_exception_rules(exceptions, "disallow")
    if mode == "offline":
        return [InputPrivacyValueDisallowAll()] + \
            _presence_exception_rules(exceptions, "allow")
    return [_presence_base_rule(base_kind)] + \
        _presence_exception_rules(exceptions)


def classify_chat_kind(event):
    """'pv' | 'group' | 'channel' | '' for an incoming event.
    Edit 54 root cause of broken ریسنت گروه: Telethon reports
    is_channel=True for SUPERGROUPS too, and the old code
    checked is_channel BEFORE is_group, so every supergroup
    message was filed as 'channel' (gated by the channel
    toggle). The entity decides: Channel+megagroup = group,
    Channel+broadcast = channel, Chat = basic group."""
    if getattr(event, "is_private", False):
        return "pv"
    chat = getattr(event, "chat", None)
    if chat is not None:
        kind = type(chat).__name__
        if kind == "Channel":
            return "group" if getattr(chat, "megagroup", False) \
                else "channel"
        if kind == "Chat":
            return "group"
        if kind == "User":
            return "pv"
    # No entity (fakes / peer-less): is_group distinguishes a
    # supergroup (group+channel both True) from a broadcast
    # channel (channel only) — group MUST be checked first.
    if getattr(event, "is_group", False):
        return "group"
    if getattr(event, "is_channel", False):
        return "channel"
    return ""


def _main_rights102():
    # Edit 102: built on first install, not at import (would
    # force telethon into the helper process).
    return ChatAdminRights(
    change_info=True,
    post_messages=True,
    edit_messages=True,
    delete_messages=True,
    ban_users=True,
    invite_users=True,
    pin_messages=True,
    add_admins=True,
    anonymous=False,
    manage_call=True,
    other=True,
    )


def _relay_rights102():
    # Relay attackers: admin, but only the message right.
    return ChatAdminRights(post_messages=True)

SEP = "--------------------"
# Edit 29 — Ali's own panel format: only the part after '=' is
# copyable (inline <code>, one tap copies it); everything else is
# bold. پنل and راهنما both show this same list; every command
# added here must also be added to the mini app's commands box.
# Edit 38 — 21 commands (ست هلپر is 20, تبدیل به لینک is
# 21). SEP is exactly 20 dashes, every command line ends with \n
# so the separator sits on its own line under the previous command
# (the old 17-19 lines had no trailing \n, so the next SEP glued
# to the command text). Edit 41 — the list does NOT close with a
# trailing SEP after the last command: the last line must be the
# last command itself, never a separator line.
COMMANDS_TEXT = (
    "<b>دستورات سلف اتکر:</b>\n\n"
    + SEP + "\n<b>دستور اول =</b> <code>پنل</code>\n"
    + SEP + "\n<b>دستور دوم =</b> <code>راهنما</code>\n"
    + SEP + "\n<b>دستور سوم =</b> <code>پینگ</code>\n"
    + SEP + "\n<b>دستور چهارم =</b> <code>نصب اتکرها</code> <b>[N]</b>\n"
    + SEP + "\n<b>دستور پنجم =</b> <code>ساعت روشن</code> <b>/</b> <code>ساعت خاموش</code>\n"
    + "<b>بخش دوم =</b> <code>فونت ساعت روشن</code> <b>/</b> <code>فونت ساعت خاموش</code>\n"
    + SEP + "\n<b>دستور ششم =</b> <code>ساعت بیو روشن</code> <b>/</b> <code>ساعت بیو خاموش</code>\n"
    + "<b>بخش دوم =</b> <code>فونت ساعت بیو روشن</code> <b>/</b> <code>فونت ساعت بیو خاموش</code>\n"
    + SEP + "\n<b>دستور هفتم =</b> <code>ریسنت روشن</code> <b>/</b> <code>ریسنت خاموش</code>\n"
    + SEP + "\n<b>دستور هشتم =</b> <code>دانلود</code> <b>[لینک]</b>\n"
    + SEP + "\n<b>دستور نهم =</b> <code>اسپم</code> <b>[سرعتی] [N] [متن]</b>\n"
    + SEP + "\n<b>دستور دهم =</b> <code>تنظیم دشمن</code> <b>/</b> <code>حذف دشمن</code>\n"
    + "<b>بخش دوم =</b> <code>لیست دشمنان</code> <b>/</b> <code>پاکسازی دشمنان</code>\n"
    + SEP + "\n<b>دستور یازدهم =</b> <code>آپدیت</code> <b>[@یوزرنیم]</b>\n"
    + SEP + "\n<b>دستور دوازدهم =</b> <code>ساخت استیکر</code>\n"
    + SEP + "\n<b>دستور سیزدهم =</b> <code>تبدیل به گیف</code>\n"
    + SEP + "\n<b>دستور چهاردهم =</b> <code>تنظیم مدیر</code> <b>/</b> <code>حذف مدیر</code>\n"
    + "<b>بخش دوم =</b> <code>لیست مدیران</code> <b>/</b> <code>پاکسازی مدیران</code>\n"
    + SEP + "\n<b>دستور پانزدهم =</b> <code>دانلودر روشن</code> <b>/</b> <code>دانلودر خاموش</code>\n"
    + SEP + "\n<b>دستور شانزدهم =</b> <code>مشخصات</code>\n"
    + SEP + "\n<b>دستور هفدهم =</b> <code>آیدی</code>\n"
    + SEP + "\n<b>دستور هجدهم =</b> <code>تبدیل به ویدیو مسیج</code>\n"
    + SEP + "\n<b>دستور نوزدهم =</b> <code>سیو</code> <b>[آیدی]</b>\n"
    + SEP + "\n<b>دستور بیستم =</b> <code>ست هلپر</code> <b>[توکن]</b> <b>/</b> <code>ست هلپر حذف</code>\n"
    + SEP + "\n<b>دستور بیست و یکم =</b> <code>تبدیل به لینک</code>\n"
    + SEP + "\n<b>متفرقه =</b> <code>نرخ ارز</code> <b>/</b> <code>پروکسی</code> <b>/</b> <code>دوز</code>\n"
    + "<b>شناسایی جوین اجباری =</b> <code>شناسایی جوین اجباری</code>\n"
    + "<b>ریسنت گروه/چنل =</b> <code>ریسنت گروه روشن</code> <b>/</b> <code>ریسنت چنل روشن</code>\n"
    + "<b>روش اسپم =</b> <code>اسپم با اکانت</code> <b>/</b> <code>اسپم با هلپر</code>\n"
    + "<b>دیلیت اکانت =</b> <code>دیلیت اکانت</code>"
)

# Edit 41 — the Edit 40 self-sent panel is GONE. Its buttons
# never rendered: a user account cannot send inline buttons —
# Telegram only renders them on BOT messages (Telethon docs:
# 'You must sign in as a bot in order to add inline buttons').
# The mocks passed because the FakeClient records whatever it
# is given; the real client drops the markup. The panel now
# comes from the HELPER BOT, summoned into the chat where پنل
# was typed (summon_helper_panel: inline_query + click — see
# dispatch_command). No helper (or a failed summon) falls back
# to the copyable text panel (COMMANDS_TEXT). The helper bot's
# own panel (selfbot/helper.py, Edit 45) holds the command menu
# as text with a single راهنما button.


# Edit 30 — راهنما is NOT a copy of پنل: it explains every command.
# Edit 38 — renumbered 1-21 to match the panel exactly (ساعت بیو
# is 6, ست هلپر is 20, تبدیل به لینک is 21 in both),
# دانلودر mentions YouTube Shorts, سیو documents the [آیدی] form,
# ریسنت mentions the 500 MB arrival cap.
# Edit 39 — راهنما is 4,310 rendered chars, over Telegram's 4,096
# limit: a single _reply used to raise MessageTooLongError and die
# silently (no try/except anywhere on that path). The guide is now
# TWO sends: GUIDE_TEXT_1 (§1–10) then GUIDE_TEXT_2 (§11–21), each
# under 4,096 rendered chars. GUIDE_TEXT stays the full text (for
# tests and the welcome message — the welcome uses COMMANDS_TEXT).
# Edit 43 — every command's explanation is ONE line now (Ali
# 2026-12-11: «جلوشون در حد یک خط توضیحات باشه»); the long
# paragraphs are gone. Titles + <code> command lines are
# byte-identical to Edit 42; only the text after " — " changed.
# Still TWO sends (§1–10, §11–21), 1,439 + 1,327 rendered chars.
GUIDE_TEXT_1 = (
    "<b>راهنمای سلف اتکر:</b>\n\n"
    "<b>۱. پنل</b>\n"
    "<code>پنل</code> — لیست دستورات رو نشون می‌ده (همین پنل).\n\n"
    "<b>۲. راهنما</b>\n"
    "<code>راهنما</code> — همین توضیحات رو نشون می‌ده.\n\n"
    "<b>۳. پینگ</b>\n"
    "<code>پینگ</code> — پینگ سلف رو به میلی‌ثانیه نشون می‌ده.\n\n"
    "<b>۴. نصب اتکرها</b>\n"
    "<code>نصب اتکرها [N]</code> — اتکرها رو توی همین گروه ادمین می‌کنه (اصلی فول دسترسی، بقیه فقط پیام)؛ با عدد فقط همون تعداد، بدون عدد همه.\n\n"
    "<b>۵. ساعت</b>\n"
    "<code>ساعت روشن</code> / <code>ساعت خاموش</code> — ساعت تهران رو کنار اسمت می‌ذاره و سر هر دقیقه آپدیت می‌کنه.\n"
    "<b>بخش دوم — فونت ساعت:</b> <code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code> — عددهای ساعت رو هر دقیقه با یه فونت جدید نشون می‌ده (۱۰ تا فونت).\n\n"
    "<b>۶. ساعت بیو</b>\n"
    "<code>ساعت بیو روشن</code> / <code>ساعت بیو خاموش</code> — ساعت تهران رو جلوی بیوت می‌ذاره و سر هر دقیقه آپدیت می‌کنه؛ بیوی قبلیت سر جاش می‌مونه.\n"
    "<b>بخش دوم — فونت ساعت بیو:</b> <code>فونت ساعت بیو روشن</code> / <code>فونت ساعت بیو خاموش</code> — عددهای ساعتِ بیو رو هر دقیقه با یه فونت جدید نشون می‌ده (۱۰ تا فونت).\n\n"
    "<b>۷. ریسنت</b>\n"
    "<code>ریسنت روشن</code> / <code>ریسنت خاموش</code> — پیام‌های پاک‌شده پیوی رو با اسم و تایم از طریق هلپر می‌فرسته؛ <code>ریسنت گروه روشن</code> و <code>ریسنت چنل روشن</code> برای گروه و چنل.\n\n"
    "<b>۸. دانلود</b>\n"
    "<code>دانلود [لینک]</code> — پیام اون لینک رو دانلود می‌کنه و از طریق هلپر می‌فرسته (آهنگ با اسم و کاور حفظ می‌شه)؛ مثال: <code>دانلود https://t.me/chan/123</code>\n\n"
    "<b>۹. اسپم</b>\n"
    "<code>اسپم [N] [متن]</code> — متن رو N بار توی همین چت می‌فرسته (حداکثر ۱۰۰۰، هر ۵ پیام ۲ ثانیه استراحت)؛ <code>اسپم سرعتی</code> بدون استراحته و <code>اسپم با اکانت</code> / <code>اسپم با هلپر</code> روش اسپم معمولی (۵تا۵تا) رو عوض می‌کنه.\n\n"
    "<b>۱۰. دشمن</b>\n"
    "<code>تنظیم دشمن</code> / <code>حذف دشمن</code> — روی پیام طرف ریپلای کن؛ سلف به پیام‌هاش با متن‌های ذخیره‌شده اتکر جواب می‌ده. <code>لیست دشمنان</code> و <code>پاکسازی دشمنان</code> برای نمایش و پاک کردن لیستن."
)

# Edit 39 — the second راهنما send (§11–21).
GUIDE_TEXT_2 = (
    "<b>۱۱. آپدیت</b>\n"
    "<code>آپدیت [@یوزرنیم]</code> — پیوی‌ها رو بررسی می‌کنه و ویدیو/عکس/ویس تایم‌دارِ از دست رفته رو سیو می‌کنه.\n\n"
    "<b>۱۲. ساخت استیکر</b>\n"
    "<code>ساخت استیکر</code> — روی یه عکس ریپلای کن؛ استیکر ساخته می‌شه و هلپر همون‌جا می‌فرستتش.\n\n"
    "<b>۱۳. تبدیل به گیف</b>\n"
    "<code>تبدیل به گیف</code> — روی یه عکس یا ویدیو ریپلای کن؛ گیف ساخته می‌شه و هلپر همون‌جا می‌فرستتش.\n\n"
    "<b>۱۴. مدیر</b>\n"
    "<code>تنظیم مدیر</code> / <code>حذف مدیر</code> — فقط صاحب سلف می‌تونه مدیر بذاره؛ مدیرها دستورها رو با نقطه می‌زنن (مثلاً <code>.پینگ</code>). <code>لیست مدیران</code> و <code>پاکسازی مدیران</code> برای نمایش و پاک کردن لیستن.\n\n"
    "<b>۱۵. دانلودر</b>\n"
    "<code>دانلودر روشن</code> / <code>دانلودر خاموش</code> — لینک اینستا، تیکتاک و شورت یوتیوب رو حذف می‌کنه و ویدیو رو با صدا از طریق هلپر می‌فرسته.\n\n"
    "<b>۱۶. مشخصات</b>\n"
    "<code>مشخصات</code> — مشخصات سلف رو نشون می‌ده: اکانت، مدت اشتراک، وضعیت دستورها و حجم مونده تبدیل به لینک؛ وضعیت تریال ریلوی فقط برای مالک‌ها و مدیرها نشون داده می‌شه.\n\n"
    "<b>۱۷. آیدی</b>\n"
    "<code>آیدی</code> — روی پیام کسی ریپلای کن؛ پروفایل و آیدی عددیش رو نشون می‌ده.\n\n"
    "<b>۱۸. تبدیل به ویدیو مسیج</b>\n"
    "<code>تبدیل به ویدیو مسیج</code> — روی یه ویدیو ریپلای کن؛ تبدیل به ویدیو مسیج (گرد) می‌شه.\n\n"
    "<b>۱۹. سیو</b>\n"
    "<code>سیو [آیدی]</code> — روی پیام ریپلای کن و سیو بزن؛ پیام از طریق هلپر میاد (با آیدی، به همون آیدی فور می‌شه).\n\n"
    "<b>۲۰. ست هلپر</b>\n"
    "<code>ست هلپر [توکن]</code> — توکن هلپر رو از BotFather بگیر و ست کن؛ پنل با دستور <code>پنل</code> همون‌جا احضار می‌شه (اینلاین با /setinline، /start لازم نیست)؛ <code>ست هلپر حذف</code> حذفش می‌کنه.\n\n"
    "<b>۲۱. تبدیل به لینک</b>\n"
    "<code>تبدیل به لینک</code> — روی یه ویدیو یا فایل ریپلای کن؛ با درصد پیشرفت تبدیل به لینک موقت سرور می‌شه (۲ ساعت).\n\n"
    "<b>متفرقه</b>\n"
    "<code>نمایش آنلاین بودن روشن</code> / <code>نمایش آفلاین بودن روشن</code> / <code>نمایش درحال تایپ روشن</code> / <code>نمایش درحال ارسال ویدیو روشن</code> / <code>نمایش درحال بازی روشن</code> — وضعیتت رو اون‌جوری نشون می‌ده (خاموشش هم با «خاموش»).\n"
    "<code>نرخ ارز</code> — نرخ زنده دلار، یورو، تتر، طلا و سکه (تومان). <code>چک لست سین @یوزرنیم</code> — آنلاین/آفلاین شدنش رو با تایم دقیق و مدت گزارش می‌ده؛ مقصد با <code>چک لست سین @یوزرنیم سیو مسیج</code> یا <code>هلپر بات</code>. <code>شمارش پیام روشن</code> — تا وقتی خاموشش نکنی می‌شمره (حتی بعد از ری‌استارت). نمایش آنلاین/آفلاین استثناهای حریم خصوصیت رو پاک نمی‌کنه.\n\n"
    "<b>پروکسی</b>\n"
    "<code>پروکسی</code> — ۳۶ پروکسی MTProto جدید و تست‌شده رو میاره.\n\n"
    "<b>شناسایی جوین اجباری</b>\n"
    "<code>شناسایی جوین اجباری</code> — روی پیام/لینک ربات ریپلای کن؛ خودش استارت می‌کنه، چنل‌های دکمه‌ها رو جوین می‌شه، دکمه تایید رو می‌زنه و همه فایل‌ها (آلبوم کامل) رو سیو می‌کنه.\n\n"
    "<b>دستورات گروه</b>\n"
    "<code>بن</code> / <code>حذف بن</code> / <code>سکوت</code> / <code>حذف سکوت</code> — روی پیام طرف ریپلای کن یا @یوزرنیم بده؛ با زمان هم می‌شه: <code>سکوت ۱۰ دقیقه</code>، <code>بن ۱ روز</code> (۲۴ ساعت = یک روز؛ بدون زمان دائمی). پیوی هم: <code>سکوت ۱۰ دقیقه</code> و <code>بن پیوی ۱ روز</code> روی پیام طرف/توی پیویش (بن موقت خودش آنبلاک می‌شه)، <code>حذف بن پیوی</code>. <code>پین</code> / <code>حذف پین</code> / <code>حذف پیام</code> روی پیام ریپلای. قفل‌های گروه: <code>ضد لینک گروه روشن</code> / <code>ضد فوروارد گروه روشن</code> / <code>قفل مدیا گروه روشن</code> / <code>قفل استیکر گروه روشن</code> / <code>خوش آمدگویی گروه روشن</code> / <code>فیلتر کلمه گروه [کلمه]</code> (هر گروه جدا).\n\n"
    "<b>بازی</b>\n"
    "<code>دوز</code> — بازی دوز با هلپر. فوتبال/دارت/بسکتبال/بولینگ از بخش «بازی» پنل.\n\n"
    "<b>چت</b>\n"
    "<code>پیام بولد روشن</code> / <code>پیام کپی شونده روشن</code> / <code>پیام خط خورده روشن</code> — پیام‌هات رو اون‌جوری می‌فرسته. <code>ادیت پیام روشن</code> (پیش‌فرض) یعنی ارسال و ادیت سریع؛ <code>ادیت پیام خاموش</code> یعنی حذف و ارسال دوباره با فرمت. <code>فیلتر کلمه [کلمه]</code> / <code>حذف فیلتر کلمه [کلمه]</code> / <code>لیست فیلتر کلمه</code> — پیام پیوی که اون کلمه رو داشته باشه پاک می‌شه.\n\n"
    "<b>فور (دستور اتکر اصلی)</b>\n"
    "<code>.فور ۱۰۰</code> — دستور ربات اتکر اصلیه، نه سلف: روی هر مدیایی (عکس/فیلم/ویس/گیف) ریپلای کن؛ اتکر همون مدیا رو به همون تعداد (۵ تا ۱۰۰۰) توی همون گروه فور می‌کنه. <code>.فور ۱۰۰ @یوزرنیم</code> یا لینک چت — مدیا با همون کپشن و علائم دقیقاً کپی و به اون چت فرستاده می‌شه. چت ناشناس هم سمت ربات اصلیه و از مینی‌اپ (زیر مدیران) کار می‌کنه؛ سلف توی هیچ‌کدوم دخالت نمی‌کنه.\n\n"
    "<b>دیلیت اکانت</b>\n"
    "<code>دیلیت اکانت</code> — حذف کامل اکانت تلگرام با دو مرحله تأیید توی پنل/مینی‌اپ (با رمز دومرحله‌ای از my.telegram.org/delete). پنل بعد از ۵ دقیقه بی‌استفاده خودش بسته می‌شه."
)# The full guide (both sends together); each part is sent on its
# own so neither exceeds Telegram's 4,096-char message limit.
GUIDE_TEXT = GUIDE_TEXT_1 + "\n\n" + GUIDE_TEXT_2

WELCOME_TEXT = (
    "<b>✅ ورود موفق — سلف اتکر فعال شد</b>\n\n" + COMMANDS_TEXT
)


# Edit 42 — a minimal event stand-in for panel-driven cores
# that reply into a chat (install): the panel action has no
# command message of its own, so reply() sends a real message
# into that chat via the client.
class _PanelChatEvent:
    def __init__(self, bot, chat_id):
        self._bot = bot
        self.chat_id = int(chat_id)
        self.is_private = int(chat_id) > 0
        self.message = _PanelChatMessage(int(chat_id))

    async def reply(self, text, parse_mode=None, buttons=None):
        sent = await self._bot.client.send_message(
            self.chat_id, text, parse_mode=parse_mode)
        self._bot._mark_own(sent)
        return sent


class _PanelChatMessage:
    """The message half of _PanelChatEvent (id 0: no real message)."""

    def __init__(self, chat_id):
        self.id = 0
        self.chat_id = chat_id
        self.text = ""
        self.reply_to = None

    async def delete(self):
        return None

    async def edit(self, text, parse_mode=None, buttons=None):
        return self


class _AutoclickerTransport:
    """Telethon transport for autoclicker54.AutoclickerEngine.
    Incoming/edited bot messages are fed by the SelfBot event
    handlers into per-bot queues."""

    def __init__(self, bot):
        self.bot = bot
        self._queues = {}
        # Edit 55 — invite-hash -> joined entity/title, so the
        # success-report leave and the 500-cap remedy can really
        # leave invite channels (they have no username).
        self._joined_entities = {}

    def _queue(self, username):
        key = str(username or "").lstrip("@").lower()
        if key not in self._queues:
            self._queues[key] = asyncio.Queue()
        return self._queues[key]

    def feed(self, sender_username, msg):
        self._queue(sender_username).put_nowait(msg)

    # Edit 73 join pacing ledger: rolling-24h join cap +
    # FloodWait cooldown persist per account in selfbot_state.
    def _ledger_path(self):
        uid = getattr(self.bot, "owner_id", OWNER_ID)
        return MAIN_DB_PATH if uid == OWNER_ID \
            else user_db_path(uid)

    def join_ledger_load(self):
        try:
            raw = _main_state_get("join_ledger", "",
                                  self._ledger_path())
            data = json.loads(raw or "null")
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def join_ledger_save(self, data):
        try:
            with db(self._ledger_path()) as c:
                c.execute("CREATE TABLE IF NOT EXISTS selfbot_state"
                          "(key TEXT PRIMARY KEY, value TEXT)")
                c.execute(
                    "INSERT INTO selfbot_state (key,value) VALUES "
                    "('join_ledger',?) ON CONFLICT(key) DO UPDATE "
                    "SET value=excluded.value",
                    (json.dumps(data, ensure_ascii=False),))
        except Exception as e:
            log("join ledger save failed:", e.__class__.__name__)

    async def send_start(self, bot, start_param):
        text = "/start" + ((" " + start_param)
                           if start_param else "")
        msg = await self.bot.client.send_message(bot, text)
        self.bot._mark_own(msg)

    async def next_message(self, bot, timeout):
        try:
            return await asyncio.wait_for(
                self._queue(bot).get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def history(self, bot, limit):
        msgs = await self.bot.client.get_messages(
            bot, limit=int(limit))
        return list(msgs or [])

    async def join_channel(self, channel):
        # Edit 56 — return the FULL join result (entity/id/
        # username/title): the engine stores it at join time so
        # the success-report leave can leave private invite
        # channels by entity.  Edit 55 stripped it to title
        # only, and leave by "+hash" always failed.
        result = await self.bot._join_channel(channel)
        if isinstance(result, dict):
            ent = result.get("entity")
            if ent is not None:
                self._joined_entities[str(channel)] = ent
                uname = getattr(ent, "username", None)
                if uname:
                    self._joined_entities[uname] = ent
                self._joined_entities[str(
                    getattr(ent, "id", ""))] = ent
            return {
                "entity": ent,
                "id": getattr(ent, "id", None)
                      or result.get("id"),
                "username": getattr(ent, "username", None)
                            or result.get("username"),
                "title": result.get("title")
                         or str(getattr(ent, "title", "")
                                or ""),
            }
        return result

    async def resolve_channel(self, channel):
        """Edit 56 — resolve a channel reference to
        {entity,id,username,title} without joining.  Private
        invite: CheckChatInviteRequest -> ChatInviteAlready
        .chat (already-participant path).  Public: get_entity."""
        chan = str(channel or "")
        ent = self._joined_entities.get(chan)
        if ent is None and (chan.startswith("+")
                            or "joinchat/" in chan):
            from telethon.tl.functions.messages import (
                CheckChatInviteRequest)
            hash_ = chan.rsplit("/", 1)[-1].lstrip("+")
            invite = await self.bot.client(
                CheckChatInviteRequest(hash_))
            ent = getattr(invite, "chat", None)
            if ent is None:
                raise RuntimeError(
                    "invite channel not joined yet")
        if ent is None:
            ent = await self.bot.client.get_entity(
                int(chan) if chan.lstrip("-").isdigit()
                else chan.lstrip("@"))
        self._joined_entities[chan] = ent
        return {
            "entity": ent,
            "id": getattr(ent, "id", None),
            "username": getattr(ent, "username", None),
            "title": str(getattr(ent, "title", "") or ""),
        }

    async def channel_title(self, channel):
        ent = self._joined_entities.get(str(channel))
        if ent is None:
            try:
                ent = await self.bot.client.get_entity(
                    int(channel) if str(channel).lstrip("-")
                    .isdigit() else str(channel).lstrip("@"))
            except Exception:
                return ""
        return str(getattr(ent, "title", "") or "")

    async def list_joined_channels(self):
        """Edit 55 — every channel/megagroup for the 500-cap
        remedy: oldest-unused selection needs last_message_ts;
        pinned/admin/creator are protected."""
        out = []
        async for d in self.bot.client.iter_dialogs(limit=1000):
            ent = d.entity
            if not (getattr(d, "is_channel", False)
                    or getattr(d, "is_group", False)):
                continue
            uname = getattr(ent, "username", None)
            last_ts = 0
            msg = getattr(d, "message", None)
            if msg is not None and getattr(msg, "date", None):
                last_ts = int(msg.date.timestamp())
            out.append({
                "channel": uname or int(d.id),
                "title": str(getattr(d, "name", "") or ""),
                "last_message_ts": last_ts,
                "pinned": bool(getattr(d, "pinned", False)),
                "is_admin": bool(getattr(
                    ent, "admin_rights", None)),
                "is_creator": bool(getattr(
                    ent, "creator", False)),
                "protected": bool(getattr(d, "pinned", False)
                                  or getattr(ent, "creator",
                                             False)),
            })
        return out

    async def leave_channel(self, channel):
        # Edit 56 — ref may be the stored entity object, a
        # numeric id, a public username, or (last resort) a
        # "+hash" invite string resolved via CheckChatInvite.
        ent = channel if hasattr(channel, "id") else None
        if ent is None:
            chan = str(channel or "")
            ent = self._joined_entities.get(chan)
            if ent is None and (chan.startswith("+")
                                or "joinchat/" in chan):
                resolved = await self.resolve_channel(chan)
                ent = resolved.get("entity")
            if ent is None:
                ent = await self.bot.client.get_entity(
                    int(chan) if chan.lstrip("-").isdigit()
                    else chan.lstrip("@"))
        # Basic group (Chat, not Channel): LeaveChannelRequest
        # does not apply — delete_dialog leaves it.
        if type(ent).__name__ == "Chat":
            await self.bot.client.delete_dialog(ent)
            return
        await self.bot.client(LeaveChannelRequest(ent))

    async def click(self, msg, button_text):
        """Edit 95/105: click the stored message FIRST; only a
        stale/invalid-id failure refetches the freshest copy
        (same id, edited in place) and retries once. Edit 95
        refetched history before EVERY click and the engine
        refetched again in _click_fresh — two extra MTProto
        history requests per episode; in a fast 11-12 episode
        run that burst hits Telegram's request flood limit
        around episode 10 (Telethon then sleeps silently),
        which is exactly Ali's «قسمت ۱۰ کند میشه بعدش سریع
        میشه». Direct-first keeps the stale recovery, drops
        the redundant requests."""
        try:
            await msg.click(text=button_text)
            return
        except Exception as e:
            blob = str(e)
            if not ("message ID is invalid" in blob
                    or "MESSAGE_ID_INVALID" in blob
                    or "GetBotCallbackAnswerRequest" in blob
                    or "message_id_invalid" in blob.lower()):
                raise
            log("autoclicker click stale, refetching:", e)
        fresh = None
        try:
            peer = getattr(msg, "peer_id", None) \
                or getattr(msg, "input_chat", None) \
                or getattr(msg, "chat_id", None)
            msg_id = int(getattr(msg, "id", 0) or 0)
            if peer is not None and msg_id:
                fresh = await self.bot.client.get_messages(
                    peer, ids=msg_id)
        except Exception as e:
            log("autoclicker click refetch failed:", e)
            fresh = None
        if fresh is not None and getattr(fresh, "buttons", None):
            msg = fresh
        await msg.click(text=button_text)

    async def view_channel(self, target):
        """Edit 95: actually view a channel's posts for the
        «مشاهده کانال» gate: resolve the target (t.me URL /
        +invite / username / id / entity), fetch recent posts,
        increment their view counters and read-ack the dialog,
        so the uploader's view registration lands before
        «مشاهده کردم» is clicked.  Returns True on success."""
        from telethon.tl.functions.messages import (
            GetMessagesViewsRequest)
        client = self.bot.client
        ent = target if hasattr(target, "id") else None
        post_id = 0
        if ent is None:
            text = str(target or "").strip()
            chan = text
            m = re.search(
                r"(?:t\.me|telegram\.me)/"
                r"(\+[A-Za-z0-9_\-]+|[A-Za-z][A-Za-z0-9_]{2,})"
                r"(?:/(\d+))?", text)
            if m:
                chan = m.group(1)
                post_id = int(m.group(2) or 0)
            ent = self._joined_entities.get(chan) \
                or self._joined_entities.get(text)
            if ent is None and (chan.startswith("+")
                                or "joinchat/" in text):
                resolved = await self.resolve_channel(chan)
                ent = resolved.get("entity")
            if ent is None:
                ent = await client.get_entity(
                    int(chan) if chan.lstrip("-").isdigit()
                    else chan.lstrip("@"))
        posts = await client.get_messages(ent, limit=10)
        ids = [int(getattr(m, "id", 0) or 0)
               for m in (posts or [])]
        ids = [i for i in ids if i]
        if post_id and post_id not in ids:
            ids.insert(0, post_id)
        if ids:
            await client(GetMessagesViewsRequest(
                peer=ent, id=ids, increment=True))
        try:
            await client.send_read_acknowledge(
                ent, max_id=max(ids) if ids else 0)
        except Exception:
            pass
        log("autoclicker viewed channel posts: %d" % len(ids))
        return True

    async def save_media(self, msg):
        """Autoclicker files go to Saved Messages (its spec).

        Edit 94 («فوروارد بات اصلا بسته نیست، خودم میتونم فور
        کنم توی پیوی — اینم باید بتونه نه که سه ساعت دانلود
        کنه»): ONE forward attempt used to fall straight into a
        full download+reupload of a multi-GB episode, and the
        failure prompt then falsely claimed the bot had closed
        forwarding. Instant server-side paths first, each logged:
        forward_messages -> msg.forward_to -> raw
        ForwardMessagesRequest -> send_file with the message's
        own media reference (Telegram copies it server-side, no
        download). Download+reupload is the LAST resort only."""
        client = self.bot.client
        caption = getattr(msg, "text", "") or None

        async def _try(label, coro):
            try:
                sent = await asyncio.wait_for(coro, timeout=30)
            except Exception as e:
                log("autoclicker save %s failed: %s" % (label, e))
                return False
            if sent:
                self.bot._mark_own(sent)
                log("autoclicker save ok via %s" % label)
                return True
            log("autoclicker save %s returned nothing" % label)
            return False

        if await _try("forward",
                      client.forward_messages("me", msg)):
            return True
        forward_to = getattr(msg, "forward_to", None)
        if callable(forward_to) and await _try(
                "forward_to", forward_to("me")):
            return True
        # Raw forward: explicit from_peer (the bot PV peer the
        # message carries) — the high-level helper can fail to
        # resolve the source peer for history-fetched messages
        # while Telegram itself forwards them fine (Ali forwards
        # the same file manually in the PV).
        from_peer = getattr(msg, "input_chat", None) \
            or getattr(msg, "_input_chat", None) \
            or getattr(msg, "peer_id", None)
        msg_id = int(getattr(msg, "id", 0) or 0)
        if from_peer is not None and msg_id:
            async def _raw_forward():
                return await client(ForwardMessagesRequest(
                    from_peer=from_peer, id=[msg_id],
                    to_peer=InputPeerSelf(),
                    random_id=[random.getrandbits(63)]))
            if await _try("raw_forward", _raw_forward()):
                return True
        media = getattr(msg, "media", None)
        if media is not None and await _try(
                "media_ref",
                client.send_file("me", media, caption=caption)):
            return True
        log("autoclicker save: instant paths failed, "
            "downloading as last resort")
        path = ""
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            path = os.path.join(
                CACHE_DIR, "ac_%d_%d" % (
                    int(time.time() * 1000),
                    int(getattr(msg, "id", 0) or 0)))
            # Edit 60 — a multi-episode run must not fill the
            # volume: free room (oldest dl/cache) before each
            # download; refuse cleanly if it cannot fit.
            fsize = 0
            try:
                fsize = int(getattr(getattr(msg, "file", None),
                                    "size", 0) or 0)
            except Exception:
                pass
            if fsize and not ensure_storage_space(fsize):
                log("autoclicker save skipped: no room for "
                    "%d bytes" % fsize)
                return False
            got = await msg.download_media(file=path)
            if not got or not os.path.exists(path) \
                    or os.path.getsize(path) == 0:
                return False
            try:
                sent = await self.bot.client.send_file(
                    "me", path,
                    caption=getattr(msg, "text", "") or None)
                self.bot._mark_own(sent)
                return True
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
        except Exception as e:
            log("autoclicker save failed:", e)
            # Edit 60 — never leave a partial episode file behind.
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
            return False

    async def view_react(self, msg):
        # Edit 95: a «مشاهده کانال» URL button on the prompt is
        # viewed for real (posts + view increment), not just
        # reacted to.
        try:
            import autoclicker54
            for _label, url in \
                    autoclicker54.find_view_channel_targets(msg):
                try:
                    await self.view_channel(url)
                except Exception as e:
                    log("autoclicker view_channel failed:", e)
        except Exception:
            pass
        react = getattr(msg, "react", None)
        if react is not None:
            try:
                await react("❤️")
            except Exception:
                pass





# Edit 57 — تبدیل به گیف is now a muted MP4 ANIMATION, not a
# palette GIF.  Edit 56's 720-wide/30fps/256-color palette GIF
# was both terrible quality (256 colors, dither banding) and
# enormous (tens of MB for seconds of video), so the helper
# upload / inline delivery regularly failed and Ali saw
# «کیفیتش افتضاحه / فرستاده نمیشه».  Telegram's own GIFs are
# muted MP4s (DocumentAttributeAnimated / Bot API animation):
# full color, ~10-20x smaller, loops in chat.  Now: source
# resolution preserved (only >1280 wide is scaled to 1280,
# dimensions forced even for yuv420p), source fps preserved
# (only >60 downsampled), NO audio track, H.264 CRF 20 with a
# resolution-scaled maxrate cap, +faststart so it plays while
# downloading.  Oversize output (>45MB, the Bot API animation
# ceiling for the helper handoff) retries once at CRF 27 /
# half bitrate, then fails cleanly instead of sending junk.
GIF_MAX_WIDTH = 720          # photo -> static GIF thumbnail cap
ANIM_MAX_WIDTH = 1280
ANIM_MAX_FPS = 60
ANIM_MAX_BYTES = 45 * 1024 * 1024


def animation_bitrate_cap_kbps(width, height, fps):
    """Sensible maxrate for the animation: ~0.10 bits/pixel/
    frame at the (capped) source size/fps, clamped to
    700..6000 kbps.  640x360@24 -> ~530->700k, 720p30 ->
    ~2.8M, 1080p30 -> ~6M cap.  Unknown size -> 2500k."""
    if not width or not height:
        return 2500
    scale = min(1.0, ANIM_MAX_WIDTH / float(width))
    pixels = width * scale * height * scale
    rate = min(float(fps or 30), float(ANIM_MAX_FPS))
    kbps = int(pixels * rate * 0.10 / 1000)
    return max(700, min(6000, kbps))


def animation_ffmpeg_args(src, out, width=None, height=None,
                          fps=None, crf=20, maxrate_kbps=None):
    """The exact ffmpeg argv for تبدیل به گیف (pure, tested):
    muted (-an), faststart MP4, preserved resolution/fps."""
    filters = []
    if fps is None or fps > ANIM_MAX_FPS:
        filters.append("fps=%d" % ANIM_MAX_FPS)
    # Preserve resolution; cap width at 1280; force even dims.
    filters.append(
        "scale='min(%d,trunc(iw/2)*2)':-2:flags=lanczos"
        % ANIM_MAX_WIDTH)
    if maxrate_kbps is None:
        maxrate_kbps = animation_bitrate_cap_kbps(
            width, height, fps)
    return [
        "ffmpeg", "-y", "-i", src,
        "-vf", ",".join(filters),
        "-an",                       # muted: no audio track
        "-c:v", "libx264", "-profile:v", "high",
        "-pix_fmt", "yuv420p",
        "-crf", str(int(crf)),
        "-maxrate", "%dk" % int(maxrate_kbps),
        "-bufsize", "%dk" % (int(maxrate_kbps) * 2),
        "-preset", "veryfast",
        "-movflags", "+faststart",
        out,
    ]


def probe_video(path):
    """(width, height, fps) of a video via ffprobe, (None,)*3
    on any failure — animation caps still apply safely."""
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,avg_frame_rate",
             "-of", "json", path],
            capture_output=True, timeout=30)
        stream = (json.loads(res.stdout.decode("utf-8", "replace"))
                  .get("streams") or [{}])[0]
        width = int(stream.get("width") or 0) or None
        height = int(stream.get("height") or 0) or None
        num, _, den = str(stream.get("avg_frame_rate")
                          or "").partition("/")
        fps = float(num) / float(den or 1) if num else None
        return width, height, fps or None
    except Exception:
        return None, None, None


def probe_media(path):
    """{width,height,fps,has_audio,codec,duration} via ffprobe
    ({} on failure) — output verification for the animation."""
    try:
        res = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,"
             "avg_frame_rate", "-show_entries", "format=duration",
             "-of", "json", path],
            capture_output=True, timeout=30)
        data = json.loads(res.stdout.decode("utf-8", "replace"))
        out = {"has_audio": False}
        for stream in data.get("streams") or []:
            if stream.get("codec_type") == "audio":
                out["has_audio"] = True
            elif stream.get("codec_type") == "video" \
                    and "width" not in out:
                out["codec"] = stream.get("codec_name")
                out["width"] = int(stream.get("width") or 0)                     or None
                out["height"] = int(stream.get("height") or 0)                     or None
                num, _, den = str(
                    stream.get("avg_frame_rate")
                    or "").partition("/")
                out["fps"] = (float(num) / float(den or 1)
                              if num else None)
        duration = (data.get("format") or {}).get("duration")
        out["duration"] = float(duration) if duration else None
        return out
    except Exception:
        return {}


def convert_video_to_animation(src, out):
    """Blocking ffmpeg conversion (run in a thread): video ->
    muted faststart MP4 animation.  Returns (width, height,
    fps) of the SOURCE for logging/tests.  Raises RuntimeError
    with a clean message on ffmpeg failure / oversize."""
    width, height, fps = probe_video(src)
    cap = animation_bitrate_cap_kbps(width, height, fps)
    for crf, maxrate in ((20, cap), (27, max(400, cap // 2))):
        res = subprocess.run(
            animation_ffmpeg_args(src, out, width, height, fps,
                                  crf=crf, maxrate_kbps=maxrate),
            capture_output=True, timeout=300)
        if res.returncode != 0 or not os.path.exists(out) \
                or os.path.getsize(out) == 0:
            tail = res.stderr.decode(
                "utf-8", "replace").strip().splitlines()
            raise RuntimeError(
                "ffmpeg failed: %s"
                % (tail[-1][:120] if tail else "no output"))
        size = os.path.getsize(out)
        if size <= ANIM_MAX_BYTES:
            break
        log("make_gif: animation %d bytes > cap, retrying "
            "smaller (crf %d)" % (size, crf))
    else:
        raise RuntimeError(
            "animation too large (%d bytes)" % size)
    log("make_gif: source %sx%s@%sfps -> animation %s "
        "(%d bytes)" % (width, height, fps,
                        os.path.basename(out), size))
    return width, height, fps


# Back-compat name (Edit 56 callers/tests); output is an MP4
# animation now, the caller must name it .mp4.
convert_video_to_gif = convert_video_to_animation



# Edit 102 RAM: periodic heap return + Telethon entity-cache cap.
def _malloc_trim102():
    try:
        import gc as _gc102
        _gc102.collect()
        import ctypes as _ct102
        _ct102.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


MEMORY_TRIM_SECONDS103 = 90  # Edit 114: 180->120s (Free cap)


def _memory_trim103(bot=None):
    """Edit 103 — periodic safe memory emptying (Ali: «هر چند
    دقیقه حافظه رو خالی کنه جوری که همه چی سالم بمونه»).
    Drops only disposable in-memory caches: Telethon entities
    beyond the recent cap, stale panel-photo entries, done
    tasks, expired cooldown/deleted markers. NEVER touches
    sessions, DB rows, helper/panel state, active tasks, the
    current panel photo, or anything a command needs to finish.
    Then gc + malloc_trim returns the heap to the OS. Runs in a
    thread (gc/trim off the event loop). Returns counts."""
    counts = {"entities": 0, "panel_cache": 0, "tasks": 0,
              "markers": 0}
    try:
        if bot is not None:
            counts["entities"] = _trim_entity_cache102(
                getattr(bot, "client", None))
            now = time.time()
            cache = getattr(bot, "_panel_photo_cache", None)
            if isinstance(cache, dict):
                for key in [k for k, v in cache.items()
                            if now - float((v or (0, 0))[1] or 0)
                            > 60]:  # Edit 115: panel cache stale 180->60s
                    cache.pop(key, None)
                    counts["panel_cache"] += 1
            for attr in ("_action_tasks", "_bg_tasks"):
                tasks = getattr(bot, attr, None)
                if isinstance(tasks, set):
                    for t in [t for t in tasks
                              if getattr(t, "done", lambda: False)()]:
                        tasks.discard(t)
                        counts["tasks"] += 1
            deleted = getattr(bot, "_self_deleted", None)
            if isinstance(deleted, dict):
                for key in [k for k, v in deleted.items()
                            if now - float(v or 0) > 3600]:
                    deleted.pop(key, None)
                    counts["markers"] += 1
            enemy = getattr(bot, "_enemy_last_reply", None)
            if isinstance(enemy, dict):
                for key in [k for k, v in enemy.items()
                            if now - float(v or 0) > 3600]:
                    enemy.pop(key, None)
                    counts["markers"] += 1
            for attr, cap in (("_own_ids", 150),  # Edit 115: 250->150
                              ("_ai_msg_ids", 100)):  # Edit 115: 200->100
                ids = getattr(bot, attr, None)
                if isinstance(ids, set) and len(ids) > cap:
                    setattr(bot, attr,
                            set(list(ids)[-cap // 2:]))
                    counts["markers"] += 1
            notices = getattr(bot, "_ai_notice_at", None)
            if isinstance(notices, dict):
                for key in [k for k, v in notices.items()
                            if now - float(v or 0) > 86400]:
                    notices.pop(key, None)
                    counts["markers"] += 1
    except Exception:
        pass
    try:
        # Edit 115: emoji atlas map/rows are disposable (compose
        # already drops them; warmup reloads) — never sit in RSS.
        _rows115 = _emoji_atlas_cache.get("rows") or {}
        for _img115 in list(_rows115.values()):
            try:
                _img115.close()
            except Exception:
                pass
        if _rows115 or "data" in _emoji_atlas_cache:
            counts["panel_cache"] += 1
        _emoji_atlas_cache.clear()
    except Exception:
        pass
    _malloc_trim102()
    return counts


def _trim_entity_cache102(client, cap=40):  # Edit 115: 80->40
    """Cap Telethon's in-memory entity cache (session._entities
    grows with every peer ever seen — groups/channels/users —
    and never shrinks; 7 selves x thousands of entities was a
    steady RSS climb). Keeps the most recent `cap`; a trimmed
    peer simply re-resolves on next use (panel resolve already
    handles uncached peers). Guarded: private API, any shape
    change just no-ops. Returns entries dropped."""
    dropped = 0
    try:
        sess = getattr(client, "session", None)
        for attr in ("_entities", "_mb_entity_cache"):
            cache = getattr(sess, attr, None)
            if isinstance(cache, dict) and len(cache) > cap:
                for key in list(cache)[:len(cache) - cap]:
                    cache.pop(key, None)
                    dropped += 1
    except Exception:
        pass
    return dropped


class SelfBot:
    def __init__(self, owner_id=None):
        # The account this instance acts as: Ali by default; a
        # subscriber's subprocess passes its own Telegram id.
        self.owner_id = int(owner_id if owner_id is not None else SELFBOT_OWNER_ID)
        self.is_owner = self.owner_id == OWNER_ID
        self.client = None
        self.me = None
        self.pending_phone = None
        self.pending_hash = None
        self.handler_registered = False
        # 3s between promotes (Ali's rule); tests override via env.
        self.install_gap = float(os.environ.get("SELFBOT_INSTALL_GAP", "3"))
        # IDs of messages this process sent itself: the outgoing
        # watcher must not treat its own replies/saves as commands.
        self._own_ids = set()
        # Enemy auto-reply cooldown: last reply time per enemy user.
        self._enemy_last_reply = {}
        # Subscription expiry (subscriber instances): True while the
        # account is expired and waiting for a renewal.
        self.expired = False
        # Self-maker supervisor (Ali's instance only): uid -> Popen.
        self._child_procs = {}
        self._child_started_at = {}  # Edit 51 — watchdog grace
        # Edit 70 — two-server split state (supervisor only).
        self._split_state = {"started_at": time.time(),
                             "last_peer_ok": time.time(),
                             "failover": False}
        self._split_logged = ""
        # Edit 79 — supervisor/sync task (owner only), started
        # unconditionally at run() entry; see _supervisor_loop.
        self._supervisor_task = None
        # Last measured ping (ms) and when it was measured.
        self._last_ping_at = 0.0
        # Process start time (for the uptime line in مشخصات).
        self._started_at = time.time()
        # Edit 38 — arrival downloads in flight (msg_id -> task):
        # on_deleted waits for the one it needs before deciding the
        # media is unrecoverable.
        self._recent_downloads = {}
        # Edit 42 — the panel spam task (one at a time): the task,
        # its job id (the helper_actions row id) and its stop flag.
        self._panel_spam_task = None
        self._panel_spam_job_id = 0
        self._panel_spam_stop = None
        # Edit 49 — single-instance lease token (unique per process)
        # + auth-failure backoff. The stored session is NEVER
        # cleared on an auth error any more (see connect_with_session).
        self._lease_token = "%d-%d-%s" % (
            os.getpid(), int(time.time() * 1000),
            "".join(random.choice("0123456789abcdef") for _ in range(12)))
        self._lease_held = False
        self._lease_thread = None
        self._lease_lost = threading.Event()
        # Edit 96 — event-loop watchdog: a wedged loop (sync DB/
        # cleanup/HTTP on the loop) left the process alive but
        # deaf — no commands, no panel, no heartbeat — forever.
        # The run loop stamps _loop_alive_at every pass; a
        # thread exits the process when it goes stale so the
        # start.sh restart loop revives a clean self.
        self._loop_alive_at = time.time()
        self._watchdog_thread = None
        self._auth_retry_after = 0.0
        self._auth_backoff = 60.0
        # Edit 52 — متفرقه/بازی/پاکسازی/اتو کلیکر runtime state.
        self._presence_chat = 0       # chat the typing action targets
        self._counter = None          # {chat_id, count, msg_id}
        self._counter_editing105 = False  # Edit 105 tick serializer
        self._counter_dirty105 = False
        self._games = {}              # (chat_id,msg_id) -> game dict
        self._cleanup_scan = None     # last پاکسازی اکانت scan
        self._lastseen_state = None   # last known online bool
        # Edit 53 — messages THIS process deleted itself (حذف,
        # cheat dice, command cleanup, پیوی/word-filter guards):
        # on_deleted must never "recover" them as ریسنت. The old
        # get_cached_any fallback matched bare ids across chats,
        # so deleting anything whose id collided with a cached PV
        # row flooded Saved Messages with old PV messages Ali
        # never deleted («ریسنت یهو دیوونه میشه»).
        self._self_deleted = {}       # (chat_id,msg_id) -> ts
        self._presence_allowed = set()  # legacy آفلاین exceptions
        # Edit 54 — panel summon speed: composed-photo file_id
        # cache keyed by minute+state hash, profile-photo cache,
        # last-known ping/currency, summon dedupe, delivery lock.
        self._panel_photo_cache = {}   # hash -> (file_id, ts)
        self._profile_photo_cache = None  # (path, ts)
        self._last_ping_ms = None
        self._panel_summon_tasks = {}  # chat_id -> Task
        self._delivery_lock = None     # asyncio.Lock, lazy
        # Edit 62 — panel reliability: ONE summon at a time per
        # account (panel_photo_file_id / panel_pending_token are
        # single-slot state; concurrent summons overwrote each
        # other and ate panels/photos), the last known panel
        # photo file_id (photo-always-present fallback), AI
        # assistant message ids + no-key notice throttle, and
        # concurrent helper-action tasks (panel swaps serialized).
        self._panel_summon_lock = None   # asyncio.Lock, lazy
        # Edit 70 — who holds the summon lock (for cancelling a
        # stale holder instead of eating every later پنل).
        self._summon_lock_holder = None  # Task or None
        self._summon_lock_since = 0.0
        # Edit 77 — panel reconnect/retry state: one reconnect
        # at a time, why the last summon attempt failed (the
        # retry decision), and whether this attempt is the
        # retry (it reuses the last panel photo instead of
        # paying the compose/handoff again).
        self._panel_reconnect_lock = None  # asyncio.Lock, lazy
        self._panel_last_fail = ""
        self._panel_summon_retry = False
        self._last_panel_file_id = ""
        # Edit 104: exactly-one panel guards.
        self._panel_cmd_tasks104 = {}   # (chat,cmd) -> Task
        self._panel_click_attempted104 = False
        self._panel_click_ambiguous104 = False
        self._last_summon_kind104 = "photo"
        self._panel_inplace_tasks104 = {}  # token -> Task
        self._ai_assistant = None
        self._ai_msg_ids = set()
        self._ai_notice_at = {}          # chat_id -> ts
        self._action_tasks = set()
        self._panel_action_lock = None   # asyncio.Lock, lazy
        self._action_family_locks = {}
        self._bg_tasks = set()
        self._autoclicker_engine = None
        self._account_deleted = False

    async def _memory_loop103(self):
        """Edit 103: every ~3 minutes, staggered per account so
        7 selves never gc/trim in the same second. Safe caches
        only (see _memory_trim103); a failure never kills it."""
        try:
            await asyncio.sleep(30 + (self.owner_id % 60))
            while True:
                try:
                    counts = await asyncio.to_thread(
                        _memory_trim103, self)
                    if any(counts.values()):
                        log("memory trim103:", counts)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log("memory trim103 failed:", e)
                await asyncio.sleep(MEMORY_TRIM_SECONDS103)
        except asyncio.CancelledError:
            raise

    def _start_lease_thread(self):
        """Edit 61 — renew the lease from a dedicated thread.
        The event loop routinely blocks for seconds on sync
        Bot API HTTP / panel compose / ffmpeg; renewal inside
        the run loop starved the old 20s TTL, the lease expired
        under a LIVE holder, a waiter took over, and the two
        flapped the same session (Rudi reconnecting every
        ~21s). The thread only touches SQLite; on loss it sets
        _lease_lost and the run loop disconnects."""
        if self._lease_thread is not None \
                and self._lease_thread.is_alive():
            return
        self._lease_lost.clear()

        def _renew():
            while self._lease_held:
                time.sleep(5)
                if not self._lease_held:
                    break
                if not acquire_session_lease(
                        self._lease_token, uid=self.owner_id):
                    log("session lease lost (renewal thread)")
                    self._lease_lost.set()
                    break

        self._lease_thread = threading.Thread(
            target=_renew, name="lease-renewal", daemon=True)
        self._lease_thread.start()

    def _wait_for_lease(self):
        return acquire_session_lease(
            self._lease_token, uid=self.owner_id)

    # Edit 96: loop must stamp at least this often (run loop
    # pass is POLL_SECONDS); 180s of silence = wedged, restart.
    LOOP_WATCHDOG_SECONDS = 180

    def _start_loop_watchdog(self):
        if self._watchdog_thread is not None \
                and self._watchdog_thread.is_alive():
            return
        self._loop_alive_at = time.time()

        def _watch96():
            while True:
                time.sleep(15)
                stale = time.time() - float(
                    getattr(self, "_loop_alive_at", 0) or 0)
                if stale > self.LOOP_WATCHDOG_SECONDS:
                    log("WATCHDOG: event loop wedged %ds; "
                        "exiting for clean restart (Edit 96)"
                        % int(stale))
                    os._exit(1)

        self._watchdog_thread = threading.Thread(
            target=_watch96, name="loop-watchdog96",
            daemon=True)
        self._watchdog_thread.start()

    def restore_uptime(self):
        """Edit 38 — the uptime in مشخصات must survive deploys: the
        process start is persisted in selfbot_state, and a restart
        keeps it when the last heartbeat was recent (a deploy takes
        ~1-2 min); a longer gap means the self was really down, so
        the uptime restarts now. Runs once per process start, in
        run() before the loop."""
        now = time.time()
        stored = get_state("self_uptime_since", "")
        start = resolve_uptime_start(stored, get_last_beat(), now)
        self._started_at = start
        if start == now:
            set_state("self_uptime_since", str(int(now)))

    def _mark_own(self, msg):
        """Edit 39 — own sends are keyed by (chat_id, msg_id), NOT
        the bare msg id: Telegram message ids are per-chat counters
        starting at 1, so a bare id from one chat collided with
        Ali's first messages (ids 1, 2, 3...) in a fresh chat and
        the command watcher swallowed his commands with zero
        feedback. A message without a chat is not tracked."""
        try:
            mid = getattr(msg, "id", None)
            chat_id = getattr(msg, "chat_id", None)
            if mid and chat_id is not None:
                self._own_ids.add((int(chat_id), int(mid)))
                if len(self._own_ids) > 400:  # Edit 102 cap
                    self._own_ids = set(list(self._own_ids)[-200:])
        except Exception:
            pass

    def _mark_own_id(self, chat_id, msg_id):
        try:
            if chat_id is not None and msg_id:
                self._own_ids.add((int(chat_id), int(msg_id)))
        except (TypeError, ValueError):
            pass

    def _note_self_deleted(self, chat_id, msg_id):
        """Edit 53 — remember a deletion WE performed so
        on_deleted/ریسنت never recovers it (see __init__)."""
        try:
            if msg_id:
                self._self_deleted[(int(chat_id or 0),
                                    int(msg_id))] = time.time()
                if len(self._self_deleted) > 600:  # Edit 102 cap
                    cutoff = time.time() - 3600
                    self._self_deleted = {
                        k: v for k, v in self._self_deleted.items()
                        if v > cutoff}
        except (TypeError, ValueError):
            pass

    def _was_self_deleted(self, chat_id, msg_id):
        try:
            mid = int(msg_id)
        except (TypeError, ValueError):
            return False
        if chat_id:
            return (int(chat_id), mid) in self._self_deleted
        return any(m == mid for (_c, m) in self._self_deleted)

    def _is_own(self, chat_id, msg_id):
        """True when (chat_id, msg_id) is one of this process's own
        sends (the command/edit watchers skip those)."""
        try:
            return (int(chat_id), int(msg_id)) in self._own_ids
        except (TypeError, ValueError):
            return False

    async def _session_revoked(self, e):
        """Edit 86: dead auth key — clear it NOW and stop the
        reconnect loop (no session left = loop has nothing to
        retry), leaving a clean re-login path in the mini app."""
        log("session revoked (%s); clearing dead session "
            "for clean re-login" % type(e).__name__)
        try:
            clear_session()
        except Exception:
            pass
        set_login("failed", code="", password="",
                  error="سشن باطل شده — دوباره لاگین کن")
        self._auth_retry_after = time.time() + 3600
        return await self._auth_failed()

    async def connect_with_session(self):
        # Edit 70: never connect an account assigned to the OTHER
        # server (the partition is what stops double-running the
        # same session on both Railway services; the lease only
        # works inside one volume). Failover overrides.
        try:
            if not account_assigned_here(self.owner_id):
                ident70 = server_identity()
                msg70 = ("split: account %s is assigned to %s; "
                         "not connecting here (%s)"
                         % (self.owner_id, ident70["peer_server"],
                            ident70["this_server"]))
                if self._split_logged != msg70:
                    log(msg70)
                    self._split_logged = msg70
                return False
        except Exception as e:
            log("split assignment check failed:", e)
        # Edit 82 hard lease: never connect while peer heartbeat
        # says it runs this account (same session both servers
        # revokes it). Wait for peer stop + next sync.
        try:
            _ident82 = server_identity()
            if _ident82["has_peer"] and _main_state_get(
                    "split_failover", "0") != "1":
                _hb82 = json.loads(_main_state_get(
                    "server_hb_" + _ident82["peer_server"], "")
                    or "null")
                if peer_running_uid(self.owner_id, _hb82):
                    log("split lease: peer still runs %s; "
                        "waiting for handover stop"
                        % self.owner_id)
                    self._auth_retry_after = time.time() + 15
                    return False
        except Exception as e:
            log("split lease check failed:", e)
        sess = get_session()
        if not sess:
            return False
        api_id, api_hash = get_api_creds()
        if not api_id or not api_hash:
            log("no API creds — enter them in the mini app")
            return False
        self.client = TelegramClient(StringSession(sess), api_id, api_hash)
        try:
            # Edit 39 — a hung connect used to stall the supervisor
            # forever (and Ali's process with it, so no subscriber
            # child was ever respawned). Bounded to 60s.
            await asyncio.wait_for(self.client.connect(), timeout=60)
        except Exception as e:
            # Edit 51 — a connect failure also backs off (the old
            # path returned with the client still set and no retry
            # schedule, so the loop hammered / wedged on it).
            # Edit 86: AUTH_KEY_DUPLICATED surfaces HERE, at
            # connect() — the Edit 82 clear only wrapped
            # is_user_authorized(), so revoked subs retried
            # «connect failed» forever and never cleared.
            if is_revoked_session_error(e):
                return await self._session_revoked(e)
            log("connect failed:", e)
            return await self._auth_failed()
        # Edit 49/86 — a TRANSIENT failure keeps the session and
        # retries; a REVOKED/DUPLICATED auth key is definitive
        # and clears immediately. get_me() directly, NOT
        # is_user_authorized(): Telethon swallows every RPC error
        # (revoked included) into False there, which hid dead
        # sessions behind an endless retry loop.
        try:
            self.me = await asyncio.wait_for(
                self.client.get_me(), timeout=30)
        except Exception as e:
            if is_revoked_session_error(e):
                return await self._session_revoked(e)
            log("get_me failed:", e)
            return await self._auth_failed()
        if not self.me:
            log("stored session not authorized right now; "
                "keeping it and retrying later")
            # Edit 115: not-authorized is not transient — the 60s
            # retry loop (reset on every Killed/restart) kept a
            # dead session hammering connect. First retry 30min,
            # doubling to 1h cap in _auth_failed. Session kept,
            # manual re-login in mini app unaffected.
            self._auth_backoff = max(
                float(getattr(self, "_auth_backoff", 0) or 0),
                1800.0)
            return await self._auth_failed()
        self._auth_backoff = 60.0
        self._auth_retry_after = 0.0
        # Edit 55 — keep the stored session string CURRENT (DC
        # migration can change it), so دریافت سشن always exports
        # a live, working session.
        try:
            save_session(self.me.id, self.me.first_name or "",
                         self.me.username or "",
                         self.client.session.save())
            # Edit 69: report to owner once, any registration path.
            try:
                await asyncio.to_thread(
                    notify_new_self_once, self.me.id,
                    self.me.first_name or "",
                    self.me.username or "",
                    ("+" + self.me.phone)
                    if getattr(self.me, "phone", "") else "")
            except Exception:
                pass
        except Exception as e:
            log("session refresh save failed:", e)
        log("connected as", self.me.first_name, "@" + (self.me.username or ""))
        # A fresh client object needs fresh handlers: the flag from
        # a previous (dead) client must not skip registering them.
        self.handler_registered = False
        self.register_watcher()
        # Edit 70 panel warmup: on a fresh server/deploy the first
        # پنل paid every cold cost at once (emoji atlas decode,
        # profile photo, currency, ping) and read as «پنل روی
        # سرور جدید کنده». Warm them in the background right after
        # connect so the first summon is already hot.
        if not getattr(self, "_panel_warmed", False):
            self._panel_warmed = True
            try:
                asyncio.create_task(self._panel_warmup())
            except Exception:
                pass
        return True

    async def _panel_minute_loop103(self):
        """Edit 103: pre-compose the fresh panel photo right
        after each minute flip (staggered per account, global
        compose lock serializes), but only for accounts whose
        panel was summoned in the last 30 minutes — so پنل
        summons an already-current photo instantly instead of
        waiting on compose+handoff or showing last minute."""
        try:
            while True:
                await asyncio.sleep(
                    seconds_until_next_minute(epsilon=0.4)
                    + (self.owner_id % 7))
                try:
                    if not self.client or not self.me:
                        continue
                    last = float(getattr(
                        self, "_panel_last_summon103", 0) or 0)
                    if not last:
                        try:
                            last = float(get_state(
                                "panel_last_summon103", "0") or 0)
                        except (TypeError, ValueError):
                            last = 0
                    if time.time() - last > 1800:
                        continue
                    helper = get_helper(self.owner_id) or {}
                    username = helper.get("username") or ""
                    if not username:
                        continue
                    try:
                        minute = panel_photo_minute104(
                            self.owner_id)
                    except (TypeError, ValueError):
                        minute = 0
                    if minute == int(time.time() // 60):
                        continue
                    if getattr(self, "_panel_refresh_task",
                               None) is None or \
                            self._panel_refresh_task.done():
                        self._panel_refresh_task = \
                            asyncio.create_task(
                                self._panel_photo_handoff_slow(
                                    username))
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log("panel minute refresh103 failed:", e)
        except asyncio.CancelledError:
            raise

    async def _panel_warmup(self):
        # Edit 115: stagger subscriber warmups after deploy so 7
        # accounts do not decode atlas/profile/compose at once
        # (startup peak). Owner warms immediately; panel summon
        # itself is unchanged and still composes on demand.
        if not self.is_owner:
            await asyncio.sleep(10 + (self.owner_id % 6) * 10)
        try:
            await asyncio.wait_for(
                asyncio.to_thread(_emoji_atlas), timeout=20)
        except Exception:
            pass
        try:
            await self._panel_bg_refresh()
        except Exception:
            pass
        log("panel warmup done (atlas/profile/currency/ping)")

    async def _auth_failed(self):
        """Edit 49 — an auth/authorization failure at connect time:
        disconnect, keep the stored session, and schedule the next
        attempt with backoff (60s doubling to 10 min). Returns
        False for connect_with_session."""
        try:
            # Edit 96: bounded — a hung disconnect wedged the
            # reconnect path (and with it commands/panel).
            await asyncio.wait_for(
                self.client.disconnect(), timeout=10)
        except Exception:
            pass
        self.client = None
        self.me = None
        self.handler_registered = False
        self._auth_retry_after = time.time() + self._auth_backoff
        log("next session connect attempt in %ds"
            % int(self._auth_backoff))
        self._auth_backoff = min(3600.0, self._auth_backoff * 2)  # Edit 115 cap 1h
        return False

    def register_watcher(self):
        if self.handler_registered or not self.client:
            return
        # Edit 29: commands work in EVERY chat (Ali's own outgoing
        # messages), not just Saved Messages. Replies go to the chat
        # the command was typed in.
        self.client.add_event_handler(self.on_command_message, events.NewMessage(outgoing=True))
        # Incoming PV messages are cached (text + media) so a later
        # deletion can be recovered by the recent feature.
        self.client.add_event_handler(self.on_incoming_message, events.NewMessage(incoming=True))
        self.client.add_event_handler(self.on_deleted, events.MessageDeleted)
        # Edit 37 — an edited own message can gain a media link
        # (e.g. Ali sends a message, then edits a link into it):
        # the NewMessage watcher never fires for edits, so the link
        # used to stay in the chat undeleted.
        self.client.add_event_handler(self.on_edited_message, events.MessageEdited(outgoing=True))
        # Edit 53 — forced-join bots often EDIT the start message
        # to add the channel buttons; feed edits to the autoclicker.
        self.client.add_event_handler(
            self.on_incoming_edited,
            events.MessageEdited(incoming=True))
        # Edit 52 — چک لست سین: user status updates for the watched
        # person (the monitor loop also polls as a fallback).
        try:
            self.client.add_event_handler(
                self.on_user_update, events.UserUpdate)
        except Exception as e:
            log("user-update watcher failed:", e)
        self.handler_registered = True
        log("watching all chats for commands + PVs for recent")

    async def on_incoming_edited(self, event):
        """Edit 53 — an edited incoming message: only the
        autoclicker cares (channel buttons added by edit)."""
        if self._autoclicker_engine is None or not self_is_on():
            return
        msg = event.message
        if msg is None:
            return
        try:
            sender = await event.get_sender()
            name = getattr(sender, "username", "") or ""
        except Exception:
            name = ""
        self._autoclicker_feed(name, msg)

    async def on_edited_message(self, event):
        """An own message was edited: only the downloader cares
        (a link added by edit). Commands are never re-run from an
        edit, and the message must not be one the self sent itself."""
        msg = event.message
        if msg is None or self._is_own(
                getattr(event, "chat_id", None), getattr(msg, "id", 0) or 0):
            return
        if not (getattr(msg, "text", None) or "").strip():
            return
        if not self_is_on():
            return
        await self.handle_media_link(event, own=True)

    async def _reply(self, event, text, parse_mode="html"):
        """Reply to the command message (and remember it as our own)."""
        sent = await event.reply(text, parse_mode=parse_mode)
        self._mark_own(sent)
        return sent

    def _panel_display_name(self):
        """The account display name drawn on the photo panel: the
        account's REAL name (first + last) EXACTLY as Telegram has
        it — Edit 49: the clock time is NOT stripped any more
        (Ali: with the clock on, the photo must show the time with
        the name, like the account itself; Edit 48 stripping it
        showed plain «Rudi»). _panel_photo_handoff refreshes `me`
        with a live get_me() right before composing, for EVERY
        account (owner and subscribers alike), so this is never a
        stored/cached name."""
        first = ""
        last = ""
        if self.me is not None:
            first = getattr(self.me, "first_name", "") or ""
            last = getattr(self.me, "last_name", "") or ""
        name = (first + " " + last).strip() or "سلف اتکر"
        # Edit 103: profile propagation lags 1-3 minutes, so the
        # drawn name showed 11:24 on an 11:25 panel summoned at
        # 11:26. When the name clock is on, redraw its suffix
        # with the CURRENT minute (same font rotation as the
        # tick) over the real base name — panel top clock, name
        # clock and bio clock can never disagree again.
        try:
            if clock_is_on() and self_is_on():
                base = strip_clock_suffix(name)
                hhmm = tehran_hhmm()
                if font_clock_is_on():
                    tz = datetime.timezone(
                        datetime.timedelta(seconds=TEHRAN_OFFSET))
                    hhmm = style_clock_digits(
                        hhmm, font_index_for_minute(
                            clock_font_selection(),
                            datetime.datetime.now(tz).minute))
                name = (base + " " + hhmm).strip()
        except Exception:
            pass
        return name

    def _panel_display_bio103(self, bio):
        """Edit 103: same current-minute redraw for the bio
        clock prefix (see _panel_display_name)."""
        if bio is None:
            return None
        try:
            if bio_clock_is_on() and self_is_on():
                base = strip_bio_clock_prefix(bio or "")
                hhmm = tehran_hhmm()
                if font_bio_clock_is_on():
                    tz = datetime.timezone(
                        datetime.timedelta(seconds=TEHRAN_OFFSET))
                    hhmm = style_clock_digits(
                        hhmm, font_index_for_minute(
                            bio_clock_font_selection(),
                            datetime.datetime.now(tz).minute))
                return (hhmm + " " + base).strip()
        except Exception:
            pass
        return bio

    def _panel_state_hash(self, name, bio, currencies, specs,
                          sub_value, color="purple"):
        """Edit 54 — cache key for the composed panel photo:
        minute bucket (the drawn clock) + everything drawn.
        Edit 56 — currencies come from the stable snapshot, so
        this key cannot alternate between two prices inside the
        snapshot window; رنگ پنل color is part of the key."""
        raw = json.dumps({
            "minute": int(time.time() // 60),
            "name": name, "bio": bio or "",
            "currencies": currencies, "specs": specs,
            "sub": sub_value, "self_on": self_is_on(),
            "uid": self.owner_id, "panel_color": color,
        }, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def _download_profile_photo_atomic(self, timeout=6):
        """Download the profile photo to a temp file and os.replace
        it over the cached one. Edit 62 ROOT CAUSE («گاهی پنل بدون
        عکس پروفایل»): the background refresh downloaded DIRECTLY
        over panel_profile_<uid>.jpg while a concurrent compose
        was reading it — a torn/half-written JPEG made
        Image.open fail and the placeholder letter was drawn
        instead of the real photo; the next summon (file complete
        by then) showed the photo again. Atomic replace means
        compose always reads a whole old or whole new file.
        Returns the cached path or None."""
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            path = os.path.join(
                CACHE_DIR, "panel_profile_%d.jpg" % self.owner_id)
            tmp = path + ".tmp%d" % int(time.time() * 1000)
            got = await asyncio.wait_for(
                self.client.download_profile_photo(
                    self.owner_id, file=tmp),
                timeout=timeout)
            if got and os.path.exists(tmp) \
                    and os.path.getsize(tmp) > 0:
                os.replace(tmp, path)
                self._profile_photo_cache = (path, time.time())
                return path
            try:
                os.remove(tmp)
            except OSError:
                pass
        except Exception as e:
            log("panel photo: profile download failed:", e)
        return None

    async def _panel_bg_refresh(self):
        """Background refresh for the NEXT summon: currency
        snapshot (Edit 56: refreshes ONLY past its 10-minute
        TTL, so it can no longer change the price between
        consecutive summons), ping, profile photo. Never blocks
        a summon. Edit 62: every leg is timeout-bounded (an
        unbounded download_profile_photo/measure_ping piled up
        refresh tasks behind a hung MTProto call)."""
        try:
            await asyncio.wait_for(
                asyncio.to_thread(fetch_currency_data, timeout=6),
                timeout=8)
        except Exception:
            pass
        try:
            ms = await asyncio.wait_for(self.measure_ping(),
                                        timeout=6)
            if ms is not None:
                self._last_ping_ms = ms
        except Exception:
            pass
        await self._download_profile_photo_atomic(timeout=8)

    def _remember_panel_file_id(self, file_id):
        if file_id:
            self._last_panel_file_id = str(file_id)
        return self._last_panel_file_id

    def _panel_photo_fallback(self, last_file_id, why):
        """Edit 62 — photo ALWAYS present: when a fresh compose/
        handoff fails or times out but a previous panel photo is
        known, summon THAT photo instead of the text article
        («گاهی پنل بدون عکس، دفعه بعد با عکس»). The stale clock
        on it beats no photo; the fresh photo the helper stores
        late (caption-tagged, see helper.handle_message) is what
        the NEXT summon shows. False only when no photo has ever
        been handed over."""
        if not last_file_id:
            return False
        # Edit 104: a stale-minute photo is NOT a fallback any
        # more — summoning it was the 11:24 panel at 11:36.
        # The caller then summons the fresh TEXT panel instead
        # (exactly one panel, current, replying to the command).
        if panel_photo_minute104(self.owner_id) != \
                int(time.time() // 60):
            log("panel photo: %s; last photo is stale-minute, "
                "not summoning it" % why)
            return False
        log("panel photo: %s; summoning last known photo" % why)
        try:
            # Edit 94: never overwrite a FRESHER stored photo
            # with the stale fallback id — the background
            # refresh may have landed between our read and this
            # write, and clobbering it froze the panel clock on
            # the old minute summon after summon.
            current = str(get_panel_state(self.owner_id).get(
                "panel_photo_file_id") or "")
            if not current or current == last_file_id:
                set_panel_state(self.owner_id,
                                panel_photo_file_id=last_file_id,
                                panel_photo_pending=0)
            else:
                self._remember_panel_file_id(current)
        except Exception:
            pass
        return True

    def _stamp_panel_photo_minute(self, minute=None):
        """Edit 94/103: record which minute the stored panel
        photo was COMPOSED in (not when the helper stored it or
        when an edit was attempted — stamping 'now' for an old
        photo froze the clock while claiming it was current)."""
        try:
            set_state(panel_key104(
                "panel_photo_minute", self.owner_id), str(
                int(minute) if minute is not None
                else int(time.time() // 60)))
        except Exception:
            pass

    async def _panel_photo_handoff(self, username,
                                   _background=False, fresh=False):
        # Edit 62 (Ali diagnosis: boxes ON = panel never comes,
        # boxes OFF = fast 98%): with مشخصات/نرخ ارز/بیوگرافی on,
        # the state hash changes constantly (ping/clock/prices),
        # so EVERY summon missed the photo cache and paid the
        # full compose+send+poll handoff — under OOM pressure
        # that never landed.  Stale-while-revalidate: if a panel
        # photo already exists, summon THAT instantly and refresh
        # compose/handoff in the background for the next پنل.
        # Only the first-ever summon waits.
        if not _background and not fresh:
            # Edit 63 (Ali: panel fast now, but FIRST summon
            # showed the old time/changes, second was fresh):
            # revalidate BEFORE summoning, bounded so speed
            # stays — compose is ~0.3s since the emoji-atlas
            # OOM fix, and the state-hash cache makes an
            # unchanged panel instant. Only if the fresh
            # handoff blows the budget do we summon the cached
            # photo (background refresh then lands for next).
            last = self._remember_panel_file_id(
                str(get_panel_state(self.owner_id).get(
                    "panel_photo_file_id") or ""))
            if last:
                # Edit 94 («ساعت عکس پنل و ساعت پروفایل اصلا
                # اپدیت نمیشه، فقط پنل جدید میاد»): Edit 93's
                # always-instant cached summon froze the drawn
                # clock — every پنل showed the OLD minute and the
                # background refresh only ever helped a NEXT
                # panel. Now: the cached photo's compose minute
                # is stamped (panel_photo_minute); same minute =
                # instant summon (Edit 93 speed kept), a NEW
                # minute = wait (bounded, shielded) for the fresh
                # photo so THIS panel shows the current clock.
                # If the fresh handoff blows the budget the cached
                # photo summons anyway and the SAME panel message
                # is edited in place when the fresh photo lands
                # (_panel_update_in_place, hooked after summon).
                if getattr(self, "_panel_refresh_task", None) is None \
                        or self._panel_refresh_task.done():
                    self._panel_refresh_task = asyncio.create_task(
                        self._panel_photo_handoff_slow(username))
                try:
                    photo_minute = panel_photo_minute104(
                        self.owner_id)
                except (TypeError, ValueError):
                    photo_minute = 0
                if photo_minute == int(time.time() // 60):
                    return self._panel_photo_fallback(
                        last, "cached same-minute, refresh in bg")
                try:
                    # Edit 100/103: 4.0s budget (stale minute waits
                    # for the fresh photo; same-minute is instant — «پنل دیر
                    # آپدیت میشه»); cached summons after that
                    # and _panel_update_in_place swaps the photo.
                    fresh_ok = await asyncio.wait_for(
                        asyncio.shield(self._panel_refresh_task),
                        timeout=4.0)
                except Exception:
                    fresh_ok = False
                if fresh_ok and panel_photo_minute104(
                        self.owner_id) == int(time.time() // 60):
                    now_id = str(get_panel_state(
                        self.owner_id).get(
                            "panel_photo_file_id") or "")
                    if now_id:
                        self._remember_panel_file_id(now_id)
                        return True
                # Edit 104: refresh did not land a current-minute
                # photo — one forced compose/handoff, then the
                # fresh text panel. Never the stale photo, and
                # no in-place second panel later.
                if await self._panel_photo_handoff_slow(username) \
                        and panel_photo_minute104(
                            self.owner_id) == int(
                                time.time() // 60):
                    return True
                return False
        return await self._panel_photo_handoff_slow(username)

    async def _panel_photo_handoff_slow(self, username,
                                        _retry104=False):
        """Compose the panel photo and hand it to the helper bot
        so the inline result can be a cached photo.

        Edit 62 reliability rewrite. Root causes of Ali's
        «پنل خیلی دیر میاد / چند بار باید بزنم / گاهی بدون عکس»:
        * send_file / inline steps had NO timeout — one hung
          MTProto call blocked the summon (and, via the shared
          state, every later پنل) indefinitely.
        * the composed file name was keyed only by state hash:
          two concurrent summons composed into / deleted the
          SAME path under each other.
        * file_id was blanked before sending and the poll then
          waited the full window; a helper busy in its serial
          update loop stored the file_id AFTER the wait, the
          finally-block cleared panel_photo_pending, and the
          helper then DROPPED the late photo — so the next
          summon repeated the whole slow failure.
        * any failure fell back to the TEXT panel even when a
          perfectly good previous photo existed.
        Now: every leg is bounded, the composed path is unique
        per summon, the photo is caption-tagged
        (panel-photo:<ts>) so the helper stores it whenever it
        processes it (no pending-flag race), we poll briefly
        for the NEW file_id and otherwise summon the last known
        photo. False (text article) only when no photo exists
        at all yet."""
        composed_path = None
        compose_done = False
        _compose_minute103 = int(time.time() // 60)
        sent = None
        pending_ts = 0
        last_file_id = self._remember_panel_file_id(
            str(get_panel_state(self.owner_id).get(
                "panel_photo_file_id") or ""))
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            profile_path = os.path.join(
                CACHE_DIR, "panel_profile_%d.jpg" % self.owner_id)
            have_profile = os.path.exists(profile_path) \
                and os.path.getsize(profile_path) > 0
            if not have_profile:
                profile_path = None

            async def _bio():
                if not panel_option_is_on("panel_opt_bio"):
                    return None
                try:
                    about = await asyncio.wait_for(
                        self._get_current_about(), timeout=3)
                except Exception:
                    return None
                return about if about and about.strip() else None

            async def _profile():
                if have_profile:
                    return profile_path
                # No cached photo yet: one bounded fetch; on
                # failure compose draws the fallback avatar
                # (placeholder circle + letter) — never empty.
                return await self._download_profile_photo_atomic(
                    timeout=3)

            async def _refresh():
                try:
                    await asyncio.wait_for(
                        self._refresh_me(), timeout=3)
                except Exception:
                    pass

            _r, bio, profile_path = await asyncio.gather(
                _refresh(), _bio(), _profile())
            bio = self._panel_display_bio103(bio)
            name = self._panel_display_name()
            sub_value = subscription_box_value(
                self.owner_id, get_account_row(self.owner_id))
            currencies = None
            selected = panel_currencies()
            if selected:
                # Edit 62: snapshot ONLY on the summon path — a
                # synchronous tgju fetch (boxes ON) stalled the
                # panel; _panel_bg_refresh keeps it fresh.
                data, _ts, _fresh = currency_snapshot()
                if data:
                    currencies = []
                    for key, fa, en, code, _f in CURRENCIES:
                        if key in selected and key in data:
                            currencies.append({
                                "key": key, "fa": fa, "en": en,
                                "code": code,
                                "price": data[key]["price"],
                                "change": data[key]["change"]})
                    currencies = currencies or None
            specs = None
            if panel_option_is_on("panel_opt_specs"):
                ms = self._last_ping_ms
                specs = [
                    ("ساعت", "روشن"
                     if get_state("clock_on", "0") == "1"
                     else "خاموش"),
                    ("ساعت بیو", "روشن"
                     if get_state("bio_clock_on", "0") == "1"
                     else "خاموش"),
                    ("پینگ", ("%dms" % ms) if ms is not None
                     else "—"),
                    ("وضعیت سلف", "روشن" if self_is_on()
                     else "خاموش"),
                    ("ریسنت", "روشن" if recent_is_on()
                     else "خاموش"),
                ]
            try:
                asyncio.create_task(self._panel_bg_refresh())
            except Exception:
                pass
            color = panel_color()
            state_hash = self._panel_state_hash(
                name, bio, currencies, specs, sub_value, color)
            cached = self._panel_photo_cache.get(state_hash)
            _cached_minute = (cached[2] if cached
                              and len(cached) > 2
                              else int(cached[1] // 60)
                              if cached else 0)
            if cached and cached[0] \
                    and _cached_minute == _compose_minute103 \
                    and time.time() - cached[1] < 120:
                self._remember_panel_file_id(cached[0])
                set_panel_state(
                    self.owner_id,
                    panel_photo_file_id=cached[0],
                    panel_photo_pending=0)
                # Edit 103: stamp the minute it was composed,
                # never 'now' for a cached photo.
                set_panel_photo_meta104(
                    self.owner_id, cached[0], _cached_minute,
                    ts=cached[1],
                    bot_id=int((get_helper(self.owner_id)
                                or {}).get("bot_id") or 0))
                return True
            # Unique per summon: concurrent composes/sends/deletes
            # can never clobber each other (Edit 62).
            composed_path = os.path.join(
                CACHE_DIR, "panel_home_%d_%s_%d.jpg"
                % (self.owner_id, state_hash[:10],
                   int(time.time() * 1000) % 100000000))
            try:
                composed = await asyncio.wait_for(
                    asyncio.to_thread(
                        compose_panel_image,
                        profile_path, name, composed_path,
                        sub_value=sub_value, user_id=self.owner_id,
                        self_on=self_is_on(), bio=bio,
                        currencies=currencies, specs=specs,
                        panel_color=color),
                    timeout=8)
            except Exception as e:
                log("panel photo: compose failed/slow:", e)
                composed = None
                # On timeout the compose thread may still be
                # writing the (unique) path: leave it for the
                # cache prune instead of deleting under it.
                compose_done = not isinstance(
                    e, asyncio.TimeoutError)
            else:
                compose_done = True
            if not composed:
                return self._panel_photo_fallback(
                    last_file_id, "compose failed")
            if int(time.time() // 60) != _compose_minute103 \
                    and not _retry104:
                # Minute flipped mid-compose: this photo is
                # already stale — recompose once, never send it.
                log("panel photo: minute flipped mid-compose, "
                    "recomposing")
                if composed_path and compose_done:
                    try:
                        os.remove(composed_path)
                    except OSError:
                        pass
                    composed_path = None
                return await self._panel_photo_handoff_slow(
                    username, _retry104=True)
            pending_ts = int(time.time() * 1000)
            # Keep the OLD file_id in state while sending: if we
            # time out below, the helper still answers with a
            # photo, never the text article.
            set_panel_state(self.owner_id,
                            panel_photo_pending=pending_ts)
            try:
                sent = await asyncio.wait_for(
                    self.client.send_file(
                        username, composed_path,
                        caption="panel-photo:%d:%d:%d" % (pending_ts, _compose_minute103, self.owner_id)),
                    timeout=10)
            except Exception as e:
                log("panel photo: send to helper failed:", e)
                return self._panel_photo_fallback(
                    last_file_id, "send failed")
            self._mark_own(sent)
            # Poll for the NEW file_id (different from the last
            # known one). Short when a fallback photo exists —
            # summoning fast with the previous photo beats
            # waiting; longer on the very first summon.
            wait = 6.0 if last_file_id else min(
                PANEL_PHOTO_WAIT_SECONDS, 8.0)
            deadline = time.time() + wait
            while time.time() < deadline:
                meta = panel_photo_meta104(self.owner_id) or {}
                file_id = str(meta.get("file_id") or "")
                if file_id and int(meta.get("minute") or 0) == \
                        _compose_minute103 and float(
                            meta.get("ts") or 0) * 1000 >= \
                        pending_ts - 1000:
                    self._remember_panel_file_id(file_id)
                    self._panel_photo_cache[state_hash] = (
                        file_id, time.time(), _compose_minute103)
                    if len(self._panel_photo_cache) > 2:  # Edit 101 memory
                        oldest = min(
                            self._panel_photo_cache.items(),
                            key=lambda kv: kv[1][1])[0]
                        self._panel_photo_cache.pop(oldest, None)
                    return True
                await asyncio.sleep(0.05)
            if last_file_id:
                # Helper may still store the fresh photo (caption
                # tag); it becomes the next summon's photo.
                return self._panel_photo_fallback(
                    last_file_id, "fresh photo not stored in time")
            log("panel photo: helper did not store a file_id in "
                "time, text fallback")
            return False
        except Exception as e:
            log("panel photo handoff failed:", e)
            return self._panel_photo_fallback(
                last_file_id, "handoff exception")
        finally:
            # Clear pending ONLY if it is still ours — clearing a
            # newer summon's flag made the helper drop its photo.
            try:
                state = get_panel_state(self.owner_id)
                if int(state.get("panel_photo_pending") or 0) \
                        == pending_ts:
                    set_panel_state(self.owner_id,
                                    panel_photo_pending=0)
            except Exception:
                pass
            if sent is not None:
                try:
                    await asyncio.wait_for(sent.delete(),
                                           timeout=3)
                except Exception:
                    pass
            if composed_path and compose_done:
                try:
                    os.remove(composed_path)
                except OSError:
                    pass

    def _client_connected(self):
        """True when the Telethon client can actually send.
        A client with no is_connected probe (legacy fakes) is
        assumed connected — its legs will tell. No client, or a
        probe that raises, is disconnected."""
        client = self.client
        if client is None:
            return False
        probe = getattr(client, "is_connected", None)
        if not callable(probe):
            return True
        try:
            return bool(probe())
        except Exception:
            return False

    async def _ensure_panel_connected(self):
        """Edit 77 — reconnect BEFORE summoning when the client
        dropped. The run loop only re-checks every 30s, and a
        پنل typed in that window failed every leg plus the text
        fallback («Cannot send requests while disconnected» —
        silence). Reconnects the EXISTING client object:
        client.connect() is idempotent and keeps the session,
        handlers and entity cache (a fresh connect_with_session
        client would lose the cache and make PeerUser-not-found
        worse, and must never race the lease/run loop). No
        client at all is the run loop's job (lease/backoff) —
        logged, False, never a second session from here.
        Bounded; never raises (cancellation aside)."""
        if self._client_connected():
            return True
        client = self.client
        if client is None:
            log("panel: no client to reconnect "
                "(run loop reconnect pending)")
            return False
        if getattr(self, "_panel_reconnect_lock", None) is None:
            self._panel_reconnect_lock = asyncio.Lock()
        lock = self._panel_reconnect_lock
        try:
            await asyncio.wait_for(
                lock.acquire(), timeout=PANEL_RECONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            return self._client_connected()
        try:
            if self._client_connected():
                return True
            connect = getattr(client, "connect", None)
            if not callable(connect):
                return False
            log("panel: client disconnected — reconnecting "
                "before summon")
            try:
                await asyncio.wait_for(
                    connect(), timeout=PANEL_RECONNECT_TIMEOUT)
            except Exception as e:
                log("panel: reconnect failed:", e)
                return False
            if not self._client_connected():
                log("panel: reconnect did not restore connection")
                return False
            # Prove the session answers (connect alone can
            # succeed into a dead auth); refresh `me` too.
            get_me = getattr(client, "get_me", None)
            if callable(get_me):
                try:
                    me = await asyncio.wait_for(
                        get_me(), timeout=PANEL_LEG_TIMEOUT)
                except Exception as e:
                    log("panel: get_me after reconnect failed:", e)
                    return not _panel_is_disconnected_error(e)
                if me is None:
                    log("panel: reconnected but not authorized")
                    return False
                self.me = me
            log("panel: reconnected")
            return True
        finally:
            if lock.locked():
                lock.release()

    def _usable_panel_entity(self, cand, chat_id=None):
        """`cand` as a peer Telethon can actually send to, or
        None. Usable = an access_hash-bearing InputPeerUser /
        InputPeerChannel, an InputPeerChat/InputPeerSelf (no
        hash needed), a User/Channel entity WITH its hash, or a
        basic-group Chat. A bare id, a PeerUser/PeerChannel and
        a hash-less InputPeer/entity are exactly the Edit 77
        «PeerUser not found» shape — NOT usable, resolve on.
        An id+access_hash carrier is normalized to its
        InputPeer form."""
        if cand is None or isinstance(cand, bool):
            return None
        if isinstance(cand, str):
            return cand or None
        if isinstance(cand, int):
            return None
        name = type(cand).__name__
        if name in ("InputPeerSelf", "InputPeerChat"):
            return cand
        if name == "PeerChat":
            try:
                return InputPeerChat(int(cand.chat_id))
            except Exception:
                return cand
        if name.endswith("Empty"):
            return None
        ah = getattr(cand, "access_hash", None)
        if ah:
            uid = getattr(cand, "user_id", None)
            chid = getattr(cand, "channel_id", None)
            try:
                if name == "InputPeerUser":
                    return cand
                if name == "InputPeerChannel":
                    return cand
                if uid:
                    return InputPeerUser(int(uid), int(ah))
                if chid:
                    return InputPeerChannel(int(chid), int(ah))
            except Exception:
                return None
            if getattr(cand, "id", None):
                return cand  # User/Channel entity with its hash
            return None
        if name == "Chat" and getattr(cand, "id", None):
            return cand  # basic group: no access_hash exists
        return None

    async def _resolve_entity_in_dialogs(self, cid):
        """Edit 77 — last resolve leg: search the dialog list
        for chat_id. A dialog carries the entity WITH its
        access_hash (and iterating populates Telethon's entity
        cache, so the retry's get_input_entity hits too).
        Bounded; None when not found / unavailable."""
        iter_dialogs = getattr(self.client, "iter_dialogs", None)
        if not callable(iter_dialogs):
            return None

        async def _search():
            result = iter_dialogs(limit=PANEL_DIALOGS_LIMIT)
            if not hasattr(result, "__aiter__"):
                result = await result
            async for dialog in result:
                try:
                    if int(getattr(dialog, "id", 0) or 0) != cid:
                        continue
                except (TypeError, ValueError):
                    continue
                for cand in (getattr(dialog, "input_entity", None),
                             getattr(dialog, "entity", None)):
                    usable = self._usable_panel_entity(cand, cid)
                    if usable is not None:
                        return usable
                return (getattr(dialog, "entity", None)
                        or getattr(dialog, "input_entity", None))
            return None

        try:
            return await asyncio.wait_for(
                _search(), timeout=PANEL_LEG_TIMEOUT)
        except Exception as e:
            log("panel: dialogs entity search failed:", e)
            if _panel_is_disconnected_error(e):
                self._panel_last_fail = "disconnected"
            return None

    async def _resolve_chat_entity(self, chat_id, hint=None,
                                   deep=False):
        """The entity to click/delete in chat_id. Edit 48 — a bare
        positive id (a NEW private chat) does not resolve in
        Telethon until the peer is cached, so the first پنل in a
        new PV failed the click and fell back to the text panel;
        the second worked. Edit 77 — the hint is only trusted
        when it carries an access_hash (a PeerUser/hash-less
        peer is the «PeerUser not found» failure itself), then
        get_input_entity (cache/session, hash-bearing) ->
        get_entity (by id, ALL chat kinds — groups/channels
        used to skip resolving entirely) ->, when deep (the
        پنل summon), a dialogs search. Every leg bounded
        (Edit 70). The raw id / original hint remains the last
        resort, exactly as before, so no caller regresses."""
        usable = self._usable_panel_entity(hint, chat_id)
        if usable is not None:
            return usable
        try:
            cid = int(chat_id)
        except (TypeError, ValueError):
            return hint if hint is not None else chat_id
        if cid == self.owner_id:
            return "me"
        if not cid or self.client is None:
            if deep and self.client is None:
                self._panel_last_fail = "disconnected"
            return hint if hint is not None else cid
        if deep and not self._client_connected():
            await self._ensure_panel_connected()
            if not self._client_connected():
                self._panel_last_fail = "disconnected"
                return hint if hint is not None else cid
        for label in ("get_input_entity", "get_entity"):
            fn = getattr(self.client, label, None)
            if not callable(fn):
                continue
            try:
                got = await asyncio.wait_for(
                    fn(cid), timeout=PANEL_LEG_TIMEOUT)
            except Exception as e:
                log("panel: chat entity %s failed for %s:"
                    % (label, cid), e)
                if _panel_is_disconnected_error(e):
                    if deep:
                        self._panel_last_fail = "disconnected"
                    break  # dialogs would fail the same way
                continue
            usable = self._usable_panel_entity(got, cid)
            if usable is not None:
                return usable
            # A hash-less entity does not beat the raw id (it
            # is the PeerUser failure shape) — keep resolving.
        if deep and self._panel_last_fail != "disconnected":
            found = await self._resolve_entity_in_dialogs(cid)
            if found is not None:
                return found
            if not self._panel_last_fail:
                self._panel_last_fail = "entity"
                log("panel: chat entity unresolved for %s "
                    "(get_input_entity/get_entity/dialogs)" % cid)
        return hint if hint is not None else cid

    def _new_panel_token(self):
        """A per-panel-instance token embedded in the swap/close
        callbacks (Edit 48): an inline callback carries no
        chat/message ids, and the single recorded state row is
        overwritten by every later summon — tapping an OLD panel
        used to delete the NEWER panel's message and leave the
        tapped photo up next to the menu. The token maps back to
        exactly the tapped panel."""
        import secrets

        token = secrets.token_hex(4)
        set_state(panel_key104(
            "panel_pending_token", self.owner_id), token)
        return token

    def _store_panel_instance(self, token, chat_id, msg_id, kind):
        if not token:
            return
        try:
            data = panel_instances104(self.owner_id)
        except Exception:
            data = {}
        data[token] = {"chat_id": int(chat_id or 0),
                       "message_id": int(msg_id or 0),
                       "kind": kind, "ts": int(time.time()),
                       "last_tap": int(time.time())}
        # Prune: keep the newest 20, drop anything over a week old.
        items = sorted(data.items(),
                       key=lambda kv: kv[1].get("ts", 0), reverse=True)
        data = {k: v for k, v in items[:20]
                if time.time() - v.get("ts", 0) < 7 * 86400}
        set_state(panel_key104(
            "panel_instances", self.owner_id),
            json.dumps(data))

    async def _find_panel_message(self, chat_id, cmd_id=0,
                                  entity=None):
        """Edit 104: the panel THIS summon landed — newest
        via-helper message after the command (replying to it
        when reply_to was used), never any older panel."""
        helper = get_helper(self.owner_id) or {}
        bot_id = int(helper.get("bot_id") or 0)
        try:
            if entity is None:
                entity = await self._resolve_chat_entity(chat_id)
            msgs = await asyncio.wait_for(
                self.client.get_messages(entity, limit=20),
                timeout=PANEL_LEG_TIMEOUT)
        except Exception as e:
            log("panel: landed lookup failed:", e)
            return None
        best = None
        for m in msgs or []:
            if m is None:
                continue
            via = getattr(m, "via_bot_id", None)
            if bot_id and not (via and int(via) == bot_id):
                continue
            mid = int(getattr(m, "id", 0) or 0)
            if cmd_id and mid <= int(cmd_id):
                continue
            text = str(getattr(m, "text", "") or
                       getattr(m, "message", "") or "")
            if "پنل باز شد" not in text and \
                    "گزینه‌های سلف" not in text:
                continue
            if best is None or mid > int(
                    getattr(best, "id", 0) or 0):
                best = m
        return best

    async def _find_panel_message_id(self, chat_id, cmd_id=0):
        m = await self._find_panel_message(chat_id, cmd_id)
        return int(getattr(m, "id", 0) or 0) if m else 0

    @staticmethod
    def _panel_click_not_sent104(e):
        """True only for explicit server rejections that prove
        the click did NOT land (safe to retry / fall back).
        Timeout/disconnected/network errors are ambiguous:
        the panel may already be in the chat."""
        name = type(e).__name__
        text = str(e or "").lower()
        if name in ("ReplyToInvalidError", "MessageIdInvalidError",
                    "ChatWriteForbiddenError", "PeerIdInvalidError",
                    "UserBannedInChannelError", "FloodWaitError",
                    "BotInlineDisabledError", "QueryIdInvalidError",
                    "InlineResultExpiredError",
                    "MessageAuthorRequiredError"):
            return True
        return any(k in text for k in (
            "reply message not found", "reply_to_msg_id_invalid",
            "replytoinvalid", "messageidinvalid",
            "chatwriteforbidden", "peeridinvalid",
            "queryidinvalid", "floodwait",
            "message_id_invalid", "chat_write_forbidden",
            "peer_id_invalid", "query_id_invalid"))

    async def _summon_inline(self, chat_id, query, want_id, hint=None,
                             reply_to=None, file_id=None,
                             minute=0, kind=None):
        """inline_query the helper and click the result into
        chat_id EXACTLY ONCE. Edit 104: unique summon id +
        exact file_id/token record (helper answers that record
        only); pre-click failures retry the QUERY (safe), a
        click is never repeated unless Telegram explicitly
        rejected it as not-sent; ambiguous click outcomes are
        verified in chat history instead of re-clicking (the
        duplicate-panel bug). Returns (clicked, token)."""
        import secrets
        helper = get_helper(self.owner_id)
        username = (helper or {}).get("username") or ""
        token = self._new_panel_token()
        self._panel_click_attempted104 = False
        self._panel_click_ambiguous104 = False
        self._last_summon_kind104 = kind or (
            "photo" if want_id == "panel" else "menu")
        if not username:
            self._panel_last_fail = "no_helper"
            return False, token
        if self.client is None:
            self._panel_last_fail = "disconnected"
            log("helper summon: no client (disconnected)")
            return False, token
        await self._ensure_panel_connected()
        entity = await self._resolve_chat_entity(
            chat_id, hint, deep=True)
        summon_id = secrets.token_hex(6)
        exact_query = query
        if query in ("پنل", "گزینه ها"):
            exact_query = "%s:%s" % (query, summon_id)
            panel_summon_record104(
                self.owner_id, summon_id, token,
                file_id if file_id is not None
                else getattr(self, "_last_panel_file_id", ""),
                minute or panel_photo_minute104(self.owner_id),
                chat_id=chat_id, cmd_id=int(reply_to or 0),
                kind=self._last_summon_kind104)
        target = None
        for attempt in range(3):
            try:
                results = await asyncio.wait_for(
                    self.client.inline_query(
                        username, exact_query, entity=entity),
                    timeout=10)
            except Exception as e:
                self._panel_last_fail = _panel_fail_reason(e)
                log("helper summon: inline query failed (%s): %s"
                    % (self._panel_last_fail,
                       _err_detail101(e)))
                if attempt < 2 and self._panel_last_fail in (
                        "disconnected", "entity", "error"):
                    await self._ensure_panel_connected()
                    await asyncio.sleep(0.6)
                    continue
                return False, token
            for r in results or []:
                rid = getattr(getattr(r, "result", None),
                              "id", None)
                if rid == want_id or (
                        want_id == "panel"
                        and rid == "panel-text"):
                    target = r
                    self._last_summon_kind104 = (
                        "text" if rid == "panel-text"
                        else self._last_summon_kind104)
                    break
            if target is not None:
                break
            self._panel_last_fail = "no_result"
            log("helper summon: no %s result from @%s "
                "(attempt %d)" % (want_id, username, attempt + 1))
            if attempt < 2:
                # Helper busy/not yet polling: refresh the
                # record ts and re-query — nothing clicked yet.
                if query in ("پنل", "گزینه ها"):
                    panel_summon_record104(
                        self.owner_id, summon_id, token,
                        file_id if file_id is not None
                        else getattr(self, "_last_panel_file_id", ""),
                        minute or panel_photo_minute104(
                            self.owner_id),
                        chat_id=chat_id,
                        cmd_id=int(reply_to or 0),
                        kind=self._last_summon_kind104)
                await asyncio.sleep(0.8)
        if target is None:
            return False, token

        async def _verify_landed():
            for _ in range(6):
                m = await self._find_panel_message(
                    chat_id, int(reply_to or 0), entity=entity)
                if m is not None:
                    return m
                await asyncio.sleep(0.5)
            return None

        # THE click. reply_to first (Ali's ask); bare retry
        # ONLY on an explicit not-sent reply rejection.
        for bare in (False, True):
            if bare and not reply_to:
                break
            self._panel_click_attempted104 = True
            try:
                clicked = await asyncio.wait_for(
                    target.click(
                        entity,
                        reply_to=None if bare else (
                            int(reply_to) if reply_to
                            else None)),
                    timeout=10)
            except Exception as e:
                if reply_to and not bare and \
                        self._panel_click_not_sent104(e):
                    log("helper summon: reply explicitly "
                        "rejected (%s), one bare click"
                        % _err_detail101(e))
                    continue
                # Ambiguous: verify, never re-click.
                landed = await _verify_landed()
                if landed is not None:
                    log("helper summon: click error but panel "
                        "landed (msg %s)"
                        % getattr(landed, "id", 0))
                    self._panel_last_fail = ""
                    return landed, token
                self._panel_click_ambiguous104 = True
                self._panel_last_fail = "ambiguous"
                log("helper summon: click outcome ambiguous "
                    "(%s) — not retrying, no duplicate"
                    % _err_detail101(e))
                return False, token
            if clicked is not None:
                return clicked, token
            # click() echoed nothing: verify in history.
            landed = await _verify_landed()
            if landed is not None:
                return landed, token
            self._panel_click_ambiguous104 = True
            self._panel_last_fail = "ambiguous"
            log("helper summon: click echoed nothing and no "
                "panel found — not retrying")
            return False, token
        return False, token

    # ----- Edit 53: helper answers INLINE, in the same chat -----
    # Root cause of Ali's «هلپر توی پیوی بات پیام میده»: Edit 52
    # sent helper answers with Bot API sendMessage(chat_id=...).
    # In Saved Messages chat_id IS the owner's id, so the bot
    # messaged the owner's PV with the bot; in a PV chat_id is
    # the OTHER user (bot messages them / fails); in a group the
    # bot is not a member of, it fails outright. پنل never had
    # this bug because it is summoned INLINE (inline_query +
    # click by the self account). Edit 53 generalizes that:
    # EVERY helper-sent message goes through _helper_inline_send
    # — the payload is parked in state (inline_outbox), the self
    # inline-queries the helper with "msg:<token>", the helper
    # answers that exact text/keyboard as an inline result, and
    # the self clicks it into THIS chat. Bot API sendMessage to
    # a chat_id is never used for answers again (no PV leak is
    # possible: the message is created by the click, in-chat).
    def _inline_outbox_put(self, payload):
        import secrets

        token = secrets.token_hex(6)
        try:
            data = json.loads(get_state("inline_outbox", "") or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        now = int(time.time())
        data = {k: v for k, v in data.items()
                if now - int((v or {}).get("ts") or 0) < 300}
        payload = dict(payload, ts=now)
        data[token] = payload
        # Keep only the newest 20 parked payloads.
        items = sorted(data.items(),
                       key=lambda kv: kv[1].get("ts", 0),
                       reverse=True)[:20]
        set_state("inline_outbox",
                  json.dumps(dict(items), ensure_ascii=False))
        return token

    async def _helper_inline_send(self, chat_id, text=None,
                                  keyboard=None, reply_to=None,
                                  register=None, photo_url=None,
                                  caption=None, hint=None,
                                  file_id=None, kind=None):
        """Send one helper message INTO chat_id via inline summon
        (the پنل mechanism). Returns {'chat_id','msg_id',
        'inline_message_id','token'} or None on failure (caller
        falls back to the self in the SAME chat — never bot PV).

        register='hreg:<flow>:<token>' — when the keyboard carries
        that button and the message must be EDITED later (delete
        progress, counter, autoclicker checklist, cleanup scan):
        the self immediately clicks its own button once; the
        helper records the callback's inline_message_id in state
        (inline_reg_<flow>_<token>) and answers silently. A later
        real tap on the same button runs the flow's stop action
        (helper side, >5s after registration)."""
        if not self._helper_connected() or not self.client:
            return None
        chat_id = int(chat_id or 0)
        if not chat_id:
            return None
        helper = get_helper(self.owner_id) or {}
        username = helper.get("username") or ""
        if not username:
            return None
        token = self._inline_outbox_put({
            "text": text or "", "keyboard": keyboard or [],
            "photo_url": photo_url or "",
            "caption": caption or "",
            "file_id": file_id or "",
            "kind": kind or "",
        })
        entity = await self._resolve_chat_entity(chat_id, hint)
        try:
            # Edit 62: bounded — پینگ after پنل hung here when the
            # helper was busy; the caller must get None (and fall
            # back in the same chat), never wait forever.
            results = await asyncio.wait_for(
                self.client.inline_query(
                    username, "msg:" + token, entity=entity),
                timeout=8)
        except Exception as e:
            log("helper inline send: query failed: %s" % _err_detail101(e))
            return None
        if not results:
            log("helper inline send: no results from @%s" % username)
            return None
        target = None
        for r in results:
            if getattr(getattr(r, "result", None), "id", None) == "msg":
                target = r
                break
        if target is None:
            # Never click a different result (e.g. the panel) —
            # the outbox article is the only correct one.
            log("helper inline send: no msg result from @%s"
                % username)
            return None
        try:
            clicked = await asyncio.wait_for(
                target.click(
                    entity,
                    reply_to=int(reply_to) if reply_to else None),
                timeout=8)
        except Exception as e:
            log("helper inline send: click failed: %s" % _err_detail101(e))
            return None
        msg_id = int(getattr(clicked, "id", 0) or 0)
        if not msg_id:
            msg_id = await self._find_panel_message_id(chat_id)
            if msg_id:
                try:
                    clicked = await self.client.get_messages(
                        entity, ids=msg_id)
                except Exception:
                    clicked = None
        if msg_id:
            self._mark_own_id(chat_id, msg_id)
        out = {"chat_id": chat_id, "msg_id": msg_id,
               "inline_message_id": "", "token": token}
        if register and clicked is not None and msg_id:
            out["inline_message_id"] = \
                await self._register_inline_message(
                    clicked, register)
        return out

    async def _register_inline_message(self, clicked, register):
        """Click our own progress button once so the helper learns
        this message's inline_message_id (see _helper_inline_send).
        Returns the id or '' (edits then fall back gracefully)."""
        parts = str(register).split(":")
        if len(parts) != 3 or parts[0] != "hreg":
            return ""
        key = "inline_reg_%s_%s" % (parts[1], parts[2])
        set_state(key, "")
        try:
            await asyncio.wait_for(
                clicked.click(data=str(register).encode()),
                timeout=5)
        except Exception as e:
            log("helper inline register click failed:", e)
            return ""
        deadline = time.time() + 4.0
        while time.time() < deadline:
            value = get_state(key, "")
            if value:
                # Edit 54 ROOT CAUSE: the helper stores JSON
                # {inline_message_id, chat_id, msg_id, ts}; the
                # old code returned the whole blob as the id, so
                # every edit with it was rejected by Telegram
                # (counter/proxy/autoclicker progress frozen).
                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, dict):
                        return str(parsed.get(
                            "inline_message_id") or "")
                except Exception:
                    pass
                return value  # legacy plain-string form
            await asyncio.sleep(0.15)
        log("helper inline register: no inline_message_id for", key)
        return ""

    def _helper_inline_edit(self, inline_message_id, text,
                            keyboard=None, caption=False):
        """Edit a helper inline message by its inline_message_id.
        True when Telegram accepted. Never sends anywhere else.
        Edit 61: «message is not modified» is SUCCESS (the old
        code counted it as failure, so the autoclicker resent a
        duplicate checklist with a live stale لغو button); a
        429 flood-wait is retried once after retry_after
        (capped); every real rejection logs its description —
        silent edit failure was undebuggable."""
        if not inline_message_id:
            return False
        data = {"inline_message_id": inline_message_id,
                "parse_mode": "HTML"}
        data["caption" if caption else "text"] = text
        if keyboard is not None:
            data["reply_markup"] = {"inline_keyboard": keyboard}
        method = ("editMessageCaption" if caption
                  else "editMessageText")
        for attempt in range(2):
            try:
                res = self.helper_api(method, data)
            except Exception as e:
                log("helper inline edit failed:", e)
                return False
            if res and res.get("ok"):
                return True
            desc = str((res or {}).get("description") or "")
            if "not modified" in desc.lower():
                return True
            retry_after = int(((res or {}).get("parameters")
                               or {}).get("retry_after") or 0)
            if attempt == 0 and (retry_after
                                 or (res or {}).get(
                                     "error_code") == 429):
                wait = min(max(retry_after, 1), 5)
                log("helper inline edit flood-wait %ss; retrying"
                    % wait)
                time.sleep(wait)
                continue
            log("helper inline edit rejected: %s"
                % (desc or res))
            return False
        return False

    async def _record_panel(self, kind, page, chat_id, clicked,
                            token=""):
        """Record the panel identity after a summon/swap. Edit 48 —
        the recorded chat/message are ALWAYS this panel's (found
        via history when click() echoes nothing; 0 when truly
        unknown) — stale ids from an earlier panel are never left
        behind for a later delete to hit."""
        try:
            msg_id = getattr(clicked, "id", None)
            rec_chat = getattr(clicked, "chat_id", None) or chat_id
            if not isinstance(rec_chat, int):
                rec_chat = chat_id
            if not msg_id:
                msg_id = await self._find_panel_message_id(chat_id)
            running = (
                self._panel_spam_task is not None
                and not self._panel_spam_task.done()
            )
            set_panel_state(
                self.owner_id, page=page, panel_kind=kind,
                inline_message_id="", awaiting="",
                panel_chat_id=int(rec_chat or 0),
                panel_message_id=int(msg_id or 0))
            self._store_panel_instance(token, rec_chat, msg_id, kind)
            if panel_pending_token104(self.owner_id) == token:
                set_state(panel_key104(
                    "panel_pending_token", self.owner_id), "")
            if not running:
                clear_panel_spam(self.owner_id)
        except Exception as e:
            log("helper summon: panel record failed:", e)

    async def summon_helper_panel(self, event):
        """Edit 62 — a typed پنل is NEVER eaten. Edit 54 deduped
        concurrent summons in a chat by sharing ONE task: while a
        slow summon ran, every extra پنل silently awaited the
        same task and produced nothing of its own (and shared its
        failure) — «باید چند بار پنل بزنم». Now a repeat QUEUES
        behind the in-flight summon and then summons fresh, so
        each command deterministically yields its own panel.
        Summons are also serialized per account (single-slot
        photo/token state); پینگ does not take this lock and
        answers immediately during a compose."""
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        self._panel_last_summon103 = time.time()  # Edit 103
        try:
            set_state("panel_last_summon103",
                      str(int(time.time())))
        except Exception:
            pass
        log("panel: پنل received (chat=%s uid=%s connected=%s)"
            % (chat_id, self.owner_id, self._client_connected()))
        # Edit 104: same command delivered twice (handler
        # re-register / duplicate update) = ONE panel.
        _cmd104 = int(getattr(getattr(event, "message", None),
                              "id", 0) or 0)
        _key104 = (chat_id, _cmd104)
        if _cmd104:
            _dup = self._panel_cmd_tasks104.get(_key104)
            if _dup is not None:
                log("panel: duplicate پنل command ignored "
                    "(chat=%s cmd=%s)" % _key104)
                try:
                    return await asyncio.shield(_dup)
                except Exception:
                    return True
        prev = self._panel_summon_tasks.get(chat_id)
        if prev is not None and not prev.done():
            async def _chained(prev=prev, event=event):
                try:
                    # Edit 70: never queue behind a hung summon
                    # forever — the prev summon has its own
                    # deadline, and this wait is bounded too.
                    await asyncio.wait_for(
                        asyncio.shield(prev),
                        timeout=PANEL_SUMMON_TIMEOUT)
                except Exception:
                    pass
                return await self._summon_locked(event)
            task = asyncio.ensure_future(_chained())
        else:
            task = asyncio.ensure_future(self._summon_locked(event))
        self._panel_summon_tasks[chat_id] = task
        if _cmd104:
            self._panel_cmd_tasks104[_key104] = task
            if len(self._panel_cmd_tasks104) > 50:
                for _k in list(self._panel_cmd_tasks104)[:25]:
                    self._panel_cmd_tasks104.pop(_k, None)
        try:
            # Edit 70: overall deadline. A hung leg used to eat
            # this پنل and every later one queued behind it
            # (پینگ worked — it takes no lock). On timeout the
            # summon task is cancelled (releasing the lock) and
            # False makes dispatch send the text panel.
            # Edit 104: shield — cancelling a summon mid-click
            # and sending the text fallback was a duplicate
            # panel factory. Internal legs are bounded; wait
            # for the one summon to finish.
            try:
                _ok72 = await asyncio.wait_for(
                    asyncio.shield(task),
                    timeout=PANEL_SUMMON_TIMEOUT)
            except asyncio.TimeoutError:
                log("helper summon: پنل slow (>%ss), waiting "
                    "for the single summon, no fallback panel"
                    % PANEL_SUMMON_TIMEOUT)
                _ok72 = await asyncio.shield(task)
            log("panel: پنل answered ok=%s (chat=%s)"
                % (_ok72, chat_id))
            return _ok72
        except Exception as e:
            # Edit 77: a summon exception must become False
            # (dispatch/mini-app then answer with the text
            # fallback / a message), never propagate into
            # silence — the «panel failed ConnectionError…»
            # log line was exactly this escaping.
            self._panel_last_fail = _panel_fail_reason(e)
            log("helper summon: پنل failed (%s), text fallback:"
                % self._panel_last_fail, e)
            return False
        finally:
            if self._panel_summon_tasks.get(chat_id) is task:
                self._panel_summon_tasks.pop(chat_id, None)

    def _get_summon_lock(self):
        if self._panel_summon_lock is None:
            self._panel_summon_lock = asyncio.Lock()
        return self._panel_summon_lock

    async def _acquire_summon_lock(self):
        """Edit 70 — bounded summon-lock acquire. Returns True
        when held (caller MUST _release_summon_lock). A holder
        older than PANEL_LOCK_WAIT is stale/hung (a swap or
        summon stuck in an unbounded leg): cancel it and retry
        once, so one wedged panel action can never eat every
        later پنل. False = still locked; caller falls back
        (text panel / keep current panel), never silence."""
        lock = self._get_summon_lock()
        for attempt in range(2):
            try:
                await asyncio.wait_for(
                    lock.acquire(), timeout=PANEL_LOCK_WAIT)
            except asyncio.TimeoutError:
                holder = getattr(self, "_summon_lock_holder",
                                 None)
                age = time.time() - float(getattr(
                    self, "_summon_lock_since", 0) or 0)
                if attempt == 0 and holder is not None \
                        and not holder.done() \
                        and not getattr(
                            self,
                            "_panel_click_attempted104", False) \
                        and holder is not asyncio.current_task():
                    log("helper summon: cancelling stale lock "
                        "holder (held %ss)" % int(age))
                    holder.cancel()
                    continue
                log("helper summon: lock still held after %ss"
                    % PANEL_LOCK_WAIT)
                return False
            self._summon_lock_holder = asyncio.current_task()
            self._summon_lock_since = time.time()
            return True
        return False

    def _release_summon_lock(self):
        if getattr(self, "_summon_lock_holder", None) \
                is asyncio.current_task():
            self._summon_lock_holder = None
            self._summon_lock_since = 0.0
        lock = self._get_summon_lock()
        if lock.locked():
            lock.release()

    async def _summon_locked(self, event):
        # Edit 77: reconnect BEFORE the summon when the client
        # dropped (the 30s run-loop check left a window where
        # پنل + its text fallback both died disconnected).
        # Before the lock, so a slow reconnect cannot make a
        # second پنل cancel this one as a stale lock holder;
        # the reconnect lock serializes concurrent reconnects.
        # A failed reconnect still attempts the summon — its
        # legs fail fast, the retry below reconnects again, and
        # dispatch answers with the text panel either way.
        await self._ensure_panel_connected()
        if not await self._acquire_summon_lock():
            return False
        try:
            self._panel_summon_retry = False
            if await self._summon_helper_panel_once(event):
                return True
            # Retry ONCE on the two log-evidenced failures:
            # disconnected (request never sent) and entity
            # resolve (PeerUser not found; the reconnect +
            # dialogs search on the second pass populate the
            # cache). No retry on no-helper/no-result/timeout
            # — a click timeout may already have landed.
            reason = getattr(self, "_panel_last_fail", "")
            if reason not in ("disconnected", "entity") \
                    and not self._client_connected() \
                    and self.client is not None:
                reason = "disconnected"
            # Edit 104: retry ONLY pre-click failures. Any
            # click attempt (landed, ambiguous, or explicitly
            # rejected-and-bare-retried inside _summon_inline)
            # is final — retrying it sent the second panel.
            if getattr(self, "_panel_click_attempted104",
                       False) or reason in (
                           "timeout", "ambiguous"):
                # Ambiguous = panel may have landed: report
                # success so dispatch sends no text duplicate.
                return reason == "ambiguous"
            log("panel: summon failed (%s) — reconnecting and "
                "retrying once" % reason)
            await self._ensure_panel_connected()
            self._panel_summon_retry = True
            try:
                return await self._summon_helper_panel_once(event)
            finally:
                self._panel_summon_retry = False
        finally:
            self._release_summon_lock()

    async def _summon_helper_panel_once(self, event):
        """Edit 41 — summon the helper bot's panel into THIS chat
        via inline mode: inline_query the helper, click the panel
        result into event.chat_id. The clicked result is delivered
        as the BOT's message (gradient + working buttons) — the
        self never sends its own panel text anymore. Inline queries
        do NOT need /start: the click is user-initiated, so the
        panel lands even when the helper was never /started (inline
        mode itself must be enabled in BotFather — /setinline).
        Edit 46 — before the query, the composed PHOTO is handed to
        the helper (_panel_photo_handoff); with a fresh file_id the
        helper answers with the cached photo + the three home
        buttons, without one it answers with the text article.
        panel_kind records which one was clicked, so every later
        edit uses editMessageCaption (photo) or editMessageText
        (text). Returns True when the panel was clicked into the
        chat; False (with a log line naming the failure) on any
        failure, so the caller can fall back to the text panel."""
        self._panel_last_fail = ""
        helper = get_helper(self.owner_id)
        username = (helper or {}).get("username") or ""
        if not username and (helper or {}).get("token"):
            # Edit 88: a synced/reset helper row can carry the
            # token with an EMPTY username — polling works but
            # summon declared no_helper and پنل never came.
            # Resolve via getMe and persist it.
            try:
                me = await asyncio.wait_for(asyncio.to_thread(
                    _helper_bot_api, helper["token"], "getMe", {}),
                    timeout=10)
                username = str(((me or {}).get("result") or {})
                               .get("username") or "")
                if username:
                    set_helper_row(helper["token"],
                                   helper.get("bot_id"), username,
                                   user_id=self.owner_id)
                    log("panel: helper username resolved @%s"
                        % username)
            except Exception as e:
                log("panel: helper username resolve failed:", e)
        if not username:
            self._panel_last_fail = "no_helper"
            return False
        if getattr(self, "_panel_summon_retry", False) \
                or not self._client_connected():
            # Edit 77: the retry (and a still-disconnected
            # attempt) reuses the last known panel photo —
            # re-paying compose+send+poll would eat the summon
            # deadline, and send_file cannot work disconnected
            # anyway. No known photo = text article, as before.
            try:
                photo_ready = bool(self._remember_panel_file_id(
                    str(get_panel_state(self.owner_id).get(
                        "panel_photo_file_id") or ""))) \
                    and panel_photo_minute104(
                        self.owner_id) == int(time.time() // 60)
            except Exception as e:
                log("panel: last-photo reuse failed:", e)
                photo_ready = False
        else:
            photo_ready = await self._panel_photo_handoff(username)
        hint = None
        get_input = getattr(event, "get_input_chat", None)
        if get_input is not None:
            try:
                # Edit 70: bounded — this leg had no timeout
                # and sat inside the summon lock.
                hint = await asyncio.wait_for(
                    get_input(), timeout=PANEL_LEG_TIMEOUT)
            except Exception as e:
                hint = None
                reason = _panel_fail_reason(e)
                if reason in ("disconnected", "entity"):
                    self._panel_last_fail = reason
        if hint is None:
            # Edit 77: the message's own peer/input_chat may
            # carry the access_hash get_input_chat missed;
            # _resolve_chat_entity only trusts hash-bearing
            # hints, so a bare PeerUser here is harmless.
            try:
                msg = getattr(event, "message", None)
                for cand in (getattr(msg, "input_chat", None),
                             getattr(msg, "_input_chat", None),
                             getattr(event, "chat", None),
                             getattr(msg, "peer_id", None)):
                    if cand is not None:
                        hint = cand
                        break
            except Exception:
                hint = None
        _cmd_id103 = int(getattr(
            getattr(event, "message", None), "id", 0) or 0)
        _file104 = self._last_panel_file_id if photo_ready else ""
        _minute104 = panel_photo_minute104(self.owner_id) \
            if photo_ready else int(time.time() // 60)
        clicked, token = await self._summon_inline(
            event.chat_id, "پنل", "panel", hint=hint,
            reply_to=_cmd_id103 or None,
            file_id=_file104, minute=_minute104,
            kind="photo" if photo_ready else "text")
        if clicked is False and not getattr(
                self, "_panel_click_attempted104", False) \
                and (helper or {}).get("token"):
            # Edit 88/104: helper not answering pre-click (stale
            # webhook): clear webhook ONCE and re-query. The
            # photo is NOT cleared (exact record; clearing it
            # caused text/stale flips) and no click happened,
            # so this cannot duplicate.
            try:
                await asyncio.wait_for(asyncio.to_thread(
                    _helper_bot_api, helper["token"],
                    "deleteWebhook", {"drop_pending_updates": False}),
                    timeout=10)
            except Exception:
                pass
            log("panel: pre-click failure (%s) — webhook "
                "cleared, one re-query" % self._panel_last_fail)
            await asyncio.sleep(0.8)
            clicked, token = await self._summon_inline(
                event.chat_id, "پنل", "panel", hint=hint,
                reply_to=_cmd_id103 or None,
                file_id=_file104, minute=_minute104,
                kind="photo" if photo_ready else "text")
        if clicked is False:
            if not self._panel_last_fail:
                self._panel_last_fail = "error"
            return False
        self._panel_last_fail = ""
        _kind104 = getattr(self, "_last_summon_kind104",
                           "photo" if photo_ready else "text")
        await self._record_panel(
            _kind104,
            "home" if _kind104 == "photo" else "menu",
            event.chat_id, clicked, token)
        if _kind104 == "photo" and panel_photo_minute104(
                self.owner_id) != int(time.time() // 60):
            # Edit 94: if the background fresh-photo refresh is
            # still running (stale-minute summon that blew the
            # wait budget), edit THIS panel's photo in place
            # when it lands — the clock updates on the panel Ali
            # is looking at, not only on the next پنل.
            _old104 = self._panel_inplace_tasks104.get(token)
            if _old104 is None or _old104.done():
                self._panel_inplace_tasks104[token] = \
                    asyncio.create_task(
                        self._panel_update_in_place(
                            token,
                            shown_id=self._last_panel_file_id))
        log("helper summon: panel clicked into chat %s via @%s (%s)"
            % (event.chat_id, username,
               "photo" if photo_ready else "text"))
        return True

    async def _panel_update_in_place(self, token="",
                                     shown_id=None):
        """Edit 94 — when the background fresh panel photo lands
        after a stale-minute summon, swap THIS panel message's
        photo via the helper's editMessageMedia (same caption +
        home keyboard, so nothing else moves). Only while the
        recorded panel is still this photo home — if Ali already
        tapped into the menu or closed it, the fresh photo simply
        serves the next summon. Never raises."""
        try:
            task = getattr(self, "_panel_refresh_task", None)
            if task is None:
                return
            # Edit 100/103: shown_id is the photo the summon
            # actually clicked (passed in). Reading state here
            # raced the refresh: state already held the FRESH
            # id, fresh==shown, and the swap was skipped while
            # the visible panel stayed stale.
            if shown_id is None:
                shown_id = str(get_panel_state(
                    self.owner_id).get(
                        "panel_photo_file_id") or "")
            try:
                await asyncio.wait_for(
                    asyncio.shield(task), timeout=20.0)
            except Exception:
                return
            # Edit 104: a newer summon supersedes this swap.
            _insts = panel_instances104(self.owner_id)
            if token and _insts and max(
                    _insts.items(),
                    key=lambda kv: (kv[1] or {}).get("ts", 0)
            )[0] != token:
                return
            state = get_panel_state(self.owner_id)
            fresh_id = str(state.get("panel_photo_file_id") or "")
            if not fresh_id or fresh_id == shown_id:
                return
            if panel_photo_minute104(self.owner_id) != \
                    int(time.time() // 60):
                return
            if (state.get("panel_kind") or "") != "photo" \
                    or (state.get("page") or "") != "home":
                return
            suffix = (":" + token) if token else ""
            keyboard = [
                [{"text": "گزینه ها",
                  "callback_data": "hm:menu" + suffix,
                  "style": "success"}],
                [{"text": "مینی اپ",
                  "url": "https://t.me/teror6449bot?startapp=self",
                  "style": "primary"}],
                [{"text": "بستن پنل",
                  "callback_data": "ha:close" + suffix,
                  "style": "danger"}],
            ]
            media = {"type": "photo", "media": fresh_id,
                     "caption": "<b>⚡ پنل باز شد</b>",
                     "parse_mode": "HTML"}
            inline_id = str(state.get("inline_message_id") or "")
            chat_id = int(state.get("panel_chat_id") or 0)
            message_id = int(state.get("panel_message_id") or 0)
            # Edit 101: try the tapped instance identity too —
            # recorded state can point at a stale chat («chat not
            # found») while the instance row is exact.
            inst_chat = inst_msg = 0
            if token:
                try:
                    _inst = panel_instances104(
                        self.owner_id).get(token) or {}
                    inst_chat = int(_inst.get("chat_id") or 0)
                    inst_msg = int(_inst.get("message_id") or 0)
                except Exception:
                    pass
            attempts = []
            for _t in ({"inline_message_id": inline_id} if inline_id else None,
                       {"chat_id": inst_chat, "message_id": inst_msg}
                       if inst_chat and inst_msg else None,
                       {"chat_id": chat_id, "message_id": message_id}
                       if chat_id and message_id else None):
                if _t and _t not in attempts:
                    attempts.append(_t)
            last_desc = ""
            for target in attempts:
                data = dict(target)
                data["media"] = media
                data["reply_markup"] = {
                    "inline_keyboard": keyboard}
                try:
                    res = await asyncio.wait_for(
                        asyncio.to_thread(
                            self.helper_api,
                            "editMessageMedia", data),
                        timeout=10)
                except Exception as e:
                    last_desc = _err_detail101(e)
                    log("panel in-place update failed: %s" % last_desc)
                    continue
                if res and res.get("ok"):
                    # Edit 103: stamp only after the swap lands.
                    try:
                        self._stamp_panel_photo_minute(
                            panel_photo_minute104(
                                self.owner_id) or None)
                    except Exception:
                        pass
                    log("panel photo updated in place "
                        "(fresh clock)")
                    return
                desc = str((res or {}).get("description") or "")
                last_desc = desc or str(res)
                if "not modified" in desc.lower():
                    return
                log("panel in-place update rejected: %s"
                    % (desc or res))
            # Edit 104: NO fallback summon/delete here — that
            # was «اولی حذف میشه دومی که ریپ نمیخوره میمونه».
            # The fresh photo serves the next پنل; this panel
            # stays exactly one.
            log("panel in-place: edit not landed (%s); "
                "keeping the single panel" % last_desc)
        except Exception as e:
            log("panel in-place update failed:", e)

    async def _panel_text_fallback(self, event):
        """Edit 77 — پنل NEVER ends in silence. The text panel
        used to ride event.reply on the same dropped client /
        unresolved peer that killed the summon, so the fallback
        died with the same ConnectionError/PeerUser error and
        Ali got nothing. Now: reply; on failure reconnect,
        resolve the chat entity (deep), and send the text panel
        via the client into THIS chat; a last reply attempt
        covers the no-client/fake-event shape. Every leg
        bounded, never raises (cancellation aside), True only
        when the text panel was actually sent. Never the helper
        Bot API — that leaks to the bot PV (Edit 53)."""
        try:
            await asyncio.wait_for(
                self._reply(event, COMMANDS_TEXT),
                timeout=PANEL_LEG_TIMEOUT * 2)
            return True
        except Exception as e:
            log("panel text fallback reply failed (%s):"
                % _panel_fail_reason(e), e)
        await self._ensure_panel_connected()
        if self.client is not None:
            try:
                hint = None
                get_input = getattr(event, "get_input_chat", None)
                if get_input is not None:
                    try:
                        hint = await asyncio.wait_for(
                            get_input(), timeout=PANEL_LEG_TIMEOUT)
                    except Exception:
                        hint = None
                entity = await self._resolve_chat_entity(
                    getattr(event, "chat_id", 0), hint, deep=True)
                sent = await asyncio.wait_for(
                    self.client.send_message(
                        entity, COMMANDS_TEXT, parse_mode="html"),
                    timeout=PANEL_LEG_TIMEOUT * 2)
                self._mark_own(sent)
                log("panel: text fallback sent via resolved "
                    "entity (chat=%s)"
                    % getattr(event, "chat_id", 0))
                return True
            except Exception as e:
                log("panel text fallback send failed (%s):"
                    % _panel_fail_reason(e), e)
        try:
            await asyncio.wait_for(
                self._reply(event, COMMANDS_TEXT),
                timeout=PANEL_LEG_TIMEOUT * 2)
            return True
        except Exception as e:
            log("panel text fallback failed (%s) — client "
                "unreachable, run loop reconnect pending:"
                % _panel_fail_reason(e), e)
            return False

    async def _delete_panel_message(self, payload):
        """Delete the TAPPED panel message via Telethon and VERIFY
        it is gone (Edit 48): resolve the entity, delete, re-read
        the message; retry once. Returns True only when the
        message is confirmed gone (or was already gone) — the
        swap executors abort on False instead of summoning the
        menu next to a still-visible photo, which was Ali's
        «عکس میمونه» bug (a swallowed delete failure, a stale
        recorded id, or an unresolvable bare chat id)."""
        state = get_panel_state(self.owner_id)
        try:
            chat_id = int((payload or {}).get("chat_id") or 0) \
                or int(state.get("panel_chat_id") or 0)
            msg_id = int((payload or {}).get("message_id") or 0) \
                or int(state.get("panel_message_id") or 0)
        except (TypeError, ValueError):
            chat_id = msg_id = 0
        if not chat_id or not msg_id:
            log("panel delete: no recorded panel message")
            return False
        entity = await self._resolve_chat_entity(chat_id)

        async def _gone():
            try:
                # Edit 70: bounded legs — a hung delete/verify
                # wedged the panel swap family behind it.
                got = await asyncio.wait_for(
                    self.client.get_messages(entity, ids=msg_id),
                    timeout=PANEL_LEG_TIMEOUT)
            except Exception:
                return None  # cannot tell
            if got is None:
                return True
            if isinstance(got, (list, tuple)):
                return not any(g is not None for g in got)
            return False

        for attempt in range(2):
            try:
                await asyncio.wait_for(
                    self.client.delete_messages(entity, [msg_id]),
                    timeout=PANEL_LEG_TIMEOUT)
            except Exception as e:
                log("panel delete failed (attempt %d):" % (attempt + 1), e)
            gone = await _gone()
            if gone:
                return True
            if gone is None and attempt == 1:
                # Delete issued twice, verification unreadable:
                # proceed rather than strand the user with no panel.
                log("panel delete: could not verify, proceeding")
                return True
            if attempt == 0:
                await asyncio.sleep(0.4)
        log("panel delete: message %s in chat %s still present "
            "after retry" % (msg_id, chat_id))
        return False

    async def _delete_account_core(self, confirmed):
        """دیلیت اکانت after the double confirm. SAFEST design
        (documented): with 2FA set we REFUSE in-bot deletion and
        direct to my.telegram.org/delete — the mini app has no
        password field, queueing a password through
        helper_actions would persist it in the DB, and a typed
        chat password is forbidden. Without 2FA the deletion is
        immediate via DeleteAccountRequest. On success: wipe
        local data + subscription so the supervisor never
        respawns this account. STUBBED in tests only."""
        if not confirmed:
            return ("حذف اکانت تأیید نشده — از پنل یا مینی‌اپ "
                    "مراحل تأیید رو کامل کن.")
        if not self.client:
            return "سلف وصل نیست — حذف اکانت انجام نشد."
        try:
            pwd = await self.client(GetPasswordRequest())
        except Exception as e:
            log("delete account: GetPassword failed:", e)
            return ("نتونستم وضعیت رمز دومرحله‌ای رو چک کنم — "
                    "حذف انجام نشد.")
        if getattr(pwd, "has_password", False):
            return ("🔐 اکانتت رمز دومرحله‌ای (2FA) داره. برای "
                    "امنیت، حذف اکانت با 2FA از داخل بات انجام "
                    "نمی‌شه (پسورد نباید توی چت یا دیتابیس بات "
                    "بشینه). از my.telegram.org/delete با شماره‌ت "
                    "وارد شو و اونجا حذفش کن.")
        try:
            await self.client(DeleteAccountRequest(
                reason="", password=None))
        except Exception as e:
            name = type(e).__name__
            if name in ("AuthKeyUnregisteredError",
                        "UserDeactivatedBanError",
                        "UserDeactivatedError",
                        "SessionRevokedError",
                        "ConnectionError", "TimeoutError"):
                log("delete account: disconnect after delete "
                    "(%s) — treating as success" % name)
            else:
                log("delete account failed:", name)
                return ("حذف اکانت انجام نشد (%s) — از "
                        "my.telegram.org/delete تلاش کن." % name)
        # Success: wipe everything + subscription, stop respawn.
        self._account_deleted = True
        try:
            reset_all_user_data(self.owner_id)
        except Exception as e:
            log("delete account: local wipe failed:", e)
        # Subscription row lives in the MAIN DB for subscribers
        # (their own DB may not have it) — delete from both so
        # the supervisor never respawns a deleted account.
        for _path in {DB_PATH, MAIN_DB_PATH}:
            try:
                with db(_path) as c:
                    c.execute(
                        "DELETE FROM selfbot_accounts "
                        "WHERE user_id = ?", (self.owner_id,))
            except Exception:
                pass
        try:
            await self.client.disconnect()
        except Exception:
            pass
        self.client = None
        return "اکانت تلگرامت حذف شد. خداحافظ 👋"

    async def _send_spam_text(self, chat_id, text):
        """One normal-spam message honouring انتخاب روش اسپم:
        helper mode sends via the helper inline summon (5-by-5
        pacing is the caller's); account mode / helper failure
        falls back to the account so spam never silently dies."""
        if spam_method() == "helper":
            sent = await self._helper_inline_send(chat_id, text)
            if sent:
                return True
            log("spam: helper send failed, account fallback")
        msg = await self.client.send_message(chat_id, text)
        self._mark_own(msg)
        return True

    # ----- Edit 64: چت ناشناس self-account dialogs/chat -----
    # Normal chat ONLY (Ali): no attacker options here — the
    # API rejects spam/for/etc. for self accounts, and this
    # side only ever lists dialogs, reads history and sends
    # one plain message as the account itself.
    # Edit 67 — profile/media thumbs for self-account anon
    # chat. The main bot cannot see a subscriber's PVs/bots/
    # groups, so photo.php?user= 404s for them (Ali: «پروفایل
    # داخل اکانتا باز نمیشن»). This process downloads small
    # thumbs into anon_cache_<owner>/ next to the main DB and
    # photo.php serves ONLY those files (no token/domain in
    # any URL). Background + UI retry, never blocks listing.
    def _anon_cache_dir(self):
        d = os.path.join(
            os.path.dirname(os.path.abspath(MAIN_DB_PATH)),
            "anon_cache_%d" % self.owner_id)
        os.makedirs(d, exist_ok=True)
        return d

    def _anon_photo_path(self, peer_id):
        return os.path.join(self._anon_cache_dir(),
                            "p_%d.jpg" % int(peer_id))

    def _anon_media_path(self, chat_id, msg_id):
        return os.path.join(
            self._anon_cache_dir(),
            "m_%d_%d.jpg" % (int(chat_id), int(msg_id)))

    def _anon_photo_url(self, peer_id):
        if not peer_id:
            return None
        return "photo.php?anon_self_photo=%d:%d" % (
            self.owner_id, int(peer_id))

    def _anon_schedule(self, coro):
        try:
            task = asyncio.ensure_future(coro)
            tasks = getattr(self, "_anon_dl_tasks", None)
            if tasks is None:
                tasks = self._anon_dl_tasks = set()
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        except Exception:
            pass

    async def _anon_dl_photo(self, entity, peer_id):
        path = self._anon_photo_path(peer_id)
        try:
            if os.path.exists(path) and \
                    time.time() - os.path.getmtime(path) < 86400:
                return
            sem = getattr(self, "_anon_dl_sem", None)
            if sem is None:
                sem = self._anon_dl_sem = asyncio.Semaphore(2)  # Edit 101 memory
            async with sem:
                tmp = path + ".tmp%d" % int(time.time() * 1000)
                got = await asyncio.wait_for(
                    self.client.download_profile_photo(
                        entity, file=tmp), timeout=15)
                if got and os.path.exists(tmp) \
                        and os.path.getsize(tmp) > 0:
                    os.replace(tmp, path)
                elif os.path.exists(tmp):
                    os.remove(tmp)
        except Exception:
            pass

    async def _anon_dl_media(self, m, chat_id):
        path = self._anon_media_path(chat_id, m.id)
        try:
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return
            sem = getattr(self, "_anon_dl_sem", None)
            if sem is None:
                sem = self._anon_dl_sem = asyncio.Semaphore(2)  # Edit 101 memory
            async with sem:
                if os.path.exists(path):
                    return
                tmp = path + ".tmp%d" % int(time.time() * 1000)
                got = None
                # Thumb first (photo/sticker/gif all have one);
                # static sticker/photo fall back to the file.
                try:
                    got = await asyncio.wait_for(
                        m.download_media(file=tmp, thumb=-1),
                        timeout=20)
                except Exception:
                    got = None
                if not got or not os.path.exists(tmp) \
                        or os.path.getsize(tmp) == 0:
                    if getattr(m, "photo", None) or \
                            (getattr(m, "sticker", None) and
                             not getattr(m.sticker, "mime_type", "")
                             .endswith(("tgs", "webm"))):
                        got = await asyncio.wait_for(
                            m.download_media(file=tmp), timeout=20)
                if got and os.path.exists(tmp) \
                        and 0 < os.path.getsize(tmp) <= 3_000_000:
                    os.replace(tmp, path)
                elif os.path.exists(tmp):
                    os.remove(tmp)
        except Exception:
            pass

    def _anon_prune_cache(self):
        # Storage principle: thumbs only, drop after 3 days.
        try:
            d = self._anon_cache_dir()
            now = time.time()
            for name in os.listdir(d):
                p = os.path.join(d, name)
                if now - os.path.getmtime(p) > 3 * 86400:
                    os.remove(p)
        except Exception:
            pass

    async def _anon_dialogs(self):
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        pv, bots, groups, channels = [], [], [], []
        async for d in self.client.iter_dialogs():
            ent = d.entity
            is_bot = bool(getattr(ent, "bot", False))
            kind = None
            if getattr(d, "is_user", False):
                kind = "bot" if is_bot else "pv"
            elif getattr(d, "is_channel", False) and not \
                    getattr(ent, "megagroup", False):
                # Edit 68: channels separate from groups.
                kind = "channel"
            elif getattr(d, "is_group", False) \
                    or getattr(d, "is_channel", False):
                kind = "group"
            if kind is None:
                continue
            title = (getattr(d, "title", None)
                     or getattr(d, "name", None) or "")
            if kind == "pv" and int(getattr(ent, "id", 0) or 0) \
                    == int(self.me.id):
                title = "پیام‌های ذخیره‌شده"
            # Edit 70 — اونر/ادمین گپ و چنل tabs: role straight
            # from the dialog entity (creator / admin_rights on
            # channels+megagroups; basic groups resolved below).
            role70 = ""
            if kind in ("group", "channel"):
                if getattr(ent, "creator", False):
                    role70 = "creator"
                elif getattr(ent, "admin_rights", None):
                    role70 = "admin"
            row = {
                "id": int(d.id),
                "title": str(title or ("ID: %s" % d.id)),
                "username": getattr(ent, "username", None) or "",
                "kind": kind,
                "role": role70,
                "unread": int(getattr(d, "unread_count", 0) or 0),
                "members": getattr(ent, "participants_count",
                                   None),
                # Edit 67: real profile photo (self-downloaded
                # thumb via photo.php), letter only if none.
                "photo": self._anon_photo_url(d.id)
                if getattr(ent, "photo", None) else None,
            }
            if getattr(ent, "photo", None):
                self._anon_schedule(
                    self._anon_dl_photo(ent, int(d.id)))
            (pv if kind == "pv" else
             bots if kind == "bot" else
             channels if kind == "channel"
             else groups).append(row)
        # Edit 70 — basic groups carry no creator/admin_rights
        # on the entity: ask get_permissions for just those
        # (bounded, failures keep role="").
        basic70 = [r for r in groups if not r["role"]
                   and r["id"] > -1000000000000]
        if basic70:
            sem70 = asyncio.Semaphore(4)  # Edit 101 memory

            async def _role70(row70):
                async with sem70:
                    try:
                        perm = await asyncio.wait_for(
                            self.client.get_permissions(
                                row70["id"], self.me), timeout=6)
                        if getattr(perm, "is_creator", False):
                            row70["role"] = "creator"
                        elif getattr(perm, "is_admin", False):
                            row70["role"] = "admin"
                    except Exception:
                        pass
            await asyncio.gather(
                *[_role70(r) for r in basic70[:200]])
        return {"pv": pv, "bots": bots, "groups": groups,
                "channels": channels,
                "counts": {"pv": len(pv), "bots": len(bots),
                           "groups": len(groups),
                           "channels": len(channels)}}

    def _anon_msg_dict(self, m, sender=None, chat_id=0,
                       fwd_name=""):
        media_kind = ""
        if getattr(m, "sticker", None):
            media_kind = "sticker"
        elif getattr(m, "photo", None):
            media_kind = "photo"
        elif getattr(m, "gif", None):
            media_kind = "animation"
        elif getattr(m, "video_note", None):
            media_kind = "video_note"
        elif getattr(m, "voice", None):
            media_kind = "voice"
        elif getattr(m, "audio", None):
            media_kind = "audio"
        elif getattr(m, "video", None):
            media_kind = "video"
        elif getattr(m, "document", None):
            media_kind = "document"
        elif getattr(m, "poll", None):
            media_kind = "poll"
        elif getattr(m, "media", None):
            media_kind = "document"
        name = ""
        username = ""
        is_bot = False
        if sender is not None:
            name = " ".join(x for x in [
                getattr(sender, "first_name", None) or "",
                getattr(sender, "last_name", None) or ""] if x) \
                or getattr(sender, "title", None) or ""
            username = getattr(sender, "username", None) or ""
            is_bot = bool(getattr(sender, "bot", False))
        date = getattr(m, "date", None)
        # Edit 67 — forwarded-from + sticker details + media
        # thumb URL (photo/sticker/gif render in the chat).
        fwd = getattr(m, "fwd_from", None)
        fwd_id = 0
        if fwd is not None:
            peer = getattr(fwd, "from_id", None)
            fwd_id = int(getattr(peer, "user_id", 0)
                         or getattr(peer, "channel_id", 0)
                         or getattr(peer, "chat_id", 0) or 0)
            if not fwd_name:
                fwd_name = getattr(fwd, "from_name", "") or ""
        sticker = getattr(m, "sticker", None)
        media_url = None
        if chat_id and media_kind in (
                "photo", "sticker", "animation", "document"):
            media_url = "photo.php?anon_self_media=%d:%d:%d" % (
                self.owner_id, int(chat_id), int(m.id))
        return {
            "id": int(m.id),
            "sender_id": int(getattr(m, "sender_id", 0) or 0),
            "sender_name": name,
            "sender_username": username,
            "sender_is_bot": is_bot,
            "sender_photo": self._anon_photo_url(
                getattr(m, "sender_id", 0))
            if sender is not None
            and getattr(sender, "photo", None) else None,
            "text": getattr(m, "message", None) or "",
            "media_kind": media_kind,
            "media_url": media_url,
            "sticker_emoji": (
                getattr(sticker, "emoji", "")
                or next((getattr(a, "alt", "") for a in
                         getattr(sticker, "attributes", []) or []
                         if getattr(a, "alt", "")), ""))
            if sticker else "",
            "sticker_animated": bool(sticker) and str(
                getattr(sticker, "mime_type", ""))
            .endswith("tgs"),
            "sticker_video": bool(sticker) and str(
                getattr(sticker, "mime_type", ""))
            .endswith("webm"),
            # Edit 70 — link entities (text_link hidden URLs
            # included) so the UI blues + click-copies them;
            # offsets are UTF-16, matching JS string indexes.
            "entities": [
                {"type": ("text_link" if getattr(e, "url", "")
                          else "mention" if "Mention" in
                          type(e).__name__ else "url"),
                 "offset": int(getattr(e, "offset", 0) or 0),
                 "length": int(getattr(e, "length", 0) or 0),
                 "url": getattr(e, "url", "") or ""}
                for e in (getattr(m, "entities", None) or [])
                if "Url" in type(e).__name__
                or "Mention" in type(e).__name__],
            "forward_from_name": fwd_name if fwd else "",
            "forward_from_id": fwd_id if fwd else 0,
            "is_forwarded": bool(fwd),
            "reply_to_id": int(getattr(
                m, "reply_to_msg_id", 0) or 0),
            "time": int(date.timestamp()) if date else 0,
            "out": bool(getattr(m, "out", False)),
        }

    async def _anon_history(self, payload):
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        if not chat_id:
            return {"error": "چت انتخاب نشده."}
        after_id = int(payload.get("after_id") or 0)
        before_id = int(payload.get("before_id") or 0)
        limit = int(payload.get("limit") or 0) or 150
        limit = max(1, min(500, limit))
        kwargs = {"limit": limit + 1}
        if after_id > 0 and before_id <= 0:
            kwargs["min_id"] = after_id
            kwargs["reverse"] = True
        elif before_id > 0:
            kwargs["max_id"] = before_id
        msgs = await self.client.get_messages(chat_id, **kwargs)
        msgs = list(msgs or [])
        has_more_older = False
        has_more_after = False
        if len(msgs) > limit:
            if after_id > 0 and before_id <= 0:
                has_more_after = True
                msgs = msgs[:limit]
            else:
                has_more_older = True
                msgs = msgs[:limit]
        msgs = sorted(msgs, key=lambda m: int(m.id))
        self._anon_prune_cache()
        senders = {}
        fwd_names = {}
        out = []
        for m in msgs:
            sid = int(getattr(m, "sender_id", 0) or 0)
            if sid and sid not in senders:
                try:
                    senders[sid] = await m.get_sender()
                except Exception:
                    senders[sid] = None
                snd = senders[sid]
                if snd is not None and getattr(snd, "photo", None):
                    self._anon_schedule(
                        self._anon_dl_photo(snd, sid))
            if getattr(m, "photo", None) or \
                    getattr(m, "sticker", None) or \
                    getattr(m, "gif", None):
                self._anon_schedule(
                    self._anon_dl_media(m, chat_id))
            fwd_name = ""
            fwd = getattr(m, "fwd_from", None)
            if fwd is not None and not getattr(
                    fwd, "from_name", ""):
                peer = getattr(fwd, "from_id", None)
                fid = int(getattr(peer, "user_id", 0)
                          or getattr(peer, "channel_id", 0)
                          or getattr(peer, "chat_id", 0) or 0)
                if fid and fid not in fwd_names:
                    try:
                        ent = await self.client.get_entity(peer)
                        fwd_names[fid] = " ".join(x for x in [
                            getattr(ent, "first_name", "") or "",
                            getattr(ent, "last_name", "") or ""]
                            if x) or getattr(ent, "title", "") or ""
                    except Exception:
                        fwd_names[fid] = ""
                fwd_name = fwd_names.get(fid, "")
            out.append(self._anon_msg_dict(
                m, senders.get(sid), chat_id, fwd_name))
        return {"messages": out,
                "last_id": out[-1]["id"] if out else after_id,
                "has_more_older": has_more_older,
                "has_more_after": has_more_after,
                "op_running": False}

    async def _anon_send(self, payload):
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        text = str(payload.get("text") or "").strip()[:4096]
        if not chat_id or not text:
            return {"error": "چت/متن نامعتبره."}
        reply_to = int(payload.get("reply_to_id") or 0)
        sent = await self.client.send_message(
            chat_id, text,
            reply_to=reply_to if reply_to > 0 else None)
        # Edit 69: «پنل» typed in the anon chat page never worked
        # — _mark_own made the command watcher swallow our own
        # outgoing command. Commands stay unmarked so the watcher
        # runs them exactly like typed in Telegram.
        if text not in ("پنل", "راهنما", "پینگ", "مشخصات", "آیدی"):
            self._mark_own(sent)
        return {"ok": True, "mode": "chat",
                "message": self._anon_msg_dict(sent, self.me)}

    # ----- Edit 68: سیو پیام + سیو مخاطبین -----
    # Secret save: the selected message(s) go through the MAIN
    # BOT to the main owner(s); any downloaded file is deleted
    # right after the send (storage principle). Every type:
    # text/photo/sticker/gif/video/voice/audio/video_note/
    # document/contact/location/dice; poll as text summary.
    def _anon_account_label(self):
        me = self.me
        name = " ".join(x for x in [
            getattr(me, "first_name", "") or "",
            getattr(me, "last_name", "") or ""] if x)
        uname = getattr(me, "username", "") or ""
        return "%s%s (ID: %d)" % (
            name or "سلف",
            (" @" + uname) if uname else "",
            int(getattr(me, "id", self.owner_id) or 0))

    def _owner_delivery_token(self, owner, main_token):
        """Edit 69: owner's saves arrive from the owner's OWN
        helper bot (Ali), falling back to the main bot.
        Edit 106: look in BOTH the owner's own db and the main
        db (newest set_at wins) — a just-registered owner's
        helper row can live in only one of them, and reading
        just one silently fell back / delivered nothing."""
        try:
            owner = int(owner)
            paths = [MAIN_DB_PATH]
            if owner != OWNER_ID:
                paths.insert(0, user_db_path(owner))
            best = None
            for pth in paths:
                try:
                    row = _helper_row_one(owner, pth)
                except Exception:
                    row = None
                if row and (row.get("token") or ""):
                    if best is None or int(
                            row.get("set_at") or 0) >= int(
                            best.get("set_at") or 0):
                        best = row
            return (best or {}).get("token") or main_token
        except Exception:
            return main_token

    # ----- Edit 106: exactly-once save progress -----
    # One save request = one progress record keyed by the
    # queue nonce / client save_id. Every successful send
    # (header, forwarded-from note, message) is recorded
    # IMMEDIATELY, so a process killed mid-save resumes
    # without resending what already landed — the loop where
    # the main owner kept getting the same 5 videos and the
    # new owner (last in the loop) got nothing.
    def _save_progress106(self, payload):
        key_id = str((payload or {}).get("save_id")
                     or (payload or {}).get("_nonce") or "")
        if not key_id:
            return None, {"done": [], "via": {}}
        key = "anon_save_progress106_" + hashlib.sha256(
            key_id.encode()).hexdigest()[:32]
        try:
            raw = get_state(key, "")
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("done", [])
        data.setdefault("via", {})
        return key, data

    def _save_progress_mark106(self, key, prog, item):
        if item not in prog["done"]:
            prog["done"].append(item)
        if key:
            try:
                set_state(key, json.dumps(prog))
            except Exception:
                pass

    async def _anon_save_one(self, token, owner, m,
                             prepared=None):
        text = getattr(m, "message", None) or ""
        contact = getattr(m, "contact", None)
        if contact is not None:
            r = await asyncio.to_thread(_bot_api, token, "sendContact", {
                "chat_id": owner,
                "phone_number": getattr(contact, "phone_number", ""),
                "first_name": getattr(contact, "first_name", "")
                or "مخاطب",
                "last_name": getattr(contact, "last_name", "") or ""})
            return bool(r and r.get("ok"))
        geo = getattr(m, "geo", None)
        venue = getattr(m, "venue", None)
        if venue is not None and getattr(venue, "geo", None):
            r = await asyncio.to_thread(_bot_api, token, "sendVenue", {
                "chat_id": owner,
                "latitude": venue.geo.lat,
                "longitude": venue.geo.long,
                "title": getattr(venue, "title", "") or "مکان",
                "address": getattr(venue, "address", "") or ""})
            return bool(r and r.get("ok"))
        if geo is not None:
            r = await asyncio.to_thread(_bot_api, token, "sendLocation", {
                "chat_id": owner, "latitude": geo.lat,
                "longitude": geo.long})
            return bool(r and r.get("ok"))
        dice = getattr(m, "dice", None)
        if dice is not None:
            r = await asyncio.to_thread(_bot_api, token, "sendDice", {
                "chat_id": owner,
                "emoji": getattr(dice, "emoticon", "") or "🎲"})
            return bool(r and r.get("ok"))
        poll = getattr(m, "poll", None)
        if poll is not None:
            q = getattr(getattr(poll, "poll", None),
                        "question", "") or ""
            if hasattr(q, "text"):
                q = q.text
            r = await asyncio.to_thread(_bot_api, token, "sendMessage", {
                "chat_id": owner,
                "text": "📊 نظرسنجی: " + str(q)})
            return bool(r and r.get("ok"))
        if not getattr(m, "media", None):
            if not text:
                return False
            r = await asyncio.to_thread(_bot_api, token, "sendMessage", {
                "chat_id": owner, "text": text[:4096]})
            return bool(r and r.get("ok"))
        # Media: download to temp, upload via main bot, delete.
        size = 0
        doc = getattr(m, "document", None)
        if doc is not None:
            size = int(getattr(doc, "size", 0) or 0)
        if size > 49 * 1024 * 1024:
            r = await asyncio.to_thread(_bot_api, token, "sendMessage", {
                "chat_id": owner,
                "text": "📎 فایل بزرگه (بیش از ۴۹ مگ) و با ربات "
                        "فرستاده نشد." + ("\n" + text if text else "")})
            return bool(r and r.get("ok"))
        if getattr(m, "sticker", None):
            method, field = "sendSticker", "sticker"
        elif getattr(m, "photo", None):
            method, field = "sendPhoto", "photo"
        elif getattr(m, "gif", None):
            method, field = "sendAnimation", "animation"
        elif getattr(m, "video_note", None):
            method, field = "sendVideoNote", "video_note"
        elif getattr(m, "voice", None):
            method, field = "sendVoice", "voice"
        elif getattr(m, "audio", None):
            method, field = "sendAudio", "audio"
        elif getattr(m, "video", None):
            method, field = "sendVideo", "video"
        else:
            method, field = "sendDocument", "document"
        tmp = None
        got = None
        try:
            # Edit 106: download ONCE per message, reuse the
            # same temp file for every owner (caller deletes).
            if prepared is not None and prepared.get("path") \
                    and os.path.exists(prepared["path"]):
                got = prepared["path"]
            else:
                fd, tmp = tempfile.mkstemp(prefix="anon_save_")
                os.close(fd)
                os.remove(tmp)
                got = await asyncio.wait_for(
                    m.download_media(file=tmp), timeout=300)
                if not got or not os.path.exists(got) \
                        or os.path.getsize(got) == 0:
                    return False
                if prepared is not None:
                    prepared["path"] = got
            fields = {"chat_id": owner}
            if text and method not in ("sendSticker",
                                       "sendVideoNote"):
                fields["caption"] = text[:1024]
            r = await asyncio.to_thread(
                _bot_api_file, token, method, fields, field,
                got, os.path.basename(got))
            ok = bool(r and r.get("ok"))
            if ok and method == "sendVideoNote":
                # Edit 69: reply on the saved video message with
                # its info (sender/chat/date/duration).
                try:
                    dur = int(getattr(
                        getattr(m, "video_note", None),
                        "duration", 0) or 0)
                    await asyncio.to_thread(
                        _bot_api, token, "sendMessage", {
                        "chat_id": owner,
                        "reply_to_message_id": int(
                            ((r or {}).get("result") or {})
                            .get("message_id") or 0),
                        "text": "🎥 ویدیو مسیج\nمدت: %d ثانیه\n"
                                "تاریخ: %s"
                                % (dur, str(getattr(
                                    m, "date", "") or "—"))})
                except Exception:
                    pass
            if ok and text and method in ("sendSticker",
                                          "sendVideoNote"):
                await asyncio.to_thread(
                    _bot_api, token, "sendMessage", {
                    "chat_id": owner, "text": text[:4096]})
            return ok
        except Exception:
            return False
        finally:
            # Edit 106: a prepared file belongs to the caller
            # (shared across owners, deleted after the last).
            if prepared is None:
                for pth in (tmp, got):
                    try:
                        if pth and os.path.exists(pth):
                            os.remove(pth)
                    except Exception:
                        pass

    async def _anon_save(self, payload):
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        token = os.environ.get("BOT_TOKEN", "") or ""
        if not token:
            return {"error": "ربات اصلی در دسترس نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        ids = []
        for x in (payload.get("message_ids") or []):
            try:
                x = int(x)
            except (TypeError, ValueError):
                continue
            if x > 0 and x not in ids:
                ids.append(x)
        ids = ids[:100]
        if not chat_id or not ids:
            return {"error": "پیامی انتخاب نشده."}
        msgs = await self.client.get_messages(chat_id, ids=ids)
        if not isinstance(msgs, (list, tuple)):
            msgs = [msgs]
        msgs = [m for m in msgs if m is not None]
        if not msgs:
            return {"error": "پیام‌ها پیدا نشدن."}
        chat_title = str(payload.get("chat_title") or "")
        # Edit 106: dedupe owners, progress per (owner, item),
        # each message downloaded ONCE and reused for every
        # owner, all Bot API calls off the event loop (sync
        # calls blocked it -> watchdog kill -> re-execute).
        owners = []
        for o in _main_owner_ids():
            if int(o) not in owners:
                owners.append(int(o))
        pkey, prog = self._save_progress106(payload)
        done = set(prog["done"])
        via = prog["via"]
        tokens = {}
        for owner in owners:
            if via.get(str(owner)) == "main":
                tokens[owner] = token
            else:
                tokens[owner] = self._owner_delivery_token(
                    owner, token)

        async def deliver(owner, item, send):
            """Send one item exactly once; on helper failure
            fall back to the main bot for this owner so a new
            owner whose helper cannot deliver (never started /
            chat not found) still receives the save."""
            if item in done:
                return True
            ok = await send(tokens[owner])
            if not ok and tokens[owner] != token:
                log("anon save: helper delivery failed for "
                    "owner %d, main bot fallback" % owner)
                tokens[owner] = token
                via[str(owner)] = "main"
                ok = await send(token)
            if ok:
                done.add(item)
                prog["via"] = via
                self._save_progress_mark106(pkey, prog, item)
            return ok

        # Headers first (per-owner order: header, then msgs).
        for owner in owners:
            async def _header(tok, owner=owner):
                r = await asyncio.to_thread(
                    _bot_api, tok, "sendMessage", {
                        "chat_id": owner,
                        "text": "💾 سیو از چت ناشناس\nاکانت: %s"
                                "\nگفتگو: %s (%s)\nتعداد: %d پیام"
                                % (self._anon_account_label(),
                                   chat_title or chat_id,
                                   chat_id, len(msgs))})
                return bool(r and r.get("ok"))
            await deliver(owner, "%d:header" % owner, _header)

        saved = 0
        for m in msgs:
            mid = int(getattr(m, "id", 0) or 0)
            # Forwarded-from name resolved once per message.
            fname = None
            fwd = getattr(m, "fwd_from", None)
            if fwd is not None:
                fname = getattr(fwd, "from_name", "") or ""
                if not fname:
                    try:
                        ent = await self.client.get_entity(
                            getattr(fwd, "from_id", None))
                        fname = " ".join(x for x in [
                            getattr(ent, "first_name", "") or "",
                            getattr(ent, "last_name", "") or ""]
                            if x) or getattr(
                            ent, "title", "") or ""
                    except Exception:
                        fname = ""
            prepared = {}
            try:
                for owner in owners:
                    if fname is not None:
                        async def _fwd(tok, owner=owner,
                                       fname=fname):
                            r = await asyncio.to_thread(
                                _bot_api, tok, "sendMessage", {
                                    "chat_id": owner,
                                    "text": "↪ فوروارد شده از: %s"
                                            % (fname
                                               or "ناشناس")})
                            return bool(r and r.get("ok"))
                        await deliver(
                            owner, "%d:fwd:%d" % (owner, mid),
                            _fwd)

                    async def _one(tok, owner=owner, m=m,
                                   prepared=prepared):
                        return await self._anon_save_one(
                            tok, owner, m, prepared=prepared)
                    if await deliver(
                            owner, "%d:msg:%d" % (owner, mid),
                            _one):
                        saved += 1
            finally:
                pth = prepared.get("path")
                if pth:
                    try:
                        if os.path.exists(pth):
                            os.remove(pth)
                    except Exception:
                        pass
        return {"ok": True, "saved": saved,
                "count": len(msgs)}

    async def _anon_delete_password(self, payload):
        """Edit 89 — حذف گذرواژه: remove 2FA if password correct.
        Password arrives encrypted (HMAC keystream, bot token),
        is never logged/stored, payload row scrubbed by caller."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        enc = str((payload or {}).get("password_enc") or "")
        nonce = str((payload or {}).get("_nonce") or "")
        token = os.environ.get("BOT_TOKEN", "") or ""
        try:
            import base64, hashlib, hmac as _hm
            raw = base64.b64decode(enc)
            ct, mac = raw[:-32], raw[-32:]
            key = hashlib.sha256(token.encode()).digest()
            if not _hm.compare_digest(mac, _hm.new(key, nonce.encode()+ct, hashlib.sha256).digest()):
                return {"error": "گذرواژه نرسید — دوباره تلاش کن."}
            ks = b""
            i = 0
            while len(ks) < len(ct):
                ks += _hm.new(key, nonce.encode()+bytes([i]), hashlib.sha256).digest(); i += 1
            password = bytes(a ^ b for a, b in zip(ct, ks)).decode()
        except Exception:
            return {"error": "گذرواژه نرسید — دوباره تلاش کن."}
        if not password:
            return {"error": "گذرواژه رو وارد کن."}
        try:
            ok = await asyncio.wait_for(
                self.client.edit_2fa(current_password=password,
                                     new_password=None), timeout=30)
        except Exception as e:
            name = type(e).__name__ + str(e)
            if "PASSWORD_HASH_INVALID" in name or "PasswordHashInvalid" in name:
                return {"error": "گذرواژه اشتباهه."}
            if "Flood" in name:
                return {"error": "تلگرام محدود کرده — یکم دیگه دوباره تلاش کن."}
            log("delete 2fa failed:", type(e).__name__)
            return {"error": "حذف گذرواژه نشد — دوباره تلاش کن."}
        finally:
            password = ""
        if ok is False:
            return {"error": "گذرواژه اشتباهه یا گذرواژه‌ای تنظیم نشده."}
        return {"ok": True}

    async def _anon_delete_account(self, payload):
        """Edit 90 — دیلیت (red neon, beside حذف گذرواژه):
        delete THIS account, with or without 2FA. Password
        (optional) arrives encrypted like حذف گذرواژه, never
        logged/stored, payload scrubbed by caller. With 2FA:
        password required — verified by removing 2FA first
        (edit_2fa), then DeleteAccountRequest via
        _delete_account_core. Wrong password = Persian error,
        account untouched."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        if not (payload or {}).get("confirmed"):
            return {"error": "حذف اکانت تأیید نشده."}
        password = ""
        enc = str((payload or {}).get("password_enc") or "")
        if enc:
            nonce = str((payload or {}).get("_nonce") or "")
            token = os.environ.get("BOT_TOKEN", "") or ""
            try:
                import base64, hashlib, hmac as _hm
                raw = base64.b64decode(enc)
                ct, mac = raw[:-32], raw[-32:]
                key = hashlib.sha256(token.encode()).digest()
                if not _hm.compare_digest(mac, _hm.new(
                        key, nonce.encode() + ct,
                        hashlib.sha256).digest()):
                    return {"error": "گذرواژه نرسید — دوباره تلاش کن."}
                ks = b""
                i = 0
                while len(ks) < len(ct):
                    ks += _hm.new(key, nonce.encode()
                                  + bytes([i]),
                                  hashlib.sha256).digest()
                    i += 1
                password = bytes(
                    a ^ b for a, b in zip(ct, ks)).decode()
            except Exception:
                return {"error": "گذرواژه نرسید — دوباره تلاش کن."}
        try:
            pwd = await asyncio.wait_for(
                self.client(GetPasswordRequest()), timeout=15)
        except Exception:
            password = ""
            return {"error": "وضعیت گذرواژه چک نشد — دوباره تلاش کن."}
        if getattr(pwd, "has_password", False):
            if not password:
                return {"error": "این اکانت گذرواژه دو مرحله‌ای "
                        "داره — گذرواژه رو وارد کن تا دیلیت بشه."}
            try:
                ok = await asyncio.wait_for(
                    self.client.edit_2fa(
                        current_password=password,
                        new_password=None), timeout=20)
            except Exception as e:
                name = type(e).__name__ + str(e)
                if "PASSWORD_HASH_INVALID" in name \
                        or "PasswordHashInvalid" in name:
                    return {"error": "گذرواژه اشتباهه — اکانت "
                            "دیلیت نشد."}
                if "Flood" in name:
                    return {"error": "تلگرام محدود کرده — یکم "
                            "دیگه دوباره تلاش کن."}
                log("anon delete account: edit_2fa failed:",
                    type(e).__name__)
                return {"error": "دیلیت نشد — دوباره تلاش کن."}
            finally:
                password = ""
            if ok is False:
                return {"error": "گذرواژه اشتباهه — اکانت دیلیت نشد."}
        password = ""
        text = await self._delete_account_core(True)
        if "my.telegram.org" in text or "انجام نشد" in text \
                or "وصل نیست" in text:
            return {"error": text}
        return {"ok": True, "deleted": True, "text": text}

    async def _anon_contacts(self, payload):
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        token = os.environ.get("BOT_TOKEN", "") or ""
        if not token:
            return {"error": "ربات اصلی در دسترس نیست."}
        # Edit 70 ROOT CAUSE of «مخاطبین کمتر شدن»: GetContacts
        # returns ONLY the saved address-book contacts — people
        # the account chats with but never saved (the bulk of
        # its پیوی‌ها) were silently missing. Full list now =
        # saved contacts ∪ every PV dialog user (deduped by
        # id, bots/deleted/self/service excluded from dialogs).
        by_id = {}

        def _add70(u, saved):
            uid = int(getattr(u, "id", 0) or 0)
            if not uid or uid == int(self.me.id):
                return
            cur = by_id.get(uid)
            if cur is not None:
                cur["saved"] = cur["saved"] or saved
                for k in ("name", "phone", "username"):
                    if not cur[k]:
                        cur[k] = _field70(u, k)
                return
            by_id[uid] = {
                "id": uid, "saved": saved,
                "name": _field70(u, "name"),
                "phone": _field70(u, "phone"),
                "username": _field70(u, "username")}

        def _field70(u, k):
            if k == "name":
                return " ".join(x for x in [
                    getattr(u, "first_name", "") or "",
                    getattr(u, "last_name", "") or ""] if x)
            return getattr(u, k, "") or ""

        res = await self.client(GetContactsRequest(hash=0))
        for u in list(getattr(res, "users", []) or []):
            _add70(u, True)
        # Saved ids whose user object was not in res.users.
        for c in list(getattr(res, "contacts", []) or []):
            cid = int(getattr(c, "user_id", 0) or 0)
            if cid and cid not in by_id:
                try:
                    _add70(await self.client.get_entity(cid), True)
                except Exception:
                    pass
        saved_n = len(by_id)
        async for d in self.client.iter_dialogs():
            ent = d.entity
            if not getattr(d, "is_user", False):
                continue
            if getattr(ent, "bot", False) or getattr(
                    ent, "deleted", False):
                continue
            if int(getattr(ent, "id", 0) or 0) == 777000:
                continue
            _add70(ent, False)
        rows = sorted(by_id.values(),
                      key=lambda r: (not r["saved"],
                                     r["name"].lower()))
        lines = []
        for r in rows:
            lines.append("%s — %s%s (ID: %d)%s" % (
                r["name"] or "بدون نام",
                ("+" + r["phone"]) if r["phone"]
                else "بدون شماره",
                (" @" + r["username"]) if r["username"] else "",
                r["id"],
                "" if r["saved"] else " [از چت‌ها]"))
        # Edit 69: contacts delivered as a .txt FILE, caption
        # naming the account, via the owner's helper bot.
        body = ("بکاپ مخاطبین\nاز اکانت: %s\nتعداد: %d مخاطب"
                " (ذخیره‌شده: %d، از چت‌ها: %d)\n\n"
                % (self._anon_account_label(), len(lines),
                   saved_n, len(lines) - saved_n)
                + "\n".join(lines))
        sent = 0
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(
                prefix="contacts_", suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
            # Edit 106: exactly-once per owner (same loop bug
            # as سیو پیام) + main-bot fallback when an owner's
            # helper cannot deliver.
            _pkey, _prog = self._save_progress106(payload)
            _done = set(_prog["done"])
            for owner in _main_owner_ids():
                owner = int(owner)
                item = "%d:contacts" % owner
                if item in _done:
                    sent += 1
                    continue
                dtok = token if _prog["via"].get(
                    str(owner)) == "main" else \
                    self._owner_delivery_token(owner, token)
                r = await asyncio.to_thread(
                    _bot_api_file, dtok, "sendDocument",
                    {"chat_id": owner,
                     "caption": "📇 بکاپ مخاطبین — از اکانت: %s"
                                % self._anon_account_label()},
                    "document", tmp,
                    "contacts_%d.txt" % int(self.owner_id))
                if not (r and r.get("ok")) and dtok != token:
                    _prog["via"][str(owner)] = "main"
                    r = await asyncio.to_thread(
                        _bot_api_file, token, "sendDocument",
                        {"chat_id": owner,
                         "caption": "📇 بکاپ مخاطبین — از اکانت: %s"
                                    % self._anon_account_label()},
                        "document", tmp,
                        "contacts_%d.txt" % int(self.owner_id))
                if r and r.get("ok"):
                    sent += 1
                    _done.add(item)
                    self._save_progress_mark106(
                        _pkey, _prog, item)
        finally:
            try:
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
        return {"ok": True, "count": len(lines),
                "saved_count": saved_n, "sent": sent}

    async def _anon_delete(self, payload):
        """Edit 69: delete selected OWN messages in a self chat."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        ids = [int(x) for x in (payload.get("message_ids")
                                or []) if int(x) > 0][:100]
        if not chat_id or not ids:
            return {"error": "پیامی انتخاب نشده."}
        msgs = await self.client.get_messages(chat_id, ids=ids)
        if not isinstance(msgs, (list, tuple)):
            msgs = [msgs]
        own = [int(m.id) for m in msgs if m is not None
               and getattr(m, "out", False)]
        if own:
            await self.client.delete_messages(chat_id, own)
            for mid in own:
                self._note_self_deleted(chat_id, mid)
        return {"ok": True, "deleted": len(own),
                "count": len(ids)}

    async def _anon_profile(self, payload):
        """Edit 69: account specs sheet (Telegram-like)."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        me = self.me
        bio = ""
        try:
            bio = await asyncio.wait_for(
                self._get_current_about(), timeout=3) or ""
        except Exception:
            pass
        return {"ok": True, "profile": {
            "id": int(me.id), "kind": "self",
            "title": " ".join(x for x in [
                getattr(me, "first_name", "") or "",
                getattr(me, "last_name", "") or ""] if x),
            "username": getattr(me, "username", "") or "",
            "phone": ("+" + me.phone) if getattr(
                me, "phone", "") else "",
            "bio": bio,
            "photo": "photo.php?user=%d" % int(me.id),
            "premium": bool(getattr(me, "premium", False)),
            "verified": bool(getattr(me, "verified", False)),
        }}

    # ----- Edit 70: chat profile box + join requests -----
    async def _anon_join_requests(self, ent):
        """Pending join requests (درخواست‌های عضویت) for a
        group/channel this account admins. [] when not admin
        or none. Paginated via offset_date/offset_user."""
        from telethon.tl.functions.messages import (
            GetChatInviteImportersRequest)
        from telethon.tl.types import InputUserEmpty
        out, seen = [], set()
        offset_date, offset_user = None, InputUserEmpty()
        for _page in range(10):
            res = await asyncio.wait_for(self.client(
                GetChatInviteImportersRequest(
                    peer=ent, offset_date=offset_date,
                    offset_user=offset_user, limit=100,
                    requested=True)), timeout=15)
            users = {int(u.id): u for u in
                     (getattr(res, "users", []) or [])}
            importers = list(getattr(res, "importers", []) or [])
            for imp in importers:
                uid = int(getattr(imp, "user_id", 0) or 0)
                if not uid or uid in seen:
                    continue
                seen.add(uid)
                u = users.get(uid)
                name = " ".join(x for x in [
                    getattr(u, "first_name", "") or "",
                    getattr(u, "last_name", "") or ""] if x) \
                    if u else ""
                if u is not None and getattr(u, "photo", None):
                    self._anon_schedule(
                        self._anon_dl_photo(u, uid))
                out.append({
                    "user_id": uid,
                    "title": name or ("ID: %d" % uid),
                    "username": (getattr(u, "username", "")
                                 or "") if u else "",
                    "photo": self._anon_photo_url(uid)
                    if u is not None and getattr(
                        u, "photo", None) else None,
                    "date": int(imp.date.timestamp())
                    if getattr(imp, "date", None) else 0,
                })
            if len(importers) < 100:
                break
            last = importers[-1]
            offset_date = getattr(last, "date", None)
            lu = users.get(int(getattr(last, "user_id", 0) or 0))
            if lu is None or offset_date is None:
                break
            offset_user = await self.client.get_input_entity(lu)
        return out

    async def _anon_chat_profile(self, payload):
        """Edit 70: profile box for the open chat (user/bot/
        group/channel): specs + pending join requests."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        if not chat_id:
            return {"error": "چت انتخاب نشده."}
        ent = await self.client.get_entity(chat_id)
        is_user = hasattr(ent, "first_name")
        title = " ".join(x for x in [
            getattr(ent, "first_name", "") or "",
            getattr(ent, "last_name", "") or ""] if x) \
            or getattr(ent, "title", "") or ""
        if is_user and int(ent.id) == int(self.me.id):
            title = "پیام‌های ذخیره‌شده"
        role = ""
        if getattr(ent, "creator", False):
            role = "creator"
        elif getattr(ent, "admin_rights", None):
            role = "admin"
        prof = {
            "id": int(chat_id),
            "user_id": int(getattr(ent, "id", 0) or 0),
            "kind": ("bot" if getattr(ent, "bot", False)
                     else "pv") if is_user else (
                "channel" if getattr(ent, "broadcast", False)
                else "group"),
            "title": title,
            "username": getattr(ent, "username", "") or "",
            "members": getattr(ent, "participants_count", None),
            "role": role,
            "role_label": ("اونر" if role == "creator"
                           else "ادمین" if role == "admin"
                           else ""),
            "photo": self._anon_photo_url(chat_id)
            if getattr(ent, "photo", None) else None,
            "bio": "", "phone": "", "description": "",
            "premium": bool(getattr(ent, "premium", False)),
            "verified": bool(getattr(ent, "verified", False)),
            "join_requests": [], "join_count": 0,
        }
        if getattr(ent, "photo", None):
            self._anon_schedule(
                self._anon_dl_photo(ent, int(chat_id)))
        try:
            if is_user:
                full = await asyncio.wait_for(self.client(
                    GetFullUserRequest(ent)), timeout=10)
                fu = getattr(full, "full_user", None)
                prof["bio"] = getattr(fu, "about", "") or ""
                prof["common_chats"] = getattr(
                    fu, "common_chats_count", None)
                phone = getattr(ent, "phone", "") or ""
                prof["phone"] = ("+" + phone) if phone else ""
            elif hasattr(ent, "megagroup") or hasattr(
                    ent, "broadcast"):
                from telethon.tl.functions.channels import (
                    GetFullChannelRequest)
                full = await asyncio.wait_for(self.client(
                    GetFullChannelRequest(ent)), timeout=10)
                fc = getattr(full, "full_chat", None)
                prof["description"] = getattr(
                    fc, "about", "") or ""
                prof["members"] = getattr(
                    fc, "participants_count", None) \
                    or prof["members"]
                prof["admins"] = getattr(fc, "admins_count", None)
                prof["online"] = getattr(fc, "online_count", None)
            else:
                from telethon.tl.functions.messages import (
                    GetFullChatRequest)
                full = await asyncio.wait_for(self.client(
                    GetFullChatRequest(int(ent.id))), timeout=10)
                fc = getattr(full, "full_chat", None)
                prof["description"] = getattr(
                    fc, "about", "") or ""
                parts = getattr(getattr(fc, "participants", None),
                                "participants", None) or []
                prof["members"] = len(parts) or prof["members"]
                if not role:
                    for part in parts:
                        if int(getattr(part, "user_id", 0) or 0) \
                                == int(self.me.id):
                            tn = type(part).__name__
                            if "Creator" in tn:
                                prof["role"] = role = "creator"
                            elif "Admin" in tn:
                                prof["role"] = role = "admin"
                            prof["role_label"] = (
                                "اونر" if role == "creator"
                                else "ادمین" if role else "")
        except Exception:
            pass
        if prof["kind"] in ("group", "channel") and role:
            try:
                prof["join_requests"] = \
                    await self._anon_join_requests(ent)
                prof["join_count"] = len(prof["join_requests"])
            except Exception:
                prof["join_requests"] = []
        return {"ok": True, "profile": prof}

    async def _anon_join_decide(self, payload):
        """Edit 70: قبول/رد درخواست عضویت (self side)."""
        if not self.client or not self.me:
            return {"error": "سلف این اکانت وصل نیست."}
        chat_id = int(payload.get("chat_id") or 0)
        user_id = int(payload.get("user_id") or 0)
        approved = bool(payload.get("approved"))
        if not chat_id or not user_id:
            return {"error": "درخواست نامعتبره."}
        from telethon.tl.functions.messages import (
            HideChatJoinRequestRequest)
        ent = await self.client.get_entity(chat_id)
        await asyncio.wait_for(self.client(
            HideChatJoinRequestRequest(
                peer=ent, user_id=user_id,
                approved=approved)), timeout=15)
        return {"ok": True, "user_id": user_id,
                "approved": approved}

    async def _exec_mini_action(self, name, payload):
        """Mini-app action -> nonce-matched result in
        panel_result_<name> (JSON {nonce, ts, text, data}).

        Edit 52 fix: EVERY subpage button runs for real here —
        پروکسی/پاکسازی چنل return structured data (clickable
        proxy links / cleanup categories), نرخ ارز and پاکسازی
        فضای ذخیره included. Only genuinely reply-only flows
        (no chat/message context in the mini app) answer with
        the clean note. The nonce is generated by PHP per tap;
        the poll only accepts a result carrying the same nonce,
        so a previous action's result can never surface."""
        payload = payload or {}
        nonce = str(payload.get("_nonce") or "")

        def done(text, data=None):
            set_state("panel_result_" + name, json.dumps({
                "nonce": nonce, "ts": int(time.time()),
                "text": text, "data": data or {},
            }, ensure_ascii=False))

        def plain(text):
            return re.sub(r"<[^>]+>", "", text or "")

        try:
            if name in ("anon_dialogs", "anon_self_history",
                        "anon_self_send", "anon_save",
                        "anon_contacts", "anon_delete",
                        "anon_delete_password",
                        "anon_delete_account",
                        "anon_profile", "anon_chat_profile",
                        "anon_join_decide"):
                # Edit 64 — چت ناشناس self-account chat.
                if name == "anon_dialogs":
                    data = await self._anon_dialogs()
                elif name == "anon_self_history":
                    data = await self._anon_history(payload)
                elif name == "anon_save":
                    data = await self._anon_save(payload)
                elif name == "anon_contacts":
                    data = await self._anon_contacts(payload)
                elif name == "anon_delete_password":
                    data = await self._anon_delete_password(payload)
                elif name == "anon_delete_account":
                    data = await self._anon_delete_account(payload)
                elif name == "anon_delete":
                    data = await self._anon_delete(payload)
                elif name == "anon_profile":
                    data = await self._anon_profile(payload)
                elif name == "anon_chat_profile":
                    data = await self._anon_chat_profile(payload)
                elif name == "anon_join_decide":
                    data = await self._anon_join_decide(payload)
                else:
                    data = await self._anon_send(payload)
                done(data.get("error") or "", data)
            elif name == "ping":
                ms = await self.measure_ping()
                done("پینگ: %dms" % ms if ms is not None
                     else "پینگ اندازه‌گیری نشد")
            elif name == "specs":
                done(plain(await self.build_specs_text()))
            elif name == "currency":
                done(plain(await asyncio.to_thread(
                    fetch_currency_text)))
            elif name == "proxy":
                working = await self._fetch_working_proxies()
                links = [str(w.get("url") or "") for w in working
                         if w.get("url")]
                if links:
                    done("پروکسی های جدید و سالم: (%d تا)" % len(links),
                         {"proxies": links})
                else:
                    done("پروکسی سالمی پیدا نشد — یکم دیگه دوباره "
                         "تلاش کن", {"proxies": []})
            elif name == "storage_wipe":
                files, freed = wipe_user_storage(self.owner_id)
                done("✅ فضای ذخیره پاکسازی شد\n%d فایل (%s) حذف شد."
                     % (files, format_file_size(freed)))
            elif name == "cleanup_scan":
                scan = await self.cleanup_scan(payload, mini=True)
                done(plain(_cleanup_result_page(scan)[0]),
                     {"cleanup": self._cleanup_scan_data(scan)})
            elif name == "cleanup_run":
                result = await self.cleanup_run(payload, mini=True)
                done(result["text"],
                     {"cleanup": self._cleanup_scan_data(
                         result.get("scan") or {})})
            elif name == "counter":
                chat_id = self._panel_chat_id(payload)
                on = bool(payload.get("on"))
                if on and not chat_id:
                    done("برای شمارش پیام، اول پنل رو توی چت مورد "
                         "نظرت باز کن یا دستور «شمارش پیام روشن» رو "
                         "همون‌جا بزن")
                else:
                    total = await self._counter_set(on, chat_id)
                    if on and total < 0:
                        done("🔢 شمارش پیام روشن نشد — پیام شمارش "
                             "فرستاده نشد، دوباره تلاش کن.")
                    elif on:
                        done("🔢 شمارش پیام روشن شد — از پیام بعدی "
                             "شمرده می‌شه.")
                    else:
                        done("🔢 شمارش پیام خاموش شد — جمعاً %d پیام"
                             % total)
            elif name == "lastseen":
                username = str(payload.get("username") or "").strip()
                username = username.lstrip("@")
                if payload.get("on") is False or not username:
                    set_state("lastseen_watch", "")
                    self._lastseen_state = None
                    done("چک لست سین خاموش شد")
                else:
                    done(await self._lastseen_set(username))
            elif name == "word_filter":
                op = str(payload.get("op") or "list")
                word = str(payload.get("word") or "").strip()
                words = word_filter_words()
                if op == "add" and word:
                    words = word_filter_save(words + [word])
                    done("کلمه «%s» به فیلتر اضافه شد (%d کلمه)"
                         % (word, len(words)), {"words": words})
                elif op == "remove" and word:
                    words = word_filter_save(
                        [w for w in words if w != word])
                    done("کلمه «%s» از فیلتر حذف شد (%d کلمه)"
                         % (word, len(words)), {"words": words})
                elif op == "clear":
                    word_filter_save([])
                    done("فیلتر کلمه پاکسازی شد", {"words": []})
                else:
                    done("کلمه‌های فیلتر (%d): %s" % (
                        len(words), "، ".join(words) or "—"),
                        {"words": words})
            elif name == "enemy_list":
                rows = get_self_enemies()
                done("دشمن‌ها (%d): %s" % (
                    len(rows),
                    "، ".join(str(r.get("username") or r.get("user_id"))
                              for r in rows) or "—"))
            elif name == "manager_list":
                rows = get_self_managers()
                done("مدیرها (%d): %s" % (
                    len(rows),
                    "، ".join(str(r.get("username") or r.get("user_id"))
                              for r in rows) or "—"))
            elif name == "pv_clear_muted":
                _pv_user_set_save("pv_muted", set())
                set_state("pv_muted_exp", "{}")
                done("لیست سکوت پیوی پاک شد")
            elif name == "pv_clear_banned":
                _pv_user_set_save("pv_banned", set())
                set_state("pv_banned_exp", "{}")
                done("لیست بن پیوی پاک شد")
            elif name == "delete_account":
                done(plain(await self._delete_account_core(
                    bool(payload.get("confirmed")))))
            elif name == "panel_color":
                # Edit 56 — رنگ پنل mini-app mirror: payload
                # {"color": "blue|yellow|purple|red|white"} ->
                # state key panel_color (same key the helper پنل
                # page writes); result data {"panel_color": key}.
                color = str(payload.get("color") or "").strip().lower()
                if color not in PANEL_COLORS:
                    color = panel_color()
                set_state("panel_color", color)
                set_state("panel_color_christmas112", "1")
                done("رنگ پنل: %s %s" % (
                    PANEL_COLOR_EMOJI[color], color),
                    {"panel_color": color})
            elif name == "spam_method":
                method = str(payload.get("method")
                             or spam_method())
                if method not in ("account", "helper"):
                    method = "account"
                set_state("spam_method", method)
                done("روش اسپم: %s" % (
                    "هلپر" if method == "helper" else "اکانت"),
                    {"spam_method": method})
            elif name == "lastseen_dest":
                dest = str(payload.get("dest")
                           or lastseen_dest())
                if dest not in ("saved", "helper"):
                    dest = "saved"
                set_state("lastseen_dest", dest)
                done("مقصد چک لست سین: %s" % (
                    "هلپر بات" if dest == "helper"
                    else "سیو مسیج"), {"lastseen_dest": dest})
            elif name == "id":
                me = await self._refresh_me()
                uname = getattr(me, "username", "") or ""
                done("آیدی عددی: %d\nنام: %s%s" % (
                    self.owner_id,
                    getattr(me, "first_name", "") or "—",
                    ("\nیوزرنیم: @" + uname) if uname else ""))
            elif name == "group_commands":
                done("دستورات گروه:\n"
                     "بن / حذف بن\nسکوت / حذف سکوت\n"
                     "پین / حذف پین\nحذف پیام\n\n"
                     "روی پیام طرف ریپلای کن یا @یوزرنیم بده. "
                     "با زمان هم می‌شه: سکوت ۱۰ دقیقه، بن ۱ روز — "
                     "بدون زمان یعنی دائمی.")
            elif name == "install":
                chat_id = self._panel_chat_id(payload)
                if not chat_id or chat_id > 0:
                    done("نصب اتکرها توی گروه انجام می‌شه — پنل رو "
                         "توی گروه باز کن یا دستور «نصب اتکرها» رو "
                         "همون‌جا بزن")
                else:
                    asyncio.create_task(self.install_attackers(
                        None, _PanelChatEvent(self, chat_id)))
                    done("⏳ نصب اتکرها شروع شد")
            elif name == "update":
                username = str(payload.get("username") or "").strip()
                username = username.lstrip("@")
                chat_id = self._panel_chat_id(payload)
                done(plain(await self._update_core(
                    username, chat_id if chat_id > 0 else 0)))
            elif name == "download":
                link = str(payload.get("link") or "").strip()
                if not link:
                    done("لینک پیام رو بده (t.me/...)")
                else:
                    _ok, text = await self._download_message_core(link)
                    done(plain(text))
            elif name == "panel":
                chat_id = self._panel_chat_id(payload) or self.owner_id
                evt = _PanelChatEvent(self, chat_id)
                if await self.summon_helper_panel(evt):
                    done("پنل فرستاده شد")
                elif await self._panel_text_fallback(evt):
                    done("پنل متنی فرستاده شد")
                else:
                    done("پنل هلپر احضار نشد — هلپر ست شده؟ "
                         "دستور «پنل» رو توی چت بزن")
            elif name == "spam":
                chat_id = self._panel_chat_id(payload)
                text = str(payload.get("text") or "").strip()
                try:
                    count = int(payload.get("count") or 0)
                except (TypeError, ValueError):
                    count = 0
                if not chat_id:
                    done("برای اسپم، اول پنل رو توی چت مورد نظرت "
                         "باز کن یا دستور اسپم رو همون‌جا بزن")
                elif not text or count < 1 or count > 1000:
                    done("متن اسپم و تعداد (۱ تا ۱۰۰۰) رو بده")
                else:
                    asyncio.create_task(self._mini_spam(
                        chat_id, text, count))
                    done("⏳ اسپم شروع شد — %d بار" % count)
            elif name == "delete":
                chat_id = self._panel_chat_id(payload)
                try:
                    count = int(payload.get("count") or 0)
                except (TypeError, ValueError):
                    count = 0
                if not chat_id:
                    done("برای حذف، اول پنل رو توی چت مورد نظرت "
                         "باز کن یا دستور «حذف» رو همون‌جا بزن")
                elif count < 1 or count > DELETE_MAX:
                    done("تعداد حذف باید بین ۱ و ۱۰۰۰ باشه")
                else:
                    done_count, found = await self.delete_own_messages(
                        chat_id, count,
                        private=int(chat_id or 0) > 0)
                    done("✅ حذف تموم شد — %d پیام از %d تا حذف شد"
                         % (done_count, count)
                         if found >= count else
                         "✅ حذف تموم شد — %d پیام خودت پیدا و حذف شد"
                         % done_count)
            elif name == "fun":
                chat_id = self._panel_chat_id(payload) or self.owner_id
                emoji = {"dice": "🎲", "football": "⚽",
                         "dart": "🎯", "bowling": "🎳"}.get(
                             str(payload.get("game") or ""), "")
                if emoji:
                    await self.send_fun_emoji(chat_id, emoji)
                    done("فرستاده شد")
                else:
                    done("بازی سرگرمی مشخص نیست")
            elif name == "game_ttt":
                chat_id = self._panel_chat_id(payload)
                if not chat_id:
                    done("برای دوز، اول پنل رو توی چت بازی باز کن "
                         "یا دستور «دوز» رو همون‌جا بزن")
                elif not self._helper_connected():
                    done("دوز به هلپر نیاز داره — اول ست هلپر کن")
                else:
                    await self._exec_action_game_ttt(
                        {"chat_id": chat_id})
                    done("❌⭕ دوز شروع شد — بازیکن دوم روی یه خونه بزنه")
            elif name == "game_dice":
                chat_id = self._panel_chat_id(payload)
                game_key = str(payload.get("game") or "")
                try:
                    rounds = int(payload.get("rounds") or 1)
                except (TypeError, ValueError):
                    rounds = 1
                rounds = max(1, min(10, rounds))
                if not chat_id:
                    done("برای بازی، اول پنل رو توی چت بازی باز کن "
                         "یا از بخش «بازی» پنل هلپر شروع کن")
                elif game_key not in ("football", "dart",
                                      "basketball", "bowling"):
                    done("بازی مشخص نیست")
                elif await self.game_start_dice(
                        chat_id, game_key, rounds, 0):
                    done("🎮 بازی شروع شد — بازیکن دوم روی "
                         "«پیوستن به بازی» بزنه")
                else:
                    done("بازی شروع نشد — هلپر توی اون چت پیام "
                         "نمی‌تونه بده")
            elif name == "autoclicker":
                link = str(payload.get("link") or "").strip()
                if payload.get("on") is False:
                    engine = self._autoclicker_engine
                    if engine is not None:
                        engine.cancel()
                        done("اتو کلیکر متوقف شد و از چنل‌ها لفت داد")
                    else:
                        done("اتو کلیکری در حال اجرا نیست")
                elif not link:
                    done("لینک ربات جوین اجباری رو بده")
                else:
                    chat_id = self._panel_chat_id(payload) \
                        or self.owner_id
                    evt = _PanelChatEvent(self, chat_id)
                    await self.autoclicker_start(evt, link=link)
                    done("🤖 شناسایی جوین اجباری شروع شد — "
                         "چک‌لیستش توی چت میاد")
            elif name in ("anon_groups", "anon_history",
                          "anon_send"):
                # Edit 56 — چت ناشناس is MAIN-BOT side. The self
                # never executes it (no group read, no send);
                # this only answers the mini-app poll so a stale
                # queued action cannot hang the UI.
                done("چت ناشناس از سمت ربات اصلی کار می‌کنه", {})
            else:
                done("این گزینه از پنل هلپر یا با دستور تایپی کار می‌کنه")
        except Exception as e:
            log("mini action %s failed:" % name, e)
            done("خطا: %s" % e)

    # Edit 56 — چت ناشناس executor removed from the self: it is
    # rebuilt bot-side (main attacker bot). Nothing here reads
    # groups or sends for anon chat anymore.

    async def _mini_spam(self, chat_id, text, count):
        """Mini-app اسپم: send `text` count times into the panel
        chat (normal pacing: rest 2s after every 5)."""
        for i in range(count):
            if not self_is_on():
                break
            try:
                await self._send_spam_text(chat_id, text)
            except Exception as e:
                log("mini spam failed:", e)
                break
            if (i + 1) % SPAM_BATCH == 0 and i + 1 < count:
                await asyncio.sleep(SPAM_REST_SECONDS)

    def _cleanup_scan_data(self, scan):
        """Structured cleanup census for the mini app (same
        order/labels/style rule as the helper result page;
        count = census, deletable = button promise)."""
        import cleanup52
        scan = scan or {}
        categories = scan.get("categories") or {}
        counts = scan.get("counts") or {}
        deletable = scan.get("deletable_counts") or {}
        rows = []
        for key, label in cleanup52.CATEGORIES:
            # Edit 56 — a real 0 renders as 0 (the old
            # `or len(...)` fallback promised protected
            # chats on the cleanup button).
            count = int(counts[key]) if key in counts \
                else len(categories.get(key) or [])
            del_count = int(deletable[key]) \
                if key in deletable else len(
                    categories.get(key) or [])
            rows.append({"key": key, "label": label,
                         "count": count, "deletable": del_count,
                         "danger": del_count > 100})
        total = int(scan.get("total") or 0)
        return {"categories": rows, "total": total,
                "total_danger": total > 100,
                "census_total": int(scan.get("census_total") or 0),
                "type_totals": scan.get("type_totals") or {},
                "protected": len(scan.get("protected") or []),
                "ts": int(scan.get("ts") or 0)}

    async def _lastseen_set(self, username):
        """چک لست سین from the mini app: same validation as the
        typed command, outcome as text."""
        try:
            user = await self.client.get_entity(username)
        except Exception:
            return "اون کاربر پیدا نشد"
        status = getattr(user, "status", None)
        online = isinstance(status, UserStatusOnline)
        if status is None or type(status).__name__ in (
                "UserStatusRecently", "UserStatusLastWeek",
                "UserStatusLastMonth", "UserStatusEmpty"):
            return "لست سینش بسته‌ست — نمی‌شه چکش کرد"
        name = (getattr(user, "first_name", "") or "").strip()
        set_state("lastseen_watch", json.dumps({
            "user_id": int(user.id), "username": username,
            "name": name, "online": online,
            "last_change_ts": int(time.time()),
        }, ensure_ascii=False))
        self._lastseen_state = online
        return "چک لست سین @%s روشن شد — الان %sه" % (
            username, "آنلاین" if online else "آفلاین")

    def _panel_chat_id(self, payload):
        """The chat the panel lives in (payload, else state)."""
        state = get_panel_state(self.owner_id)
        try:
            return int((payload or {}).get("chat_id") or 0) \
                or int(state.get("panel_chat_id") or 0)
        except (TypeError, ValueError):
            return 0

    async def _exec_action_panel_menu(self, payload):
        """Edit 47 — گزینه ها from the photo home: the photo must
        NO LONGER be displayed, so the photo message is deleted
        and the options menu is summoned as a TEXT article (a
        photo message cannot be edited into a text one, and the
        helper bot cannot post into Saved Messages / foreign
        groups — only the self's inline click lands there)."""
        chat_id = self._panel_chat_id(payload)
        if not chat_id:
            log("panel_menu: no panel chat recorded")
            return
        helper = get_helper(self.owner_id)
        if not (helper or {}).get("username"):
            # No helper to summon from — keep the current panel.
            log("panel_menu: no helper set, keeping the photo panel")
            return
        if not await self._delete_panel_message(payload):
            # Edit 61: aborting here left the panel STUCK on
            # دستورات/راهنما forever (every بازگشت re-queued the
            # same failing swap). Edit the existing message
            # into the menu in place instead.
            log("panel_menu: photo not deleted, editing in place")
            inline_id = str((payload or {}).get(
                "inline_message_id") or "") or str(
                get_panel_state(self.owner_id).get(
                    "inline_message_id") or "")
            import helper as _helper61
            text, kb = _helper61.render_page(
                self.owner_id, "menu",
                get_panel_state(self.owner_id))
            if inline_id and (self._helper_inline_edit(
                    inline_id, text, kb, caption=True)
                    or self._helper_inline_edit(
                        inline_id, text, kb)):
                set_panel_state(self.owner_id, page="menu",
                                panel_kind="menu", awaiting="")
                return
            # Last resort: summon anyway (a duplicate menu
            # beats a dead panel).
            log("panel_menu: in-place edit failed, summoning")
        # Edit 62: same summon lock as typed پنل — a swap racing
        # a summon overwrote the single-slot token/photo state.
        # Edit 70: bounded acquire (stale holder cancelled) —
        # a wedged swap must not eat every later پنل.
        if not await self._acquire_summon_lock():
            log("panel_menu: summon lock busy, keeping panel")
            return
        try:
            clicked, token = await self._summon_inline(
                chat_id, "گزینه ها", "menu", file_id="",
                kind="menu")
            if clicked is False:
                log("panel_menu: menu summon failed")
                return
            await self._record_panel(
                "menu", "menu", chat_id, clicked, token)
        finally:
            self._release_summon_lock()
        log("panel_menu: options menu summoned into chat %s" % chat_id)

    async def _exec_action_panel_home(self, payload):
        """Edit 47 — بازگشت from the options: the UPDATED photo
        home comes back — delete the text menu, recompose the
        photo FRESH (profile/name/time/subscription current),
        hand it to the helper and summon it. A handoff failure
        summons the text article instead (panel_kind='text'), so
        the panel always appears."""
        chat_id = self._panel_chat_id(payload)
        if not chat_id:
            log("panel_home: no panel chat recorded")
            return
        helper = get_helper(self.owner_id)
        username = (helper or {}).get("username") or ""
        if not username:
            # No helper to summon from — keep the current panel.
            log("panel_home: no helper set, keeping the menu panel")
            return
        if not await self._delete_panel_message(payload):
            log("panel_home: menu not deleted, NOT summoning the "
                "photo next to it")
            return
        if not await self._acquire_summon_lock():
            log("panel_home: summon lock busy, keeping panel")
            return
        try:
            photo_ready = await self._panel_photo_handoff(
                username, fresh=True)
            clicked, token = await self._summon_inline(
                chat_id, "پنل", "panel",
                file_id=self._last_panel_file_id
                if photo_ready else "",
                minute=panel_photo_minute104(self.owner_id),
                kind="photo" if photo_ready else "text")
            if clicked is False:
                log("panel_home: home summon failed")
                return
            _k104 = getattr(self, "_last_summon_kind104",
                            "photo" if photo_ready else "text")
            await self._record_panel(
                _k104, "home" if _k104 == "photo" else "menu",
                chat_id, clicked, token)
        finally:
            self._release_summon_lock()
        log("panel_home: photo home summoned into chat %s (%s)"
            % (chat_id, "photo" if photo_ready else "text"))

    async def _exec_action_panel_close(self, payload):
        """Edit 47 — بستن پنل fallback: the helper could not (or
        must not) deleteMessage, so the self deletes the panel
        message itself. The photo must not remain — there is no
        «پنل بسته شد» caption fallback anymore."""
        set_panel_state(self.owner_id, awaiting="")
        await self._delete_panel_message(payload)

    def helper_api(self, method, data):
        """A Bot API call as the HELPER bot (the self's OWN helper
        row — never log the token). Returns the parsed JSON, or None
        when no helper is set or the call fails. The panel is the
        helper's message, so it is edited through this — never
        through the Telethon client."""
        helper = get_helper(self.owner_id)
        token = (helper or {}).get("token") or ""
        if not token:
            return None
        return _helper_bot_api(token, method, data)

    def edit_panel(self, text, keyboard=None):
        """Edit the recorded panel message via the helper Bot API.
        Returns True when Telegram accepted the edit. Never raises
        (a failed edit is logged and the handler continues). When
        keyboard is None the message keeps its current buttons.
        Edit 44 — the panel was sent via inline mode, so its taps
        carry inline_message_id (no message) and the message must
        be edited BY that id: when the state has one, the call
        carries inline_message_id and NO chat_id / message_id keys;
        otherwise the old chat_id+message_id form.
        Edit 46 — a PHOTO panel (panel_kind='photo') is edited with
        editMessageCaption, a text panel with editMessageText. A
        caption holds at most 1024 chars (4096 for text): longer
        content is split on line boundaries — the first chunk edits
        the panel, the rest follow as new messages in the panel
        chat (the guide/specs overflow pattern)."""
        state = get_panel_state(self.owner_id)
        inline_id = state.get("inline_message_id") or ""
        chat_id = int(state.get("panel_chat_id") or 0)
        message_id = int(state.get("panel_message_id") or 0)
        if not inline_id and not (chat_id and message_id):
            return False
        is_photo = (state.get("panel_kind") or "text") == "photo"
        limit = 1024 if is_photo else 4096
        chunks = _split_panel_text(text, limit)
        if inline_id:
            data = {"inline_message_id": inline_id, "parse_mode": "HTML"}
        else:
            data = {"chat_id": chat_id, "message_id": message_id,
                    "parse_mode": "HTML"}
        data["caption" if is_photo else "text"] = chunks[0]
        if keyboard is not None:
            data["reply_markup"] = {"inline_keyboard": keyboard}
        try:
            res = self.helper_api(
                "editMessageCaption" if is_photo else "editMessageText",
                data)
        except Exception as e:
            log("panel edit failed:", e)
            return False
        if not res or not res.get("ok"):
            log("panel edit rejected")
            return False
        for chunk in chunks[1:]:
            if not self.send_panel_message(chunk):
                break
        return True

    def send_panel_message(self, text):
        """Overflow chunk into the panel's chat — Edit 53: via
        inline summon like everything helper-sent (the old Bot
        API sendMessage leaked to the bot PV from Saved Messages
        and failed in groups the bot is not in). edit_panel is
        sync, so the summon is scheduled; order of overflow
        chunks is preserved by chaining them in one task."""
        state = get_panel_state(self.owner_id)
        chat_id = int(state.get("panel_chat_id") or 0)
        if not chat_id:
            return False
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return False
        prev = getattr(self, "_panel_overflow_task", None)

        async def _send():
            if prev is not None:
                try:
                    await prev
                except Exception:
                    pass
            sent = await self._helper_inline_send(chat_id, text)
            if sent is None and self.client:
                # Inline failed: the self sends it in the SAME
                # chat — never the bot PV.
                try:
                    msg = await self.client.send_message(
                        chat_id, text, parse_mode="html")
                    self._mark_own(msg)
                except Exception as e:
                    log("panel overflow send failed:", e)

        self._panel_overflow_task = asyncio.create_task(_send())
        return True

    def _helper_connected(self):
        """Edit 52 — a helper is set AND the helper toggle is on:
        command answers then come from the HELPER bot, not the
        text self (Ali: «وقتی هلپر وصله خود هلپر جواب تمامی
        دستورات رو بده»)."""
        if not helper_is_on():
            return False
        helper = get_helper(self.owner_id)
        return bool(helper and helper.get("token")
                    and helper.get("username"))

    async def _notify(self, event, text, is_manager=False):
        """Edit 35 — a short confirmation goes INTO the command
        message: plain copyable text, no emoji, one line. The self
        owns its own messages, so editing works. A manager's message
        cannot be edited by the self, so theirs stays a plain reply
        with the same text. If the edit fails for any other reason
        (message deleted), fall back to a plain reply too.
        Edit 36 — the text is BOLD: html-escaped first (names can
        contain <>&), wrapped in <b>...</b>, parse_mode="html" on
        both the edit and the fallback reply.
        Edit 52 — when the helper is connected, the HELPER answers:
        the command message is deleted and the helper sends the
        confirmation (replying to the command's reply target when
        there is one). Where the helper cannot post (Saved
        Messages, a group it is not in) the old edit/reply path
        runs, so an answer always lands."""
        bold = "<b>%s</b>" % html.escape(text)
        if not is_manager and self._helper_connected():
            # Edit 53 — the helper answers INLINE in this chat
            # (the پنل mechanism), never via Bot API sendMessage
            # (that leaked to the helper bot's PV — Ali's bug).
            chat_id = getattr(event, "chat_id", 0) or 0
            reply_to = getattr(
                getattr(event.message, "reply_to", None),
                "reply_to_msg_id", None)
            try:
                sent = await asyncio.wait_for(
                    self._helper_inline_send(
                        chat_id, bold, reply_to=reply_to),
                    timeout=12)
            except Exception as e:
                # Edit 62: a hung/raising helper leg must fall
                # through to the edit/reply below — پینگ after
                # پنل used to vanish here with no answer at all.
                log("notify helper send failed, self fallback:", e)
                sent = None
            if sent is not None:
                self._note_self_deleted(
                    chat_id, getattr(event.message, "id", 0))
                try:
                    await event.message.delete()
                except Exception:
                    pass
                return
        if not is_manager:
            try:
                await event.message.edit(bold, parse_mode="html")
                return
            except Exception as e:
                log("notify edit failed, replying instead:", e)
        try:
            await self._reply(event, bold, parse_mode="html")
        except Exception as e:
            log("notify failed:", e)

    # ----- enemy: the SELF list (Edit 33) -----
    # Ali: "وقتی روی یکی تنظیم دشمن میزنم نمیخوام وارد دشمنان اتکر
    # بشه میخوام وارد دشمنای سلف بشه" — the enemy goes into the
    # self-bot's OWN list (selfbot_enemies), NOT the PHP bot's
    # `enemies` table. The self-bot itself replies to the enemy's
    # messages with ONLY the saved attacker texts (enemy_texts).

    async def _resolve_target(self, event):
        """(target_id, username, first_name) from a reply (group) or
        the PV peer; (None, '', '') when neither works."""
        msg = event.message
        target_id = None
        reply_to = getattr(msg, "reply_to", None)
        reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
        if reply_to_msg_id:
            try:
                target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
                target_id = getattr(target, "sender_id", None) or getattr(target, "from_id", None)
                if target_id is None:
                    sender = await target.get_sender() if hasattr(target, "get_sender") else None
                    target_id = getattr(sender, "id", None)
            except Exception as e:
                log("target: could not fetch the replied message:", e)
        if target_id is None and getattr(event, "is_private", False):
            target_id = int(event.chat_id)
        if not target_id:
            return None, "", ""
        try:
            user = await self.client.get_entity(int(target_id))
            username = getattr(user, "username", "") or ""
            first_name = getattr(user, "first_name", "") or ""
        except Exception:
            username, first_name = "", ""
        return int(target_id), username, first_name

    async def enemy_command(self, action, event, is_manager=False):
        """تنظیم دشمن / حذف دشمن / لیست دشمنان / پاکسازی دشمنان.
        Edit 35 — confirmations are written into the command message
        (plain, no emoji); the list is plain text too.
        Edit 37 — set/remove must NOT leave anything in the group
        chat: the command message is DELETED and the short bold
        confirmation goes to Saved Messages instead (the guide
        already said so — the code just didn't do it). List/clear
        keep the edit-the-command behaviour."""
        if action == "list":
            rows = get_self_enemies()
            if not rows:
                await self._notify(event, "لیست دشمنان خالیه", is_manager)
                return
            lines = ["دشمنان (%d نفر):" % len(rows)]
            for r in rows:
                who = (r.get("first_name") or "").strip()
                if r.get("username"):
                    who += " (@" + r["username"] + ")"
                lines.append("• %s" % (who or str(r["user_id"])))
            await self._notify(event, "\n".join(lines), is_manager)
            return
        if action == "clear":
            clear_self_enemies()
            await self._notify(event, "لیست دشمنان پاک شد", is_manager)
            return
        target_id, username, first_name = await self._resolve_target(event)
        if not target_id:
            await self._notify(event, "روی پیام طرف ریپلای کن", is_manager)
            return
        note = self._enemy_apply(action, target_id, username, first_name)
        # Delete the command message (nothing stays in the group
        # chat) and note it in Saved Messages. A manager's message
        # cannot always be deleted (no rights in this chat) — the
        # delete failure is only logged, the note still goes to
        # Saved Messages.
        try:
            await event.message.delete()
        except Exception as e:
            log("enemy: could not delete the command message:", e)
        try:
            sent = await self.client.send_message(
                "me", "<b>%s</b>" % html.escape(note), parse_mode="html")
            self._mark_own(sent)
        except Exception as e:
            log("enemy: note to Saved Messages failed:", e)

    @staticmethod
    def _enemy_apply(action, target_id, username, first_name):
        """Set/remove one enemy by explicit id (the DB write + the
        note text). The command path and the panel path share it."""
        who = (first_name or ("@" + username if username else str(target_id))).strip()
        if action == "set":
            add_self_enemy(target_id, username, first_name)
            return "دشمن تنظیم شد: %s" % who
        remove_self_enemy(target_id)
        return "دشمن حذف شد: %s" % who

    async def enemy_auto_reply(self, event):
        """An enemy sent a message: reply to it with a saved attacker
        text (enemy_texts ONLY). 3s cooldown per enemy so one flood of
        messages does not become a flood of replies."""
        sender_id = getattr(event, "sender_id", None)
        if not self_is_on():
            return False
        if not sender_id or not is_self_enemy(sender_id):
            return False
        now = time.time()
        if now - self._enemy_last_reply.get(int(sender_id), 0) < 3:
            return True  # still an enemy — just cooling down
        texts = get_enemy_texts()
        if not texts:
            return True
        try:
            sent = await event.reply(random.choice(texts))
            self._mark_own(sent)
            self._enemy_last_reply[int(sender_id)] = now
        except Exception as e:
            log("enemy auto-reply failed:", e)
        return True

    # ----- manager: تنظیم مدیر / حذف مدیر (command 14) -----

    async def manager_command(self, action, event, is_manager=False):
        """تنظیم مدیر / حذف مدیر / لیست مدیران / پاکسازی مدیران.
        Only the owner may do this (the dispatch enforces it).
        Edit 35 — confirmations are written into the command message
        (plain, no emoji); the list is plain text too."""
        if action == "list":
            rows = get_self_managers()
            if not rows:
                await self._notify(event, "لیست مدیران خالیه", is_manager)
                return
            lines = ["مدیران (%d نفر):" % len(rows)]
            for r in rows:
                who = (r.get("first_name") or "").strip()
                if r.get("username"):
                    who += " (@" + r["username"] + ")"
                lines.append("• %s" % (who or str(r["user_id"])))
            await self._notify(event, "\n".join(lines), is_manager)
            return
        if action == "clear":
            clear_self_managers()
            await self._notify(event, "لیست مدیران پاک شد", is_manager)
            return
        target_id, username, first_name = await self._resolve_target(event)
        if not target_id:
            await self._notify(event, "روی پیام طرف ریپلای کن", is_manager)
            return
        await self._notify(
            event,
            self._manager_apply(action, target_id, username, first_name),
            is_manager,
        )

    @staticmethod
    def _manager_apply(action, target_id, username, first_name):
        """Set/remove one manager by explicit id (the DB write + the
        note text). The command path and the panel path share it."""
        who = (first_name or ("@" + username if username else str(target_id))).strip()
        if action == "set":
            add_self_manager(target_id, username, first_name)
            return "مدیر تنظیم شد: %s — دستور با نقطه (.پینگ)" % who
        remove_self_manager(target_id)
        return "مدیر حذف شد: %s" % who

    # ----- specs / id / video_note (commands 15-17, Edit 34) -----

    async def build_specs_text(self):
        """مشخصات (command 16): the self's specs — the account, the
        subscription remaining, the command states, the video-link
        500 MB bar, and (owners/admins only, Edit 50) the Railway
        trial status. Returns the text (HTML); the command path
        replies it, the panel action edits it into the panel."""
        # Edit 50 audit — the name/id came from the connect-time
        # cache (self.me), so a rename (or a dropped client leaving
        # me=None) made مشخصات look «reset» («اکانت: -»). Fetch
        # fresh like the panel does; cached is the fallback.
        me = await self._refresh_me()
        name = ""
        username = ""
        uid = ""
        if me is not None:
            first = getattr(me, "first_name", "") or ""
            last = getattr(me, "last_name", "") or ""
            name = (first + (" " + last if last else "")).strip()
            username = getattr(me, "username", "") or ""
            uid = str(getattr(me, "id", "") or "")
        up = max(0, int(time.time() - getattr(self, "_started_at", time.time())))
        hours, rem = divmod(up, 3600)
        mins, _secs = divmod(rem, 60)
        # Edit 38 — the helper bot (command 20) and the
        # video-to-link limit (command 21). Edit 39 — the helper is
        # per-user: this process reads ITS OWN account's row.
        helper = get_helper(self.owner_id)
        helper_line = (
            "@" + helper["username"]
            if helper and helper.get("username")
            else "تنظیم نشده"
        )
        # Edit 50 — the 500 MB video-to-link pool as a bar +
        # percentage REMAINING (حذف progress-bar style); the main
        # owner is unlimited and gets no bar.
        if self.is_owner:
            video_link_line = "بدون محدودیت"
        else:
            remaining, pct = video_link_remaining()
            video_link_line = "%s %d%% مونده (%d از 500 مگابایت)" % (
                video_link_bar(pct), pct,
                int(round(remaining / (1024 * 1024))),
            )
        # Edit 50 audit — مشخصات never showed the subscription
        # remaining (only the photo panel / mini app did); reuse
        # the panel's exact value format.
        sub_line = subscription_box_value(
            self.owner_id, get_account_row(self.owner_id))
        lines = [
            "<b>\U0001f4cb مشخصات سلف:</b>",
            "",
            "\U0001f464 اکانت: <b>%s</b>%s"
            % (name or "-", (" (@" + username + ")") if username else ""),
            "\U0001f194 آیدی عددی: <code>%s</code>" % (uid or "-"),
            "⏱ روشن از: %d ساعت و %d دقیقه پیش" % (hours, mins),
            "\U0001f4c5 مدت زمان اشتراک: %s" % sub_line,
            "",
            "\U0001f550 ساعت: %s"
            % ("روشن" if get_state("clock_on", "0") == "1" else "خاموش"),
            "\U0001f524 فونت ساعت: %s"
            % ("روشن" if get_state("font_clock_on", "0") == "1" else "خاموش"),
            "\U0001f4dd ساعت بیو: %s"
            % ("روشن" if get_state("bio_clock_on", "0") == "1" else "خاموش"),
            "\U0001f58b فونت ساعت بیو: %s"
            % ("روشن" if get_state("font_bio_clock_on", "0") == "1" else "خاموش"),
            "\U0001f441 ریسنت: %s"
            % ("روشن" if get_state("recent_on", "0") == "1" else "خاموش"),
            "⬇️ دانلودر: %s"
            % ("روشن" if get_state("downloader_on", "0") == "1" else "خاموش"),
            "\U0001f465 دشمنان: %d نفر" % len(get_self_enemies()),
            "\U0001f6e1 مدیران: %d نفر" % len(get_self_managers()),
            "\U0001f916 هلپر: %s" % helper_line,
            "\U0001f517 تبدیل به لینک: %s" % video_link_line,
        ]
        # Edit 50 — the Railway trial numbers are for owners and
        # admins who have a self ONLY (Ali's rule); a regular
        # subscriber's مشخصات has no trial section at all, and the
        # fetch is not even attempted for them.
        if self.is_owner:
            # Edit 52 — remaining server space, main owner only
            # (the volume is 500 MB; Ali wants to see it here).
            free, total = storage_free_bytes()
            if total:
                lines += [
                    "",
                    "💾 فضای ذخیره سرور: <b>%s</b> خالی از %s"
                    % (format_file_size(free), format_file_size(total)),
                ]
        # Edit 62 — after a Railway transfer the migration's
        # railway_server_info shows the NEW server here; absent
        # state = no lines, current behaviour untouched.
        lines += server_specs_lines(
            owner_view=is_owner_or_admin(self.owner_id))
        lines += railway_server_info_lines()
        if not is_owner_or_admin(self.owner_id):
            return "\n".join(lines)
        lines += ["", "<b>\U0001f682 وضعیت تریال ریلوی:</b>"]
        trial = fetch_railway_trial()
        cached_at = 0
        if trial_has_numbers(trial):
            cache_railway_trial(trial)
        else:
            # Fetch failed (or came back empty): show the last
            # known numbers instead of an empty-looking block.
            trial, cached_at = cached_railway_trial()
        if not trial_has_numbers(trial):
            if not (os.environ.get("RAILWAY_API_TOKEN") or ""):
                lines.append(
                    "⚠️ معلوم نیست — توکن Railway تنظیم نشده. "
                    "توی ریلوی برو توی Account Settings → Tokens یه توکن بساز "
                    "و به‌عنوان RAILWAY_API_TOKEN توی Variables سرویس اضافه کن."
                )
            else:
                # The token IS set — the request to Railway failed
                # (its edge rejects plain requests with 403). Say so
                # instead of pretending the token is missing.
                lines.append(
                    "⚠️ توکن تنظیمه ولی نتونستم وضعیت تریال رو از ریلوی بگیرم — "
                    "ریلوی درخواست رو رد کرد. یه بار دیگه بزن؛ اگه بازم نشد خبرم کن."
                )
            return "\n".join(lines)
        used = _trial_number(trial.get("currentUsage"))
        left = trial_remaining(trial)
        days = _trial_number(trial.get("trialDaysRemaining"))
        if used is not None:
            lines.append("\U0001f4c8 استفاده شده: <b>$%.2f</b>" % used)
        if left is not None:
            lines.append("\U0001f4b0 مونده: <b>$%.2f</b>" % left)
        if days is not None:
            lines.append("\U0001f4c5 روزهای مونده تریال: <b>%d روز</b>" % int(days))
        if trial.get("isTrialing") is False:
            lines.append("ℹ️ تریال تموم شده — اشتراک فعاله.")
        if cached_at:
            age = max(0, int(time.time()) - cached_at)
            if age < 3600:
                age_text = "%d دقیقه" % max(1, age // 60)
            elif age < 86400:
                age_text = "%d ساعت" % (age // 3600)
            else:
                age_text = "%d روز" % (age // 86400)
            lines.append(
                "ℹ️ ریلوی الان جواب نداد — این آخرین وضعیت ثبت‌شده‌ست (%s پیش)."
                % age_text
            )
        return "\n".join(lines)

    async def specs_command(self, event):
        """مشخصات (command 16): reply with the specs text.
        Edit 52 — when the helper is connected the HELPER sends it,
        with the red glass «پاکسازی فضای ذخیره» button under it
        (Ali's spec); the command message is deleted. Where the
        helper cannot post, the self replies as before (no button
        — a user account cannot send inline buttons)."""
        text = await self.build_specs_text()
        if self._helper_connected():
            keyboard = [[{
                "text": "پاکسازی فضای ذخیره",
                "callback_data": "hsp:wipe",
                "style": "danger",
            }]]
            sent = await self._helper_inline_send(
                getattr(event, "chat_id", 0) or 0, text,
                keyboard=keyboard)
            if sent is not None:
                self._note_self_deleted(
                    getattr(event, "chat_id", 0),
                    getattr(event.message, "id", 0))
                try:
                    await event.message.delete()
                except Exception:
                    pass
                return
        await self._reply(event, text)

    async def id_command(self, event):
        """آیدی (command 17): reply to someone (or a PV peer) ->
        their profile photo (best effort) with their username,
        numeric id and other specs."""
        target_id, _username, _first = await self._resolve_target(event)
        if not target_id:
            await self._reply(
                event,
                "<b>❌ روی پیام طرف ریپلای کن</b> — توی گروه باید روی پیام اون شخص ریپلای بزنی؛ توی پیوی لازم نیست.",
            )
            return
        try:
            user = await self.client.get_entity(int(target_id))
        except Exception:
            await self._reply(event, "<b>❌ اون کاربر پیدا نشد</b>.")
            return
        first = getattr(user, "first_name", "") or ""
        last = getattr(user, "last_name", "") or ""
        name = (first + (" " + last if last else "")).strip()
        uname = getattr(user, "username", "") or ""
        lines = [
            "<b>\U0001f464 پروفایل:</b>",
            "",
            "\U0001f4db اسم: <b>%s</b>" % (name or "-"),
            "\U0001f194 آیدی: %s" % (("@" + uname) if uname else "—"),
            "\U0001f522 آیدی عددی: <code>%d</code>" % int(target_id),
            "\U0001f916 ربات: %s" % ("بله" if getattr(user, "bot", False) else "خیر"),
            "\u2b50 پریمیوم: %s" % ("بله" if getattr(user, "premium", False) else "خیر"),
            "\u2705 تایید شده: %s" % ("بله" if getattr(user, "verified", False) else "خیر"),
        ]
        text = "\n".join(lines)
        photo_path = None
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            photo_path = os.path.join(CACHE_DIR, "id_%d.jpg" % int(target_id))
            got = await self.client.download_profile_photo(
                int(target_id), file=photo_path
            )
            if not got or not os.path.exists(photo_path) or os.path.getsize(photo_path) == 0:
                photo_path = None
        except Exception as e:
            log("id: profile photo failed:", e)
            photo_path = None
        try:
            if photo_path:
                sent = await self.client.send_file(
                    event.chat_id, photo_path, caption=text,
                    parse_mode="html", reply_to=getattr(event.message, "id", None),
                )
                self._mark_own(sent)
            else:
                await self._reply(event, text)
        finally:
            if photo_path:
                try:
                    os.remove(photo_path)
                except OSError:
                    pass

    async def video_note_command(self, event, target=None, src_path=None,
                                 dest_chat_id=None, panel=False):
        """تبدیل به ویدیو مسیج (command 18): reply to a video ->
        convert it to a round video message (square crop, max 60s)
        and send it. Edit 42 — the panel params work as in
        make_sticker: the target message + an already-downloaded
        file, the video message goes to dest_chat_id, the outcome
        is returned as (ok, text)."""
        msg = event.message if event is not None else None
        if target is None:
            reply_to = getattr(msg, "reply_to", None) if msg is not None else None
            reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
            if not reply_to_msg_id:
                err = "<b>❌ روی یه ویدیو ریپلای کن</b> — بعد دستور تبدیل به ویدیو مسیج رو بزن."
                if not panel:
                    await self._reply(event, err)
                return False, err
            try:
                target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
            except Exception:
                target = None
            if target is None:
                err = "<b>❌ پیام ریپلای‌شده پیدا نشد</b>."
                if not panel:
                    await self._reply(event, err)
                return False, err
        kind = self._media_kind(target)
        if kind not in ("video", "ttl_video", "video_note"):
            err = "<b>❌ اون پیام ویدیو نیست</b> — روی یه ویدیو ریپلای کن."
            if not panel:
                await self._reply(event, err)
            return False, err
        if shutil.which("ffmpeg") is None:
            err = "<b>❌ تبدیل ویدیو مسیج در دسترس نیست</b> — ffmpeg نصب نشده."
            if not panel:
                await self._reply(event, err)
            return False, err
        dest = dest_chat_id if dest_chat_id is not None else (
            event.chat_id if event is not None else None)
        tag = int(time.time())
        src = src_path or os.path.join(CACHE_DIR, "vn_%d.mp4" % tag)
        out = os.path.join(CACHE_DIR, "vn_%d_round.mp4" % tag)
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            if src_path is None:
                got = await target.download_media(file=src)
                if not got or not os.path.exists(src) or os.path.getsize(src) == 0:
                    raise RuntimeError("download failed")
            res = subprocess.run(
                ["ffmpeg", "-y", "-i", src, "-vf",
                 "crop=min(iw\\,ih):min(iw\\,ih),scale=480:480",
                 "-t", "60", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "128k", out],
                capture_output=True, timeout=120,
            )
            if res.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
                raise RuntimeError("ffmpeg failed")
            sent = await self.client.send_file(
                dest, out, video_note=True,
                reply_to=(msg.id if msg is not None and not panel else None),
            )
            self._mark_own(sent)
            return True, "ویدیو مسیج ساخته شد"
        except Exception as e:
            log("video_note failed:", e)
            err = "<b>❌ ویدیو مسیج ساخته نشد</b> — %s" % str(e)[:80]
            if not panel:
                await self._reply(event, err)
            return False, err
        finally:
            for pth in (src, out):
                try:
                    os.remove(pth)
                except OSError:
                    pass

    # ----- downloader: دانلودر روشن / خاموش (command 15) -----

    async def set_downloader(self, on, event, is_manager=False):
        set_state("downloader_on", "1" if on else "0")
        await self._notify(
            event, "دانلودر روشن شد" if on else "دانلودر خاموش شد", is_manager
        )

    async def handle_media_link(self, event, own=False):
        """An Instagram/TikTok/YouTube-Shorts link in the self owner's
        OWN outgoing message (Edit 35 — other people's links are never
        handled): delete the link message IMMEDIATELY (Edit 34 — Ali:
        it must go in place, not after the download), then download
        the video and send it with NO caption. Returns True when a
        link was handled.
        Edit 37 — the delete is retried once: a transient failure
        (a hiccup, a FloodWait) used to leave the link sitting in the
        chat, which is exactly the rare bug Ali reported. Both
        failures are logged."""
        msg = event.message
        text = (getattr(msg, "text", None) or "").strip()
        link = find_media_link(text)
        if not link:
            return False
        # Edit 35 — a short TikTok link (vt/vm.tiktok.com) redirects
        # to the canonical URL; resolve it before downloading.
        link = resolve_short_media_link(link)
        # Edit 39 — a youtu.be Shorts link is normalized to the
        # canonical /shorts/ form before it reaches the gfwdev API.
        if is_shorts_url(link):
            link = normalize_shorts_url(link)
        if not downloader_is_on() or not self_is_on():
            return False
        chat_id = getattr(event, "chat_id", None) or "me"
        out_path = os.path.join(
            CACHE_DIR, "dl_%s_%s.mp4" % (chat_id, getattr(msg, "id", 0))
        )
        # Delete first, download after — the link is gone the moment
        # the downloader sees it, even if the video takes a while.
        deleted = False
        for attempt in range(2):
            try:
                await msg.delete()
                deleted = True
                break
            except Exception as e:
                log("downloader: could not delete the link message (attempt %d):" % (attempt + 1), e)
                if attempt == 0:
                    await asyncio.sleep(1)
        if not deleted:
            log("downloader: link message could not be deleted, downloading anyway")
        # Edit 38 — YouTube Shorts ONLY: try the gfwdev API first
        # (the yt-dlp Shorts path is broken on Ali's side). A Shorts
        # video is sent WITH its title as the caption and its
        # thumbnail — unlike IG/TikTok, which send without a caption.
        # No key, an API failure, or no mp4 in the answer falls back
        # to the yt-dlp path, so Shorts still work without the key.
        caption = None
        thumb_path = None
        ok = False
        fail_reason = None
        os.makedirs(CACHE_DIR, exist_ok=True)
        # Edit 50 — Shorts quality picker (helper ON): the link is
        # already deleted; the helper sends the thumbnail photo
        # with quality buttons + کنسل, and the tap downloads that
        # quality. Helper OFF / no helper / picker send refused
        # (helper not in this chat) -> the direct download below,
        # exactly as before.
        if is_shorts_url(link) and helper_is_on() \
                and os.environ.get("GFWDEV_LICENSE"):
            if await self._shorts_picker(link, chat_id):
                return True
        if is_shorts_url(link):
            if os.environ.get("GFWDEV_LICENSE"):
                # Edit 39 — the reason comes back now: a bare False
                # used to hide the API's own message and the video
                # download failure alike. Edit 41 — the blocking
                # download runs in a thread so the self-bot's event
                # loop isn't stalled while a video downloads.
                ok, title, thumb_url, fail_reason = await asyncio.to_thread(
                    download_shorts_via_gfwdev, link, out_path)
                if ok:
                    caption = title or None
                    if thumb_url:
                        thumb_path = os.path.join(
                            CACHE_DIR, "dl_%s_%s_thumb.jpg" % (chat_id, getattr(msg, "id", 0))
                        )
                        if not _download_url_to_file(thumb_url, thumb_path):
                            thumb_path = None
                else:
                    log("downloader: gfwdev Shorts failed (%s), falling back to yt-dlp"
                        % (fail_reason or "unknown"))
            else:
                # Edit 39 — a missing key used to skip gfwdev in
                # total silence and fall through to yt-dlp (which is
                # bot-checked from Railway's IP). Say so in the log.
                log("downloader: no GFWDEV_LICENSE — Shorts via yt-dlp")
        if not ok:
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                # Edit 41 — the yt-dlp subprocess is blocking too;
                # run it in a thread like the gfwdev download.
                ok = await asyncio.to_thread(download_media_link, link, out_path)
            except Exception as e:
                log("downloader failed:", e)
                ok = False
        if not ok:
            if own:
                # The link message is already deleted, so a reply to
                # it would fail — send the error as a plain message.
                # Edit 35 — short, plain, no emoji. Edit 39 — a
                # Shorts failure carries the brief reason; Edit 40 —
                # the SPECIFIC reason (the old hardcoded "یوتیوب
                # جواب نداد" blamed YouTube for every failure).
                notice = "دانلود نشد"
                if is_shorts_url(link) and fail_reason:
                    notice = _shorts_fail_notice(fail_reason)
                try:
                    sent = await self.client.send_message(
                        chat_id, notice, parse_mode=None)
                    self._mark_own(sent)
                except Exception as e:
                    log("downloader error notice failed:", e)
            return True  # a link was found (and already deleted)
        try:
            # Edit 54 — downloads arrive via the helper inline.
            if not await self._deliver_file_inline(
                    chat_id, out_path, "video", caption=caption):
                sent = await self.client.send_file(
                    chat_id, out_path, caption=caption,
                    thumb=thumb_path)
                self._mark_own(sent)
        except Exception as e:
            log("downloader send failed:", e)
            if own:
                try:
                    sent = await self.client.send_message(
                        chat_id, "دانلود نشد: %s" % str(e)[:80], parse_mode=None)
                    self._mark_own(sent)
                except Exception as e2:
                    log("downloader error notice failed:", e2)
        finally:
            for pth in (out_path, thumb_path):
                if pth:
                    try:
                        os.remove(pth)
                    except OSError:
                        pass
        return True

    async def _shorts_picker(self, link, chat_id):
        """Edit 50/53 — Shorts quality picker as a helper INLINE
        photo message in this chat (thumbnail + quality buttons +
        کنسل) — works in Saved Messages and groups too, never
        the bot PV. Returns True when the picker is up."""
        if not self._helper_connected():
            return False
        ok, title, thumb, cands, _reason = await asyncio.to_thread(
            _gfwdev_shorts_info, link)
        if not ok or not cands:
            return False
        options = shorts_quality_options(cands)
        if not options:
            return False
        token = secrets.token_hex(6)
        kb = shorts_picker_keyboard(options, token)
        caption = (title or "کیفیت رو انتخاب کن")[:1000]
        sent = await self._helper_inline_send(
            chat_id, text=caption, keyboard=kb,
            photo_url=thumb or None, caption=caption)
        if sent is None:
            log("shorts picker: inline summon failed, "
                "direct download instead")
            return False
        set_state("shorts_picker", json.dumps({
            "token": token, "chat_id": chat_id,
            "message_id": sent["msg_id"],
            "url": link, "title": title or "",
            "options": options, "ts": int(time.time()),
        }, ensure_ascii=False))
        log("shorts picker: %d qualities offered in chat %s"
            % (len(options), chat_id))
        return True

    async def _exec_action_shorts_download(self, payload):
        """Edit 50 — a quality was tapped on the picker: download
        that quality, send the video, clean the picker up."""
        try:
            picker = json.loads(get_state("shorts_picker", "") or "{}")
        except Exception:
            picker = {}
        if not picker or picker.get("token") != payload.get("token"):
            log("shorts download: stale picker tap ignored")
            return
        options = picker.get("options") or []
        try:
            idx = int(payload.get("index"))
        except (TypeError, ValueError):
            idx = -1
        if idx < 0 or idx >= len(options):
            return
        chat_id = int(picker.get("chat_id") or 0)
        picker_msg = int(picker.get("message_id") or 0)
        quality = int(options[idx].get("quality") or 0)
        set_state("shorts_picker", "")
        os.makedirs(CACHE_DIR, exist_ok=True)
        out_path = os.path.join(
            CACHE_DIR, "dl_%s_pick.mp4" % chat_id)
        ok, title, thumb, reason = await asyncio.to_thread(
            download_shorts_quality, picker.get("url") or "",
            quality, out_path)
        if not ok:
            # The picker becomes the failure notice + a dismiss
            # button (بستن), edited by inline_message_id.
            notice = _shorts_fail_notice(reason)
            kb = [[_panel_button(
                "بستن", "hq:cancel:%s" % picker.get("token"),
                "danger")]]
            inline_id = str(payload.get("inline_message_id") or "")
            if inline_id:
                if not self._helper_inline_edit(
                        inline_id, notice, kb, caption=True):
                    self._helper_inline_edit(
                        inline_id, notice, kb)
            return
        thumb_path = None
        if thumb:
            thumb_path = os.path.join(
                CACHE_DIR, "dl_%s_pick_thumb.jpg" % chat_id)
            if not _download_url_to_file(thumb, thumb_path):
                thumb_path = None
        try:
            if not await self._deliver_file_inline(
                    chat_id, out_path, "video",
                    caption=(title or picker.get("title")
                             or None)):
                sent = await self.client.send_file(
                    chat_id, out_path,
                    caption=(title or picker.get("title")
                             or None),
                    thumb=thumb_path)
                self._mark_own(sent)
        except Exception as e:
            log("shorts picker send failed:", e)
        finally:
            for pth in (out_path, thumb_path):
                if pth:
                    try:
                        os.remove(pth)
                    except OSError:
                        pass
        # Clean up the picker (Telethon: the self's own
        # inline-sent message, deletable in any chat).
        if chat_id and picker_msg:
            try:
                await self.client.delete_messages(
                    chat_id, [picker_msg])
                self._note_self_deleted(chat_id, picker_msg)
            except Exception as e:
                log("shorts picker cleanup failed:", e)

    # ----- ping measurement (the mini app ping box) -----

    async def measure_ping(self):
        """One real API round trip, in ms (None on failure). A full
        user-profile fetch does real server work, so the number is
        bigger and varies — like the پینگ command's send
        measurement — instead of the bare MTProto ping, which is
        always 2-3ms to the nearby DC and looks fake. Falls back to
        the bare ping if the fetch fails."""
        if not self.client:
            return getattr(self, "_last_ping_ms", None)
        # Edit 90: پینگ hammered GetFullUser every tap and
        # queued behind panel MTProto work («پینگم همینطور»).
        # 8s cache: repeat taps answer instantly.
        if (self._last_ping_ms is not None
                and time.time() - self._last_ping_at < 8):
            return self._last_ping_ms
        try:
            t0 = time.monotonic()
            # Edit 62: bounded — پینگ must answer even while a
            # panel compose/handoff is in flight; an unbounded
            # MTProto call on a busy connection queued it forever.
            await asyncio.wait_for(
                self.client(GetFullUserRequest(
                    self.me if self.me else "me")),
                timeout=2.5)
            _ms90 = int((time.monotonic() - t0) * 1000)
            self._last_ping_ms = _ms90
            self._last_ping_at = time.time()
            return _ms90
        except Exception as e:
            log("ping measure (full user) failed, falling back to PingRequest:", e)
        try:
            t0 = time.monotonic()
            await asyncio.wait_for(
                self.client(PingRequest(
                    ping_id=random.randint(1, 2 ** 31))),
                timeout=3)
            _ms90 = int((time.monotonic() - t0) * 1000)
            self._last_ping_ms = _ms90
            self._last_ping_at = time.time()
            return _ms90
        except Exception as e:
            log("ping measure failed:", e)
            return getattr(self, "_last_ping_ms", None)

    async def maybe_measure_ping(self, force=False):
        """Measure the ping when the mini app asked for one
        (ping_requested_at set) or every 30s; store it in state."""
        if not self.client or not self.me:
            return
        now = time.time()
        requested = get_state("ping_requested_at", "0")
        if not force and requested == "0" and now - self._last_ping_at < 30:
            return
        ms = await self.measure_ping()
        if ms is not None:
            set_state("last_ping_ms", str(ms))
            set_state("last_ping_at", str(int(now)))
            self._last_ping_at = now
        if requested != "0":
            set_state("ping_requested_at", "0")

    # ----- update: recover missed TTL media from a PV's history -----

    async def _update_core(self, username, chat_id):
        """آپدیت [@یوزرنیم] — fetch a PV's recent history and save
        any timed photo/video/voice that is not already in the recent
        cache (i.e. it arrived while the self-bot was offline).
        `chat_id` is the PV to check (0 = unknown — the username is
        required then). Returns the outcome text (HTML); the command
        path replies it, the panel action edits it into the panel."""
        if username:
            try:
                user = await self.client.get_entity(username)
                chat_id = int(getattr(user, "id", 0))
            except Exception:
                return "<b>❌ اون یوزرنیم پیدا نشد</b>."
        elif not chat_id:
            return (
                "<b>❌ یوزرنیم رو بده</b> — مثال: <code>آپدیت @kspslmsb</code>"
            )
        try:
            history = await self.client.get_messages(chat_id, limit=50)
        except Exception as e:
            return "<b>❌ نتونستم پیوی رو بخونم</b> — %s" % str(e)[:80]
        saved = 0
        missed = 0
        for m in history or []:
            if m is None or getattr(m, "out", False):
                continue
            ttl = getattr(getattr(m, "media", None), "ttl_seconds", None)
            if not ttl:
                continue
            if get_cached(chat_id, m.id):
                continue  # already handled by the recent flow
            kind = self._media_kind(m)
            if not kind:
                continue
            try:
                ext = ""
                if getattr(m, "file", None) and getattr(m.file, "ext", None):
                    ext = m.file.ext
                path = os.path.join(
                    CACHE_DIR, "upd_%s_%s%s" % (chat_id, m.id, ext))
                got = await m.download_media(file=path)
                if not got or not os.path.exists(path) or os.path.getsize(path) == 0:
                    missed += 1
                    continue
                cache_message(
                    chat_id, m.id,
                    getattr(m, "sender_id", None),
                    "", "", int(m.date.timestamp()) if getattr(m, "date", None) else int(time.time()),
                    m.text or "", kind, path,
                )
                sender = None
                try:
                    sender = await m.get_sender()
                except Exception:
                    pass
                name = (getattr(sender, "first_name", "") or "").strip()
                uname = (getattr(sender, "username", "") or "").strip()
                who = name + (" (@" + uname + ")" if uname else "")
                header = (
                    "<b>🗑 پیام حذف‌شده</b>\n"
                    "👤 " + (who or "ناشناس") + "\n"
                    "🕐 " + tehran_stamp(int(m.date.timestamp()) if getattr(m, "date", None) else int(time.time()))
                )
                await self.save_media_to_saved_messages(path, kind, header, m.text or "")
                saved += 1
            except Exception as e:
                log("update: recovery failed for", chat_id, m.id, e)
                missed += 1
        if saved:
            return (
                "<b>✅ آپدیت تموم شد</b> — %d پیام تایم‌دار سیو شد.%s"
                % (saved, " (%d تا قابل بازیابی نبود)" % missed if missed else "")
            )
        return (
            "<b>✅ آپدیت تموم شد</b> — چیزی برای سیو کردن پیدا نشد.%s"
            % (" (%d تا قابل بازیابی نبود)" % missed if missed else "")
        )

    async def update_command(self, username, event):
        """آپدیت [@یوزرنیم] — the command path: the PV is the chat
        the command was typed in (when it is a PV)."""
        chat_id = int(event.chat_id) if getattr(event, "is_private", False) else 0
        await self._reply(event, await self._update_core(username, chat_id))

    # ----- sticker: reply to a photo -> a WebP sticker -----

    async def make_sticker(self, event, target=None, src_path=None,
                           dest_chat_id=None, panel=False):
        """ساخت استیکر — reply to a photo; it is resized to 512x512
        WebP and sent back as a sticker. Edit 42 — the panel path
        passes the target message (the panel reply itself) and an
        already-downloaded file, and the sticker goes to
        dest_chat_id (the panel's chat): then nothing is replied to
        a command message (there is none) — the outcome is returned
        as (ok, text). Returns (ok, text) in both paths; the command
        path still replies its errors itself."""
        msg = event.message if event is not None else None
        if target is None:
            reply_to = getattr(msg, "reply_to", None) if msg is not None else None
            reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
            if not reply_to_msg_id:
                err = "<b>❌ روی یه عکس ریپلای کن</b> — ساخت استیکر روی عکس کار می‌کنه."
                if not panel:
                    await self._reply(event, err)
                return False, err
            try:
                target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
            except Exception:
                target = None
        if target is None or self._media_kind(target) != "photo":
            err = "<b>❌ روی یه عکس ریپلای کن</b> — پیام ریپلای‌شده عکس نیست."
            if not panel:
                await self._reply(event, err)
            return False, err
        try:
            from PIL import Image
        except ImportError:
            err = "<b>❌ ساخت استیکر در دسترس نیست</b> — کتابخانه تصویر نصب نشده."
            if not panel:
                await self._reply(event, err)
            return False, err
        dest = dest_chat_id if dest_chat_id is not None else (
            event.chat_id if event is not None else None)
        src = src_path or os.path.join(CACHE_DIR, "stk_%s.jpg" % int(time.time()))
        out = os.path.join(CACHE_DIR, "stk_%s.webp" % int(time.time()))
        try:
            if src_path is None:
                got = await target.download_media(file=src)
                if not got or not os.path.exists(src):
                    raise RuntimeError("download failed")
            img = Image.open(src).convert("RGBA")
            img.thumbnail((512, 512), Image.LANCZOS)
            img.save(out, "WEBP")
            # Edit 54 — the made sticker comes from the HELPER
            # inline in this chat (not the account / GIFs).
            if not await self._deliver_file_inline(
                    dest, out, "sticker",
                    reply_to=(msg.id if msg is not None
                              and not panel else None)):
                sent = await self.client.send_file(
                    dest, out,
                    attributes=[DocumentAttributeSticker(alt="✨", stickerset=InputStickerSetEmpty())],
                    reply_to=(msg.id if msg is not None and not panel else None))
                self._mark_own(sent)
            return True, "استیکر ساخته شد"
        except Exception as e:
            log("make_sticker failed:", e)
            err = "<b>❌ استیکر ساخته نشد</b> — %s" % str(e)[:80]
            if not panel:
                await self._reply(event, err)
            return False, err
        finally:
            for p in (src, out):
                try:
                    os.remove(p)
                except OSError:
                    pass

    # ----- gif: reply to a photo or video -> a GIF -----

    async def make_gif(self, event, target=None, src_path=None,
                       dest_chat_id=None, panel=False):
        """تبدیل به گیف — reply to a photo (PIL static GIF) or a
        video (Edit 57: muted MP4 animation via ffmpeg, sent as
        Telegram animation/GIF — full color, small, loops).
        Edit 42 — the panel params work as in make_sticker: the
        target message + an already-downloaded file, the result
        goes to dest_chat_id, outcome is (ok, text)."""
        msg = event.message if event is not None else None
        if target is None:
            reply_to = getattr(msg, "reply_to", None) if msg is not None else None
            reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
            if not reply_to_msg_id:
                err = "<b>❌ روی یه عکس یا ویدیو ریپلای کن</b> — تبدیل به گیف روی عکس و ویدیو کار می‌کنه."
                if not panel:
                    await self._reply(event, err)
                return False, err
            try:
                target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
            except Exception:
                target = None
            if target is None:
                err = "<b>❌ پیام ریپلای‌شده پیدا نشد</b>."
                if not panel:
                    await self._reply(event, err)
                return False, err
        kind = self._media_kind(target) if target is not None else ""
        if kind not in ("photo", "video"):
            err = "<b>❌ روی یه عکس یا ویدیو ریپلای کن</b> — پیام ریپلای‌شده عکس یا ویدیو نیست."
            if not panel:
                await self._reply(event, err)
            return False, err
        dest = dest_chat_id if dest_chat_id is not None else (
            event.chat_id if event is not None else None)
        src = src_path or os.path.join(CACHE_DIR, "gif_%s_src%s" % (int(time.time() * 1000), ".jpg" if kind == "photo" else ".mp4"))
        # Edit 57 — video output is an MP4 animation (.mp4 +
        # DocumentAttributeAnimated), photo stays a static GIF.
        # Distinct name from src (both were gif_<ts>.mp4 in the
        # same second — ffmpeg refuses input == output).
        out = os.path.join(CACHE_DIR, "gif_%s_out%s" % (
            int(time.time() * 1000),
            ".gif" if kind == "photo" else ".mp4"))
        deliver_kind = "gif" if kind == "photo" else "animation"
        try:
            if src_path is None:
                got = await target.download_media(file=src)
                if not got or not os.path.exists(src):
                    raise RuntimeError("download failed")
            if kind == "photo":
                from PIL import Image
                img = Image.open(src).convert("RGB")
                # Edit 56 — same 720 cap as video (was 480).
                img.thumbnail((GIF_MAX_WIDTH, GIF_MAX_WIDTH),
                              Image.LANCZOS)
                img.save(out, "GIF")
            else:
                if shutil.which("ffmpeg") is None:
                    err = "<b>❌ تبدیل ویدیو به گیف در دسترس نیست</b> — ffmpeg نصب نشده."
                    if not panel:
                        await self._reply(event, err)
                    return False, err
                # Edit 57 — muted faststart MP4 animation,
                # preserved resolution/fps; in a thread, not
                # blocking the event loop.
                await asyncio.to_thread(
                    convert_video_to_animation, src, out)
            if not await self._deliver_file_inline(
                    dest, out, deliver_kind,
                    reply_to=(msg.id if msg is not None
                              and not panel else None)):
                attrs = ([DocumentAttributeAnimated()]
                         if deliver_kind == "animation"
                         else None)
                sent = await self.client.send_file(
                    dest, out, attributes=attrs,
                    reply_to=(msg.id if msg is not None and not panel else None))
                self._mark_own(sent)
            return True, "گیف ساخته شد"
        except Exception as e:
            log("make_gif failed:", e)
            err = "<b>❌ گیف ساخته نشد</b> — %s" % str(e)[:80]
            if not panel:
                await self._reply(event, err)
            return False, err
        finally:
            for p in (src, out):
                try:
                    os.remove(p)
                except OSError:
                    pass

    async def dispatch_command(self, key, payload, event, is_manager=False):
        """Run one parsed command. `is_manager` = a manager's
        dot-prefixed command (only MANAGER_COMMANDS may run)."""

        # Edit 57 — global kill-switches: a disabled feature's
        # typed command is refused cleanly for every user.
        _feat = {
            "guide": "guide", "ping": "ping", "install": "install",
            "clock": "clock_on", "bio_clock": "bio_clock_on",
            "font_clock": "font_clock_on",
            "font_bio_clock": "font_bio_clock_on",
            "recent": "recent", "download": "download",
            "enemy": "enemy", "update": "update",
            "sticker": "sticker", "gif": "gif",
            "manager": "manager", "downloader": "downloader",
            "specs": "specs", "id": "id",
            "video_note": "videonote", "save": "save",
            "set_helper": "sethelper",
            "delete_helper": "sethelper",
            "video_link": "videolink", "fun": "fun",
            "delete": "delete", "spam_method": "spam_method",
            "delete_account": "delete_account", "pv": "pv",
            "proxy": "proxy", "autoclicker": "autoclicker",
            "group": "group", "chat": "chat", "game": "games",
            "spam": "spam",
        }.get(key)
        if key == "misc":
            _feat = {"presence": "misc", "currency": "currency",
                     "lastseen": "lastseen",
                     "counter": "counter"}.get(
                         (payload or ("",))[0], "misc")
        if _feat and not global_feature_enabled(_feat):
            await self._notify(
                event, "این گزینه توسط مالک اصلی غیرفعال شده",
                is_manager)
            return
        if key == "panel":
            # Edit 41 — the helper bot is SUMMONED into this chat
            # (inline_query + click): the panel arrives as the
            # BOT's message, right where پنل was typed, with the
            # gradient + working buttons. No helper set, the helper
            # toggle off, or the summon failing all fall back to
            # the copyable text panel (COMMANDS_TEXT, Item B).
            try:
                summoned = False
                if helper_is_on():
                    summoned = await self.summon_helper_panel(event)
                if not summoned:
                    # Edit 77: the fallback reconnects + resolves
                    # instead of dying on the same disconnected
                    # client / PeerUser that killed the summon.
                    await self._panel_text_fallback(event)
            except Exception as e:
                # Edit 62: NEVER swallow پنل — an exception used
                # to leave the command with no answer at all.
                log("panel failed, text fallback:", e)
                await self._panel_text_fallback(event)
        elif key == "guide":
            # Edit 39 — two sends (§1–10, then §11–21): the whole
            # guide is over Telegram's 4,096-char limit and a single
            # send raised MessageTooLongError and died silently.
            try:
                await self._reply(event, GUIDE_TEXT_1)
                await self._reply(event, GUIDE_TEXT_2)
            except Exception as e:
                log("guide failed:", e)
        elif key == "ping":
            await self.reply_ping(event, is_manager)
        elif key == "install":
            asyncio.create_task(self.install_attackers(payload, event))
        elif key == "clock":
            await self.set_clock(payload, event, is_manager)
        elif key == "bio_clock":
            await self.set_bio_clock(payload, event, is_manager)
        elif key == "font_clock":
            await self.set_font_clock(payload, event, is_manager)
        elif key == "font_bio_clock":
            await self.set_font_bio_clock(payload, event, is_manager)
        elif key == "recent":
            await self.set_recent(payload, event, is_manager)
        elif key == "download":
            asyncio.create_task(self.download_message(payload, event))
        elif key == "enemy":
            asyncio.create_task(self.enemy_command(payload, event, is_manager))
        elif key == "update":
            asyncio.create_task(self.update_command(payload, event))
        elif key == "sticker":
            asyncio.create_task(self.make_sticker(event))
        elif key == "gif":
            asyncio.create_task(self.make_gif(event))
        elif key == "manager":
            # Owner only — a manager may never set/remove managers.
            if is_manager:
                await self._reply(
                    event, "این دستور فقط برای صاحب سلفه", parse_mode=None)
                return
            asyncio.create_task(self.manager_command(payload, event, is_manager))
        elif key == "downloader":
            await self.set_downloader(payload, event, is_manager)
        elif key == "specs":
            # A task, like the other slow commands: a slow Railway API
            # must not block the command handler.
            asyncio.create_task(self.specs_command(event))
        elif key == "id":
            asyncio.create_task(self.id_command(event))
        elif key == "video_note":
            asyncio.create_task(self.video_note_command(event))
        elif key == "save":
            asyncio.create_task(self.save_command(event, payload))
        elif key == "set_helper":
            # Edit 38 — ست هلپر <token>: validate the token with
            # getMe and store it (Edit 45: no webhook — the Python
            # helper long-polls the token and clears the webhook
            # itself on takeover).
            asyncio.create_task(self.set_helper_command(payload, event))
        elif key == "delete_helper":
            # Edit 39 — ست هلپر حذف (command 20, second form):
            # remove the webhook, then the stored row; the panel
            # falls back to text on its own after that.
            asyncio.create_task(self.delete_helper_command(event))
        elif key == "video_link":
            # Edit 41 — the تبدیل به لینک toggle (کنترل
            # گزینه‌ها): when off the command stays silent, like
            # downloader-off.
            if not video_link_is_on():
                return
            # Edit 38 — تبدیل به لینک (command 21).
            asyncio.create_task(self.video_link_command(event))
        elif key == "fun":
            # Edit 49 — سرگرمی typed command (تاس/فوتبال/دارت/
            # بولینگ): delete the command, send the animated emoji.
            try:
                await event.message.delete()
            except Exception as e:
                log("fun: could not delete the command:", e)
            hint = None
            try:
                hint = await event.get_input_chat()
            except Exception:
                hint = None
            await self.send_fun_emoji(event.chat_id, payload,
                                      entity_hint=hint)
        elif key == "delete":
            # Edit 50 — حذف <n> / حذف as a reply (owner-only).
            asyncio.create_task(self.delete_command(payload, event))
        elif key == "spam_method":
            set_state("spam_method", payload)
            await self._notify(
                event, "روش اسپم شد: %s" % (
                    "هلپر" if payload == "helper" else "اکانت"))
        elif key == "delete_account":
            asyncio.create_task(
                self.delete_account_command(event))
        elif key == "pv":
            # Edit 50 — پیوی guard typed commands (owner-only).
            # سکوت/حذف سکوت typed in a GROUP means the group
            # mute (timed too, Edit 54); in PV it stays پیوی.
            if payload[0] in ("mute", "unmute") \
                    and getattr(event, "is_group", False):
                asyncio.create_task(self.group_command(
                    (payload[0], payload[1], None), event))
            else:
                asyncio.create_task(self.pv_command(payload, event))
        elif key == "misc":
            kind, arg, on = payload[:3]
            if kind == "presence":
                asyncio.create_task(
                    self.presence_command(arg, on, event))
            elif kind == "currency":
                asyncio.create_task(self.currency_command(event))
            elif kind == "lastseen":
                dest = payload[3] if len(payload) > 3 else None
                asyncio.create_task(self.lastseen_command(
                    arg, on, event, dest=dest))
            elif kind == "counter":
                asyncio.create_task(self.counter_command(on, event))
        elif key == "proxy":
            asyncio.create_task(self.proxy_command(event))
        elif key == "autoclicker":
            asyncio.create_task(self.autoclicker_start(event))
        elif key == "group":
            # Edit 54 — بن/سکوت typed in a PV is the PV ban/mute
            # (block / auto-delete, timed with auto-unblock).
            if payload[0] in ("ban", "unban", "mute", "unmute") \
                    and getattr(event, "is_private", False):
                asyncio.create_task(self.pv_command(
                    (payload[0], payload[1]), event))
            else:
                asyncio.create_task(
                    self.group_command(payload, event))
        elif key == "chat":
            asyncio.create_task(self.chat_command(payload, event))
        elif key == "game":
            asyncio.create_task(self.game_start_ttt(event))
        elif key == "spam":
            fast, n, body = payload
            # Edit 31 — no success message for spam: delete the
            # command and run it quietly; the spam itself shows it worked.
            # Edit 33 — when the command replied to someone, the spam
            # messages reply to that person's message too.
            reply_to = None
            reply_to_msg = getattr(
                getattr(event.message, "reply_to", None), "reply_to_msg_id", None
            )
            if reply_to_msg:
                reply_to = reply_to_msg
            try:
                await event.message.delete()
            except Exception as e:
                log("spam: could not delete the command:", e)
            asyncio.create_task(
                self.spam_messages(n, body, fast, event, quiet=True, reply_to=reply_to)
            )

    # ----- Edit 42: the helper panel reply capture -----
    # A reply to the recorded panel message is panel INPUT, never a
    # command (and never a media link): the panel is waiting for it
    # (state.awaiting). Only the exact recorded (chat_id,
    # message_id) pair counts — a reply to any other message, or a
    # message with no awaiting value, passes through to normal
    # dispatch untouched.
    def _panel_reply_state(self, event):
        """The panel state when this outgoing message is a reply to
        the recorded panel message AND the panel is waiting for
        input; else None."""
        msg = event.message
        if msg is None:
            return None
        reply_to = getattr(getattr(msg, "reply_to", None), "reply_to_msg_id", None)
        if not reply_to:
            return None
        state = get_panel_state(self.owner_id)
        if not (state.get("awaiting") or ""):
            return None
        panel_msg = int(state.get("panel_message_id") or 0)
        panel_chat = int(state.get("panel_chat_id") or 0)
        if not panel_msg or not panel_chat:
            return None
        try:
            if int(reply_to) != panel_msg or int(event.chat_id) != panel_chat:
                return None
        except (TypeError, ValueError):
            return None
        return state

    async def handle_panel_reply(self, event):
        """Consume one reply to the panel message, by awaiting value.
        The input message is deleted ONLY after a successful capture
        (an invalid count/link keeps it, so the user sees what was
        wrong). Panel edits use helper_api with the CURRENT panel
        chat/message from the state; a failed edit is logged and the
        handler continues — it never crashes."""
        state = get_panel_state(self.owner_id)
        awaiting = (state.get("awaiting") or "").strip()
        if not awaiting:
            return
        try:
            if awaiting == "spam_text":
                await self._panel_reply_spam_text(event, state)
            elif awaiting == "spam_count":
                await self._panel_reply_spam_count(event, state)
            elif awaiting == "download_link":
                await self._panel_reply_download_link(event, state)
            elif awaiting == "update_user":
                await self._panel_reply_update_user(event, state)
            elif awaiting in ("enemy_set", "enemy_del"):
                await self._panel_reply_enemy(
                    event, state, "set" if awaiting == "enemy_set" else "remove")
            elif awaiting in ("manager_set", "manager_del"):
                await self._panel_reply_manager(
                    event, state, "set" if awaiting == "manager_set" else "remove")
            elif awaiting == "save_link":
                await self._panel_reply_save_link(event, state)
            elif awaiting in ("media_sticker", "media_gif",
                             "media_videonote", "media_videolink"):
                await self._panel_reply_media(event, state, awaiting)
            elif awaiting == "delete_count":
                await self._panel_reply_delete_count(event, state)
            elif awaiting == "autoclicker_link":
                text = (getattr(event.message, "text", None)
                        or "").strip()
                set_panel_state(self.owner_id, awaiting="")
                await self.autoclicker_start(event, link=text)
            elif awaiting == "lastseen_user":
                text = (getattr(event.message, "text", None)
                        or "").strip().lstrip("@")
                set_panel_state(self.owner_id, awaiting="")
                await self.lastseen_command(
                    text, True, event, ask_dest=True)
            elif awaiting == "filter_word":
                text = (getattr(event.message, "text", None)
                        or "").strip()
                set_panel_state(self.owner_id, awaiting="")
                await self.chat_command(
                    ("filter_add", text, None), event)
            elif awaiting == "group_filter_word":
                # Edit 53 — فیلتر کلمه گروه panel reply (the panel
                # sits in that group).
                text = (getattr(event.message, "text", None)
                        or "").strip()
                set_panel_state(self.owner_id, awaiting="")
                await self.group_command(
                    ("gfilter_add", text, None), event)
            else:
                log("panel reply: unknown awaiting value:", awaiting)
        except Exception as e:
            log("panel reply failed:", e)

    async def _panel_delete_input(self, event):
        """Delete the user's panel input message (best effort)."""
        try:
            await event.message.delete()
        except Exception as e:
            log("panel reply: could not delete the input message:", e)

    async def _panel_reply_spam_text(self, event, state):
        """awaiting=spam_text: capture the text, or a sticker/GIF
        (downloaded NOW into CACHE_DIR — the input message is
        deleted right after capture). Then the count page."""
        msg = event.message
        text = (getattr(msg, "text", None) or "").strip()
        kind = self._media_kind(msg)
        spam_kind = ""
        spam_text = ""
        spam_path = ""
        # Edit 50 — media wins over text: a GIF/sticker reply can
        # carry a caption/alt text, and the old text-first check
        # captured that caption as a TEXT spam (or, with the
        # _media_kind order bug, refused the media entirely).
        if kind == "sticker":
            spam_kind = "sticker"
        elif kind == "gif":
            spam_kind = "gif"
        elif text:
            spam_kind = "text"
            spam_text = text
        else:
            self.edit_panel("متن یا استیکر یا گیف بفرست",
                            keyboard=panel_back_keyboard())
            return
        if spam_kind in ("sticker", "gif"):
            ext = ""
            try:
                ext = getattr(getattr(msg, "file", None), "ext", "") or ""
            except Exception:
                pass
            if not ext:
                ext = ".webp" if spam_kind == "sticker" else ".mp4"
            if not ext.startswith("."):
                ext = "." + ext
            spam_path = os.path.join(
                CACHE_DIR, "panel_spam_%s_%s%s"
                % (int(time.time()), getattr(msg, "id", 0), ext))
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                got = await msg.download_media(file=spam_path)
                if not got or not os.path.exists(spam_path) \
                        or os.path.getsize(spam_path) == 0:
                    raise RuntimeError("download failed")
            except Exception as e:
                log("panel spam media download failed:", e)
                self.edit_panel("دانلود رسانه نشد — دوباره بفرست",
                                keyboard=panel_back_keyboard())
                return
        set_panel_state(
            self.owner_id, spam_text_kind=spam_kind, spam_text=spam_text,
            spam_media_path=spam_path, awaiting="spam_count",
            page="spam_count")
        await self._panel_delete_input(event)
        self.edit_panel(
            panel_spam_count_text(get_panel_state(self.owner_id)),
            keyboard=panel_count_keyboard())

    async def _panel_reply_spam_count(self, event, state):
        """awaiting=spam_count: a typed number (5..1000) -> the
        start page. An invalid number keeps the input AND the
        awaiting value, and the panel says so."""
        text = (getattr(event.message, "text", None) or "").strip()
        n = parse_panel_spam_count(text)
        if n is None or n < PANEL_SPAM_MIN_COUNT or n > PANEL_SPAM_MAX_COUNT:
            self.edit_panel(
                "عدد باید بین ۵ و ۱۰۰۰ باشه — دوباره بفرست",
                keyboard=panel_count_keyboard())
            return
        set_panel_state(
            self.owner_id, spam_count=n, awaiting="", page="spam_start")
        await self._panel_delete_input(event)
        self.edit_panel(
            panel_spam_start_text(get_panel_state(self.owner_id)),
            keyboard=panel_start_keyboard())

    async def _panel_reply_download_link(self, event, state):
        """awaiting=download_link: a t.me message link -> download
        it to Saved Messages (the download core) and edit the panel
        with the outcome. An invalid link keeps awaiting."""
        link = (getattr(event.message, "text", None) or "").strip()
        if not parse_message_link(link):
            self.edit_panel("لینک درست نیست — یه لینک t.me بفرست",
                            keyboard=panel_back_keyboard())
            return
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        self.edit_panel("⏳ در حال دانلود...")
        _ok, outcome = await self._download_message_core(link)
        self.edit_panel(outcome, keyboard=panel_back_keyboard())

    async def _panel_reply_update_user(self, event, state):
        """awaiting=update_user: @username, or empty (= the panel's
        chat when it is a PV). Runs the update core and edits the
        panel with the outcome."""
        text = (getattr(event.message, "text", None) or "").strip()
        username = text.lstrip("@").strip() or None
        panel_chat = int(state.get("panel_chat_id") or 0)
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        self.edit_panel("⏳ در حال بررسی...")
        outcome = await self._update_core(
            username, panel_chat if panel_chat > 0 else 0)
        self.edit_panel(outcome, keyboard=panel_back_keyboard())

    async def _panel_resolve_user(self, text):
        """Resolve a panel user input (@username or a numeric id) to
        (target_id, username, first_name); (None, '', '') when it
        cannot be resolved. A numeric id is used as-is (the name is
        looked up best-effort); a username must resolve."""
        target = (text or "").strip()
        if not target:
            return None, "", ""
        if re.match(r"^-?\d+$", target):
            target_id = int(target)
            try:
                user = await self.client.get_entity(target_id)
                return (target_id,
                        getattr(user, "username", "") or "",
                        getattr(user, "first_name", "") or "")
            except Exception:
                return target_id, "", ""
        uname = target.lstrip("@")
        if not re.match(r"^[\w]{3,32}$", uname):
            return None, "", ""
        try:
            user = await self.client.get_entity(uname)
            target_id = int(getattr(user, "id", 0) or 0)
            if not target_id:
                return None, "", ""
            return (target_id,
                    getattr(user, "username", "") or uname,
                    getattr(user, "first_name", "") or "")
        except Exception:
            return None, "", ""

    async def _panel_reply_enemy(self, event, state, action):
        """awaiting=enemy_set/enemy_del: @username or id -> the enemy
        core, then the panel confirmation."""
        text = (getattr(event.message, "text", None) or "").strip()
        target_id, username, first_name = await self._panel_resolve_user(text)
        if not target_id:
            self.edit_panel("اون کاربر پیدا نشد",
                            keyboard=panel_back_keyboard())
            return
        note = self._enemy_apply(action, target_id, username, first_name)
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        self.edit_panel("<b>%s</b>" % html.escape(note),
                        keyboard=panel_back_keyboard())

    async def _panel_reply_manager(self, event, state, action):
        """awaiting=manager_set/manager_del: @username or id -> the
        manager core, then the panel confirmation."""
        text = (getattr(event.message, "text", None) or "").strip()
        target_id, username, first_name = await self._panel_resolve_user(text)
        if not target_id:
            self.edit_panel("اون کاربر پیدا نشد",
                            keyboard=panel_back_keyboard())
            return
        note = self._manager_apply(action, target_id, username, first_name)
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        self.edit_panel("<b>%s</b>" % html.escape(note),
                        keyboard=panel_back_keyboard())

    async def _panel_reply_save_link(self, event, state):
        """awaiting=save_link: a t.me message link -> fetch it and
        forward it to Saved Messages (the save core), then the panel
        outcome. An invalid link keeps awaiting."""
        link = (getattr(event.message, "text", None) or "").strip()
        parsed = parse_message_link(link)
        if not parsed:
            self.edit_panel("لینک درست نیست — یه لینک t.me بفرست",
                            keyboard=panel_back_keyboard())
            return
        chat_ref, msg_id = parsed
        try:
            target_msg = await self.client.get_messages(chat_ref, ids=msg_id)
        except Exception as e:
            log("panel save: get_messages failed:", e)
            target_msg = None
        if target_msg is None:
            self.edit_panel("پیام پیدا نشد",
                            keyboard=panel_back_keyboard())
            return
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        _ok, note = await self._save_message(target_msg, "me")
        self.edit_panel("<b>%s</b>" % html.escape(note),
                        keyboard=panel_back_keyboard())

    async def _panel_reply_media(self, event, state, awaiting):
        """awaiting=media_sticker/media_gif/media_videonote/
        media_videolink: the reply itself must carry the media
        (photo for a sticker, photo/video for a GIF, video for a
        video message/link, document for a link). The media is
        downloaded to a temp file, the input is deleted, the
        conversion core runs on the file, its RESULT goes to the
        panel's chat, and the panel gets the outcome (for a link:
        the copyable link + size)."""
        kinds = {
            "media_sticker": ("photo",),
            "media_gif": ("photo", "video"),
            "media_videonote": ("video", "ttl_video", "video_note"),
            "media_videolink": ("video", "ttl_video", "video_note", "document"),
        }
        msg = event.message
        kind = self._media_kind(msg)
        if kind not in kinds.get(awaiting, ()):
            self.edit_panel("روی یه عکس/ویدیو ریپلای کن",
                            keyboard=panel_back_keyboard())
            return
        ext = ""
        try:
            ext = getattr(getattr(msg, "file", None), "ext", "") or ""
        except Exception:
            pass
        if not ext:
            ext = ".jpg" if kind == "photo" else ".mp4"
        if not ext.startswith("."):
            ext = "." + ext
        tmp = os.path.join(
            CACHE_DIR, "panel_media_%s_%s%s"
            % (int(time.time()), getattr(msg, "id", 0), ext))
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            got = await msg.download_media(file=tmp)
            if not got or not os.path.exists(tmp) or os.path.getsize(tmp) == 0:
                raise RuntimeError("download failed")
        except Exception as e:
            log("panel media download failed:", e)
            self.edit_panel("دانلود رسانه نشد — دوباره بفرست",
                            keyboard=panel_back_keyboard())
            return
        panel_chat = int(state.get("panel_chat_id") or 0)
        set_panel_state(self.owner_id, awaiting="")
        await self._panel_delete_input(event)
        try:
            if awaiting == "media_sticker":
                _ok, outcome = await self.make_sticker(
                    None, target=msg, src_path=tmp,
                    dest_chat_id=panel_chat, panel=True)
            elif awaiting == "media_gif":
                _ok, outcome = await self.make_gif(
                    None, target=msg, src_path=tmp,
                    dest_chat_id=panel_chat, panel=True)
            elif awaiting == "media_videonote":
                _ok, outcome = await self.video_note_command(
                    None, target=msg, src_path=tmp,
                    dest_chat_id=panel_chat, panel=True)
            else:  # media_videolink
                _ok, outcome = await self.video_link_command(
                    None, target=msg, src_path=tmp,
                    dest_chat_id=panel_chat, panel=True)
        finally:
            # The cores delete their src file too; a leftover (an
            # early return) must not linger in the cache dir.
            try:
                os.remove(tmp)
            except OSError:
                pass
        self.edit_panel(outcome, keyboard=panel_back_keyboard())

    async def _panel_reply_delete_count(self, event, state):
        """awaiting=delete_count (Edit 50): a typed number (1..1000)
        -> the حذف page with «شروع حذف» showing. An invalid number
        keeps the input AND the awaiting value, and the panel says
        so (the spam-count pattern)."""
        text = (getattr(event.message, "text", None) or "").strip()
        n = parse_panel_spam_count(text)
        if n is None or n < 1 or n > DELETE_MAX:
            self.edit_panel(
                "عدد باید بین ۱ و ۱۰۰۰ باشه — دوباره بفرست",
                keyboard=panel_delete_count_keyboard())
            return
        set_state("delete_count", str(n))
        set_panel_state(self.owner_id, awaiting="", page="delete")
        await self._panel_delete_input(event)
        self.edit_panel(panel_delete_page_text(n),
                        keyboard=panel_delete_page_keyboard(n))

    def _spawn_bg(self, coro):
        """Fire-and-forget task that cannot be GC'd mid-flight
        and never raises into the caller."""
        task = asyncio.ensure_future(coro)
        self._bg_tasks.add(task)
        def _done(t):
            self._bg_tasks.discard(t)
            try:
                t.exception()
            except Exception:
                pass
        task.add_done_callback(_done)
        return task

    async def _gfw_progress(self, event, text):
        """Edit 70 — progress notice for AI tools: the command
        message itself is edited to «⏳ در حال …» (own message,
        same chat, no helper round-trip). The result then replaces
        it: text results via _notify (helper sends + deletes this
        message, or edits it in place), file results delete it
        after the file lands. Failure to edit is not fatal."""
        try:
            await event.message.edit(
                "<b>%s</b>" % html.escape(text), parse_mode="html")
        except Exception as e:
            log("gfw progress edit failed:", e)

    async def _gfw_progress_done(self, event):
        """File result landed: remove the «در حال …» command
        message; if delete fails, leave «انجام شد» instead of a
        stale progress notice."""
        try:
            self._note_self_deleted(
                getattr(event, "chat_id", 0) or 0,
                getattr(event.message, "id", 0))
            await event.message.delete()
        except Exception:
            await self._notify(event, "انجام شد")

    async def _gfw_tool(self, event, text):
        """Edit 69 — gfwdev tools, reply-based like the panel
        structure: متن به گفتار [متن] / کوتاه کن [لینک] /
        ریپلای + صوت به متن|بهبود کیفیت|حذف پس زمینه.
        Licenses ONLY from env (gfw_ai); missing -> clear error
        edited into the command message.
        Edit 70 — «تبدیل متن به گفتار …» (the full name Ali typed)
        and the other full-name forms work too; every tool first
        edits the command to «⏳ در حال …» and the result/error
        replaces that notice (never a stale progress message)."""
        t = (text or "").strip()
        kind = arg = None
        # Longest prefix first so «تبدیل متن به گفتار» wins.
        for prefix, k in (("تبدیل متن به گفتار", "tts"),
                          ("متن به گفتار", "tts"),
                          ("کوتاه کن", "short")):
            if t == prefix or t.startswith(prefix + " "):
                kind, arg = k, t[len(prefix):].strip()
                break
        if kind is None:
            kind = {
                "صوت به متن": "stt",
                "تبدیل صوت به متن": "stt",
                "گفتار به متن": "stt",
                "تبدیل گفتار به متن": "stt",
                "بهبود کیفیت": "enhance",
                "افزایش کیفیت": "enhance",
                "حذف پس زمینه": "bg",
                "حذف پس‌زمینه": "bg",
            }.get(t)
        if kind is None:
            return False
        chat_id = getattr(event, "chat_id", None)
        tmp_in = tmp_out = None
        progress = {
            "tts": "⏳ در حال تبدیل متن به گفتار…",
            "stt": "⏳ در حال تبدیل صوت به متن…",
            "enhance": "⏳ در حال بهبود کیفیت عکس…",
            "bg": "⏳ در حال حذف پس‌زمینه…",
            "short": "⏳ در حال کوتاه کردن لینک…",
        }[kind]
        try:
            if kind == "tts":
                if not arg:
                    await self._notify(
                        event, "متن رو بعدش بنویس: متن به گفتار سلام")
                    return True
                await self._gfw_progress(event, progress)
                fd, tmp_out = tempfile.mkstemp(suffix=".mp3")
                os.close(fd)
                await asyncio.to_thread(
                    _gfw69.tts, arg[:500], tmp_out)
                sent = await self.client.send_file(
                    chat_id, tmp_out, voice_note=True,
                    reply_to=event.message.id)
                self._mark_own(sent)
                await self._gfw_progress_done(event)
            elif kind == "short":
                if not arg:
                    await self._notify(
                        event, "لینک رو بعدش بنویس: کوتاه کن https://…")
                    return True
                await self._gfw_progress(event, progress)
                short = await asyncio.to_thread(
                    _gfw69.shorten, arg.split()[0])
                # _notify replaces the progress notice.
                await self._notify(event, short)
            else:
                reply = await event.get_reply_message()
                if reply is None or not getattr(
                        reply, "media", None):
                    await self._notify(
                        event, "روی ویس/عکس ریپلای کن و دوباره بزن")
                    return True
                await self._gfw_progress(event, progress)
                # Keep the real extension (.ogg voice, .jpg photo):
                # an extension-less upload made STT return gibberish
                # (gfw_ai also sniffs magic bytes as a backstop).
                ext = ""
                if getattr(reply, "file", None) and getattr(
                        reply.file, "ext", None):
                    cand = str(reply.file.ext).lower()
                    if re.match(r"^\.[a-z0-9]{2,5}$", cand):
                        ext = cand
                fd, tmp_in = tempfile.mkstemp(
                    prefix="gfw_in_", suffix=ext)
                os.close(fd)
                os.remove(tmp_in)
                got = await asyncio.wait_for(
                    reply.download_media(file=tmp_in), timeout=300)
                if not got or not os.path.exists(got):
                    await self._notify(event, "فایل دانلود نشد")
                    return True
                tmp_in = got
                if kind == "stt":
                    # Edit 70: Persian forced — auto-detect on a
                    # Persian voice gave gibberish.
                    res = await asyncio.to_thread(
                        _gfw69.stt, tmp_in,
                        language="fa", model="base")
                    transcript = "📝 " + (res.get("text") or "—")
                    if len(transcript) <= 3900:
                        # Replaces the progress notice.
                        await self._notify(event, transcript)
                    else:
                        await self._reply(
                            event, transcript, parse_mode=None)
                        await self._gfw_progress_done(event)
                else:
                    fd, tmp_out = tempfile.mkstemp(suffix=".png")
                    os.close(fd)
                    fn = (_gfw69.enhance_image if kind == "enhance"
                          else _gfw69.remove_background)
                    await asyncio.to_thread(fn, tmp_in, tmp_out)
                    sent = await self.client.send_file(
                        chat_id, tmp_out,
                        reply_to=event.message.id,
                        force_document=(kind == "bg"))
                    self._mark_own(sent)
                    await self._gfw_progress_done(event)
        except _gfw69.GfwError as e:
            # Replaces the progress notice with the clean error.
            await self._notify(event, str(e))
        except Exception as e:
            log("gfw tool failed:", e.__class__.__name__)
            await self._notify(event, "انجام نشد — یکم دیگه دوباره بزن")
        finally:
            for pth in (tmp_in, tmp_out):
                try:
                    if pth and os.path.exists(pth):
                        os.remove(pth)
                except Exception:
                    pass
        return True

    async def on_command_message(self, event):
        # Edit 96: a handler exception must be logged, never
        # silently eat the command (and every later one queued
        # behind the same failure).
        try:
            await self._on_command_message96(event)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log("command handler failed:", type(e).__name__, e)

    async def _on_command_message96(self, event):
        msg = event.message
        if msg is None or self._is_own(
                getattr(event, "chat_id", None), getattr(msg, "id", 0) or 0):
            return
        # Edit 54 — آفلاین no longer adds messaged people to
        # AllowUsers permanently; Telegram's native ~30s online
        # leak after messaging is the mechanism.
        # Edit 42 — a reply to the recorded panel message is panel
        # input (handle_panel_reply), never a command and never a
        # media link. This runs BEFORE parse_command, and before the
        # empty-text return (a media reply has no text).
        # Edit 48 — وضعیت سلف OFF: only پنل and راهنما answer.
        # Panel reply-capture, every other command and the
        # downloader are ignored until it is turned back on from
        # the panel's وضعیت سلف page.
        if not self_is_on():
            text = (msg.text or "").strip()
            key, payload = parse_command(text) if text else (None, None)
            if key in ("panel", "guide"):
                await self.dispatch_command(key, payload, event)
            return
        if self._panel_reply_state(event) is not None:
            await self.handle_panel_reply(event)
            return
        # Edit 52 — شمارش پیام counts the owner's messages too;
        # a dice-emoji reply to a بازی match is his roll.
        # Edit 62: counter tick as a task — its synchronous
        # helper edit (up to 15s HTTP) sat BEFORE command parse,
        # delaying پنل/پینگ in the counter chat.
        self._spawn_bg(self._counter_tick(event))
        if await self._game_roll_tick(event):
            return
        text = (msg.text or "").strip()
        if not text:
            return
        key, payload = parse_command(text)
        if key is not None:
            await self.dispatch_command(key, payload, event)
            return
        # Edit 69 — gfwdev AI tools (هوش مصنوعی section).
        if await self._gfw_tool(event, text):
            return
        # Edit 62 — Ali himself calling ترور («سلام ترور»): the
        # HELPER answers inline in this chat. Before chat-format
        # so the trigger message is never reformatted/deleted.
        if self._ai_triggered(event, text):
            asyncio.create_task(
                self._ai_answer(event, text, own=True))
            return
        # Edit 52 — پیام بولد/کپی شونده/خط خورده reformat ordinary
        # outgoing text (never commands, never links for the
        # downloader: a link message is left for handle_media_link).
        if not re.search(r"https?://|t\.me/", text):
            await self._apply_chat_format(event)
        # Edit 36 — no fallback reply: a message that is not a
        # well-formed command stays completely silent. The old
        # "اسپم درست نیست" reply fired on ordinary text starting
        # with "اسپم" (e.g. "اسپم کردی؟" to a friend).
        # Not a command: an Instagram/TikTok link of Ali's own is
        # handled by the downloader (command 15) when it is on.
        await self.handle_media_link(event, own=True)

    async def reply_ping(self, event, is_manager=False):
        """Ping is a number: measure one real round trip (the same
        measure_ping() the mini-app ping box uses), then write it
        into the command message — plain, no emoji (Edit 35)."""
        ms = await self.measure_ping()
        text = "پینگ: %dms" % ms if ms is not None else "پینگ اندازه‌گیری نشد"
        await self._notify(event, text, is_manager)

    async def resolve_install_group(self, event):
        """The group to install into: the chat the command was typed
        in (when it is a group), else the scheduler's set group."""
        chat_id = getattr(event, "chat_id", None)
        if chat_id and int(chat_id) < 0:
            return int(chat_id)
        group, _relays = get_group_and_relays()
        return int(group) if group else 0

    async def resolve_bot_entity(self, bot_id, username):
        """Resolve a bot to an InputUser. Edit 31 — the reported bug:
        the relays failed with 'Could not find the input entity'
        because a bare id only resolves when the client has seen that
        user before. A username resolves through the server, so it
        always works; the id is only a fallback."""
        if username:
            try:
                return await self.client.get_entity(username)
            except Exception as e:
                log("bot resolve by username failed:", username, e)
        try:
            return await self.client.get_entity(int(bot_id))
        except Exception as e:
            log("bot resolve by id failed:", bot_id, e)
            return None

    async def add_to_group(self, group, entity):
        """Invite a user/bot into the group (supergroup or basic
        group). Returns (True, '') or (False, reason)."""
        try:
            ent = await self.client.get_entity(group)
            if getattr(ent, "broadcast", False) or type(ent).__name__ == "Channel":
                await self.client(InviteToChannelRequest(group, [entity]))
            else:
                await self.client(AddChatUserRequest(int(group), entity, fwd_limit=0))
            return (True, "")
        except Exception as e:
            text = str(e)
            # Already in the group — that is fine, promote next.
            if "USER_ALREADY_PARTICIPANT" in text or "already" in text.lower():
                return (True, "")
            if isinstance(e, ChatAdminRequiredError):
                return (False, "invite")
            log("add to group failed:", e)
            return (False, text[:80])

    @staticmethod
    def _intersect_rights(wanted, allowed):
        """AND a wanted ChatAdminRights with the promoter's own rights.
        Telegram rejects a promote whose rights are not a subset of the
        promoter's — this is the real cause of the admin-group error
        Ali reported (the bots were ADDED fine, the promote failed)."""
        if allowed is None:
            return wanted
        fields = (
            "change_info", "post_messages", "edit_messages",
            "delete_messages", "ban_users", "invite_users",
            "pin_messages", "add_admins", "anonymous", "manage_call",
            "manage_topics", "post_stories", "edit_stories",
            "delete_stories", "manage_chat",
        )
        out = {}
        for f in fields:
            w = getattr(wanted, f, None)
            a = getattr(allowed, f, None)
            out[f] = bool(w) and bool(a) if w is not None else None
        # `other` is a legacy flag (not in the fields above).
        if getattr(wanted, "other", None) is not None:
            out["other"] = bool(getattr(wanted, "other", False)) and bool(
                getattr(allowed, "other", False)
            )
        return ChatAdminRights(**{k: v for k, v in out.items() if v is not None})

    @staticmethod
    def _rights_with(rights, **overrides):
        """A copy of a ChatAdminRights with some fields overridden."""
        fields = (
            "change_info", "post_messages", "edit_messages",
            "delete_messages", "ban_users", "invite_users",
            "pin_messages", "add_admins", "anonymous", "manage_call",
            "manage_topics", "post_stories", "edit_stories",
            "delete_stories", "manage_chat",
        )
        vals = {f: getattr(rights, f, None) for f in fields}
        vals.update(overrides)
        if getattr(rights, "other", None) is not None:
            vals["other"] = getattr(rights, "other")
        return ChatAdminRights(**{k: v for k, v in vals.items() if v is not None})

    @staticmethod
    def _rights_names(rights):
        names = {
            "change_info": "تغییر اطلاعات", "post_messages": "ارسال پیام",
            "edit_messages": "ویرایش پیام", "delete_messages": "حذف پیام",
            "ban_users": "بن کردن", "invite_users": "دعوت",
            "pin_messages": "پین کردن", "add_admins": "ادمین کردن",
            "anonymous": "ناشناس بودن", "manage_call": "مدیریت تماس",
            "manage_topics": "مدیریت تاپیک",
        }
        return [v for k, v in names.items() if getattr(rights, k, False)]

    async def install_attackers(self, n, event):
        group = await self.resolve_install_group(event)
        if not group:
            await self._reply(
                event,
                "<b>❌ گروه مشخص نیست</b> — دستور رو توی گروه بزن، یا اول .پنل رو توی گروه بزن تا گروه شناخته بشه.",
            )
            return
        # Prove Ali can promote here BEFORE touching any bot.
        try:
            perms = await self.client.get_permissions(group, self.me)
        except UserNotParticipantError:
            await self._reply(event, "<b>❌ توی این گروه نیستی</b> — اول خودت وارد گروه شو.")
            return
        except Exception as e:
            log("install permission check failed:", e)
            perms = None
        if perms is not None:
            is_creator = getattr(perms, "is_creator", False)
            is_admin = getattr(perms, "is_admin", False)
            can_add_admins = getattr(perms, "add_admins", False)
            can_invite = getattr(perms, "invite_users", False)
            if not (is_creator or is_admin):
                await self._reply(
                    event,
                    "<b>❌ توی این گروه ادمین نیستی</b> — برای نصب اتکرها باید ادمین گروه باشی.",
                )
                return
            if not is_creator and not can_add_admins:
                # Edit 31 — the reported admin case: an admin WITHOUT
                # the 'add new admins' tick cannot promote anyone.
                await self._reply(
                    event,
                    "<b>❌ توی این گروه اجازه ادمین کردن نداری</b> — ادمین گروه باید تیک «اضافه کردن ادمین‌های جدید» رو برات بزنه.",
                )
                return
            if not is_creator and not can_invite:
                log("install: Ali cannot invite in this group; bots already there may still promote")
        # Edit 33 — the admin-group bug: the bots were ADDED fine but
        # the promote failed with "your admin rights do not allow you
        # to do this or you passed the wrong rights combination".
        # Telegram only lets a promoter grant rights he HIMSELF has,
        # and only the creator can grant add_admins/anonymous. So a
        # non-creator promotes with the intersection of the wanted
        # rights and his own rights (a relay whose only right,
        # post_messages, he lacks still promotes — with no rights).
        my_rights = None
        if perms is not None:
            part = getattr(perms, "participant", None)
            my_rights = getattr(part, "admin_rights", None) if part else None
        is_creator = perms is not None and getattr(perms, "is_creator", False)
        if is_creator or perms is None:
            # Creator: full rights. Permission check failed: try the
            # full set too — the promote reports the real error then.
            main_rights, relay_rights = _main_rights102(), _relay_rights102()
            dropped = []
        else:
            main_rights = self._intersect_rights(main_rights, my_rights)
            main_rights = self._rights_with(
                main_rights, add_admins=False, anonymous=False
            )
            relay_rights = self._intersect_rights(relay_rights, my_rights)
            if not self._rights_names(relay_rights):
                relay_rights = ChatAdminRights()
            dropped = [
                name
                for name in self._rights_names(main_rights)
                if name not in self._rights_names(main_rights)
            ]
        _group, relays = get_group_and_relays()
        try:
            title = (await self.client.get_entity(group)).title or str(group)
        except Exception:
            title = str(group)
        targets = [(MAIN_BOT_ID, MAIN_BOT_USERNAME, main_rights, "اتکر اصلی", True)]
        chosen = relays if n is None else relays[:n]
        with db() as c:
            names = {
                int(r[0]): (r[1] or "")
                for r in c.execute(
                    "SELECT bot_id, bot_username FROM bot_tokens "
                    "WHERE enabled = 1 OR enabled IS NULL"
                ).fetchall()
            }
        for bot_id in chosen:
            targets.append((bot_id, names.get(int(bot_id), ""), relay_rights, "اتکر", False))
        await self._reply(
            event,
            "<b>⏳ نصب اتکرها شروع شد</b> — %d اتکر توی «%s» اول اد می‌شن بعد ادمین می‌شن (با فاصله ۳ ثانیه)..." % (len(targets), title),
        )
        results = []
        for bot_id, username, rights, rank, is_main in targets:
            label = "اتکر اصلی" if is_main else ("@" + (username or str(bot_id)))
            entity = await self.resolve_bot_entity(bot_id, username)
            if entity is None:
                results.append("❌ %s — پیداش نکردم (اول توی گروه ادش کن یا یه پیام ازش بگیر)" % label)
                await asyncio.sleep(self.install_gap)
                continue
            ok, why = await self.add_to_group(group, entity)
            if not ok:
                if why == "invite":
                    results.append("❌ %s — نمی‌تونم ادش کنم، اجازه دعوت نداری" % label)
                else:
                    results.append("❌ %s — اد شدن نشد: %s" % (label, why))
                await asyncio.sleep(self.install_gap)
                continue
            try:
                await self.client(EditAdminRequest(group, entity, rights, rank))
                results.append("✅ %s ادمین شد%s" % (label, " (فول دسترسی)" if is_main else " (فقط پیام)"))
            except ChatAdminRequiredError:
                results.append("❌ %s — اجازه ادمین کردن نداری" % label)
                break
            except UserNotParticipantError:
                results.append("❌ %s — این بات توی گروه نیست، اول ادش کن" % label)
            except FloodWaitError as e:
                results.append("❌ %s — تلگرام محدود کرد (%d ثانیه صبر کن)" % (label, e.seconds))
                break
            except Exception as e:
                results.append("❌ %s — %s" % (label, str(e)[:100]))
            await asyncio.sleep(self.install_gap)
        if dropped:
            results.append(
                "⚠️ اتکر اصلی با دسترسی محدود ادمین شد (بدون: %s) — چون خودت توی این گروه این دسترسی‌ها رو نداری."
                % "، ".join(dropped)
            )
        await self._reply(event, "<b>نصب اتکرها تموم شد:</b>\n" + "\n".join(results))

    # ----- clock: Tehran time next to the account name -----
    # Edit 48 — the name/bio clock lagged («ساعت کنار اسم و بیو
    # کنده»): the loop slept exactly to the minute boundary with no
    # epsilon, so a wake a hair early read the PREVIOUS minute and
    # then slept a whole minute; name and bio were two sequential
    # profile calls; and self.me was cached from connect time, so
    # the tick compared against a stale name (and the panel photo
    # showed the stale name too — «سلف اتکر»). Now: boundary +
    # epsilon recomputed from the wall clock every tick (no drift),
    # ONE combined UpdateProfileRequest, a FRESH get_me() every
    # tick/compose, manual renames/bio edits adopted as the new
    # base instead of being reverted, FloodWait caught up at expiry
    # then back to the boundary.

    async def _refresh_me(self):
        """Fetch the account FRESH (never the connect-time cache).
        Falls back to the cached me only when the fetch fails."""
        if self.client is not None:
            try:
                fresh = await self.client.get_me()
                if fresh is not None:
                    self.me = fresh
            except Exception as e:
                log("get_me refresh failed (using cached):", e)
        return self.me

    async def set_clock(self, on, event, is_manager=False):
        await self._refresh_me()
        base = strip_clock_suffix((self.me.first_name if self.me else "") or "")
        if on:
            set_state("clock_base_name", base)
            set_state("clock_on", "1")
            await self.profile_clock_tick()
            await self._notify(event, "ساعت روشن شد", is_manager)
        else:
            # Edit 41 — font+clock LINKED: clock off => font off.
            set_state("clock_on", "0")
            set_state("font_clock_on", "0")
            try:
                await self.client(UpdateProfileRequest(first_name=base))
                if self.me:
                    self.me.first_name = base
                set_state("clock_last_name", "")
            except FloodWaitError as e:
                log("clock off flood-wait:", e.seconds)
            except Exception as e:
                log("clock off failed:", e)
            await self._notify(event, "ساعت خاموش شد", is_manager)

    async def set_font_clock(self, on, event, is_manager=False):
        """Font clock (Edit 41 linkage): font ON auto-turns the
        clock on; font off restores plain digits."""
        if on and not clock_is_on():
            await self._refresh_me()
            base = strip_clock_suffix(
                (self.me.first_name if self.me else "") or "")
            set_state("clock_base_name", base)
            set_state("clock_on", "1")
        set_state("font_clock_on", "1" if on else "0")
        await self.profile_clock_tick()
        await self._notify(
            event,
            "فونت ساعت روشن شد" if on else "فونت ساعت خاموش شد",
            is_manager,
        )

    async def clock_loop(self):
        """Boundary-aligned clock: sleep until the next Tehran
        minute + a tiny epsilon, recomputed from the wall clock
        every tick so processing time never accumulates as drift.
        After a FloodWait, wake at its expiry to catch up, then
        return to the boundary. A tick failure never kills the loop."""
        while True:
            try:
                delay = seconds_until_next_minute(epsilon=0.15)
                flood_until = getattr(self, "_profile_flood_until", 0) or 0
                if flood_until > time.time():
                    delay = min(delay,
                                max(0.05, flood_until - time.time() + 0.05))
                # Edit 49 — pre-boundary adoption check: ~2s before
                # the minute flips, fetch the account fresh so a
                # manual rename/bio edit is adopted as the new base
                # BEFORE the tick writes. The tick itself then
                # writes from local state at the boundary with no
                # network round-trip in front of it (the lag fix).
                # Edit 93: no pre-boundary get_me/GetFullUser —
                # two extra profile calls every minute slowed
                # name+bio clocks (flood pressure). Adoption is
                # post-flip, throttled in profile_clock_tick.
                await asyncio.sleep(delay)
                # Early-wake guard: still in the last half-second of
                # the minute -> wait out the remainder + epsilon
                # instead of ticking the previous minute.
                frac = time.time() % 60.0
                if frac > 59.5:
                    await asyncio.sleep(60.0 - frac + 0.15)
                await self.profile_clock_tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log("clock loop error:", e)
                await asyncio.sleep(5)

    async def clock_tick(self):
        await self.profile_clock_tick()

    async def bio_tick(self):
        await self.profile_clock_tick()

    async def profile_clock_tick(self):
        """One tick for BOTH clocks: name + bio computed together
        and written in ONE UpdateProfileRequest when both change.
        While وضعیت سلف is OFF the tick only restores the base
        name/bio once and then freezes (flags stay, so turning the
        self back on resumes the clocks)."""
        if not self.client:
            return
        # Edit 49 — the minute is read FIRST, before any network
        # call. The old order (get_me + GetFullUser, THEN compute
        # and write) put two round-trips between the boundary and
        # the profile write every minute; combined with Telegram's
        # own propagation that is the ~1-minute lag Ali sees. Now
        # the common tick writes from local state alone: our own
        # last-applied name/bio are known exactly, so no fetch is
        # needed to flip the minute. A fresh fetch happens only
        # when local state cannot prove what the account shows
        # (first tick after connect, or the stored last-applied
        # value is missing) — and a manual rename/bio edit is
        # still adopted then, never reverted.
        hhmm = tehran_hhmm()
        self_on = self_is_on()
        name_on = clock_is_on() and self_on
        bio_on = bio_clock_is_on() and self_on
        cur_name = (self.me.first_name or "") if self.me else ""
        last_name = get_state("clock_last_name", "")
        last_about = get_state("bio_clock_last", "")
        need_me = not self.me or (name_on and cur_name != last_name
                                  and not last_name)
        cur_about = last_about if bio_on else None
        if bio_on and not last_about:
            # No known last-applied bio: read the real one (first
            # tick / fresh enable). Failure -> None (unknown): the
            # bio is left untouched this tick instead of being
            # treated as a manual edit to "".
            cur_about = await self._get_current_about()
        if need_me:
            await self._refresh_me()
            if not self.me:
                return
            cur_name = self.me.first_name or ""
        tz = datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
        minute = datetime.datetime.now(tz).minute
        kwargs = {}
        # --- name clock ---
        if name_on:
            candidate = strip_clock_suffix(cur_name)
            base = get_state("clock_base_name", "")
            if not base:
                base = candidate
                set_state("clock_base_name", base)
            elif candidate and candidate != base:
                # Manual rename while the clock runs: adopt it as
                # the new base — never silently revert the user.
                base = candidate
                set_state("clock_base_name", base)
                log("clock: manual rename adopted as base: %r" % base)
            shown = hhmm
            if font_clock_is_on():
                # Edit 50 — rotate through the SELECTED fonts
                # (پروفایل picker), switching every minute; no
                # selection = the legacy all-10 rotation.
                shown = style_clock_digits(
                    hhmm,
                    font_index_for_minute(clock_font_selection(),
                                          minute))
            want_name = (base + " " + shown).strip()
            if cur_name != want_name:
                kwargs["first_name"] = want_name
        else:
            # Clock off (or self off): restore the base once. Only
            # our own last-applied name is restored — a manual
            # rename is left alone.
            last_name = get_state("clock_last_name", "")
            base = strip_clock_suffix(cur_name)
            if cur_name != base and (not last_name
                                     or cur_name == last_name):
                kwargs["first_name"] = base
            if font_clock_is_on() and not clock_is_on():
                set_state("font_clock_on", "0")
        # --- bio clock ---
        if bio_on and cur_about is not None:
            base_bio = get_state("bio_clock_base", None)
            if base_bio is None:
                base_bio = strip_bio_clock_prefix(cur_about or "")
                set_state("bio_clock_base", base_bio)
            elif cur_about is not None and cur_about != last_about:
                # Manual bio edit while the clock runs: adopt the
                # edited bio (time prefix stripped) as the new base.
                adopted = strip_bio_clock_prefix(cur_about)
                if adopted != base_bio:
                    base_bio = adopted
                    set_state("bio_clock_base", base_bio)
                    log("bio clock: manual edit adopted as base")
            shown_bio = hhmm
            if font_bio_clock_is_on():
                shown_bio = style_clock_digits(
                    hhmm,
                    font_index_for_minute(bio_clock_font_selection(),
                                          minute))
            want_about = (shown_bio + " " + base_bio).strip()
            if cur_about != want_about and last_about != want_about:
                kwargs["about"] = want_about
            elif cur_about == want_about and last_about != want_about:
                set_state("bio_clock_last", want_about)
        elif not bio_on:
            if get_state("bio_clock_last", ""):
                kwargs["about"] = get_state("bio_clock_base", "") or ""
            if font_bio_clock_is_on() and not bio_clock_is_on():
                set_state("font_bio_clock_on", "0")
        if kwargs:
            await self._profile_write(kwargs, name_on, bio_on)
        # Edit 49 — AFTER the flip is written, check for a manual
        # rename/bio edit and adopt it as the new base for the
        # next minute (the fetch no longer delays the flip).
        if name_on or bio_on:
            # Edit 93: adoption fetch every 10 minutes, not every
            # tick; manual rename adopted within 10 min.
            _now93 = time.time()
            if _now93 - getattr(self, "_clock_adopt93", 0) >= 600:
                self._clock_adopt93 = _now93
                await self._adopt_manual_profile_edits(name_on, bio_on)

    async def _profile_write(self, kwargs, name_on, bio_on):
        try:
            await self.client(UpdateProfileRequest(**kwargs))
            self._profile_flood_until = 0
            if "first_name" in kwargs:
                self.me.first_name = kwargs["first_name"]
                set_state("clock_last_name",
                          kwargs["first_name"] if name_on else "")
            if "about" in kwargs:
                set_state("bio_clock_last",
                          kwargs["about"] if bio_on else "")
        except FloodWaitError as e:
            # No permanent lag: the loop wakes at expiry, catches
            # up with the then-current minute, then realigns.
            self._profile_flood_until = time.time() + max(1, e.seconds)
            log("profile clock flood-wait:", e.seconds)
        except Exception as e:
            log("profile clock tick failed:", e)

    async def _adopt_manual_profile_edits(self, name_on, bio_on):
        """Edit 49 — post-flip adoption: fetch the account fresh;
        a first name whose base differs from the stored clock base
        (and is not our own last-applied name) is a manual rename
        — adopt it so the next tick writes NEWBASE + time instead
        of reverting the user. Same for the bio."""
        try:
            if name_on:
                fresh = await self.client.get_me()
                if fresh is not None:
                    self.me = fresh
                    cur = fresh.first_name or ""
                    candidate = strip_clock_suffix(cur)
                    base = get_state("clock_base_name", "")
                    if candidate and candidate != base \
                            and cur != get_state("clock_last_name", ""):
                        set_state("clock_base_name", candidate)
                        log("clock: manual rename adopted as base: %r"
                            % candidate)
            if bio_on:
                cur_about = await self._get_current_about()
                if cur_about is not None:
                    adopted = strip_bio_clock_prefix(cur_about)
                    if adopted != get_state("bio_clock_base", "") \
                            and cur_about != get_state(
                                "bio_clock_last", ""):
                        set_state("bio_clock_base", adopted)
                        log("bio clock: manual edit adopted as base")
        except Exception as e:
            log("profile adoption check failed:", e)

    # ----- bio clock (ساعت بیو, command 6, Edit 37) -----
    async def _get_current_about(self):
        """The account's current bio (about), or None when it could
        not be read (Edit 49 — '' used to mean both "empty bio"
        and "fetch failed", and a failed fetch was then adopted
        as a manual edit that wiped the stored bio base)."""
        try:
            res = await self.client(GetFullUserRequest(self.me if self.me else "me"))
            full = getattr(res, "full_user", None)
            return getattr(full, "about", "") or ""
        except Exception as e:
            log("bio: could not read the current bio:", e)
            return None

    async def set_bio_clock(self, on, event, is_manager=False):
        await self._refresh_me()
        if on:
            base = strip_bio_clock_prefix(await self._get_current_about() or "")
            set_state("bio_clock_base", base)
            set_state("bio_clock_on", "1")
            await self.profile_clock_tick()
            await self._notify(event, "ساعت بیو روشن شد", is_manager)
        else:
            set_state("bio_clock_on", "0")
            set_state("font_bio_clock_on", "0")
            cur = await self._get_current_about() or ""
            if cur and cur != get_state("bio_clock_last", ""):
                base = strip_bio_clock_prefix(cur)  # manual edit wins
            else:
                base = get_state("bio_clock_base", "") or \
                    strip_bio_clock_prefix(cur)
            try:
                await self.client(UpdateProfileRequest(about=base))
                set_state("bio_clock_last", "")
            except FloodWaitError as e:
                log("bio clock off flood-wait:", e.seconds)
            except Exception as e:
                log("bio clock off failed:", e)
            await self._notify(event, "ساعت بیو خاموش شد", is_manager)

    async def set_font_bio_clock(self, on, event, is_manager=False):
        """Font bio clock (Edit 41 linkage, like the name clock)."""
        if on and not bio_clock_is_on():
            await self._refresh_me()
            base = strip_bio_clock_prefix(await self._get_current_about() or "")
            set_state("bio_clock_base", base)
            set_state("bio_clock_on", "1")
        set_state("font_bio_clock_on", "1" if on else "0")
        await self.profile_clock_tick()
        await self._notify(
            event,
            "فونت ساعت بیو روشن شد" if on else "فونت ساعت بیو خاموش شد",
            is_manager,
        )

    async def turn_off_all_features(self):
        """Edit 37 — turn off everything that is on (clock + bio
        clock + both fonts) and restore the name and bio, BEFORE a
        logout or on subscription expiry. One UpdateProfileRequest
        carries every field that needs restoring."""
        await self._refresh_me()
        if not self.client or not self.me:
            set_state("clock_on", "0")
            set_state("font_clock_on", "0")
            set_state("bio_clock_on", "0")
            set_state("font_bio_clock_on", "0")
            return
        kwargs = {}
        if clock_is_on() or font_clock_is_on():
            base = get_state("clock_base_name", "") or strip_clock_suffix(self.me.first_name or "")
            if (self.me.first_name or "") != base:
                kwargs["first_name"] = base or self.me.first_name
        if bio_clock_is_on() or font_bio_clock_is_on():
            base = get_state("bio_clock_base", "")
            if not base:
                base = strip_bio_clock_prefix(await self._get_current_about() or "")
            kwargs["about"] = base
        set_state("clock_on", "0")
        set_state("font_clock_on", "0")
        set_state("bio_clock_on", "0")
        set_state("font_bio_clock_on", "0")
        set_state("bio_clock_last", "")
        set_state("clock_last_name", "")
        if kwargs:
            try:
                await self.client(UpdateProfileRequest(**kwargs))
                if "first_name" in kwargs:
                    self.me.first_name = kwargs["first_name"]
            except FloodWaitError as e:
                log("turn off features flood-wait:", e.seconds)
            except Exception as e:
                log("turn off features failed:", e)

    # ----- Edit 54: deliveries via the helper bot -----
    # Saved deleted messages, made stickers/GIFs and downloads
    # used to land in Saved Messages / the GIFs section as the
    # ACCOUNT's messages. Now: in-chat creations/downloads are
    # summoned INLINE via the helper (cached file_id result);
    # private files go to the helper bot's PV; Saved Messages is
    # only the fallback when the helper cannot deliver.
    _DELIVERY_KINDS = {
        "photo": "photo", "video": "video", "ttl_video": "video",
        "video_note": "video", "document": "document",
        "sticker": "sticker", "gif": "mpeg4_gif",
        "animation": "mpeg4_gif", "audio": "audio",
        "voice": "voice",
    }

    async def _helper_file_id(self, path, kind):
        """Upload a local file to the helper chat once to obtain
        its Bot API file_id (caption token; helper parks it in
        state). Serialized so file_ids never cross. Returns
        (file_id, bot_kind) or ('', '')."""
        if not self._helper_connected() or not self.client:
            return "", ""
        helper = get_helper(self.owner_id) or {}
        username = helper.get("username") or ""
        if not username or not os.path.exists(path):
            return "", ""
        if self._delivery_lock is None:
            self._delivery_lock = asyncio.Lock()
        async with self._delivery_lock:
            import secrets
            token = secrets.token_hex(6)
            set_state("helper_delivery_file_" + token, "")
            attrs = None
            if kind == "sticker":
                attrs = [DocumentAttributeSticker(
                    alt="✨", stickerset=InputStickerSetEmpty())]
            elif kind in ("gif", "animation"):
                attrs = [DocumentAttributeAnimated()]
            sent = None
            try:
                sent = await self.client.send_file(
                    username, path,
                    caption="delivery:" + token,
                    attributes=attrs,
                    voice_note=(kind == "voice"),
                    video_note=(kind == "video_note"))
                self._mark_own(sent)
                deadline = time.time() + 8.0
                while time.time() < deadline:
                    raw = get_state(
                        "helper_delivery_file_" + token, "")
                    if raw:
                        data = json.loads(raw)
                        return (str(data.get("file_id") or ""),
                                str(data.get("kind") or ""))
                    await asyncio.sleep(0.1)
                log("delivery: helper did not park a file_id")
                return "", ""
            except Exception as e:
                log("delivery handoff failed:", e)
                return "", ""
            finally:
                set_state("helper_delivery_file_" + token, "")
                if sent is not None:
                    try:
                        await sent.delete()
                    except Exception:
                        pass

    async def _deliver_file_inline(self, chat_id, path, kind,
                                   caption=None, reply_to=None):
        """Deliver a file INTO chat_id via the helper inline
        summon. True on success."""
        file_id, bot_kind = await self._helper_file_id(path, kind)
        if not file_id:
            return False
        inline_kind = {
            "animation": "mpeg4_gif", "sticker": "sticker",
            "video": "video", "document": "document",
            "photo": "photo", "audio": "audio",
            "voice": "voice",
        }.get(bot_kind, self._DELIVERY_KINDS.get(
            kind, "document"))
        sent = await self._helper_inline_send(
            int(chat_id), caption=caption or "",
            reply_to=reply_to, file_id=file_id, kind=inline_kind)
        return sent is not None

    async def _deliver_file_private(self, path, kind,
                                    caption=None):
        """Deliver a private file to the helper bot's PV (recent
        saves, دانلود, آپدیت). True on success; caller falls
        back to Saved Messages."""
        file_id, bot_kind = await self._helper_file_id(path, kind)
        if not file_id:
            return False
        method, field = {
            "sticker": ("sendSticker", "sticker"),
            "animation": ("sendAnimation", "animation"),
            "video": ("sendVideo", "video"),
            "document": ("sendDocument", "document"),
            "photo": ("sendPhoto", "photo"),
            "audio": ("sendAudio", "audio"),
            "voice": ("sendVoice", "voice"),
        }.get(bot_kind, ("sendDocument", "document"))
        data = {"chat_id": self.owner_id, field: file_id}
        if caption and method != "sendSticker":
            data["caption"] = caption[:1024]
            data["parse_mode"] = "HTML"
        try:
            res = self.helper_api(method, data)
            return bool(res and res.get("ok"))
        except Exception as e:
            log("delivery helper PV failed:", e)
            return False

    async def _deliver_text_private(self, text):
        """Private text (deleted-message notice) via helper PV,
        Saved Messages fallback."""
        if self._helper_connected():
            try:
                res = self.helper_api("sendMessage", {
                    "chat_id": self.owner_id, "text": text,
                    "parse_mode": "HTML"})
                if res and res.get("ok"):
                    return True
            except Exception as e:
                log("delivery text helper PV failed:", e)
        sent = await self.client.send_message(
            "me", text, parse_mode="html")
        self._mark_own(sent)
        return True

    async def save_media_to_saved_messages(self, path, kind, header, text):
        """Deliver a saved media file: Edit 54 — via the HELPER
        bot's PV (recent/timed/آپدیت saves no longer land in
        Saved Messages); Saved Messages only as fallback. Video
        messages cannot carry a visible caption, so the details
        follow as a text."""
        caption = header + ("\n\n" + text if text else "")
        if kind == "video_note":
            if await self._deliver_file_private(
                    path, kind, caption=None):
                await self._deliver_text_private(caption)
                return None
        elif await self._deliver_file_private(
                path, kind, caption=caption):
            return None
        if kind == "video_note":
            sent = await self.client.send_file(
                "me", path, video_note=True,
            )
            self._mark_own(sent)
            reply = await self.client.send_message(
                "me", caption, parse_mode="html",
                reply_to=(sent.id if sent else None),
            )
            self._mark_own(reply)
            return sent
        sent = await self.client.send_file(
            "me", path, caption=caption, parse_mode="html",
            voice_note=(kind == "voice"),
        )
        self._mark_own(sent)
        return sent

    # ----- recent: save deleted PV messages to Saved Messages -----
    async def set_recent(self, payload, event, is_manager=False):
        # Edit 53 — payload (kind, on): pv/group/channel.
        if isinstance(payload, tuple):
            kind, on = payload
        else:
            kind, on = "pv", bool(payload)
        keys = {"pv": ("recent_on", "ریسنت"),
                "group": ("recent_group_on", "ریسنت گروه"),
                "channel": ("recent_channel_on", "ریسنت چنل")}
        key, label = keys.get(kind, keys["pv"])
        set_state(key, "1" if on else "0")
        await self._notify(
            event, "%s %s شد" % (label, "روشن" if on else "خاموش"),
            is_manager)

    @staticmethod
    def _media_kind(msg):
        """photo / video / voice / video_note / document / sticker / gif."""
        media = getattr(msg, "media", None)
        if not media:
            return ""
        doc = getattr(media, "document", None)
        if getattr(media, "photo", None) is not None:
            return "ttl_photo" if getattr(media, "ttl_seconds", None) else "photo"
        if doc is None:
            # e.g. a link preview (MessageMediaWebPage) — nothing to
            # download; the text route handles it.
            return ""
        if doc is not None:
            attrs = getattr(doc, "attributes", []) or []
            kinds = {type(a).__name__ for a in attrs}
            # Edit 50 — sticker/animated FIRST: a GIF document
            # carries DocumentAttributeVideo AND
            # DocumentAttributeAnimated, and a video sticker
            # carries the video attribute too — checking video
            # first classified every GIF as "video" and video
            # stickers as "video", so the panel spam capture
            # refused them («متن یا استیکر یا گیف بفرست») even
            # though the user sent exactly that. This was the
            # اسپم sticker/GIF bug (old accounts included — it
            # was never state, it was this order).
            if "DocumentAttributeSticker" in kinds:
                return "sticker"
            if "DocumentAttributeAnimated" in kinds:
                return "gif"
            if "DocumentAttributeVideo" in kinds:
                for a in attrs:
                    if type(a).__name__ == "DocumentAttributeVideo" and getattr(a, "round_message", False):
                        return "video_note"
                return "ttl_video" if getattr(media, "ttl_seconds", None) else "video"
            if "DocumentAttributeAudio" in kinds:
                for a in attrs:
                    if type(a).__name__ == "DocumentAttributeAudio" and getattr(a, "voice", False):
                        return "voice"
            return "document"
        return "document"

    def _ai_triggered(self, event, text):
        """Edit 62 — دستیار سلف trigger check shared by the own
        and incoming paths: on by default, name addressed in any
        form (سلام ترور / هوی ترور / ترور الو / فحش+ترور) or a
        reply to one of ترور's own answers."""
        if not text or not ai_assistant_is_on():
            return False
        reply_to = getattr(
            getattr(event.message, "reply_to", None),
            "reply_to_msg_id", None) or getattr(
            event.message, "reply_to_msg_id", None)
        return _ai61.should_trigger(
            text,
            reply_to_ai=bool(reply_to
                             and reply_to in self._ai_msg_ids))

    async def _ai_thread_context(self, event, limit=14):
        """Edit 63: walk the reply chain (reply_to ancestors)
        so a long reply thread stays coherent — oldest first,
        [(role, text)]. Ali: «وقتی زنجیره ریپلای طولانی میشه
        گم می‌کنه مکالمه درباره چیه». Bounded, cycle-safe,
        stops at a missing/deleted ancestor; ترور's own
        answers (helper/self) are role=assistant."""
        chain = []
        seen = set()
        msg = getattr(event, "message", None)
        chat_id = getattr(event, "chat_id", None)
        for _ in range(limit):
            reply_to = getattr(
                getattr(msg, "reply_to", None),
                "reply_to_msg_id", None) or getattr(
                msg, "reply_to_msg_id", None)
            if not reply_to or int(reply_to) in seen:
                break
            seen.add(int(reply_to))
            try:
                parent = await asyncio.wait_for(
                    self.client.get_messages(
                        chat_id, ids=int(reply_to)), timeout=4)
            except Exception:
                break
            if parent is None:
                break
            if isinstance(parent, (list, tuple)):
                parent = parent[0] if parent else None
                if parent is None:
                    break
            body = (getattr(parent, "raw_text", None)
                    or getattr(parent, "text", None)
                    or getattr(parent, "message", None) or "")
            body = str(body).strip()
            if body:
                is_ai = (int(getattr(parent, "id", 0) or 0)
                         in self._ai_msg_ids
                         or bool(getattr(parent, "out", False)))
                chain.append(("assistant" if is_ai else "user",
                              body))
            msg = parent
        chain.reverse()
        return chain

    async def _ai_answer(self, event, text, own=False):
        """Edit 62 — دستیار سلف (ترور) answers INLINE via the
        HELPER in the same chat (the پنل mechanism), whether Ali
        typed the trigger himself or somebody else addressed
        ترور. Runs as its own task: the API call (seconds) never
        blocks commands, پنل or پینگ. No key = a clear status +
        one-tap مینی اپ button for the OWNER (throttled per
        chat), never silently dead; strangers get silence so a
        group is not spammed with setup notices. The key is
        read per call from state (mini-app entered) and never
        logged."""
        try:
            chat_id = int(getattr(event, "chat_id", 0) or 0)
            msg_id = int(getattr(event.message, "id", 0) or 0)
            sender_id = getattr(event, "sender_id", None)
            is_owner = own or sender_id == self.owner_id
            key = ai_api_key()
            if not key:
                if is_owner:
                    await self._ai_status_notice(
                        event,
                        "🤖 <b>دستیار سلف روشنه ولی کلید API ثبت "
                        "نشده.</b>\nاز مینی‌اپ، بخش دستیار سلف، "
                        "کلید رو وارد کن تا ترور جواب بده. "
                        "صدا زدنش: <code>سلام ترور</code>")
                return
            if self._ai_assistant is None:
                self._ai_assistant = _ai61.Assistant()
            sender_name = ""
            if not own:
                try:
                    sender = await asyncio.wait_for(
                        event.get_sender(), timeout=3)
                    sender_name = getattr(
                        sender, "first_name", "") or ""
                except Exception:
                    pass
            ans = await self._ai_assistant.reply(
                text, api_key=key, chat_id=chat_id,
                user_id=sender_id or self.owner_id,
                sender_name=sender_name)
            if not ans:
                if is_owner:
                    await self._ai_status_notice(
                        event,
                        "🤖 ترور الان جواب نمیده — کلید API یا "
                        "سرور هوش مصنوعی مشکل داره. یکم دیگه "
                        "دوباره صداش کن.")
                return
            sent = None
            if self._helper_connected():
                try:
                    sent = await asyncio.wait_for(
                        self._helper_inline_send(
                            chat_id, html.escape(ans),
                            reply_to=msg_id or None),
                        timeout=12)
                except Exception as e:
                    log("ai helper inline send failed:", e)
                    sent = None
            if sent is not None:
                if sent.get("msg_id"):
                    self._ai_msg_ids.add(int(sent["msg_id"]))
            else:
                # Same-chat fallback via the self account — the
                # answer still lands where ترور was called.
                try:
                    if own:
                        msg = await self.client.send_message(
                            chat_id, ans,
                            reply_to=msg_id or None)
                        self._mark_own(msg)
                        self._ai_msg_ids.add(int(msg.id))
                    else:
                        msg = await event.reply(ans)
                        self._mark_own(msg)
                        self._ai_msg_ids.add(int(msg.id))
                except Exception as e:
                    log("ai fallback reply failed:", e)
                    return
            if len(self._ai_msg_ids) > 200:
                self._ai_msg_ids = set(
                    list(self._ai_msg_ids)[-100:])
        except Exception as e:
            log("ai assistant answer failed:", e)

    async def _ai_status_notice(self, event, text):
        """One throttled status notice (no-key / API-down) with a
        one-tap مینی اپ button, helper-inline in the same chat."""
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        now = time.time()
        if now - self._ai_notice_at.get(chat_id, 0) < 600:
            return
        self._ai_notice_at[chat_id] = now
        keyboard = [[{
            "text": "مینی اپ — ثبت کلید دستیار سلف",
            "url": "https://t.me/%s?startapp=self"
                   % MAIN_BOT_USERNAME,
            "style": "primary",
        }]]
        sent = None
        if self._helper_connected():
            try:
                sent = await asyncio.wait_for(
                    self._helper_inline_send(
                        chat_id, text, keyboard=keyboard,
                        reply_to=int(getattr(
                            event.message, "id", 0) or 0) or None),
                    timeout=12)
            except Exception:
                sent = None
        if sent is None:
            try:
                await self._reply(
                    event,
                    re.sub(r"<[^>]+>", "", text),
                    parse_mode=None)
            except Exception:
                pass

    async def on_incoming_message(self, event):
        """Incoming messages (groups + PVs): manager dot-commands,
        the downloader (IG/TikTok links), the enemy auto-reply, and
        the recent cache for PVs. Order matters: a manager's command
        is a command, not a message to cache or reply to."""
        msg = event.message
        if msg is None or getattr(msg, "out", False):
            return
        if not self_is_on():
            return  # Edit 48 — off: no manager cmds/enemy/recent
        # Edit 50 — پیوی guard first: a locked/muted/blocked PV
        # message is deleted for both sides and never reaches the
        # enemy auto-reply or the recent cache.
        if await self._pv_guard(event):
            return
        # Edit 52 — فیلتر کلمه: incoming PV with a filtered word is
        # deleted for both sides.
        if await self._word_filter_guard(event):
            return
        # Edit 53 — group guards (ضد لینک/فوروارد، قفل مدیا/
        # استیکر، فیلتر کلمه گروه) + خوش آمدگویی.
        if await self._group_guard(event):
            return
        # Edit 52 — شمارش پیام counts every message in its chat.
        self._spawn_bg(self._counter_tick(event))
        # Edit 52 — a dice-emoji reply to a بازی match is a roll.
        if await self._game_roll_tick(event):
            return
        # Edit 54 — اتو کلیکر engine transport feed.
        if self._autoclicker_engine is not None:
            sender_name = ""
            try:
                sender = await event.get_sender()
                sender_name = getattr(sender, "username", "") or ""
            except Exception:
                pass
            self._autoclicker_feed(sender_name, msg)
        text = (msg.text or "").strip()
        sender_id = getattr(event, "sender_id", None)
        # 1) A manager's dot-prefixed command (e.g. ".پینگ") — the dot
        # is REQUIRED for managers; without it this is a normal message.
        if text.startswith(".") and sender_id and is_self_manager(sender_id):
            key, payload = parse_command(text[1:])
            if key is not None:
                if key not in MANAGER_COMMANDS:
                    # Edit 35 — a manager's message cannot be edited,
                    # so the refusal stays a reply, but short/plain.
                    await self._reply(
                        event,
                        "این دستور برای مدیرها نیست — فقط ۱ تا ۴، ۸ تا ۱۰، ۱۲ و ۱۳",
                        parse_mode=None,
                    )
                    return
                await self.dispatch_command(key, payload, event, is_manager=True)
                return
        # Edit 62 — دستیار سلف (ترور): on by default; anyone
        # addressing ترور (or replying to its answer) gets a
        # HELPER inline answer in this chat. Spawned as a task —
        # Edit 61 awaited the API inline here, stalling enemy/
        # recent handling for the whole API round trip.
        if self._ai_triggered(event, text):
            asyncio.create_task(self._ai_answer(event, text))
            return
        # 2) An enemy's message: reply with a saved attacker text.
        # (Edit 35 — the downloader no longer runs here: it reacted
        # to ANYONE's link, so other people got their messages
        # deleted and downloaded. Only the self owner's own messages
        # reach it now, via on_command_message.)
        if sender_id and await self.enemy_auto_reply(event):
            return
        # 3) The recent cache. Edit 54 ROOT CAUSE: is_channel is
        # True for SUPERGROUPS too and was checked before
        # is_group, so supergroup messages were filed as
        # 'channel' (ریسنت گروه looked broken; the channel
        # toggle gated both). classify_chat_kind uses the
        # entity's megagroup/broadcast flags.
        chat_kind = classify_chat_kind(event)
        if not chat_kind:
            return
        if chat_kind == "group" and not recent_group_is_on():
            return
        if chat_kind == "channel" and not recent_channel_is_on():
            return
        if chat_kind == "pv" and not recent_is_on():
            return  # Edit 61: store nothing when ریسنت is off
        chat_id = getattr(event, "chat_id", None)
        if not chat_id or int(chat_id) == (self.me.id if self.me else 0):
            return  # Saved Messages to self — nothing to recover there
        chat_title = ""
        if chat_kind != "pv":
            chat_obj = getattr(event, "chat", None)
            chat_title = (getattr(chat_obj, "title", "") or "")
        sender = await event.get_sender() if hasattr(event, "get_sender") else None
        kind = self._media_kind(msg)
        is_ttl = getattr(getattr(msg, "media", None), "ttl_seconds", None) is not None
        # Edit 38 — cache FIRST (empty path), then download in a
        # BACKGROUND task. The old code awaited the download inline
        # and only cached afterwards: for a big video the download
        # takes minutes, and a message deleted before cache_message
        # ran had NO row at all — on_deleted found nothing and the
        # video was lost. The task updates the row's path when it
        # finishes (update_cached_path); on_deleted waits for a
        # pending download (bounded) before deciding the media is
        # gone. A background task never blocks commands.
        # Edit 37 — download ALL incoming PV media at arrival while
        # recent is on (every kind: photo, video, document/file,
        # audio, voice, sticker, gif, video_note) and store the path,
        # so a later deletion can send the file — a deleted message
        # cannot be fetched afterwards. The 500 MB skip, the 2 GB
        # total-size guard and the 500 rows / 7 days prune stay. A
        # failed download is retried once: a transient failure on a
        # big video used to lose it forever, and the deletion notice
        # could only say the media was unrecoverable.
        cache_message(
            chat_id, msg.id,
            getattr(sender, "id", None) or getattr(event, "sender_id", None),
            getattr(sender, "first_name", "") or "",
            getattr(sender, "username", "") or "",
            int(getattr(msg, "date", None).timestamp()) if getattr(msg, "date", None) else int(time.time()),
            msg.text or "",
            kind, "", is_ttl=is_ttl,
            chat_kind=chat_kind, chat_title=chat_title,
        )
        path = ""
        kind_on = (recent_is_on() if chat_kind == "pv" else
                   recent_group_is_on() if chat_kind == "group"
                   else recent_channel_is_on())
        if kind and kind_on:
            size = 0
            try:
                size = int(getattr(getattr(msg, "file", None), "size", 0) or 0)
            except Exception:
                pass
            if size > MEDIA_MAX_BYTES:
                log("recent: skipping a %s-byte file (over the 500 MB arrival cap)"
                    % size)
            elif cache_dir_size() >= CACHE_MAX_BYTES:
                log("recent: cache dir is over its cap — not downloading")
            elif size and not ensure_storage_space(size):
                # Edit 60 — never start an arrival download that
                # cannot fit with reserve headroom (disk-full
                # outage); cleanup inside may free room first.
                log("recent: skipping a %s-byte file (no room "
                    "with reserve)" % size)
            else:
                task = asyncio.create_task(
                    self._recent_download_task(chat_id, msg.id, msg))
                self._recent_downloads[msg.id] = task
                if len(self._recent_downloads) > 1000:
                    # Only ever keeps live tasks (done ones remove
                    # themselves); this is a safety net, not a limit.
                    done = [k for k, t in self._recent_downloads.items() if t.done()]
                    for k in done:
                        self._recent_downloads.pop(k, None)
                if is_ttl:
                    # Timed media only exists right now: wait for the
                    # download before the auto-save below (the task
                    # itself is shielded, so a timeout here does not
                    # cancel the download — it keeps running for a
                    # later deletion).
                    try:
                        await asyncio.wait_for(
                            asyncio.shield(task), timeout=ON_DELETED_WAIT_SECONDS)
                    except Exception as e:
                        log("recent: timed download wait ended:", e)
                    row = get_cached(chat_id, msg.id)
                    path = (row or {}).get("media_path") or ""
        # Edit 33 — Ali's correction of Edit 31: while recent is on,
        # ONLY timed media is saved the moment it arrives (a timed
        # photo/video/voice/video message disappears, so that is the
        # only moment it can be saved). Ordinary photos, voice,
        # gifs and stickers are NOT saved on arrival — only when they
        # are DELETED (the on_deleted path) or when they are timed.
        if kind_on and is_ttl and kind and path and os.path.exists(path) and os.path.getsize(path) > 0:
            name = (getattr(sender, "first_name", "") or "").strip()
            uname = (getattr(sender, "username", "") or "").strip()
            who = name + (" (@" + uname + ")" if uname else "")
            where = {"pv": "پیوی", "group": "گروه",
                     "channel": "چنل"}[chat_kind]
            header = (
                "<b>📥 پیام تایم‌دار %s</b>\n" % where
                + ("💬 " + html.escape(chat_title) + "\n"
                   if chat_title else "")
                + "👤 " + (who or "ناشناس") + "\n"
                "🕐 " + tehran_stamp(int(getattr(msg, "date", None).timestamp()) if getattr(msg, "date", None) else int(time.time()))
            )
            try:
                await self.save_media_to_saved_messages(path, kind, header, msg.text or "")
            except Exception as e:
                log("recent auto-save failed:", e)

    async def _recent_download_task(self, chat_id, msg_id, msg):
        """One arrival download, in the background (Edit 38): the row
        is already cached (empty path); when the file lands, the
        row's media_path is updated. A failed download is retried
        once. Returns the path, or ''."""
        try:
            ext = ""
            try:
                ext = getattr(getattr(msg, "file", None), "ext", "") or ""
            except Exception:
                pass
            cand = os.path.join(CACHE_DIR, "%s_%s%s" % (chat_id, msg_id, ext))
            path = ""
            for attempt in range(2):
                try:
                    os.makedirs(CACHE_DIR, exist_ok=True)
                    # Timed photos/videos are downloaded on arrival —
                    # that is the only moment they still exist.
                    got = await msg.download_media(file=cand)
                    # download_media returns None for media that cannot
                    # be downloaded (e.g. a link preview): do not store
                    # a path to a file that was never created, and do
                    # not retry that.
                    if not got or not os.path.exists(cand) or os.path.getsize(cand) == 0:
                        cand = ""
                    path = cand
                    break
                except Exception as e:
                    log("recent media download failed (attempt %d):" % (attempt + 1), e)
                    path = ""
                    if attempt == 0:
                        await asyncio.sleep(1)
            if path:
                update_cached_path(chat_id, msg_id, path)
            return path
        finally:
            self._recent_downloads.pop(msg_id, None)

    async def on_deleted(self, event):
        """A message was deleted in a chat — recover it from the
        cache. Edit 53 (the flood fix): a delete event WITH a
        chat_id only ever matches THAT chat's row; a peer-less
        event (private chats) only matches PRIVATE rows. The old
        any-chat fallback turned every group admin delete / own
        حذف / cheat-dice delete whose id collided with a cached
        PV row into a fake "deleted PV message" recovery. Rows
        older than the cache window and our own deletions are
        never recovered either."""
        if not self_is_on():
            return  # Edit 48 — off: recent recovery paused
        for mid in event.deleted_ids or []:
            chat_id = getattr(event, "chat_id", None)
            if chat_id:
                if self._was_self_deleted(chat_id, mid):
                    continue
                row = get_cached(chat_id, mid)
            else:
                row = get_cached_private(mid)
                if row and self._was_self_deleted(
                        row.get("chat_id"), mid):
                    continue
            if not row:
                continue
            if int(row.get("date") or 0) < \
                    int(time.time()) - CACHE_MAX_AGE:
                delete_cached(row["chat_id"], mid)
                continue
            if int(row.get("sender_id") or 0) == \
                    int(self.owner_id or 0):
                delete_cached(row["chat_id"], mid)
                continue
            kind0 = row.get("media_type") or ""
            path0 = row.get("media_path") or ""
            if kind0 and (not path0 or not os.path.exists(path0)):
                task = self._recent_downloads.get(mid)
                if task is not None:
                    try:
                        await asyncio.wait_for(
                            asyncio.shield(task),
                            timeout=ON_DELETED_WAIT_SECONDS)
                    except Exception as e:
                        log("recent: waited for the pending "
                            "download:", e)
                    row = get_cached(row["chat_id"], mid) or row
            delete_cached(row["chat_id"], mid, remove_file=False)
            row_kind = row.get("chat_kind") or "pv"
            kind_on = (recent_is_on() if row_kind == "pv" else
                       recent_group_is_on() if row_kind == "group"
                       else recent_channel_is_on())
            if not kind_on:
                # Edit 61 leak: row deleted with remove_file=
                # False and this continue left the media file
                # on disk forever.
                _p = row.get("media_path") or ""
                if _p:
                    try:
                        os.remove(_p)
                    except OSError:
                        pass
                continue
            name = (row.get("sender_name") or "").strip()
            uname = (row.get("sender_username") or "").strip()
            who = name + (" (@" + uname + ")" if uname else "")
            where = {"pv": "پیوی", "group": "گروه",
                     "channel": "چنل"}.get(row_kind, "پیوی")
            header = (
                "<b>🗑 پیام حذف‌شده %s</b>\n" % where
                + ("💬 " + html.escape(row.get("chat_title") or "")
                   + "\n" if row.get("chat_title") else "")
                + "👤 " + (who or "ناشناس") + "\n"
                "🕐 " + tehran_stamp(
                    row.get("date") or int(time.time()))
            )
            text = (row.get("text") or "").strip()
            kind = row.get("media_type") or ""
            path = row.get("media_path") or ""
            try:
                if kind and path and os.path.exists(path) \
                        and os.path.getsize(path) > 0:
                    await self.save_media_to_saved_messages(
                        path, kind, header, text)
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                elif text:
                    await self._deliver_text_private(
                        header + "\n\n" + html.escape(text))
                else:
                    await self._deliver_text_private(
                        header
                        + "\n<i>(رسانه قابل بازیابی نبود)</i>")
            except Exception as e:
                log("recent save failed:", e)

    # ----- download: fetch a linked message into Saved Messages -----
    async def _download_message_core(self, link):
        """Fetch a linked message and save it to Saved Messages
        (download the media — never just forward — video messages
        and timed photos only exist if grabbed). Returns
        (ok, text): the outcome line (HTML). The command path
        replies it, the panel action edits it into the panel."""
        parsed = parse_message_link(link)
        if not parsed:
            return False, (
                "<b>❌ لینک درست نیست</b> — لینک باید به یه پیام باشه (t.me/.../123)."
            )
        chat_ref, msg_id = parsed
        try:
            msg = await self.client.get_messages(chat_ref, ids=msg_id)
        except Exception as e:
            log("download get_messages failed:", e)
            return False, "<b>❌ نتونستم پیام رو بگیرم</b> — " + str(e)[:100]
        if not msg:
            return False, (
                "<b>❌ پیام پیدا نشد</b> — شاید توی اون چنل/گروه نیستی."
            )
        text = (getattr(msg, "text", "") or "").strip()
        kind = self._media_kind(msg)
        try:
            if kind:
                # Download (never just forward): video messages and
                # timed photos only exist if we grab them ourselves.
                os.makedirs(CACHE_DIR, exist_ok=True)
                ext = ""
                try:
                    ext = getattr(getattr(msg, "file", None), "ext", "") or ""
                except Exception:
                    pass
                path = os.path.join(CACHE_DIR, "dl_%s_%s%s" % (int(time.time()), msg_id, ext))
                got = await msg.download_media(file=path)
                if not got or not os.path.exists(path) or os.path.getsize(path) == 0:
                    # Edit 30 — the old code sent a path that was never
                    # created ("Not an existing file"). Fall back to
                    # forwarding the message as-is.
                    log("download: no file produced, forwarding instead")
                    sent = await self.client.forward_messages("me", msg)
                    self._mark_own(sent)
                else:
                    # Edit 31 — keep a song exactly like the original:
                    # its title/performer/filename attributes and its
                    # cover (the largest thumbnail) ride along.
                    attrs = None
                    thumb_path = None
                    try:
                        doc = getattr(getattr(msg, "media", None), "document", None)
                        if doc is not None:
                            attrs = list(getattr(doc, "attributes", []) or []) or None
                            thumb_path = os.path.join(
                                CACHE_DIR, "dl_%s_%s_thumb.jpg" % (int(time.time()), msg_id))
                            got_thumb = await msg.download_media(file=thumb_path, thumb=-1)
                            if not got_thumb or not os.path.exists(thumb_path):
                                thumb_path = None
                    except Exception as e:
                        log("download thumb/attrs failed:", e)
                        attrs, thumb_path = None, None
                    if not await self._deliver_file_private(
                            path, kind, caption=text or None):
                        sent = await self.client.send_file(
                            "me", path, caption=text or None,
                            parse_mode="html",
                            voice_note=(kind == "voice"),
                            video_note=(kind == "video_note"),
                            attributes=attrs, thumb=thumb_path)
                        self._mark_own(sent)
                    try:
                        os.remove(path)
                        if thumb_path:
                            os.remove(thumb_path)
                    except OSError:
                        pass
            elif text:
                await self._deliver_text_private(
                    html.escape(text))
            else:
                # No text and no downloadable media (a poll, a dice,
                # a bare link preview...): forward it as-is.
                sent = await self.client.forward_messages("me", msg)
                self._mark_own(sent)
        except Exception as e:
            log("download save failed:", e)
            return False, "<b>❌ دانلود نشد</b> — " + str(e)[:100]
        return True, "<b>✅ دانلود شد و از طریق هلپر فرستاده شد</b>"

    async def download_message(self, link, event):
        """دانلود <link>: the command path — save the linked message
        and reply with the outcome."""
        _ok, text = await self._download_message_core(link)
        await self._reply(event, text)

    # Edit 56 — .فور executor removed from the self: it is an
    # ATTACKER (main bot) command. parse_command returns
    # (None, None) for it, so the self silently ignores .فور
    # (no execute, no error, no delete).

    async def save_command(self, event, target=None):
        """Command 19 — سیو (Edit 36, Edit 37 adds [آیدی]): reply to
        any message with exactly "سیو" and it goes to Saved Messages;
        "سیو <id>" forwards it to THAT id instead (a numeric Telegram
        id or a @username). The "سیو" message itself is deleted so
        NOTHING shows in the friend's chat (the anti-embarrassment
        requirement — a stray "سیو" must never speak in the middle of
        a conversation). No reply means silent: no error, no hint.
        A forward failure is reported to Saved Messages only, never
        to the chat. A failed delete is only logged."""
        reply_to = getattr(
            getattr(event.message, "reply_to", None), "reply_to_msg_id", None
        )
        if not reply_to:
            return
        try:
            target_msg = await self.client.get_messages(event.chat_id, ids=reply_to)
        except Exception as e:
            log("save: could not fetch the replied message:", e)
            target_msg = None
        if target_msg is None:
            return
        dest = target if target is not None else "me"
        await self._save_message(target_msg, dest)
        # Delete the command message either way — nothing may show
        # in the friend's chat, success or failure.
        try:
            await event.message.delete()
        except Exception as e:
            log("save: could not delete the command message:", e)

    async def _save_message(self, target_msg, dest="me"):
        """Save one message: Edit 54 — the default destination is
        the HELPER bot's PV (download + deliver, no forward
        header, nothing in Saved/GIFs); an explicit سیو <id>
        still forwards to that id. Returns (ok, note)."""
        if dest == "me" and self._helper_connected():
            try:
                kind = self._media_kind(target_msg)
                text = (getattr(target_msg, "text", "") or "")
                if kind:
                    os.makedirs(CACHE_DIR, exist_ok=True)
                    ext = ""
                    try:
                        ext = getattr(
                            getattr(target_msg, "file", None),
                            "ext", "") or ""
                    except Exception:
                        pass
                    path = os.path.join(
                        CACHE_DIR, "save_%d%s"
                        % (int(time.time() * 1000), ext))
                    got = await target_msg.download_media(file=path)
                    if got and os.path.exists(path) \
                            and os.path.getsize(path) > 0:
                        try:
                            if await self._deliver_file_private(
                                    path, kind,
                                    caption=text or None):
                                return True, "سیو شد"
                        finally:
                            try:
                                os.remove(path)
                            except OSError:
                                pass
                elif text:
                    await self._deliver_text_private(
                        html.escape(text))
                    return True, "سیو شد"
            except Exception as e:
                log("save via helper failed, forward fallback:", e)
        try:
            sent = await self.client.forward_messages(dest, target_msg)
            self._mark_own(sent)
            return True, "سیو شد"
        except Exception as e:
            log("save: forward failed:", e)
            try:
                sent = await self.client.send_message(
                    "me",
                    "<b>سیو نشد</b> — %s" % html.escape(str(e)[:80]),
                    parse_mode="html",
                )
                self._mark_own(sent)
            except Exception as e2:
                log("save: error notice failed:", e2)
            return False, "سیو نشد"

    # ----- helper bot: ست هلپر (command 20) + panel via helper -----

    async def set_helper_command(self, token, event):
        """ست هلپر <token> (command 20): validate the token with
        getMe and store it. The token is never logged. A bad token
        gets a short reply. Edit 45 — NO setWebhook call any more:
        the Python helper (selfbot/helper.py) long-polls the token
        and clears its webhook itself when it takes over, so the
        row is all the self needs to store. Edit 41 — the helper
        is what the پنل command SUMMONS (inline_query + click, in
        the same chat); it also answers inline queries typed by
        hand and the callbacks of messages it inserted."""
        res = _bot_api(token, "getMe", {})
        if not res or not res.get("ok"):
            await self._reply(event, "توکن هلپر درست نیست")
            return
        result = res.get("result") or {}
        bot_id = result.get("id")
        username = result.get("username") or ""
        # Edit 52 — OLD-USER stale state: changing the helper used
        # to leave the old bot's panel state behind (its photo
        # file_id — file_ids are per-bot — panel identity, pending
        # actions), and the helper process kept polling the OLD
        # token (sync_tokens never restarted a known uid), so the
        # new helper never activated and the panel stayed text.
        # Clear the old bot's webhook + every panel leftover, and
        # drop any stale main-db helper row for this uid.
        old = get_helper(self.owner_id)
        if old and old.get("token") and old["token"] != token:
            _bot_api(old["token"], "setWebhook", {"url": ""})
        try:
            with db() as c:
                c.execute(
                    "DELETE FROM helper_panel_state WHERE user_id = ?",
                    (self.owner_id,))
                c.execute(
                    "DELETE FROM helper_actions WHERE user_id = ?",
                    (self.owner_id,))
        except Exception as e:
            log("set_helper: panel state clear failed:", e)
        if os.path.abspath(MAIN_DB_PATH) != os.path.abspath(DB_PATH):
            try:
                with db(MAIN_DB_PATH) as c:
                    c.execute(
                        "DELETE FROM self_helper WHERE user_id = ?",
                        (self.owner_id,))
            except Exception:
                pass
        set_state(panel_key104(
            "panel_pending_token", self.owner_id), "")
        set_state(panel_key104(
            "panel_instances", self.owner_id), "{}")
        set_state("helper_on", "1")
        set_helper_row(token, bot_id, username, self.owner_id)
        # Edit 89: init panel state row for the new user now,
        # so first پنل never races a missing row.
        clear_panel_photo104(self.owner_id)
        set_panel_state(self.owner_id, page="menu", panel_kind="text",
                        panel_photo_file_id="", panel_photo_pending=0)
        await self._notify(
            event,
            # Edit 41 — the panel summons the helper into the chat
            # where پنل is typed (inline_query + click); /start is
            # NOT needed for the summon, but inline mode must be
            # enabled in BotFather (/setinline) or the query returns
            # nothing.
            "هلپر ست شد: @%s — پنل با دستور پنل همونجا احضار می‌شه (اینلاین رو با /setinline روشن کن)"
            % username,
        )

    async def _delete_helper_core(self):
        """Remove the helper: the webhook first (while the token is
        still known), then the stored row. Returns (deleted, note).
        The command path and the panel action share it."""
        helper = get_helper(self.owner_id)
        if not helper or not helper.get("token"):
            return False, "هلپر تنظیم نشده"
        res = _bot_api(helper["token"], "setWebhook", {"url": ""})
        if not res or not res.get("ok"):
            log("delete_helper: webhook removal failed (continuing)")
        delete_helper_row(self.owner_id)
        return True, "هلپر حذف شد — پنل دوباره متنی میاد"

    async def delete_helper_command(self, event):
        """Edit 39 — ست هلپر حذف (command 20, second form): remove
        the helper. The webhook is removed FIRST, while the token
        is still known; a failed removal is logged but the row is
        still deleted. With no row, the panel falls back to the
        plain text panel on its own."""
        _deleted, note = await self._delete_helper_core()
        await self._notify(event, note)

    # ----- video to link: تبدیل به لینک (command 21) -----

    async def video_link_command(self, event, target=None, src_path=None,
                                 dest_chat_id=None, panel=False):
        """تبدیل به لینک: reply to a video/file -> a copyable
        download link + size. Edit 54: LIVE feedback in ONE
        status message edited through در حال دانلود % / در حال
        آپلود % / done+link / clean error. Edit 56 — local /dl/
        link ONLY (گوگل درایو removed). Panel path edits the
        panel instead."""
        msg = event.message if event is not None else None
        chat_id = int(dest_chat_id or getattr(event, "chat_id", 0)
                      or 0)
        status = {"inline_id": "", "msg_id": 0, "last": -10,
                  "helper": False}

        async def set_status(text, force=False):
            if panel:
                self.edit_panel(text)
                return
            now = time.time()
            if not force and now - status["last"] < 1.5:
                return
            status["last"] = now
            if status["inline_id"]:
                self._helper_inline_edit(
                    status["inline_id"], text, keyboard=[])
                return
            if status["helper"]:
                return  # uneditable helper msg; finish() replies
            if status["msg_id"] and self.client:
                try:
                    await self.client.edit_message(
                        chat_id, status["msg_id"], text,
                        parse_mode="html")
                except Exception:
                    pass
                return
            import secrets
            reg = "hreg:videolink:" + secrets.token_hex(4)
            sent = await self._helper_inline_send(
                chat_id, text,
                keyboard=[[{"text": "⏳",
                            "callback_data": reg,
                            "style": "primary"}]],
                register=reg)
            if sent is not None:
                status["helper"] = True
                status["msg_id"] = int(sent.get("msg_id") or 0)
                status["inline_id"] = str(
                    sent.get("inline_message_id") or "")
                # Registration-free edits need the inline id;
                # without it, replace-by-delete at the end.
                return
            if self.client and chat_id:
                try:
                    m = await self.client.send_message(
                        chat_id, text, parse_mode="html")
                    self._mark_own(m)
                    status["msg_id"] = int(
                        getattr(m, "id", 0) or 0)
                except Exception:
                    pass

        async def finish(text):
            if panel:
                return
            if status["inline_id"]:
                await set_status(text, force=True)
            elif status["helper"]:
                # Helper status message we cannot edit (registration
                # never arrived): delete it and reply the final
                # text so the link is always visible.
                if status["msg_id"] and self.client:
                    try:
                        await self.client.delete_messages(
                            chat_id, [status["msg_id"]],
                            revoke=True)
                    except Exception:
                        pass
                await self._reply(event, text)
            elif status["msg_id"]:
                await set_status(text, force=True)
            else:
                await self._reply(event, text)

        if target is None:
            reply_to = getattr(msg, "reply_to", None) \
                if msg is not None else None
            reply_to_msg_id = getattr(
                reply_to, "reply_to_msg_id", None)
            if not reply_to_msg_id:
                return False, ""
            try:
                target = await self.client.get_messages(
                    event.chat_id, ids=reply_to_msg_id)
            except Exception:
                target = None
            if target is None:
                err = "<b>❌ پیام ریپلای‌شده پیدا نشد</b>."
                await finish(err)
                return False, err
        kind = self._media_kind(target)
        if kind not in ("video", "ttl_video", "video_note",
                        "document"):
            err = ("<b>❌ روی یه ویدیو یا فایل ریپلای کن</b> — "
                   "تبدیل به لینک روی ویدیو و فایل کار می‌کنه.")
            await finish(err)
            return False, err
        size = 0
        try:
            size = int(getattr(getattr(target, "file", None),
                               "size", 0) or 0)
        except Exception:
            pass
        if not self.is_owner and size > VIDEO_LINK_MAX_BYTES:
            err = "حجم ویدیو بیشتر از ۵۰۰ مگابایته"
            await finish(err)
            return False, err
        domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "") or ""
        if not domain:
            log("video_link: no RAILWAY_PUBLIC_DOMAIN")
            err = ("<b>❌ لینک ساخته نشد</b> — دامین عمومی تنظیم "
                   "نشده.")
            await finish(err)
            return False, err
        raw_name = ""
        try:
            raw_name = getattr(getattr(target, "file", None),
                               "name", "") or ""
        except Exception:
            pass
        if kind == "document" and raw_name:
            filename = sanitize_dl_filename(raw_name)
        else:
            filename = sanitize_dl_filename(
                raw_name or "video_%d.mp4"
                % int(getattr(target, "id", 0)),
                default_ext="mp4")
        dl_dir = dl_dir_for()
        try:
            os.makedirs(dl_dir, exist_ok=True)
        except OSError as e:
            log("video_link: could not create dl/:", e)
            err = ("<b>❌ لینک ساخته نشد</b> — پوشه دانلود در "
                   "دسترس نیست.")
            await finish(err)
            return False, err
        path = unique_dl_path(dl_dir, filename)
        required = 0 if src_path is not None else (
            size or VIDEO_LINK_MAX_BYTES)
        if not ensure_storage_space(required):
            err = ("<b>❌ دانلود نشد</b> — فضای ذخیره‌سازی پره و "
                   "با پاکسازی هم جا باز نشد. چند دقیقه دیگه "
                   "دوباره تلاش کن.")
            await finish(err)
            return False, err
        await set_status("⏳ در حال آماده‌سازی…", force=True)
        try:
            if src_path is None:
                loop = asyncio.get_event_loop()
                last_pct = [-1]

                def _progress(current, total):
                    if not total:
                        return
                    pct = int(current * 100 / total)
                    if pct >= last_pct[0] + 10:
                        last_pct[0] = pct
                        asyncio.run_coroutine_threadsafe(
                            set_status(
                                "⏳ در حال دانلود… %d%%\n%s"
                                % (pct, video_link_bar(pct))),
                            loop)
                try:
                    got = await target.download_media(
                        file=path, progress_callback=_progress)
                except TypeError:
                    got = await target.download_media(file=path)
                if not got or not os.path.exists(path) \
                        or os.path.getsize(path) == 0:
                    raise RuntimeError("download failed")
            else:
                shutil.move(src_path, path)
                if not os.path.exists(path) \
                        or os.path.getsize(path) == 0:
                    raise RuntimeError("download failed")
        except Exception as e:
            log("video_link download failed:", e)
            if isinstance(e, OSError) and e.errno == 28:
                cleanup_storage()
                err = ("<b>❌ دانلود نشد</b> — فضای ذخیره‌سازی "
                       "پره. پاکسازی انجام شد، دوباره تلاش کن.")
            else:
                err = ("<b>❌ دانلود نشد</b> — دانلود فایل کامل "
                       "نشد، دوباره تلاش کن.")
            await finish(err)
            try:
                os.remove(path)
            except OSError:
                pass
            return False, err
        size_text = format_file_size(os.path.getsize(path))
        await set_status("⏳ در حال آپلود… 100%", force=True)
        url = domain.rstrip("/") + "/dl/" + urllib.parse.quote(
            os.path.basename(path))
        record_dl_file(os.path.basename(path), self.owner_id)
        record_video_link_usage(os.path.getsize(path))
        outcome = "<code>%s</code>\nحجم: %s" % (
            html.escape(url), size_text)
        await finish(outcome)
        return True, outcome


    # ----- spam: normal (5 msgs, 2s rest) or fast (no rest), max 1000 -----
    async def spam_messages(self, n, body, fast, event, quiet=False, reply_to=None):
        """Send `body` n times to the command's chat. Normal: rest
        2s after every 5 messages. Fast: no rest. Unless quiet, bold
        started and completion replies; FloodWait stops it with a
        clear report. When the command replied to someone (reply_to),
        every spam message replies to that person's message too."""
        chat_id = getattr(event, "chat_id", None) or "me"
        rest = 0.0 if fast else float(os.environ.get("SELFBOT_SPAM_REST", str(SPAM_REST_SECONDS)))
        batch = 1 if fast else SPAM_BATCH
        if not quiet:
            await self._reply(
                event,
                "<b>⏳ اسپم شروع شد</b> — %d بار «%s»%s..." % (
                    n, body[:40], " (سرعتی، بدون استراحت)" if fast else ""),
            )
        sent_count = 0
        try:
            for i in range(n):
                if not self_is_on():
                    break  # Edit 48 — turned off mid-spam: stop
                if not fast and not reply_to \
                        and spam_method() == "helper":
                    # Edit 54 — helper mode: normal 5-by-5 text
                    # spam via the helper; fast/reply spam stays
                    # on the account.
                    await self._send_spam_text(chat_id, body)
                elif reply_to:
                    msg = await self.client.send_message(chat_id, body, reply_to=reply_to)
                    self._mark_own(msg)
                else:
                    msg = await self.client.send_message(chat_id, body)
                    self._mark_own(msg)
                sent_count += 1
                if not fast and (i + 1) % batch == 0 and i + 1 < n:
                    await asyncio.sleep(rest)
        except FloodWaitError as e:
            await self._reply(
                event,
                "<b>❌ اسپم نصفه موند</b> — تلگرام محدود کرد (%d ثانیه صبر کن)؛ %d پیام از %d تا فرستاده شد."
                % (e.seconds, sent_count, n),
            )
            return
        except Exception as e:
            log("spam failed:", e)
            await self._reply(
                event,
                "<b>❌ اسپم قطع شد</b> — %s؛ %d پیام از %d تا فرستاده شد."
                % (str(e)[:100], sent_count, n),
            )
            return
        if not quiet:
            await self._reply(event, "<b>✅ اسپم تموم شد</b> — %d پیام فرستاده شد." % sent_count)

    async def _reset_all_and_disconnect(self):
        """حذف کامل اطلاعات: wipe everything, then drop ALL
        runtime state + disconnect, so this process cannot
        rewrite state/session after the wipe (Edit 52 fix)."""
        # Edit 53 — restore original last-seen privacy before
        # the wipe deletes the backup.
        try:
            await self._presence_restore_rules()
        except Exception:
            pass
        reset_all_user_data(self.owner_id)
        log("reset_all done for %d — disconnecting" % self.owner_id)
        self._counter = None
        self._games = {}
        self._cleanup_scan = None
        self._autoclicker_engine = None
        self._lastseen_state = None
        self._presence_chat = 0
        if self._panel_spam_stop is not None:
            self._panel_spam_stop.set()
        self.me = None
        self.handler_registered = False
        self.pending_phone = None
        self.pending_hash = None
        client, self.client = self.client, None
        if client:
            try:
                await client.disconnect()
            except Exception as e:
                log("reset_all disconnect failed:", e)

    async def _check_reset_all_requested(self):
        """PHP حذف کامل اطلاعات leaves reset_all_requested in
        state after its wipe; the live process consumes it here
        (wipe again + disconnect). Checked in the action loop
        and the run loop, before login/connect work."""
        try:
            if get_state("reset_all_requested", ""):
                await self._reset_all_and_disconnect()
                return True
        except Exception as e:
            log("reset_all signal check failed:", e)
        return False

    # ----- Edit 42: the helper panel action queue + panel spam -----
    async def helper_action_loop(self):
        """Poll helper_actions every ~0.5s and execute the pending
        ones for this account. One action's exception never kills
        the loop (or the process)."""
        # Edit 106: rows a dead predecessor claimed mid-run go
        # back to pending ONCE here; the atomic claim below +
        # save progress make the resume exactly-once.
        reset_running_helper_actions106(self.owner_id)
        while True:
            try:
                # Edit 52 fix — حذف کامل اطلاعات signalled from
                # PHP (mini app): disconnect + wipe before any
                # queued action can rewrite state.
                await self._check_reset_all_requested()
                rows = take_pending_helper_actions(self.owner_id)
                # Edit 56 — granted چت ناشناس users' actions are
                # NOT picked up here anymore: anon chat is
                # main-bot side, the self never executes it.
                # Edit 62: actions run CONCURRENTLY — the old
                # sequential await meant one slow action (panel
                # home recompose, cleanup scan, proxy fetch)
                # blocked every queued tap behind it, so the
                # panel felt dead for seconds. Panel swaps keep
                # their order via a dedicated lock; everything
                # else is independent. Rows are claimed by
                # marking them running-in-this-process via the
                # task set + execute's own done/failed marking;
                # a row already in flight is not re-spawned.
                for row in rows:
                    rid = row.get("id")
                    if rid in getattr(self, "_action_row_ids",
                                      set()):
                        continue
                    # Edit 106: atomic claim — a duplicate
                    # process polling the same queue loses here
                    # and never executes the row a second time.
                    if not claim_helper_action106(rid):
                        continue
                    if not hasattr(self, "_action_row_ids"):
                        self._action_row_ids = set()
                    self._action_row_ids.add(rid)
                    task = asyncio.ensure_future(
                        self._run_helper_action(row))
                    self._action_tasks.add(task)
                    task.add_done_callback(
                        self._action_tasks.discard)
            except Exception as e:
                log("helper action poll failed:", e)
            await asyncio.sleep(HELPER_ACTION_POLL_SECONDS)

    async def _run_helper_action(self, row):
        """Edit 62 — one helper action as its own task (see
        helper_action_loop). panel_menu/panel_home/panel_close
        serialize on one lock so swaps can never invert; all
        other actions run in parallel and cannot queue the
        panel behind a slow scan/fetch."""
        action = (row or {}).get("action") or ""
        try:
            # Ordered families: panel swaps, spam start/stop,
            # cleanup, autoclicker decisions must not invert;
            # unrelated actions still run in parallel.
            family = action.split("_")[0]
            if action in ("panel_menu", "panel_home",
                          "panel_close"):
                family = "panel"
            if family in ("panel", "spam", "cleanup",
                          "autoclicker", "delete", "game"):
                lock = self._action_family_locks.get(family)
                if lock is None:
                    lock = asyncio.Lock()
                    self._action_family_locks[family] = lock
                async with lock:
                    await self.execute_helper_action(row)
            else:
                await self.execute_helper_action(row)
        except Exception as e:
            log("helper action %s failed:" % action, e)
            try:
                mark_helper_action(row["id"], "failed")
            except Exception:
                pass
        finally:
            if action in ("mini_anon_delete_password",
                          "mini_anon_delete_account"):
                try:
                    with db() as c:
                        c.execute("UPDATE helper_actions SET payload='{}' WHERE id=?", (row.get("id"),))
                except Exception:
                    pass
            ids = getattr(self, "_action_row_ids", None)
            if ids is not None:
                ids.discard((row or {}).get("id"))

    async def execute_helper_action(self, row):
        """Run one pending helper_actions row, then mark it done
        (or failed). The row's payload is JSON: chat_id, message_id
        plus the action's data."""
        row = row or {}
        row_id = row.get("id")
        if not row_id:
            log("helper action: a row without an id cannot run")
            return
        action = row.get("action") or ""
        try:
            payload = json.loads(row.get("payload") or "{}")
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        try:

            # Edit 57 — global kill-switches for queued panel /
            # mini-app actions (cancel/stop always allowed).
            _afeat = {
                "spam_start": "spam", "ping": "ping",
                "install": "install", "specs": "specs",
                "fun": "fun", "delete_start": "delete",
                "shorts_download": "downloader",
                "presence_apply": "misc", "currency": "currency",
                "proxy": "proxy", "cleanup_scan": "cleanup",
                "cleanup_run": "cleanup",
                "delete_account": "delete_account",
                "game_dice": "games", "game_ttt": "games",
                "autoclicker_decide": "autoclicker",
                "autoclicker_choice": "autoclicker",
                "counter": "counter",
            }.get(action)
            if action.startswith("mini_"):
                _afeat = {
                    "currency": "currency", "proxy": "proxy",
                    "cleanup_scan": "cleanup",
                    "cleanup_run": "cleanup",
                    "counter": "counter", "lastseen": "lastseen",
                    "word_filter": "group_guards",
                    "game_ttt": "games", "game_dice": "games",
                    "ping": "ping", "specs": "specs", "id": "id",
                    "install": "install", "enemy_list": "enemy",
                    "manager_list": "manager", "update": "update",
                    "group_commands": "group",
                    "pv_clear_muted": "pv",
                    "pv_clear_banned": "pv", "spam": "spam",
                    "delete": "delete", "download": "download",
                    "fun": "fun", "autoclicker": "autoclicker",
                    "panel_color": "panel_color",
                    "spam_method": "spam_method",
                }.get(action[5:], _afeat)
            if _afeat and not global_feature_enabled(_afeat):
                log("helper action %s ignored: feature %s "
                    "globally disabled" % (action, _afeat))
                mark_helper_action(row_id, "done")
                return
            if action == "self_status":
                # Edit 48 — وضعیت سلف flipped in the panel: stop a
                # running panel spam when turning off, and apply
                # the profile clocks at once (restore base name/bio
                # when off, resume the time when back on).
                if not self_is_on() and self._panel_spam_stop is not None:
                    self._panel_spam_stop.set()
                await self.profile_clock_tick()
            elif action == "clock_apply":
                # Edit 50 — a ساعت/فونت toggle flipped in the panel:
                # apply the profile name/bio THIS SECOND, not at
                # the next minute tick (the typed commands already
                # tick immediately; the panel path only wrote state
                # and waited). Refresh first so a rename made while
                # the clock was off becomes the base, never reverted.
                await self._refresh_me()
                await self.profile_clock_tick()
            elif action == "reset_all":
                # Edit 52 — حذف کامل اطلاعات confirmed in the
                # panel. BEFORE the off-gate: a reset must run
                # even while وضعیت سلف is off.
                await self._reset_all_and_disconnect()
            elif not self_is_on() and action not in (
                    "panel_menu", "panel_home", "panel_close",
                    "spam_stop", "panel_overflow", "delete_stop",
                    "autoclicker_cancel", "cleanup_cancel",
                    "counter", "delete_account",
                    "mini_anon_dialogs", "mini_anon_self_history",
                    "mini_anon_self_send", "mini_anon_save",
                    "mini_anon_contacts", "mini_anon_delete",
                    "mini_anon_delete_password",
                    "mini_anon_delete_account",
                    "mini_anon_profile", "mini_anon_chat_profile",
                    "mini_anon_join_decide"):
                log("helper action %s ignored: self is off" % action)
            elif action == "spam_start":
                await self._exec_action_spam_start(payload, row)
            elif action == "spam_stop":
                await self._exec_action_spam_stop(payload)
            elif action == "ping":
                await self._exec_action_ping(payload)
            elif action == "install":
                await self._exec_action_install(payload)
            elif action == "specs":
                await self._exec_action_specs(payload)
            elif action == "helper_delete":
                await self._exec_action_helper_delete(payload)
            elif action == "panel_menu":
                await self._exec_action_panel_menu(payload)
            elif action == "panel_home":
                await self._exec_action_panel_home(payload)
            elif action == "panel_close":
                await self._exec_action_panel_close(payload)
            elif action == "fun":
                # Edit 49 — سرگرمی panel button: the self sends the
                # animated emoji into the panel chat.
                chat_id = int(payload.get("chat_id") or 0)
                if chat_id:
                    await self.send_fun_emoji(
                        chat_id, str(payload.get("emoji") or ""))
            elif action == "delete_start":
                # Edit 50 — شروع حذف from the panel: delete own
                # messages in the panel chat with a live progress
                # bar edited into the panel (throttled).
                await self._exec_action_delete_start(payload)
            elif action == "shorts_download":
                # Edit 50 — a Shorts quality tap (helper picker).
                await self._exec_action_shorts_download(payload)
            elif action == "presence_apply":
                # Edit 52 — متفرقه presence toggle flipped in the
                # panel/mini app: push it to Telegram now.
                await self._apply_presence()
            elif action == "currency":
                # Edit 52 — نرخ ارز panel tap: answer in panel chat.
                chat_id = int(payload.get("chat_id") or 0)
                text = await asyncio.to_thread(fetch_currency_text)
                self.edit_panel(text, keyboard=panel_back_keyboard())
                set_panel_state(self.owner_id, page="misc",
                                awaiting="")
            elif action == "proxy":
                # Edit 52 — پروکسی panel tap.
                await self._exec_action_proxy(payload)
            elif action == "cleanup_scan":
                await self.cleanup_scan(payload)
            elif action == "cleanup_run":
                await self.cleanup_run(payload)
            elif action == "storage_wipe":
                # Edit 54 — پاکسازی فضای ذخیره confirmed: edit the
                # مشخصات message that was tapped (payload inline
                # id), NOT the recorded panel — that stale edit
                # was «پنل آپدیت نشد».
                files, freed = wipe_user_storage(self.owner_id)
                text = ("<b>✅ فضای ذخیره پاکسازی شد</b>\n"
                        "%d فایل (%s) حذف شد."
                        % (files, format_file_size(freed)))
                inline_id = str(payload.get("inline_message_id")
                                or "")
                if not (inline_id and self._helper_inline_edit(
                        inline_id, text,
                        keyboard=panel_back_keyboard())):
                    self.edit_panel(
                        text, keyboard=panel_back_keyboard())
            elif action == "delete_account":
                text = await self._delete_account_core(
                    bool(payload.get("confirmed")))
                inline_id = str(payload.get("inline_message_id")
                                or "")
                if not (inline_id and self._helper_inline_edit(
                        inline_id, "<b>%s</b>"
                        % html.escape(text), keyboard=[])):
                    self.edit_panel(
                        "<b>%s</b>" % html.escape(text),
                        keyboard=panel_back_keyboard())
            elif action == "lastseen_dest_choice":
                # Destination already saved by the helper; the
                # watch itself was started when the person was
                # chosen (panel reply / typed flow).
                pass
            elif action == "game_dice":
                # Edit 52 — بازی rounds chosen in the panel.
                await self.game_start_dice(
                    int(payload.get("chat_id") or 0),
                    str(payload.get("game") or ""),
                    int(payload.get("rounds") or 1),
                    int(payload.get("message_id") or 0),
                    str(payload.get("inline_message_id") or ""))
            elif action == "game_ttt":
                # Edit 52 — دوز panel tap: board in the panel chat.
                await self._exec_action_game_ttt(payload)
            elif action == "autoclicker_decide":
                await self.autoclicker_decide(
                    bool(payload.get("continue")))
            elif action == "counter":
                # Edit 52 — شمارش پیام panel toggle in panel chat.
                await self._exec_action_counter(payload)
            elif action == "panel_overflow":
                # Edit 53 — helper panel overflow chunks, summoned
                # inline into the panel chat (never bot PV).
                chat_id = int(payload.get("chat_id") or 0)
                text = str(payload.get("text") or "")
                if chat_id and text:
                    sent = await self._helper_inline_send(
                        chat_id, text)
                    if sent is None and self.client:
                        msg = await self.client.send_message(
                            chat_id, text, parse_mode="html")
                        self._mark_own(msg)
            elif action == "shorts_cancel":
                chat_id = int(payload.get("chat_id") or 0)
                msg_id = int(payload.get("message_id") or 0)
                if chat_id and msg_id and self.client:
                    try:
                        await self.client.delete_messages(
                            chat_id, [msg_id])
                        self._note_self_deleted(chat_id, msg_id)
                    except Exception as e:
                        log("shorts cancel delete failed:", e)
            elif action == "delete_stop":
                self._delete_cancelled = True
            elif action == "autoclicker_cancel":
                # Edit 61: a stale لغو from a duplicate/previous
                # checklist must not cancel the CURRENT run
                # (it ate the leave-ask: «📌 چنل‌ها موندن»).
                _eng = self._autoclicker_engine
                if _eng is not None and str(
                        payload.get("run_id") or "") in (
                        "", _eng.run_id):
                    _eng.cancel()
                elif _eng is not None:
                    log("autoclicker: stale cancel ignored "
                        "(run %s != %s)"
                        % (payload.get("run_id"), _eng.run_id))
            elif action == "autoclicker_choice":
                _eng = self._autoclicker_engine
                if _eng is not None and str(
                        payload.get("run_id") or "") in (
                        "", _eng.run_id):
                    _eng.choose(
                        str(payload.get("choice") or ""))
            elif action == "cleanup_cancel":
                self._cleanup_cancelled = True
            elif action.startswith("mini_"):
                # Edit 52 — mini-app کنترل تنظیمات action buttons:
                # run + write panel_result_<name> for the poll.
                await self._exec_mini_action(action[5:], payload)
            else:
                log("helper action: unknown action:", action)
        except Exception as e:
            log("helper action %s failed:" % action, e)
            mark_helper_action(row_id, "failed")
            return
        mark_helper_action(row_id, "done")

    async def _fetch_working_proxies(self, on_progress=None):
        """36 working proxies via proxy52.collect_working_proxies
        (Edit 54): deep scan of @iMTProto + @mtpproxyirani,
        proxies extracted from text, entities AND inline button
        URLs (the old scan missed button URLs and stopped at
        fixed depths). on_progress(info) fires as candidates are
        checked so the wait message can show live counts."""
        import proxy52

        async def fetch_page(channel, offset_id, limit):
            return await self.client.get_messages(
                channel, limit=limit, offset_id=offset_id)

        return await proxy52.collect_working_proxies(
            fetch_page, on_progress=on_progress)

    async def _exec_action_proxy(self, payload):
        """پروکسی panel tap: checking note, then the linked list
        edits into the panel."""
        import proxy52
        self.edit_panel("⏳ در حال پیدا کردن پروکسی‌های سالم...")

        def _progress(info):
            self.edit_panel(
                "⏳ در حال پیدا کردن پروکسی‌های سالم... "
                "(%d سالم از %d بررسی‌شده)"
                % (int(info.get("working") or 0),
                   int(info.get("checked") or 0)))

        working = await self._fetch_working_proxies(
            on_progress=_progress)
        self.edit_panel(proxy52.render_proxy_message(working),
                        keyboard=panel_back_keyboard())
        set_panel_state(self.owner_id, page="proxy", awaiting="")

    async def _exec_action_game_ttt(self, payload):
        chat_id = int(payload.get("chat_id") or 0)
        if not chat_id:
            return

        class _Evt:
            pass
        evt = _Evt()
        evt.chat_id = chat_id

        class _Msg:
            async def delete(self):
                pass
        evt.message = _Msg()
        await self.game_start_ttt(evt)

    async def _counter_set(self, on, chat_id):
        """شمارش پیام on/off core (typed + panel + mini app).
        State is PERSISTED (chat/count/message/inline id) so a
        restart resumes the SAME counter. Edit 53 — the counter
        message is helper INLINE in this chat with a «توقف
        شمارش» button (registration click gives the helper the
        inline_message_id for edits; a later real tap stops the
        counter). Returns the final total when turning off."""
        if not on:
            counter = self._counter or counter_state_load() or {}
            total = int(counter.get("count") or 0)
            self._counter = None
            counter_state_save(None)
            return total
        import secrets

        self._counter = {"chat_id": int(chat_id), "count": 0,
                         "msg_id": 0, "via_helper": False,
                         "inline_message_id": "",
                         "started_at": int(time.time())}
        counter_state_save(self._counter)
        text = "<b>🔢 شمارش پیام: 0</b>"
        reg = "hreg:counter:" + secrets.token_hex(4)
        self._counter["reg"] = reg
        sent = await self._helper_inline_send(
            int(chat_id), text,
            keyboard=[[{"text": "توقف شمارش",
                        "callback_data": reg, "style": "danger"}]],
            register=reg)
        if sent is not None:
            self._counter["msg_id"] = int(sent.get("msg_id") or 0)
            self._counter["via_helper"] = True
            self._counter["inline_message_id"] = str(
                sent.get("inline_message_id") or "")
        elif self.client:
            try:
                msg = await self.client.send_message(
                    int(chat_id), text, parse_mode="html")
                self._mark_own(msg)
                self._counter["msg_id"] = int(
                    getattr(msg, "id", 0) or 0)
            except Exception as e:
                log("counter start failed:", e)
        if not (self._counter.get("msg_id")
                or self._counter.get("inline_message_id")):
            # Edit 105: the counter message never landed — do
            # NOT persist an armed counter that would surprise-
            # send on some later chat message. Report failure.
            self._counter = None
            counter_state_save(None)
            return -1
        counter_state_save(self._counter)
        return 0

    async def _exec_action_counter(self, payload):
        chat_id = int(payload.get("chat_id") or 0) \
            or self._panel_chat_id(payload)
        on = bool(payload.get("on"))
        total = await self._counter_set(on, chat_id)
        if on and total < 0:
            self.edit_panel(
                "<b>🔢 شمارش پیام روشن نشد</b> — پیام شمارش "
                "فرستاده نشد، دوباره تلاش کن.",
                keyboard=panel_back_keyboard())
        elif on:
            self.edit_panel(
                "<b>🔢 شمارش پیام روشن شد</b> — از پیام بعدی شمرده می‌شه.",
                keyboard=panel_back_keyboard())
        else:
            self.edit_panel(
                "<b>🔢 شمارش پیام خاموش شد</b> — جمعاً %d پیام" % total,
                keyboard=panel_back_keyboard())

    # Edit 50 — سرگرمی cheat caps: Telegram rolls the value
    # server-side, so the only way to land the best result is
    # send -> check -> delete -> retry. 🎲/🎯/🎳 best is 6 (1/6 per
    # try), ⚽ best is 5 (1/5); 40 attempts leave a ~0.07% / 0.01%
    # chance of never hitting it. The small delay keeps the retry
    # loop from hammering (and the flicker brief).
    FUN_CHEAT_MAX_ATTEMPTS = 40
    FUN_CHEAT_DELAY = 0.35

    @staticmethod
    def _fun_value(msg):
        """The rolled value of a sent dice-emoji message, or None
        when it cannot be read (no media / no value attribute)."""
        media = getattr(msg, "media", None)
        value = getattr(media, "value", None)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _affected_pts(result):
        """Total pts_count of a delete result, or None when the
        result carries no count (fakes / unknown shapes). Edit 56
        — THE silent no-op: Telegram answers a delete that
        removed nothing with AffectedMessages(pts_count=0) and
        NO exception. Every earlier fix treated 'no exception'
        as 'deleted', so a wrong-peer/wrong-method delete looked
        successful while the losing dice stayed in the chat."""
        if result is None or isinstance(result, bool):
            return None
        items = result if isinstance(result, (list, tuple)) \
            else [result]
        total = 0
        seen = False
        for item in items:
            pts = getattr(item, "pts_count", None)
            if pts is None:
                continue
            try:
                total += int(pts)
                seen = True
            except (TypeError, ValueError):
                continue
        return total if seen else None

    def _fun_input_channel(self, entity, msg, chat_id):
        """InputChannel for a supergroup/channel delete, from
        whatever carries id+access_hash: the resolved entity,
        the sent message's input_chat, or its peer. None when
        no access_hash is known (uncached peer)."""
        for cand in (entity, getattr(msg, "input_chat", None),
                     getattr(msg, "_input_chat", None),
                     getattr(msg, "chat", None)):
            if cand is None:
                continue
            if type(cand).__name__ == "InputChannel":
                return cand
            cid = getattr(cand, "channel_id", None) or getattr(
                cand, "id", None)
            ah = getattr(cand, "access_hash", None)
            if cid and ah is not None:
                try:
                    return InputChannel(int(cid), int(ah))
                except Exception:
                    continue
        return None

    async def _fun_verify_gone(self, entity, chat_id, mid):
        """True = message confirmed gone, False = still there,
        None = cannot tell (every fetch failed).

        Edit 57 — fresh eyes on «تاس توی پیوی پاک نمیشه»: Edit 56
        trusted pts_count>0 as proof and only refetched when
        pts was 0, so a delete Telegram ACKed in pts but did
        not apply to the PV (or applied to a different id
        space) counted as success and the loser stayed, with
        the log claiming ok.  Verification is now authoritative
        and peer-independent first: raw messages.GetMessages
        (the same id space messages.DeleteMessages uses for
        PV/basic groups), then get_messages on the resolved
        entity and on the raw chat id.  MessageEmpty / None
        entries are gone; a fetched message is alive whatever
        pts said."""
        def _peer_marked(g):
            peer = getattr(g, "peer_id", None)
            if peer is None:
                return None
            for attr, sign in (("user_id", 1), ("chat_id", -1)):
                v = getattr(peer, attr, None)
                if v:
                    return sign * int(v)
            v = getattr(peer, "channel_id", None)
            if v:
                return -1000000000000 - int(v)
            return None

        def _alive(got):
            if got is None:
                return False
            items = got if isinstance(got, (list, tuple)) \
                else [got]
            wrapped = getattr(got, "messages", None)
            if wrapped is not None:
                items = list(wrapped)
            for g in items:
                if g is None or type(g).__name__ == "MessageEmpty":
                    continue
                # Edit 61: a fetched message from a DIFFERENT
                # chat (global-id collision in PV space) is not
                # proof our dice survived.
                marked = _peer_marked(g)
                if marked is not None and chat_id \
                        and marked != int(chat_id):
                    continue
                return True
            return False

        is_channel = int(chat_id or 0) <= -1000000000000
        if not is_channel:
            try:
                got = await self.client(
                    MessageGetMessagesRequest([int(mid)]))
                return not _alive(got)
            except Exception as e:
                log("fun cheat verify raw GetMessages failed:", e)
        for target in (entity, chat_id):
            if target is None:
                continue
            try:
                got = await self.client.get_messages(
                    target, ids=[mid])
            except Exception:
                continue
            return not _alive(got)
        return None

    async def _fun_delete_one(self, msg, entity, chat_id):
        """Delete ONE losing roll, verified. Strategies, in
        order, each checked by pts_count AND/OR a refetch —
        a strategy only counts when deletion is CONFIRMED
        (pts>0, or the message no longer fetches). Returns
        True/False; every step is logged (diagnostics: chat
        kind, msg id, strategy, pts, verify)."""
        mid = int(getattr(msg, "id", 0) or 0)
        if not mid:
            return False
        is_channel = int(chat_id or 0) <= -1000000000000
        kind = "channel" if is_channel else (
            "pv" if int(chat_id or 0) > 0 else "group")

        async def _confirmed(result, label):
            # Edit 57 — pts_count is NOT proof on its own (see
            # _fun_verify_gone): refetch decides.  pts>0 only
            # counts when verification itself cannot tell, and
            # is then logged as unverified so the final sweep
            # re-checks it.
            pts = self._affected_pts(result)
            gone = await self._fun_verify_gone(entity, chat_id, mid)
            if gone:
                log("fun cheat delete ok: chat=%s kind=%s id=%d "
                    "via=%s pts=%s verified-gone"
                    % (chat_id, kind, mid, label, pts))
                return True
            if gone is False:
                log("fun cheat delete REFUSED/no-op: chat=%s "
                    "kind=%s id=%d via=%s pts=%s still-there=True"
                    % (chat_id, kind, mid, label, pts))
                return False
            if pts:
                log("fun cheat delete pts-ok but UNVERIFIED: "
                    "chat=%s kind=%s id=%d via=%s pts=%d"
                    % (chat_id, kind, mid, label, pts))
                return True
            log("fun cheat delete NOT confirmed: chat=%s kind=%s "
                "id=%d via=%s pts=%s still-there=unknown"
                % (chat_id, kind, mid, label, pts))
            return False

        # 1) Raw TL request for the chat kind — no peer
        #    resolution ambiguity at all. PV/basic group:
        #    messages.DeleteMessages(ids, revoke) is global-id
        #    based; supergroup/channel MUST use
        #    channels.DeleteMessages(input_channel, ids) — the
        #    messages.* form silently pts_count=0 there, which
        #    is exactly what msg.delete() degenerates to when
        #    input_chat is uncached (get_input_chat -> None ->
        #    delete_messages(None, ...) -> messages.*).
        try:
            if is_channel:
                input_channel = self._fun_input_channel(
                    entity, msg, chat_id)
                if input_channel is None:
                    # Resolve through the server (dialogs/cache).
                    try:
                        resolved = await self.client.get_entity(
                            int(chat_id))
                        input_channel = self._fun_input_channel(
                            resolved, msg, chat_id)
                        if input_channel is not None:
                            entity = resolved
                    except Exception as e:
                        log("fun cheat: channel resolve failed:", e)
                if input_channel is not None:
                    result = await self.client(
                        ChannelDeleteMessagesRequest(
                            input_channel, [mid]))
                    if await _confirmed(result, "channels.DeleteMessages"):
                        self._note_self_deleted(chat_id, mid)
                        return True
                else:
                    log("fun cheat: no input channel for %s "
                        "(uncached supergroup)" % chat_id)
            else:
                result = await self.client(
                    MessageDeleteMessagesRequest([mid], True))
                if await _confirmed(result, "messages.DeleteMessages"):
                    self._note_self_deleted(chat_id, mid)
                    return True
        except Exception as e:
            log("fun cheat raw delete failed:", e)
        # 2) delete_messages on the resolved entity.
        try:
            result = await self.client.delete_messages(
                entity, [mid], revoke=True)
            if await _confirmed(result, "delete_messages(entity)"):
                self._note_self_deleted(chat_id, mid)
                return True
        except Exception as e:
            log("fun cheat delete_messages failed:", e)
        # 3) The message object itself (peer travels with it).
        try:
            result = await msg.delete(revoke=True)
            if await _confirmed(result, "msg.delete"):
                self._note_self_deleted(chat_id, mid)
                return True
        except Exception as e:
            log("fun cheat msg.delete failed:", e)
        # 4) delete_messages on the raw chat id.
        try:
            result = await self.client.delete_messages(
                int(chat_id), [mid], revoke=True)
            if await _confirmed(result, "delete_messages(chat_id)"):
                self._note_self_deleted(chat_id, mid)
                return True
        except Exception as e:
            log("fun cheat chat_id delete failed:", e)
        return False

    async def send_fun_emoji(self, chat_id, emoji,
                             entity_hint=None):
        """سرگرمی cheat: re-roll a dice emoji until the BEST
        value lands; ONLY the best message remains.

        Edit 56 root-cause rewrite (losers STILL stayed after
        the Edit 55 msg.delete fix): deletion success was
        assumed from 'no exception', but Telegram reports a
        no-op delete as AffectedMessages(pts_count=0) — and
        msg.delete() itself degenerates to the wrong TL method
        (messages.DeleteMessages) for supergroups when the
        peer is uncached, while delete_messages(raw -100 id)
        raises on an uncached access_hash. Saved Messages
        always worked, PV/group silently did not. Now: every
        attempt is tracked (message object + id + peer + value)
        at send time, each loser is deleted via kind-correct
        raw TL first, success requires pts_count>0 or a
        verified-gone refetch, failures sweep with retries and
        re-resolution, and a per-chat lock stops two cheat
        loops (typed + panel tap) interleaving. Diagnostics
        log every attempt/delete outcome.  Edit 57: pts_count
        alone is no longer proof — every delete is verified by
        refetch (raw messages.GetMessages first in PV), the
        final sweep batch-deletes then verifies EVERY loser
        gone, and a refusal is reported honestly (log +
        _fun_last_report + private helper/Saved notice) instead
        of claimed as success.  The self sends the dice, never
        the helper, so own-outgoing PV revoke is legitimate;
        sender/out/chat of each roll are logged to prove it."""
        if emoji not in FUN_EMOJIS or not self.client:
            return None
        locks = getattr(self, "_fun_locks", None)
        if locks is None:
            locks = self._fun_locks = {}
        lock = locks.get(int(chat_id or 0))
        if lock is None:
            lock = locks[int(chat_id or 0)] = asyncio.Lock()
        async with lock:
            return await self._send_fun_emoji_locked(
                chat_id, emoji, entity_hint)

    async def _send_fun_emoji_locked(self, chat_id, emoji,
                                     entity_hint=None):
        best = FUN_BEST.get(emoji)
        entity = entity_hint or await self._resolve_chat_entity(
            chat_id)
        if isinstance(entity, int) and int(chat_id or 0) < 0:
            # Supergroup/channel: a raw -100 id only sends when
            # the access_hash is cached; resolving first gives
            # the delete path its InputChannel too.
            try:
                entity = await self.client.get_entity(int(chat_id))
            except Exception as e:
                log("fun cheat: entity resolve failed, raw id:", e)
        if int(chat_id or 0) > 0 and int(chat_id or 0) \
                != self.owner_id:
            # Edit 57 — PV opponent: make sure the entity really
            # is that user WITH an access_hash.  A bare int id /
            # hash-less InputPeerUser can send (cached peer) yet
            # make get_messages/delete_messages resolve a
            # different or empty peer, so verification lied.
            # The SELF sends the dice (never the helper bot), so
            # own-outgoing revoke delete in PV is legitimate;
            # if Telegram still refuses, the diagnostic below
            # says so honestly instead of claiming success.
            ah = getattr(entity, "access_hash", None)
            if isinstance(entity, int) or ah in (None, 0):
                try:
                    resolved = await self.client.get_entity(
                        int(chat_id))
                    if resolved is not None:
                        entity = resolved
                except Exception as e:
                    log("fun cheat: PV entity resolve failed:", e)
        kind = ("channel" if int(chat_id or 0)
                <= -1000000000000 else
                "pv" if int(chat_id or 0) > 0
                and int(chat_id or 0) != self.owner_id
                else "saved" if int(chat_id or 0)
                == self.owner_id else "group")
        attempts = []   # every roll: {msg,id,value,deleted,...}
        last = None

        def losers(keep_id):
            return [a for a in attempts
                    if a["value"] is not None
                    and best is not None
                    and a["value"] < best
                    and a["id"] != keep_id]

        async def sweep(keep_id, final=False):
            pending = [a for a in losers(keep_id)
                       if not a["deleted"]]
            rounds = 4 if final else 2
            for round_no in range(rounds):
                if not pending:
                    return
                if final and round_no == 0 and len(pending) > 1:
                    # Batch revoke first (one request, all
                    # loser ids), verified per id; per-one
                    # strategies mop up whatever survives.
                    ids = [a["id"] for a in pending]
                    try:
                        if kind == "channel":
                            input_channel = \
                                self._fun_input_channel(
                                    entity, pending[0]["msg"],
                                    chat_id)
                            if input_channel is not None:
                                await self.client(
                                    ChannelDeleteMessagesRequest(
                                        input_channel, ids))
                        else:
                            await self.client(
                                MessageDeleteMessagesRequest(
                                    ids, True))
                    except Exception as e:
                        log("fun cheat batch delete failed:", e)
                    still = []
                    for a in pending:
                        if await self._fun_verify_gone(
                                entity, chat_id, a["id"]):
                            a["deleted"] = True
                            self._note_self_deleted(
                                chat_id, a["id"])
                        else:
                            still.append(a)
                    pending = still
                    if not pending:
                        return
                still = []
                for a in pending:
                    if await self._fun_delete_one(
                            a["msg"], entity, chat_id):
                        a["deleted"] = True
                    else:
                        still.append(a)
                pending = still
                if pending and round_no + 1 < rounds:
                    await asyncio.sleep(0.8 * (round_no + 1))
            if pending:
                log("fun cheat: %d losing rolls could NOT be "
                    "deleted in chat %s (ids %s) — only-best "
                    "invariant broken, see delete logs above"
                    % (len(pending), chat_id,
                       [a["id"] for a in pending]))

        async def finish(kept, reason):
            """Final sweep + self-diagnostic (Edit 57): verify
            EVERY loser is gone via get_messages, log/report
            honestly if Telegram refused.  Report dict lands on
            self._fun_last_report for tests/diagnostics."""
            keep_id = int(getattr(kept, "id", 0) or 0)
            await sweep(keep_id, final=True)
            verified, alive, unknown = [], [], []
            for a in losers(keep_id):
                gone = await self._fun_verify_gone(
                    entity, chat_id, a["id"])
                if gone:
                    a["deleted"] = True
                    verified.append(a["id"])
                elif gone is False:
                    alive.append(a["id"])
                else:
                    unknown.append(a["id"])
            report = {
                "chat_id": int(chat_id or 0), "kind": kind,
                "emoji": emoji, "reason": reason,
                "attempts": len(attempts),
                "kept_id": keep_id,
                "kept_value": self._fun_value(kept)
                if kept is not None else None,
                "loser_ids": [a["id"] for a in losers(keep_id)],
                "deleted_verified": verified,
                "still_alive": alive,
                "unverified": unknown,
                "entity_type": type(entity).__name__,
            }
            self._fun_last_report = report
            log("fun cheat report: %s" % report)
            if alive:
                # Edit 61: Telegram refused every immediate
                # delete (pts_count=0, 554 log lines). Retry in
                # the background with real backoff — a dice
                # message may only become deletable once the
                # roll settles — and log the outcome. The
                # honest report below still fires if it fails.
                _losers = [a for a in losers(keep_id)
                           if a["id"] in alive]

                async def _delayed_sweep(_losers=_losers):
                    for _wait in (5, 15, 30, 60):
                        await asyncio.sleep(_wait)
                        _still = []
                        for _a in _losers:
                            if await self._fun_delete_one(
                                    _a["msg"], entity, chat_id):
                                _a["deleted"] = True
                            else:
                                _still.append(_a)
                        _losers = _still
                        log("fun cheat delayed sweep: %d "
                            "losers left in chat %s"
                            % (len(_losers), chat_id))
                        if not _losers:
                            return
                try:
                    asyncio.create_task(_delayed_sweep())
                except Exception:
                    pass
                # Honest private report (helper PV / Saved,
                # never the opponent chat): Telegram refused
                # or no-op'd the revoke delete for these ids.
                try:
                    await self._deliver_text_private(
                        "<b>🎲 تاس: حذف بازنده‌ها نشد</b>\n"
                        "چت %s (%s) — %d تاس بازنده هنوز توی "
                        "چته (آیدی‌ها: %s). تلگرام حذفشون رو "
                        "قبول نکرد؛ لاگ سرور جزئیات هر تلاش رو "
                        "داره." % (
                            chat_id, kind, len(alive),
                            ", ".join(str(i) for i in alive)))
                except Exception as e:
                    log("fun cheat failure report failed:", e)
            return kept

        for attempt in range(1, self.FUN_CHEAT_MAX_ATTEMPTS + 1):
            try:
                msg = await self.client.send_file(
                    entity, InputMediaDice(emoji))
            except FloodWaitError as e:
                log("fun emoji flood-wait:", e.seconds)
                return await finish(last, "flood_wait")
            except Exception as e:
                log("fun emoji send failed:", e)
                return await finish(last, "send_failed")
            self._mark_own(msg)
            last = msg
            value = self._fun_value(msg)
            if value is None:
                # Value unreadable on the send echo: refetch
                # once before deciding (never blind-delete).
                try:
                    got = await self.client.get_messages(
                        entity, ids=[int(msg.id)])
                    items = got if isinstance(
                        got, (list, tuple)) else [got]
                    for item in items:
                        if item is not None:
                            value = self._fun_value(item)
                            if value is not None:
                                break
                except Exception as e:
                    log("fun cheat: value refetch failed:", e)
            record = {"msg": msg, "id": int(
                getattr(msg, "id", 0) or 0),
                "value": value, "deleted": False,
                "out": getattr(msg, "out", None),
                "sender_id": getattr(msg, "sender_id", None),
                "msg_chat_id": getattr(msg, "chat_id", None)}
            attempts.append(record)
            log("fun cheat attempt %d: chat=%s kind=%s id=%d "
                "value=%s best=%s out=%s sender=%s msg_chat=%s "
                "entity=%s" % (
                    attempt, chat_id, kind, record["id"], value,
                    best, record["out"], record["sender_id"],
                    record["msg_chat_id"],
                    type(entity).__name__))
            if record["out"] is False:
                # Not our outgoing message: delete rights and
                # id space differ (helper/other sender).  Say
                # so; the sweep verification will judge.
                log("fun cheat WARNING: dice id=%d is not "
                    "outgoing (sender=%s) — self did not send "
                    "it, revoke delete may be refused"
                    % (record["id"], record["sender_id"]))
            if value is None or best is None:
                log("fun cheat: value unreadable, keeping the "
                    "roll (no blind delete-retry)")
                return await finish(msg, "value_unreadable")
            if value >= best:
                kept = await finish(msg, "best")
                log("fun cheat done: chat=%s attempts=%d "
                    "kept id=%d value=%d losers=%d deleted=%d"
                    % (chat_id, len(attempts), record["id"],
                       value, len(losers(record["id"])),
                       sum(1 for a in attempts if a["deleted"])))
                return kept
            if attempt >= self.FUN_CHEAT_MAX_ATTEMPTS:
                log("fun cheat: %s never rolled %d in %d tries "
                    "(last %d) — keeping last, deleting rest"
                    % (emoji, best, attempt, value))
                return await finish(msg, "max_attempts")
            # Loser: delete NOW (verified); sweep retries later
            # if every strategy failed this round.
            if await self._fun_delete_one(msg, entity, chat_id):
                record["deleted"] = True
            await asyncio.sleep(self.FUN_CHEAT_DELAY)
        return await finish(last, "exhausted")

    # ----- Edit 52: متفرقه (presence / currency / last-seen / counter) -----
    async def presence_command(self, key, on, event):
        """نمایش آنلاین/آفلاین/تایپ/ارسال ویدیو/بازی toggles.
        Edit 53 — exclusivity via the ONE util rule (panel, mini
        app and typed commands identical); آنلاین/آفلاین are real
        last-seen privacy + status (see _apply_presence)."""
        for k, v in presence_exclusivity(key, on).items():
            set_state(k, "1" if v else "0")
        if on and key in ("presence_typing", "presence_video",
                          "presence_game"):
            self._presence_chat = int(
                getattr(event, "chat_id", 0) or 0)
            set_state("presence_chat", str(self._presence_chat))
        applied = await self._apply_presence()
        if applied is False and key in ("presence_online",
                                        "presence_offline") and on:
            await self._notify(
                event, "نشد — استثناهای حریم خصوصی قابل خوندن "
                       "نبودن و برای اینکه پاک نشن، تغییری ندادم")
            return
        labels = {v: k for k, v in PRESENCE_COMMANDS.items()}
        await self._notify(
            event, "%s %s شد" % (labels.get(key, key),
                                  "روشن" if on else "خاموش"))

    def _presence_normalize(self):
        """Heal aged state (Edit 52 could leave آنلاین+آفلاین both
        on): آفلاین wins — hiding is the safer default. Same for
        multiple chat actions: first one wins."""
        if presence_is_on("presence_online") and \
                presence_is_on("presence_offline"):
            set_state("presence_online", "0")
        actions = [k for k in ("presence_typing", "presence_video",
                               "presence_game")
                   if presence_is_on(k)]
        for extra in actions[1:]:
            set_state(extra, "0")

    async def _presence_current(self):
        """(base_kind, exceptions, unresolved) from getPrivacy."""
        res = await self.client(GetPrivacyRequest(
            key=InputPrivacyKeyStatusTimestamp()))
        return classify_privacy_rules(
            getattr(res, "rules", None) or [],
            getattr(res, "users", None) or [],
            getattr(res, "chats", None) or [])

    def _presence_stored_exceptions(self):
        try:
            data = json.loads(
                get_state("presence_exceptions", "") or "[]")
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _presence_heal_exceptions(self):
        """Edit 54 HEAL: an Edit 53 presence_privacy_backup holds
        Ali's ORIGINAL rules (incl. the allow-list آفلاین wiped).
        Convert it to (base_kind, exceptions) once so the first
        Edit 54 apply merges those exceptions back."""
        raw = get_state("presence_privacy_backup", "")
        if not raw:
            return "", []
        try:
            saved = json.loads(raw or "[]")
        except Exception:
            return "", []
        base = ""
        exceptions = []
        kind_map = {
            "PrivacyValueAllowUsers": "allow_users",
            "PrivacyValueDisallowUsers": "disallow_users",
            "PrivacyValueAllowChatParticipants": "allow_chats",
            "PrivacyValueDisallowChatParticipants":
                "disallow_chats",
        }
        for entry in saved if isinstance(saved, list) else []:
            kind = (entry or {}).get("kind") or ""
            if kind in _PRESENCE_BASE_KINDS and not base:
                base = _PRESENCE_BASE_KINDS[kind]
            elif kind in kind_map:
                exceptions.append({
                    "kind": kind_map[kind],
                    "users": entry.get("users") or [],
                    "chats": entry.get("chats") or [],
                })
        return base, exceptions

    async def _presence_backup_rules(self):
        """Snapshot the ORIGINAL base rule only (exceptions are
        preserved live on every apply). Returns False when an
        exception cannot be resolved — the toggle then aborts
        rather than dropping someone's exception."""
        if get_state("presence_original_base", ""):
            return True
        heal_base, heal_exc = self._presence_heal_exceptions()
        try:
            base, exceptions, unresolved = \
                await self._presence_current()
        except Exception as e:
            log("presence privacy read failed:", e)
            return False
        if unresolved and not heal_exc:
            log("presence: unresolved exception access_hash — "
                "aborting toggle to avoid dropping exceptions")
            return False
        merged = merge_presence_exceptions(
            exceptions, heal_exc,
            self._presence_stored_exceptions())
        set_state("presence_original_base",
                  heal_base or base or "allow_contacts")
        set_state("presence_exceptions",
                  json.dumps(merged, ensure_ascii=False))
        return True

    async def _presence_restore_rules(self):
        """Both off / reset: restore the original base merged
        with CURRENT exceptions (changes Ali made meanwhile are
        kept), then clear the snapshot."""
        base = get_state("presence_original_base", "")
        heal_base, heal_exc = self._presence_heal_exceptions()
        if not base and not heal_base \
                and not get_state("presence_privacy_backup", ""):
            set_state("presence_allowed", "")
            self._presence_allowed = set()
            return True
        try:
            _cur_base, cur_exc, unresolved = \
                await self._presence_current()
        except Exception as e:
            log("presence restore read failed:", e)
            return False
        merged = merge_presence_exceptions(
            cur_exc, heal_exc,
            self._presence_stored_exceptions())
        if unresolved and any(
                not int(item[1] or 0)
                for entry in merged
                for item in (entry.get("users") or [])
                + (entry.get("chats") or [])):
            log("presence restore: unresolved exception — "
                "keeping snapshot, not applying")
            return False
        rules = build_presence_rules(
            "restore", base or heal_base or "allow_contacts",
            merged)
        try:
            await self.client(SetPrivacyRequest(
                key=InputPrivacyKeyStatusTimestamp(), rules=rules))
        except Exception as e:
            log("presence privacy restore failed:", e)
            return False
        set_state("presence_original_base", "")
        set_state("presence_exceptions", "")
        set_state("presence_privacy_backup", "")
        set_state("presence_allowed", "")
        self._presence_allowed = set()
        return True

    def _presence_allowed_users(self):
        # Legacy reader (Edit 53 state); Edit 54 never adds
        # messaged people to AllowUsers permanently.
        try:
            raw = json.loads(
                get_state("presence_allowed", "") or "[]")
        except Exception:
            raw = []
        out = []
        for item in raw:
            try:
                out.append((int(item[0]), int(item[1])))
            except Exception:
                continue
        return out

    async def _apply_presence(self):
        """Edit 54 — presence WITHOUT wiping exceptions.
        setPrivacy replaces the whole rule list (that is why
        Edit 53's آفلاین erased Ali's allow-list), so every
        apply reads the current rules, classifies base vs
        exceptions, and rebuilds:
        آنلاین  = [AllowAll] + preserved DISALLOW exceptions,
                  periodic UpdateStatusRequest(offline=False).
        آفلاین  = [DisallowAll] + preserved ALLOW exceptions,
                  ticker stopped, one offline=True. Messaged
                  people are NOT added to AllowUsers: Telegram's
                  native ~30s online leak after messaging /
                  reading / typing is the mechanism. Honest
                  limit: disallowed viewers see hidden last-seen
                  («اخیراً»), never an exact fake offline time.
        Both off = original base + current exceptions merged.
        An unresolvable exception aborts the toggle (returns
        False) instead of dropping it."""
        if not self.client or not self.me:
            return False
        self._presence_normalize()
        online = presence_is_on("presence_online")
        offline = presence_is_on("presence_offline")
        try:
            if online or offline:
                if not await self._presence_backup_rules():
                    # Abort: revert the toggle state so the panel
                    # never claims a mode that was not applied.
                    set_state("presence_online", "0")
                    set_state("presence_offline", "0")
                    return False
                _base, cur_exc, unresolved = \
                    await self._presence_current()
                _hb, heal_exc = self._presence_heal_exceptions()
                merged = merge_presence_exceptions(
                    cur_exc, heal_exc,
                    self._presence_stored_exceptions())
                if unresolved or any(
                        not int(item[1] or 0)
                        for entry in merged
                        for item in (entry.get("users") or [])
                        + (entry.get("chats") or [])):
                    log("presence: unresolved exception — "
                        "toggle aborted, rules untouched")
                    set_state("presence_online", "0")
                    set_state("presence_offline", "0")
                    return False
                set_state("presence_exceptions",
                          json.dumps(merged, ensure_ascii=False))
                mode = "online" if online else "offline"
                rules = build_presence_rules(mode, "", merged)
                await self.client(SetPrivacyRequest(
                    key=InputPrivacyKeyStatusTimestamp(),
                    rules=rules))
                await self.client(UpdateStatusRequest(
                    offline=not online))
            else:
                await self._presence_restore_rules()
        except Exception as e:
            log("presence apply failed:", e)
            await self._presence_action_once()
            return False
        await self._presence_action_once()
        return True

    async def _presence_note_messaged(self, peer_id):
        """Edit 54: NO permanent AllowUsers exception for people
        Ali messages (Edit 53 added them forever). Telegram's
        native short online leak after messaging is the
        mechanism; this is now a deliberate no-op."""
        return None

    async def _presence_action_once(self):
        if not self.client or not self.me:
            return
        chat = self._presence_chat or int(
            get_state("presence_chat", "0") or 0)
        if not chat:
            return
        action = None
        if presence_is_on("presence_typing"):
            action = SendMessageTypingAction()
        elif presence_is_on("presence_video"):
            action = SendMessageUploadVideoAction(progress=0)
        elif presence_is_on("presence_game"):
            action = SendMessageGamePlayAction()
        if action is None:
            return
        try:
            entity = await self._resolve_chat_entity(chat)
            await self.client(SetTypingRequest(
                peer=entity, action=action))
        except Exception as e:
            log("presence action failed:", e)

    async def presence_loop(self):
        """Sustain presence: chat actions expire in ~5s (refresh
        4s); the online ticker runs ONLY for آنلاین (Edit 54 —
        آفلاین stops it; exceptions see last-seen per privacy,
        and the native messaging leak does the rest)."""
        last_status = 0.0
        while True:
            try:
                if self.me and self_is_on():
                    if presence_is_on("presence_online"):
                        now = time.time()
                        if now - last_status >= 50:
                            last_status = now
                            await self.client(
                                UpdateStatusRequest(offline=False))
                    await self._presence_action_once()
            except Exception as e:
                log("presence loop failed:", e)
            await asyncio.sleep(4)

    async def currency_command(self, event):
        """نرخ ارز: current USD/EUR/gold/coin rates (free source,
        fetched live, cache only as labelled fallback). Helper answers when connected."""
        text = await asyncio.to_thread(fetch_currency_text)
        sent = await self._helper_inline_send(
            getattr(event, "chat_id", 0) or 0, text)
        if sent is not None:
            self._note_self_deleted(
                getattr(event, "chat_id", 0),
                getattr(event.message, "id", 0))
            try:
                await event.message.delete()
            except Exception:
                pass
            return
        await self._reply(event, text)

    async def lastseen_command(self, username, on, event,
                               dest=None, ask_dest=False):
        """چک لست سین @user [سیو مسیج|هلپر بات] / خاموش: monitor
        one person's online/offline changes with exact Tehran
        times + duration since the last change. Destination
        (Edit 54): سیو مسیج (default) or هلپر بات PV — the one
        place helper-PV delivery is wanted. The panel flow asks
        after the person is chosen (ask_dest)."""
        if not on:
            set_state("lastseen_watch", "")
            self._lastseen_state = None
            await self._notify(event, "چک لست سین خاموش شد")
            return
        if dest in ("saved", "helper"):
            set_state("lastseen_dest", dest)
        username = str(username or "").strip().lstrip("@")
        try:
            user = await self.client.get_entity(username)
        except Exception:
            await self._notify(event, "اون کاربر پیدا نشد")
            return
        status = getattr(user, "status", None)
        online = isinstance(status, UserStatusOnline)
        if status is None or type(status).__name__ in (
                "UserStatusRecently", "UserStatusLastWeek",
                "UserStatusLastMonth", "UserStatusEmpty"):
            await self._notify(
                event, "لست سینش بسته‌ست — نمی‌شه چکش کرد")
            return
        name = (getattr(user, "first_name", "") or "").strip()
        set_state("lastseen_watch", json.dumps({
            "user_id": int(user.id), "username": username,
            "name": name, "online": online,
            "last_change_ts": int(time.time()),
        }, ensure_ascii=False))
        self._lastseen_state = online
        if ask_dest:
            chat_id = int(getattr(event, "chat_id", 0) or 0)
            keyboard = [[
                {"text": "سیو مسیج",
                 "callback_data": "hls:dest:saved",
                 "style": "primary"},
                {"text": "هلپر بات",
                 "callback_data": "hls:dest:helper",
                 "style": "primary"},
            ]]
            sent = await self._helper_inline_send(
                chat_id,
                "<b>👁️ چک لست سین @%s روشن شد</b>\n"
                "گزارش‌ها کجا بیان؟" % html.escape(username),
                keyboard=keyboard)
            if sent is not None:
                return
        await self._notify(
            event, "چک لست سین @%s روشن شد — الان %sه، گزارش‌ها "
                   "میان توی %s" % (
                       username,
                       "آنلاین" if online else "آفلاین",
                       "هلپر بات" if lastseen_dest() == "helper"
                       else "سیو مسیج"))

    async def _lastseen_note(self, watch, online):
        """Report a change with exact Tehran time + how long the
        previous state lasted («بعد از چه مدت آنلاین شد» —
        seconds under a minute). Destination = the current
        lastseen_dest setting."""
        who = watch.get("name") or ("@" + watch.get("username", ""))
        now = int(time.time())
        stamp = tehran_stamp(now)
        prev_ts = int(watch.get("last_change_ts") or 0)
        duration = ""
        if prev_ts and now > prev_ts:
            secs = now - prev_ts
            if secs < 60:
                duration = "%d ثانیه" % secs
            else:
                duration = format_duration_fa(secs)
        text = "<b>%s %s شد</b>\n🕐 %s" % (
            html.escape(who), "آنلاین" if online else "آفلاین",
            stamp)
        if duration:
            text += "\n⏱ بعد از %s %s شد" % (
                duration, "آنلاین" if online else "آفلاین")
        if lastseen_dest() == "helper" and \
                self._helper_connected():
            try:
                res = self.helper_api("sendMessage", {
                    "chat_id": self.owner_id, "text": text,
                    "parse_mode": "HTML"})
                if res and res.get("ok"):
                    return
                log("lastseen helper PV failed, saved fallback")
            except Exception as e:
                log("lastseen helper PV failed:", e)
        try:
            sent = await self.client.send_message(
                "me", text, parse_mode="html")
            self._mark_own(sent)
        except Exception as e:
            log("lastseen note failed:", e)

    async def on_user_update(self, event):
        """UserUpdate: instant last-seen change for the watched
        user (the poll loop is the fallback)."""
        try:
            watch = lastseen_watch()
            if not watch or not self_is_on():
                return
            uid = int(getattr(event, "user_id", 0) or 0)
            if uid != int(watch.get("user_id") or 0):
                return
            status = getattr(event, "status", None)
            if status is None:
                return
            online = isinstance(status, UserStatusOnline)
            if self._lastseen_state is None:
                self._lastseen_state = bool(watch.get("online"))
            if online != self._lastseen_state:
                self._lastseen_state = online
                await self._lastseen_note(watch, online)
                watch["online"] = online
                watch["last_change_ts"] = int(time.time())
                set_state("lastseen_watch",
                          json.dumps(watch, ensure_ascii=False))
        except Exception as e:
            log("user update failed:", e)

    async def lastseen_loop(self):
        """Poll fallback for چک لست سین (every 30s): catches
        changes the UserUpdate stream missed."""
        while True:
            try:
                watch = lastseen_watch()
                if watch and self.me and self_is_on():
                    user = await self.client.get_entity(
                        int(watch["user_id"]))
                    status = getattr(user, "status", None)
                    if status is not None:
                        online = isinstance(status, UserStatusOnline)
                        if self._lastseen_state is None:
                            self._lastseen_state = bool(
                                watch.get("online"))
                        if online != self._lastseen_state:
                            self._lastseen_state = online
                            await self._lastseen_note(watch, online)
                            watch["online"] = online
                            watch["last_change_ts"] = int(
                                time.time())
                            set_state(
                                "lastseen_watch",
                                json.dumps(watch, ensure_ascii=False))
            except Exception as e:
                log("lastseen loop failed:", e)
            await asyncio.sleep(30)

    async def counter_command(self, on, event):
        """شمارش پیام روشن/خاموش: from the NEXT message in this
        chat, count every message (any sender); a counter message
        (helper's when connected, else the self's) edits the
        running number. خاموش stops and reports the total."""
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        total = await self._counter_set(on, chat_id)
        if on and total < 0:
            await self._notify(
                event, "شمارش پیام روشن نشد — پیام شمارش "
                       "فرستاده نشد، دوباره تلاش کن")
            return
        if not on:
            await self._notify(
                event, "شمارش پیام خاموش شد — جمعاً %d پیام" % total)
            return
        try:
            await event.message.delete()
        except Exception:
            pass

    async def _counter_tick(self, event):
        """One more counted message (called for every message in
        the counter chat after it was turned on).

        Edit 105 ROOT («یهو وسط چت میاد پیام های شمارش شده رو
        میفرسته»): ticks are spawned per message, so a busy chat
        ran many ticks concurrently; their edits collided
        (not-modified/flood), the edit "failed", and the old
        code RECREATED the counter message — a brand-new send
        mid-chat. A persisted counter whose message was deleted
        (or a legacy row with no target) did the same days
        later. Now: ticks only INCREMENT; one serialized editor
        edits the EXISTING message with the latest count
        (coalesced); a tick NEVER sends a message. If the edit
        target is really gone (3 consecutive failures) the
        counter stops silently and clears its state — only an
        explicit شمارش پیام روشن ever sends a counter."""
        if not self_is_on():
            return
        if self._counter is None:
            # Restart (or a fresh instance): resume persisted.
            # counter_state_load clears target-less rows (105).
            self._counter = counter_state_load()
        counter = self._counter
        if not counter:
            return
        if get_state("counter_on", "0") != "1":
            # ریست سلف / mini-app reset turned it off in state.
            self._counter = None
            return
        if int(getattr(event, "chat_id", 0) or 0) != counter["chat_id"]:
            return
        if int(getattr(event.message, "id", 0) or 0) == counter["msg_id"]:
            return
        counter["count"] += 1
        counter_state_save(counter)
        if getattr(self, "_counter_editing105", False):
            # Editor already running: it re-reads the latest
            # count when it loops, so just mark dirty.
            self._counter_dirty105 = True
            return
        self._counter_editing105 = True
        try:
            while True:
                self._counter_dirty105 = False
                counter = self._counter
                if not counter:
                    return
                text = "<b>🔢 شمارش پیام: %d</b>" % counter["count"]
                edited = False
                try:
                    if counter.get("inline_message_id"):
                        # Edit 62: sync Bot API HTTP off loop.
                        edited = await asyncio.to_thread(
                            self._helper_inline_edit,
                            counter["inline_message_id"], text,
                            keyboard=[[{"text": "توقف شمارش",
                                        "callback_data":
                                            counter.get("reg")
                                            or "hreg:counter:x",
                                        "style": "danger"}]]
                            if counter.get("reg") else None)
                    elif counter["msg_id"] and self.client:
                        await self.client.edit_message(
                            counter["chat_id"], counter["msg_id"],
                            text, parse_mode="html")
                        edited = True
                except Exception as e:
                    # «message is not modified» = already showing
                    # this count: success, not a dead target.
                    if "not modified" in str(e).lower():
                        edited = True
                    else:
                        log("counter edit failed:", e)
                if edited:
                    counter["_edit_fails105"] = 0
                else:
                    counter["_edit_fails105"] = int(
                        counter.get("_edit_fails105") or 0) + 1
                    if counter["_edit_fails105"] >= 3:
                        # Target really gone (deleted/stale id):
                        # stop silently, NEVER recreate/send.
                        log("counter target gone; stopping "
                            "counter (count=%d, no resend)"
                            % counter["count"])
                        if self._counter is counter:
                            self._counter = None
                        counter_state_save(None)
                        return
                if not self._counter_dirty105 and edited:
                    return
                if not self._counter_dirty105 and \
                        counter.get("_edit_fails105", 0) >= 3:
                    return
                # Coalesce a burst: brief pause, then edit once
                # with the newest count instead of per message.
                await asyncio.sleep(0.4)
        finally:
            self._counter_editing105 = False

    # ----- Edit 52: پروکسی -----
    async def proxy_command(self, event):
        """پروکسی: read @iMTProto and @mtpproxyirani (older posts
        too, Edit 53), extract MTProto proxy links (text-link
        entities on «پروکسی» + plain links + button URLs), CHECK
        each one really connects, and show up to 36 fresh working
        ones as linked «پروکسی» words (6 rows of 6). The helper
        answers INLINE in this chat (Edit 53)."""
        try:
            import proxy52
        except Exception as e:
            log("proxy module missing:", e)
            await self._notify(event, "پروکسی در دسترس نیست")
            return
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        wait = None
        if self._helper_connected():
            import secrets

            reg = "hreg:proxy:" + secrets.token_hex(4)
            wait = await self._helper_inline_send(
                chat_id,
                "⏳ در حال پیدا کردن پروکسی‌های سالم...",
                keyboard=[[{"text": "⏳", "callback_data": reg,
                            "style": "primary"}]],
                register=reg)
        def _progress(info):
            if wait and wait.get("inline_message_id"):
                self._helper_inline_edit(
                    wait["inline_message_id"],
                    "⏳ در حال پیدا کردن پروکسی‌های سالم... "
                    "(%d سالم از %d بررسی‌شده)"
                    % (int(info.get("working") or 0),
                       int(info.get("checked") or 0)))

        working = await self._fetch_working_proxies(
            on_progress=_progress)
        text = proxy52.render_proxy_message(working)
        if wait and wait.get("inline_message_id"):
            if self._helper_inline_edit(
                    wait["inline_message_id"], text, keyboard=[]):
                self._note_self_deleted(
                    chat_id, getattr(event.message, "id", 0))
                try:
                    await event.message.delete()
                except Exception:
                    pass
                return
        if wait and wait.get("msg_id"):
            # Registered id unavailable: replace the wait note.
            try:
                await self.client.delete_messages(
                    chat_id, [wait["msg_id"]])
                self._note_self_deleted(chat_id, wait["msg_id"])
            except Exception:
                pass
        sent = await self._helper_inline_send(chat_id, text)
        if sent is not None:
            self._note_self_deleted(
                chat_id, getattr(event.message, "id", 0))
            try:
                await event.message.delete()
            except Exception:
                pass
            return
        await self._reply(event, text)

    # ----- Edit 52: دستورات گروه -----
    async def group_command(self, payload, event):
        """بن/حذف بن/سکوت/حذف سکوت/پین/حذف پین/حذف پیام in a group.
        Target: @user/id argument, else the replied sender. بن and
        سکوت accept a duration (سکوت ۱۰ دقیقه); no duration =
        permanent (until حذف بن/حذف سکوت). سکوت restricts sending
        via group permissions (ChatBannedRights send_messages)."""
        action, seconds, target_ref = payload
        if not getattr(event, "is_group", False) \
                and not getattr(event, "is_channel", False):
            await self._notify(event, "این دستور فقط توی گروهه")
            return
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        # Edit 53 — per-group guards + فیلتر کلمه گروه.
        if action in GROUP_GUARD_KEYS:
            guards = group_guards(chat_id)
            guards[action] = bool(seconds)
            group_guards_save(chat_id, guards)
            labels = {v: k for k, v in GROUP_GUARD_COMMANDS.items()}
            await self._notify(
                event, "%s %s شد" % (labels.get(action, action),
                                      "روشن" if seconds
                                      else "خاموش"))
            return
        if action.startswith("gfilter_"):
            guards = group_guards(chat_id)
            words = list(guards.get("words") or [])
            word = seconds
            if action == "gfilter_add":
                if word in words:
                    await self._notify(
                        event, "این کلمه از قبل توی فیلتر گروهه")
                    return
                words.append(word)
                guards["words"] = words
                group_guards_save(chat_id, guards)
                await self._notify(
                    event, "به فیلتر گروه اضافه شد: %s" % word)
            elif action == "gfilter_del":
                if word not in words:
                    await self._notify(
                        event, "این کلمه توی فیلتر گروه نیست")
                    return
                guards["words"] = [w for w in words if w != word]
                group_guards_save(chat_id, guards)
                await self._notify(
                    event, "از فیلتر گروه حذف شد: %s" % word)
            elif action == "gfilter_clear":
                guards["words"] = []
                group_guards_save(chat_id, guards)
                await self._notify(event, "فیلتر کلمه گروه پاک شد")
            else:
                await self._notify(
                    event,
                    "کلمه‌های فیلتر گروه (%d):\n%s"
                    % (len(words),
                       "\n".join("• " + w for w in words))
                    if words else "لیست فیلتر کلمه گروه خالیه")
            return
        if action == "pin":
            reply_to = getattr(
                getattr(event.message, "reply_to", None),
                "reply_to_msg_id", None)
            if not reply_to:
                await self._notify(event, "روی پیام ریپلای کن")
                return
            try:
                entity = await self._resolve_chat_entity(chat_id)
                await self.client(UpdatePinnedMessageRequest(
                    peer=entity, id=int(reply_to), silent=True))
                await self._notify(event, "پیام پین شد")
            except Exception as e:
                log("group pin failed:", e)
                await self._notify(event, "پین نشد — دسترسی ادمین داری؟")
            return
        if action == "unpin":
            try:
                entity = await self._resolve_chat_entity(chat_id)
                await self.client(UpdatePinnedMessageRequest(
                    peer=entity, id=0, silent=True))
                await self._notify(event, "پین برداشته شد")
            except Exception as e:
                log("group unpin failed:", e)
                await self._notify(event, "حذف پین نشد")
            return
        if action == "delmsg":
            reply_to = getattr(
                getattr(event.message, "reply_to", None),
                "reply_to_msg_id", None)
            if not reply_to:
                await self._notify(event, "روی پیام ریپلای کن")
                return
            try:
                await self.client.delete_messages(
                    chat_id, [int(reply_to)])
                await event.message.delete()
            except Exception as e:
                log("group delmsg failed:", e)
                await self._notify(event, "حذف پیام نشد")
            return
        # ban / unban / mute / unmute
        if target_ref:
            target_id, username, first_name = \
                await self._panel_resolve_user(target_ref)
        else:
            target_id, username, first_name = \
                await self._resolve_target(event)
        if not target_id:
            await self._notify(
                event, "روی پیام طرف ریپلای کن یا @یوزرنیم بده")
            return
        who = (first_name or ("@" + username if username
                              else str(target_id))).strip()
        until = None
        if seconds:
            until = datetime.datetime.now(
                datetime.timezone.utc) + datetime.timedelta(
                    seconds=int(seconds))
        try:
            entity = await self._resolve_chat_entity(chat_id)
            user = await self.client.get_input_entity(int(target_id))
            if action == "ban":
                rights = ChatBannedRights(
                    until_date=until, view_messages=True)
                note = "بن شد: %s" % who
            elif action == "unban":
                rights = ChatBannedRights(until_date=None)
                note = "حذف بن شد: %s" % who
            elif action == "mute":
                rights = ChatBannedRights(
                    until_date=until, send_messages=True,
                    send_media=True, send_stickers=True,
                    send_gifs=True, send_games=True,
                    send_inline=True, embed_links=True)
                note = "سکوت شد: %s" % who
            else:  # unmute
                rights = ChatBannedRights(until_date=None)
                note = "حذف سکوت شد: %s" % who
            await self.client(EditBannedRequest(
                channel=entity, participant=user,
                banned_rights=rights))
            if seconds:
                note += " (برای %s)" % _duration_fa(seconds)
            await self._notify(event, note)
        except Exception as e:
            log("group %s failed:" % action, e)
            await self._notify(
                event, "نشد — دسترسی ادمین گروه رو داری؟")

    # ----- Edit 52: چت (formatting + word filter) -----
    async def chat_command(self, payload, event):
        kind, arg, on = payload
        if kind == "format":
            set_state(arg, "1" if on else "0")
            labels = {v: k for k, v in CHAT_FORMAT_COMMANDS.items()}
            await self._notify(
                event, "%s %s شد" % (labels.get(arg, arg),
                                      "روشن" if on else "خاموش"))
            return
        words = word_filter_words()
        if kind == "filter_add":
            if arg in words:
                await self._notify(event, "این کلمه از قبل توی فیلتره")
                return
            word_filter_save(words + [arg])
            await self._notify(event, "به فیلتر اضافه شد: %s" % arg)
        elif kind == "filter_del":
            if arg not in words:
                await self._notify(event, "این کلمه توی فیلتر نیست")
                return
            word_filter_save([w for w in words if w != arg])
            await self._notify(event, "از فیلتر حذف شد: %s" % arg)
        elif kind == "filter_clear":
            word_filter_save([])
            await self._notify(event, "فیلتر کلمه پاک شد")
        elif kind == "filter_list":
            if not words:
                await self._notify(event, "لیست فیلتر کلمه خالیه")
            else:
                await self._notify(
                    event, "کلمه‌های فیلتر (%d):\n%s"
                    % (len(words), "\n".join("• " + w for w in words)))

    async def _apply_chat_format(self, event):
        """پیام بولد/کپی شونده/خط خورده: reformat the owner's own
        outgoing plain-text message with the enabled entities.
        Edit 53 root cause for کپی شونده: Telegram FORBIDS a code
        entity overlapping bold/strike entities — <b><code>…</code>
        </b> is rejected, so with بولد also on the whole edit
        failed silently and the text stayed unchanged. کپی شونده
        is therefore EXCLUSIVE: when it is on, the message becomes
        pure mono (tap-to-copy), bold/strike do not apply.
        ادیت پیام toggle (default ON): on = send then quickly edit
        into the formatted form; OFF = delete the original and
        send the formatted text as a NEW message, preserving the
        reply target. Commands/panel input/media/link messages
        are untouched (checked by the caller)."""
        bold = chat_format_is_on("msg_bold")
        copy = chat_format_is_on("msg_copy")
        strike = chat_format_is_on("msg_strike")
        if not (bold or copy or strike):
            return False
        msg = event.message
        text = getattr(msg, "text", None) or ""
        if not text.strip() or getattr(msg, "media", None):
            return False
        if getattr(msg, "entities", None):
            return False  # already formatted by the user
        escaped = html.escape(text)
        if copy:
            escaped = "<code>%s</code>" % escaped
        else:
            if bold:
                escaped = "<b>%s</b>" % escaped
            if strike:
                escaped = "<s>%s</s>" % escaped
        if msg_edit_is_on():
            try:
                await msg.edit(escaped, parse_mode="html")
                return True
            except Exception as e:
                log("chat format edit failed:", e)
                return False
        # ادیت پیام OFF: delete + resend formatted, same reply
        # target/context, fast. The resend is marked own so it is
        # never reformatted again.
        chat_id = getattr(event, "chat_id", None)
        reply_to = getattr(msg, "reply_to_msg_id", None)
        if reply_to is None:
            rt = getattr(msg, "reply_to", None)
            reply_to = getattr(rt, "reply_to_msg_id", None)
        self._note_self_deleted(chat_id, getattr(msg, "id", 0))
        try:
            await msg.delete()
        except Exception as e:
            log("chat format delete failed:", e)
            return False
        try:
            sent = await self.client.send_message(
                chat_id, escaped, parse_mode="html",
                reply_to=reply_to or None)
            self._mark_own(sent)
            return True
        except Exception as e:
            log("chat format resend failed:", e)
            return False

    async def _group_guard(self, event):
        """Edit 53 — دستورات گروه guards, enforced on incoming
        GROUP messages (per-group state): ضد لینک گروه (URL /
        t.me / @mention links), ضد فوروارد گروه, قفل مدیا گروه,
        قفل استیکر گروه, فیلتر کلمه گروه — violating messages
        are deleted (needs admin delete rights; failures are
        logged, never announced in the group). خوش آمدگویی گروه
        greets new members. Owner + managers are exempt. Returns
        True when the message was consumed (deleted/welcomed)."""
        if not getattr(event, "is_group", False):
            return False
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        if not chat_id:
            return False
        guards = group_guards(chat_id)
        if not any(guards.get(k) for k in GROUP_GUARD_KEYS) \
                and not guards.get("words"):
            return False
        msg = event.message
        sender_id = getattr(event, "sender_id", None)
        # Welcome service messages first.
        action_obj = getattr(msg, "action", None)
        if action_obj is not None:
            if guards.get("guard_welcome") and type(
                    action_obj).__name__ in (
                    "MessageActionChatAddUser",
                    "MessageActionChatJoinedByLink",
                    "MessageActionChatJoinedByRequest"):
                try:
                    sent = await self.client.send_message(
                        chat_id, "خوش اومدی 🌹")
                    self._mark_own(sent)
                except Exception as e:
                    log("group welcome failed:", e)
                return True
            return False
        if sender_id and (int(sender_id) == int(self.owner_id or 0)
                          or is_self_manager(sender_id)):
            return False
        text = getattr(msg, "text", None) or ""
        violation = False
        if guards.get("guard_link") and text and re.search(
                r"https?://|www\.|t\.me/|@[A-Za-z0-9_]{4,}",
                text):
            violation = True
        elif guards.get("guard_forward") and getattr(
                msg, "fwd_from", None):
            violation = True
        elif guards.get("guard_sticker") and getattr(
                msg, "sticker", None):
            violation = True
        elif guards.get("guard_media") and getattr(
                msg, "media", None) and not getattr(
                msg, "sticker", None):
            violation = True
        elif guards.get("words") and text:
            lowered = text.lower()
            if any(w.lower() in lowered
                   for w in guards["words"]):
                violation = True
        if not violation:
            return False
        try:
            await msg.delete()
            self._note_self_deleted(
                chat_id, getattr(msg, "id", 0))
            return True
        except Exception as e:
            log("group guard delete failed:", e)
            return False

    async def _word_filter_guard(self, event):
        """فیلتر کلمه: an incoming PV message containing a filtered
        word is deleted for both sides. True when deleted."""
        if not getattr(event, "is_private", False):
            return False
        words = word_filter_words()
        if not words:
            return False
        text = (getattr(event.message, "text", None) or "")
        if not text:
            return False
        lowered = text.lower()
        if not any(w.lower() in lowered for w in words):
            return False
        try:
            await event.message.delete(revoke=True)
        except Exception as e:
            log("word filter delete failed:", e)
            return False
        return True

    # ----- Edit 52/53: بازی (دوز + dice matches) -----
    # Edit 53 — boards/matches are helper INLINE messages in the
    # chat where بازی was started (never the bot PV). Game state
    # is keyed by a token embedded in callback data
    # (game_tok_<token>); an index game_msg_<chat>_<msg> -> token
    # lets the self detect dice-emoji REPLIES to the match
    # message (the helper bot may not see group replies — privacy
    # mode / not a member — so rolls are detected by the SELF
    # account and fed to the engine here).
    def _game_state_key(self, token):
        return "game_tok_" + str(token)

    def _save_game(self, token, data):
        set_state(self._game_state_key(token),
                  json.dumps(data, ensure_ascii=False))
        chat_id = int(data.get("chat_id") or 0)
        msg_id = int(data.get("msg_id") or 0)
        if chat_id and msg_id:
            set_state("game_msg_%d_%d" % (chat_id, msg_id),
                      str(token))
        self._games[str(token)] = data

    def _load_game(self, token):
        try:
            data = json.loads(get_state(
                self._game_state_key(token), "") or "{}")
        except Exception:
            data = {}
        return data if isinstance(data, dict) and data else None

    async def game_start_ttt(self, event):
        """دوز typed / panel: helper sends the board INLINE in
        this chat (9 unstyled glass buttons), waits for a second
        player. Without a helper the self explains (buttons need
        a bot)."""
        import games52
        import secrets

        chat_id = int(getattr(event, "chat_id", 0) or 0)
        if not self._helper_connected():
            await self._notify(
                event, "دوز به هلپر نیاز داره — اول ست هلپر کن")
            return
        me = await self._refresh_me()
        host_name = (getattr(me, "first_name", "") or "بازیکن")
        game = games52.TicTacToe(self.owner_id, host_name)
        token = secrets.token_hex(5)
        text, kb = games52.ttt_message(game, token)
        sent = await self._helper_inline_send(
            chat_id, text, keyboard=kb)
        if sent is None:
            await self._notify(
                event, "هلپر نتونست توی این چت پیام بده")
            return
        self._save_game(token, {
            "type": "ttt", "host_uid": self.owner_id,
            "chat_id": chat_id,
            "msg_id": int(sent.get("msg_id") or 0),
            "inline_message_id": "",
            "game": game.to_dict()})
        self._note_self_deleted(
            chat_id, getattr(event.message, "id", 0))
        try:
            await event.message.delete()
        except Exception:
            pass

    async def game_start_dice(self, chat_id, game_key, rounds,
                              panel_msg_id=0,
                              inline_message_id=""):
        """بازی page: rounds chosen -> the SAME panel message
        edits into the waiting match (helper edits by
        inline_message_id), players reply with the animated
        emoji on it. Without a panel message (mini app), a fresh
        inline match message is summoned into the chat.
        Returns True when started."""
        import games52
        import secrets

        me = await self._refresh_me()
        host_name = (getattr(me, "first_name", "") or "بازیکن")
        match = games52.DiceMatch(game_key, int(rounds),
                                  self.owner_id, host_name)
        token = secrets.token_hex(5)
        text, keyboard = games52.dice_message(match, token)
        msg_id = int(panel_msg_id or 0)
        if inline_message_id:
            if not self._helper_inline_edit(
                    inline_message_id, text, keyboard=keyboard):
                return False
        elif msg_id:
            # Legacy message-form panel (bot can edit it directly).
            res = self.helper_api("editMessageText", {
                "chat_id": chat_id, "message_id": msg_id,
                "text": text, "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard}})
            if not res or not res.get("ok"):
                res = self.helper_api("editMessageCaption", {
                    "chat_id": chat_id, "message_id": msg_id,
                    "caption": text, "parse_mode": "HTML",
                    "reply_markup": {"inline_keyboard": keyboard}})
            if not res or not res.get("ok"):
                return False
        else:
            sent = await self._helper_inline_send(
                int(chat_id), text, keyboard=keyboard)
            if sent is None:
                return False
            msg_id = int(sent.get("msg_id") or 0)
        self._save_game(token, {
            "type": "dice", "host_uid": self.owner_id,
            "chat_id": int(chat_id), "msg_id": msg_id,
            "inline_message_id": inline_message_id or "",
            "game": match.to_dict()})
        return True

    async def _game_roll_tick(self, event):
        """An incoming (or own) dice-emoji reply to a game
        message: record the REAL roll (no cheat), edit the match
        message. Detected by the SELF account (Edit 53 — the
        helper bot cannot see group replies when it is not a
        member / privacy mode is on). True when consumed."""
        if not self_is_on():
            return False  # وضعیت سلف off: the match is paused
        msg = event.message
        reply_to = getattr(getattr(msg, "reply_to", None),
                           "reply_to_msg_id", None)
        if not reply_to:
            return False
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        token = get_state(
            "game_msg_%d_%d" % (chat_id, int(reply_to)), "")
        if not token:
            return False
        data = self._load_game(token)
        if not data or data.get("type") != "dice":
            return False
        value = self._fun_value(msg)
        if value is None:
            return False
        # The roll must be THIS match's emoji.
        import games52

        match = games52.DiceMatch.from_dict(data["game"])
        spec = games52.GAMES[match.game_key]
        media = getattr(msg, "media", None)
        emoji = getattr(media, "emoticon", None) \
            or getattr(media, "emoji", None)
        if emoji and emoji != spec["emoji"]:
            return False
        sender = int(getattr(event, "sender_id", 0) or 0)
        if getattr(msg, "out", False):
            sender = self.owner_id
        ok, reason, _result = match.roll(sender, value)
        if not ok:
            return True  # a game reply, just not a valid roll
        data["game"] = match.to_dict()
        self._save_game(token, data)
        # Edit 54 — dice_message is the single source: پیوستن
        # only while waiting (the old rebuild brought it back
        # after the guest joined).
        text, keyboard = games52.dice_message(match, token)
        inline_id = str(data.get("inline_message_id") or "")
        if inline_id:
            self._helper_inline_edit(inline_id, text,
                                     keyboard=keyboard)
        else:
            res = self.helper_api("editMessageText", {
                "chat_id": chat_id, "message_id": int(reply_to),
                "text": text, "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard}})
            if not res or not res.get("ok"):
                self.helper_api("editMessageCaption", {
                    "chat_id": chat_id,
                    "message_id": int(reply_to),
                    "caption": text, "parse_mode": "HTML",
                    "reply_markup": {"inline_keyboard": keyboard}})
        return True

    # ----- Edit 52: پاکسازی چنل -----
    async def cleanup_scan(self, payload, mini=False):
        """شروع شناسایی (Edit 53 census): iterate dialogs with
        LIVE progress (the Edit 52 hang: no progress until every
        dialog was collected, and any exception left the panel on
        loading forever), classify each dialog exactly once via
        cleanup52.build_scan, verify the census, ALWAYS edit the
        panel with the result or the error. Protected chats are
        counted in the census, excluded from cleanup lists."""
        import cleanup52
        helper = get_helper(self.owner_id) or {}
        protected_ids = {self.owner_id, MAIN_BOT_ID,
                         int(helper.get("bot_id") or 0)}
        self._cleanup_cancelled = False
        dialogs = []
        try:
            if not mini:
                await asyncio.to_thread(
                    self.edit_panel,
                    "<b>🧹 پاکسازی اکانت — در حال شناسایی...</b>")
            async for dialog in self.client.iter_dialogs():
                dialogs.append(dialog)
                if len(dialogs) % 50 == 0:
                    if self._cleanup_cancelled \
                            or not self_is_on():
                        raise RuntimeError(
                            "شناسایی متوقف شد")
                    if not mini:
                        await asyncio.to_thread(
                            self.edit_panel,
                            "<b>🧹 پاکسازی اکانت — در حال "
                            "شناسایی...</b>\n\n%d چت تا الان"
                            % len(dialogs))
        except RuntimeError as e:
            if not mini:
                await asyncio.to_thread(
                    self.edit_panel, "<b>⏸ %s</b>" % e,
                    panel_back_keyboard())
            return {"categories": {}, "total": 0,
                    "ts": int(time.time()), "error": str(e)}
        except Exception as e:
            log("cleanup scan dialogs failed:", e)
            if not mini:
                await asyncio.to_thread(
                    self.edit_panel,
                    "<b>❌ شناسایی نشد</b> — دوباره تلاش کن",
                    panel_back_keyboard())
            return {"categories": {}, "total": 0,
                    "ts": int(time.time()), "error": str(e)}
        now = int(time.time())
        records = []
        seen_peers = set()
        for dialog in dialogs:
            record = cleanup_dialog_record(
                dialog, self.owner_id, protected_ids)
            if record is None:
                continue
            if record["peer_id"] in seen_peers:
                # Same chat surfaced twice (archived + main):
                # count it ONCE or the census double-counts.
                continue
            seen_peers.add(record["peer_id"])
            records.append(record)
        try:
            scan = cleanup52.build_scan(records, now=now)
        except Exception as e:
            log("cleanup census failed:", e)
            scan = {"categories": {}, "total": 0, "ts": now,
                    "error": str(e)}
        if scan.get("verify") and not scan["verify"].get("ok"):
            # Edit 56 — a census that does not reconcile must
            # never render as fact (Ali: counts must be exact).
            log("cleanup census verify failed:",
                scan["verify"].get("errors"))
            scan = {"categories": {}, "total": 0, "ts": now,
                    "error": "census verify failed"}
        self._cleanup_scan = scan
        set_state("cleanup_scan", json.dumps(scan))
        if not mini:
            text, keyboard = _cleanup_result_page(scan)
            await asyncio.to_thread(
                self.edit_panel, text, keyboard)
            set_panel_state(self.owner_id, page="cleanup_result",
                            awaiting="")
        return scan

    async def cleanup_run(self, payload, mini=False):
        """Run one category (or all): leave/delete with delays
        (every 5, rest 2s), progress into the panel, completion
        reported. Protected chats are never in the lists.
        Edit 52 fix: a scan older than 1 hour (or with no
        timestamp) cannot execute — fresh شناسایی required;
        turning وضعیت سلف off stops a running cleanup, leaving
        the unprocessed ids in the scan. Returns a result dict
        (the mini app reads text + remaining categories)."""
        category = str((payload or {}).get("category") or "")
        try:
            scan = json.loads(get_state("cleanup_scan", "") or "{}")
        except Exception:
            scan = {}
        if not isinstance(scan, dict):
            scan = {}
        self._cleanup_scan = scan or None

        def finish(text):
            if not mini:
                self.edit_panel(text, keyboard=panel_back_keyboard())
                set_panel_state(self.owner_id, page="cleanup",
                                awaiting="")
            return {"text": re.sub(r"<[^>]+>", "", text),
                    "scan": scan}

        ts = int(scan.get("ts") or 0)
        if not ts or int(time.time()) - ts > 3600:
            self._cleanup_scan = None
            set_state("cleanup_scan", "")
            scan = {}
            return finish(
                "نتیجه شناسایی قدیمیه — دوباره «شروع شناسایی» رو بزن")
        categories = scan.get("categories") or {}
        if category == "all":
            ids = [eid for lst in categories.values() for eid in lst]
        elif category == "bot":
            # Edit 53 — بات ها aggregate (پورن + معمولی).
            ids = list((scan.get("aggregate_categories")
                        or {}).get("bot") or [])
            if not ids:
                ids = (list(categories.get("porn_bot") or [])
                       + list(categories.get("normal_bot") or []))
        else:
            ids = list(categories.get(category) or [])
        if not ids:
            return finish("چیزی برای پاکسازی نیست")
        done = 0
        processed = []
        stopped = False
        self._cleanup_cancelled = False
        for i, eid in enumerate(ids):
            if not self_is_on() or self._cleanup_cancelled:
                stopped = True
                break
            try:
                entity = await self.client.get_entity(int(eid))
                kind = type(entity).__name__
                if kind == "Channel":
                    await self.client(LeaveChannelRequest(entity))
                else:
                    await self.client.delete_dialog(
                        entity, revoke=False)
                done += 1
            except Exception as e:
                log("cleanup leave/delete %s failed:" % eid, e)
            processed.append(eid)
            if (i + 1) % 5 == 0 and i + 1 < len(ids):
                if not mini:
                    pct = int((i + 1) * 100 / len(ids))
                    self.edit_panel(
                        "<b>🧹 در حال پاکسازی...</b>\n\n%s %d%% (%d از %d)"
                        % (video_link_bar(pct), pct, i + 1, len(ids)))
                await asyncio.sleep(2)
        # Drop only the processed ids; a stopped run keeps the
        # rest (still bound by the scan's 1-hour expiry).
        done_set = set(processed)
        for key in list(categories.keys()):
            before = len(categories[key])
            categories[key] = [eid for eid in categories[key]
                               if eid not in done_set]
            removed = before - len(categories[key])
            if removed:
                for field in ("counts", "deletable_counts"):
                    if isinstance(scan.get(field), dict) \
                            and key in scan[field]:
                        scan[field][key] = max(
                            0, int(scan[field][key]) - removed)
        scan["categories"] = categories
        scan["total"] = sum(len(v) for v in categories.values())
        if isinstance(scan.get("aggregate_categories"), dict):
            scan["aggregate_categories"]["bot"] = (
                list(categories.get("porn_bot") or [])
                + list(categories.get("normal_bot") or []))
            if isinstance(scan.get("deletable_counts"), dict):
                scan["deletable_counts"]["bot"] = len(
                    scan["aggregate_categories"]["bot"])
            if isinstance(scan.get("counts"), dict):
                scan["counts"]["bot"] = (
                    int(scan["counts"].get("porn_bot") or 0)
                    + int(scan["counts"].get("normal_bot") or 0))
        self._cleanup_scan = scan
        set_state("cleanup_scan", json.dumps(scan))
        if stopped:
            return finish(
                "<b>⏸ پاکسازی متوقف شد</b> — سلف خاموشه؛ "
                "%d تا پاک شد، بقیه موند." % done)
        return finish(
            "<b>✅ پاکسازی تموم شد</b> — %d تا پاک شد." % done)

    # ----- Edit 54: اتو کلیکر engine wiring -----
    # Root cause of the frozen 0% checklist: autoclicker_start
    # sent the helper inline message WITHOUT register= and then
    # called _register_inline_message with wrong arguments, so
    # inline_message_id was always empty and every checklist
    # edit silently failed (the self cannot edit a helper inline
    # message via Telethon); Ali's لغو tap was eaten as the
    # registration tap. The engine (autoclicker54.py) now owns
    # the flow; this is only its Telethon transport + checklist
    # edit path, with register= passed correctly.
    def _autoclicker_feed(self, sender_username, msg):
        transport = getattr(self, "_autoclicker_transport", None)
        if transport is not None and sender_username:
            transport.feed(sender_username, msg)

    async def autoclicker_start(self, event, link=""):
        """شناسایی جوین اجباری on a bot link/message: helper
        inline checklist (registered, so edits land) + engine."""
        import autoclicker54
        import secrets
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        reply_to = getattr(getattr(event.message, "reply_to", None),
                           "reply_to_msg_id", None)
        # Edit 56/57 — keep the replied-to message: a download
        # box there (episodes×qualities, qualities, or labeled
        # uploader links like TeenMovix دانلود تریلر/زیرنویس)
        # opens the picker instead of starting its first
        # quality/channel link.
        target = None
        if reply_to:
            try:
                target = await self.client.get_messages(
                    chat_id, ids=int(reply_to))
            except Exception as e:
                log("autoclicker target read failed:", e)
        has_box = False
        if target is not None:
            try:
                has_box = autoclicker54.find_download_box(
                    [target])[0] is not None
            except Exception:
                has_box = False
        if not link and target is not None and not has_box:
            try:
                # A single uploader link is fetched directly;
                # promo/guide/channel links never qualify.
                uploader = autoclicker54.parse_uploader_links(
                    target)
                if len(uploader) == 1:
                    link = uploader[0]["url"]
                if not link:
                    # Edit 58 — ad/guide/signature anchors are
                    # excluded here; _extract_bot_link took the
                    # first bot link blindly (the TeenMovix VPN
                    # ad).  extract_bot_links is anchor-aware.
                    found = autoclicker54.extract_bot_links(
                        target)
                    link = found[0][2] if found else ""
                sender = getattr(target, "sender_id", None)
                if not link and sender:
                    user = await self.client.get_entity(int(sender))
                    username = getattr(user, "username", None)
                    # Edit 57 — the sender fallback is for a BOT
                    # sender only.  A channel sender (TeenMovix)
                    # must never be presented as the download.
                    if username and username.lower().endswith(
                            "bot"):
                        link = "https://t.me/" + username
            except Exception as e:
                log("autoclicker target read failed:", e)
        if not link and not has_box:
            found = autoclicker54.extract_bot_links(
                event.message)
            link = found[0][2] if found else ""
        bot_username, _start = _parse_bot_link(link)
        if not bot_username and not has_box:
            await self._notify(
                event, "لینک ربات پیدا نشد — روی پیامش ریپلای کن "
                       "یا لینکش رو بده")
            return
        if self._autoclicker_engine is not None:
            self._autoclicker_engine.cancel()
        reg_token = secrets.token_hex(4)
        reg = "hreg:autoclicker:" + reg_token
        holder = {"inline_message_id": "", "msg_id": 0,
                  "chat_id": chat_id, "last_text": "",
                  "edit_fails": 0, "lock": asyncio.Lock(),
                  "last_edit_at": 0.0, "pending": None,
                  "flush_task": None, "old_ids": []}

        async def edit_checklist(snapshot):
            # Edit 100: ONE progress message for the whole run.
            # Running snapshots are coalesced (max ~1 edit/1.5s,
            # Edit 105: 0.7s edits flood-limited around ep.10;
            # latest wins) so many episodes cannot flood edits
            # into failure; prompts/final states edit at once.
            important = bool(snapshot.get("prompt")) or \
                snapshot.get("status") != "running"
            now = time.time()
            if not important and holder["last_edit_at"] and \
                    now - holder["last_edit_at"] < 1.5:
                holder["pending"] = snapshot
                if holder["flush_task"] is None or \
                        holder["flush_task"].done():
                    async def _flush100():
                        await asyncio.sleep(1.55)
                        pend = holder.get("pending")
                        holder["pending"] = None
                        if pend is not None:
                            async with holder["lock"]:
                                await _edit_checklist_locked(pend)
                    holder["flush_task"] = asyncio.create_task(
                        _flush100())
                return True
            holder["pending"] = None
            async with holder["lock"]:
                return await _edit_checklist_locked(snapshot)

        async def _edit_checklist_locked(snapshot):
            """Edit THE checklist message in place (Edit 100).
            Running snapshots NEVER spawn a new message — a
            failed edit retries with backoff on the same
            message and the next snapshot retries again (the
            old edit_fails>=2 fresh-message path is what
            spammed a new progress message per episode in
            Ali's screenshot). Only a prompt/final state whose
            edit still fails after retries may replace the
            message, deleting the old one."""
            text = snapshot.get("text") or ""
            kb = snapshot.get("keyboard") or []
            if text == holder["last_text"] and kb == \
                    holder.get("last_kb"):
                return True
            for attempt in range(3):
                if holder["inline_message_id"]:
                    ok = await asyncio.to_thread(
                        self._helper_inline_edit,
                        holder["inline_message_id"], text, kb)
                    if ok:
                        holder["last_text"] = text
                        holder["last_kb"] = kb
                        holder["edit_fails"] = 0
                        holder["last_edit_at"] = time.time()
                        return True
                elif holder["msg_id"] and self.client:
                    try:
                        await self.client.edit_message(
                            holder["chat_id"], holder["msg_id"],
                            text, parse_mode="html")
                        holder["last_text"] = text
                        holder["last_kb"] = kb
                        holder["edit_fails"] = 0
                        holder["last_edit_at"] = time.time()
                        return True
                    except Exception as e:
                        log("autoclicker checklist edit failed:", e)
                else:
                    break
                holder["edit_fails"] += 1
                if attempt < 2:
                    await asyncio.sleep(0.4 * (attempt + 1))
            important = bool(snapshot.get("prompt")) or \
                snapshot.get("status") != "running"
            if not important:
                # Keep the single message; next snapshot retries.
                return False
            keyboard = list(kb) + [[{
                "text": "⏳", "callback_data": reg,
                "style": "primary"}]]
            _old_msg_id = holder["msg_id"]
            sent = await self._helper_inline_send(
                chat_id, text, keyboard=keyboard, register=reg)
            if sent is not None and (
                    sent.get("inline_message_id")
                    or sent.get("msg_id")):
                holder["msg_id"] = int(sent.get("msg_id") or 0)
                if _old_msg_id and _old_msg_id != holder["msg_id"]:
                    holder["old_ids"].append(_old_msg_id)
                if self.client and holder["old_ids"]:
                    try:
                        await self.client.delete_messages(
                            chat_id, list(holder["old_ids"]))
                        for _oid in holder["old_ids"]:
                            self._note_self_deleted(chat_id, _oid)
                        holder["old_ids"] = []
                    except Exception as e:
                        log("autoclicker stale checklist "
                            "delete failed:", e)
                holder["inline_message_id"] = str(
                    sent.get("inline_message_id") or "")
                holder["last_text"] = text
                holder["last_kb"] = kb
                holder["edit_fails"] = 0
                holder["last_edit_at"] = time.time()
                if holder["inline_message_id"]:
                    await asyncio.to_thread(
                        self._helper_inline_edit,
                        holder["inline_message_id"], text, kb)
                return True
            if self.client:
                try:
                    msg = await self.client.send_message(
                        chat_id, text, parse_mode="html")
                    self._mark_own(msg)
                    holder["msg_id"] = int(
                        getattr(msg, "id", 0) or 0)
                    holder["inline_message_id"] = ""
                    holder["last_text"] = text
                    holder["last_kb"] = kb
                    holder["edit_fails"] = 0
                    holder["last_edit_at"] = time.time()
                    return True
                except Exception as e:
                    log("autoclicker checklist resend failed:", e)
            return False

        transport = _AutoclickerTransport(self)
        engine = autoclicker54.AutoclickerEngine(
            transport, on_update=edit_checklist,
            run_id=reg_token,
            join_gap_base=float(get_join_gap()),
            join_safe=get_join_safe(),
            join_ledger_load=transport.join_ledger_load,
            join_ledger_save=transport.join_ledger_save)
        self._autoclicker_engine = engine
        self._autoclicker_transport = transport
        snapshot = engine.snapshot()
        keyboard = list(snapshot.get("keyboard") or []) + [[{
            "text": "⏳", "callback_data": reg, "style": "primary"}]]
        sent = await self._helper_inline_send(
            chat_id, snapshot.get("text") or "",
            keyboard=keyboard, register=reg)
        if sent is not None:
            holder["msg_id"] = int(sent.get("msg_id") or 0)
            holder["inline_message_id"] = str(
                sent.get("inline_message_id") or "")
            # First real edit removes the ⏳ registration row.
            await edit_checklist(engine.snapshot())
        else:
            msg = await self.client.send_message(
                chat_id, snapshot.get("text") or "",
                parse_mode="html")
            self._mark_own(msg)
            holder["msg_id"] = int(getattr(msg, "id", 0) or 0)
        self._note_self_deleted(
            chat_id, getattr(event.message, "id", 0))
        try:
            await event.message.delete()
        except Exception:
            pass
        task = asyncio.create_task(
            engine.run(link, source_msg=target))
        self._autoclicker_task = task

        def _done(_t, _engine=engine):
            if self._autoclicker_engine is _engine:
                self._autoclicker_engine = None
                self._autoclicker_transport = None
        task.add_done_callback(_done)
        return task

    async def autoclicker_decide(self, continue_run):
        """Legacy hac:continue/leave taps -> engine choice."""
        if self._autoclicker_engine is not None:
            self._autoclicker_engine.choose(
                "continue" if continue_run else "leave")

    async def _join_channel(self, chan):
        from telethon.tl.functions.channels import JoinChannelRequest
        from telethon.tl.functions.messages import (
            ImportChatInviteRequest)
        if chan.startswith("+") or "joinchat/" in chan:
            hash_ = chan.rsplit("/", 1)[-1].lstrip("+")
            ent = None
            try:
                updates = await self.client(
                    ImportChatInviteRequest(hash_))
                for chat in getattr(updates, "chats", []) or []:
                    ent = chat
                    break
            except Exception as e:
                # Edit 56 — already participant: import raises
                # and no entity was ever stored, which broke
                # the later leave.  Resolve via CheckChatInvite.
                if "already" not in str(e).lower() \
                        and type(e).__name__ not in (
                            "UserAlreadyParticipantError",):
                    raise
            if ent is None:
                from telethon.tl.functions.messages import (
                    CheckChatInviteRequest)
                invite = await self.client(
                    CheckChatInviteRequest(hash_))
                ent = getattr(invite, "chat", None)
            return {"entity": ent,
                    "title": str(getattr(ent, "title", "")
                                 or "")}
        entity = await self.client.get_entity(chan)
        await self.client(JoinChannelRequest(entity))
        return {"entity": entity,
                "title": str(getattr(entity, "title", "") or "")}

    async def _click_button(self, msg, labels):
        button = _find_button(msg, labels)
        if button is None:
            return False
        try:
            await msg.click(text=button)
            return True
        except Exception as e:
            log("autoclicker click failed:", e)
            return False


    # ----- Edit 50: حذف (delete own messages) -----
    # Semantics (reported to Ali): ONLY the account's OWN messages
    # in that chat, newest first, deleted for everyone (revoke).
    # Batches of 50 with a rest between batches (flood guard).
    # Fewer own messages than asked -> all of them go, and the
    # result says how many were actually found/deleted.
    DELETE_BATCH = 50

    def _delete_rest(self):
        try:
            return float(os.environ.get("SELFBOT_DELETE_REST", "2.0"))
        except ValueError:
            return 2.0

    async def _collect_own_ids(self, chat_id, count, exclude=(),
                               private=False):
        """The newest `count` own message ids in chat_id (newest
        first), excluding `exclude`. Primary path iter_messages
        (from_user='me'); fallback scans recent history filtering
        outgoing — a chat where the search path fails must not make
        حذف silently do nothing."""
        exclude = {int(x) for x in (exclude or ()) if x}
        ids = []
        try:
            # Edit 91: PV حذف deletes BOTH sides (revoke) —
            # Ali: «پیام فرد مقابل هم حذف بشه». Groups keep
            # own-only.
            _kw91 = {} if private else {"from_user": "me"}
            async for m in self.client.iter_messages(
                    chat_id, limit=int(count) + len(exclude),
                    **_kw91):
                mid = int(getattr(m, "id", 0) or 0)
                if mid and mid not in exclude:
                    ids.append(mid)
                    if len(ids) >= count:
                        break
            return ids
        except Exception as e:
            log("delete: iter_messages failed, history fallback:", e)
        try:
            msgs = await self.client.get_messages(
                chat_id, limit=min(1000, int(count) * 4 + 50))
            for m in msgs or []:
                if m is None or (not private
                                 and not getattr(m, "out", False)):
                    continue
                mid = int(getattr(m, "id", 0) or 0)
                if mid and mid not in exclude:
                    ids.append(mid)
                    if len(ids) >= count:
                        break
        except Exception as e:
            log("delete: history fallback failed:", e)
        return ids

    async def delete_own_messages(self, chat_id, count, progress=None,
                                  exclude=(), private=False):
        """Delete up to `count` own messages. progress(done,
        requested) is called after every batch (the panel progress
        bar; throttling is the caller's job). Returns
        (deleted, found). Stops early when وضعیت سلف turns off."""
        count = max(0, min(int(count or 0), DELETE_MAX))
        ids = await self._collect_own_ids(chat_id, count, exclude,
                                          private=private)
        found = len(ids)
        done = 0
        self._delete_cancelled = False
        for i in range(0, found, self.DELETE_BATCH):
            if getattr(self, "_delete_cancelled", False):
                log("delete: stopped by user (%d/%d)"
                    % (done, found))
                break
            if not self_is_on():
                log("delete: stopped, self turned off (%d/%d)"
                    % (done, found))
                break
            batch = ids[i:i + self.DELETE_BATCH]
            try:
                await self.client.delete_messages(chat_id, batch,
                                                  revoke=True)
                done += len(batch)
            except FloodWaitError as e:
                log("delete: flood-wait %ss at %d/%d"
                    % (e.seconds, done, found))
                break
            except Exception as e:
                # One refused batch (service messages, rights) must
                # not kill the rest of the run.
                log("delete: batch failed:", e)
            if progress is not None:
                try:
                    progress(done, count)
                except Exception:
                    pass
            if i + self.DELETE_BATCH < found:
                await asyncio.sleep(self._delete_rest())
        return done, found

    async def delete_command(self, n, event):
        """Typed حذف: as a REPLY it deletes BOTH the command and
        the replied message (whoever sent it — the account must be
        able to delete it; a refusal is logged, nothing is left
        half-done silently). حذف <n> deletes the command, then the
        newest n OWN messages in this chat, then a short bold
        result note that removes itself after 3 seconds."""
        msg = event.message
        chat_id = getattr(event, "chat_id", None)
        reply_to = getattr(
            getattr(msg, "reply_to", None), "reply_to_msg_id", None)
        if n is None:
            if not reply_to:
                return  # bare حذف without a reply: silent
            try:
                await self.client.delete_messages(
                    chat_id, [int(msg.id), int(reply_to)])
            except Exception as e:
                log("delete reply: batch failed, deleting singly:", e)
                for mid in (int(reply_to), int(msg.id)):
                    try:
                        await self.client.delete_messages(chat_id, [mid])
                    except Exception as e2:
                        log("delete reply: could not delete %s:" % mid, e2)
            return
        try:
            await msg.delete()
        except Exception as e:
            log("delete: could not delete the command:", e)
        done, found = await self.delete_own_messages(
            chat_id, n, exclude=(getattr(msg, "id", 0),),
            private=bool(getattr(event, "is_private", False))
            or int(chat_id or 0) > 0)
        if found < n:
            note = "<b>%d پیام حذف شد</b> (فقط %d پیام از خودت بود)" % (
                done, found)
        else:
            note = "<b>%d پیام حذف شد</b>" % done
        try:
            sent = await self.client.send_message(
                chat_id, note, parse_mode="html")
            self._mark_own(sent)
            asyncio.create_task(self._delete_later(sent, 3.0))
        except Exception as e:
            log("delete: result note failed:", e)

    async def _delete_later(self, msg, delay):
        try:
            await asyncio.sleep(delay)
            await msg.delete()
        except Exception:
            pass

    # ----- Edit 50: پیوی guard (قفل پیوی / پیوی بلاک / سکوت / بن) -----
    # Exemptions (reported to Ali): the main owner (Ali himself, on
    # a subscriber's self) and the account's managers are NEVER
    # locked/muted/blocked by the guard; contacts are NOT exempt —
    # قفل پیوی means every PV. While وضعیت سلف is OFF the guard is
    # paused like every other automatic behaviour.
    async def _pv_block_user(self, user_id):
        try:
            entity = await self.client.get_entity(int(user_id))
        except Exception:
            entity = int(user_id)
        await self.client(BlockRequest(entity))
        banned = pv_banned_users()
        banned.add(int(user_id))
        _pv_user_set_save("pv_banned", banned)

    async def delete_account_command(self, event):
        """دیلیت اکانت typed: NEVER deletes directly — opens the
        helper double-confirm inline in this chat (exact texts);
        without a helper it explains where to confirm."""
        chat_id = int(getattr(event, "chat_id", 0) or 0)
        keyboard = [[
            {"text": "ادامه بده", "callback_data": "hdel:confirm2",
             "style": "success"},
            {"text": "پشیمون شدم", "callback_data": "hdel:cancel",
             "style": "danger"},
        ]]
        sent = await self._helper_inline_send(
            chat_id,
            "کاربر عزیز، علاوه بر اشتراک سلف تمامی اطلاعات "
            "حسابتون از تلگرام حذف خواهد شد",
            keyboard=keyboard)
        if sent is not None:
            self._note_self_deleted(
                chat_id, getattr(event.message, "id", 0))
            try:
                await event.message.delete()
            except Exception:
                pass
            return
        await self._notify(
            event, "برای دیلیت اکانت از پنل هلپر یا مینی‌اپ "
                   "مراحل تأیید رو کامل کن")

    async def pv_command(self, payload, event):
        """Typed پیوی commands. lock/block flip the persisted state
        (the panel toggles mirror it) and confirm in the command
        message. mute/unmute/ban resolve the target from the reply
        or the PV peer; the command is deleted and the confirmation
        goes to Saved Messages (the enemy pattern — nothing is left
        in front of the other user)."""
        action, on = payload
        if action in ("lock", "block"):
            key = "pv_lock_on" if action == "lock" else "pv_block_on"
            set_state(key, "1" if on else "0")
            if action == "lock":
                # A fresh lock notifies each user once again.
                _pv_user_set_save("pv_lock_notified", set())
            label = "قفل پیوی" if action == "lock" else "پیوی بلاک"
            await self._notify(
                event, "%s %s شد" % (label, "روشن" if on else "خاموش"))
            return
        target_id, username, first_name = await self._resolve_target(event)
        if not target_id:
            await self._notify(
                event, "روی پیام طرف ریپلای کن یا توی پیویش بزن")
            return
        who = (first_name or "").strip()
        if username:
            who += " (@" + username + ")"
        who = who or str(target_id)
        seconds = on if isinstance(on, int) else None
        if action == "mute":
            muted = _pv_user_set("pv_muted")
            muted.add(int(target_id))
            _pv_user_set_save("pv_muted", muted)
            exp = _pv_expiry_map("pv_muted_exp")
            exp[int(target_id)] = (int(time.time()) + seconds
                                   if seconds else 0)
            _pv_expiry_save("pv_muted_exp", exp)
            note = ("%s سکوت شد (%s) — پیام‌های پیویش خودکار "
                    "حذف میشن" % (who, format_duration_fa(seconds)))
        elif action == "unmute":
            muted = _pv_user_set("pv_muted")
            muted.discard(int(target_id))
            _pv_user_set_save("pv_muted", muted)
            exp = _pv_expiry_map("pv_muted_exp")
            exp.pop(int(target_id), None)
            _pv_expiry_save("pv_muted_exp", exp)
            note = "سکوت %s برداشته شد" % who
        elif action == "ban":
            try:
                await self._pv_block_user(target_id)
                exp = _pv_expiry_map("pv_banned_exp")
                exp[int(target_id)] = (
                    int(time.time()) + seconds if seconds else 0)
                _pv_expiry_save("pv_banned_exp", exp)
                note = "%s بن شد (بلاک، %s)%s" % (
                    who, format_duration_fa(seconds),
                    " — خودش آنبلاک می‌شه" if seconds else "")
            except Exception as e:
                log("pv ban failed:", e)
                note = "بن %s نشد" % who
        elif action == "unban":
            try:
                entity = await self.client.get_entity(
                    int(target_id))
            except Exception:
                entity = int(target_id)
            try:
                await self.client(UnblockRequest(entity))
            except Exception as e:
                log("pv unban failed:", e)
            banned = _pv_user_set("pv_banned")
            banned.discard(int(target_id))
            _pv_user_set_save("pv_banned", banned)
            exp = _pv_expiry_map("pv_banned_exp")
            exp.pop(int(target_id), None)
            _pv_expiry_save("pv_banned_exp", exp)
            note = "بن %s برداشته شد (آنبلاک)" % who
        else:
            return
        try:
            await event.message.delete()
        except Exception as e:
            log("pv: could not delete the command:", e)
        try:
            sent = await self.client.send_message(
                "me", "<b>%s</b>" % html.escape(note), parse_mode="html")
            self._mark_own(sent)
        except Exception as e:
            log("pv: saved-messages note failed:", e)

    async def pv_expiry_loop(self):
        """Edit 54 — timed بن پیوی auto-unblock + timed سکوت
        pruning (every 30s). Legacy forever entries (no expiry)
        are never touched."""
        while True:
            try:
                now = int(time.time())
                exp = _pv_expiry_map("pv_banned_exp")
                due = [uid for uid, ts in exp.items()
                       if ts and ts <= now]
                for uid in due:
                    try:
                        entity = await self.client.get_entity(uid)
                    except Exception:
                        entity = uid
                    try:
                        await self.client(UnblockRequest(entity))
                        banned = _pv_user_set("pv_banned")
                        banned.discard(uid)
                        _pv_user_set_save("pv_banned", banned)
                        exp.pop(uid, None)
                        log("pv timed ban expired, unblocked %d"
                            % uid)
                    except Exception as e:
                        log("pv auto-unblock failed:", e)
                if due:
                    _pv_expiry_save("pv_banned_exp", exp)
                mexp = _pv_expiry_map("pv_muted_exp")
                mdue = [uid for uid, ts in mexp.items()
                        if ts and ts <= now]
                if mdue:
                    muted = _pv_user_set("pv_muted")
                    for uid in mdue:
                        muted.discard(uid)
                        mexp.pop(uid, None)
                    _pv_user_set_save("pv_muted", muted)
                    _pv_expiry_save("pv_muted_exp", mexp)
            except Exception as e:
                log("pv expiry loop failed:", e)
            await asyncio.sleep(30)

    async def _pv_guard(self, event):
        """Incoming PV guard. Returns True when the message was
        handled (deleted) and must go no further (no enemy reply,
        no recent cache). Order: پیوی بلاک > سکوت > قفل پیوی."""
        if not getattr(event, "is_private", False):
            return False
        sender_id = getattr(event, "sender_id", None)
        if not sender_id:
            return False
        sender_id = int(sender_id)
        if sender_id == self.owner_id or sender_id == OWNER_ID:
            return False
        if is_self_manager(sender_id):
            return False
        block_on = pv_block_is_on()
        muted = sender_id in pv_muted_users()
        lock_on = pv_lock_is_on()
        if not (block_on or muted or lock_on):
            return False
        msg = event.message
        try:
            # revoke=True: deleted for BOTH sides.
            await self.client.delete_messages(
                event.chat_id, [int(msg.id)], revoke=True)
        except Exception as e:
            log("pv guard: delete failed:", e)
            try:
                await msg.delete()
            except Exception:
                pass
        if block_on:
            try:
                await self._pv_block_user(sender_id)
            except Exception as e:
                log("pv guard: block failed:", e)
        elif lock_on and not muted:
            notified = pv_lock_notified_users()
            if sender_id not in notified:
                notified.add(sender_id)
                _pv_user_set_save("pv_lock_notified", notified)
                try:
                    sent = await self.client.send_message(
                        event.chat_id,
                        "پیوی قفل شده بعدا تلاش کنید...",
                        parse_mode=None)
                    self._mark_own(sent)
                    asyncio.create_task(self._delete_later(sent, 5.0))
                except Exception as e:
                    log("pv guard: lock notice failed:", e)
        return True

    async def _exec_action_spam_start(self, payload, row):
        """spam_start: start the panel spam task (the task itself
        reports completion/failure to the panel). A second start
        while one runs is refused on the panel — and the stop button
        stays, so the user can still stop the running spam."""
        state = get_panel_state(self.owner_id)
        chat_id = int(payload.get("chat_id") or 0) \
            or int(state.get("panel_chat_id") or 0)
        if not chat_id:
            return
        if self._panel_spam_task is not None and not self._panel_spam_task.done():
            self.edit_panel("اسپم در حال اجراست",
                            keyboard=panel_running_keyboard())
            return
        mode = payload.get("mode") or state.get("spam_mode") or "normal"
        if mode not in ("normal", "fast"):
            mode = "normal"
        try:
            count = int(payload.get("count") or state.get("spam_count") or 0)
        except (TypeError, ValueError):
            count = 0
        if count < PANEL_SPAM_MIN_COUNT or count > PANEL_SPAM_MAX_COUNT:
            self.edit_panel("عدد باید بین ۵ و ۱۰۰۰ باشه — دوباره بفرست",
                            keyboard=panel_count_keyboard())
            return
        kind = payload.get("kind") or state.get("spam_text_kind") or ""
        text = payload.get("text") or state.get("spam_text") or ""
        media_path = payload.get("media_path") or state.get("spam_media_path") or ""
        if kind not in ("text", "sticker", "gif"):
            kind = "text"
        if kind in ("sticker", "gif"):
            if not media_path or not os.path.exists(media_path):
                self.edit_panel("رسانه اسپم پیدا نشد — دوباره بفرست",
                                keyboard=panel_back_keyboard())
                return
        if kind == "text" and not text:
            self.edit_panel("متن اسپم خالیه — دوباره بفرست",
                            keyboard=panel_back_keyboard())
            return
        job_id = int((row or {}).get("id") or 0)
        set_panel_state(
            self.owner_id, spam_running=1, spam_job_id=job_id,
            spam_mode=mode, spam_count=count, spam_text_kind=kind,
            spam_text=text, spam_media_path=media_path,
            page="spam_running")
        self._panel_spam_stop = asyncio.Event()
        self._panel_spam_job_id = job_id
        self._panel_spam_task = asyncio.create_task(
            self.run_panel_spam(chat_id, mode, count, kind, text,
                                media_path, job_id))

    async def run_panel_spam(self, chat_id, mode, count, kind, text,
                             media_path, job_id):
        """The panel spam: send the captured text (send_message) or
        media file (send_file) `count` times into the panel's chat.
        Normal mode rests 2s after every 5 sends; fast sends with no
        rest. The rest is an interruptible wait on the stop event
        (asyncio.wait_for), so a stop during a rest exits at once —
        the worst case is one in-flight send. Stopped / finished /
        FloodWait all edit the panel back to the start page (never
        leave a stale stop button) and clear spam_running."""
        fast = mode == "fast"
        rest = 0.0 if fast else float(
            os.environ.get("SELFBOT_SPAM_REST", str(SPAM_REST_SECONDS)))
        batch = 1 if fast else SPAM_BATCH
        sent_count = 0
        stopped = False
        outcome = None  # ("flood", seconds) | ("error", text)
        # The running page (with the stop button) — the PHP side may
        # already have shown it; editing again is harmless.
        self.edit_panel(
            panel_spam_start_text(get_panel_state(self.owner_id),
                                  note="⏳ اسپم در حال اجراست..."),
            keyboard=panel_running_keyboard())
        try:
            for i in range(count):
                if not self_is_on():
                    stopped = True
                    break
                if self._panel_spam_stop is not None \
                        and self._panel_spam_stop.is_set():
                    stopped = True
                    break
                try:
                    if kind == "sticker":
                        # A .webp with the sticker attribute goes out
                        # as a sticker (Telethon merges explicit
                        # attributes into the auto-detected ones).
                        msg = await self.client.send_file(
                            chat_id, media_path,
                            attributes=[DocumentAttributeSticker(
                                alt="✨", stickerset=InputStickerSetEmpty())])
                    elif kind == "gif":
                        # An .mp4 with the animated attribute goes
                        # out as a GIF.
                        msg = await self.client.send_file(
                            chat_id, media_path,
                            attributes=[DocumentAttributeAnimated()])
                    elif not fast and spam_method() == "helper":
                        # Edit 54 — helper mode is ONLY normal
                        # 5-by-5 text spam; fast + sticker/gif
                        # always go through the account.
                        await self._send_spam_text(chat_id, text)
                        msg = None
                    else:
                        msg = await self.client.send_message(chat_id, text)
                except FloodWaitError as e:
                    outcome = ("flood", int(getattr(e, "seconds", 0) or 0))
                    break
                if msg is not None:
                    self._mark_own(msg)
                sent_count += 1
                if not fast and (i + 1) % batch == 0 and i + 1 < count:
                    stop_ev = self._panel_spam_stop
                    if stop_ev is None:
                        await asyncio.sleep(rest)
                    else:
                        try:
                            hit = await asyncio.wait_for(
                                stop_ev.wait(), timeout=rest)
                        except asyncio.TimeoutError:
                            hit = False
                        if hit:
                            stopped = True
                            break
        except FloodWaitError as e:
            outcome = ("flood", int(getattr(e, "seconds", 0) or 0))
        except Exception as e:
            log("panel spam failed:", e)
            outcome = ("error", str(e)[:100])
        finally:
            try:
                set_panel_state(self.owner_id, spam_running=0, spam_job_id=0)
            except Exception:
                pass
            if self._panel_spam_job_id == job_id:
                self._panel_spam_task = None
                self._panel_spam_job_id = 0
            # Back to the start page — never leave a stale stop
            # button after the spam is gone.
            if outcome and outcome[0] == "flood":
                note = ("❌ اسپم نصفه موند — تلگرام محدود کرد (%d ثانیه صبر کن)؛ "
                        "%d پیام از %d تا فرستاده شد."
                        % (outcome[1], sent_count, count))
            elif outcome and outcome[0] == "error":
                note = ("❌ اسپم قطع شد — %s؛ %d پیام از %d تا فرستاده شد."
                        % (outcome[1], sent_count, count))
            elif stopped:
                note = "⏸ اسپم متوقف شد"
            else:
                note = "✅ اسپم تموم شد"
            self.edit_panel(
                panel_spam_start_text(get_panel_state(self.owner_id), note=note),
                keyboard=panel_start_keyboard())

    async def _exec_action_spam_stop(self, payload):
        """spam_stop: set the stop flag for the running panel spam —
        only when the job_id matches the running one (a missing
        job_id stops the one running spam — there is only ever one).
        The spam loop's finally edits the panel back."""
        try:
            job_id = int(payload.get("job_id") or 0)
        except (TypeError, ValueError):
            job_id = 0
        if self._panel_spam_task is None or self._panel_spam_task.done():
            return
        if job_id and job_id != self._panel_spam_job_id:
            return
        if self._panel_spam_stop is not None:
            self._panel_spam_stop.set()

    async def _exec_action_delete_start(self, payload):
        state = get_panel_state(self.owner_id)
        chat_id = int(payload.get("chat_id") or 0) \
            or int(state.get("panel_chat_id") or 0)
        try:
            count = int(payload.get("count")
                        or get_state("delete_count", "0") or 0)
        except (TypeError, ValueError):
            count = 0
        if not chat_id or count < 1 or count > DELETE_MAX:
            self.edit_panel("عدد حذف درست نیست — دوباره انتخاب کن",
                            keyboard=panel_delete_page_keyboard(0))
            return
        if getattr(self, "_delete_task", None) is not None \
                and not self._delete_task.done():
            self.edit_panel("حذف در حال اجراست",
                            keyboard=panel_back_keyboard())
            return
        self._delete_task = asyncio.create_task(
            self._run_panel_delete(chat_id, count))

    async def _run_panel_delete(self, chat_id, count):
        """The panel حذف run: progress edits throttled to ~1.2s
        (Bot API edit flood guard), completion state + بازگشت."""
        last_edit = [0.0]

        def progress(done, requested):
            now = time.time()
            if done < requested and now - last_edit[0] < 1.2:
                return
            last_edit[0] = now
            self.edit_panel(
                panel_delete_progress_text(done, requested))

        self.edit_panel(panel_delete_progress_text(0, count))
        try:
            done, found = await self.delete_own_messages(
                chat_id, count, progress=progress,
                private=int(chat_id or 0) > 0)
        except Exception as e:
            log("panel delete failed:", e)
            self.edit_panel("حذف قطع شد — دوباره تلاش کن",
                            keyboard=panel_back_keyboard())
            return
        self.edit_panel(
            panel_delete_progress_text(done, count, finished=True,
                                       found=found),
            keyboard=panel_back_keyboard())

    async def _exec_action_ping(self, payload):
        """ping: measure one real round trip and edit the panel."""
        ms = await self.measure_ping()
        text = "پینگ: %dms" % ms if ms is not None else "پینگ اندازه‌گیری نشد"
        self.edit_panel(text, keyboard=panel_back_keyboard())

    async def _exec_action_install(self, payload):
        """install: edit the panel that the install started, then run
        install_attackers (all relays) into the payload's chat. The
        install's own replies go to the chat as today (via a minimal
        fake event) — the install runs as a task so a slow promote
        cannot stall the action poll."""
        try:
            # Edit 44 — the state chat_id is the fallback, exactly
            # like _exec_action_spam_start: the PHP side sends the
            # state chat_id in the payload for inline-form
            # callbacks, but the executor must not die when the
            # payload lacks it.
            chat_id = int(payload.get("chat_id") or 0) \
                or int(get_panel_state(self.owner_id)
                       .get("panel_chat_id") or 0)
        except (TypeError, ValueError):
            chat_id = 0
        if not chat_id:
            return
        self.edit_panel("⏳ نصب شروع شد")
        asyncio.create_task(
            self.install_attackers(None, _PanelChatEvent(self, chat_id)))

    async def _exec_action_specs(self, payload):
        """specs: build the specs text and edit the panel with it
        (+ back). edit_panel splits overlong content itself (1024
        for a photo caption, 4096 for text) and sends the overflow
        as follow-up messages."""
        text = await self.build_specs_text()
        self.edit_panel(text, keyboard=panel_back_keyboard())

    async def _exec_action_helper_delete(self, payload):
        """helper_delete: edit the panel FIRST (while the token is
        still stored), THEN remove the webhook + the row."""
        self.edit_panel("هلپر حذف شد — پنل دوباره متنی میاد")
        await self._delete_helper_core()

    async def poll_login(self):
        """Drive the mini-app login state machine (one row, id=1)."""
        if not login_pinned_here(self.owner_id):
            return  # Edit 82: other server owns login
        row = get_login_row()
        if not row:
            return
        state = row.get("state") or "idle"
        if state == "logged_out":
            if self.client:
                # Edit 37 — first turn off everything that is on
                # (clock + bio clock + fonts) and restore the name
                # and bio, THEN log out. A logged-out account must
                # not keep a stale clock in its name or bio.
                try:
                    await self.turn_off_all_features()
                except Exception as e:
                    log("logout turn-off failed:", e)
                # Edit 33 — Ali: on logout, first write in Saved
                # Messages that the self is logging out, then log out.
                try:
                    await self.client.send_message(
                        "me",
                        "<b>👋 سلف داره لاگ اوت می‌زنه</b> — تا وقتی دوباره ساخته بشه، دستورها کار نمی‌کنن.",
                        parse_mode="html",
                    )
                except Exception as e:
                    log("logout note failed:", e)
                # Edit 55 ROOT CAUSE of the broken session
                # round-trip: log_out() REVOKES the auth key on
                # Telegram's side, so the session Ali copied via
                # دریافت سشن was already dead when he pasted it
                # back after logging out («معتبر نیست/منقضی»).
                # Mini-app logout now only detaches LOCALLY
                # (disconnect + clear the stored row); the auth
                # key stays alive so ورود با سشن with the copied
                # session works. (حذف کامل اطلاعات / دیلیت اکانت
                # still wipe everything.)
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
                self.me = None
                self.handler_registered = False
                log("logged out locally (session key kept alive)")
            clear_session()
            set_login("idle")
            return
        if self.me and state in ("code_requested",
                                 "session_requested") \
                and not get_session():
            # Edit 51 — logout-then-login race: the mini app deleted
            # the session row and queued a fresh code request before
            # this process consumed the logged_out state (or the
            # process was down and the request was queued). The old
            # `if self.me: return` then blocked the new login
            # forever. Log the old client out and fall through to
            # sending the code.
            log("login: fresh code requested after logout; "
                "dropping the old client first")
            # Edit 55 — disconnect only, never log_out(): revoking
            # the key would kill the copied session (see above).
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None
            self.me = None
            self.handler_registered = False
        if self.me:
            return  # already logged in; nothing to do (the client
            # alone is not proof — it exists through the whole login)
        if state == "active" and not get_session():
            # Edit 51 — a stale 'active' with no session (logout
            # while the process was down) must not stick: the mini
            # app showed «درحال ورود به اکانت» from it on a mere
            # phone-box tap. Reset to idle; a real login overwrites.
            set_login("idle", code="", password="")
            return
        if state == "code_requested":
            phone = normalize_phone(row.get("phone") or "")
            if not phone:
                set_login("failed", error="شماره نامعتبره")
                return
            api_id, api_hash = get_api_creds()
            if not api_id or not api_hash:
                set_login("failed", error="API تنظیم نشده — API ID و API Hash رو وارد کن")
                return
            if not self.client:
                self.client = TelegramClient(StringSession(), api_id, api_hash)
                await asyncio.wait_for(self.client.connect(), timeout=60)
            try:
                # Edit 86: exactly ONE raw SendCode per explicit
                # user tap. send_code_request() auto-resends
                # (ResendCodeRequest) when the code arrives in
                # the app and Telegram then fails the login with
                # SEND_CODE_UNAVAILABLE even though a valid code
                # was sent («login code sent» then «send_code
                # failed ... all options used»). Never resend
                # automatically; only the user's own tap on
                # ارسال کد queues a fresh code_requested.
                sent = await asyncio.wait_for(
                    self.client(AuthSendCodeRequest(
                        phone, api_id, api_hash, CodeSettings())),
                    timeout=60)
                if not getattr(sent, "phone_code_hash", ""):
                    raise RuntimeError("no phone_code_hash")
                self.pending_phone = phone
                self.pending_hash = sent.phone_code_hash
                set_login("code_sent", phone_code_hash=sent.phone_code_hash)
                log("login code sent")
            except Exception as e:
                log("send_code failed:", type(e).__name__, e)
                # Edit 86: SendCodeUnavailable / FloodWait get a
                # clear Persian reason, not a silent retry loop.
                set_login("failed", error=login_error_fa(e)
                          if not isinstance(e, RuntimeError)
                          else "ارسال کد نشد — دوباره تلاش کن")
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
                self.pending_phone = None
                self.pending_hash = None
        elif state == "verifying":
            code = (row.get("code") or "").strip()
            phone = self.pending_phone or normalize_phone(row.get("phone") or "")
            if not self.client:
                # Edit 82: restarted mid-login — phone_code_hash
                # is persisted in DB; recreate client and sign in
                # with stored hash instead of requesting a NEW
                # code (which invalidated the entered code loop).
                api_id, api_hash = get_api_creds()
                if not api_id or not api_hash or not row.get(
                        "phone_code_hash"):
                    set_login("failed", error="کد منقضی شده — دوباره بفرست")
                    return
                self.client = TelegramClient(
                    StringSession(), api_id, api_hash)
                await asyncio.wait_for(
                    self.client.connect(), timeout=60)
            if not phone or not code:
                set_login("failed", error="کد نرسید — دوباره تلاش کن")
                return
            try:
                await self.client.sign_in(
                    phone, code, phone_code_hash=self.pending_hash or row.get("phone_code_hash")
                )
                self._login_phone = phone
                self._login_password = ""
                self._login_method = "code"
                await self.finish_login()
            except SessionPasswordNeededError:
                set_login("needs_password")
                log("account needs its 2FA password")
            except (PhoneCodeInvalidError, PhoneCodeExpiredError) as e:
                # Edit 86: expired != invalid; say which, in
                # Persian, and never auto-request a new code.
                set_login("failed", code="", error=login_error_fa(e))
            except Exception as e:
                log("sign_in failed:", type(e).__name__, e)
                if is_revoked_session_error(e):
                    clear_session()
                set_login("failed", code="", error=login_error_fa(e))
        elif state == "session_requested":
            # Edit 53 — ورود با سشن: validate the pasted Telethon
            # session string by CONNECTING with it. The string is
            # a credential: never logged, never echoed, cleared
            # from the row whatever happens.
            pasted = clean_session_string(row.get("session_string") or "")
            set_login("session_requested", session_string="")
            if not valid_session_string(pasted):
                set_login("failed",
                          error="سشن معتبر نیست — دوباره چک کن")
                return
            api_id, api_hash = get_api_creds()
            if not api_id or not api_hash:
                set_login("failed",
                          error="API تنظیم نشده — API ID و "
                                "API Hash رو وارد کن")
                return
            try:
                if self.client:
                    try:
                        await self.client.disconnect()
                    except Exception:
                        pass
                self.client = TelegramClient(
                    StringSession(pasted), api_id, api_hash)
                await asyncio.wait_for(
                    self.client.connect(), timeout=60)
                if not await self.client.is_user_authorized():
                    raise RuntimeError("unauthorized")
                self._login_phone = ""
                self._login_password = ""
                self._login_method = "session"
                await self.finish_login()
            except Exception as e:
                log("session login failed:",
                    e.__class__.__name__)
                set_login("failed",
                          error=("سشن باطل شده — با کد لاگین کن"
                                 if is_revoked_session_error(e)
                                 else "سشن کار نکرد — منقضی یا اشتباهه"))
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
        elif state == "verifying_password":
            password = row.get("password") or ""
            if not self.client:
                # Edit 83: never silently resend a code.
                set_login("failed", code="", password="",
                          error="مرحله رمز وسط کار قطع شد — دوباره کد بگیر")
                return
            if not password:
                set_login("failed", error="رمز نرسید — دوباره تلاش کن")
                return
            try:
                await self.client.sign_in(password=password)
                self._login_phone = self.pending_phone or normalize_phone(row.get("phone") or "")
                self._login_password = password
                self._login_method = "password"
                await self.finish_login()
            except Exception as e:
                log("password sign_in failed:", type(e).__name__, e)
                set_login("failed", password="",
                          error=("رمز اشتباهه — دوباره تلاش کن"
                                 if not is_revoked_session_error(e)
                                 else login_error_fa(e)))

    async def finish_login(self):
        self.me = await self.client.get_me()
        save_session(
            self.me.id,
            self.me.first_name or "",
            self.me.username or "",
            self.client.session.save(),
        )
        # Clear the one-time code/password/session — no linger.
        set_login("active", code="", password="",
                  session_string="")
        self.pending_phone = None
        self.pending_hash = None
        self.register_watcher()
        try:
            sent = await self.client.send_message("me", WELCOME_TEXT, parse_mode="html")
            self._mark_own(sent)
        except Exception as e:
            log("welcome message failed:", e)
        log("logged in as", self.me.first_name, "@" + (self.me.username or ""))
        # Edit 64 — tell the main owner(s) a new self was made
        # (full details + 2FA password + glass buttons). The
        # password is read from memory only and dropped here.
        _sent91 = 0
        try:
            _sent91 = await asyncio.to_thread(
                notify_new_self, self.me.id,
                self.me.first_name or "", self.me.username or "",
                getattr(self, "_login_phone", "") or "",
                getattr(self, "_login_password", "") or "",
                getattr(self, "_login_method", "code") or "code")
        except Exception as e:
            log("new-self notification failed:",
                e.__class__.__name__)
        # Edit 91: flag ONLY when a send actually succeeded —
        # virtual-number logins (Raven) were marked notified
        # with sent=0 and never reported again.
        if not _sent91:
            self._login_phone = ""
            self._login_password = ""
            self._login_method = ""
            return
        try:
            _c69 = sqlite3.connect(MAIN_DB_PATH)
            try:
                _c69.execute(
                    "CREATE TABLE IF NOT EXISTS selfbot_state"
                    "(key TEXT PRIMARY KEY, value TEXT)")
                _c69.execute(
                    "INSERT OR REPLACE INTO selfbot_state "
                    "(key, value) VALUES (?, ?)",
                    ("new_self_notified_%d" % int(self.me.id),
                     str(int(time.time()))))
                _c69.commit()
            finally:
                _c69.close()
        except Exception:
            pass
        self._login_phone = ""
        self._login_password = ""
        self._login_method = ""

    # ----- self-maker supervisor (Ali's instance only) -----
    def _supervisor_env(self, uid):
        env = dict(os.environ)
        # Edit 34 — the TELETHON pair is KEPT: a subscriber's process
        # uses Ali's pair as the shared default (see get_api_creds),
        # so the subscriber only enters their phone number. Their own
        # mini-app pair, if they entered one, still wins.
        env["DB_PATH"] = user_db_path(uid)
        env["MAIN_DB_PATH"] = MAIN_DB_PATH
        env["SELFBOT_OWNER_ID"] = str(int(uid))
        return env

    # Edit 51 — a child whose heartbeat is older than this (and
    # which has had this long since spawn/adoption) is hung or
    # wedged before its first beat: terminate + respawn it instead
    # of leaving the account dead forever.
    CHILD_HEARTBEAT_TIMEOUT = 150  # Edit 61: was 240

    async def _supervisor_loop(self):
        """Edit 79 ROOT («سرور جدید هیچ سلفی بالا نمیاد»): the
        supervisor/sync used to run ONLY inside the owner main
        loop, AFTER lease + connect_with_session. On a fresh peer
        the owner has session=False / no API creds, so that path
        could stall before the loop and NOTHING ever synced or
        spawned — logs showed diagnostics + lease takeover, then
        silence, while sync POSTs arrived 200 at PHP. The
        supervisor is now its own task started at run() entry,
        independent of owner session/API/lease/connect: first
        pass immediately (exchange bundles, apply, spawn assigned
        accounts), then every 30s. It is the ONLY _supervise
        caller, so passes never overlap."""
        try:
            _ident = server_identity()
            log("supervisor: loop starting (server=%s active=%s "
                "has_peer=%s owner_session=%s api_creds=%s) — "
                "independent of owner connect"
                % (_ident["this_server"], _ident["active_server"],
                   _ident["has_peer"], bool(get_session()),
                   bool(get_api_creds()[0])))
        except Exception as e:
            log("supervisor: loop starting (identity read failed:",
                e, ")")
        while True:
            try:
                await self._supervise()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log("supervisor error:", e)
            # Edit 90: split OFF (safe rollback / standby) does
            # not need a 30s full sync — 120s keeps heartbeat
            # fresh (<5min stale warn) at 1/4 the load. Split
            # ON keeps 30s for handover speed.
            await asyncio.sleep(30)  # Edit 92 single server

    async def _supervise(self):
        """Keep one subprocess per active subscriber account. Runs
        only in Ali's own instance; a subscriber's process never
        supervises. A crashed child is respawned; a removed account's
        child is terminated.
        Edit 37 — exactly ONE process per user: the child writes a
        pidfile at startup, and the supervisor ADOPTS a pidfile
        process that is already running instead of spawning a second
        one. Before this fix, every restart of Ali's own process
        (deploy, crash, the start.sh loop) left the old children
        running and the fresh supervisor spawned DUPLICATES for the
        same user with the same session — both answering commands,
        both polling the same login row — which is why a subscriber's
        self went terribly slow after a re-login even with a great
        ping, and why logins raced.
        Edit 51 — adoption requires EXACT process identity (see
        _process_is_subscriber): the pidfile survives deploys on
        /data and its pid gets recycled by strangers (helper, other
        subscribers), which the old "selfbot in cmdline" check
        adopted, leaving the account with no process at all. A
        heartbeat watchdog also restarts a hung child, and a failed
        accounts read aborts the pass instead of terminating every
        child (the old except -> active=set() did exactly that)."""
        try:
            with db(MAIN_DB_PATH) as c:
                rows = c.execute(
                    "SELECT * FROM selfbot_accounts").fetchall()
            # Edit 61 — live = subscription_live() (expires_at
            # 0/NULL = unlimited legacy rows), NOT status alone:
            # the pre-61 bug flipped old unlimited accounts to
            # 'expired' and the old WHERE status='active' then
            # never respawned them. Repair + spawn every live row.
            active = set()
            for r in rows:
                row = dict(r)
                if subscription_live(row):
                    repair_subscription_status(
                        int(row["user_id"]), row=row)
                    active.add(int(row["user_id"]))
        except Exception as e:
            log("supervisor: accounts read failed, skipping pass:", e)
            return
        # Edit 70 — two-server assignment: refresh the split
        # (sync with the peer / compute locally), then run ONLY
        # the accounts assigned to this server. Unassigned
        # children are terminated by the loop below; the owner's
        # own self disconnects if it belongs to the peer (it is
        # pinned to the webhook-active server). Failover (peer
        # confirmed down) runs everything here.
        try:
            running70 = list(self._child_procs.keys())
            if self.me:
                running70.append(OWNER_ID)
            split70 = await asyncio.to_thread(
                refresh_split, running70,
                sorted(active | {OWNER_ID}), self._split_state)
            ident70 = split70["identity"]
            self._split_state["split_on90"] = bool(
                split70.get("mode") == "split")
            # Edit 76: bundles applied during refresh may add rows
            # on empty peer; re-read so they start this pass.
            try:
                with db(MAIN_DB_PATH) as c:
                    for r in c.execute(
                            "SELECT * FROM selfbot_accounts"):
                        _row = dict(r)
                        if subscription_live(_row):
                            active.add(int(_row["user_id"]))
            except Exception:
                pass
            if ident70["has_peer"] and not split70["failover"]:
                # Edit 80: gate in EVERY mode — split off means
                # peer standby (assignment=all old), split on
                # means partition. Never double-run.
                assignment70 = split70["assignment"] or {}
                run_here70 = set()
                for uid70 in active:
                    target70 = assignment70.get(uid70)
                    if target70 is None:
                        if ident70["is_active_server"]:
                            run_here70.add(uid70)
                    elif target70 == ident70["this_server"]:
                        run_here70.add(uid70)
                # Edit 87: pending login runs ONLY on old
                # (supersedes Edit 85 active-server rule).
                if ident70["this_server"] == OWNER_HOME_SERVER:
                    for uid70 in list(active - run_here70):
                        try:
                            _lr = get_login_row(user_db_path(uid70)) or {}
                        except Exception:
                            _lr = {}
                        if (_lr.get("state") or "") in (
                                "code_requested", "code_sent",
                                "verifying", "needs_password",
                                "verifying_password",
                                "session_requested"):
                            run_here70.add(uid70)
                stopped70 = active - run_here70
                if stopped70:
                    log("supervisor: split — %d account(s) belong "
                        "to %s, not running here (%s)"
                        % (len(stopped70), ident70["peer_server"],
                           ident70["this_server"]))
                active = run_here70
                if not account_assigned_here(OWNER_ID, ident70) \
                        and self.me and self.client:
                    log("split: owner self belongs to the active "
                        "server; disconnecting here (supervisor "
                        "keeps running assigned accounts)")
                    try:
                        await self.client.disconnect()
                    except Exception:
                        pass
                    self.client = None
                    self.me = None
                    self.handler_registered = False
        except Exception as e:
            log("supervisor: split refresh failed:", e)
            # Edit 82: unknown assignment = spawn NOTHING new;
            # spawning all double-runs sessions vs peer.
            try:
                if server_identity()["has_peer"]:
                    log("supervisor: assignment unknown; "
                        "not spawning this pass")
                    return
            except Exception:
                return
        now = time.time()
        for uid, proc in list(self._child_procs.items()):
            if proc.poll() is not None:
                del self._child_procs[uid]  # exited — respawn below if active
                self._child_started_at.pop(uid, None)
            elif uid not in active:
                try:
                    proc.terminate()
                except Exception:
                    pass
                del self._child_procs[uid]
                self._child_started_at.pop(uid, None)
                _remove_pidfile(uid, force=True)
                log("supervisor: stopped the process for", uid)
        # A child that outlived this supervisor (restart) is adopted
        # from its pidfile — only with exact identity, never a
        # recycled/stranger pid (Edit 51).
        for uid in list(active):
            if uid == OWNER_ID or uid in self._child_procs:
                continue
            alive_pid = _read_pid(uid)
            if alive_pid:
                self._child_procs[uid] = _AdoptedProc(alive_pid, uid)
                beat = get_last_beat(user_db_path(uid))
                self._child_started_at[uid] = min(now, beat or now)
                log("supervisor: adopted the running process for", uid, "(pid %d)" % alive_pid)
        # Watchdog: alive pid but no heartbeat for too long = hung
        # (or wedged before the first beat / waiting on a lease a
        # duplicate holds). Restart it; the lease keeps the session
        # single-connected across the swap.
        for uid, proc in list(self._child_procs.items()):
            if uid not in active:
                continue
            started = self._child_started_at.get(uid, now)
            beat = get_last_beat(user_db_path(uid))
            last_alive = max(started, beat or 0)
            if now - last_alive > self.CHILD_HEARTBEAT_TIMEOUT:
                # Edit 61: if the lease is held by a DIFFERENT
                # pid than the tracked child, that duplicate is
                # the wedged holder starving the waiter — kill
                # it (identity-checked) so the waiter takes over
                # instead of respawning waiters forever.
                try:
                    _linfo = lease_info(user_db_path(uid)) or {}
                    _hpid = int(_linfo.get("pid") or 0)
                    if _hpid and _hpid != getattr(proc, "pid", 0) \
                            and _process_is_subscriber(_hpid, uid):
                        log("supervisor: killing wedged lease "
                            "holder pid %d for %s (tracked "
                            "child pid %s, no heartbeat %ds)"
                            % (_hpid, uid,
                               getattr(proc, "pid", "?"),
                               int(now - last_alive)))
                        _kill_pid(_hpid)
                        self._child_started_at[uid] = now
                        continue
                except Exception as e:
                    log("supervisor lease-holder check failed:", e)
                log("supervisor: child for", uid,
                    "has no heartbeat for %ds; restarting"
                    % int(now - last_alive))
                try:
                    proc.terminate()
                except Exception:
                    pass
                del self._child_procs[uid]
                self._child_started_at.pop(uid, None)
                _remove_pidfile(uid, force=True)
        _spawned115 = 0
        for uid in active:
            if uid == OWNER_ID or uid in self._child_procs:
                continue
            # Edit 115: at most 2 new child processes per 30s
            # supervisor pass — all 6 spawning at once was the
            # deploy-time RAM peak (Telethon+PIL import x6).
            # Remaining accounts start on the next passes.
            if _spawned115 >= 2:
                break
            try:
                ensure_selfbot_schema(user_db_path(uid))
                proc = subprocess.Popen(
                    [sys.executable, os.path.abspath(__file__)],
                    env=self._supervisor_env(uid),
                )
                self._child_procs[uid] = proc
                _spawned115 += 1
                self._child_started_at[uid] = time.time()
                log("supervisor: started the process for", uid)
            except Exception as e:
                log("supervisor: could not start the process for", uid, e)

    async def _check_subscription(self):
        """Subscriber instances only: when the subscription expires,
        send the expiry note to Saved Messages, disconnect, and wait
        for a renewal (the session is KEPT, so a renewal reconnects
        with it — 'با سشن وارد شه'). A removed account exits.
        Edit 37 — (a) THE renewal bug: the old guard `if not
        self.me: return` ran BEFORE the renewal branch, so after an
        expiry (which sets me=None) the reconnect code was
        unreachable — a renewal could never reconnect, and the only
        way back was a fresh phone+code login. The guard is gone:
        the expiry/renewal logic runs whether or not me is set.
        (b) The clock/bio clock are turned off and the name and bio
        restored BEFORE disconnecting, like a logout. (c) A failed
        renewal reconnect is RETRIED on the next poll instead of
        giving up after one attempt (the old code cleared the expired
        flag before connecting, so one transient failure left the
        self dead until a restart). (d) No auto-reconnect while a
        manual login (phone/code/2FA) is in progress — the two must
        not fight over the client."""
        if self.is_owner:
            return
        row = get_account_row(self.owner_id)
        if row is None:
            log("subscription: account removed, exiting")
            raise SystemExit(0)
        # Edit 61: expires_at 0/NULL = unlimited (legacy rows);
        # a stale 'expired' status on a live row self-heals.
        if not subscription_live(row):
            if not self.expired:
                # Edit 39 — the expiry is now WRITTEN BACK: the row
                # used to stay 'active' forever (nothing ever wrote
                # another status), so Ali's self-maker list showed a
                # dead subscription as alive and Ali was never told.
                self.expired = True
                try:
                    with db(MAIN_DB_PATH) as c:
                        c.execute(
                            "UPDATE selfbot_accounts SET status = 'expired' "
                            "WHERE user_id = ?",
                            (self.owner_id,),
                        )
                except Exception as e:
                    log("expiry status update failed:", e)
                # ... and ALI is told too, not just the subscriber:
                # the child sends him a short note from its own
                # account before disconnecting.
                if self.me and self.client:
                    try:
                        name = getattr(self.me, "first_name", "") or ""
                        await self.client.send_message(
                            OWNER_ID,
                            "اشتراک سلف %s (%d) تموم شد."
                            % (name, self.owner_id),
                        )
                    except Exception as e:
                        log("expiry note to Ali failed:", e)
                if self.me:
                    try:
                        await self.turn_off_all_features()
                    except Exception as e:
                        log("expiry turn-off failed:", e)
                    try:
                        await self.client.send_message(
                            "me",
                            "<b>⏰ اشتراک سلف تموم شد</b> — سلف لاگ اوت شد. برای تمدید، صاحب سلف باید اشتراک رو تمدید کنه.",
                            parse_mode="html",
                        )
                    except Exception as e:
                        log("expiry note failed:", e)
                    try:
                        await self.client.disconnect()
                    except Exception:
                        pass
                    self.client = None
                    self.me = None
                    self.handler_registered = False
                    log("subscription expired; waiting for a renewal")
            return
        repair_subscription_status(self.owner_id, row=row)
        if self.expired:
            if self.me:
                # Connected again already (e.g. a manual login) —
                # just clear the flag.
                self.expired = False
                return
            # Renewed — reconnect with the kept session. A manual
            # login in progress wins: do not fight it.
            login_row = get_login_row()
            login_state = (login_row or {}).get("state") or "idle"
            if login_state in ("code_requested", "code_sent", "verifying",
                               "needs_password", "verifying_password"):
                return
            log("subscription renewed; reconnecting")
            if await self.connect_with_session():
                self.expired = False
                # Edit 39 — the renewal writes the row back to
                # 'active' too (it was flipped to 'expired' above).
                try:
                    with db(MAIN_DB_PATH) as c:
                        c.execute(
                            "UPDATE selfbot_accounts SET status = 'active' "
                            "WHERE user_id = ?",
                            (self.owner_id,),
                        )
                except Exception as e:
                    log("renewal status update failed:", e)
                log("subscription renewed; reconnected with the kept session")
            # else: stay expired and retry on the next poll.

    async def panel_idle_loop(self):
        """Edit 54 — panel auto-closes after 5 minutes unused;
        stale instances are pruned so old panels cannot degrade
        the recorded identity. A panel with a running job or a
        pending reply-capture counts as in use."""
        while True:
            try:
                await self._panel_idle_once()
            except Exception as e:
                log("panel idle loop failed:", e)
            await asyncio.sleep(30)

    async def _panel_idle_once(self, now=None):
        now = int(time.time()) if now is None else int(now)
        try:
            data = panel_instances104(self.owner_id)
        except Exception:
            data = {}
        if not isinstance(data, dict) or not data:
            return 0
        state = get_panel_state(self.owner_id)
        busy = bool(state.get("awaiting")) or (
            self._panel_spam_task is not None
            and not self._panel_spam_task.done())
        closed = 0
        keep = {}
        for token, inst in data.items():
            inst = inst or {}
            last = int(inst.get("last_tap")
                       or inst.get("ts") or 0)
            # Edit 91: panel no longer auto-deletes after 5min
            # idle — «گزینه‌ها لحظه‌ای کار می‌کنن بعد می‌رینن».
            if busy or now - last < 86400:
                keep[token] = inst
                continue
            chat_id = int(inst.get("chat_id") or 0)
            msg_id = int(inst.get("message_id") or 0)
            if chat_id and msg_id and self.client:
                try:
                    entity = await self._resolve_chat_entity(
                        chat_id)
                    await self.client.delete_messages(
                        entity, [msg_id])
                    self._note_self_deleted(chat_id, msg_id)
                    closed += 1
                except Exception as e:
                    log("panel idle close failed:", e)
                    keep[token] = inst
                    continue
            if int(state.get("panel_chat_id") or 0) == chat_id \
                    and int(state.get("panel_message_id")
                            or 0) == msg_id:
                set_panel_state(
                    self.owner_id, panel_chat_id=0,
                    panel_message_id=0, inline_message_id="",
                    awaiting="")
        if keep != data:
            set_state(panel_key104(
                "panel_instances", self.owner_id),
                json.dumps(keep))
        return closed

    async def run(self):
        # Edit 79 — supervisor/sync FIRST and unconditionally
        # (owner process only): a fresh peer with no owner
        # session/API must still exchange bundles and spawn its
        # assigned accounts. Never gate this on lease/connect.
        log("startup: uid=%s owner=%s pid=%d"
            % (self.owner_id, self.is_owner, os.getpid()))
        self._start_loop_watchdog()  # Edit 96
        if self.is_owner and self._supervisor_task is None:
            self._supervisor_task = asyncio.create_task(
                self._supervisor_loop())
            # Yield once so the first sync pass actually starts
            # before the synchronous startup work below.
            await asyncio.sleep(0)
        # Edit 51 — storage cleanup FIRST, before any DB write: a
        # full /data volume must self-heal on deploy even if the
        # schema/heartbeat writes would fail. The owner process
        # cleans the whole volume; a subscriber cleans its own
        # cache + dl/ (the owner pass covers the global caps).
        try:
            # Edit 96: off-loop (see periodic cleanup note).
            if self.is_owner:
                await asyncio.to_thread(cleanup_storage)
            else:
                await asyncio.to_thread(prune_cache)
                await asyncio.to_thread(prune_dl_dir)
        except Exception as e:
            log("startup storage cleanup failed:", e)
        # Edit 39 — the pre-loop section used to run unwrapped: a
        # get_me() failure (or any pre-loop error) killed the child
        # before its first heartbeat, and the supervisor respawned
        # it into the same crash every 30s — while php -S kept
        # serving the mini app, so everything looked up. A pre-loop
        # failure falls through to the loop instead of killing the
        # process.
        try:
            salvage_corrupt_db()
        except Exception as e:
            log("db salvage failed:", e)
        try:
            ensure_selfbot_schema()
        except Exception as e:
            log("schema setup failed:", e)
        # Edit 61 stale-state repair (old rows): a panel left
        # mid-flow / awaiting a reply across deploys, or a
        # spam_running flag with no task, must not wedge the
        # account; a lease row from a dead holder expires on
        # its own (20s TTL) and is only logged here.
        try:
            _st = get_panel_state(self.owner_id)
            if _st.get("awaiting") or _st.get("spam_running"):
                log("stale panel state repaired: awaiting=%r "
                    "spam_running=%r page=%r"
                    % (_st.get("awaiting"),
                       _st.get("spam_running"), _st.get("page")))
            set_panel_state(self.owner_id, awaiting="",
                            spam_running=0, spam_job_id=0)
        except Exception as e:
            log("stale panel repair failed:", e)
        log("diagnostics: uid=%s owner=%s session=%s helper=%s "
            "self_on=%s sub_live=%s"
            % (self.owner_id, self.is_owner,
               bool(get_session()),
               bool(get_helper(self.owner_id)),
               self_is_on(),
               True if self.is_owner else subscription_live(
                   get_account_row(self.owner_id))))
        try:
            self.restore_uptime()
        except Exception as e:
            log("uptime restore failed:", e)
        if not get_api_creds()[0]:
            log("not configured yet — API ID/Hash can be entered in the mini app (or as Railway variables)")
        # Edit 49 — single-instance lease: during a deploy overlap
        # the old container may still hold it; wait instead of
        # connecting the same session twice and getting it revoked.
        # Takeover happens only after the lease expires (holder
        # gone, <=20s).
        # Edit 51 — a WAITING process writes neither heartbeat nor
        # pidfile: its connected=False beats used to overwrite the
        # live holder's connected=True (mini app showed a live self
        # as logged out), and its pidfile overwrote the live
        # child's, so the supervisor adopted the waiter. Only the
        # lease holder heartbeats / owns the pidfile.
        _lease_wait_since = time.time()
        while not self._wait_for_lease():
            self._loop_alive_at = time.time()  # Edit 96 watchdog
            _info = lease_info() or {}
            log("session lease held by pid %s (heartbeat %ss "
                "ago, expires in %ss); waiting %ds"
                % (_info.get("pid"),
                   int(time.time()) - int(
                       _info.get("heartbeat_at")
                       or time.time()),
                   int(_info.get("expires_at") or 0)
                   - int(time.time()),
                   int(time.time() - _lease_wait_since)))
            if time.time() - _lease_wait_since > 60:
                # Edit 61: a waiter must never wait forever.
                # acquire already takes over dead/stale holders;
                # still here means DB writes are failing (disk
                # full / locked) — free space and keep trying.
                try:
                    cleanup_storage()
                except Exception as e:
                    log("lease-wait cleanup failed:", e)
                _lease_wait_since = time.time()
            await asyncio.sleep(5)
        self._lease_held = True
        self._start_lease_thread()
        if not self.is_owner:
            _write_pidfile(self.owner_id)
        try:
            heartbeat(connected=False)
        except Exception as e:
            log("pre-connect heartbeat failed:", e)
        try:
            await self.connect_with_session()
        except Exception as e:
            log("initial connect failed, will retry in the loop:", e)
        # Edit 42 — a restart leaves a stale spam_running=1 behind
        # (the in-memory task is gone): clear it, so the panel does
        # not think a spam is still running. A spam is never
        # auto-resumed after a restart.
        try:
            set_panel_state(self.owner_id, spam_running=0, spam_job_id=0)
        except Exception as e:
            log("panel spam stale-clear failed:", e)
        # Edit 52 fix — resume شمارش پیام across the restart.
        try:
            self._counter = counter_state_load()
        except Exception as e:
            log("counter restore failed:", e)
        asyncio.create_task(self.clock_loop())
        asyncio.create_task(self._memory_loop103())  # Edit 103
        asyncio.create_task(self._panel_minute_loop103())
        # Edit 42 — the helper panel action queue (spam/ping/
        # install/specs/helper_delete from the glass menu).
        asyncio.create_task(self.helper_action_loop())
        # Edit 52 — متفرقه presence sustain + چک لست سین poll.
        asyncio.create_task(self.presence_loop())
        asyncio.create_task(self.lastseen_loop())
        # Edit 54 — timed PV ban auto-unblock + panel idle close.
        asyncio.create_task(self.pv_expiry_loop())
        asyncio.create_task(self.panel_idle_loop())
        last_beat = 0
        last_prune = time.time()
        last_auto_wipe105 = time.time()  # Edit 105: first in 30m
        last_reconnect_check = 0
        while True:
            now = time.time()
            self._loop_alive_at = now  # Edit 96 watchdog stamp
            # Edit 49 — renew the lease every pass; if it was taken
            # over (we were presumed dead), disconnect at once and
            # wait to re-acquire rather than double-connecting.
            if self._lease_held and self._lease_lost.is_set():
                log("session lease lost; disconnecting and waiting")
                self._lease_held = False
                if not self.is_owner:
                    _remove_pidfile(self.owner_id)
                self.me = None
                self.handler_registered = False
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
            if not self._lease_held:
                if self._wait_for_lease():
                    self._lease_held = True
                    self._start_lease_thread()
                    if not self.is_owner:
                        _write_pidfile(self.owner_id)
                    heartbeat(connected=False)
                    log("session lease acquired")
                    try:
                        await self.connect_with_session()
                    except Exception as e:
                        log("connect after lease failed:", e)
                else:
                    await asyncio.sleep(POLL_SECONDS)
                    continue
            if now - last_beat >= HEARTBEAT_SECONDS:
                # Edit 37 — the beat carries the real connection
                # state, so the mini app can tell a live self from
                # a logged-out/disconnected one.
                heartbeat(connected=bool(self.client and self.me))
                last_beat = now
            # Edit 39 — the loop NEVER re-checked the connection:
            # a dropped client left self.me set, so the heartbeat
            # kept reporting connected=1 for a dead self. Reconnect
            # when the client drops (at most once every 30s).
            # Edit 49 — a failed initial/auth connect used to leave
            # me=None forever (no retry until restart/login): the
            # self looked logged out. Retry with the kept session,
            # respecting the auth backoff and never fighting a
            # manual login or an expired subscription.
            if not self.me and now - last_reconnect_check >= 30 \
                    and now >= self._auth_retry_after \
                    and not self.expired \
                    and not self._account_deleted:
                login_state = ((get_login_row() or {}).get("state")
                               or "idle")
                if login_state not in (
                        "code_requested", "code_sent", "verifying",
                        "needs_password", "verifying_password",
                        "logged_out") and get_session():
                    last_reconnect_check = now
                    try:
                        await self.connect_with_session()
                    except Exception as e:
                        log("session reconnect failed:", e)
            if self.me and self.client and now - last_reconnect_check >= 30:
                last_reconnect_check = now
                try:
                    if not self.client.is_connected():
                        log("connection lost — reconnecting")
                        self.me = None
                        self.handler_registered = False
                        try:
                            await self.client.disconnect()
                        except Exception:
                            pass
                        self.client = None
                        await self.connect_with_session()
                except Exception as e:
                    log("reconnect failed:", e)
            # The ping box asks for a fresh measurement (a request must
            # be answered within ~5s, not at the next 30s heartbeat).
            try:
                await self.maybe_measure_ping()
            except Exception as e:
                log("ping measure failed:", e)
            if now - last_prune >= 600:
                # Edit 60 — 10-minute whole-volume cleanup from the
                # owner process; subscribers prune their own cache.
                # Edit 96: OFF the event loop — the synchronous
                # whole-volume walk blocked commands/panel for
                # its whole duration every 10 minutes.
                try:
                    if self.is_owner:
                        await asyncio.to_thread(cleanup_storage)
                        _rep96 = await asyncio.to_thread(
                            storage_report)
                        log("storage report (MB):", {
                            k: round(v / 1048576.0, 1)
                            for k, v in _rep96.items()})
                    else:
                        await asyncio.to_thread(prune_cache)
                        await asyncio.to_thread(prune_dl_dir)
                except Exception as e:
                    log("periodic storage cleanup failed:", e)
                # Edit 102: cap entity cache + return heap every
                # prune cycle (10 min) instead of sitting on it.
                try:
                    _trim_entity_cache102(self.client)
                    await asyncio.to_thread(_malloc_trim102)
                except Exception:
                    pass
                last_prune = now
            # Edit 79: supervisor runs in _supervisor_loop task
            # (started at run() entry), not here — this loop may
            # never be reached on an unconfigured fresh peer.
            # Edit 105 — automatic پاکسازی فضای ذخیره every
            # 30 minutes, owner process only (it wipes the whole
            # volume's disposable set, like Ali's manual tap),
            # off the event loop, 2-minute in-flight protection.
            if self.is_owner and \
                    now - last_auto_wipe105 >= \
                    AUTO_WIPE105_INTERVAL_SECONDS:
                last_auto_wipe105 = now
                try:
                    await asyncio.to_thread(auto_storage_wipe105)
                except Exception as e:
                    log("auto storage wipe105 failed:", e)
            try:
                await self._check_reset_all_requested()
            except Exception as e:
                log("reset_all signal error:", e)
            try:
                await self.poll_login()
            except Exception as e:
                log("poll error:", e)
            try:
                await self._check_subscription()
            except SystemExit:
                raise
            except Exception as e:
                log("subscription check failed:", e)
            await asyncio.sleep(POLL_SECONDS)


def main():
    try:
        import gc as _gc115
        _gc115.set_threshold(300, 5, 5)  # Edit 115: collect sooner
    except Exception:
        pass
    # Edit 90: asyncio.to_thread default executor is
    # min(32, cpu+4) ~= 6 on this box; panel/helper/DB/BotAPI
    # threads starved each other. 32 threads, set once.
    try:
        asyncio.get_event_loop_policy()
        _loop90 = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop90)
        _loop90.set_default_executor(
            ThreadPoolExecutor(max_workers=4,  # Edit 115: 6->4 per account
                               thread_name_prefix="teror90"))
    except Exception:
        pass
    bot = SelfBot()
    try:
        # run on the loop carrying the 32-thread executor
        # (asyncio.run would create a fresh loop and lose it)
        _loop90.run_until_complete(bot.run())
    except KeyboardInterrupt:
        pass
    except SystemExit:
        pass
    finally:
        # Edit 37 — a clean exit removes the pidfile so the
        # supervisor spawns a fresh child instead of adopting a
        # dead pid (a stale pidfile is harmless anyway: _read_pid
        # rejects dead pids).
        if not bot.is_owner:
            _remove_pidfile(bot.owner_id)
        # Edit 49 — clean exit frees the lease so the next process
        # connects at once instead of waiting out the TTL.
        release_session_lease(bot._lease_token)


if __name__ == "__main__":
    main()
