#!/usr/bin/env python3
"""شناسایی جوین اجباری — forced-join autoclicker engine (Edit 54).

Why this file exists
--------------------
Edit 53's checklist froze at all-✗ 0% on Ali's phone (screenshot
2026-12-16: helper prompt, Ali replied
``https://t.me/totall_film_bot?start=698f653cd909``, checklist
appeared and never changed, bot never visibly started).  Root
cause found in main.py ``autoclicker_start``: it calls
``_helper_inline_send(chat_id, text, keyboard=kb)`` WITHOUT
``register=``, then calls
``_register_inline_message("autoclicker", reg_token, chat_id,
sent["msg_id"])`` — but that helper's signature is
``_register_inline_message(clicked, register)`` where ``register``
must be ``"hreg:autoclicker:<token>"``.  The hex token alone
fails its 3-part check, so it returns ``""`` immediately:
``inline_message_id`` was ALWAYS empty, every checklist edit fell
back to ``client.edit_message(chat_id, msg_id)`` on a message the
HELPER bot sent inline (the self account cannot edit it), the
edit failed silently in a log line, and the checklist stayed at
the initial 0% forever — whether or not the run itself moved.
Ali's real لغو tap was also swallowed as the (never-done)
registration tap by helper.py's hreg handler, so cancel did
nothing either.

This module is the clean rewrite: a dependency-injected engine
with NO Telegram imports, so tests simulate Telegram end to end
(fake transport + fake clock, no network).  The integrator wires
it to Telethon + the helper inline message; see "Integration"
below.  Design rules from Ali's Edit 54 spec:

* The engine starts deterministically: ``run()`` emits the
  initial checklist snapshot BEFORE touching the transport, and
  emits a fresh snapshot on EVERY state transition (step
  running/done/failed/skipped, problem raised, choice taken,
  final).  A frozen checklist is therefore impossible unless
  the integrator's edit path itself is broken — and the
  snapshot carries the exact text+keyboard to edit in.
* NEVER a silent hang: every wait has a timeout, and on ANY
  problem (bot silent, no channels found, join failed, flood
  wait, confirm button not found / click failed, view/react
  step failed, no file arrived, save failed, leave failed,
  invalid link, unexpected error) the engine diagnoses what
  happened, shows it in the checklist with remedy choices as
  glass buttons, waits for Ali's choice, and asks AGAIN if the
  remedy hits another problem.  لغو cancels cleanly at any
  point (including while a problem is waiting).
* Choice/join/confirm buttons disappear once used: the snapshot
  emitted right after a choice carries only the لغو button
  again, and the final snapshot carries no buttons at all.

Transport protocol (integrator implements, all async)
-----------------------------------------------------
    async def send_start(bot, start_param) -> None
        Send "/start" (+ " " + start_param) to @bot.
    async def next_message(bot, timeout) -> msg | None
        Next incoming (or edited) message FROM @bot, or None
        after ``timeout`` seconds.  Must honour the timeout.
    async def history(bot, limit) -> list[msg]
        Recent messages with @bot, newest first (album items /
        button edits the live feed may have missed).
    async def join_channel(channel) -> None
        Join @channel (or "+invitehash").  Raise on failure;
        raise FloodWaitError(seconds) / any exception carrying a
        ``seconds`` attribute for flood waits.
    async def leave_channel(channel) -> None
    async def click(msg, button_text) -> None
        Tap the inline callback button with that exact text.
    async def save_media(msg) -> bool
        Deliver to Saved Messages: forward, else download +
        re-upload.  True on success.
    async def view_react(msg) -> None          # optional
        Perform the view/reaction the bot asked for, if the
        integrator can; the engine also waits ``view_wait``
        seconds and then clicks the «انجام شد»-style button.

Messages are duck-typed Telethon messages (``.id``, ``.text``,
``.entities``, ``.reply_markup.rows[].buttons[]`` with
``.text``/``.url``, ``.media``, ``.grouped_id``, ``.date``) or
Bot-API dicts (``message_id``, ``text``/``caption``,
``entities``, ``reply_markup.inline_keyboard``, ``photo`` /
``document`` / ``video`` / ...).  The engine passes the
original message object back to click()/save_media().

Clock protocol: ``now() -> float`` and ``async sleep(seconds)``.
Default RealClock (time.time + asyncio.sleep); tests inject
a fake clock so 3s join spacing / 30s timers run instantly.

Integration (exact hooks for main.py/helper.py)
-----------------------------------------------
    engine = AutoclickerEngine(
        transport, on_update=edit_checklist, run_id=reg_token)
    task = asyncio.create_task(engine.run(link))
    # on_update(snapshot): edit the helper inline message with
    #   snapshot["text"] and snapshot["keyboard"] — via the
    #   REGISTERED inline_message_id (pass
    #   register="hreg:autoclicker:<reg_token>" to
    #   _helper_inline_send; that was the Edit 53 bug).
    # Callback routing (helper -> queue_helper_action -> self):
    #   "hac54:cancel:<run_id>"            -> engine.cancel()
    #   "hac54:choice:<run_id>:<choice_id>" -> engine.choose(choice_id)
    # State keys: keep the engine object on the subscriber
    #   (self._autoclicker54) + its task; result dict from run()
    #   is {status, bot, start_param, saved, joined, left,
    #   problems, steps}.  No DB state is required by the engine.
"""

import asyncio
import re
import time

__all__ = [
    "STEPS",
    "FloodWaitError",
    "RealClock",
    "AutoclickerEngine",
    "parse_bot_link",
    "extract_bot_links",
    "extract_channels",
    "is_confirm_button",
    "is_reaction_button",
    "find_confirm_button",
    "find_reaction_button",
    "parse_timer_seconds",
    "progress_bar",
    "message_text",
    "message_buttons",
]

# The 7 checklist steps, Ali's exact labels/order (screenshot).
STEPS = (
    "استارت کردن ربات",
    "شناسایی چنل ها",
    "جوین شدن چنل ها",
    "کلیک روی «جوین شدم»",
    "صبر برای پیام بازدید / ری اکشن",
    "کلیک روی «ری اکشن زدم» / «بازدید کردم»",
    "گرفتن فایل و سیو کردن",
)

_MARKS = {"pending": "✗", "running": "⏳", "done": "✓",
          "failed": "✗", "skipped": "✓"}


class FloodWaitError(Exception):
    """Transport raises this (or anything with ``.seconds``)."""

    def __init__(self, seconds):
        super().__init__("flood wait %ss" % seconds)
        self.seconds = float(seconds)


class _Cancelled(Exception):
    pass


class _ChoiceTimeout(Exception):
    pass


class _LeaveRequested(Exception):
    pass


class _Failed(Exception):
    pass


class RealClock:
    # Wall clock (not monotonic) so history freshness can compare
    # against Telethon message dates.
    def now(self):
        return time.time()

    async def sleep(self, seconds):
        await asyncio.sleep(max(0.0, float(seconds)))


# ---------------------------------------------------------------------------
# Parsing helpers (pure, exported for tests + integrator reuse)
# ---------------------------------------------------------------------------

_DIGITS = {}
for _i in range(10):
    _DIGITS[chr(0x06F0 + _i)] = str(_i)   # Persian ۰-۹
    _DIGITS[chr(0x0660 + _i)] = str(_i)   # Arabic ٠-٩
_DIGIT_TABLE = str.maketrans(_DIGITS)


def _norm_digits(text):
    return str(text or "").translate(_DIGIT_TABLE)


_BOT_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/"
    r"([A-Za-z][A-Za-z0-9_]{2,}bot)"
    r"(?:\?(?:start|startapp)=([A-Za-z0-9_\-]+))?",
    re.IGNORECASE)
_TG_RESOLVE_RE = re.compile(
    r"tg://resolve\?domain=([A-Za-z][A-Za-z0-9_]{2,}bot)"
    r"(?:&start=([A-Za-z0-9_\-]+))?", re.IGNORECASE)
_BARE_BOT_RE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{2,}bot)$",
                          re.IGNORECASE)


def parse_bot_link(link):
    """``t.me/<bot>?start=<param>`` -> (bot_username, start_param).

    Also tg://resolve links and a bare ``@namebot``.  ('', '')
    when it is not a bot link."""
    text = str(link or "").strip()
    for regex in (_BOT_LINK_RE, _TG_RESOLVE_RE, _BARE_BOT_RE):
        match = regex.search(text)
        if match:
            return match.group(1), (match.group(2) or "") \
                if match.lastindex and match.lastindex >= 2 else ""
    return "", ""


def _attr(obj, *names):
    for name in names:
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if value:
            return value
    return None


def message_text(msg):
    return str(_attr(msg, "text", "message", "caption",
                     "raw_text") or "")


def _msg_id(msg):
    raw = _attr(msg, "id", "message_id")
    try:
        return int(raw) if raw else 0
    except (TypeError, ValueError):
        return 0


def _msg_ts(msg):
    date = _attr(msg, "date", "ts", "timestamp")
    if date is None:
        return 0.0
    if isinstance(date, (int, float)):
        return float(date)
    try:
        return float(date.timestamp())
    except Exception:
        return 0.0


def _msg_media(msg):
    if _attr(msg, "media"):
        return True
    if isinstance(msg, dict):
        return any(msg.get(key) for key in (
            "photo", "document", "video", "audio", "voice",
            "animation", "sticker", "video_note"))
    return False


def message_buttons(msg):
    """[(text, url_or_None, callback_data_or_None)] for a message,
    Telethon markup or Bot-API dict, in row order."""
    buttons = []

    def add(text, url, data):
        buttons.append((str(text or ""), url or None, data or None))

    def walk(node):
        if node is None:
            return
        if isinstance(node, dict):
            if "text" in node and ("url" in node
                                   or "callback_data" in node):
                add(node.get("text"), node.get("url"),
                    node.get("callback_data"))
            for key in ("inline_keyboard", "rows", "buttons"):
                walk(node.get(key))
            return
        rows = getattr(node, "rows", None)
        if rows:
            for row in rows:
                walk(row)
            return
        inner = getattr(node, "buttons", None)
        if inner:
            for btn in inner:
                walk(btn)
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item)
            return
        text = getattr(node, "text", None)
        if text is not None:
            data = getattr(node, "data", None)
            if isinstance(data, (bytes, bytearray)):
                data = bytes(data).decode("utf-8", "ignore")
            add(text, getattr(node, "url", None), data)

    walk(_attr(msg, "reply_markup"))
    walk(_attr(msg, "buttons"))
    return buttons


_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+|t\.me/[^\s<>\"'\)\]]+"
                     r"|tg://[^\s<>\"'\)\]]+", re.IGNORECASE)


def message_links(msg):
    """Every URL in a message: text + entities + button URLs."""
    urls = list(_URL_RE.findall(message_text(msg)))
    for entity in _attr(msg, "entities", "caption_entities") or []:
        url = _attr(entity, "url")
        if url:
            urls.append(str(url))
    for _text, url, _data in message_buttons(msg):
        if url:
            urls.append(str(url))
    return urls


def extract_bot_links(msg):
    """[(bot, start_param, url)] for bot links in a message."""
    out = []
    for url in message_links(msg):
        bot, param = parse_bot_link(url)
        if bot and (bot, param) not in [(b, p) for b, p, _ in out]:
            out.append((bot, param, url))
    return out


_RESERVED = {"proxy", "socks", "addstickers", "addtheme", "share",
             "iv", "joinchat", "setlanguage", "bg", "boost", "c",
             "s", "addlist", "login", "confirmphone"}
_CHANNEL_LINK_RE = re.compile(
    r"(?:t\.me|telegram\.me)/(\+?[A-Za-z0-9_\-]{3,})", re.IGNORECASE)
_INVITE_RE = re.compile(
    r"(?:t\.me|telegram\.me)/(?:joinchat/)?(\+[A-Za-z0-9_\-]+)",
    re.IGNORECASE)


def extract_channels(msgs, bot=""):
    """Forced-join channels demanded by ``msgs``: inline URL
    buttons AND text/entity links AND @mentions, de-duplicated
    in first-seen order.  Bots (incl. the target bot) and
    reserved t.me paths are excluded; invites keep their
    ``+hash`` form."""
    channels = []
    seen = set()

    def add(name):
        key = name.lower()
        if key not in seen:
            seen.add(key)
            channels.append(name)

    for msg in msgs or []:
        for url in message_links(msg):
            invite = _INVITE_RE.search(url)
            if invite:
                add(invite.group(1))
                continue
            match = _CHANNEL_LINK_RE.search(url)
            if not match:
                continue
            name = match.group(1)
            low = name.lower()
            if low in _RESERVED or low.endswith("bot") \
                    or low == str(bot or "").lower():
                continue
            add(name)
        for name in re.findall(r"@([A-Za-z][A-Za-z0-9_]{3,})",
                               message_text(msg)):
            low = name.lower()
            if low.endswith("bot") or low == str(bot or "").lower():
                continue
            add(name)
    return channels


def _btn_norm(text):
    return " ".join(str(text or "").replace("‌", " ").split()).lower()


_CONFIRM_WORDS = (
    "تایید عضویت", "تأیید عضویت", "تایید", "تأیید", "عضوم شدم",
    "عضو شدم", "جوین شدم", "بررسی عضویت", "چک عضویت", "بررسی",
    "دانلود", "دریافت فایل", "گرفتن فایل", "joined", "i joined",
    "check membership", "verify", "download", "get file",
)
_REACTION_WORDS = (
    "ری اکشن زدم", "ری‌اکشن زدم", "بازدید کردم", "ویو زدم",
    "انجام شد", "انجام دادم", "دیدم", "done", "viewed", "reacted",
)
_NEVER_CONFIRM = ("لغو", "بازگشت", "cancel", "back", "بستن")


def is_confirm_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _CONFIRM_WORDS)


def is_reaction_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _REACTION_WORDS)


def find_confirm_button(msgs):
    """(msg, button_text) of the forced-join confirm button, or
    (None, None).  Any name: strong confirm words first
    («تایید عضویت | دانلود ✅», «عضوم شدم», «بررسی»...); failing
    that, a SOLE callback button (not reaction/cancel/back) is
    the confirm whatever it is called.  URL buttons are channels,
    never the confirm."""
    callback_buttons = []
    for msg in msgs or []:
        for text, url, data in message_buttons(msg):
            if url or not text.strip():
                continue
            callback_buttons.append((msg, text))
            if is_confirm_button(text) \
                    and not is_reaction_button(text):
                return msg, text
    usable = [(msg, text) for msg, text in callback_buttons
              if not is_reaction_button(text)
              and not any(word in _btn_norm(text)
                          for word in _NEVER_CONFIRM)]
    if len(usable) == 1:
        return usable[0]
    return None, None


def find_reaction_button(msg):
    """Button text of the «ری اکشن زدم»/«بازدید کردم» button."""
    for text, url, _data in message_buttons(msg):
        if not url and is_reaction_button(text):
            return text
    return None


def parse_timer_seconds(text):
    """«مدیای ارسال شده پس از [30] ثانیه حذف خواهد شد» -> 30.
    Bracketed or bare ``N ثانیه`` (Persian/Arabic digits fine),
    also ``[30]`` alone next to حذف.  None when no timer."""
    if not isinstance(text, str):
        return None
    t = _norm_digits(text)
    for pattern in (r"\[\s*(\d{1,4})\s*\]\s*ثانیه",
                    r"پس از\s*(\d{1,4})\s*ثانیه",
                    r"(\d{1,4})\s*ثانیه\s*(?:دیگه\s*)?حذف",
                    r"حذف[^\d]{0,20}\[\s*(\d{1,4})\s*\]"):
        match = re.search(pattern, t)
        if match:
            seconds = int(match.group(1))
            return seconds if 0 < seconds <= 3600 else None
    return None


def progress_bar(pct):
    pct = max(0, min(100, int(pct)))
    filled = pct // 10
    return "█" * filled + "░" * (10 - filled)


def _flood_seconds(exc):
    seconds = getattr(exc, "seconds", None)
    if seconds:
        try:
            return float(seconds)
        except (TypeError, ValueError):
            pass
    match = re.search(r"(?:flood|wait)[^\d]{0,20}(\d+)",
                      str(exc).lower())
    return float(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class AutoclickerEngine:
    """One شناسایی جوین اجباری run.  See module docstring for the
    transport/clock protocols and integration hooks."""

    def __init__(self, transport, on_update=None, run_id="",
                 clock=None, response_timeout=30.0, burst_window=10.0,
                 burst_quiet=3.0, join_delay=3.0, leave_delay=2.0,
                 view_wait=7.0, file_timeout=90.0, media_quiet=5.0,
                 choice_timeout=300.0, poll_interval=0.25,
                 max_problems=20, history_limit=15):
        self.transport = transport
        self.on_update = on_update
        self.run_id = str(run_id or "1")
        self.clock = clock or RealClock()
        self.response_timeout = float(response_timeout)
        self.burst_window = float(burst_window)
        self.burst_quiet = float(burst_quiet)
        self.join_delay = float(join_delay)
        self.leave_delay = float(leave_delay)
        self.view_wait = float(view_wait)
        self.file_timeout = float(file_timeout)
        self.media_quiet = float(media_quiet)
        self.choice_timeout = float(choice_timeout)
        self.poll_interval = max(0.01, float(poll_interval))
        self.max_problems = int(max_problems)
        self.history_limit = int(history_limit)

        self.bot = ""
        self.start_param = ""
        self.phase = "idle"
        self.status = "running"     # running|success|cancelled|
        #                             stopped|failed|timeout
        self.steps = [{"label": label, "state": "pending",
                       "note": ""} for label in STEPS]
        self.joined = []            # channels joined, in order
        self.left = []              # channels left again
        self.channels = []          # channels demanded this round
        self.saved_count = 0
        self._saved_ids = set()
        self._seen_msgs = {}        # id -> msg (latest version)
        self.problems = []          # [{id, title, detail, choice}]
        self._problem = None
        self._choices = []
        self._choice_value = None
        self._choice_event = None   # asyncio.Event, made in run()
        self._cancelled = False
        self._round_started_at = 0.0
        self._last_bot_text = ""
        self._confirm = (None, None)

    # -- public control ------------------------------------------------
    def cancel(self):
        """لغو: cancel cleanly from any wait/problem.  Idempotent."""
        self._cancelled = True
        if self._choice_event is not None \
                and not self._choice_event.is_set():
            self._choice_value = "cancel"
            self._choice_event.set()

    def choose(self, choice_id):
        """Deliver Ali's glass-button choice.  True when a problem
        was waiting and the id is one of its choices (or cancel)."""
        if self._problem is None or self._choice_event is None:
            return False
        if choice_id != "cancel" and choice_id not in \
                [c["id"] for c in self._choices]:
            return False
        self._choice_value = choice_id
        self._choice_event.set()
        return True

    @property
    def waiting_for_choice(self):
        return self._problem is not None

    def snapshot(self):
        done = sum(1 for s in self.steps
                   if s["state"] in ("done", "skipped"))
        pct = int(done * 100 / len(STEPS))
        if self._problem is not None:
            keyboard = [[{"text": c["label"],
                          "callback_data": "hac54:choice:%s:%s"
                          % (self.run_id, c["id"]),
                          "style": c.get("style", "primary")}]
                        for c in self._choices]
        elif self.status == "running":
            keyboard = [[{"text": "لغو",
                          "callback_data": "hac54:cancel:"
                          + self.run_id,
                          "style": "danger"}]]
        else:
            keyboard = []
        snap = {
            "run_id": self.run_id,
            "phase": self.phase,
            "status": self.status,
            "bot": self.bot,
            "start_param": self.start_param,
            "steps": [dict(s) for s in self.steps],
            "percent": pct,
            "problem": dict(self._problem) if self._problem else None,
            "choices": [dict(c) for c in self._choices],
            "joined": list(self.joined),
            "saved": self.saved_count,
            "keyboard": keyboard,
        }
        snap["text"] = self._render(snap)
        return snap

    def _render(self, snap):
        lines = ["<b>🤖 شناسایی جوین اجباری</b>", ""]
        for step in snap["steps"]:
            note = step["note"]
            if step["state"] == "running" and not note:
                note = "در حال..."
            lines.append("%s %s%s" % (
                _MARKS[step["state"]], step["label"],
                (" — " + note) if note else ""))
        lines.append("")
        lines.append("%s %d%%" % (progress_bar(snap["percent"]),
                                  snap["percent"]))
        if snap["problem"]:
            lines.append("")
            lines.append("<b>⚠️ مشکل: %s</b>" % snap["problem"]["title"])
            if snap["problem"].get("detail"):
                lines.append(snap["problem"]["detail"])
            lines.append("یکی از گزینه‌ها رو انتخاب کن:")
        elif self.status == "success":
            lines.append("")
            lines.append("<b>✅ تموم شد — %d فایل توی سیو مسیج "
                         "ذخیره شد</b>" % self.saved_count)
        elif self.status == "cancelled":
            lines.append("")
            lines.append("<b>🚫 لغو شد</b>")
        elif self.status == "stopped":
            lines.append("")
            lines.append("<b>⏹ متوقف شد — از چنل‌ها لفت دادم</b>")
        elif self.status in ("failed", "timeout"):
            lines.append("")
            lines.append("<b>❌ انجام نشد</b>")
        return "\n".join(lines)

    async def _emit(self, phase=None):
        if phase:
            self.phase = phase
        if self.on_update is None:
            return
        result = self.on_update(self.snapshot())
        if asyncio.iscoroutine(result):
            await result

    # -- step helpers ----------------------------------------------------
    async def _step(self, index, state, note="", phase=None):
        self.steps[index]["state"] = state
        self.steps[index]["note"] = note
        await self._emit(phase)

    def _reset_steps(self):
        self.steps = [{"label": label, "state": "pending",
                       "note": ""} for label in STEPS]
        self.channels = []
        self._confirm = (None, None)
        self._round_started_at = self.clock.now()

    # -- waiting primitives (every wait timed + cancellable) -------------
    async def _sleep(self, seconds):
        deadline = self.clock.now() + max(0.0, float(seconds))
        while True:
            if self._cancelled:
                raise _Cancelled()
            remaining = deadline - self.clock.now()
            if remaining <= 0:
                return
            await self.clock.sleep(min(self.poll_interval, remaining))

    async def _wait_message(self, timeout):
        """Next bot message or None on timeout; _Cancelled on لغو."""
        if self._cancelled:
            raise _Cancelled()
        task = asyncio.ensure_future(
            self.transport.next_message(self.bot, float(timeout)))
        deadline = self.clock.now() + float(timeout)
        try:
            while True:
                if task.done():
                    return task.result()
                if self._cancelled:
                    task.cancel()
                    raise _Cancelled()
                if self.clock.now() >= deadline:
                    task.cancel()
                    return None
                await self.clock.sleep(min(
                    self.poll_interval,
                    max(0.01, deadline - self.clock.now())))
        except _Cancelled:
            raise
        except asyncio.CancelledError:
            task.cancel()
            raise

    def _remember(self, msg):
        if msg is None:
            return None
        mid = _msg_id(msg)
        if mid:
            self._seen_msgs[mid] = msg
        text = message_text(msg).strip()
        if text:
            self._last_bot_text = text
        return msg

    async def _history_msgs(self):
        try:
            history = await self.transport.history(
                self.bot, self.history_limit)
        except Exception:
            return []
        out = []
        for msg in history or []:
            if msg is None or getattr(msg, "out", False):
                continue
            ts = _msg_ts(msg)
            # Freshness: only this round's messages (album items
            # missed live), never an old burst from a prior run.
            # Wall-clock dates vs a monotonic clock cannot be
            # compared, so only filter when both look like epochs.
            if ts > 1_000_000_000 and \
                    self._round_started_at > 1_000_000_000 and \
                    ts < self._round_started_at - 5:
                continue
            self._remember(msg)
            out.append(msg)
        return out

    async def _collect_burst(self, first, window=None, quiet=None):
        """Opening burst: first message + everything until quiet,
        merged with history (buttons may arrive by edit / on a
        later message — the Morphin case)."""
        window = self.burst_window if window is None else window
        quiet = self.burst_quiet if quiet is None else quiet
        msgs = {}
        if first is not None:
            self._remember(first)
            msgs[_msg_id(first) or id(first)] = first
        deadline = self.clock.now() + window
        while self.clock.now() < deadline:
            wait = min(quiet, deadline - self.clock.now())
            if wait <= 0:
                break
            msg = await self._wait_message(wait)
            if msg is None:
                break
            self._remember(msg)
            msgs[_msg_id(msg) or id(msg)] = msg
        for msg in await self._history_msgs():
            msgs.setdefault(_msg_id(msg) or id(msg), msg)
        return list(msgs.values())

    # -- problem asking ----------------------------------------------------
    async def _ask(self, problem_id, title, detail, choices):
        """Show a problem + remedy glass buttons, wait for Ali.

        ``choices``: [(id, label, style)].  A لغو choice is added
        when missing.  Returns the chosen id; raises _Cancelled
        (لغو / cancel()), _ChoiceTimeout (no answer in
        choice_timeout), _Failed (too many problems in one run).
        The snapshot emitted after the choice has the choice
        buttons REMOVED (only لغو remains)."""
        if self._cancelled:
            raise _Cancelled()
        if len(self.problems) >= self.max_problems:
            raise _Failed("too many problems")
        choices = [{"id": cid, "label": label, "style": style}
                   for cid, label, style in choices]
        if "cancel" not in [c["id"] for c in choices]:
            choices.append({"id": "cancel", "label": "لغو",
                            "style": "danger"})
        self._problem = {"id": problem_id, "title": title,
                         "detail": detail}
        self._choices = choices
        self._choice_value = None
        self._choice_event = asyncio.Event()
        record = {"id": problem_id, "title": title,
                  "detail": detail, "choice": None}
        self.problems.append(record)
        await self._emit("problem")
        deadline = self.clock.now() + self.choice_timeout
        while not self._choice_event.is_set():
            if self._cancelled:
                self._choice_value = "cancel"
                break
            if self.clock.now() >= deadline:
                self._problem = None
                self._choices = []
                record["choice"] = "timeout"
                await self._emit("problem_timeout")
                raise _ChoiceTimeout(problem_id)
            await self.clock.sleep(min(
                self.poll_interval,
                max(0.01, deadline - self.clock.now())))
        choice = self._choice_value or "cancel"
        record["choice"] = choice
        self._problem = None
        self._choices = []
        if choice == "cancel" or self._cancelled:
            raise _Cancelled()
        await self._emit("working")   # choice buttons now gone
        return choice

    # -- media saving --------------------------------------------------------
    async def _save_one(self, msg):
        """Save one media message (forward else download+reupload
        is the transport's job), asking Ali on failure.
        True when saved or deliberately skipped."""
        mid = _msg_id(msg)
        if mid and mid in self._saved_ids:
            return True
        while True:
            try:
                ok = await self.transport.save_media(msg)
            except _Cancelled:
                raise
            except Exception as exc:
                ok = False
                detail = "سیو فایل خطا داد: %s" % exc
            else:
                detail = "ربات فوروارد رو بسته و دانلود هم نشد."
            if ok:
                if mid:
                    self._saved_ids.add(mid)
                self.saved_count += 1
                return True
            choice = await self._ask(
                "save_failed", "فایل سیو نشد", detail,
                [("retry_save", "دوباره سیو کن", "success"),
                 ("skip_file", "این فایل رو رد کن", "primary")])
            if choice == "skip_file":
                return False
            # retry_save loops and asks again if it fails again.

    async def _save_media_in(self, msgs):
        saved_now = 0
        for msg in msgs or []:
            if _msg_media(msg) and await self._save_one(msg):
                saved_now += 1
        return saved_now

    # -- joining ---------------------------------------------------------------
    async def _join_channels(self, channels):
        """Join 3s apart; ask Ali on every failure/flood.
        Returns True when all joined (or Ali said continue)."""
        pending = [c for c in channels if c not in self.joined]
        first = True
        while pending:
            failed = []
            for channel in pending:
                if not first:
                    await self._sleep(self.join_delay)
                first = False
                while True:
                    await self._step(
                        2, "running",
                        "در حال جوین @%s..." % channel.lstrip("@"),
                        phase="joining")
                    try:
                        await self.transport.join_channel(channel)
                    except _Cancelled:
                        raise
                    except Exception as exc:
                        flood = _flood_seconds(exc)
                        if flood:
                            choice = await self._ask(
                                "flood_wait",
                                "تلگرام محدودیت گذاشت (FloodWait)",
                                "برای جوین @%s باید %d ثانیه صبر "
                                "کنیم." % (channel.lstrip("@"),
                                           int(flood)),
                                [("wait_retry",
                                  "%d ثانیه صبر کن و دوباره جوین شو"
                                  % int(flood), "success"),
                                 ("continue_anyway",
                                  "بدون این چنل ادامه بده",
                                  "primary")])
                            if choice == "wait_retry":
                                await self._sleep(flood + 1)
                                continue
                            failed.append(channel)
                            break
                        failed.append(channel)
                        break
                    else:
                        if channel not in self.joined:
                            self.joined.append(channel)
                        break
            if not failed:
                return True
            choice = await self._ask(
                "join_failed", "جوین بعضی چنل‌ها نشد",
                "این چنل‌ها جوین نشدن: %s — شاید پرایوتن یا "
                "لینکشون عوض شده." % "، ".join(
                    "@" + c.lstrip("@") for c in failed),
                [("retry_join", "دوباره جوین شو", "success"),
                 ("continue_anyway", "با همینا ادامه بده",
                  "primary")])
            if choice == "continue_anyway":
                return False
            pending = [c for c in failed if c not in self.joined]
            first = False
        return True

    async def _leave_channels(self, ask=True):
        """Slowly leave every joined channel (2s apart)."""
        first = True
        for channel in list(self.joined):
            if not first:
                # Leave spacing, but a لغو must not hang here.
                try:
                    await self._sleep(self.leave_delay)
                except _Cancelled:
                    return
            first = False
            while True:
                try:
                    await self.transport.leave_channel(channel)
                except Exception as exc:
                    if ask and not self._cancelled:
                        try:
                            choice = await self._ask(
                                "leave_failed",
                                "لفت دادن از چنل نشد",
                                "از @%s نتونستم لفت بدم: %s"
                                % (channel.lstrip("@"), exc),
                                [("retry_leave", "دوباره لفت بده",
                                  "success"),
                                 ("skip_leave", "بیخیال، ولش کن",
                                  "primary")])
                        except (_Cancelled, _ChoiceTimeout):
                            return
                        if choice == "retry_leave":
                            continue
                    break
                else:
                    break
            if channel in self.joined:
                self.joined.remove(channel)
            if channel not in self.left:
                self.left.append(channel)

    # -- confirm clicking ------------------------------------------------------
    async def _click_confirm(self, msgs):
        """Find + click the confirm button; ask on click failure.
        Returns True clicked, False not found / Ali skipped."""
        msg, text = find_confirm_button(msgs)
        if msg is None:
            return False
        self._confirm = (msg, text)
        while True:
            await self._step(3, "running",
                             "در حال کلیک «%s»..." % text,
                             phase="confirming")
            try:
                await self.transport.click(msg, text)
            except _Cancelled:
                raise
            except Exception as exc:
                flood = _flood_seconds(exc)
                choices = [("retry_click", "دوباره کلیک کن",
                            "success"),
                           ("wait_file", "بدون کلیک صبر کن فایل بیاد",
                            "primary")]
                if flood:
                    choices.insert(0, (
                        "wait_retry",
                        "%d ثانیه صبر کن و دوباره کلیک کن"
                        % int(flood), "success"))
                choice = await self._ask(
                    "confirm_click_failed", "کلیک روی تایید نشد",
                    "دکمه «%s» هست ولی کلیکش خطا داد: %s"
                    % (text, exc), choices)
                if choice == "wait_file":
                    await self._step(3, "failed",
                                     "کلیک نشد، بدون کلیک ادامه")
                    return False
                if choice == "wait_retry":
                    await self._sleep((flood or 0) + 1)
                continue
            await self._step(3, "done", "«%s» کلیک شد" % text)
            return True

    # -- one round ---------------------------------------------------------------
    async def _start_and_collect(self):
        """Step 1: /start the bot, wait for its answer (asking
        Ali when silent), collect the opening burst."""
        resend = True
        while True:
            await self._step(
                0, "running",
                "در حال استارت @%s..." % self.bot, phase="starting")
            if resend:
                try:
                    await self.transport.send_start(
                        self.bot, self.start_param)
                except _Cancelled:
                    raise
                except Exception as exc:
                    flood = _flood_seconds(exc)
                    choices = [("retry_start", "دوباره استارت بزن",
                                "success")]
                    if flood:
                        choices.insert(0, (
                            "wait_retry",
                            "%d ثانیه صبر کن و دوباره" % int(flood),
                            "success"))
                    choice = await self._ask(
                        "start_failed", "استارت ربات نشد",
                        "پیام /start به @%s نرفت: %s"
                        % (self.bot, exc), choices)
                    if choice == "wait_retry":
                        await self._sleep((flood or 0) + 1)
                    resend = True
                    continue
            try:
                msg = await self._wait_message(self.response_timeout)
            except _Cancelled:
                raise
            except Exception as exc:
                choice = await self._ask(
                    "start_failed", "جواب ربات نیومد",
                    "منتظر جواب @%s بودم ولی خطا داد: %s"
                    % (self.bot, exc),
                    [("retry_start", "دوباره استارت بزن", "success"),
                     ("wait_more", "بیشتر صبر کن", "primary")])
                resend = choice == "retry_start"
                continue
            if msg is not None:
                await self._step(0, "done", "@%s جواب داد" % self.bot)
                return await self._collect_burst(msg)
            choice = await self._ask(
                "bot_silent", "ربات جواب نداد",
                "@%s توی %d ثانیه هیچ پیامی نداد — شاید خاموشه "
                "یا لینک start منقضی شده." % (
                    self.bot, int(self.response_timeout)),
                [("retry_start", "دوباره استارت بزن", "success"),
                 ("wait_more", "بیشتر صبر کن", "primary")])
            resend = choice == "retry_start"

    async def _gate(self, msgs):
        """Steps 2-4: channels -> join -> confirm.  Returns
        'collect' (go wait for the file), 'saved' (media already
        arrived and was saved) or 'restart'."""
        while True:
            # Media already in the burst: goal achieved, save it
            # before any deletion timer can fire.
            if any(_msg_media(m) for m in msgs):
                await self._step(6, "running", "در حال سیو فایل...",
                                 phase="saving")
                await self._save_media_in(msgs)
                if self.saved_count:
                    return "saved"
            channels = extract_channels(msgs, bot=self.bot)
            self.channels = channels
            confirm_msg, _text = find_confirm_button(msgs)
            if channels:
                await self._step(
                    1, "done", "%d چنل: %s" % (
                        len(channels),
                        " ".join("@" + c.lstrip("@")
                                 for c in channels[:5])),
                    phase="channels_found")
                joined_all = await self._join_channels(channels)
                await self._step(
                    2, "done" if joined_all else "failed",
                    "%d از %d چنل جوین شد" % (
                        len([c for c in channels
                             if c in self.joined]), len(channels)))
            elif confirm_msg is None:
                await self._step(1, "failed", "چنلی پیدا نشد")
                choice = await self._ask(
                    "no_channels", "چنل جوین اجباری پیدا نشد",
                    "ربات جواب داد ولی نه چنلی توی دکمه‌ها/متن "
                    "هست نه دکمه تایید. آخرین پیام ربات: %s"
                    % (self._last_bot_text[:200] or "—"),
                    [("restart", "از اول استارت بزن", "success"),
                     ("wait_file", "بدون جوین صبر کن فایل بیاد",
                      "primary")])
                if choice == "restart":
                    return "restart"
                await self._step(1, "skipped", "چنلی نبود")
                await self._step(2, "skipped", "لازم نبود")
                await self._step(3, "skipped", "دکمه‌ای نبود")
                return "collect"
            else:
                await self._step(1, "skipped", "چنلی نبود")
                await self._step(2, "skipped", "لازم نبود")
            # Confirm button (any name).
            if await self._click_confirm(msgs):
                return "collect"
            # Not found yet: the bot may add it by edit / later.
            more = await self._collect_burst(
                await self._wait_message(min(10.0, self.burst_window)),
                window=min(6.0, self.burst_window), quiet=2.0)
            msgs = msgs + [m for m in more if m not in msgs]
            if any(_msg_media(m) for m in msgs):
                continue
            if await self._click_confirm(msgs):
                return "collect"
            await self._step(3, "failed", "دکمه تایید پیدا نشد")
            choice = await self._ask(
                "confirm_not_found", "دکمه تایید پیدا نشد",
                "چنل‌ها جوین شدن ولی دکمه‌ای برای تایید عضویت "
                "پیدا نکردم. آخرین پیام ربات: %s"
                % (self._last_bot_text[:200] or "—"),
                [("recheck", "دوباره بررسی کن", "success"),
                 ("wait_file", "بدون کلیک صبر کن فایل بیاد",
                  "primary"),
                 ("restart", "از اول استارت بزن", "primary")])
            if choice == "restart":
                return "restart"
            if choice == "wait_file":
                await self._step(3, "skipped", "بدون کلیک ادامه")
                return "collect"
            # recheck: fresh history + a short wait, then loop.
            fresh = await self._collect_burst(
                await self._wait_message(min(10.0, self.burst_window)),
                window=min(6.0, self.burst_window), quiet=2.0)
            msgs = msgs + [m for m in fresh if m not in msgs]
            if await self._click_confirm(msgs):
                return "collect"
            # Still nothing: loop asks again (never silent).

    async def _view_react_step(self, msg):
        """Steps 5-6: view/react prompt -> wait -> click done."""
        await self._step(4, "done", "پیام بازدید / ری اکشن اومد",
                         phase="view_react")
        view_react = getattr(self.transport, "view_react", None)
        if view_react is not None:
            try:
                await view_react(msg)
            except Exception:
                pass
        await self._step(5, "running",
                         "صبر %d ثانیه‌ای بازدید..." % int(self.view_wait))
        await self._sleep(self.view_wait)
        while True:
            text = find_reaction_button(msg)
            if text is None:
                # The button may sit on a newer message.
                for other in await self._history_msgs():
                    text = find_reaction_button(other)
                    if text:
                        msg = other
                        break
            if text is None:
                choice = await self._ask(
                    "reaction_not_found", "دکمه «انجام شد» پیدا نشد",
                    "پیام بازدید/ری اکشن اومد ولی دکمه‌ای برای "
                    "تاییدش پیدا نکردم.",
                    [("done_manually", "خودم انجام دادم، ادامه بده",
                      "success"),
                     ("recheck", "دوباره بررسی کن", "primary")])
                if choice == "done_manually":
                    await self._step(5, "skipped",
                                     "خودت انجام دادی")
                    return
                continue
            try:
                await self.transport.click(msg, text)
            except _Cancelled:
                raise
            except Exception as exc:
                choice = await self._ask(
                    "reaction_click_failed",
                    "کلیک «%s» نشد" % text,
                    "کلیک دکمه بازدید/ری اکشن خطا داد: %s" % exc,
                    [("retry_click", "دوباره کلیک کن", "success"),
                     ("done_manually", "خودم انجام دادم، ادامه بده",
                      "primary")])
                if choice == "done_manually":
                    await self._step(5, "skipped",
                                     "خودت انجام دادی")
                    return
                continue
            await self._step(5, "done", "«%s» کلیک شد" % text)
            return

    async def _collect_file(self):
        """Step 7 (+5/6 prompts, nested links, second gates):
        collect ALL album/burst media, saving each item the
        moment it arrives (before the deletion timer), until
        quiet.  Returns 'saved' | 'nested' | 'restart'."""
        deadline = self.clock.now() + self.file_timeout
        timer_deadline = None
        last_media_at = None
        await self._step(6, "running", "منتظر فایل...",
                         phase="collecting")
        while True:
            now = self.clock.now()
            if self.saved_count and last_media_at is not None and \
                    now - last_media_at >= self.media_quiet:
                return "saved"
            if timer_deadline is not None and now >= timer_deadline:
                if self.saved_count:
                    return "saved"
                # Timer fired with nothing saved: fall through to
                # the no-file ask below.
                deadline = min(deadline, now)
            if now >= deadline:
                # History sweep: album items may have arrived
                # while we were clicking.
                swept = await self._save_media_in(
                    await self._history_msgs())
                if swept or self.saved_count:
                    last_media_at = self.clock.now()
                    deadline = self.clock.now() + self.media_quiet + 1
                    timer_deadline = None
                    continue
                await self._step(6, "failed", "فایل نیومد")
                choice = await self._ask(
                    "no_file", "فایل نیومد",
                    "بعد از تایید، توی %d ثانیه هیچ فایلی نیومد. "
                    "آخرین پیام ربات: %s" % (
                        int(self.file_timeout),
                        self._last_bot_text[:200] or "—"),
                    [("wait_more", "بیشتر صبر کن", "success"),
                     ("click_again", "دوباره تایید رو بزن",
                      "primary"),
                     ("restart", "از اول استارت بزن", "primary")])
                if choice == "restart":
                    return "restart"
                if choice == "click_again":
                    msg, text = self._confirm
                    if msg is not None and text:
                        try:
                            await self.transport.click(msg, text)
                        except Exception:
                            pass
                    else:
                        await self._click_confirm(
                            list(self._seen_msgs.values()))
                await self._step(6, "running", "منتظر فایل...",
                                 phase="collecting")
                deadline = self.clock.now() + self.file_timeout
                timer_deadline = None
                continue
            wait = min(deadline - now, 20.0)
            if timer_deadline is not None:
                wait = min(wait, max(0.1, timer_deadline - now))
            if last_media_at is not None:
                wait = min(wait, max(
                    0.1, last_media_at + self.media_quiet - now))
            msg = await self._wait_message(max(0.1, wait))
            if msg is None:
                continue
            self._remember(msg)
            text = message_text(msg)
            seconds = parse_timer_seconds(text)
            if _msg_media(msg):
                # Save IMMEDIATELY: album items are deleted when
                # the timer fires, collecting first loses them.
                if await self._save_one(msg):
                    last_media_at = self.clock.now()
                    await self._step(
                        6, "running",
                        "%d فایل سیو شد، منتظر بقیه آلبوم..."
                        % self.saved_count, phase="collecting")
                if seconds:
                    timer_deadline = self.clock.now() + seconds
                continue
            if seconds:
                timer_deadline = self.clock.now() + seconds
                await self._step(
                    6, "running",
                    "تایمر حذف %d ثانیه — دارم سیو می‌کنم" % seconds,
                    phase="collecting")
                continue
            # Nested bot link: ask continue / leave.
            nested = [(bot, param) for bot, param, _url
                      in extract_bot_links(msg)
                      if (bot.lower(), param)
                      != (self.bot.lower(), self.start_param)]
            if nested and not self.saved_count:
                bot, param = nested[0]
                choice = await self._ask(
                    "nested_link", "ربات یه لینک دیگه داد",
                    "لینک بعدی: https://t.me/%s%s — ادامه بدم یا "
                    "از چنل‌ها لفت بدم؟" % (
                        bot, ("?start=" + param) if param else ""),
                    [("continue_link", "اره، ادامه بده", "success"),
                     ("leave_channels", "نه، از چنل ها لفت بده",
                      "danger")])
                if choice == "leave_channels":
                    raise _LeaveRequested()
                self.bot, self.start_param = bot, param
                return "nested"
            # View / react prompt.
            if find_reaction_button(msg) or any(
                    word in text for word in
                    ("بازدید", "ری اکشن", "ری‌اکشن", "ویو")):
                await self._view_react_step(msg)
                deadline = self.clock.now() + self.file_timeout
                await self._step(6, "running", "منتظر فایل...",
                                 phase="collecting")
                continue
            # Bot says not joined: re-join + re-confirm, asking.
            if any(word in text for word in
                   ("عضو نیست", "عضو نشد", "هنوز عضو", "جوین نشد",
                    "not joined")) and not self.saved_count:
                choice = await self._ask(
                    "not_joined", "ربات میگه هنوز عضو نشدی",
                    "پیام ربات: %s" % text[:200],
                    [("rejoin_confirm", "دوباره جوین + تایید",
                      "success"),
                     ("restart", "از اول استارت بزن", "primary")])
                if choice == "restart":
                    return "restart"
                # Force re-join: forget joined state for these.
                self.joined = [c for c in self.joined
                               if c not in self.channels]
                await self._join_channels(self.channels)
                await self._click_confirm(
                    list(self._seen_msgs.values()) + [msg])
                deadline = self.clock.now() + self.file_timeout
                continue
            # A fresh confirm gate mid-flow.
            if not self.saved_count:
                confirm_msg, _t = find_confirm_button([msg])
                if confirm_msg is not None:
                    await self._click_confirm([msg])
                    deadline = self.clock.now() + self.file_timeout
                    continue

    # -- main entry --------------------------------------------------------------
    async def run(self, link):
        """Run the whole flow for a bot link.  Emits the initial
        snapshot before any transport call; always ends with a
        final snapshot (no buttons) and a result dict:
        {status, bot, start_param, saved, joined, left,
        problems, steps}.  Never raises for flow problems."""
        self._choice_event = asyncio.Event()
        self._round_started_at = self.clock.now()
        bot, param = parse_bot_link(link)
        self.bot, self.start_param = bot, param
        await self._emit("starting")     # initial 0% checklist
        try:
            if not bot:
                await self._ask(
                    "invalid_link", "لینک ربات پیدا نشد",
                    "این لینک ربات تلگرام نیست: %s"
                    % str(link or "")[:200],
                    [("cancel", "لغو", "danger")])
                raise _Failed("invalid link")
            while True:
                msgs = await self._start_and_collect()
                outcome = await self._gate(msgs)
                if outcome == "collect":
                    outcome = await self._collect_file()
                if outcome == "saved":
                    break
                # 'nested' (new bot already set) or 'restart'
                # (same bot): fresh checklist, keep joined/saved.
                self._reset_steps()
                await self._emit("starting")
            # Success: untouched steps were not needed.
            for index, step in enumerate(self.steps):
                if step["state"] in ("pending", "running"):
                    step["state"] = "skipped"
                    step["note"] = step["note"] or "لازم نبود"
            self.steps[6]["state"] = "done"
            self.steps[6]["note"] = "%d فایل سیو شد" % self.saved_count
            self.status = "success"
            await self._emit("done")
            await self._leave_channels()
            await self._emit("done")
        except _Cancelled:
            self.status = "cancelled"
            self._problem = None
            self._choices = []
            await self._emit("cancelled")
            await self._leave_channels(ask=False)
            await self._emit("cancelled")
        except _LeaveRequested:
            self.status = "stopped"
            await self._emit("stopped")
            await self._leave_channels(ask=False)
            await self._emit("stopped")
        except _ChoiceTimeout:
            self.status = "timeout"
            await self._emit("timeout")
            await self._leave_channels(ask=False)
            await self._emit("timeout")
        except _Failed:
            self.status = "failed"
            await self._emit("failed")
            await self._leave_channels(ask=False)
            await self._emit("failed")
        except Exception as exc:  # never a silent hang
            self.status = "failed"
            self.problems.append({
                "id": "unexpected", "title": "خطای غیرمنتظره",
                "detail": str(exc), "choice": None})
            for step in self.steps:
                if step["state"] == "running":
                    step["state"] = "failed"
                    step["note"] = "خطا: %s" % exc
            await self._emit("failed")
            await self._leave_channels(ask=False)
            await self._emit("failed")
        return {
            "status": self.status,
            "bot": self.bot,
            "start_param": self.start_param,
            "saved": self.saved_count,
            "joined": list(self.joined),
            "left": list(self.left),
            "problems": list(self.problems),
            "steps": [dict(s) for s in self.steps],
        }
