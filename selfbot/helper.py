#!/usr/bin/env python3
"""Helper bot (هلپر) — Python long-polling process (Edit 45).

Replaces helper.php (deleted): the helper bot now runs in Python,
in the same Railway container as the self-bot, as ONE process that
long-polls getUpdates for EVERY set helper token (Ali's + each
subscriber's). No webhook, no public port, no ?uid= routing.

Why: every self-bot's helper is Python; one language with the
self-bot, shared DB/state code instead of the same logic in PHP
and Python, and the DDL no longer lives in 3 places. Edit 44
(the inline_message_id callback fix, راهنما last, varied colors)
is preserved from day one — the panel is sent via inline mode,
so every tap's callback carries inline_message_id and NO message
object, and edits must use it.

How it works:
- start.sh runs this next to selfbot/main.py, in the same
  background restart loop. It needs DB_PATH (the main db) only —
  no Telethon, no API ID/Hash.
- The supervisor task re-reads the self_helper rows every ~30s
  (main db + every selfbot_<uid>.db on disk; subscribers only
  while their subscription is active, the same gate as PHP
  selfDbFor) and starts/stops one asyncio poll task per token.
  Edit 70: with two servers, discovery is gated by the
  supervisor's assignment cache (_gate_assigned_helpers) — a
  token is polled only by the instance running that account's
  self, never by both.
- On taking over a token it verifies with getMe and clears that
  token's webhook (setWebhook url "") so Telegram stops
  delivering to the old PHP endpoint. ست هلپر (in the self) now
  only validates + stores the row — it no longer sets a webhook.
- Each poll task long-polls getUpdates (timeout ~30s, so taps
  arrive promptly — the helper feels as fast as the webhook did)
  and handles inline_query + callback_query exactly like
  helper.php did: owner-only panel article, access control,
  hm:/ht:/hs:/ha:/he:/hg:/hi: routing, page rendering, toggles
  (with the font/clock linkage, ported from PHP selfSetToggle),
  spam state machine writes into helper_panel_state /
  helper_actions. The SELF still consumes helper_actions
  (helper_action_loop, every 0.5s) and still captures replies to
  the panel message — this process never touches those paths.
- Idempotency: the per-token update offset is persisted in the
  main db (helper_poll_offsets), and every processed update_id
  is recorded in helper_seen_updates — a redelivered update is
  skipped, so a duplicated callback can never flip a toggle
  twice or double-start spam.
- Edit 46 — the PHOTO panel home: پنل summons Ali's TERROR image
  (composed fresh by the self: profile circle + green online dot
  + name + «آنلاین» + Tehran time/weekday) with three glass
  buttons — گزینه ها (the options menu), مینی اپ (callback +
  subscription check, then the t.me deep link; the Railway
  domain never appears), بستن پنل (deleteMessage). The self
  hands the composed photo to this bot's chat; the poller (now
  also listening for "message", silently) stores the Bot API
  file_id in helper_panel_state and the inline answer becomes a
  cached photo. No file_id -> the Edit 44/45 text article, so
  the panel always appears. Page edits dispatch on panel_kind:
  editMessageCaption for photo panels (1024-char caption, the
  guide/specs overflow as follow-up messages), editMessageText
  for text panels.
- Edit 47 — Ali phone-tested Edit 46: the مینی اپ callback +
  answerCallbackQuery(url=...) opened NOTHING in his client, so
  مینی اپ is now a plain URL button (t.me link only) and the
  «شما دسترسی ندارید» gate lives in the mini app itself (the
  ha:miniapp handler stays for panels already in chats). And the
  photo must not stay visible in the options: گزینه ها from the
  photo home queues a panel_menu action (the self deletes the
  photo message and summons the menu as a TEXT article — inline
  query 'گزینه ها'), بازگشت from the menu queues panel_home
  (delete + FRESH photo summon), بستن پنل never leaves the photo
  (deleteMessage in message form, else a panel_close action for
  the self to delete — no «پنل بسته شد» caption). panel_kind
  'menu' marks the text menu reached from the photo; the 'text'
  article fallback keeps editing in place.
- The token is never logged. Bot API calls go through bot_api()
  (requests first, urllib fallback — the same style as the
  self's _helper_bot_api); the token — and the URL carrying it —
  is never printed.

Run: python3 selfbot/helper.py (DB_PATH env, default /data/attack.db).
"""

import asyncio
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main as M  # noqa: E402  (reuse: state/action/toggle/guide/DB code)

# Edit 102 RAM: no requests import — Bot API is plain urllib
# (requests was only ever needed for the gfwdev host, Edit 39,
# and it sat in this process's RSS forever).

LOG_TAG = "[helper]"
# Long-polling: Telegram holds getUpdates up to this long; the HTTP
# call gets a few seconds more so the server, not our timeout, ends it.
LONG_POLL_TIMEOUT = 30
API_TIMEOUT = 15
# How often the supervisor re-reads the self_helper rows.
RESCAN_SECONDS = 5  # Edit 89: new helper picked up in 5s, not 30
# Processed update_ids are kept this long (they only matter for the
# redelivery window after a restart or a lost offset).
SEEN_PRUNE_SECONDS = 24 * 3600
# Backoff after a failed getUpdates round (network) / a rejected
# token (401/403 — revoked or bad token).
POLL_ERROR_SLEEP = 2
TOKEN_ERROR_SLEEP = 300

# The 8 control toggles (same keys as PHP selfToggleKeys).
TOGGLE_KEYS = (
    "clock_on", "font_clock_on", "bio_clock_on", "font_bio_clock_on",
    "recent_on", "downloader_on", "video_link_on", "helper_on",
)
# Pages that open an "awaiting a reply" prompt (the self captures
# the reply to the panel message).
_AWAITING_PAGES = {
    "download": "download_link", "update": "update_user",
    "sticker": "media_sticker", "gif": "media_gif",
    "videonote": "media_videonote", "videolink": "media_videolink",
    "save": "save_link",
    # Edit 50 — حذف typed count (reply capture by the self).
    "delete_count": "delete_count",
}
_KNOWN_PAGES = (
    "home", "menu", "profile", "recent", "downloader", "spam", "enemy",
    "manager", "ping", "install", "download", "update", "sticker",
    "gif", "videonote", "save", "videolink", "specs", "id", "sethelper",
    "selfstatus", "fun",
    # Edit 50 — حذف / پیوی / پنل options / font pickers.
    "delete", "delete_count", "delete_running", "pv", "panelopts",
    "fontclock", "fontbio",
    # Edit 52 — متفرقه/پروکسی/اتو کلیکر/گروه/بازی/پاکسازی/چت/ریست.
    "misc", "proxy", "autoclicker", "group", "games", "cleanup",
    "chat", "reset_all",
    # Edit 53 — قیمت ارز currency picker page.
    "panelcurrency",
    # Edit 62 — هوش مصنوعی page (دستیار سلف). Edit 61 rendered
    # page "ai" but never listed it here, so the menu button
    # answered «دستور ناشناخته‌ست» and the assistant looked dead.
    "ai", "ai_tts", "ai_stt", "ai_enhance", "ai_bg", "ai_short",
    # Edit 54 — انتخاب روش اسپم + دیلیت اکانت double confirm.
    "spam_method", "delete_account", "delete_account2",
    "group_cmd:ban", "group_cmd:unban", "group_cmd:mute",
    "group_cmd:unmute", "group_cmd:pin", "group_cmd:unpin",
    "group_cmd:delmsg",
)
_TOGGLE_PAGES = {
    "clock_on": "profile", "font_clock_on": "profile",
    "bio_clock_on": "profile", "font_bio_clock_on": "profile",
    "recent_on": "recent", "downloader_on": "downloader",
    "video_link_on": "videolink",
}

# The panel text: the message says «پنل باز شد» and the menu IS
# the buttons (same as PHP HELPER_MENU_TEXT). Edit 46 — it is also
# the photo home's caption.
MENU_TEXT = "<b>⚡ پنل باز شد</b>"

# Edit 46 — the Mini App deep link (the مینی اپ home button). The
# t.me link ONLY: the Railway domain must never appear anywhere.
# Edit 48 — startapp=self: the mini app opens the SELF-ATTACKER
# section directly (plain users land on the main page instead).
MINIAPP_URL = "https://t.me/teror6449bot?startapp=self"
# Telegram's caption limit for photo messages (the guide/specs
# overflow past it as follow-up text messages).
CAPTION_LIMIT = 1024


def log(*a):
    print(LOG_TAG, *a, flush=True)


def _api_err_detail101(e, token=""):
    """Edit 101: Telegram's real rejection (code+description),
    never the token/URL. «helper api failed: HTTPError» alone
    hid why inline answers were rejected."""
    detail = ""
    try:
        body = None
        resp = getattr(e, "response", None)
        if resp is not None:
            try:
                body = resp.json()
            except Exception:
                body = None
        if body is None and hasattr(e, "read"):
            try:
                body = json.loads(e.read().decode("utf-8", "replace"))
            except Exception:
                body = None
        if isinstance(body, dict):
            detail = "%s %s" % (body.get("error_code") or "",
                                body.get("description") or "")
    except Exception:
        pass
    if not detail.strip():
        detail = "%s: %s" % (type(e).__name__, str(e or "") or repr(e))
    if token:
        detail = detail.replace(str(token), "***")
    return detail.strip()[:300]


def bot_api(token, method, data, timeout=API_TIMEOUT):
    """One Bot API call as a helper bot (POST JSON). Returns the
    parsed payload dict, or None on any failure. The token — and
    the URL carrying it — is NEVER logged. Module-level so tests
    can monkeypatch it (like main._helper_bot_api)."""
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    try:
        body = json.dumps(data or {}).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as e:
        log("helper api %s failed: %s"
            % (method, _api_err_detail101(e, token)))
        return None


def _answer_inline101(uid, token, data):
    """answerInlineQuery with the rejection logged in detail
    (Edit 101) — every inline path, not only the photo panel."""
    res = bot_api(token, "answerInlineQuery", data)
    if not (res and res.get("ok")):
        log("helper %d: inline query answer rejected: %s"
            % (int(uid or 0),
               ((res or {}).get("description") or res
                or "no response (see helper api line above)")))
    return res


# ---------- poll state (main db): offsets + seen update_ids ----------

_POLL_TABLES_DONE96 = set()


def ensure_poll_tables(path=None):
    """The Edit 45 poll tables (main db only): one offset per helper
    bot, and the update_ids already processed (dedupe).
    Edit 96: DDL once per path/process — it ran on every offset
    read/write (every poll round, every helper), taking a write
    lock each time and queueing panel answers behind DB writers."""
    _key96 = path or M.DB_PATH
    if _key96 in _POLL_TABLES_DONE96:
        return
    with M.db(path) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS helper_poll_offsets"
            "(bot_id INTEGER PRIMARY KEY, offset INTEGER DEFAULT 0, "
            "updated_at INTEGER DEFAULT 0)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS helper_seen_updates"
            "(bot_id INTEGER NOT NULL, update_id INTEGER NOT NULL, "
            "processed_at INTEGER DEFAULT 0, "
            "PRIMARY KEY(bot_id, update_id))"
        )
    _POLL_TABLES_DONE96.add(_key96)


def get_offset(key, path=None):
    """The persisted getUpdates offset for one helper bot (0 = none)."""
    try:
        ensure_poll_tables(path)
        with M.db(path) as c:
            r = c.execute(
                "SELECT offset FROM helper_poll_offsets WHERE bot_id = ?",
                (int(key),),
            ).fetchone()
            return int(r[0]) if r else 0
    except Exception as e:
        log("poll offset read failed:", e)
        return 0


def set_offset(key, offset, path=None):
    """Persist the getUpdates offset for one helper bot."""
    try:
        ensure_poll_tables(path)
        with M.db(path) as c:
            c.execute(
                "INSERT INTO helper_poll_offsets (bot_id, offset, updated_at) "
                "VALUES (?, ?, ?) ON CONFLICT(bot_id) DO UPDATE SET "
                "offset = excluded.offset, updated_at = excluded.updated_at",
                (int(key), int(offset), int(time.time())),
            )
    except Exception as e:
        log("poll offset write failed:", e)


def mark_seen(key, update_id, path=None):
    """Record one update_id as processed. Returns True when it is
    NEW (not seen before), False when it was already recorded —
    the caller skips already-seen updates, so a redelivery can
    never flip a toggle twice or double-start spam."""
    try:
        ensure_poll_tables(path)
        with M.db(path) as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO helper_seen_updates "
                "(bot_id, update_id, processed_at) VALUES (?, ?, ?)",
                (int(key), int(update_id), int(time.time())),
            )
            return cur.rowcount == 1
    except Exception as e:
        log("poll seen write failed:", e)
        return True


def prune_seen(key, path=None):
    """Drop processed update_ids older than a day (they only matter
    for the redelivery window)."""
    try:
        ensure_poll_tables(path)
        with M.db(path) as c:
            c.execute(
                "DELETE FROM helper_seen_updates WHERE bot_id = ? "
                "AND processed_at < ?",
                (int(key), int(time.time()) - SEEN_PRUNE_SECONDS),
            )
    except Exception as e:
        log("poll seen prune failed:", e)


# ---------- helper discovery (self_helper rows, all users) ----------

def _read_helper_rows(db_path):
    """The self_helper rows in one db file (empty list when the
    table is missing — a fresh db). Never raises."""
    try:
        conn = sqlite3.connect(db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        with conn:
            rows = conn.execute(
                "SELECT user_id, token, bot_id, username, set_at "
                "FROM self_helper"
            ).fetchall()
            return [dict(r) for r in rows]
    except Exception:
        return []


def _is_subscriber_active(uid):
    """Ali is always served; a subscriber only while their
    subscription is live. Edit 61: M.subscription_live is the
    ONE rule (expires_at 0/NULL = unlimited legacy row; a stale
    'expired' status written by the pre-61 bug does not kill a
    live account — that status check here made discover_helpers
    skip the subscriber's OWN helper row and poll a stale
    main-db token instead: the mismatched helper usernames)."""
    if int(uid) == M.OWNER_ID:
        return True
    return M.subscription_live(M.get_account_row(uid))


def discover_helpers(main_db=None):
    """All set helper rows: the main db + every selfbot_<uid>.db on
    disk. Returns {user_id: row} with the db path each row came
    from (the panel state/actions/toggles live in THAT db).
    Rows in a subscriber db only count for the uid the file is
    named for.
    Edit 52 — OLD-USER root cause: a subscriber's OWN db row WINS
    over a main-db row for the same uid. Pre-Edit-39 helper rows
    were written to the main db; after per-account dbs the self
    summons the NEW helper (own db) while this process kept
    polling the OLD main-db token forever — the changed helper
    never activated and the panel stayed text. The main db row
    counts only for the OWNER (and as a fallback when a
    subscriber has no own-db row at all)."""
    main_db = main_db or M.DB_PATH
    out = {}
    for row in _read_helper_rows(main_db):
        try:
            uid = int(row["user_id"])
        except (TypeError, ValueError):
            continue
        if not (row.get("token") or ""):
            continue
        # Edit 61: a dead subscriber's stale main-db row must
        # not be polled (it shadowed the real helper); the
        # owner + live subscribers only. Own-db row still wins.
        if uid != M.OWNER_ID and not _is_subscriber_active(uid):
            continue
        out[uid] = dict(row, db_path=main_db)
    db_dir = os.path.dirname(os.path.abspath(main_db))
    try:
        names = sorted(os.listdir(db_dir))
    except Exception:
        names = []
    for name in names:
        m = re.match(r"^selfbot_(\d+)\.db$", name)
        if not m:
            continue
        uid = int(m.group(1))
        if uid == M.OWNER_ID:
            continue
        if not _is_subscriber_active(uid):
            continue
        path = os.path.join(db_dir, name)
        for row in _read_helper_rows(path):
            try:
                row_uid = int(row["user_id"])
            except (TypeError, ValueError):
                continue
            if row_uid != uid or not (row.get("token") or ""):
                continue
            # Own-db row wins over any stale main-db row.
            out[uid] = dict(row, db_path=path)
    return _gate_assigned_helpers(out, main_db)


# Edit 70 integration — two servers: a helper token must be
# long-polled by exactly ONE instance, the one whose volume runs
# that account's self (helper_actions/panel state are consumed
# from THAT volume's DBs). Both instances polling one token =
# getUpdates 409 fights + double-handled callbacks. The gate is
# the supervisor's own assignment cache (server_assignment +
# split_failover in the main DB, written by main.refresh_split /
# server_sync): poll only accounts account_assigned_here() allows
# — the owner is pinned to the webhook-active server by the
# partition, split subscribers follow their self, failover runs
# everything. The 30s rescan then stops/starts poll tasks as the
# assignment moves (sync_tokens). Last stood-down set, so the log
# line fires on change only, not every rescan.
_STOOD_DOWN70 = [None]


def _gate_assigned_helpers(out, main_db):
    # Edit 92 single server: poll every helper here, always.
    _STOOD_DOWN70[0] = frozenset()
    return out
    try:
        ident = M.server_identity(path=main_db)
        if not ident["has_peer"]:
            _STOOD_DOWN70[0] = frozenset()
            return out
        # Edit 87: failover exemption only post-87 explicit
        # split; safe rollback = new server polls NO helper.
        failover = M._main_state_get(
            "split_failover", "0", main_db) == "1" and \
            M._main_state_get(
                "split_explicit87", "0", main_db) == "1"
        if failover:
            _STOOD_DOWN70[0] = frozenset()
            return out
        # Edit 80: NO split-off exemption. Helper polling is
        # gated by assignment in every mode: split off = only
        # home (old) polls, peer standby; owner helper only
        # old unless failover. Polling everywhere caused
        # getUpdates Conflict + empty owner inline results.
        if not M.assignment_cache_load(main_db):
            # Two-server install but the supervisor has not cached
            # an assignment yet (first seconds after deploy, or it
            # is down): stand down ALL helpers rather than guess —
            # the peer may already hold its partition, and a panel
            # delayed one rescan beats a double-polled token. With
            # no supervisor there is no self to consume actions
            # anyway.
            # Edit 75: never stand the OWNER helper down on a
            # missing cache (panel must answer); subs wait.
            kept = {u: r for u, r in out.items()
                    if M.account_assigned_here(u, ident,
                                               path=main_db)}
            stood = frozenset(set(out) - set(kept))
            if stood != _STOOD_DOWN70[0]:
                log("split: no assignment cached yet on %s; "
                    "owner helper kept, %d sub helper(s) waiting"
                    % (ident["this_server"], len(stood)))
                _STOOD_DOWN70[0] = stood
            return kept
        kept = {}
        stood = []
        for uid, row in out.items():
            if M.account_assigned_here(uid, ident, path=main_db):
                kept[uid] = row
            else:
                stood.append(uid)
        stood = frozenset(stood)
        if stood != _STOOD_DOWN70[0]:
            if stood:
                log("split: %d helper(s) assigned to %s; not "
                    "polling here (%s)"
                    % (len(stood), ident["peer_server"],
                       ident["this_server"]))
            _STOOD_DOWN70[0] = stood
        return kept
    except Exception as e:
        # Never let the gate kill discovery on a single-server
        # install; on a two-server install a broken gate read
        # would double-poll, so fail closed only when a peer is
        # known to exist.
        log("split helper gate failed:", e)
        try:
            if M.server_identity(path=main_db)["has_peer"]:
                return {}
        except Exception:
            pass
        return out


# ---------- toggles (port of PHP selfSetToggle, incl. linkage) ----------

def get_toggles(uid, path=None):
    """The 8 toggle states for one user, read from THEIR db.
    Same defaults as PHP selfToggles (video_link_on/helper_on on)."""
    out = {k: k in ("video_link_on", "helper_on") for k in TOGGLE_KEYS}
    try:
        with M.db(path) as c:
            for r in c.execute("SELECT key, value FROM selfbot_state").fetchall():
                if r[0] in out:
                    out[r[0]] = (str(r[1]) == "1")
    except Exception:
        pass
    return out


def set_toggle(uid, key, on, path=None):
    """Flip one toggle for one user — a faithful port of PHP
    selfSetToggle (Edit 41 linkage, same as the Python command
    handlers): a font cannot be on without its clock, and turning
    a clock off turns its font off too. Turning a clock on drops
    the stored base name/bio, so the tick recomputes the base from
    the current name/bio instead of restoring a stale one.
    Returns False for an unknown key, True otherwise."""
    if key not in TOGGLE_KEYS:
        return False
    try:
        with M.db(path) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS selfbot_state"
                "(key TEXT PRIMARY KEY, value TEXT)"
            )

            def _set(k, v):
                c.execute(
                    "INSERT INTO selfbot_state (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (k, "1" if v else "0"),
                )

            def _del(*keys):
                for k in keys:
                    c.execute("DELETE FROM selfbot_state WHERE key = ?", (k,))

            if on and key == "clock_on":
                _del("clock_base_name")
            if on and key == "bio_clock_on":
                _del("bio_clock_base", "bio_clock_last")
            if key == "font_clock_on" and on:
                _del("clock_base_name")
                _set("clock_on", True)
            if key == "clock_on" and not on:
                _set("font_clock_on", False)
            if key == "font_bio_clock_on" and on:
                _del("bio_clock_base", "bio_clock_last")
                _set("bio_clock_on", True)
            if key == "bio_clock_on" and not on:
                _set("font_bio_clock_on", False)
            _set(key, on)
        return True
    except Exception as e:
        log("set_toggle failed:", e)
        return False


# ---------- buttons / keyboards (port of helper.php) ----------

def btn(text, data, style=None):
    """One inline button (Bot API 9.4 inline-button "style":
    "primary" = blue, "success" = green, "danger" = red)."""
    b = {"text": text, "callback_data": data}
    if style is not None:
        b["style"] = style
    return b


def url_btn(text, url, style=None):
    """One URL inline button (Edit 47 — مینی اپ: one tap opens
    the t.me deep link; a callback + answerCallbackQuery(url=...)
    opened nothing in Ali's client)."""
    b = {"text": text, "url": url}
    if style is not None:
        b["style"] = style
    return b


def _tok(data, token):
    """Callback data with the panel-instance token appended
    (Edit 48): hm:menu:<token> — so a tap on an OLD panel deletes
    THAT panel, not whichever panel was summoned last."""
    return data + (":" + token if token else "")


def main_menu_keyboard(token=""):
    """The OPTIONS MENU (Edit 44 order + Edit 48/49/50 rows/colors).
    Edit 50 — سیو success, سرگرمی danger, وضعیت سلف danger; under
    وضعیت سلف: [حذف primary|پیوی primary], then [پنل primary],
    then راهنما, بازگشت LAST. Everything else untouched.
    Edit 52 — پنل row becomes [پنل primary|متفرقه success|پروکسی
    primary], then [اتو کلیکر danger], [دستورات گروه danger|بازی
    primary], [پاکسازی چنل danger|چت danger], then راهنما/بازگشت.
    Edit 53 — شناسایی جوین اجباری primary, بازی danger,
    [پاکسازی اکانت danger|چت success|اتو کلیکر danger],
    [هوش مصنوعی danger|دیلیت اکانت danger] (placeholders)."""
    rows = [
        [btn("پروفایل", "hm:profile", "primary")],
        [btn("دانلودر", "hm:downloader", "success"), btn("ریسنت", "hm:recent", "success")],
        [btn("اسپم", "hm:spam", "primary"), btn("دشمن", "hm:enemy", "primary")],
        [btn("پینگ", "hm:ping", "primary"), btn("مشخصات", "hm:specs", "success"), btn("آیدی", "hm:id", "primary")],
        [btn("نصب اتکرها", "hm:install", "primary"), btn("مدیر", "hm:manager", "primary")],
        [btn("دانلود", "hm:download", "success"), btn("آپدیت", "hm:update", "success")],
        [btn("ساخت استیکر", "hm:sticker", "primary"), btn("تبدیل به گیف", "hm:gif", "primary")],
        [btn("تبدیل به ویدیو مسیج", "hm:videonote", "danger"), btn("تبدیل به لینک", "hm:videolink", "danger")],
        [btn("سرگرمی", "hm:fun", "danger"), btn("سیو", "hm:save", "success"), btn("ست هلپر", "hm:sethelper", "danger")],
        [btn("وضعیت سلف", "hm:selfstatus", "danger")],
        [btn("حذف", "hm:delete", "primary"), btn("پیوی", "hm:pv", "primary")],
        [btn("پنل", "hm:panelopts", "primary"), btn("متفرقه", "hm:misc", "success"), btn("پروکسی", "hm:proxy", "primary")],
        # Edit 53 — اتو کلیکر renamed شناسایی جوین اجباری (primary);
        # بازی danger; پاکسازی اکانت; چت success + new اتو کلیکر
        # placeholder (danger); هوش مصنوعی / دیلیت اکانت placeholders.
        [btn("شناسایی جوین اجباری", "hm:autoclicker", "primary")],
        [btn("دستورات گروه", "hm:group", "danger"), btn("بازی", "hm:games", "danger")],
        [btn("پاکسازی اکانت", "hm:cleanup", "danger"), btn("چت", "hm:chat", "success"), btn("اتو کلیکر", "hsoon:autoclicker", "danger")],  # Edit 101 placeholder
        [btn("هوش مصنوعی", "hm:ai", "danger"), btn("دیلیت اکانت", "hdel:start", "danger")],
        [btn("راهنما", "hm:guide", "success")],
        [btn("بازگشت", _tok("hm:home", token), "danger")],
    ]
    # Edit 57 — globally disabled options vanish from the menu
    # for every user (بازگشت/وضعیت سلف always stay).
    disabled = M.global_disabled_features()
    if disabled:
        def _feat_of(b):
            d = str(b.get("callback_data") or "")
            if d.startswith("hm:"):
                _p = d[3:].split(":")[0]
                return _p
            if d.startswith("hsoon:"):
                return d[6:] + "_soon" if d == "hsoon:autoclicker" else d[6:]
            if d.startswith("hdel:"):
                return "delete_account"
            return ""
        rows = [[b for b in row if _feat_of(b) not in disabled]
                for row in rows]
        rows = [row for row in rows if row]
    return rows


def home_keyboard(token=""):
    """The PHOTO panel home: گزینه ها (success), مینی اپ (URL
    button, primary — Edit 48 deep link into the self section),
    بستن پنل (danger). گزینه ها/بستن پنل carry the panel token."""
    return [
        [btn("گزینه ها", _tok("hm:menu", token), "success")],
        [url_btn("مینی اپ", MINIAPP_URL, "primary")],
        [btn("بستن پنل", _tok("ha:close", token), "danger")],
    ]


def back_keyboard():
    """A lone back-to-menu button (danger) — every page's last row
    unless the page names another target."""
    return [[btn("↩️ بازگشت", "hm:menu", "danger")]]


def back_keyboard_to(data):
    return [[btn("↩️ بازگشت", data, "danger")]]


def toggle_button(label, key, toggles):
    """A toggle button: «✓ label» green when on, «✗ label» red
    when off — read LIVE from the db on every render."""
    on = bool(toggles.get(key))
    return btn(("✓ " if on else "✗ ") + label, "ht:" + key,
               "success" if on else "danger")


def _state_toggle(label, data, on):
    """Edit 50 — same ✓/✗ glass toggle for the پیوی / پنل pages
    (state read live from selfbot_state on every render)."""
    return btn(("✓ " if on else "✗ ") + label, data,
               "success" if on else "danger")


def guide_text():
    """The full guide — the single source of truth is the self's
    GUIDE_TEXT (Edit 43 one-line explanations); the PHP copy is
    gone, so the two can never drift apart again."""
    return M.GUIDE_TEXT


def split_text(text, limit=4000):
    """Split a long message on line boundaries into <= limit char
    chunks (the guide fits in one chunk since Edit 43; the split
    stays as the safety net)."""
    return M._split_panel_text(text, limit)


def spam_summary_full(state):
    """The spam subject line for the HELPER-rendered pages — the
    faithful port of PHP helperSpamSummary: «متن: ...» (first 200
    chars, HTML-escaped) + نوع + تعداد + حالت. The SELF renders
    its own start/count pages with panel_spam_start_text /
    panel_spam_count_text (no نوع line) — those are untouched."""
    state = state or {}
    mode = "سرعتی" if (state.get("spam_mode") or "") == "fast" else "معمولی"
    kind = (state.get("spam_text_kind") or "")
    kind_fa = "استیکر" if kind == "sticker" else ("گیف" if kind == "gif" else "متن")
    text = (state.get("spam_text") or "")
    shown = html.escape(text[:200], quote=True) if text != "" else "—"
    return ("متن: %s\nنوع: %s\nتعداد: %d\nحالت: %s"
            % (shown, kind_fa, int(state.get("spam_count") or 0), mode))


def owner_identity(uid, db_path=None):
    """The owner's display name/username for the آیدی page: the
    selfbot_accounts row (main db) when there is one, else the
    self_accounts row in the user's own db, else just the id."""
    row = M.get_account_row(uid)
    if row:
        return {"id": int(uid),
                "first_name": str(row.get("first_name") or ""),
                "username": str(row.get("username") or "")}
    try:
        with M.db(db_path) as c:
            r = c.execute(
                "SELECT first_name, username FROM self_accounts "
                "WHERE user_id = ?", (int(uid),),
            ).fetchone()
            if r:
                return {"id": int(uid),
                        "first_name": str(r[0] or ""),
                        "username": str(r[1] or "")}
    except Exception:
        pass
    return {"id": int(uid), "first_name": "", "username": ""}


def _person_line(r):
    """One enemy/manager list line: «• name (@username) — <code>id</code>»."""
    name = str(r.get("first_name") or "").strip()
    un = str(r.get("username") or "").strip()
    shown = name if name != "" else ("@" + un)
    line = "• " + html.escape(shown, quote=True)
    if un != "":
        line += " (@" + html.escape(un, quote=True) + ")"
    line += " — <code>%d</code>" % int(r.get("user_id") or 0)
    return line


def render_page(uid, page, state, extra=None, db_path=None):
    """Returns (text, inline_keyboard) for a page — the faithful
    port of PHP helperPage(). $state is the fresh panel state;
    extra carries page-specific data (the 'stopped' note for the
    spam start page, the identity dict for the id page). Every
    page's text shows its commands as COPYABLE text (<code>…</code>).
    NOTE: the keyboards here are the HELPER's own renderings — the
    self renders its own start/count/running pages with
    panel_start_keyboard / panel_count_keyboard /
    panel_running_keyboard (different back targets), untouched."""
    toggles = get_toggles(uid, path=db_path)
    back = back_keyboard()
    if page == "home":
        return MENU_TEXT, home_keyboard(
            M.panel_pending_token104(uid, path=db_path))
    if page == "menu":
        return MENU_TEXT, main_menu_keyboard(
            M.panel_pending_token104(uid, path=db_path))
    if page == "selfstatus":
        # Edit 48 — وضعیت سلف: the status + its toggle + بازگشت.
        on = M.self_is_on(path=db_path)
        text = ("<b>🔘 وضعیت سلف:</b>\n\nوضعیت فعلی: "
                + ("روشن" if on else "خاموش"))
        kb = [
            [btn("وضعیت سلف: روشن" if on else "وضعیت سلف: خاموش",
                 "ht:self_enabled", "success" if on else "danger")],
            [btn("بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "fun":
        # Edit 49 — سرگرمی: the four copyable commands + one row of
        # four emoji buttons; a tap queues a "fun" action and the
        # SELF sends the animated emoji into the panel chat.
        text = ("<b>🎮 سرگرمی:</b>\n\n"
                "<code>تاس</code>\n<code>فوتبال</code>\n"
                "<code>دارت</code>\n<code>بولینگ</code>\n\n"
                "روی ایموجی بزن تا سلف همون رو بفرسته، یا خودت دستورش رو تایپ کن.")
        kb = [
            [btn("🎲", "hf:dice", "primary"), btn("⚽", "hf:football", "primary"),
             btn("🎯", "hf:dart", "primary"), btn("🎳", "hf:bowling", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "profile":
        text = ("<b>👤 پروفایل — ساعت و فونت:</b>\n\n"
                "<code>ساعت روشن</code> / <code>ساعت خاموش</code>\n"
                "<code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code>\n"
                "<code>ساعت بیو روشن</code> / <code>ساعت بیو خاموش</code>\n"
                "<code>فونت ساعت بیو روشن</code> / <code>فونت ساعت بیو خاموش</code>")
        kb = [
            [toggle_button("ساعت", "clock_on", toggles), toggle_button("فونت ساعت", "font_clock_on", toggles)],
            [toggle_button("ساعت بیو", "bio_clock_on", toggles), toggle_button("فونت ساعت بیو", "font_bio_clock_on", toggles)],
            # Edit 50 — font pickers under the toggles.
            [btn("انتخاب فونت ساعت", "hm:fontclock", "primary")],
            [btn("انتخاب فونت ساعت بیو", "hm:fontbio", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page in ("fontclock", "fontbio"):
        # Edit 50 — numbers 1..10, each label rendered IN its clock
        # font, primary; selected = success. The clock rotates
        # through the selected set every minute (one = always it;
        # none = the old all-10 rotation).
        is_bio = page == "fontbio"
        selected = (M.bio_clock_font_selection(path=db_path)
                    if is_bio else M.clock_font_selection(path=db_path))
        title = "انتخاب فونت ساعت بیو" if is_bio else "انتخاب فونت ساعت"
        text = ("<b>🔤 %s:</b>\n\n"
                "فونت‌هایی که می‌خوای رو انتخاب کن (۱ تا ۱۰ تا). "
                "ساعت هر دقیقه بین فونت‌های انتخاب‌شده می‌چرخه؛ "
                "یکی انتخاب کنی همیشه همونه." % title)
        kb = []
        row = []
        for i in range(10):
            row.append(btn(
                M.clock_font_label(i),
                "hfont:%s:%d" % ("bio" if is_bio else "clock", i),
                "success" if i in selected else "primary"))
            if len(row) == 5:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([btn("↩️ بازگشت", "hm:profile", "danger")])
        return text, kb
    if page == "delete":
        # Edit 50 — حذف page (same text/keyboard the self renders
        # for its reply-capture/progress edits).
        try:
            count = int(M.get_state("delete_count", "0",
                                    path=db_path) or 0)
        except (TypeError, ValueError):
            count = 0
        return (M.panel_delete_page_text(count),
                M.panel_delete_page_keyboard(count))
    if page == "delete_count":
        text = ("<b>🗑️ حذف:</b>\n\nتعداد رو انتخاب کن، یا عدد رو "
                "به همین پیام ریپلای کن (۱ تا ۱۰۰۰).")
        return text, M.panel_delete_count_keyboard()
    if page == "delete_running":
        try:
            count = int(M.get_state("delete_count", "0",
                                    path=db_path) or 0)
        except (TypeError, ValueError):
            count = 0
        return M.panel_delete_progress_text(0, count), []
    if page == "pv":
        # Edit 50 — پیوی guard: four glass toggles mirroring the
        # typed commands. سکوت/بن are per-user (typed, reply/PV);
        # their toggles show whether anyone is muted/banned and
        # tapping clears the list.
        muted = M.pv_muted_users(path=db_path)
        banned = M.pv_banned_users(path=db_path)
        text = ("<b>🔒 پیوی:</b>\n\n"
                "<code>قفل پیوی روشن</code> / <code>قفل پیوی خاموش</code>\n"
                "<code>پیوی بلاک روشن</code> / <code>پیوی بلاک خاموش</code>\n"
                "<code>سکوت</code> / <code>سکوت ۱۰ دقیقه</code> / <code>حذف سکوت</code>\n"
                "<code>بن پیوی</code> / <code>بن پیوی ۱ روز</code> / <code>حذف بن پیوی</code>\n\n"
                "با زمان یعنی موقت (بن موقت خودش آنبلاک می‌شه)؛ بدون زمان یعنی دائمی.\n"
                "سکوت و بن رو روی پیام طرف ریپلای کن یا توی پیویش بزن.")
        kb = [
            [_state_toggle("قفل پیوی", "hv:lock",
                           M.pv_lock_is_on(path=db_path)),
             _state_toggle("پیوی بلاک", "hv:block",
                           M.pv_block_is_on(path=db_path))],
            [_state_toggle("سکوت پیوی (%d)" % len(muted), "hv:mute",
                           bool(muted)),
             _state_toggle("بن پیوی (%d)" % len(banned), "hv:ban",
                           bool(banned))],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "panelopts":
        # Edit 50 — پنل page: what the PHOTO panel shows. Edit 53 —
        # قیمت ارز opens the currency picker (ticked currencies
        # render as Chand-style cards in the photo); مشخصات shows
        # the specs box under the clock. Edit 56 — رنگ پنل at the
        # top (Ali's exact layout): display-only «رنگ پنل» primary,
        # the five color circles under it as separate glass
        # buttons (selected success/green with ✓, unselected
        # danger/red with ✗), then the exact 16-dash separator,
        # then مشخصات / قیمت ارز / بیوگرافی as before.
        selected = M.panel_currencies(path=db_path)
        color = M.panel_color(path=db_path)
        text = ("<b>🖼️ پنل:</b>\n\n"
                "این گزینه‌ها برای پنل عکسی هلپرن — چیزی که روی عکس "
                "پنل نشون داده میشه رو انتخاب کن.")
        kb = [
            [btn("رنگ پنل", "hn:noop", "primary")],
            [_state_toggle(M.PANEL_COLOR_EMOJI[key],
                           "hn:color:" + key, key == color)
             for key in M.PANEL_COLORS],
            [btn("----------------", "hn:noop")],
            [_state_toggle("مشخصات", "hn:panel_opt_specs",
                           M.panel_option_is_on("panel_opt_specs",
                                                path=db_path))],
            [_state_toggle("قیمت ارز", "hm:panelcurrency",
                           bool(selected))],
            [_state_toggle("بیوگرافی", "hn:panel_opt_bio",
                           M.panel_option_is_on("panel_opt_bio",
                                                path=db_path))],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "panelcurrency":
        # Edit 53 — «میخوای چه ارز هایی نمایش داده بشن؟»
        selected = M.panel_currencies(path=db_path)
        kb = []
        for key, fa, _en, _code, _field in M.CURRENCIES:
            kb.append([_state_toggle(fa, "hn:cur:" + key,
                                     key in selected)])
        kb.append([btn("↩️ بازگشت", "hm:panelopts", "danger")])
        return "<b>میخوای چه ارز هایی نمایش داده بشن؟</b>", kb
    if page == "misc":
        # Edit 52 — متفرقه, exact order Ali specified.
        watch = M.lastseen_watch(path=db_path)
        kb = [
            [_state_toggle("نمایش آنلاین بودن", "hms:presence_online",
                           M.presence_is_on("presence_online",
                                            path=db_path))],
            [_state_toggle("نمایش آفلاین بودن", "hms:presence_offline",
                           M.presence_is_on("presence_offline",
                                            path=db_path))],
            [_state_toggle("نمایش درحال تایپ", "hms:presence_typing",
                           M.presence_is_on("presence_typing",
                                            path=db_path))],
            [_state_toggle("نمایش درحال ارسال ویدیو",
                           "hms:presence_video",
                           M.presence_is_on("presence_video",
                                            path=db_path))],
            [_state_toggle("نمایش درحال بازی", "hms:presence_game",
                           M.presence_is_on("presence_game",
                                            path=db_path))],
            [btn("----------------------", "hms:sep")],
            [btn("نرخ ارز", "hms:currency", "primary")],
            [_state_toggle(
                "چک لست سین @" + (watch.get("username") or ""),
                "hms:lastseen", bool(watch))],
            [_state_toggle(
                "مقصد چک لست سین: هلپر بات"
                if M.lastseen_dest(path=db_path) == "helper"
                else "مقصد چک لست سین: سیو مسیج",
                "hms:lsdest:"
                + ("saved" if M.lastseen_dest(path=db_path)
                   == "helper" else "helper"),
                M.lastseen_dest(path=db_path) == "helper")],
            [_state_toggle(
                "شمارش پیام", "hms:counter",
                M.get_state("counter_on", "0", path=db_path) == "1")],
            # Edit 56 — گوگل درایو removed (OAuth cannot complete
            # cleanly in the Telegram webview); no row, no text.
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        text = ("<b>✨ متفرقه:</b>\n\n"
                "<code>نمایش آنلاین بودن روشن</code>\n"
                "<code>نرخ ارز</code>\n"
                "<code>چک لست سین @یوزرنیم</code>\n"
                "<code>شمارش پیام روشن</code>")
        return text, kb
    if page == "proxy":
        text = ("<b>🔐 پروکسی:</b>\n\n<code>پروکسی</code>\n\n"
                "پروکسی‌های جدید رو از چنل‌ها میاره و تست می‌کنه؛ "
                "فقط سالم‌ها نشون داده می‌شن.")
        kb = [
            [btn("گرفتن پروکسی", "hpx:get", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "autoclicker":
        gap74 = M.get_join_gap(path=db_path)
        # Edit 77 — «جوین امن» toggle ABOVE the seconds
        # selector, per account, default OFF (Edit 78).  ON: selectable
        # 3-20s escalating pacing + daily-cap ask.  OFF:
        # exactly one join every 5s, no escalation, no
        # daily-cap ask (FloodWait still honoured).
        safe77 = M.get_join_safe(path=db_path)
        text = ("<b>🤖 شناسایی جوین اجباری:</b>\n\n"
                "<code>شناسایی جوین اجباری</code>\n\n"
                "روی پیام یا لینک ربات جوین اجباری ریپلای کن و دستور "
                "رو بزن، یا از اینجا لینکش رو بده.\n\n"
                "🛡 جوین امن: <b>%s</b>%s\n\n"
                "⏱ فاصله‌ی جوین شدن چنل‌ها: <b>%d ثانیه</b> "
                "(از ۳ تا ۲۰ ثانیه، پیش‌فرض ۵؛ کمتر = سریع‌تر ولی "
                "ریسک لیمیت بیشتر)"
                % ("روشن ✅" if safe77 else "خاموش ❌",
                   "" if safe77 else
                   " — هر ۵ ثانیه دقیقاً یه جوین، بدون سقف روزانه",
                   gap74))
        kb = [[btn("شناسایی جوین اجباری", "hac:start", "primary")],
              [btn("🛡 جوین امن: روشن" if safe77
                   else "🛡 جوین امن: خاموش",
                   "hac:safe:0" if safe77 else "hac:safe:1",
                   "success" if safe77 else "danger")]]
        row = []
        for g in (3, 5, 7, 10, 13, 16, 20):
            row.append(btn(("✅ " if g == gap74 else "")
                           + "%d ثانیه" % g,
                           "hac:gap:%d" % g,
                           "success" if g == gap74 else "primary"))
            if len(row) == 4:
                kb.append(row); row = []
        if row:
            kb.append(row)
        kb.append([btn("➖ ۱ ثانیه", "hac:gap:-1", "danger"),
                   btn("➕ ۱ ثانیه", "hac:gap:+1", "success")])
        kb.append([btn("↩️ بازگشت", "hm:menu", "danger")])
        return text, kb
    if page == "group":
        # Edit 54 — a button for EVERY group command. Guard
        # toggles (per group) show ✓/✗ and flip on tap; action
        # commands (بن/سکوت/پین/حذف پیام…) open their status /
        # how-to page (they need a reply/@username target, so
        # the tap explains + gives the copyable form).
        try:
            panel_chat = int(state.get("panel_chat_id") or 0)
        except (TypeError, ValueError):
            panel_chat = 0
        in_group = panel_chat < 0
        guards = M.group_guards(panel_chat, path=db_path) \
            if in_group else {}
        text = ("<b>👥 دستورات گروه:</b>\n\n"
                "<code>بن</code> / <code>حذف بن</code>\n"
                "<code>سکوت</code> / <code>حذف سکوت</code>\n"
                "<code>پین</code> / <code>حذف پین</code>\n"
                "<code>حذف پیام</code>\n"
                "----------------------\n"
                "<code>ضد لینک گروه روشن</code>\n"
                "<code>ضد فوروارد گروه روشن</code>\n"
                "<code>قفل مدیا گروه روشن</code>\n"
                "<code>قفل استیکر گروه روشن</code>\n"
                "<code>خوش آمدگویی گروه روشن</code>\n"
                "<code>فیلتر کلمه گروه [کلمه]</code>\n\n"
                "روی پیام طرف ریپلای کن یا @یوزرنیم بده. با زمان هم "
                "می‌شه: <code>سکوت ۱۰ دقیقه</code>، "
                "<code>بن ۱ روز</code> (۲۴ ساعت = یک روز) — بدون "
                "زمان یعنی دائمی.")
        if not in_group:
            text += ("\n\n⚠️ پنل الان توی گروه نیست — قفل‌ها و "
                     "فیلتر هر گروه جدان؛ پنل رو توی خود گروه باز "
                     "کن تا وضعیت همون گروه رو ببینی و عوض کنی.")
        kb = [
            [btn("بن", "hgg:cmd:ban", "danger"),
             btn("حذف بن", "hgg:cmd:unban", "success")],
            [btn("سکوت", "hgg:cmd:mute", "danger"),
             btn("حذف سکوت", "hgg:cmd:unmute", "success")],
            [btn("پین", "hgg:cmd:pin", "primary"),
             btn("حذف پین", "hgg:cmd:unpin", "danger")],
            [btn("حذف پیام", "hgg:cmd:delmsg", "danger")],
        ]
        labels = {"guard_link": "ضد لینک گروه",
                  "guard_forward": "ضد فوروارد گروه",
                  "guard_media": "قفل مدیا گروه",
                  "guard_sticker": "قفل استیکر گروه",
                  "guard_welcome": "خوش آمدگویی گروه"}
        for key in M.GROUP_GUARD_KEYS:
            kb.append([_state_toggle(
                labels[key], "hgg:" + key,
                bool(guards.get(key)))])
        kb.append([btn(
            "فیلتر کلمه گروه (%d)"
            % len(guards.get("words") or []),
            "hgg:filter_add", "primary")])
        kb.append([btn("پاکسازی فیلتر کلمه گروه",
                       "hgg:filter_clear", "danger")])
        kb.append([btn("↩️ بازگشت", "hm:menu", "danger")])
        return text, kb
    if page.startswith("group_cmd:"):
        cmd = page.split(":", 1)[1]
        info = {
            "ban": ("بن", "<code>بن</code> / <code>بن ۱ روز</code>",
                    "روی پیام طرف ریپلای کن یا @یوزرنیم بده؛ با زمان موقته، بدون زمان دائمی."),
            "unban": ("حذف بن", "<code>حذف بن</code>",
                      "روی پیام طرف ریپلای کن یا @یوزرنیم بده تا آنبن بشه."),
            "mute": ("سکوت", "<code>سکوت</code> / <code>سکوت ۱۰ دقیقه</code>",
                     "روی پیام طرف ریپلای کن یا @یوزرنیم بده؛ پیام‌هاش پاک می‌شن. با زمان موقت، بدون زمان دائمی (۲۴ ساعت = یک روز)."),
            "unmute": ("حذف سکوت", "<code>حذف سکوت</code>",
                       "روی پیام طرف ریپلای کن یا @یوزرنیم بده تا سکوتش برداشته بشه."),
            "pin": ("پین", "<code>پین</code>",
                    "روی پیامی که می‌خوای پین بشه ریپلای کن."),
            "unpin": ("حذف پین", "<code>حذف پین</code>",
                      "پین فعلی گروه رو برمی‌داره."),
            "delmsg": ("حذف پیام", "<code>حذف پیام</code>",
                       "روی پیامی که می‌خوای پاک بشه ریپلای کن."),
        }.get(cmd, (cmd, "", ""))
        text = ("<b>👥 %s:</b>\n\n%s\n\n%s"
                % (info[0], info[1], info[2]))
        return text, [btn("↩️ بازگشت", "hm:group", "danger")]
    if page == "games":
        text = ("<b>🎮 بازی:</b>\n\n"
                "دوز یا یکی از بازی‌های ایموجی رو انتخاب کن.")
        kb = [
            [btn("❌⭕ (دوز)", "hg:ttt", "primary")],
            [btn("فوتبال ⚽", "hg:pick:football", "primary")],
            [btn("دارت 🎯", "hg:pick:dart", "primary")],
            [btn("بسکتبال 🏀", "hg:pick:basketball", "primary")],
            [btn("بولینگ 🎳", "hg:pick:bowling", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page.startswith("game_rounds:"):
        game_key = page.split(":", 1)[1]
        import games52
        spec = games52.GAMES.get(game_key) or {}
        text = "<b>%s %s</b>\n\nچند دست باشه؟" % (
            spec.get("emoji", ""), spec.get("fa_name", ""))
        kb = []
        row = []
        for n in range(1, 11):
            row.append(btn(str(n), "hg:rounds:%s:%d" % (game_key, n),
                           "primary"))
            if len(row) == 5:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([btn("بازگشت", "hm:games", "danger")])
        return text, kb
    if page == "cleanup":
        # Edit 52 — NO commands displayed here (Ali's spec).
        text = "<b>🧹 پاکسازی اکانت:</b>"
        kb = [
            [btn("شروع شناسایی", "hcl:scan", "success")],
            [btn("بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "cleanup_confirm":
        category = str(extra or "")
        try:
            scan = json.loads(
                M.get_state("cleanup_scan", "", path=db_path) or "{}")
        except Exception:
            scan = {}
        if category == "all":
            count = int(scan.get("total") or 0)
            label = "پاکسازی کامل"
        else:
            import cleanup52
            # Edit 53 — deletable count (protected chats are never
            # promised); the بات ها aggregate lives apart.
            count = int((scan.get("deletable_counts") or {})
                        .get(category)
                        or len((scan.get("categories") or {})
                               .get(category) or [])
                        or len((scan.get("aggregate_categories")
                                or {}).get(category) or []))
            label = dict(cleanup52.CATEGORIES).get(category, category)
        text = ("<b>🧹 %s</b>\n\nواقعا می‌خوای %d تا رو پاک کنی؟ "
                "این کار برگشت نداره." % (label, count))
        kb = [
            [btn("بله", "hcl:confirm:" + category, "success"),
             btn("خیر", "hm:cleanup", "danger")],
            [btn("بازگشت", "hm:cleanup", "danger")],
        ]
        return text, kb
    if page == "chat":
        words = M.word_filter_words(path=db_path)
        text = ("<b>💬 چت:</b>\n\n"
                "<code>پیام بولد روشن</code> / <code>پیام بولد خاموش</code>\n"
                "<code>پیام کپی شونده روشن</code> / <code>پیام کپی شونده خاموش</code>\n"
                "<code>پیام خط خورده روشن</code> / <code>پیام خط خورده خاموش</code>\n"
                "<code>ادیت پیام روشن</code> / <code>ادیت پیام خاموش</code>\n"
                "----------------------\n"
                "<code>فیلتر کلمه [کلمه]</code> / "
                "<code>حذف فیلتر کلمه [کلمه]</code> / "
                "<code>لیست فیلتر کلمه</code>\n\n"
                "کلمه‌های فیلتر (%d): %s"
                % (len(words), "، ".join(words) if words else "—"))
        kb = [
            # Edit 54 — the callback carries the TARGET state
            # (hch:<key>:0|1): a duplicated/stale tap sets the
            # same value again instead of flipping twice (the
            # «ادیت پیام» double-click bug).
            [_state_toggle("پیام بولد",
                           "hch:msg_bold:%d" % (
                               0 if M.chat_format_is_on(
                                   "msg_bold", path=db_path) else 1),
                           M.chat_format_is_on("msg_bold",
                                               path=db_path))],
            [_state_toggle("پیام کپی شونده",
                           "hch:msg_copy:%d" % (
                               0 if M.chat_format_is_on(
                                   "msg_copy", path=db_path) else 1),
                           M.chat_format_is_on("msg_copy",
                                               path=db_path))],
            [_state_toggle("پیام خط خورده",
                           "hch:msg_strike:%d" % (
                               0 if M.chat_format_is_on(
                                   "msg_strike", path=db_path) else 1),
                           M.chat_format_is_on("msg_strike",
                                               path=db_path))],
            # Edit 53 — ادیت پیام (default ON): on = send then
            # quickly edit; off = delete + resend formatted.
            [_state_toggle("ادیت پیام",
                           "hch:msg_edit:%d" % (
                               0 if M.msg_edit_is_on(
                                   path=db_path) else 1),
                           M.msg_edit_is_on(path=db_path))],
            [btn("----------------------", "hch:sep")],
            [btn("افزودن کلمه فیلتر", "hch:filter_add", "primary")],
            [btn("پاکسازی فیلتر کلمه", "hch:filter_clear", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "reset_all":
        text = ("<b>🗑️ حذف کامل اطلاعات:</b>\n\n"
                "همه اطلاعات سلف این اکانت پاک می‌شه: هلپر، تنظیمات، "
                "دشمن/مدیر، کش‌ها و سشن. بعدش باید از اول لاگین کنی "
                "(مثل اکانت جدید). اشتراکت سر جاش می‌مونه.\n\n"
                "مطمئنی؟")
        kb = [
            [btn("بله، همه رو پاک کن", "hrs:confirm", "danger")],
            [btn("بازگشت", "hm:menu", "success")],
        ]
        return text, kb
    if page == "recent":
        text = ("<b>⏪ ریسنت:</b>\n\n<code>ریسنت روشن</code> / <code>ریسنت خاموش</code>\n"
                "<code>ریسنت گروه روشن</code> / <code>ریسنت گروه خاموش</code>\n"
                "<code>ریسنت چنل روشن</code> / <code>ریسنت چنل خاموش</code>\n\n"
                "پیام‌های پاک‌شده رو با اسم و تایم از طریق هلپر بات برات می‌فرسته.")
        kb = [
            [toggle_button("ریسنت", "recent_on", toggles)],
            [_state_toggle("ریسنت گروه", "hrc:group",
                           M.recent_group_is_on(path=db_path))],
            [_state_toggle("ریسنت چنل", "hrc:channel",
                           M.recent_channel_is_on(path=db_path))],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "downloader":
        text = ("<b>⬇️ دانلودر:</b>\n\n<code>دانلودر روشن</code> / <code>دانلودر خاموش</code>\n\n"
                "لینک‌های اینستا، تیکتاک و شورت یوتیوب رو حذف می‌کنه و ویدیوش رو بدون کپشن می‌فرسته.")
        kb = [
            [toggle_button("دانلودر", "downloader_on", toggles)],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "videolink":
        text = ("<b>🔗 تبدیل به لینک:</b>\n\n<code>تبدیل به لینک</code>\n\n"
                "ویدیو یا فایل رو به همین پیام ریپلای کن.")
        kb = [
            [toggle_button("تبدیل به لینک", "video_link_on", toggles)],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "spam":
        # Edit 54 — انتخاب روش اسپم (primary) ABOVE معمولی/سرعتی.
        text = ("<b>📣 اسپم:</b>\n\n<code>اسپم [N] [متن]</code>\n<code>اسپم سرعتی [N] [متن]</code>\n"
                "<code>اسپم با اکانت</code> / <code>اسپم با هلپر</code>\n\n"
                "اول حالت رو انتخاب کن، بعد متن رو ریپلای کن (متن، استیکر یا گیف)، بعد تعداد رو بزن.")
        kb = [
            [btn("انتخاب روش اسپم", "hm:spam_method", "primary")],
            [btn("اسپم معمولی", "hs:mode:normal", "primary"), btn("سرعتی", "hs:mode:fast", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "spam_method":
        # Edit 54 — exactly one active: success + ✓; the other
        # danger. Helper mode = normal 5-by-5 text spam only.
        method = M.spam_method(path=db_path)
        text = ("<b>📣 انتخاب روش اسپم:</b>\n\n"
                "اسپم معمولی (۵تا۵تا) با کدوم فرستاده بشه؟ اسپم "
                "سرعتی و استیکر/گیف همیشه با اکانته.")
        kb = [
            [btn("اسپم با اکانت" + (" ✓" if method == "account" else ""),
                 "hspam:set:account",
                 "success" if method == "account" else "danger")],
            [btn("اسپم با هلپر" + (" ✓" if method == "helper" else ""),
                 "hspam:set:helper",
                 "success" if method == "helper" else "danger")],
            [btn("بازگشت", "hm:spam", "danger")],
        ]
        return text, kb
    if page == "ai":
        # Edit 62 — هوش مصنوعی: دستیار سلف (ترور), ON by default.
        # Explains how to call him; key status is explicit and
        # the مینی اپ button is the one-tap enable path (the key
        # itself is entered in the mini app only, never here).
        on = M.ai_assistant_is_on(path=db_path)
        has_key = bool(M.ai_api_key(path=db_path))
        text = ("<b>🤖 هوش مصنوعی — دستیار سلف (ترور):</b>\n\n"
                "ترور دستیار سلفته؛ هرکی توی چت صداش کنه، هلپر "
                "همون‌جا جوابش رو میده:\n"
                "<code>سلام ترور</code> · <code>هوی ترور</code> · "
                "<code>ترور الو</code>\n"
                "ریپلای روی جواب خودش هم ادامه‌ی حرفشه.\n\n"
                "وضعیت: " + ("روشن ✅" if on else "خاموش ❌")
                + "\nکلید API: "
                + ("ثبت شده ✅" if has_key else
                   "ثبت نشده ⚠️ — بدون کلید ترور جواب نمیده؛ "
                   "از مینی‌اپ، بخش دستیار سلف واردش کن"))
        # Edit 69: gfwdev AI tools under دستیار سلف (panel
        # structure). Each opens its how-to page; the actual
        # work runs from chat commands (reply-based).
        text += ("\n\n<b>ابزارهای هوش مصنوعی:</b>\n"
                 "🎙 <code>متن به گفتار [متن]</code>\n"
                 "📝 ریپلای روی ویس + <code>صوت به متن</code>\n"
                 "✨ ریپلای روی عکس + <code>بهبود کیفیت</code>\n"
                 "🖼 ریپلای روی عکس + <code>حذف پس زمینه</code>\n"
                 "🔗 <code>کوتاه کن [لینک]</code>")
        kb = [
            [btn("دستیار سلف: روشن" if on else "دستیار سلف: خاموش",
                 "hai:toggle", "success" if on else "danger")],
            [btn("🎙 متن به گفتار", "hm:ai_tts", "primary"),
             btn("📝 صوت به متن", "hm:ai_stt", "primary")],
            [btn("✨ بهبود کیفیت تصویر", "hm:ai_enhance", "success"),
             btn("🖼 حذف پس‌زمینه", "hm:ai_bg", "success")],
            [btn("🔗 کوتاه‌کننده لینک", "hm:ai_short", "primary")],
            [url_btn("مینی اپ — ثبت کلید دستیار سلف",
                     MINIAPP_URL, "primary")],
            [btn("بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page in ("ai_tts", "ai_stt", "ai_enhance", "ai_bg",
                "ai_short"):
        # Edit 69: how-to pages for the gfwdev tools.
        _how69 = {
            "ai_tts": ("🎙 <b>تبدیل متن به گفتار</b>\n\n"
                       "تو چت بنویس:\n"
                       "<code>متن به گفتار سلام</code>\n"
                       "ویسش همون‌جا فرستاده میشه (تا ۵۰۰ حرف)."),
            "ai_stt": ("📝 <b>تبدیل صوت به متن</b>\n\n"
                       "روی ویس/آهنگ ریپلای کن و بنویس:\n"
                       "<code>صوت به متن</code>"),
            "ai_enhance": ("✨ <b>بهبود کیفیت تصویر</b>\n\n"
                           "روی عکس ریپلای کن و بنویس:\n"
                           "<code>بهبود کیفیت</code>"),
            "ai_bg": ("🖼 <b>حذف پس‌زمینه تصویر</b>\n\n"
                      "روی عکس ریپلای کن و بنویس:\n"
                      "<code>حذف پس زمینه</code>\n"
                      "خروجی PNG شفافه."),
            "ai_short": ("🔗 <b>کوتاه‌کننده لینک</b>\n\n"
                         "تو چت بنویس:\n"
                         "<code>کوتاه کن https://example.com</code>"),
        }
        return _how69[page], [
            [btn("بازگشت", "hm:ai", "danger")]]
    if page == "delete_account":
        # Edit 54 — exact double-confirm texts (same as mini app).
        text = ("کاربر عزیز، علاوه بر اشتراک سلف تمامی اطلاعات "
                "حسابتون از تلگرام حذف خواهد شد")
        kb = [
            [btn("ادامه بده", "hdel:confirm2", "success"),
             btn("پشیمون شدم", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "delete_account2":
        text = "واقعا از حذف حسابتون اطمینان کامل دارید؟"
        kb = [
            [btn("اره، دیلیت بزن", "hdel:go", "success"),
             btn("نه، کنسلش کن", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "spam_text":
        return "متن اسپم رو به همین پیام ریپلای کن (متن، استیکر یا گیف)", back_keyboard_to("hs:back")
    if page == "spam_count":
        text = spam_summary_full(state) + "\n\nتعداد رو انتخاب کن:"
        kb = [
            [btn("50", "hs:count:50", "primary"), btn("100", "hs:count:100", "primary")],
            [btn("150", "hs:count:150", "primary"), btn("200", "hs:count:200", "primary")],
            [btn("↩️ بازگشت", "hs:back", "danger")],
        ]
        return text, kb
    if page == "spam_start":
        text = ("⏸ اسپم متوقف شد\n\n" if extra == "stopped" else "") + spam_summary_full(state)
        kb = [
            [btn("شروع اسپم", "hs:start", "primary")],
            [btn("↩️ بازگشت", "hs:count", "danger")],
        ]
        return text, kb
    if page == "spam_running":
        text = "⏳ اسپم در حال اجراست...\n\n" + spam_summary_full(state)
        kb = [
            [btn("استپ اسپم", "hs:stop", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "enemy":
        text = ("<b>⚔️ دشمن:</b>\n\n<code>تنظیم دشمن</code> / <code>حذف دشمن</code>\n"
                "<code>لیست دشمنان</code> / <code>پاکسازی دشمنان</code>")
        kb = [
            [btn("تنظیم دشمن", "he:set", "primary"), btn("حذف دشمن", "he:del", "danger")],
            [btn("لیست دشمنان", "he:list", "primary"), btn("پاکسازی دشمنان", "he:clear", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "enemy_set":
        return "یوزرنیم یا آیدی رو به همین پیام ریپلای کن", back_keyboard_to("hm:enemy")
    if page == "enemy_del":
        return "یوزرنیم یا آیدی رو به همین پیام ریپلای کن", back_keyboard_to("hm:enemy")
    if page == "enemy_list":
        rows = sorted(M.get_self_enemies(path=db_path),
                      key=lambda r: (int(r.get("added_at") or 0),
                                     int(r.get("user_id") or 0)))
        if not rows:
            text = "لیست دشمنان خالیه."
        else:
            text = "<b>⚔️ لیست دشمنان:</b>\n" + "\n".join(_person_line(r) for r in rows)
        return text, back_keyboard_to("hm:enemy")
    if page == "enemy_cleared":
        return "لیست دشمنان پاک شد.", back_keyboard_to("hm:enemy")
    if page == "manager":
        text = ("<b>👑 مدیر:</b>\n\n<code>تنظیم مدیر</code> / <code>حذف مدیر</code>\n"
                "<code>لیست مدیران</code> / <code>پاکسازی مدیران</code>")
        kb = [
            [btn("تنظیم مدیر", "hg:set", "primary"), btn("حذف مدیر", "hg:del", "danger")],
            [btn("لیست مدیران", "hg:list", "primary"), btn("پاکسازی مدیران", "hg:clear", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "manager_set":
        return "یوزرنیم یا آیدی رو به همین پیام ریپلای کن", back_keyboard_to("hm:manager")
    if page == "manager_del":
        return "یوزرنیم یا آیدی رو به همین پیام ریپلای کن", back_keyboard_to("hm:manager")
    if page == "manager_list":
        rows = sorted(M.get_self_managers(path=db_path),
                      key=lambda r: (int(r.get("added_at") or 0),
                                     int(r.get("user_id") or 0)))
        if not rows:
            text = "لیست مدیران خالیه."
        else:
            text = "<b>👑 لیست مدیران:</b>\n" + "\n".join(_person_line(r) for r in rows)
        return text, back_keyboard_to("hm:manager")
    if page == "manager_cleared":
        return "لیست مدیران پاک شد.", back_keyboard_to("hm:manager")
    if page == "ping":
        text = "<b>🏓 پینگ:</b>\n\n<code>پینگ</code>"
        kb = [
            [btn("اجرای پینگ", "ha:ping", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "ping_wait":
        return "⏳ در حال اندازه‌گیری پینگ...", back
    if page == "install":
        text = ("<b>⬇️ نصب اتکرها:</b>\n\n<code>نصب اتکرها [N]</code>\n\n"
                "اتکرها رو توی همین گروه ادمین می‌کنه.")
        kb = [
            [btn("نصب در همین گروه", "ha:install", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "install_wait":
        return "⏳ نصب شروع شد...", back
    if page == "specs":
        text = ("<b>📊 مشخصات:</b>\n\n<code>مشخصات</code>\n\n"
                "مشخصات سلف، وضعیت دستورها و تریال ریلوی.")
        kb = [
            [btn("نمایش مشخصات", "ha:specs", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "specs_wait":
        return "⏳ در حال گرفتن مشخصات...", back
    if page == "download":
        text = ("<b>⬇️ دانلود:</b>\n\n<code>دانلود [لینک]</code>\n\n"
                "لینک پیام (t.me/...) رو به همین پیام ریپلای کن")
        return text, back
    if page == "update":
        text = ("<b>🔄 آپدیت:</b>\n\n<code>آپدیت [@یوزرنیم]</code>\n\n"
                "یوزرنیم رو به همین پیام ریپلای کن (یا خالی بفرست برای همین چت)")
        return text, back
    if page == "sticker":
        text = ("<b>🖼️ ساخت استیکر:</b>\n\n<code>ساخت استیکر</code>\n\n"
                "عکس رو به همین پیام ریپلای کن")
        return text, back
    if page == "gif":
        text = ("<b>🎞️ تبدیل به گیف:</b>\n\n<code>تبدیل به گیف</code>\n\n"
                "عکس یا ویدیو رو به همین پیام ریپلای کن")
        return text, back
    if page == "videonote":
        text = ("<b>⭕ تبدیل به ویدیو مسیج:</b>\n\n<code>تبدیل به ویدیو مسیج</code>\n\n"
                "ویدیو رو به همین پیام ریپلای کن")
        return text, back
    if page == "save":
        text = ("<b>💾 سیو:</b>\n\n<code>سیو [آیدی]</code>\n\n"
                "لینک پیام (t.me/...) رو به همین پیام ریپلای کن")
        return text, back
    if page == "id":
        text = "<b>🪪 آیدی:</b>\n\n<code>آیدی</code>"
        kb = [
            [btn("آیدی من", "hi:me", "primary")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "id_me":
        ident = extra or {"id": int(uid), "first_name": "", "username": ""}
        pid = int(ident.get("id") or uid)
        name = str(ident.get("first_name") or "").strip()
        un = str(ident.get("username") or "").strip()
        text = "<b>🪪 آیدی من:</b>\n\nآیدی عددی: <code>%d</code>" % pid
        if name != "":
            text += "\nنام: " + html.escape(name, quote=True)
        if un != "":
            text += "\nیوزرنیم: @" + html.escape(un, quote=True)
        return text, back
    if page == "sethelper":
        row = M.get_helper(uid, path=db_path) or {}
        un = str(row.get("username") or "").strip()
        status = "@" + html.escape(un, quote=True) if un != "" else "تنظیم نشده"
        text = ("<b>🤖 ست هلپر:</b>\n\n<code>ست هلپر [توکن]</code>\n<code>ست هلپر حذف</code>\n\n"
                "هلپر فعلی: " + status)
        kb = [
            [btn("حذف هلپر", "ha:helperdel", "danger")],
            [btn("حذف کامل اطلاعات", "hm:reset_all", "danger")],
            [btn("↩️ بازگشت", "hm:menu", "danger")],
        ]
        return text, kb
    if page == "helperdel_wait":
        return "⏳ در حال حذف هلپر...", back
    return MENU_TEXT, main_menu_keyboard()


# ---------- Bot API wrappers (all through the helper token) ----------

def answer(token, cb_id, text=None, alert=False, url=None):
    """answerCallbackQuery (empty on success, a visible alert on
    failure — never a silent exit). `url` is only for the legacy
    ha:miniapp callback on panels already in chats (Edit 47 made
    مینی اپ a URL button: this url answer opened nothing in Ali's
    client)."""
    d = {"callback_query_id": cb_id}
    if text is not None:
        d["text"] = text
    if alert:
        d["show_alert"] = True
    if url is not None:
        d["url"] = url
    return bot_api(token, "answerCallbackQuery", d)


# Edit 53: no Bot API sendMessage helper remains — every helper
# answer is summoned inline by the self (PV-leak root cause).


def edit_panel(token, uid, text, kb, db_path=None, chat_id=None, message_id=None,
               inline_message_id=None):
    """Edit the panel message — the port of PHP helperEditPanel:
    the inline path when the recorded state carries an
    inline_message_id (panel summoned via inline mode), else the
    chat_id/message_id form (the callback's ids, else the recorded
    ones). Edit 46 — a PHOTO panel (panel_kind='photo') is edited
    with editMessageCaption, a text panel with editMessageText;
    content past the caption limit (1024) / text limit (4096) is
    split on line boundaries, the first chunk edits the panel and
    the rest follow as new messages in the recorded panel chat
    (skipped + logged when no chat is recorded). Returns the
    parsed Bot API result of the panel edit (or None)."""
    state = M.get_panel_state(uid, path=db_path)
    # Edit 54 — an explicit inline_message_id (the tapped
    # message itself, e.g. the مشخصات specs message) wins over
    # the recorded panel identity; editing the recorded panel
    # for a specs-message tap was the «پنل آپدیت نشد» bug.
    inline_id = str(inline_message_id or "") or \
        str(state.get("inline_message_id") or "")
    cid = int(chat_id or 0) or int(state.get("panel_chat_id") or 0)
    mid = int(message_id or 0) or int(state.get("panel_message_id") or 0)
    if inline_id == "" and (not cid or not mid):
        return None
    is_photo = (state.get("panel_kind") or "text") == "photo"
    chunks = split_text(text, CAPTION_LIMIT if is_photo else 4000)
    # The PHP helper sends reply_markup as a JSON-encoded STRING
    # (helperEdit/helperEditInline both json_encode the keyboard)
    # and Telegram accepts it — the Python helper sends the same
    # wire shape, so the panel edits are byte-identical.
    kb_json = json.dumps({"inline_keyboard": kb}, ensure_ascii=False)
    method = "editMessageCaption" if is_photo else "editMessageText"
    field = "caption" if is_photo else "text"
    def _try(m, f):
        if inline_id != "":
            return bot_api(token, m, {
                "inline_message_id": inline_id,
                "parse_mode": "HTML", f: chunks[0],
                "reply_markup": kb_json})
        return bot_api(token, m, {
            "chat_id": cid, "message_id": mid,
            "parse_mode": "HTML", f: chunks[0],
            "reply_markup": kb_json})
    res = _try(method, field)
    if not (isinstance(res, dict) and res.get("ok")):
        # Edit 54 — stale panel_kind (photo<->text swap raced the
        # recorded state): retry once with the other method so
        # the first tap lands instead of looking like a
        # double-click. «message is not modified» counts as ok
        # inside bot_api's finish handling.
        desc = str((res or {}).get("description") or "").lower()
        if "not modified" not in desc:
            other = ("editMessageText" if is_photo
                     else "editMessageCaption")
            other_field = "text" if is_photo else "caption"
            retry = _try(other, other_field)
            if isinstance(retry, dict) and retry.get("ok"):
                res = retry
    if isinstance(res, dict) and res.get("ok") and len(chunks) > 1:
        # Edit 53 — overflow chunks are summoned INLINE by the
        # self into the panel chat; Bot API sendMessage to the
        # recorded chat_id lands in the helper bot's PV when the
        # panel sits in Saved Messages / a PV.
        overflow_chat = int(state.get("panel_chat_id") or 0) or cid
        if overflow_chat:
            M.queue_helper_action(uid, "panel_overflow", {
                "chat_id": overflow_chat,
                "text": "\n".join(chunks[1:])}, path=db_path)
        else:
            log("helper panel edit: overflow skipped, "
                "no panel_chat_id")
    return res


def show_page(token, uid, page, db_path=None, chat_id=None, message_id=None, extra=None,
              inline_message_id=None):
    """Render $page into the panel message (records the page in
    the state first, so the self's reply-capture knows where it
    is). Returns the parsed Bot API result (or None)."""
    M.set_panel_state(uid, path=db_path, page=page)
    state = M.get_panel_state(uid, path=db_path)
    text, kb = render_page(uid, page, state, extra=extra, db_path=db_path)
    return edit_panel(token, uid, text, kb, db_path=db_path,
                      chat_id=chat_id, message_id=message_id,
                      inline_message_id=inline_message_id)


def _show_guide(token, uid, data, db_path=None, chat_id=None, message_id=None,
                inline_message_id=None):
    """The guide page: set page=guide and edit it into the panel
    (back button only). Edit 46 — edit_panel splits by panel kind:
    a photo panel's caption takes the first <=1024 chars and the
    rest follows as text messages; a text panel takes it whole
    (Edit 43: 2768 chars, one chunk)."""
    M.set_panel_state(uid, path=db_path, page="guide")
    # Edit 61: thread the TAPPED message's inline id — relying
    # on recorded state edited a stale panel and left this one
    # stuck on دستورات (راهنما).
    return edit_panel(token, uid, guide_text(), back_keyboard(),
                      db_path=db_path, chat_id=chat_id,
                      message_id=message_id,
                      inline_message_id=inline_message_id)


def _panel_instance(uid, token, db_path=None):
    """Edit 48 — the tapped panel's own identity from its token
    (chat/message/kind recorded by the self at summon), or None
    for old panels without a token."""
    if not token:
        return None
    try:
        data = M.panel_instances104(uid, path=db_path)
        inst = data.get(token)
        return inst if isinstance(inst, dict) else None
    except Exception:
        return None


def _action_target(uid, chat_id, message_id, is_inline, db_path=None,
                   instance=None, inline_message_id=None):
    """The payload target for a helper_actions row: the callback's
    own chat/message ids in message form, the recorded panel
    identity in inline form (an inline callback carries no chat
    id at all), plus the recorded inline_message_id either way
    ('' in message form — it is cleared on every message-form
    callback)."""
    state = M.get_panel_state(uid, path=db_path)
    if instance and int(instance.get("chat_id") or 0):
        # The TAPPED panel, even if a newer summon overwrote the
        # recorded state since (the long-open-panel bug).
        return {
            "chat_id": int(instance.get("chat_id") or 0),
            "message_id": int(instance.get("message_id") or 0),
            "inline_message_id": str(inline_message_id or "")
            or str(state.get("inline_message_id") or ""),
        }
    return {
        "chat_id": int(state.get("panel_chat_id") or 0) if is_inline else int(chat_id),
        "message_id": int(state.get("panel_message_id") or 0) if is_inline else int(message_id),
        "inline_message_id": str(inline_message_id or "")
        or str(state.get("inline_message_id") or ""),
    }


# ---------- inline_query ----------

def handle_inline_query(uid, token, query, db_path=None):
    """The panel as a single result — owner only. Anyone else gets
    an EMPTY results answer (still an answer, so the query does
    not spin) — never the panel. Edit 46 — when the self handed
    over a freshly composed panel photo (panel_photo_file_id set
    at summon), the result is that cached PHOTO with the home
    caption + the three glass buttons; without a file_id (handoff
    failed / timed out) it falls back to the Edit 44/45 text
    article with the options menu, so the panel still appears.
    Edit 47 — the query TEXT tells the two summons apart: 'پنل'
    is the photo home (or its text fallback), 'گزینه ها' is the
    options menu as a TEXT article (the گزینه ها swap: the photo
    must not stay visible in the options), anything else gets no
    results. The PHP helper sends `results` as a JSON-encoded
    STRING (botWithToken json-encodes the whole payload, so
    Telegram receives results as a string) — and the panel
    demonstrably arrives on Ali's phone, so the Python helper
    sends the same wire shape instead of a bare array: identical
    bytes, zero behavioural delta."""
    qid = str(query.get("id") or "")
    from_id = int((query.get("from") or {}).get("id") or 0)
    qtext = str(query.get("query") or "").strip()
    # Edit 53 — "msg:<token>": a helper answer the SELF parked in
    # state (inline_outbox) to summon INLINE into the chat where
    # the command was typed — the پنل mechanism generalized, so
    # no answer can ever land in the helper bot's PV. Owner only,
    # exact token, payload must be fresh.
    if qtext.startswith("msg:"):
        if from_id != int(uid):
            return _answer_inline101(uid, token, {
                "inline_query_id": qid, "cache_time": 0,
                "results": "[]",
            })
        payload = None
        try:
            outbox = json.loads(
                M.get_state("inline_outbox", "", path=db_path)
                or "{}")
            payload = outbox.get(qtext[4:])
        except Exception:
            payload = None
        if not isinstance(payload, dict) or \
                int(time.time()) - int(payload.get("ts") or 0) > 300:
            return _answer_inline101(uid, token, {
                "inline_query_id": qid, "cache_time": 0,
                "results": "[]",
            })
        keyboard = payload.get("keyboard") or []
        if payload.get("file_id"):
            # Edit 54 — a cached file the self handed over
            # (sticker/gif/video/document/photo/audio) summoned
            # INLINE into the chat, so deliveries come from the
            # helper bot instead of landing in Saved/GIFs.
            kind = str(payload.get("kind") or "document")
            result = {"type": kind, "id": "msg",
                      "title": "سلف اتکر"}
            field = {"document": "document_file_id",
                     "video": "video_file_id",
                     "mpeg4_gif": "mpeg4_file_id",
                     "sticker": "sticker_file_id",
                     "photo": "photo_file_id",
                     "audio": "audio_file_id",
                     "voice": "voice_file_id"}.get(
                         kind, "document_file_id")
            result[field] = payload["file_id"]
            if kind in ("document", "video", "mpeg4_gif",
                        "photo", "audio", "voice"):
                result["caption"] = payload.get("caption") or ""
                result["parse_mode"] = "HTML"
        elif payload.get("photo_url"):
            result = {
                "type": "photo", "id": "msg",
                "photo_url": payload["photo_url"],
                "thumbnail_url": payload["photo_url"],
                "title": "سلف اتکر",
                "caption": payload.get("caption") or "",
                "parse_mode": "HTML",
            }
        else:
            result = {
                "type": "article", "id": "msg",
                "title": "سلف اتکر",
                "description": "پاسخ هلپر سلف اتکر",
                "input_message_content": {
                    "message_text": payload.get("text") or "…",
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            }
        if keyboard:
            result["reply_markup"] = {"inline_keyboard": keyboard}
        return _answer_inline101(uid, token, {
            "inline_query_id": qid, "cache_time": 0,
            "results": json.dumps([result], ensure_ascii=False),
        })
    # Edit 104: exact-summon query 'پنل:<summon_id>' /
    # 'گزینه ها:<summon_id>' — answer ONLY the record the self
    # parked for this summon (exact file_id/token), never
    # whatever panel state holds when the query lands. A
    # missing/expired record answers empty; the self retries
    # pre-click. Legacy bare queries keep working.
    _summon104 = None
    _base104 = qtext
    for _pfx in ("پنل:", "گزینه ها:"):
        if qtext.startswith(_pfx):
            _base104 = _pfx[:-1]
            _summon104 = M.get_panel_summon104(
                uid, qtext[len(_pfx):], path=db_path)
            break
    if from_id != int(uid) or _base104 not in ("پنل", "گزینه ها") \
            or (":" in qtext and _summon104 is None):
        return _answer_inline101(uid, token, {
            "inline_query_id": qid, "cache_time": 0, "results": "[]",
        })
    qtext = _base104
    if qtext == "گزینه ها":
        result = {
            "type": "article",
            "id": "menu",
            "title": "گزینه‌های سلف اتکر",
            "description": "گزینه‌های سلف اتکر — روی پنل بزن تا بیاد",
            "input_message_content": {
                "message_text": MENU_TEXT, "parse_mode": "HTML",
            },
            "reply_markup": {"inline_keyboard": main_menu_keyboard(
                (_summon104 or {}).get("token")
                or M.panel_pending_token104(uid, path=db_path))},
        }
        return _answer_inline101(uid, token, {
            "inline_query_id": qid, "cache_time": 0,
            "results": json.dumps([result], ensure_ascii=False),
        })
    state = M.get_panel_state(uid, path=db_path)
    # Edit 104: exact file_id from the summon record wins;
    # legacy bare query falls back to recorded state.
    file_id = str((_summon104 or {}).get("file_id")
                  if _summon104 is not None
                  else state.get("panel_photo_file_id") or "")
    # Edit 97: a photo file_id from a PREVIOUS helper bot (or a
    # diverged db) makes Telegram reject answerInlineQuery —
    # the self saw no_result forever (main owners). Answer,
    # CHECK the result, and on rejection clear the file_id
    # (mirrored to both dbs) and answer the text article.
    if file_id:
        _media116 = ((_summon104 or {}).get("media")
                     if _summon104 is not None
                     else state.get("panel_media_kind"))
        result = {
            "type": ("mpeg4_gif" if _media116 == "animation"
                     else "photo"),
            "id": "panel",
            ("mpeg4_file_id" if _media116 == "animation"
             else "photo_file_id"): file_id,
            "title": "پنل سلف اتکر",
            "description": "دستورات سلف اتکر — روی پنل بزن تا بیاد",
            "caption": MENU_TEXT,
            "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": home_keyboard(
                (_summon104 or {}).get("token")
                or M.panel_pending_token104(uid, path=db_path))},
        }
        res = _answer_inline101(uid, token, {
            "inline_query_id": qid, "cache_time": 0,
            "results": json.dumps([result], ensure_ascii=False),
        })
        if res and res.get("ok"):
            return res
        log("helper %d: photo inline answer rejected (%s) — "
            "clearing stale file_id, answering text"
            % (int(uid), (res or {}).get("description") or res))
        try:
            M.clear_panel_photo104(uid, path=db_path)
        except Exception:
            pass
    result = {
        "type": "article",
        # Edit 104: distinct id so the self records kind=text
        # (it used to record photo and caption-edit a text).
        "id": "panel-text",
        "title": "پنل سلف اتکر",
        "description": "دستورات سلف اتکر — روی پنل بزن تا بیاد",
        "input_message_content": {
            "message_text": MENU_TEXT, "parse_mode": "HTML",
        },
        "reply_markup": {"inline_keyboard": main_menu_keyboard(
            (_summon104 or {}).get("token")
            or M.panel_pending_token104(uid, path=db_path))},
    }
    return _answer_inline101(uid, token, {
        "inline_query_id": qid, "cache_time": 0,
        "results": json.dumps([result], ensure_ascii=False),
    })


# ---------- message (the Edit 46 photo handoff) ----------

def handle_message(uid, token, message, db_path=None):
    """A plain message to the helper bot. SILENT by design — the
    helper never replies to messages. The one thing it acts on
    (Edit 46): a PHOTO from this token's owner while the panel
    photo handoff is pending (the self composing پنل): the largest
    size's Bot API file_id is stored in helper_panel_state and the
    pending flag cleared, so the self's inline query answers with
    the cached photo. A stranger's photo, a photo with no handoff
    pending, a stale pending flag (older than the TTL), and every
    other message are ignored. Returns True when a file_id was
    stored."""
    try:
        from_id = int((message.get("from") or {}).get("id") or 0)
        # Edit 54 — helper-delivery handoff: the self uploads a
        # file to this chat with caption 'delivery:<token>'; the
        # Bot API file_id is parked for the self to summon the
        # file inline into the target chat (or PV it). Checked
        # before the panel-photo handoff so the two never mix.
        caption = str(message.get("caption") or "")
        if from_id == int(uid) and caption.startswith("delivery:"):
            dtoken = caption.split(":", 1)[1].strip()
            found = None
            for kind in ("sticker", "animation", "video",
                         "document", "audio", "voice"):
                obj = message.get(kind)
                if isinstance(obj, dict) and obj.get("file_id"):
                    found = (kind, str(obj["file_id"]))
                    break
            if found is None and isinstance(
                    message.get("photo"), list) \
                    and message["photo"]:
                sizes = [p for p in message["photo"]
                         if isinstance(p, dict)
                         and p.get("file_id")]
                if sizes:
                    largest = max(
                        sizes,
                        key=lambda p: (
                            int(p.get("width") or 0)
                            * int(p.get("height") or 0),
                            int(p.get("file_size") or 0)))
                    found = ("photo", str(largest["file_id"]))
            if found and dtoken:
                M.set_state(
                    "helper_delivery_file_" + dtoken,
                    json.dumps({"kind": found[0],
                                "file_id": found[1],
                                "ts": int(time.time())}),
                    path=db_path)
                return True
            return False
        photos = message.get("photo")
        # Edit 116: animated night panel handoff arrives as
        # Bot API animation (or document) with panel-photo tag.
        _anim116 = message.get("animation") or \
            message.get("document")
        if from_id == int(uid) and \
                caption.startswith("panel-photo:") and \
                isinstance(_anim116, dict) and \
                _anim116.get("file_id"):
            _parts = caption.split(":")
            try:
                _ts = float(_parts[1]) if len(_parts) > 1 else 0
                if _ts > 1e11:
                    _ts /= 1000.0
                _minute = int(_parts[2]) if len(_parts) > 2 \
                    else int(_ts // 60)
                if len(_parts) > 3 and \
                        int(_parts[3]) != int(uid):
                    return False
            except (TypeError, ValueError):
                _ts, _minute = time.time(), int(time.time() // 60)
            _fid = str(_anim116["file_id"])
            _meta = M.set_panel_photo_meta104(
                uid, _fid, _minute, ts=_ts, path=db_path,
                media="animation")
            if str(_meta.get("file_id") or "") != _fid:
                return False
            M.set_panel_state(uid, path=db_path,
                              panel_photo_file_id=_fid,
                              panel_photo_pending=0)
            log("helper %d: panel animation file_id stored"
                % int(uid))
            return True
        if from_id != int(uid) or not isinstance(photos, list) or not photos:
            return False
        # Edit 62: a caption-tagged panel photo (panel-photo:<ts>,
        # sent by the self's handoff) is stored WHENEVER it is
        # processed. The old pending-flag-only rule dropped the
        # photo when this poll loop was busy past the self's
        # wait — the self cleared pending, the late photo was
        # ignored, and the next پنل repeated the slow text
        # fallback («گاهی بدون عکس»). The pending rule stays as
        # the fallback for an untagged in-flight photo.
        tagged = caption.startswith("panel-photo:")
        state = M.get_panel_state(uid, path=db_path)
        pending = int(state.get("panel_photo_pending") or 0)
        if not tagged and (not pending or int(time.time())
                           - pending > M.PANEL_PHOTO_PENDING_TTL):
            return False
        sizes = [p for p in photos if isinstance(p, dict) and p.get("file_id")]
        if not sizes:
            return False
        largest = max(
            sizes,
            key=lambda p: (int(p.get("width") or 0)
                           * int(p.get("height") or 0),
                           int(p.get("file_size") or 0)))
        # Edit 104: caption panel-photo:<ts_ms>:<minute>:<uid>
        # — store monotonic by (minute, ts): a late old handoff
        # never overwrites the fresh photo. Legacy
        # panel-photo:<ts> keeps working (minute from ts).
        _parts = caption.split(":")
        try:
            _ts = float(_parts[1]) if len(_parts) > 1 else 0
            if _ts > 1e11:
                _ts /= 1000.0
            _minute = int(_parts[2]) if len(_parts) > 2 \
                else int(_ts // 60)
        except (TypeError, ValueError):
            _ts, _minute = time.time(), int(time.time() // 60)
        if len(_parts) > 3:
            try:
                if int(_parts[3]) != int(uid):
                    return False
            except (TypeError, ValueError):
                return False
        _meta = M.set_panel_photo_meta104(
            uid, str(largest["file_id"]), _minute, ts=_ts,
            path=db_path)
        if str(_meta.get("file_id") or "") != \
                str(largest["file_id"]):
            log("helper %d: stale panel photo ignored "
                "(minute %s)" % (int(uid), _minute))
            return False
        M.set_panel_state(uid, path=db_path,
                          panel_photo_file_id=str(largest["file_id"]),
                          panel_photo_pending=0)
        log("helper %d: panel photo file_id stored" % int(uid))
        return True
    except Exception as e:
        log("helper message handling failed:", e)
        return False


def _queue_panel_swap(uid, action, payload, db_path=None):
    """Queue one Edit 47 home<->menu swap / close action for the
    self, unless the same action is already pending (a double-tap
    on گزینه ها must not delete the freshly summoned menu and
    summon it again). Returns True when queued."""
    # Edit 106: claimed ('running') rows count too — a swap
    # already executing must not be queued a second time.
    if M.helper_action_active106(uid, action, path=db_path):
        return False
    M.queue_helper_action(uid, action, payload, path=db_path)
    return True


def is_active_subscriber(user_id):
    """Edit 46 — the مینی اپ access check: Ali always has access;
    anyone else needs an ACTIVE, unexpired selfbot_accounts row
    (the self-maker registry, main db)."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    if uid == M.OWNER_ID:
        return True
    # Edit 61: one live rule everywhere (see M.subscription_live).
    return M.subscription_live(M.get_account_row(uid))


# ---------- callback_query ----------

def _handle_game_callback(uid, token, cb, db_path=None):
    """Edit 52/53 — دوز move / dice-match join taps (any player).
    Edit 53: boards are INLINE messages; callback data carries
    the game token (hg:move:<token>:<cell>, hg2:join:<token>)
    and state lives in game_tok_<token>. The tap's
    inline_message_id is stored into the game state so the self
    can edit the match on dice rolls (rolls are detected by the
    self account — the bot may not see group replies)."""
    import games52
    data = str(cb.get("data") or "")
    cb_id = str(cb.get("id") or "")
    from_user = cb.get("from") or {}
    from_id = int(from_user.get("id") or 0)
    from_name = (from_user.get("first_name") or "بازیکن").strip()
    inline_id = str(cb.get("inline_message_id") or "")
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id") or 0)
    msg_id = int(msg.get("message_id") or 0)
    parts = data.split(":")
    if data.startswith("hg:noop"):
        # Edit 54 — inert board cells (finished/empty): answer
        # silently, never an alert.
        answer(token, cb_id)
        return True
    gtoken = parts[2] if len(parts) > 2 else ""
    if not gtoken:
        answer(token, cb_id, "بازی پیدا نشد", alert=True)
        return True
    if not M.self_is_on(path=db_path):
        answer(token, cb_id,
               "سلف خاموشه — از وضعیت سلف روشنش کن", alert=True)
        return True
    key = "game_tok_" + gtoken
    try:
        state = json.loads(M.get_state(key, "", path=db_path) or "{}")
    except Exception:
        state = {}
    if not state:
        answer(token, cb_id, "این بازی تموم شده", alert=True)
        return True
    if inline_id:
        state["inline_message_id"] = inline_id
    if chat_id:
        state["chat_id"] = chat_id
    if msg_id:
        state["msg_id"] = msg_id

    def save():
        M.set_state(key, json.dumps(state, ensure_ascii=False),
                    path=db_path)
        cid = int(state.get("chat_id") or 0)
        mid = int(state.get("msg_id") or 0)
        if cid and mid:
            M.set_state("game_msg_%d_%d" % (cid, mid), gtoken,
                        path=db_path)

    def edit(text, keyboard):
        if inline_id:
            bot_api(token, "editMessageText", {
                "inline_message_id": inline_id, "text": text,
                "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard}})
        elif chat_id and msg_id:
            bot_api(token, "editMessageText", {
                "chat_id": chat_id, "message_id": msg_id,
                "text": text, "parse_mode": "HTML",
                "reply_markup": {"inline_keyboard": keyboard}})

    if data.startswith("hg:move:"):
        game = games52.TicTacToe.from_dict(state["game"])
        if not game.started and from_id != int(state.get("host_uid") or 0):
            ok, reason = game.join(from_id, from_name)
            if not ok:
                answer(token, cb_id, reason, alert=True)
                return True
        try:
            index = int(parts[3])
        except (IndexError, TypeError, ValueError):
            index = -1
        ok, reason = game.move(from_id, index)
        state["game"] = game.to_dict()
        save()
        if not ok:
            answer(token, cb_id, reason, alert=True)
            return True
        text, kb = games52.ttt_message(game, gtoken)
        edit(text, kb)
        answer(token, cb_id)
        return True
    # hg2:join — dice match second player.
    match = games52.DiceMatch.from_dict(state["game"])
    ok, reason = match.join(from_id, from_name)
    if not ok:
        answer(token, cb_id, reason, alert=True)
        return True
    state["game"] = match.to_dict()
    save()
    # Edit 54 — single source of truth: after the guest joins,
    # dice_message drops the پیوستن button (join/confirm/cancel
    # buttons are removed once their action is done).
    text, kb = games52.dice_message(match, gtoken)
    edit(text, kb)
    answer(token, cb_id)
    return True


def handle_callback(uid, token, cb, db_path=None):
    """Route one callback_query — the faithful port of the PHP
    handler (Edit 44 shape): the target is determined BEFORE any
    answer, and each callback is answered EXACTLY ONCE (empty on
    success, a VISIBLE Persian alert + a log line on every
    failure path; the whole routing is in try/except). The panel
    is sent via inline mode, so EVERY tap's callback carries
    inline_message_id and NO message object — the target is the
    inline id in that form, the message's chat + message ids in
    the message form. Returns True when the callback was handled
    (answered), False only when there was nothing to answer with
    (no callback id at all)."""
    data = str(cb.get("data") or "")
    cb_id = str(cb.get("id") or "")
    if not cb_id:
        return False
    from_id = int((cb.get("from") or {}).get("id") or 0)
    inline_id = str(cb.get("inline_message_id") or "")
    is_inline = inline_id != ""
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id") or 0)
    msg_id = int(msg.get("message_id") or 0)
    answered = [False]

    def answer_ok():
        if answered[0]:
            return
        answered[0] = True
        answer(token, cb_id)

    def answer_fail(alert_text, log_detail):
        log("helper panel callback failed:", log_detail)
        if answered[0]:
            return
        answered[0] = True
        answer(token, cb_id, alert_text, alert=True)

    def finish_edit(res):
        if isinstance(res, dict) and res.get("ok"):
            answer_ok()
        elif isinstance(res, dict) \
                and "not modified" in str(res.get("description") or ""):
            # A double-tap on the page already shown: Telegram
            # refuses the identical edit — that is not a failure.
            answer_ok()
        else:
            answer_fail("پنل به‌روز نشد — دوباره تلاش کن",
                        "data=" + data + " panel edit failed: "
                        + json.dumps(res, ensure_ascii=False))
        return True

    # Edit 52 — بازی moves/joins: the SECOND player is not the
    # panel owner, so hg:move / hg2:join bypass the owner gate
    # (game logic itself enforces turns/players).
    if data.startswith(("hg:move:", "hg2:join:", "hg:noop")):
        return _handle_game_callback(uid, token, cb, db_path=db_path)

    if from_id != int(uid):
        # Edit 46/47 — the ONE button a non-owner may use: مینی اپ
        # (a URL button now, so this only fires for panels already
        # in chats), and only with an active subscription (Ali's
        # rule; the main owner is never denied). Every other
        # non-owner tap: an alert, and NO edit (and no
        # panel-identity record — their tap must not hijack the
        # owner's panel).
        if data == "ha:miniapp":
            if is_active_subscriber(from_id):
                answer(token, cb_id, url=MINIAPP_URL)
            else:
                answer(token, cb_id, "شما دسترسی ندارید", alert=True)
            answered[0] = True
            return True
        answer(token, cb_id, "این پنل فقط برای صاحب سلفه", alert=True)
        answered[0] = True
        return True
    if not is_inline and (not chat_id or not msg_id):
        # Owner tap with neither form: nothing to edit. Visible
        # alert (not a silent exit) + the raw shape for the logs.
        answer_fail("پنل در دسترس نیست — دوباره پنل رو باز کن",
                    "data=" + data + " no target: id=" + cb_id
                    + " has_message=" + ("1" if "message" in cb else "0")
                    + " has_inline_message_id="
                    + ("1" if "inline_message_id" in cb else "0"))
        return True
    # Record the panel identity on EVERY owner callback, so the
    # self's reply-capture knows which message to watch. Inline
    # form: set ONLY inline_message_id — panel_chat_id /
    # panel_message_id hold the summon-recorded values the self's
    # reply-capture needs, and an inline callback carries no chat
    # id at all. Message form: set chat+message ids as before AND
    # clear inline_message_id.
    # Edit 50 — Shorts picker taps (hq:) are NOT the panel: they
    # must not overwrite the recorded panel identity.
    # Edit 53 — hreg/hsp/hac decision taps are NOT the panel
    # either (specs/counter/autoclicker inline messages).
    if data.startswith(("hq:", "hreg:", "hsp:", "hac54:",
                        "hac:continue", "hac:leave", "hls:",
                        "hdel:")):
        # Edit 54 — autoclicker checklist taps, lastseen
        # destination and delete-account confirms are NOT the
        # panel either; recording them would hijack the panel
        # identity (and the autoclicker لغو tap was eaten as
        # registration in Edit 53).
        pass
    elif is_inline:
        M.set_panel_state(uid, path=db_path, inline_message_id=inline_id)
    else:
        M.set_panel_state(uid, path=db_path, panel_chat_id=chat_id,
                          panel_message_id=msg_id, inline_message_id="")
    # Edit 48 — panel-instance token (hm:menu:<tok> / hm:home:<tok>
    # / ha:close:<tok>): the tapped panel's own identity.
    panel_token = ""
    for _prefix in ("hm:menu:", "hm:home:", "ha:close:"):
        if data.startswith(_prefix):
            panel_token = data[len(_prefix):]
            data = _prefix[:-1]
            break
    instance = _panel_instance(uid, panel_token, db_path=db_path)
    # Edit 54 — panel idle auto-close: every owner panel tap is
    # activity (non-panel taps above do not count).
    if not data.startswith(("hq:", "hreg:", "hsp:", "hac54:",
                            "hac:continue", "hac:leave", "hls:",
                            "hdel:")):
        try:
            M.touch_panel_instance(
                panel_token, chat_id, msg_id, inline_id,
                path=db_path, uid=uid)
        except Exception:
            pass
    try:
        # Edit 48 — وضعیت سلف OFF: panel navigation, the guide,
        # the status toggle, close and the mini app still work;
        # every feature page/action is refused with an alert.
        if not M.self_is_on(path=db_path) and data not in (
                "hm:menu", "hm:home", "hm:guide", "hm:selfstatus",
                "ht:self_enabled", "ha:close", "ha:miniapp",
                "hp:guide", "hp:menu") \
                and not data.startswith(("hq:cancel:", "hreg:",
                                        "hsoon:", "hac:leave",
                                        "hac54:cancel", "hdel:")):
            answer(token, cb_id,
                   "سلف خاموشه — از وضعیت سلف روشنش کن", alert=True)
            answered[0] = True
            return True
        # Edit 57 — global kill-switch gate: disabled feature
        # pages/actions refused for everyone (cancel/close/menu/
        # home/self-status always pass so nobody gets locked in).
        _gfeat = None
        if data.startswith("hm:"):
            _gfeat = data[3:].split(":")[0]
        elif data.startswith("ht:"):
            _gfeat = {"recent_on": "recent",
                      "downloader_on": "downloader",
                      "video_link_on": "videolink"}.get(
                          data[3:], data[3:])
        elif data.startswith("hsoon:"):
            _gfeat = ("autoclicker_soon"
                      if data == "hsoon:autoclicker" else data[6:])
        elif data.startswith("hdel:"):
            _gfeat = "delete_account"
        elif data.startswith(("hs:", "hsp:")):
            _gfeat = "spam"
        elif data.startswith("hd:"):
            _gfeat = "delete"
        elif data.startswith("hv:"):
            _gfeat = "pv"
        elif data.startswith("hac54:") and "cancel" not in data:
            _gfeat = "autoclicker"
        if _gfeat and _gfeat not in ("menu", "home", "selfstatus") \
                and not M.global_feature_enabled(_gfeat):
            answer(token, cb_id,
                   "این گزینه توسط مالک اصلی غیرفعال شده",
                   alert=True)
            answered[0] = True
            return True
        # Legacy (Edit 41) aliases.
        if data == "hp:guide" or data == "hp:menu":
            if data == "hp:menu":
                return finish_edit(show_page(token, uid, "menu", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            return finish_edit(_show_guide(token, uid, data, db_path=db_path,
                                           chat_id=chat_id, message_id=msg_id,
                                           inline_message_id=inline_id or None))

        # Pages.
        if data.startswith("hm:"):
            page = data[3:]
            if page == "guide":
                return finish_edit(_show_guide(token, uid, data, db_path=db_path,
                                               chat_id=chat_id, message_id=msg_id,
                                               inline_message_id=inline_id or None))
            if page not in _KNOWN_PAGES:
                answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown hm: page")
                return True
            # Edit 47 — the photo must not stay visible in the
            # options, and بازگشت must bring back the UPDATED
            # photo: a photo message cannot be edited into a text
            # one, so home<->menu transitions are swaps executed
            # by the SELF (delete + inline summon). گزینه ها from
            # the photo home (kind='photo') queues panel_menu;
            # بازگشت from the text menu (kind='menu') — or from an
            # old photo sub-page — queues panel_home (fresh
            # compose). The 'text' article fallback keeps editing
            # in place, exactly as before. The callback is answered
            # at once so the spinner stops; the swap lands ~1s
            # later (the self polls the queue every 0.5s).
            if page in ("menu", "home"):
                kind = ((instance or {}).get("kind")
                        or M.get_panel_state(uid, path=db_path)
                        .get("panel_kind") or "text")
                if page == "menu" and kind == "photo":
                    _queue_panel_swap(
                        uid, "panel_menu",
                        _action_target(uid, chat_id, msg_id, is_inline,
                                       db_path=db_path,
                                       instance=instance),
                        db_path=db_path)
                    M.set_panel_state(uid, path=db_path, page="menu",
                                      awaiting="")
                    answer_ok()
                    return True
                if page == "home" and kind in ("photo", "menu"):
                    _queue_panel_swap(
                        uid, "panel_home",
                        _action_target(uid, chat_id, msg_id, is_inline,
                                       db_path=db_path,
                                       instance=instance),
                        db_path=db_path)
                    M.set_panel_state(uid, path=db_path, page="home",
                                      awaiting="")
                    answer_ok()
                    return True
            if page in _AWAITING_PAGES:
                M.set_panel_state(uid, path=db_path, page=page,
                                  awaiting=_AWAITING_PAGES[page])
            else:
                M.set_panel_state(uid, path=db_path, page=page, awaiting="")
            return finish_edit(show_page(token, uid, page, db_path=db_path,
                                         chat_id=chat_id, message_id=msg_id,
                                         inline_message_id=inline_id or None))

        # Toggles: flip via the ONE set_toggle path, then re-render
        # the page the toggle belongs to, with the live ✓/✗ + style.
        if data == "ht:self_enabled":
            # Edit 48 — وضعیت سلف toggle: flip the persisted state,
            # tell the self (stop spam / restore or resume the
            # profile clocks), re-render the status page.
            now_on = not M.self_is_on(path=db_path)
            M.set_state("self_enabled", "1" if now_on else "0",
                        path=db_path)
            M.queue_helper_action(
                uid, "self_status",
                _action_target(uid, chat_id, msg_id, is_inline,
                               db_path=db_path, instance=instance),
                path=db_path)
            M.set_panel_state(uid, path=db_path, page="selfstatus",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "selfstatus", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data.startswith("ht:"):
            key = data[3:]
            if key not in TOGGLE_KEYS:
                answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown toggle key")
                return True
            toggles = get_toggles(uid, path=db_path)
            set_toggle(uid, key, not toggles.get(key), path=db_path)
            # Edit 50 — clock/font toggles apply THAT SECOND: tell
            # the self to tick now instead of waiting for the next
            # minute boundary (the typed commands already do).
            if key in ("clock_on", "font_clock_on", "bio_clock_on",
                       "font_bio_clock_on"):
                M.queue_helper_action(
                    uid, "clock_apply",
                    _action_target(uid, chat_id, msg_id, is_inline,
                                   db_path=db_path, instance=instance),
                    path=db_path)
            owning = _TOGGLE_PAGES.get(key, "menu")
            return finish_edit(show_page(token, uid, owning, db_path=db_path,
                                         chat_id=chat_id, message_id=msg_id))

        # Edit 50 — حذف flow: انتخاب عدد (glass 50/150/200/250 or a
        # typed reply), then شروع حذف queues the run for the self
        # (progress edits come from the self).
        if data.startswith("hd:"):
            rest = data[3:]
            if rest == "count":
                M.set_panel_state(uid, path=db_path,
                                  page="delete_count",
                                  awaiting="delete_count")
                return finish_edit(show_page(
                    token, uid, "delete_count", db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            if rest.startswith("count:"):
                try:
                    n = int(rest[6:])
                except (TypeError, ValueError):
                    n = 0
                if n < 1 or n > M.DELETE_MAX:
                    answer_fail("عدد باید بین ۱ و ۱۰۰۰ باشه",
                                "data=" + data + " invalid delete count")
                    return True
                M.set_state("delete_count", str(n), path=db_path)
                M.set_panel_state(uid, path=db_path, page="delete",
                                  awaiting="")
                return finish_edit(show_page(
                    token, uid, "delete", db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            if rest == "start":
                try:
                    n = int(M.get_state("delete_count", "0",
                                        path=db_path) or 0)
                except (TypeError, ValueError):
                    n = 0
                if n < 1 or n > M.DELETE_MAX:
                    answer_fail("اول عدد رو انتخاب کن",
                                "data=" + data + " delete start no count")
                    return True
                payload = _action_target(
                    uid, chat_id, msg_id, is_inline, db_path=db_path,
                    instance=instance)
                payload["count"] = n
                M.queue_helper_action(uid, "delete_start", payload,
                                      path=db_path)
                M.set_panel_state(uid, path=db_path,
                                  page="delete_running", awaiting="")
                return finish_edit(show_page(
                    token, uid, "delete_running", db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            answer_fail("دستور ناشناخته‌ست",
                        "data=" + data + " unknown hd: action")
            return True

        # Edit 50 — پیوی toggles: lock/block flip the persisted
        # state (typed commands mirror it); mute/ban toggles clear
        # their per-user list when anyone is in it.
        if data.startswith("hv:"):
            sub = data[3:]
            if sub == "lock":
                now_on = not M.pv_lock_is_on(path=db_path)
                M.set_state("pv_lock_on", "1" if now_on else "0",
                            path=db_path)
                M._pv_user_set_save("pv_lock_notified", set(),
                                    path=db_path)
            elif sub == "block":
                now_on = not M.pv_block_is_on(path=db_path)
                M.set_state("pv_block_on", "1" if now_on else "0",
                            path=db_path)
            elif sub == "mute":
                if M.pv_muted_users(path=db_path):
                    M._pv_user_set_save("pv_muted", set(),
                                        path=db_path)
                    M.set_state("pv_muted_exp", "{}", path=db_path)
                else:
                    answer(token, cb_id,
                           "کسی سکوت نیست — سکوت رو روی پیام طرف "
                           "ریپلای کن یا توی پیویش بزن", alert=True)
                    answered[0] = True
                    return True
            elif sub == "ban":
                if M.pv_banned_users(path=db_path):
                    M._pv_user_set_save("pv_banned", set(),
                                        path=db_path)
                    M.set_state("pv_banned_exp", "{}", path=db_path)
                else:
                    answer(token, cb_id,
                           "کسی بن نیست — بن پیوی رو روی پیام طرف "
                           "ریپلای کن یا توی پیویش بزن", alert=True)
                    answered[0] = True
                    return True
            else:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hv: action")
                return True
            M.set_panel_state(uid, path=db_path, page="pv",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "pv", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))

        # Edit 61 — دستیار سلف toggle (key via mini app only).
        if data == "hai:toggle":
            _on = M.ai_assistant_is_on(path=db_path)
            M.set_state("ai_assistant_on", "0" if _on else "1",
                        path=db_path)
            answer_ok()
            answered[0] = True
            return finish_edit(show_page(
                token, uid, "ai", db_path=db_path,
                chat_id=chat_id, message_id=msg_id,
                inline_message_id=inline_id or None))
        # Edit 53 — placeholders (اتو کلیکر/هوش مصنوعی/دیلیت اکانت):
        # completed next update; a clean «به زودی» alert only.
        if data.startswith("hsoon:"):
            answer(token, cb_id, "به زودی ✨", alert=True)
            answered[0] = True
            return True
        # Edit 54 — autoclicker engine callbacks (لغو / choice):
        # routed to the self's engine, never a panel tap.
        if data.startswith("hac54:"):
            parts = data.split(":")
            payload = {"run_id": parts[2] if len(parts) > 2 else "",
                       "inline_message_id": inline_id}
            if len(parts) > 1 and parts[1] == "cancel":
                M.queue_helper_action(
                    uid, "autoclicker_cancel", payload,
                    path=db_path)
                answer(token, cb_id, "لغو شد")
            elif len(parts) > 1 and parts[1] == "choice":
                payload["choice"] = parts[3] if len(parts) > 3 \
                    else ""
                M.queue_helper_action(
                    uid, "autoclicker_choice", payload,
                    path=db_path)
                answer_ok()
            else:
                answer_ok()
            answered[0] = True
            return True
        # Edit 54 — دیلیت اکانت double confirm (exact texts).
        if data == "hdel:start":
            M.set_panel_state(uid, path=db_path,
                              page="delete_account", awaiting="")
            return finish_edit(show_page(
                token, uid, "delete_account", db_path=db_path,
                chat_id=chat_id, message_id=msg_id,
                inline_message_id=inline_id or None))
        if data == "hdel:confirm2":
            M.set_panel_state(uid, path=db_path,
                              page="delete_account2", awaiting="")
            return finish_edit(show_page(
                token, uid, "delete_account2", db_path=db_path,
                chat_id=chat_id, message_id=msg_id,
                inline_message_id=inline_id or None))
        if data == "hdel:cancel":
            # Typed-command confirm cancel: edit ONLY the tapped
            # message, never hijack the recorded panel identity.
            edit_panel(token, uid,
                       "❌ حذف اکانت کنسل شد.", [],
                       db_path=db_path, chat_id=chat_id,
                       message_id=msg_id,
                       inline_message_id=inline_id or None)
            answer_ok()
            return True
        if data == "hdel:go":
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance,
                inline_message_id=inline_id or None)
            payload["confirmed"] = True
            M.queue_helper_action(uid, "delete_account", payload,
                                  path=db_path)
            # Confirm buttons removed once the action is done.
            edit_panel(token, uid,
                       "⏳ در حال بررسی حذف اکانت…", [],
                       db_path=db_path, chat_id=chat_id,
                       message_id=msg_id,
                       inline_message_id=inline_id or None)
            answer_ok()
            return True
        # Edit 54 — چک لست سین destination choice (after the
        # person is chosen; not a panel tap).
        if data.startswith("hls:dest:"):
            dest = data[len("hls:dest:"):]
            if dest not in ("saved", "helper"):
                answer_ok()
                return True
            M.set_state("lastseen_dest", dest, path=db_path)
            payload = {"dest": dest,
                       "inline_message_id": inline_id}
            M.queue_helper_action(uid, "lastseen_dest_choice",
                                  payload, path=db_path)
            edit_panel(
                token, uid,
                "👁️ چک لست سین روشن شد — گزارش‌ها میان توی %s."
                % ("هلپر بات" if dest == "helper" else "سیو مسیج"),
                [], db_path=db_path, chat_id=chat_id,
                message_id=msg_id,
                inline_message_id=inline_id or None)
            answer_ok()
            return True
        # Edit 54 — انتخاب روش اسپم.
        if data.startswith("hspam:set:"):
            method = data[len("hspam:set:"):]
            if method not in ("account", "helper"):
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " bad spam method")
                return True
            M.set_state("spam_method", method, path=db_path)
            M.set_panel_state(uid, path=db_path,
                              page="spam_method", awaiting="")
            return finish_edit(show_page(
                token, uid, "spam_method", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        # Edit 53 — inline registration taps: the SELF clicks its
        # own button once right after summoning an inline message
        # so the inline_message_id lands in state for later edits;
        # a later REAL tap (>5s after registration) is the stop
        # button (توقف شمارش / لغو ...).
        if data.startswith("hreg:"):
            parts = data.split(":")
            flow = parts[1] if len(parts) > 1 else ""
            reg_token = parts[2] if len(parts) > 2 else ""
            reg_key = "inline_reg_%s_%s" % (flow, reg_token)
            try:
                existing = json.loads(
                    M.get_state(reg_key, "", path=db_path) or "{}")
            except Exception:
                existing = {}
            now_ts = int(time.time())
            if not existing.get("inline_message_id"):
                M.set_state(reg_key, json.dumps({
                    "inline_message_id": inline_id,
                    "chat_id": chat_id, "msg_id": msg_id,
                    "ts": now_ts}), path=db_path)
                answer_ok()
                return True
            if now_ts - int(existing.get("ts") or 0) <= 5:
                answer_ok()
                return True
            stop_actions = {"counter": ("counter", {"on": False}),
                            "delete": ("delete_stop", {}),
                            "autoclicker": ("autoclicker_cancel", {}),
                            "cleanup": ("cleanup_cancel", {})}
            if flow in stop_actions:
                act, payload = stop_actions[flow]
                payload = dict(payload)
                payload["chat_id"] = chat_id
                payload["inline_message_id"] = inline_id
                M.queue_helper_action(uid, act, payload,
                                      path=db_path)
                answer(token, cb_id, "متوقف شد")
                answered[0] = True
                return True
            answer_ok()
            return True
        # Edit 53 — recent group/channel toggles.
        if data.startswith("hrc:"):
            kind = data[4:]
            keys = {"group": "recent_group_on",
                    "channel": "recent_channel_on"}
            if kind not in keys:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hrc: action")
                return True
            now_on = M.get_state(keys[kind], "0",
                                 path=db_path) != "1"
            M.set_state(keys[kind], "1" if now_on else "0",
                        path=db_path)
            M.set_panel_state(uid, path=db_path, page="recent",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "recent", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        # Edit 53 — group guard toggles for the panel's group.
        if data.startswith("hgg:"):
            sub = data[4:]
            state = M.get_panel_state(uid, path=db_path)
            try:
                panel_chat = int(chat_id
                                 or state.get("panel_chat_id") or 0)
            except (TypeError, ValueError):
                panel_chat = 0
            if sub.startswith("cmd:"):
                # Edit 54 — action-command button: status/how-to
                # page (works wherever the panel is; the command
                # itself runs in the group by reply/@username).
                page = "group_cmd:" + sub[4:]
                M.set_panel_state(uid, path=db_path, page=page,
                                  awaiting="")
                return finish_edit(show_page(
                    token, uid, page, db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            if panel_chat >= 0:
                answer(token, cb_id,
                       "پنل رو توی خود گروه باز کن", alert=True)
                answered[0] = True
                return True
            guards = M.group_guards(panel_chat, path=db_path)
            if sub in M.GROUP_GUARD_KEYS:
                guards[sub] = not guards.get(sub)
                M.group_guards_save(panel_chat, guards,
                                    path=db_path)
            elif sub == "filter_add":
                M.set_panel_state(uid, path=db_path, page="group",
                                  awaiting="group_filter_word")
                return finish_edit(edit_panel(
                    token, uid,
                    "<b>🚫 فیلتر کلمه گروه:</b>\n\n"
                    "کلمه رو به همین پیام ریپلای کن.",
                    back_keyboard_to("hm:group"), db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            elif sub == "filter_clear":
                guards["words"] = []
                M.group_guards_save(panel_chat, guards,
                                    path=db_path)
            else:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hgg: action")
                return True
            M.set_panel_state(uid, path=db_path, page="group",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "group", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        # Edit 50/53 — پنل photo options. قیمت ارز taps are
        # hn:cur:<key> (picker); مشخصات/بیوگرافی stay toggles.
        if data.startswith("hn:cur:"):
            cur = data[len("hn:cur:"):]
            if cur not in M.CURRENCY_KEYS:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown currency")
                return True
            selected = M.panel_currencies(path=db_path)
            if cur in selected:
                selected.remove(cur)
            else:
                selected.append(cur)
            M.set_state("panel_currencies",
                        ",".join(k for k in M.CURRENCY_KEYS
                                 if k in selected),
                        path=db_path)
            M.set_state("panel_opt_currency",
                        "1" if selected else "0", path=db_path)
            M.set_panel_state(uid, path=db_path,
                              page="panelcurrency", awaiting="")
            return finish_edit(show_page(
                token, uid, "panelcurrency", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data == "hn:noop":
            # Edit 56 — display-only rows (رنگ پنل label +
            # separator): tapping does nothing, silently.
            answer_ok()
            return True
        if data.startswith("hn:color:"):
            # Edit 56 — رنگ پنل pick: one state key, the photo
            # panel re-renders in that theme on next summon.
            color = data[len("hn:color:"):]
            if color not in M.PANEL_COLORS:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown panel color")
                return True
            M.set_state("panel_color", color, path=db_path)
            M.set_state("panel_color_christmas112", "1",
                        path=db_path)
            M.set_panel_state(uid, path=db_path,
                              page="panelopts", awaiting="")
            return finish_edit(show_page(
                token, uid, "panelopts", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data.startswith("hn:"):
            key = data[3:]
            if key == "panel_opt_currency":
                M.set_panel_state(uid, path=db_path,
                                  page="panelcurrency", awaiting="")
                return finish_edit(show_page(
                    token, uid, "panelcurrency", db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            if key not in M.PANEL_OPTION_KEYS:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hn: option")
                return True
            now_on = not M.panel_option_is_on(key, path=db_path)
            M.set_state(key, "1" if now_on else "0", path=db_path)
            M.set_panel_state(uid, path=db_path, page="panelopts",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "panelopts", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))

        # Edit 52 — متفرقه toggles/actions.
        if data.startswith("hms:"):
            sub = data[4:]
            if sub == "sep":
                answer_ok()
                return True
            if sub in M.PRESENCE_KEYS:
                now_on = not M.presence_is_on(sub, path=db_path)
                # Edit 53 — ONE exclusivity rule (util) for panel,
                # mini app and typed commands alike.
                for k, v in M.presence_exclusivity(
                        sub, now_on).items():
                    M.set_state(k, "1" if v else "0",
                                path=db_path)
                if now_on and sub in ("presence_typing",
                                      "presence_video",
                                      "presence_game"):
                    state = M.get_panel_state(uid, path=db_path)
                    M.set_state(
                        "presence_chat",
                        str(chat_id or state.get("panel_chat_id")
                            or 0), path=db_path)
                M.queue_helper_action(
                    uid, "presence_apply",
                    _action_target(uid, chat_id, msg_id, is_inline,
                                   db_path=db_path,
                                   instance=instance),
                    path=db_path)
            elif sub.startswith("lsdest:"):
                dest = sub[len("lsdest:"):]
                if dest in ("saved", "helper"):
                    M.set_state("lastseen_dest", dest,
                                path=db_path)
            elif sub == "currency":
                payload = _action_target(
                    uid, chat_id, msg_id, is_inline, db_path=db_path,
                    instance=instance)
                M.queue_helper_action(uid, "currency", payload,
                                      path=db_path)
                answer_ok()
                return True
            elif sub == "lastseen":
                if M.lastseen_watch(path=db_path):
                    M.set_state("lastseen_watch", "", path=db_path)
                else:
                    M.set_panel_state(uid, path=db_path, page="misc",
                                      awaiting="lastseen_user")
                    return finish_edit(edit_panel(
                        token, uid,
                        "<b>👁️ چک لست سین:</b>\n\n"
                        "یوزرنیم طرف رو به همین پیام ریپلای کن "
                        "(مثلاً @username).",
                        back_keyboard_to("hm:misc"), db_path=db_path,
                        chat_id=chat_id, message_id=msg_id))
            elif sub == "counter":
                now_on = M.get_state("counter_on", "0",
                                     path=db_path) != "1"
                payload = _action_target(
                    uid, chat_id, msg_id, is_inline, db_path=db_path,
                    instance=instance)
                state = M.get_panel_state(uid, path=db_path)
                payload["chat_id"] = int(
                    chat_id or state.get("panel_chat_id") or 0)
                payload["on"] = now_on
                M.set_state("counter_on", "1" if now_on else "0",
                            path=db_path)
                M.queue_helper_action(uid, "counter", payload,
                                      path=db_path)
            else:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hms: action")
                return True
            M.set_panel_state(uid, path=db_path, page="misc",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "misc", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))

        # Edit 52 — پروکسی panel tap.
        if data == "hpx:get":
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance)
            M.queue_helper_action(uid, "proxy", payload,
                                  path=db_path)
            answer_ok()
            return True

        # Edit 52 — اتو کلیکر: start (reply-capture link) + the
        # Saved-Messages continue/leave decision.
        if data == "hac:start":
            M.set_panel_state(uid, path=db_path, page="autoclicker",
                              awaiting="autoclicker_link")
            return finish_edit(edit_panel(
                token, uid,
                "<b>🤖 شناسایی جوین اجباری:</b>\n\n"
                "لینک ربات رو به همین پیام ریپلای کن.",
                back_keyboard_to("hm:autoclicker"), db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data in ("hac:safe:0", "hac:safe:1"):
            # Edit 77 — «جوین امن» toggle; target-state (not a
            # flip) so a duplicate tap never toggles it back.
            M.set_join_safe(data == "hac:safe:1", path=db_path)
            return finish_edit(show_page(
                token, uid, "autoclicker", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data.startswith("hac:gap:"):
            raw = data[len("hac:gap:"):]
            cur = M.get_join_gap(path=db_path)
            nxt = cur + int(raw) if raw[:1] in "+-" else int(raw)
            M.set_join_gap(nxt, path=db_path)
            return finish_edit(show_page(
                token, uid, "autoclicker", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data in ("hac:continue", "hac:leave"):
            M.queue_helper_action(
                uid, "autoclicker_decide",
                {"continue": data == "hac:continue"},
                path=db_path)
            answer_ok()
            return True

        # Edit 52 — بازی: دوز start / pick game / rounds.
        if data == "hg:ttt":
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance)
            state = M.get_panel_state(uid, path=db_path)
            payload["chat_id"] = int(
                chat_id or state.get("panel_chat_id") or 0)
            M.queue_helper_action(uid, "game_ttt", payload,
                                  path=db_path)
            answer_ok()
            return True
        if data.startswith("hg:pick:"):
            game_key = data[len("hg:pick:"):]
            page = "game_rounds:" + game_key
            M.set_panel_state(uid, path=db_path, page=page,
                              awaiting="")
            return finish_edit(show_page(
                token, uid, page, db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data.startswith("hg:rounds:"):
            parts = data.split(":")
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance)
            state = M.get_panel_state(uid, path=db_path)
            payload["chat_id"] = int(
                chat_id or state.get("panel_chat_id") or 0)
            payload["message_id"] = int(
                msg_id or state.get("panel_message_id") or 0)
            payload["game"] = parts[2] if len(parts) > 2 else ""
            try:
                payload["rounds"] = int(parts[3])
            except (IndexError, TypeError, ValueError):
                payload["rounds"] = 1
            M.queue_helper_action(uid, "game_dice", payload,
                                  path=db_path)
            answer_ok()
            return True

        # Edit 52 — پاکسازی چنل: scan / category confirm / run.
        if data == "hcl:scan":
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance)
            M.queue_helper_action(uid, "cleanup_scan", payload,
                                  path=db_path)
            answer_ok()
            return True
        if data.startswith("hcl:run:"):
            category = data[len("hcl:run:"):]
            M.set_panel_state(uid, path=db_path,
                              page="cleanup_confirm", awaiting="")
            text, kb = render_page(uid, "cleanup_confirm",
                                   M.get_panel_state(uid,
                                                     path=db_path),
                                   extra=category, db_path=db_path)
            return finish_edit(edit_panel(
                token, uid, text, kb, db_path=db_path,
                chat_id=chat_id, message_id=msg_id))
        if data.startswith("hcl:confirm:"):
            category = data[len("hcl:confirm:"):]
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance)
            payload["category"] = category
            M.queue_helper_action(uid, "cleanup_run", payload,
                                  path=db_path)
            answer_ok()
            return True

        # Edit 52 — چت toggles + word filter.
        if data.startswith("hch:"):
            sub = data[4:]
            if sub == "sep":
                answer_ok()
                return True
            # Edit 54 — hch:<key>:0|1 carries the TARGET state:
            # a duplicated callback (double-tap / stale panel
            # re-render) sets the same value, never flips twice.
            # Legacy hch:<key> (old panels) still flips.
            target = None
            if ":" in sub:
                sub, _sep, val = sub.rpartition(":")
                if val in ("0", "1"):
                    target = val == "1"
            if sub in M.CHAT_FORMAT_KEYS:
                now_on = target if target is not None else \
                    not M.chat_format_is_on(sub, path=db_path)
                M.set_state(sub, "1" if now_on else "0", path=db_path)
            elif sub == "msg_edit":
                now_on = target if target is not None else \
                    not M.msg_edit_is_on(path=db_path)
                M.set_state("msg_edit", "1" if now_on else "0",
                            path=db_path)
            elif sub == "filter_add":
                M.set_panel_state(uid, path=db_path, page="chat",
                                  awaiting="filter_word")
                return finish_edit(edit_panel(
                    token, uid,
                    "<b>🚫 فیلتر کلمه:</b>\n\n"
                    "کلمه رو به همین پیام ریپلای کن.",
                    back_keyboard_to("hm:chat"), db_path=db_path,
                    chat_id=chat_id, message_id=msg_id))
            elif sub == "filter_clear":
                M.word_filter_save([], path=db_path)
            else:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hch: action")
                return True
            M.set_panel_state(uid, path=db_path, page="chat",
                              awaiting="")
            return finish_edit(show_page(
                token, uid, "chat", db_path=db_path,
                chat_id=chat_id, message_id=msg_id))

        # Edit 52 — مشخصات پاکسازی فضای ذخیره: confirm flow.
        if data == "hsp:wipe":
            if int(uid) == M.OWNER_ID:
                text = ("واقعا می‌خوای همه فضای ذخیره سرور رو "
                        "پاکسازی کنی؟")
            else:
                text = "واقعا می‌خوای ۵۰۰ مگ فضا رو پاکسازی کنی؟"
            kb = [
                [btn("بله", "hsp:confirm", "success"),
                 btn("خیر", "hsp:cancel", "danger")],
                [btn("بازگشت", "hsp:cancel", "danger")],
            ]
            # Edit 54 — edit the TAPPED مشخصات message, not the
            # recorded panel (the «پنل آپدیت نشد» root cause: the
            # specs message is not the panel, and the recorded
            # inline id was stale/different).
            return finish_edit(edit_panel(
                token, uid, text, kb, db_path=db_path,
                chat_id=chat_id, message_id=msg_id,
                inline_message_id=inline_id or None))
        if data == "hsp:confirm":
            payload = _action_target(
                uid, chat_id, msg_id, is_inline, db_path=db_path,
                instance=instance,
                inline_message_id=inline_id or None)
            M.queue_helper_action(uid, "storage_wipe", payload,
                                  path=db_path)
            edit_panel(token, uid, "⏳ در حال پاکسازی فضای ذخیره…",
                       [], db_path=db_path, chat_id=chat_id,
                       message_id=msg_id,
                       inline_message_id=inline_id or None)
            answer_ok()
            return True
        if data == "hsp:cancel":
            return finish_edit(edit_panel(
                token, uid, "پاکسازی لغو شد.", back_keyboard(),
                db_path=db_path, chat_id=chat_id,
                message_id=msg_id,
                inline_message_id=inline_id or None))

        # Edit 52 — حذف کامل اطلاعات confirmed.
        if data == "hrs:confirm":
            M.queue_helper_action(uid, "reset_all", {},
                                  path=db_path)
            return finish_edit(edit_panel(
                token, uid,
                "<b>🗑️ همه اطلاعات پاک شد.</b>\n\n"
                "از مینی اپ دوباره لاگین کن.",
                [], db_path=db_path, chat_id=chat_id,
                message_id=msg_id))

        # Edit 50 — clock font pickers: tap toggles one font in
        # the selected set (persisted), then the clock applies at
        # once so the user sees the change this second.
        if data.startswith("hfont:"):
            parts = data.split(":")
            if len(parts) != 3 or parts[1] not in ("clock", "bio"):
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " unknown hfont: action")
                return True
            try:
                idx = int(parts[2])
            except (TypeError, ValueError):
                idx = -1
            if idx < 0 or idx > 9:
                answer_fail("دستور ناشناخته‌ست",
                            "data=" + data + " hfont index range")
                return True
            is_bio = parts[1] == "bio"
            selected = (M.bio_clock_font_selection(path=db_path)
                        if is_bio
                        else M.clock_font_selection(path=db_path))
            if idx in selected:
                selected.remove(idx)
            else:
                selected.append(idx)
            M.set_state("bio_clock_fonts" if is_bio else "clock_fonts",
                        ",".join(str(i) for i in sorted(selected)),
                        path=db_path)
            M.queue_helper_action(
                uid, "clock_apply",
                _action_target(uid, chat_id, msg_id, is_inline,
                               db_path=db_path, instance=instance),
                path=db_path)
            page = "fontbio" if is_bio else "fontclock"
            M.set_panel_state(uid, path=db_path, page=page,
                              awaiting="")
            return finish_edit(show_page(
                token, uid, page, db_path=db_path,
                chat_id=chat_id, message_id=msg_id))

        # Edit 50 — Shorts quality picker taps (message form: the
        # picker is the helper's own photo message). کنسل deletes
        # the picker; a quality queues the download for the self
        # and the picker shows «در حال دانلود» meanwhile.
        if data.startswith("hq:"):
            rest = data[3:]
            try:
                picker = json.loads(
                    M.get_state("shorts_picker", "", path=db_path)
                    or "{}")
            except Exception:
                picker = {}
            if rest.startswith("cancel:"):
                ptoken = rest[len("cancel:"):]
                if picker.get("token") == ptoken:
                    M.set_state("shorts_picker", "", path=db_path)
                # Edit 53 — the picker is an inline message; the
                # SELF deletes it (Bot API cannot reach Saved
                # Messages / groups the bot is not in).
                M.queue_helper_action(
                    uid, "shorts_cancel",
                    {"chat_id": int(picker.get("chat_id") or 0),
                     "message_id": int(
                         picker.get("message_id") or 0)},
                    path=db_path)
                answer_ok()
                return True
            parts = rest.split(":")
            if len(parts) != 2 or picker.get("token") != parts[0]:
                answer(token, cb_id, "این انتخاب منقضی شده",
                       alert=True)
                answered[0] = True
                return True
            try:
                idx = int(parts[1])
            except (TypeError, ValueError):
                idx = -1
            options = picker.get("options") or []
            if idx < 0 or idx >= len(options):
                answer(token, cb_id, "این انتخاب منقضی شده",
                       alert=True)
                answered[0] = True
                return True
            M.queue_helper_action(
                uid, "shorts_download",
                {"token": parts[0], "index": idx,
                 "chat_id": chat_id, "message_id": msg_id,
                 "inline_message_id": inline_id},
                path=db_path)
            if inline_id:
                res = bot_api(token, "editMessageCaption", {
                    "inline_message_id": inline_id,
                    "caption": "⏳ در حال دانلود %s..."
                               % options[idx].get("label", ""),
                })
                if not (isinstance(res, dict) and res.get("ok")):
                    bot_api(token, "editMessageText", {
                        "inline_message_id": inline_id,
                        "text": "⏳ در حال دانلود %s..."
                                % options[idx].get("label", ""),
                    })
            answer_ok()
            return True

        # Spam flow.
        if data.startswith("hs:"):
            rest = data[3:]
            state = M.get_panel_state(uid, path=db_path)
            if rest == "back":
                # Back to the spam mode page (clears the pending reply).
                M.set_panel_state(uid, path=db_path, page="spam", awaiting="")
                return finish_edit(show_page(token, uid, "spam", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if rest == "count":
                # Back to the count page from the start page.
                M.set_panel_state(uid, path=db_path, page="spam_count")
                return finish_edit(show_page(token, uid, "spam_count", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if rest.startswith("mode:"):
                mode = rest[5:]
                if mode not in ("normal", "fast"):
                    answer_fail("حالت ناشناخته‌ست", "data=" + data + " unknown spam mode")
                    return True
                # A fresh spam run: drop any stale text/count.
                M.set_panel_state(uid, path=db_path, spam_mode=mode,
                                  awaiting="spam_text", page="spam_text",
                                  spam_text="", spam_text_kind="",
                                  spam_media_path="", spam_count=0)
                return finish_edit(show_page(token, uid, "spam_text", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if rest.startswith("count:"):
                try:
                    n = int(rest[6:])
                except (TypeError, ValueError):
                    n = 0
                if n < 5 or n > 1000:
                    # Invalid count: NO state change, NO edit — but a
                    # VISIBLE alert answer (an alert is not an edit).
                    answer_fail("تعداد باید بین ۵ تا ۱۰۰۰ باشه",
                                "data=" + data + " invalid spam count")
                    return True
                M.set_panel_state(uid, path=db_path, spam_count=n,
                                  awaiting="", page="spam_start")
                return finish_edit(show_page(token, uid, "spam_start", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if rest == "start":
                job_id = int(state.get("spam_job_id") or 0) + 1
                payload = _action_target(uid, chat_id, msg_id, is_inline, db_path=db_path)
                payload.update({
                    "mode": str(state.get("spam_mode") or ""),
                    "count": int(state.get("spam_count") or 0),
                    "kind": str(state.get("spam_text_kind") or ""),
                    "text": str(state.get("spam_text") or ""),
                    "media_path": str(state.get("spam_media_path") or ""),
                    "job_id": job_id,
                })
                M.queue_helper_action(uid, "spam_start", payload, path=db_path)
                M.set_panel_state(uid, path=db_path, spam_job_id=job_id,
                                  spam_running=1, awaiting="", page="spam_running")
                return finish_edit(show_page(token, uid, "spam_running", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if rest == "stop":
                payload = _action_target(uid, chat_id, msg_id, is_inline, db_path=db_path)
                payload["job_id"] = int(state.get("spam_job_id") or 0)
                M.queue_helper_action(uid, "spam_stop", payload, path=db_path)
                M.set_panel_state(uid, path=db_path, spam_running=0, page="spam_start")
                return finish_edit(show_page(token, uid, "spam_start", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id,
                                             extra="stopped"))
            answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown hs: action")
            return True

        # Edit 49 — سرگرمی emoji buttons: queue a "fun" action; the
        # self sends the animated emoji into the panel chat. The
        # panel itself stays as it is (answer only, no edit).
        if data.startswith("hf:"):
            emoji = {"dice": "🎲", "football": "⚽",
                     "dart": "🎯", "bowling": "🎳"}.get(data[3:])
            if emoji is None:
                answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown hf: action")
                return True
            payload = _action_target(uid, chat_id, msg_id, is_inline,
                                     db_path=db_path, instance=instance)
            payload["emoji"] = emoji
            M.queue_helper_action(uid, "fun", payload, path=db_path)
            answer_ok()
            return True

        # Edit 46/47 — مینی اپ on panels already in chats: the
        # button is a URL button now (one tap opens the t.me deep
        # link; the gate lives in the mini app), but old panels
        # still carry the ha:miniapp callback. Keep answering it:
        # the owner always has access (a non-owner is handled
        # above, with the subscription check — and Ali, the main
        # owner, is never denied, even on a subscriber's panel).
        if data == "ha:miniapp":
            answered[0] = True
            answer(token, cb_id, url=MINIAPP_URL)
            return True
        # بستن پنل: the panel message must GO — the photo must not
        # remain (Edit 47: no «پنل بسته شد» caption fallback; that
        # is exactly what Ali saw). Message form: deleteMessage
        # with the callback's own ids (the bot sent that message,
        # so it can delete it). Inline form: the recorded ids may
        # point at Saved Messages or a group the bot is not in —
        # Bot API deleteMessage cannot reach those (and addressing
        # the owner's id would target the bot's PV, the wrong
        # chat), so a panel_close action is queued and the SELF
        # deletes its own inline-sent message via Telethon. A
        # refused deleteMessage queues the same fallback.
        if data == "ha:close":
            M.set_panel_state(uid, path=db_path, awaiting="")
            closed = False
            if not is_inline and chat_id and msg_id:
                res = bot_api(token, "deleteMessage",
                              {"chat_id": chat_id, "message_id": msg_id})
                closed = isinstance(res, dict) and bool(res.get("ok"))
            if not closed:
                _queue_panel_swap(
                    uid, "panel_close",
                    _action_target(uid, chat_id, msg_id, is_inline,
                                   db_path=db_path, instance=instance),
                    db_path=db_path)
            answer_ok()
            return True

        # Fire-and-forget actions (the self runs them and edits the
        # final result into the panel itself).
        if data.startswith("ha:"):
            act = data[3:]
            wait_pages = {
                "ping": ("ping", "ping_wait"),
                "install": ("install", "install_wait"),
                "specs": ("specs", "specs_wait"),
                "helperdel": ("helper_delete", "helperdel_wait"),
            }
            if act not in wait_pages:
                answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown ha: action")
                return True
            action, wait_page = wait_pages[act]
            M.queue_helper_action(
                uid, action,
                _action_target(uid, chat_id, msg_id, is_inline, db_path=db_path),
                path=db_path)
            M.set_panel_state(uid, path=db_path, page=wait_page)
            return finish_edit(show_page(token, uid, wait_page, db_path=db_path,
                                         chat_id=chat_id, message_id=msg_id))

        # Enemy pages (he:set / he:del / he:list / he:clear).
        if data.startswith("he:"):
            sub = data[3:]
            if sub == "set":
                M.set_panel_state(uid, path=db_path, page="enemy_set", awaiting="enemy_set")
                return finish_edit(show_page(token, uid, "enemy_set", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "del":
                M.set_panel_state(uid, path=db_path, page="enemy_del", awaiting="enemy_del")
                return finish_edit(show_page(token, uid, "enemy_del", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "list":
                M.set_panel_state(uid, path=db_path, page="enemy_list")
                return finish_edit(show_page(token, uid, "enemy_list", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "clear":
                # No confirm step — the existing command clears
                # immediately (same as پاکسازی دشمنان).
                M.clear_self_enemies(path=db_path)
                M.set_panel_state(uid, path=db_path, page="enemy_cleared")
                return finish_edit(show_page(token, uid, "enemy_cleared", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown he: action")
            return True

        # Manager pages (hg:set / hg:del / hg:list / hg:clear).
        if data.startswith("hg:"):
            sub = data[3:]
            if sub == "set":
                M.set_panel_state(uid, path=db_path, page="manager_set", awaiting="manager_set")
                return finish_edit(show_page(token, uid, "manager_set", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "del":
                M.set_panel_state(uid, path=db_path, page="manager_del", awaiting="manager_del")
                return finish_edit(show_page(token, uid, "manager_del", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "list":
                M.set_panel_state(uid, path=db_path, page="manager_list")
                return finish_edit(show_page(token, uid, "manager_list", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            if sub == "clear":
                # No confirm step — same as پاکسازی مدیران.
                M.clear_self_managers(path=db_path)
                M.set_panel_state(uid, path=db_path, page="manager_cleared")
                return finish_edit(show_page(token, uid, "manager_cleared", db_path=db_path,
                                             chat_id=chat_id, message_id=msg_id))
            answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown hg: action")
            return True

        # آیدی من — render the owner's numeric id (+ name/username).
        if data == "hi:me":
            M.set_panel_state(uid, path=db_path, page="id_me")
            return finish_edit(show_page(token, uid, "id_me", db_path=db_path,
                                         chat_id=chat_id, message_id=msg_id,
                                         extra=owner_identity(uid, db_path=db_path)))

        # Unknown callback data: visible alert, no edit.
        answer_fail("دستور ناشناخته‌ست", "data=" + data + " unknown callback data")
        return True
    except Exception as e:
        # Any exception mid-routing: one visible alert (only if
        # nothing was answered yet) + the log line. The callback
        # id/data are safe to log; the token never is.
        answer_fail("خطایی پیش اومد — دوباره تلاش کن",
                    "data=" + data + " exception: " + str(e))
        return True


def handle_update(uid, token, update, db_path=None):
    """Route one getUpdates item: inline_query, callback_query,
    message (Edit 46 — only the silent panel-photo handoff acts on
    it), or anything else (ignored — replies to the panel are
    captured by the SELF, not here). Returns the Bot API result,
    or None."""
    if isinstance(update.get("inline_query"), dict):
        return handle_inline_query(uid, token, update["inline_query"],
                                   db_path=db_path)
    if isinstance(update.get("callback_query"), dict):
        return handle_callback(uid, token, update["callback_query"],
                               db_path=db_path)
    if isinstance(update.get("message"), dict):
        handle_message(uid, token, update["message"], db_path=db_path)
    return None


def process_update(key, uid, token, update, db_path=None):
    """Dedupe + handle one update. Returns 'handled', 'duplicate'
    or 'ignored' (no usable update_id). The update_id is recorded
    BEFORE handling, so a redelivery after a crash can never
    re-run the same tap (a handling failure still answers the
    callback with a visible alert, so the owner can simply tap
    again)."""
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        return "ignored"
    if not mark_seen(key, update_id):
        return "duplicate"
    handle_update(uid, token, update, db_path=db_path)
    return "handled"


# ---------- long-polling ----------

async def poll_once(key, uid, token, db_path):
    """One getUpdates round: fetch, process, persist the offset.
    Returns the number of updates processed, -1 on a transport
    failure (retry soon), -2 when Telegram rejects the token
    (401/403 — revoked or bad token, back off)."""
    offset = get_offset(key)
    # Edit 46 — "message" joins the poll for the silent panel-photo
    # handoff (handle_message); everything else about messages is
    # ignored, exactly as before.
    params = {"timeout": LONG_POLL_TIMEOUT,
              "allowed_updates": ["inline_query", "callback_query",
                                  "message"]}
    if offset:
        params["offset"] = offset
    res = await asyncio.to_thread(bot_api, token, "getUpdates", params,
                                  LONG_POLL_TIMEOUT + 5)
    if not isinstance(res, dict):
        return -1
    if not res.get("ok"):
        code = res.get("error_code")
        if code in (401, 403):
            log("helper %d: getUpdates rejected (%s) — token revoked or bad"
                % (uid, res.get("description") or code))
            return -2
        if code == 409:
            # Edit 91: another poller/webhook steals updates —
            # panel taps vanish intermittently. Clear webhook
            # and retry immediately.
            log("helper %d: getUpdates conflict — clearing webhook" % uid)
            await asyncio.to_thread(bot_api, token, "deleteWebhook",
                                    {"drop_pending_updates": False})
            return -1
        log("helper %d: getUpdates failed: %s" % (uid, res.get("description") or res))
        return -1
    updates = res.get("result") or []
    if not isinstance(updates, list):
        updates = []
    processed = 0
    max_id = 0
    # Edit 62: inline_query + message (panel photo handoff) go
    # FIRST in a batch. Updates were processed strictly in
    # arrival order with synchronous Bot API HTTP per callback
    # (up to 15s each), so a batch of panel taps queued the
    # پنل/پینگ inline answer behind them — the panel arrived
    # very late or the self's bounded wait gave up. Callbacks
    # keep their relative order after the fast lane.
    updates = sorted(
        updates,
        key=lambda u: 0 if isinstance(u, dict) and (
            isinstance(u.get("inline_query"), dict)
            or isinstance(u.get("message"), dict)) else 1)
    for update in updates:
        if not isinstance(update, dict):
            continue
        uid_of_update = update.get("update_id")
        if isinstance(uid_of_update, int) and uid_of_update > max_id:
            max_id = uid_of_update
        try:
            # Edit 69: process off-loop — synchronous Bot API HTTP
            # (up to 15s) used to block EVERY helper's inline
            # answer behind one slow callback.
            if await asyncio.to_thread(
                    process_update, key, uid, token, update,
                    db_path) == "handled":
                processed += 1
        except Exception as e:
            # One bad update must never kill the poll loop.
            log("helper %d: update %s failed:" % (uid, update.get("update_id")), e)
    if max_id:
        set_offset(key, max_id + 1)
        prune_seen(key)
    return processed


async def take_over(key, uid, token):
    """Verify a token with getMe and clear its webhook so Telegram
    stops delivering to the old PHP endpoint. Returns True when
    the token is live and the webhook is cleared."""
    res = await asyncio.to_thread(bot_api, token, "getMe", {})
    if not isinstance(res, dict) or not res.get("ok"):
        log("helper %d: getMe failed — token not taken over" % uid)
        return False
    cleared = await asyncio.to_thread(bot_api, token, "setWebhook", {"url": ""})
    if not isinstance(cleared, dict) or not cleared.get("ok"):
        log("helper %d: webhook clear failed (polling anyway)" % uid)
    else:
        log("helper %d: polling as @%s (webhook cleared)"
            % (uid, (res.get("result") or {}).get("username") or "?"))
    return True


async def poll_token(key, uid, token, db_path):
    """Long-poll one helper token until cancelled. A transport
    failure retries in 2s; a rejected token backs off 5 minutes
    (the row stays, so the next rescan can pick it up again if
    the token is fixed)."""
    if not await take_over(key, uid, token):
        # Not live right now (network or bad token): stay alive
        # and retry — the rescan keeps the task, so a fixed token
        # is picked up without a restart.
        while True:
            await asyncio.sleep(15)  # Edit 89: new-user takeover retry fast
            if await take_over(key, uid, token):
                break
    try:
        while True:
            n = await poll_once(key, uid, token, db_path)
            if n == -1:
                await asyncio.sleep(POLL_ERROR_SLEEP)
            elif n == -2:
                await asyncio.sleep(TOKEN_ERROR_SLEEP)
            # n >= 0: the long poll already waited up to 30s, so
            # the next round starts at once (taps stay prompt).
    except asyncio.CancelledError:
        log("helper %d: poll stopped" % uid)
        raise


def sync_tokens(tasks, discovered, current=None):
    """Reconcile running poll tasks with the discovered helper
    rows. Pure (no I/O) so tests can drive it: returns
    (to_start, to_stop) — {uid: row} to start, [uid] to stop.
    Edit 52 — OLD-USER root cause: a CHANGED helper token for a
    known uid never restarted its poll task, so the process kept
    polling the OLD bot forever and the new helper never
    activated. When `current` ({uid: row} now running) shows a
    different token/db_path for a uid, that uid is stopped AND
    restarted with the new row."""
    current = current or {}
    to_start = {}
    to_stop = []
    for uid, row in discovered.items():
        if uid not in tasks:
            to_start[uid] = row
        else:
            running = current.get(uid) or {}
            if running and (
                    running.get("token") != row.get("token")
                    or running.get("db_path") != row.get("db_path")):
                to_stop.append(uid)
                to_start[uid] = row
    for uid in tasks:
        if uid not in discovered and uid not in to_stop:
            to_stop.append(uid)
    return to_start, to_stop


async def run():
    """The supervisor: re-read the helper rows every ~30s and
    start/stop one poll task per token. Works with ZERO helper
    tokens set (idle, re-checking)."""
    # Edit 69 PANEL ROOT CAUSE: every helper long-poll occupies a
    # default-executor thread for ~35s (asyncio.to_thread). The
    # default pool is min(32, cpu+4) — on Railway's small CPU
    # that is ~6 threads, so once a 7th helper (new user) was
    # added, ALL threads sat in getUpdates and inline_query
    # answers / take_over starved: «پنل برای قدیمیا باز نمیشه».
    # A dedicated large pool makes helper count irrelevant.
    import concurrent.futures
    try:
        import gc as _gc115
        _gc115.set_threshold(300, 5, 5)  # Edit 115
    except Exception:
        pass
    asyncio.get_running_loop().set_default_executor(
        concurrent.futures.ThreadPoolExecutor(
            max_workers=8, thread_name_prefix="helper"))  # Edit 115: 10->8 (7 polls + 1 inline)
    log("helper: startup pid=%d — rescanning helper rows"
        % __import__("os").getpid())
    ensure_poll_tables()
    tasks = {}
    current = {}
    while True:
        try:
            # Edit 61: a poll task that DIED (exception outside
            # poll_once's guards) stayed in `tasks` forever, so
            # sync_tokens never restarted it — that helper was
            # silently dead until a container restart. Prune
            # done tasks so the rescan respawns them.
            for _uid, _task in list(tasks.items()):
                if _task.done():
                    _exc = None
                    try:
                        _exc = _task.exception()
                    except Exception:
                        pass
                    log("helper %d: poll task died (%s); "
                        "respawning" % (_uid, _exc or "done"))
                    del tasks[_uid]
                    current.pop(_uid, None)
            discovered = await asyncio.to_thread(discover_helpers)
            if getattr(run, "_last_found", None) != len(discovered):
                run._last_found = len(discovered)
                log("helper: rescan found %d helper(s) to poll here"
                    % len(discovered))
            to_start, to_stop = sync_tokens(tasks, discovered, current)
            for uid in to_stop:
                tasks[uid].cancel()
                del tasks[uid]
                current.pop(uid, None)
                log("helper %d: token dropped/changed, poll stopped"
                    % uid)
            for uid, row in to_start.items():
                key = int(row.get("bot_id") or 0) or int(uid)
                tasks[uid] = asyncio.create_task(
                    poll_token(key, int(uid), row["token"], row["db_path"]))
                current[uid] = row
                log("helper %d: token picked up, starting poll" % uid)
        except Exception as e:
            log("helper rescan failed:", e)
        # Edit 116: safe memory emptying every 10 minutes in
        # the helper too, offset 5 minutes from the selves so
        # gc/malloc_trim never stack (caches only).
        import time as _time103
        if not hasattr(run, "_trim_at103"):
            run._trim_at103 = _time103.time() - 300
        if _time103.time() - run._trim_at103 >= 600:
            run._trim_at103 = _time103.time()
            await asyncio.to_thread(M._memory_trim103)
        await asyncio.sleep(RESCAN_SECONDS)


def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
