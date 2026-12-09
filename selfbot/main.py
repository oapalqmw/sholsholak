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
import datetime
import os
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from util import (  # noqa: E402
    CLOCK_FONTS,
    is_guide_command,
    is_panel_command,
    is_ping_command,
    normalize_phone,
    parse_clock_command,
    parse_download_command,
    parse_enemy_command,
    parse_font_clock_command,
    parse_install_command,
    parse_message_link,
    parse_recent_command,
    parse_spam_command,
    parse_update_command,
    seconds_until_next_minute,
    TEHRAN_OFFSET,
    strip_clock_suffix,
    style_clock_digits,
    tehran_hhmm,
    tehran_stamp,
)

from telethon import TelegramClient, events  # noqa: E402
from telethon.errors import (  # noqa: E402
    AuthKeyUnregisteredError,
    ChatAdminRequiredError,
    FloodWaitError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
    UserNotParticipantError,
)
from telethon.sessions import StringSession  # noqa: E402
from telethon.tl.functions.account import UpdateProfileRequest  # noqa: E402
from telethon.tl.functions.channels import EditAdminRequest, InviteToChannelRequest  # noqa: E402
from telethon.tl.functions.messages import AddChatUserRequest  # noqa: E402
from telethon.tl.types import (  # noqa: E402
    ChatAdminRights,
    DocumentAttributeSticker,
    InputStickerSetEmpty,
)  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "/data/attack.db")
if not os.path.exists(DB_PATH):
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "attack.db")
OWNER_ID = 8966326173  # Ali (Rudi @YVYRUDI) — the main owner (same as config.php OWNER_ID)
MAIN_BOT_ID = 9165375223  # teror6449bot — the "اتکر اصلی" (same as config.php BOT_ID)
MAIN_BOT_USERNAME = "teror6449bot"
POLL_SECONDS = 5
HEARTBEAT_SECONDS = 30
SPAM_BATCH = 5  # normal spam rests 2s after every 5 messages
SPAM_REST_SECONDS = 2.0
CACHE_MAX_ROWS = 500  # recent cache: at most 500 messages / 7 days
CACHE_MAX_AGE = 7 * 24 * 3600
MEDIA_MAX_BYTES = 50 * 1024 * 1024  # skip downloading media bigger than this
# Deleted-message evidence: media files next to the DB (on Railway
# that is /data/selfbot_cache, on the same volume as attack.db).
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "selfbot_cache")


def log(*a):
    print("[selfbot]", *a, flush=True)


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def get_login_row():
    try:
        with db() as c:
            r = c.execute("SELECT * FROM self_login WHERE id = 1").fetchone()
            return dict(r) if r else None
    except Exception as e:  # table missing until setup_database runs
        log("login row read failed:", e)
        return None


def get_api_creds():
    """(api_id, api_hash): Railway env vars win; otherwise the values
    Ali entered in the mini app (masked inputs, stored in self_login).
    Read at use time, not import time — the creds may arrive after
    this process started."""
    env_id = os.environ.get("TELETHON_API_ID", "") or ""
    env_hash = os.environ.get("TELETHON_API_HASH", "") or ""
    if env_id and env_hash:
        return int(env_id), env_hash
    row = get_login_row()
    if row:
        try:
            return int(row.get("api_id") or 0), row.get("api_hash") or ""
        except (TypeError, ValueError):
            return 0, ""
    return 0, ""


def set_login(state=None, **fields):
    # Two steps, not an UPSERT: the INSERT of an UPSERT only sets the
    # columns in its own VALUES list, so on a FRESH row every field
    # (e.g. the phone) was silently dropped and the login failed with
    # "invalid number". Ensure the row, then UPDATE it.
    try:
        with db() as c:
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
            cols.append("updated_at = ?")
            vals.append(now)
            c.execute(
                "UPDATE self_login SET " + ", ".join(cols) + " WHERE id = 1",
                vals,
            )
    except Exception as e:
        log("login row write failed:", e)


def get_session():
    # There is only one self account, so any stored session is the one.
    try:
        with db() as c:
            r = c.execute(
                "SELECT session_string FROM self_accounts "
                "WHERE session_string != '' AND session_string IS NOT NULL LIMIT 1"
            ).fetchone()
            return r[0] if r else ""
    except Exception as e:
        log("session read failed:", e)
        return ""


def save_session(user_id, first_name, username, session_string):
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO self_accounts "
            "(user_id, first_name, username, activated_at, session_string) "
            "VALUES (?, ?, ?, ?, ?)",
            (int(user_id), first_name or "", username or "", int(time.time()), session_string),
        )


def clear_session():
    try:
        with db() as c:
            c.execute("DELETE FROM self_accounts")
    except Exception as e:
        log("session clear failed:", e)


def get_group_and_relays():
    """(scheduler group id, [relay bot ids in Tokens list order])."""
    with db() as c:
        g = c.execute("SELECT chat_id FROM scheduler WHERE id = 1").fetchone()
        group = int(g[0]) if g and g[0] else 0
        rows = c.execute(
            "SELECT bot_id FROM bot_tokens WHERE enabled = 1 "
            "ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        return group, [int(r[0]) for r in rows if r[0]]


def heartbeat():
    try:
        with db() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS selfbot_status"
                "(id INTEGER PRIMARY KEY, last_beat INTEGER)"
            )
            c.execute(
                "INSERT INTO selfbot_status (id, last_beat) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET last_beat = excluded.last_beat",
                (int(time.time()),),
            )
    except Exception as e:
        log("heartbeat failed:", e)


def get_state(key, default=""):
    try:
        with db() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS selfbot_state"
                "(key TEXT PRIMARY KEY, value TEXT)"
            )
            r = c.execute("SELECT value FROM selfbot_state WHERE key = ?", (key,)).fetchone()
            return r[0] if r else default
    except Exception as e:
        log("state read failed:", e)
        return default


def set_state(key, value):
    try:
        with db() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS selfbot_state"
                "(key TEXT PRIMARY KEY, value TEXT)"
            )
            c.execute(
                "INSERT INTO selfbot_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )
    except Exception as e:
        log("state write failed:", e)


def clock_is_on():
    return get_state("clock_on", "0") == "1"


def font_clock_is_on():
    return get_state("font_clock_on", "0") == "1"


def recent_is_on():
    return get_state("recent_on", "0") == "1"


def ensure_recent_table():
    with db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS selfbot_recent"
            "(chat_id INTEGER, msg_id INTEGER, sender_id INTEGER, "
            "sender_name TEXT, sender_username TEXT, date INTEGER, "
            "text TEXT, media_type TEXT, media_path TEXT, "
            "PRIMARY KEY (chat_id, msg_id))"
        )


def cache_message(chat_id, msg_id, sender_id, sender_name, sender_username,
                  date, text, media_type, media_path):
    try:
        ensure_recent_table()
        with db() as c:
            c.execute(
                "INSERT OR REPLACE INTO selfbot_recent "
                "(chat_id, msg_id, sender_id, sender_name, sender_username, "
                "date, text, media_type, media_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(chat_id), int(msg_id), int(sender_id or 0),
                 sender_name or "", sender_username or "", int(date or 0),
                 text or "", media_type or "", media_path or ""),
            )
    except Exception as e:
        log("recent cache failed:", e)


def get_cached(chat_id, msg_id):
    try:
        ensure_recent_table()
        with db() as c:
            r = c.execute(
                "SELECT * FROM selfbot_recent WHERE chat_id = ? AND msg_id = ?",
                (int(chat_id), int(msg_id)),
            ).fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("recent read failed:", e)
        return None


def get_cached_any(msg_id):
    """Most recent cached row with this message id, any chat.

    Edit 30 — the bug that broke recent: Telegram's
    updateDeleteMessages (private chats) carries NO peer, so
    Telethon's MessageDeleted event has chat_id=None there. The old
    code looked the row up by (None, msg_id) and always missed it.
    Message ids are per-chat, so two chats can share one id; the
    most recent row is the best guess and the cache is small."""
    try:
        ensure_recent_table()
        with db() as c:
            r = c.execute(
                "SELECT * FROM selfbot_recent WHERE msg_id = ? "
                "ORDER BY date DESC LIMIT 1",
                (int(msg_id),),
            ).fetchone()
            return dict(r) if r else None
    except Exception as e:
        log("recent any-read failed:", e)
        return None


def delete_cached(chat_id, msg_id, remove_file=True):
    row = get_cached(chat_id, msg_id)
    try:
        with db() as c:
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


def prune_cache():
    """Keep the recent cache bounded: 7 days / 500 rows, oldest first."""
    try:
        ensure_recent_table()
        with db() as c:
            old = c.execute(
                "SELECT chat_id, msg_id, media_path FROM selfbot_recent "
                "WHERE date < ?",
                (int(time.time()) - CACHE_MAX_AGE,),
            ).fetchall()
            c.execute(
                "DELETE FROM selfbot_recent WHERE date < ?",
                (int(time.time()) - CACHE_MAX_AGE,),
            )
            over = c.execute(
                "SELECT chat_id, msg_id, media_path FROM selfbot_recent "
                "ORDER BY date ASC LIMIT -1 OFFSET ?",
                (CACHE_MAX_ROWS,),
            ).fetchall()
            c.execute(
                "DELETE FROM selfbot_recent WHERE rowid IN "
                "(SELECT rowid FROM selfbot_recent ORDER BY date ASC LIMIT -1 OFFSET ?)",
                (CACHE_MAX_ROWS,),
            )
        for row in list(old) + list(over):
            path = row[2] if len(row) > 2 else None
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
    except Exception as e:
        log("recent prune failed:", e)


MAIN_RIGHTS = ChatAdminRights(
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
# Relay attackers: admin, but only the message right — no management.
RELAY_RIGHTS = ChatAdminRights(post_messages=True)

SEP = "----------------------------------"
# Edit 29 — Ali's own panel format: only the part after '=' is
# copyable (inline <code>, one tap copies it); everything else is
# bold. پنل and راهنما both show this same list; every command
# added here must also be added to the mini app's commands box.
COMMANDS_TEXT = (
    "<b>دستورات سلف اتکر:</b>\n\n"
    + SEP + "\n<b>دستور اول =</b> <code>پنل</code>\n"
    + SEP + "\n<b>دستور دوم =</b> <code>راهنما</code>\n"
    + SEP + "\n<b>دستور سوم =</b> <code>پینگ</code>\n"
    + SEP + "\n<b>دستور چهارم =</b> <code>نصب اتکرها</code> <b>[N]</b>\n"
    + SEP + "\n<b>دستور پنجم =</b> <code>ساعت روشن</code> <b>/</b> <code>ساعت خاموش</code>\n"
    + "<b>بخش دوم =</b> <code>فونت ساعت روشن</code> <b>/</b> <code>فونت ساعت خاموش</code>\n"
    + SEP + "\n<b>دستور ششم =</b> <code>ریسنت روشن</code> <b>/</b> <code>ریسنت خاموش</code>\n"
    + SEP + "\n<b>دستور هفتم =</b> <code>دانلود</code> <b>[لینک]</b>\n"
    + SEP + "\n<b>دستور هشتم =</b> <code>اسپم</code> <b>[سرعتی] [N] [متن]</b>\n"
    + SEP + "\n<b>دستور نهم =</b> <code>تنظیم دشمن</code> <b>/</b> <code>حذف دشمن</code>\n"
    + SEP + "\n<b>دستور دهم =</b> <code>آپدیت</code> <b>[@یوزرنیم]</b>\n"
    + SEP + "\n<b>دستور یازدهم =</b> <code>ساخت استیکر</code>\n"
    + SEP + "\n<b>دستور دوازدهم =</b> <code>تبدیل به گیف</code>"
)

# Edit 30 — راهنما is NOT a copy of پنل: it explains every command.
GUIDE_TEXT = (
    "<b>راهنمای سلف اتکر:</b>\n\n"
    "<b>۱. پنل</b>\n"
    "<code>پنل</code> — لیست دستورات رو نشون می‌ده (همین پنل).\n\n"
    "<b>۲. راهنما</b>\n"
    "<code>راهنما</code> — همین توضیحات رو نشون می‌ده.\n\n"
    "<b>۳. پینگ</b>\n"
    "<code>پینگ</code> — پینگ سلف رو به میلی‌ثانیه نشون می‌ده.\n\n"
    "<b>۴. نصب اتکرها</b>\n"
    "<code>نصب اتکرها [N]</code> — اتکرها رو توی همون گروهی که دستور رو توش زدی ادمین می‌کنه؛ اتکر اصلی فول دسترسی، بقیه فقط پیام. اگه عدد بدی (مثلاً <code>نصب اتکر 2</code>) فقط همون تعداد اد می‌شن؛ بدون عدد همه اد می‌شن.\n\n"
    "<b>۵. ساعت</b>\n"
    "<code>ساعت روشن</code> / <code>ساعت خاموش</code> — ساعت تهران رو کنار اسمت می‌ذاره و سر هر دقیقه آپدیت می‌کنه.\n"
    "<b>بخش دوم — فونت ساعت:</b> <code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code> — وقتی ساعت روشنه، عددهای ساعت هر دقیقه با یه فونت جدید نوشته می‌شن (۱۰ تا فونت). با خاموش کردنش عددها دوباره عادی می‌شن.\n\n"
    "<b>۶. ریسنت</b>\n"
    "<code>ریسنت روشن</code> / <code>ریسنت خاموش</code> — پیام‌های پاک‌شده پیوی (متن، عکس، ویدیو، عکس تایم‌دار، ویس) رو با اسم و تایم توی سیو مسیج ذخیره می‌کنه. وقتی روشنه، عکس و ویدیو و ویس و ویدیو مسیج و تایم‌داری که توی پیوی می‌رسه هم همون لحظه جدا سیو می‌شه (اگه ویدیو مسیج بود، مشخصاتش زیرش ریپلای می‌شه).\n\n"
    "<b>۷. دانلود</b>\n"
    "<code>دانلود [لینک]</code> — پیام اون لینک رو دانلود می‌کنه و توی سیو مسیج ذخیره می‌کنه (ویدیو مسیج و عکس تایم‌دار هم سیو می‌شن). اگه آهنگ بود، اسم و اسم خواننده و کاورش مثل اصل حفظ می‌شه. مثال: <code>دانلود https://t.me/chan/123</code>\n\n"
    "<b>۸. اسپم</b>\n"
    "<code>اسپم [N] [متن]</code> — متن رو N بار توی همین چت می‌فرسته (هر ۵ پیام ۲ ثانیه استراحت، حداکثر ۱۰۰۰). <code>اسپم سرعتی [N] [متن]</code> همون کار رو بدون استراحت می‌کنه. دستور پاک می‌شه و پیام موفقیت نمیاد — خود اسپم معلومه.\n\n"
    "<b>۹. دشمن</b>\n"
    "<code>تنظیم دشمن</code> / <code>حذف دشمن</code> — توی گروه روی پیام طرف ریپلای کن و دستور رو بزن (توی پیوی لازم به ریپلای نیست)؛ متن‌های ذخیره‌شده اتکر روی اون شخص استفاده می‌شن. دستور پاک می‌شه و پیام موفقیتش می‌ره توی سیو مسیج.\n\n"
    "<b>۱۰. آپدیت</b>\n"
    "<code>آپدیت [@یوزرنیم]</code> — پیوی‌ها رو بررسی می‌کنه؛ اگه ویدیو، عکس یا ویس تایم‌داری از دستش در رفته بود، سیوش می‌کنه. بدون آیدی، پیوی همون چت بررسی می‌شه.\n\n"
    "<b>۱۱. ساخت استیکر</b>\n"
    "<code>ساخت استیکر</code> — روی یه عکس ریپلای کن؛ عکس تبدیل به استیکر می‌شه.\n\n"
    "<b>۱۲. تبدیل به گیف</b>\n"
    "<code>تبدیل به گیف</code> — روی یه عکس یا ویدیو ریپلای کن؛ تبدیل به گیف می‌شه."
)

WELCOME_TEXT = (
    "<b>✅ ورود موفق — سلف اتکر فعال شد</b>\n\n" + COMMANDS_TEXT
)


class SelfBot:
    def __init__(self):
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

    def _mark_own(self, msg):
        try:
            mid = getattr(msg, "id", None)
            if mid:
                self._own_ids.add(int(mid))
                if len(self._own_ids) > 1000:
                    self._own_ids = set(list(self._own_ids)[-500:])
        except Exception:
            pass

    async def connect_with_session(self):
        sess = get_session()
        if not sess:
            return False
        api_id, api_hash = get_api_creds()
        if not api_id or not api_hash:
            log("no API creds — enter them in the mini app")
            return False
        self.client = TelegramClient(StringSession(sess), api_id, api_hash)
        try:
            await self.client.connect()
        except Exception as e:
            log("connect failed:", e)
            return False
        try:
            if not await self.client.is_user_authorized():
                log("stored session is not authorized; clearing it")
                clear_session()
                await self.client.disconnect()
                self.client = None
                return False
        except AuthKeyUnregisteredError:
            log("stored session is dead; clearing it")
            clear_session()
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None
            return False
        self.me = await self.client.get_me()
        log("connected as", self.me.first_name, "@" + (self.me.username or ""))
        self.register_watcher()
        return True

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
        self.handler_registered = True
        log("watching all chats for commands + PVs for recent")

    async def _reply(self, event, text, parse_mode="html"):
        """Reply to the command message (and remember it as our own)."""
        sent = await event.reply(text, parse_mode=parse_mode)
        self._mark_own(sent)
        return sent

    # ----- enemy: set / remove (uses the saved attacker texts) -----

    async def enemy_command(self, action, event):
        """تنظیم دشمن / حذف دشمن. In a group the command must reply
        to the target's message; in a PV the peer IS the target. On
        success the command is deleted and the success message goes
        to Saved Messages. The PHP bot's enemy machinery (auto-reply
        + scheduled spam with the saved texts) picks the enemy up
        from the `enemies` table."""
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
                log("enemy: could not fetch the replied message:", e)
        if target_id is None and getattr(event, "is_private", False):
            target_id = int(event.chat_id)
        if not target_id:
            await self._reply(
                event,
                "<b>❌ روی پیام طرف ریپلای کن</b> — توی گروه باید روی پیام اون شخص ریپلای بزنی؛ توی پیوی لازم نیست.",
            )
            return
        try:
            user = await self.client.get_entity(int(target_id))
            username = getattr(user, "username", "") or ""
            first_name = getattr(user, "first_name", "") or ""
        except Exception:
            username, first_name = "", ""
        who = (first_name or ("@" + username if username else str(target_id))).strip()
        if action == "set":
            with db() as c:
                c.execute(
                    "INSERT OR REPLACE INTO enemies"
                    " (user_id, username, first_name, delay, last_reply, reply_count,"
                    "  enabled, added_by, created_at)"
                    " VALUES (?, ?, ?, 1, 0, 0, 1, ?, ?)",
                    (int(target_id), username, first_name, OWNER_ID, int(time.time())),
                )
                c.commit()
            note = "<b>✅ دشمن تنظیم شد</b> — %s" % who
        else:
            with db() as c:
                c.execute("DELETE FROM enemies WHERE user_id = ?", (int(target_id),))
                c.commit()
            note = "<b>✅ دشمن حذف شد</b> — %s" % who
        try:
            await msg.delete()
        except Exception as e:
            log("enemy: could not delete the command:", e)
        sent = await self.client.send_message("me", note, parse_mode="html")
        self._mark_own(sent)

    # ----- update: recover missed TTL media from a PV's history -----

    async def update_command(self, username, event):
        """آپدیت [@یوزرنیم] — fetch the PV's recent history and save
        any timed photo/video/voice that is not already in the recent
        cache (i.e. it arrived while the self-bot was offline)."""
        if username:
            try:
                user = await self.client.get_entity(username)
                chat_id = int(getattr(user, "id", 0))
            except Exception:
                await self._reply(event, "<b>❌ اون یوزرنیم پیدا نشد</b>.")
                return
        elif getattr(event, "is_private", False):
            chat_id = int(event.chat_id)
        else:
            await self._reply(
                event,
                "<b>❌ یوزرنیم رو بده</b> — مثال: <code>آپدیت @kspslmsb</code>",
            )
            return
        try:
            history = await self.client.get_messages(chat_id, limit=50)
        except Exception as e:
            await self._reply(event, "<b>❌ نتونستم پیوی رو بخونم</b> — %s" % str(e)[:80])
            return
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
            await self._reply(
                event,
                "<b>✅ آپدیت تموم شد</b> — %d پیام تایم‌دار سیو شد.%s"
                % (saved, " (%d تا قابل بازیابی نبود)" % missed if missed else ""),
            )
        else:
            await self._reply(
                event,
                "<b>✅ آپدیت تموم شد</b> — چیزی برای سیو کردن پیدا نشد.%s"
                % (" (%d تا قابل بازیابی نبود)" % missed if missed else ""),
            )

    # ----- sticker: reply to a photo -> a WebP sticker -----

    async def make_sticker(self, event):
        """ساخت استیکر — reply to a photo; it is resized to 512x512
        WebP and sent back as a sticker."""
        msg = event.message
        reply_to = getattr(msg, "reply_to", None)
        reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
        if not reply_to_msg_id:
            await self._reply(event, "<b>❌ روی یه عکس ریپلای کن</b> — ساخت استیکر روی عکس کار می‌کنه.")
            return
        try:
            target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
        except Exception:
            target = None
        if target is None or self._media_kind(target) != "photo":
            await self._reply(event, "<b>❌ روی یه عکس ریپلای کن</b> — پیام ریپلای‌شده عکس نیست.")
            return
        try:
            from PIL import Image
        except ImportError:
            await self._reply(event, "<b>❌ ساخت استیکر در دسترس نیست</b> — کتابخانه تصویر نصب نشده.")
            return
        src = os.path.join(CACHE_DIR, "stk_%s.jpg" % int(time.time()))
        out = os.path.join(CACHE_DIR, "stk_%s.webp" % int(time.time()))
        try:
            got = await target.download_media(file=src)
            if not got or not os.path.exists(src):
                raise RuntimeError("download failed")
            img = Image.open(src).convert("RGBA")
            img.thumbnail((512, 512), Image.LANCZOS)
            img.save(out, "WEBP")
            sent = await self.client.send_file(
                event.chat_id, out,
                attributes=[DocumentAttributeSticker(alt="✨", stickerset=InputStickerSetEmpty())],
                reply_to=msg.id,
            )
            self._mark_own(sent)
        except Exception as e:
            log("make_sticker failed:", e)
            await self._reply(event, "<b>❌ استیکر ساخته نشد</b> — %s" % str(e)[:80])
        finally:
            for p in (src, out):
                try:
                    os.remove(p)
                except OSError:
                    pass

    # ----- gif: reply to a photo or video -> a GIF -----

    async def make_gif(self, event):
        """تبدیل به گیف — reply to a photo (PIL) or a video (ffmpeg)."""
        msg = event.message
        reply_to = getattr(msg, "reply_to", None)
        reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", None)
        if not reply_to_msg_id:
            await self._reply(event, "<b>❌ روی یه عکس یا ویدیو ریپلای کن</b> — تبدیل به گیف روی عکس و ویدیو کار می‌کنه.")
            return
        try:
            target = await self.client.get_messages(event.chat_id, ids=reply_to_msg_id)
        except Exception:
            target = None
        if target is None:
            await self._reply(event, "<b>❌ پیام ریپلای‌شده پیدا نشد</b>.")
            return
        kind = self._media_kind(target)
        if kind not in ("photo", "video"):
            await self._reply(event, "<b>❌ روی یه عکس یا ویدیو ریپلای کن</b> — پیام ریپلای‌شده عکس یا ویدیو نیست.")
            return
        src = os.path.join(CACHE_DIR, "gif_%s%s" % (int(time.time()), ".jpg" if kind == "photo" else ".mp4"))
        out = os.path.join(CACHE_DIR, "gif_%s.gif" % int(time.time()))
        try:
            got = await target.download_media(file=src)
            if not got or not os.path.exists(src):
                raise RuntimeError("download failed")
            if kind == "photo":
                from PIL import Image
                img = Image.open(src).convert("RGB")
                img.thumbnail((480, 480), Image.LANCZOS)
                img.save(out, "GIF")
            else:
                if shutil.which("ffmpeg") is None:
                    await self._reply(event, "<b>❌ تبدیل ویدیو به گیف در دسترس نیست</b> — ffmpeg نصب نشده.")
                    return
                res = subprocess.run(
                    ["ffmpeg", "-y", "-i", src, "-vf",
                     "fps=12,scale=320:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse",
                     out],
                    capture_output=True, timeout=120,
                )
                if res.returncode != 0 or not os.path.exists(out):
                    raise RuntimeError("ffmpeg failed")
            sent = await self.client.send_file(event.chat_id, out, reply_to=msg.id)
            self._mark_own(sent)
        except Exception as e:
            log("make_gif failed:", e)
            await self._reply(event, "<b>❌ گیف ساخته نشد</b> — %s" % str(e)[:80])
        finally:
            for p in (src, out):
                try:
                    os.remove(p)
                except OSError:
                    pass

    async def on_command_message(self, event):
        msg = event.message
        if msg is None or int(getattr(msg, "id", 0) or 0) in self._own_ids:
            return
        text = (msg.text or "").strip()
        if not text:
            return
        if is_panel_command(text):
            await self._reply(event, COMMANDS_TEXT)
            return
        if is_guide_command(text):
            await self._reply(event, GUIDE_TEXT)
            return
        if is_ping_command(text):
            await self.reply_ping(event)
            return
        ok, n = parse_install_command(text)
        if ok:
            asyncio.create_task(self.install_attackers(n, event))
            return
        ok, on = parse_clock_command(text)
        if ok:
            await self.set_clock(on, event)
            return
        ok, on = parse_recent_command(text)
        if ok:
            await self.set_recent(on, event)
            return
        ok, link = parse_download_command(text)
        if ok:
            asyncio.create_task(self.download_message(link, event))
            return
        ok, on = parse_font_clock_command(text)
        if ok:
            await self.set_font_clock(on, event)
            return
        ok, action = parse_enemy_command(text)
        if ok:
            asyncio.create_task(self.enemy_command(action, event))
            return
        ok, username = parse_update_command(text)
        if ok:
            asyncio.create_task(self.update_command(username, event))
            return
        if text == "ساخت استیکر":
            asyncio.create_task(self.make_sticker(event))
            return
        if text == "تبدیل به گیف":
            asyncio.create_task(self.make_gif(event))
            return
        ok, fast, n, body = parse_spam_command(text)
        if ok:
            # Edit 31 — no success message for spam: delete the
            # command and run it quietly; the spam itself shows it worked.
            try:
                await msg.delete()
            except Exception as e:
                log("spam: could not delete the command:", e)
            asyncio.create_task(self.spam_messages(n, body, fast, event, quiet=True))
            return
        if text.startswith("اسپم"):
            await self._reply(
                event,
                "<b>❌ اسپم درست نیست</b> — مثال: <code>اسپم 10 سلام</code> یا <code>اسپم سرعتی 10 سلام</code> (حداکثر ۱۰۰۰).",
            )
            return
        # Not a command — ignore (also covers our own replies, which
        # are outgoing too but never match a command exactly).

    async def reply_ping(self, event):
        """Ping is a number: measure one real round trip, then show it."""
        t0 = time.monotonic()
        sent = await self._reply(event, "🏓 ...")
        dt = (time.monotonic() - t0) * 1000
        try:
            await sent.edit("<b>🏓 پینگ سلف: %dms</b>" % int(dt), parse_mode="html")
        except Exception as e:
            log("ping edit failed:", e)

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
        _group, relays = get_group_and_relays()
        try:
            title = (await self.client.get_entity(group)).title or str(group)
        except Exception:
            title = str(group)
        targets = [(MAIN_BOT_ID, MAIN_BOT_USERNAME, MAIN_RIGHTS, "اتکر اصلی", True)]
        chosen = relays if n is None else relays[:n]
        with db() as c:
            names = {
                int(r[0]): (r[1] or "")
                for r in c.execute(
                    "SELECT bot_id, bot_username FROM bot_tokens WHERE enabled = 1"
                ).fetchall()
            }
        for bot_id in chosen:
            targets.append((bot_id, names.get(int(bot_id), ""), RELAY_RIGHTS, "اتکر", False))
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
        await self._reply(event, "<b>نصب اتکرها تموم شد:</b>\n" + "\n".join(results))

    # ----- clock: Tehran time next to the account name -----
    async def set_clock(self, on, event):
        if not self.me:
            self.me = await self.client.get_me()
        base = strip_clock_suffix(self.me.first_name or "")
        if on:
            set_state("clock_base_name", base)
            set_state("clock_on", "1")
            await self.clock_tick()
            await self._reply(
                event,
                "<b>✅ ساعت روشن شد</b> — هر دقیقه ساعت تهران کنار اسمت آپدیت می‌شه.",
            )
        else:
            set_state("clock_on", "0")
            try:
                await self.client(UpdateProfileRequest(first_name=base or self.me.first_name))
                self.me.first_name = base or self.me.first_name
            except FloodWaitError as e:
                log("clock off flood-wait:", e.seconds)
            except Exception as e:
                log("clock off failed:", e)
            await self._reply(event, "<b>✅ ساعت خاموش شد</b> — ساعت از کنار اسمت حذف شد.")

    async def set_font_clock(self, on, event):
        """Font clock: a new digit font every minute. Only works while
        the clock itself is on; turning it off restores plain digits."""
        if on and not clock_is_on():
            await self._reply(
                event,
                "<b>❌ اول ساعت رو روشن کن</b> — فونت ساعت فقط وقتی کار می‌کنه که ساعت روشن باشه.",
            )
            return
        set_state("font_clock_on", "1" if on else "0")
        await self.clock_tick()
        await self._reply(
            event,
            "<b>✅ فونت ساعت روشن شد</b> — عددهای ساعت هر دقیقه با یه فونت جدید نوشته می‌شن."
            if on
            else "<b>✅ فونت ساعت خاموش شد</b> — عددها دوباره عادی نوشته می‌شن.",
        )

    async def clock_loop(self):
        """Aligned clock: sleep until the next whole minute, then tick.
        A tick failure must never kill the loop (or the process)."""
        while True:
            try:
                await asyncio.sleep(seconds_until_next_minute())
                await self.clock_tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log("clock loop error:", e)
                await asyncio.sleep(5)

    async def clock_tick(self):
        """Once a minute: first_name = base + ' ' + Tehran HH:MM
        (styled with a new font each minute while the font clock is on)."""
        if not clock_is_on() or not self.client or not self.me:
            return
        base = get_state("clock_base_name", "") or strip_clock_suffix(self.me.first_name or "")
        hhmm = tehran_hhmm()
        if font_clock_is_on():
            tz = datetime.timezone(datetime.timedelta(seconds=TEHRAN_OFFSET))
            minute = datetime.datetime.now(tz).minute
            hhmm = style_clock_digits(hhmm, minute % len(CLOCK_FONTS))
        want = (base + " " + hhmm).strip()
        if (self.me.first_name or "") == want:
            return
        try:
            await self.client(UpdateProfileRequest(first_name=want))
            self.me.first_name = want
        except FloodWaitError as e:
            log("clock tick flood-wait:", e.seconds)
        except Exception as e:
            log("clock tick failed:", e)

    async def save_media_to_saved_messages(self, path, kind, header, text):
        """Send a media file to Saved Messages. Video messages
        (round videos) cannot carry a visible caption, so the details
        go in a reply under the saved video instead."""
        caption = header + ("\n\n" + text if text else "")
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
    async def set_recent(self, on, event):
        set_state("recent_on", "1" if on else "0")
        await self._reply(
            event,
            "<b>✅ ریسنت روشن شد</b> — پیام‌های پاک‌شده پیوی توی سیو مسیج ذخیره می‌شن."
            if on
            else "<b>✅ ریسنت خاموش شد</b> — دیگه چیزی سیو نمی‌شه.",
        )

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
            if "DocumentAttributeVideo" in kinds:
                for a in attrs:
                    if type(a).__name__ == "DocumentAttributeVideo" and getattr(a, "round_message", False):
                        return "video_note"
                return "ttl_video" if getattr(media, "ttl_seconds", None) else "video"
            if "DocumentAttributeAudio" in kinds:
                for a in attrs:
                    if type(a).__name__ == "DocumentAttributeAudio" and getattr(a, "voice", False):
                        return "voice"
            if "DocumentAttributeSticker" in kinds:
                return "sticker"
            if "DocumentAttributeAnimated" in kinds:
                return "gif"
            return "document"
        return "document"

    async def on_incoming_message(self, event):
        """Cache incoming PV messages (text + media) for the recent feature."""
        msg = event.message
        if msg is None or getattr(msg, "out", False):
            return
        if not getattr(event, "is_private", False):
            return
        chat_id = getattr(event, "chat_id", None)
        if not chat_id or int(chat_id) == (self.me.id if self.me else 0):
            return  # Saved Messages to self — nothing to recover there
        sender = await event.get_sender() if hasattr(event, "get_sender") else None
        kind = self._media_kind(msg)
        path = ""
        if kind:
            size = 0
            try:
                size = int(getattr(getattr(msg, "file", None), "size", 0) or 0)
            except Exception:
                pass
            if size <= MEDIA_MAX_BYTES:
                try:
                    os.makedirs(CACHE_DIR, exist_ok=True)
                    ext = ""
                    try:
                        ext = getattr(getattr(msg, "file", None), "ext", "") or ""
                    except Exception:
                        pass
                    path = os.path.join(CACHE_DIR, "%s_%s%s" % (chat_id, msg.id, ext))
                    # Timed photos/videos are downloaded on arrival —
                    # that is the only moment they still exist.
                    got = await msg.download_media(file=path)
                    # download_media returns None for media that cannot
                    # be downloaded (e.g. a link preview): do not store
                    # a path to a file that was never created.
                    if not got or not os.path.exists(path) or os.path.getsize(path) == 0:
                        path = ""
                except Exception as e:
                    log("recent media download failed:", e)
                    path = ""
        cache_message(
            chat_id, msg.id,
            getattr(sender, "id", None) or getattr(event, "sender_id", None),
            getattr(sender, "first_name", "") or "",
            getattr(sender, "username", "") or "",
            int(getattr(msg, "date", None).timestamp()) if getattr(msg, "date", None) else int(time.time()),
            msg.text or "",
            kind, path,
        )
        # Edit 31 — while recent is on, incoming PV media is ALSO
        # saved separately the moment it arrives (photo, video, voice,
        # video message, timed): not only when it is deleted later.
        if recent_is_on() and kind and path and os.path.exists(path) and os.path.getsize(path) > 0:
            name = (getattr(sender, "first_name", "") or "").strip()
            uname = (getattr(sender, "username", "") or "").strip()
            who = name + (" (@" + uname + ")" if uname else "")
            header = (
                "<b>📥 پیام جدید پیوی</b>\n"
                "👤 " + (who or "ناشناس") + "\n"
                "🕐 " + tehran_stamp(int(getattr(msg, "date", None).timestamp()) if getattr(msg, "date", None) else int(time.time()))
            )
            try:
                await self.save_media_to_saved_messages(path, kind, header, msg.text or "")
            except Exception as e:
                log("recent auto-save failed:", e)

    async def on_deleted(self, event):
        """A message was deleted in a chat — recover it from the cache."""
        for mid in event.deleted_ids or []:
            # Channel/supergroup deletes carry the chat id; private
            # ones do not (chat_id is None) — resolve by message id.
            chat_id = getattr(event, "chat_id", None)
            row = get_cached(chat_id, mid) if chat_id else None
            if not row:
                row = get_cached_any(mid)
            if not row:
                continue
            delete_cached(row["chat_id"], mid, remove_file=False)
            if not recent_is_on():
                # Off: the row is gone now and can never be recovered.
                continue
            name = (row.get("sender_name") or "").strip()
            uname = (row.get("sender_username") or "").strip()
            who = name + (" (@" + uname + ")" if uname else "")
            header = (
                "<b>🗑 پیام حذف‌شده</b>\n"
                "👤 " + (who or "ناشناس") + "\n"
                "🕐 " + tehran_stamp(row.get("date") or int(time.time()))
            )
            text = (row.get("text") or "").strip()
            kind = row.get("media_type") or ""
            path = row.get("media_path") or ""
            try:
                if kind and path and os.path.exists(path) and os.path.getsize(path) > 0:
                    await self.save_media_to_saved_messages(path, kind, header, text)
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                elif text:
                    sent = await self.client.send_message("me", header + "\n\n" + text, parse_mode="html")
                    self._mark_own(sent)
                else:
                    sent = await self.client.send_message(
                        "me", header + "\n<i>(رسانه قابل بازیابی نبود)</i>", parse_mode="html")
                    self._mark_own(sent)
            except Exception as e:
                log("recent save failed:", e)

    # ----- download: fetch a linked message into Saved Messages -----
    async def download_message(self, link, event):
        parsed = parse_message_link(link)
        if not parsed:
            await self._reply(
                event,
                "<b>❌ لینک درست نیست</b> — لینک باید به یه پیام باشه (t.me/.../123).",
            )
            return
        chat_ref, msg_id = parsed
        try:
            msg = await self.client.get_messages(chat_ref, ids=msg_id)
        except Exception as e:
            log("download get_messages failed:", e)
            await self._reply(event, "<b>❌ نتونستم پیام رو بگیرم</b> — " + str(e)[:100])
            return
        if not msg:
            await self._reply(
                event, "<b>❌ پیام پیدا نشد</b> — شاید توی اون چنل/گروه نیستی."
            )
            return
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
                    sent = await self.client.send_file(
                        "me", path, caption=text or None, parse_mode="html",
                        voice_note=(kind == "voice"), video_note=(kind == "video_note"),
                        attributes=attrs, thumb=thumb_path,
                    )
                    self._mark_own(sent)
                    try:
                        os.remove(path)
                        if thumb_path:
                            os.remove(thumb_path)
                    except OSError:
                        pass
            elif text:
                sent = await self.client.send_message("me", text)
                self._mark_own(sent)
            else:
                # No text and no downloadable media (a poll, a dice,
                # a bare link preview...): forward it as-is.
                sent = await self.client.forward_messages("me", msg)
                self._mark_own(sent)
        except Exception as e:
            log("download save failed:", e)
            await self._reply(event, "<b>❌ دانلود نشد</b> — " + str(e)[:100])
            return
        await self._reply(event, "<b>✅ دانلود شد و توی سیو مسیج ذخیره شد</b>")

    # ----- spam: normal (5 msgs, 2s rest) or fast (no rest), max 1000 -----
    async def spam_messages(self, n, body, fast, event, quiet=False):
        """Send `body` n times to the command's chat. Normal: rest
        2s after every 5 messages. Fast: no rest. Unless quiet, bold
        started and completion replies; FloodWait stops it with a
        clear report."""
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

    async def poll_login(self):
        """Drive the mini-app login state machine (one row, id=1)."""
        row = get_login_row()
        if not row:
            return
        state = row.get("state") or "idle"
        if state == "logged_out":
            if self.client:
                try:
                    await self.client.log_out()
                except Exception:
                    pass
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
                self.me = None
                self.handler_registered = False
                log("logged out (from the mini app)")
            clear_session()
            set_login("idle")
            return
        if self.me:
            return  # already logged in; nothing to do (the client
            # alone is not proof — it exists through the whole login)
        if state == "code_requested":
            phone = normalize_phone(row.get("phone") or "")
            if not phone:
                set_login("failed", error="شماره نامعتبره")
                return
            if not self.client:
                api_id, api_hash = get_api_creds()
                if not api_id or not api_hash:
                    set_login("failed", error="API تنظیم نشده — API ID و API Hash رو وارد کن")
                    return
                self.client = TelegramClient(StringSession(), api_id, api_hash)
                await self.client.connect()
            try:
                sent = await self.client.send_code_request(phone)
                self.pending_phone = phone
                self.pending_hash = sent.phone_code_hash
                set_login("code_sent", phone_code_hash=sent.phone_code_hash)
                log("login code sent to", phone)
            except Exception as e:
                log("send_code failed:", e)
                set_login("failed", error=str(e)[:200])
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
                self.client = None
        elif state == "verifying":
            code = (row.get("code") or "").strip()
            phone = self.pending_phone or normalize_phone(row.get("phone") or "")
            if not self.client:
                # Restarted mid-login: the code request belonged to the
                # old client, so ask for a fresh code instead of failing.
                set_login("code_requested", code="", password="")
                return
            if not phone or not code:
                set_login("failed", error="کد نرسید — دوباره تلاش کن")
                return
            try:
                await self.client.sign_in(
                    phone, code, phone_code_hash=self.pending_hash or row.get("phone_code_hash")
                )
                await self.finish_login()
            except SessionPasswordNeededError:
                set_login("needs_password")
                log("account needs its 2FA password")
            except (PhoneCodeInvalidError, PhoneCodeExpiredError):
                set_login("failed", error="کد اشتباهه یا منقضی شده — دوباره بفرست")
            except Exception as e:
                log("sign_in failed:", e)
                set_login("failed", error=str(e)[:200])
        elif state == "verifying_password":
            password = row.get("password") or ""
            if not self.client:
                # Restarted mid-login: start over with a fresh code.
                set_login("code_requested", code="", password="")
                return
            if not password:
                set_login("failed", error="رمز نرسید — دوباره تلاش کن")
                return
            try:
                await self.client.sign_in(password=password)
                await self.finish_login()
            except Exception as e:
                log("password sign_in failed:", e)
                set_login("failed", error="رمز اشتباهه — دوباره تلاش کن")

    async def finish_login(self):
        self.me = await self.client.get_me()
        save_session(
            self.me.id,
            self.me.first_name or "",
            self.me.username or "",
            self.client.session.save(),
        )
        # Clear the one-time code/password — they must not linger.
        set_login("active", code="", password="")
        self.pending_phone = None
        self.pending_hash = None
        self.register_watcher()
        try:
            sent = await self.client.send_message("me", WELCOME_TEXT, parse_mode="html")
            self._mark_own(sent)
        except Exception as e:
            log("welcome message failed:", e)
        log("logged in as", self.me.first_name, "@" + (self.me.username or ""))

    async def run(self):
        if not get_api_creds()[0]:
            log("not configured yet — API ID/Hash can be entered in the mini app (or as Railway variables)")
        await self.connect_with_session()
        prune_cache()
        asyncio.create_task(self.clock_loop())
        last_beat = 0
        last_prune = time.time()
        while True:
            now = time.time()
            if now - last_beat >= HEARTBEAT_SECONDS:
                heartbeat()
                last_beat = now
            if now - last_prune >= 3600:
                prune_cache()
                last_prune = now
            try:
                await self.poll_login()
            except Exception as e:
                log("poll error:", e)
            await asyncio.sleep(POLL_SECONDS)


def main():
    bot = SelfBot()
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
