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
starts watching Saved Messages for: پنل / پینگ / نصب اتکرها [N].

نصب اتکرها promotes, in the set spam group, the main bot (full admin)
then the relay bots in Tokens list order (message-only admin), 3s
apart. No number = all relay bots.

The session string lives in self_accounts (same /data volume as the
PHP bot) — never in git. TELETHON_API_ID / TELETHON_API_HASH come
from the container env (Railway variables) or from the mini app
(masked inputs, stored in self_login) — see get_api_creds().
Without them the mini app login asks for them first.
"""

import asyncio
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from util import normalize_phone, parse_install_command, is_panel_command, is_ping_command  # noqa: E402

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
from telethon.tl.functions.channels import EditAdminRequest  # noqa: E402
from telethon.tl.types import ChatAdminRights  # noqa: E402

DB_PATH = os.environ.get("DB_PATH", "/data/attack.db")
if not os.path.exists(DB_PATH):
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "attack.db")
MAIN_BOT_ID = 9165375223  # teror6449bot — the "اتکر اصلی" (same as config.php BOT_ID)
POLL_SECONDS = 5
HEARTBEAT_SECONDS = 30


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
    manage_topics=True,
)
# Relay attackers: admin, but only the message right — no management.
RELAY_RIGHTS = ChatAdminRights(post_messages=True)

COMMANDS_TEXT = (
    "دستورات سلف اتکر:\n"
    "پنل — نمایش دستورات\n"
    "پینگ — بررسی آنلاین بودن\n"
    "نصب اتکرها [N] — اد کردن اتکرها به‌عنوان ادمین گروه"
)

WELCOME_TEXT = (
    "✅ ورود موفق — سلف اتکر فعال شد\n\n" + COMMANDS_TEXT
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
        self.client.add_event_handler(self.on_saved_message, events.NewMessage(chats="me", outgoing=True))
        self.handler_registered = True
        log("watching Saved Messages")

    async def on_saved_message(self, event):
        text = (event.message.text or "").strip()
        reply = await self.handle_command(text)
        if reply:
            await event.respond(reply)

    async def handle_command(self, text):
        """One Saved Messages command. Returns the reply text (or None).
        The install flow runs in the background and reports when done."""
        if is_panel_command(text):
            return COMMANDS_TEXT
        if is_ping_command(text):
            return "🏓 پونگ — سلف اتکر آنلاینه ✅"
        ok, n = parse_install_command(text)
        if ok:
            asyncio.create_task(self.install_attackers(n))
        return None

    async def install_attackers(self, n):
        group, relays = get_group_and_relays()
        if not group:
            await self.client.send_message(
                "me", "❌ گروه ست نشده — اول .پنل رو توی گروه بزن تا گروه شناخته بشه."
            )
            return
        targets = [(MAIN_BOT_ID, MAIN_RIGHTS, "اتکر اصلی", True)]
        chosen = relays if n is None else relays[:n]
        for bot_id in chosen:
            targets.append((bot_id, RELAY_RIGHTS, "اتکر", False))
        await self.client.send_message(
            "me",
            "⏳ نصب اتکرها شروع شد — %d اتکر با فاصله ۳ ثانیه ادمین می‌شن..." % len(targets),
        )
        results = []
        for bot_id, rights, rank, is_main in targets:
            label = "اتکر اصلی" if is_main else ("@" + str(bot_id))
            try:
                await self.client(EditAdminRequest(group, bot_id, rights, rank))
                results.append("✅ %s ادمین شد%s" % (label, " (فول دسترسی)" if is_main else " (فقط پیام)"))
            except ChatAdminRequiredError:
                results.append("❌ %s — خودت توی گروه ادمین نیستی" % label)
                break
            except UserNotParticipantError:
                results.append("❌ %s — این بات توی گروه نیست، اول ادش کن" % label)
            except FloodWaitError as e:
                results.append("❌ %s — تلگرام محدود کرد (%d ثانیه صبر کن)" % (label, e.seconds))
                break
            except Exception as e:
                results.append("❌ %s — %s" % (label, str(e)[:100]))
            await asyncio.sleep(self.install_gap)
        await self.client.send_message("me", "نصب اتکرها تموم شد:\n" + "\n".join(results))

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
            await self.client.send_message("me", WELCOME_TEXT)
        except Exception as e:
            log("welcome message failed:", e)
        log("logged in as", self.me.first_name, "@" + (self.me.username or ""))

    async def run(self):
        if not get_api_creds()[0]:
            log("not configured yet — API ID/Hash can be entered in the mini app (or as Railway variables)")
        await self.connect_with_session()
        last_beat = 0
        while True:
            now = time.time()
            if now - last_beat >= HEARTBEAT_SECONDS:
                heartbeat()
                last_beat = now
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
