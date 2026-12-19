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
    async def join_channel(channel) -> None | dict | entity
        Join @channel (or "+invitehash").  Raise on failure;
        raise FloodWaitError(seconds) / any exception carrying a
        ``seconds`` attribute for flood waits.  RETURN what was
        actually joined: {"title", "entity", "id", "username"}
        (any subset) or the entity itself — Edit 56: the engine
        stores entity/id AT JOIN TIME and leaves by that, never
        by re-resolving a "+invitehash" (a hash cannot be left
        by; that was Ali's «لفت دادن به مشکل خورد»).
    async def leave_channel(ref) -> None
        ``ref`` is the stored entity object when join returned
        one, else the numeric channel id, else the public
        username, else (last resort, public only) the original
        channel string.  Accept all of those.
    async def resolve_channel(channel) -> dict | entity  # opt.
        Edit 56: resolve a channel WITHOUT joining, for the
        already-participant path (join raises, so no entity was
        stored).  For "+hash" use CheckChatInviteRequest ->
        ChatInviteAlready.chat.  Return same shape as join.
    async def click(msg, button_text) -> None
        Tap the inline callback button with that exact text.
    async def save_media(msg) -> bool
        Deliver to Saved Messages: forward, else download +
        re-upload.  True on success.
    async def view_react(msg) -> None          # optional
        Perform the view/reaction the bot asked for, if the
        integrator can; the engine also waits ``view_wait``
        seconds and then clicks the «انجام شد»-style button.
    async def view_channel(target) -> None     # optional, Edit 95
        Actually open/view the channel behind a «مشاهده کانال»
        URL button (or a joined channel ref): fetch its recent
        posts and increment their views + read-ack, so the
        uploader's view registration really lands before the
        engine clicks «مشاهده کردم».
    async def list_joined_channels() -> list   # optional, Edit 55
        For the 500-channel cap remedy: every channel/group the
        account is in, as dicts {channel (username or id),
        title, last_message_ts, protected, pinned, is_admin,
        is_creator}.  Without it the engine can only ask/skip.
    async def channel_title(channel) -> str    # optional, Edit 55
        Display name for the success report; join_channel may
        also RETURN a title str / {"title": ...} instead.
        leave_channel must accept whatever list_joined_channels
        returns as ``channel`` (username OR numeric id) plus the
        stored entity/id refs described above.

Edit 55 (link handling + limits, Ali's 2026-12-16 screenshots)
--------------------------------------------------------------
AniPlusMiniBot: the opening message had a URL button
«دریافت انیمه» ↗ t.me/AniPlusEndBot?start=554627625 AND a
callback «دانلود با لینک مستقیم».  Edit 54's find_confirm_button
only sees callbacks and «دانلود» is a confirm word, so it
clicked the direct-download callback and waited for a file
that never comes (57% «لغو شد»).  Kirtusabot/Link-bot: after
confirm, a green URL button «دریافت فایل 📩» ↗ to the next bot
appeared and the engine waited for a file instead of following
it.  Fix: delivery candidates are RANKED (delivery URL bot-link
> delivery callback > other bot-link > direct-download) and
followed as a nested bot flow (depth <= 3, loop detection,
checklist per level); a strong confirm («جوین شدم»/«بررسی
عضویت») after joining still wins over a delivery URL sitting
in the same gate message.  Success now reports how many
channels were joined + their names and ASKS «میخوای ازشون لفت
بدم؟» (confirm = leave 3s apart with progress, decline =
keep).  Limits: ChannelsTooMuch (500 cap) asks to leave exactly
as many oldest/unused channels as needed, then continues;
FloodWait/other limits diagnose -> ask -> remedy -> continue.
>5 channels join 5s apart, <=5 join 3s apart.

Edit 56 (leave fix + private display + episode boxes)
-----------------------------------------------------
Ali phone-tested Edit 55: tapping «اره، لفت بده» hit a problem
and private invite channels showed as «@+hash».  Root cause:
the engine kept only the extracted channel STRING ("+hash" /
username) and threw away everything join_channel returned
except a title, so leave had to re-resolve the hash — which
Telegram cannot do (no username; the transport raised
"invite channel entity unknown", worst on the
already-participant path where join raised before any entity
was stored anywhere).  Fix: join/resolve results (entity, id,
username, title) are stored per channel at join time and
leave_channel receives entity > id > username; per-channel
leave results are reported and a failed/skipped leave is no
longer counted as left.  channel_display(): public -> @name,
private -> title if known else the https://t.me/+hash link
as-is, NEVER @+hash, everywhere.

Multi-episode download boxes (AniPlus «قسمت 04 : 480p | 720p |
1080p | 720p x265 | 1080p x265», ANIMWORLDDL «Episode 01:
480 | 720 | 1080»): a message with >=3 episodes carrying
quality text-links, whether the run is invoked ON it
(run(link, source_msg=msg)) or it arrives mid-flow, presents
glass «انتخاب تکی» (one episode -> quality) / «انتخاب گرفتن
قسمت» (از قسمت X تا Y -> quality) under the checklist, with
paginated episode pickers; selected episode links are then
fetched sequentially through the normal flow (joined channels
kept across episodes).  <3 episodes keeps Edit 55 behaviour.

Edit 57 (uploader-link detection)
---------------------------------
Quality text-links are UPLOADER links: >2 of them in one
message = an uploader box, never a forced-join gate and never
a channel link presented as «دانلود کنم؟».  The picker shows
the qualities as glass options first; tapping a quality asks
فقط یه قسمت / ادامه تا کدوم قسمت؟ (range) / همه قسمت‌ها با
همین کیفیت, then fetches with that same quality.  The Edit 56
«انتخاب تکی» / «انتخاب گرفتن قسمت» modes stay below the
quality grid.  Two labeled download links (TeenMovix «دانلود
تریلر» / «دانلود زیرنویس چسبیده») show both with their own
text on the buttons, tap fetches that one, plus «هر دو رو
بگیر».  Promo/guide/channel links (خرید VPN, کانال راهنما,
@TeenMovix, Anilist/MyAnimeList, Season One) are never
uploader links, never join demands and never delivery
candidates.  Episodes×qualities and labeled-link posts share
one parser (parse_download_box) and one picker.

Edit 69 («دریافت فایل» gate + text delivery + لفت دادن)
-------------------------------------------------------
After visit/react, the confirm button is often «دریافت فایل»
(or دریافت رسانه / دریافت / گرفتن فایل), not «ری اکشن زدم»:
those labels are now reaction/view confirm AND delivery
confirm everywhere.  Root cause of "clicked once at 6s in
90s": a gate button arriving mid-collect was clicked via the
delivery-candidate branch, which never armed
``next_reaction_click`` (only collect entry / the view step
did), and re-clicks used the stale stored message with
errors swallowed.  Now any gate click re-arms the timer,
clicks land at 6/15/25/40/60s offsets from the gate button
appearing, every attempt refetches the freshest copy of the
button from history and is logged (snapshot/result
``gate_clicks``), and a bot re-sending the same gate button
updates the fresh copy instead of an immediate re-click.
Success after a gate click is ANY new bot message: plain
text/link deliveries are saved/forwarded via save_media
exactly like a file (flow-control texts — timer, view/react
prompt, not-joined, waiting, gate/candidate/box messages —
excluded; multi-part text saves until quiet like an album).
Every recovery ask with joined channels also offers
«لفت دادن»: leave them all and end stopped/clean.

Edit 70 (dual uploaders: nested link beats save-anything)
----------------------------------------------------------
Edit 69's save-anything broke the two-uploader flow: after
the gate, the first bot sends an AD POST (photo + caption
«برای تماشا وارد لینک زیر شوید
https://t.me/<second_bot>?start=get_...») and the media
branch saved that poster as «1 فایل سیو شد» before the
nested-link candidate was ever checked — the second uploader
was never started.  Priority is now explicit everywhere a
save can happen (gate burst, live collect, deadline history
sweep): a followable nested bot link (``t.me/<bot>?start=``
in caption/text/buttons, not visited/tried, within depth)
is followed FIRST and only the final delivery is saved.
Plain text/link delivery with NO nested link still saves
exactly as Edit 69, and media arriving after something was
already saved this round (album) is never hijacked.

Edit 73 part A (join pacing / anti-limit + priority re-check)
--------------------------------------------------------------
Telegram publishes no join-rate limit; cautious guides put a
warmed account around 15-30 joins/day and a fresh one at 3-5,
and retrying before a FloodWait expires makes limits worse.
Those numbers are heuristics, not official limits, so the
default is deliberately slow: the gap after a join attempt
escalates from the user-chosen base (default 5s since Edit 77, 3-20s; +7s each subsequent join, capped
at 60s) plus 0-5s jitter, measured from the previous attempt
(so time spent answering a prompt counts).  Leaves pace too
(12s, 17s, ... capped at 45s + jitter; bounded cleanup).
A rolling-24h ledger caps successful joins at 20/day by
default: at the cap the owner is asked «continue anyway /
stop» instead of the engine silently joining on.  The ledger
is in-memory unless the integrator passes
``join_ledger_load`` / ``join_ledger_save`` callbacks (sync or
async; same names on the transport also work) persisting the
JSON-able dict ``{joins: [ts...], cooldown_until,
cooldown_reason, last_attempt_ts, updated_at}`` — without
hooks the cap/cooldown only span one engine/run.  FloodWait
<= 120s on join/leave auto-waits the exact seconds + 2s
buffer + 0-3s jitter WITHOUT asking and records the cooldown
in the ledger; FloodWait > 120s and PeerFlood/banned ask
(wait the full limit / skip) and record the cooldown — there
is never an immediate-retry choice before a FloodWait ends.
Backwards compatibility: ``join_delay`` / ``join_delay_many``
now default to None (= pacing); passing either explicitly
restores the legacy fixed gaps (3s / 5s defaults for the
other), and an explicit ``leave_delay`` is likewise a fixed
leave gap.  ``rng`` is injectable (callable returning [0,1)
or an object with ``.random()``) so tests are deterministic.
The checklist shows the pacing + today's join count, and
snapshot/result carry ``join_pacing`` + ``pacing_log``.
Edit 77 («جوین امن» toggle, per account, default ON):
``join_safe=False`` joins every exactly 5s (measured from
the previous attempt, across batches; no escalation, no
jitter, the selectable base is ignored) and never asks at
the daily cap — but FloodWait/cooldown are still honoured
exactly as above, never an immediate retry.  ``join_safe``
defaults True, so existing callers keep Edit 73/74 pacing.
Edit 95 («مشاهده کانال» view gate + stale confirm click)
----------------------------------------------------------
Ali's screenshots (asiiaa_a111_bot): joined 3/3, then clicking
«✅ عضو شدم | فعال سازی» failed with GetBotCallbackAnswerRequest
"message ID is invalid"; after a manual re-click the bot sent
«لطفا ابتدا پست های کانال زیر را مشاهده کنید سپس 5 ثانیه صبر
کنید» with URL button «مشاهده کانال» + callback «مشاهده کردم ✅»
— and the engine waited 90s for a file that never came.  Two
root causes: (1) «مشاهده کردم» was not a reaction/gate word and
«مشاهده پست/کانال» was not a view prompt (only بازدید/ری‌اکشن/
ویو were), so the message fell through to the sole-callback
confirm branch, which clicked «مشاهده کردم» immediately WITHOUT
viewing the channel or waiting the demanded 5s, and armed no
re-click schedule; (2) the stale-click retry EXCLUDED the failed
message id from the history refetch, but the bot edits that same
message in place — the fresh copy has the SAME id, so the retry
clicked the same stale object again until Ali was asked.
Fix: «مشاهده کردم»-style labels are gate buttons, مشاهده پست/
کانال is a view prompt everywhere (gate burst, collect, deadline
history sweep), the engine views the «مشاهده کانال» target's
posts (transport.view_channel: recent posts + view increment +
read-ack; joined channels when no button), waits max(view_wait,
the seconds the bot demanded) — 6s in production — then clicks
«مشاهده کردم» with the 15/25/40/60s re-click schedule (re-viewing
before each re-click).  Every callback click now refetches the
freshest copy of the SAME message id from history before
clicking, and a stale/invalid error retries same-id-fresh first,
then another message with the same label, before asking Ali.
Priority re-check: a new bot message carrying a followable
nested uploader link is followed (text or media, caption or
URL button); with no such new link the message itself is the
delivery and is saved (text or media) — including a final
text whose only bot link points back to an already-visited
bot (that link is not new, so it must not hijack the save).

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
    #   problems, steps, join_pacing, pacing_log}.
    # Edit 73 wiring (optional but recommended): pass
    #   join_ledger_load=<fn returning the saved dict/None>,
    #   join_ledger_save=<fn(dict)> (sync or async, per self
    #   account) so the 20/day rolling cap + FloodWait
    #   cooldown survive restarts; without them pacing still
    #   applies within the run.  Do NOT pass join_delay /
    #   leave_delay in production — None means safe pacing.
    # Edit 56 wiring: when invoked by replying to a message,
    #   pass that message: engine.run(link, source_msg=target)
    #   so an episode box on it opens the picker instead of
    #   starting its first quality link.  Choice ids never
    #   contain ":" (helper splits callback data on ":").
"""

import asyncio
import math
import random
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
    "is_gate_button",
    "find_confirm_button",
    "find_reaction_button",
    "find_gate_button",
    "is_view_prompt",
    "find_view_channel_targets",
    "parse_view_wait_seconds",
    "is_delivery_button",
    "is_direct_download_button",
    "rank_delivery_candidates",
    "find_delivery_candidate",
    "classify_limit_error",
    "select_old_channels",
    "parse_timer_seconds",
    "progress_bar",
    "message_text",
    "message_buttons",
    "channel_display",
    "parse_episode_box",
    "find_episode_box",
    "parse_uploader_links",
    "parse_download_box",
    "find_download_box",
    "is_download_box",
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


class _EpisodeBox(Exception):
    """A download box arrived mid-flow (Edit 56 episode box;
    Edit 57: any uploader-link box — episodes×qualities,
    qualities only, or labeled download links).  run() catches
    it, opens the picker and queues the picks."""

    def __init__(self, msg, episodes, box=None):
        super().__init__("episode box")
        self.msg = msg
        self.episodes = episodes
        self.box = box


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
    """RAW message text — the text entity offsets index into.

    Edit 58 root cause: Telethon's ``Message.text`` is the
    MARKDOWN-formatted rendering («[480p](https://t.me/...)»)
    whenever a client with a parse mode patched the message,
    while entity offset/length index the raw text.  Slicing
    the markdown at raw offsets garbled every quality label
    («0169» buttons), dropped most episodes, and made the
    TeenMovix labeled links unrecognizable so the VPN ad link
    got followed.  ``raw_text`` / ``message`` / ``caption``
    are the raw text; ``text`` is only a fallback for Bot-API
    dicts and test doubles where it IS the raw text."""
    for name in ("raw_text", "message", "caption", "text"):
        if isinstance(msg, dict):
            value = msg.get(name)
        else:
            value = getattr(msg, name, None)
        if isinstance(value, str) and value:
            return value
    return ""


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


def _is_ad_anchor(label):
    """True when a text-link/button anchor is an ad, guide or
    signature link («خرید VPN پرسرعت با قیمت عالی (کلیک کنید)»,
    «کانال راهنما», @TeenMovix) — Edit 58: such links are
    NEVER followed, in any path incl. recovery."""
    text = " ".join(str(label or "").split()).lower()
    if not text:
        return False
    return any(word in text for word in _NEVER_UPLOADER_WORDS)


def extract_bot_links(msg):
    """[(bot, start_param, url)] for bot links in a message.

    Edit 58: a bot link whose only anchor(s) are ad/guide/
    signature text-links or buttons is excluded — the
    TeenMovix VPN ad must never be followed just because the
    post also contains «دانلود» context.  Bare URLs typed in
    the raw text (no anchor) still count."""
    ad_urls = set()
    ok_urls = set()
    for _start, _stop, label, url in _entity_links(msg):
        if _is_ad_anchor(label):
            ad_urls.add(url)
        else:
            ok_urls.add(url)
    for text, url, _data in message_buttons(msg):
        if not url:
            continue
        if _is_ad_anchor(text):
            ad_urls.add(url)
        else:
            ok_urls.add(url)
    out = []
    for url in message_links(msg):
        if url in ad_urls and url not in ok_urls:
            continue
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
        # Edit 57 — a download box's @mentions / guide-channel
        # links (TeenMovix @TeenMovix, «کانال راهنما») are NOT
        # forced-join demands; its uploader links go to the
        # picker, never to the join step.
        if is_download_box(msg):
            continue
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


def _invite_hash(channel):
    """Invite hash for '+hash' / 'joinchat/hash' / t.me links,
    else '' (public username or numeric id)."""
    text = str(channel or "").strip()
    match = _INVITE_RE.search(text)
    if match:
        return match.group(1).lstrip("+")
    if text.startswith("+") and len(text) > 1:
        return text[1:]
    if "joinchat/" in text:
        return text.rsplit("joinchat/", 1)[-1].strip("/+")
    return ""


def channel_display(channel, title=""):
    """How a channel is shown to Ali (Edit 56): title if known;
    public username -> @name; private invite -> the link as-is
    (https://t.me/+hash), NEVER @+hash; numeric id -> the id."""
    title = str(title or "").strip()
    if title:
        return title
    text = str(channel or "").strip()
    hash_ = _invite_hash(text)
    if hash_:
        return "https://t.me/+" + hash_
    name = text.lstrip("@")
    name = re.sub(r"^(?:https?://)?(?:t\.me|telegram\.me)/", "",
                  name, flags=re.IGNORECASE)
    if not name:
        return "چنل"
    if name.lstrip("-").isdigit():
        return "چنل " + name
    return "@" + name


# ---------------------------------------------------------------------------
# Edit 56: multi-episode download boxes
# ---------------------------------------------------------------------------
# AniPlus:  «لینک های دانلود 📩 :» then lines
#   «قسمت 04 : 480p | 720p | 1080p | 720p x265 | 1080p x265»
# ANIMWORLDDL: «Download Box / Season One» then
#   «Episode 01: 480 | 720 | 1080»
# Each quality is a text-link entity to a bot deep link.

_EPISODE_MARKER_RE = re.compile(
    r"(قسمت|episode|ep\.?)\s*[:：]?\s*0*(\d{1,4})\b",
    re.IGNORECASE)
_QUALITY_LABEL_RE = re.compile(
    r"^\s*(\d{3,4})\s*p?\s*(x\s?265|h\s?265|hevc)?\s*$",
    re.IGNORECASE)


def _utf16_index_map(text):
    """Telegram entity offsets are UTF-16 code units; map each
    UTF-16 offset to a Python str index (emoji before the box
    would otherwise shift every link by one)."""
    mapping = {}
    units = 0
    for index, char in enumerate(text):
        mapping[units] = index
        units += 2 if ord(char) > 0xFFFF else 1
    mapping[units] = len(text)
    return mapping


def _entity_links(msg):
    """[(start, end, label, url)] from text-link entities
    (Telethon MessageEntityTextUrl / Bot-API text_link dicts),
    offsets converted to Python indices."""
    text = message_text(msg)
    if not text:
        return []
    mapping = _utf16_index_map(text)
    links = []
    entities = _attr(msg, "entities", "caption_entities") or []
    for entity in entities:
        url = _attr(entity, "url")
        if not url:
            continue
        # Not _attr: offset 0 is falsy but valid.
        if isinstance(entity, dict):
            offset = entity.get("offset")
            length = entity.get("length")
        else:
            offset = getattr(entity, "offset", None)
            length = getattr(entity, "length", None)
        if offset is None or length is None:
            continue
        start = mapping.get(int(offset))
        end = mapping.get(int(offset) + int(length))
        if start is None or end is None or end <= start:
            continue
        links.append((start, end, text[start:end], str(url)))
    return links


def _quality_key(label):
    match = _QUALITY_LABEL_RE.match(_norm_digits(label or ""))
    if not match:
        return None
    codec = re.sub(r"\s+", "", (match.group(2) or "").lower())
    if codec in ("h265", "hevc"):
        codec = "x265"
    return (match.group(1), codec)


def parse_episode_box(msg):
    """Episodes in a download-box message:
    [{episode, label, qualities: [{label, key, url, bot,
    param}]}] in message order, [] when it is not a box.
    Persian قسمت + English Episode/Ep, qualities 480/720/1080
    with optional p / x265 variants, from text-link entities.
    A quality link belongs to the nearest episode marker
    before it (handles wrapped lines); non-quality links
    (Season One, Anilist, ...) are ignored."""
    text = message_text(msg)
    if not text:
        return []
    links = _entity_links(msg)
    if not links:
        return []
    normalized = _norm_digits(text)
    markers = [(m.start(), m.group(1), int(m.group(2)))
               for m in _EPISODE_MARKER_RE.finditer(normalized)]
    if not markers:
        return []
    episodes = []
    by_number = {}
    for index, (pos, word, number) in enumerate(markers):
        end = markers[index + 1][0] \
            if index + 1 < len(markers) else len(text)
        qualities = []
        seen = set()
        for start, _stop, label, url in links:
            if not (pos <= start < end):
                continue
            key = _quality_key(label)
            if key is None or key in seen:
                continue
            seen.add(key)
            bot, param = parse_bot_link(url)
            qualities.append({
                "label": " ".join(str(label).split()),
                "key": key, "url": url,
                "bot": bot, "param": param})
        if not qualities:
            continue
        if number in by_number:
            existing = by_number[number]
            have = {q["key"] for q in existing["qualities"]}
            existing["qualities"].extend(
                q for q in qualities if q["key"] not in have)
            continue
        persian = word == "قسمت"
        episode = {
            "episode": number,
            "label": ("%s %02d" % (word if persian else "Episode",
                                   number)),
            "qualities": qualities}
        by_number[number] = episode
        episodes.append(episode)
    return episodes


def find_episode_box(msgs, min_episodes=3):
    """(msg, episodes) of the first >=min_episodes box in msgs,
    else (None, []).  Edit 57: this is the legacy Edit 56
    detector; the engine now uses find_download_box (uploader
    links), which also catches <3-episode quality boxes and
    labeled-link posts."""
    for msg in msgs or []:
        episodes = parse_episode_box(msg)
        if len(episodes) >= min_episodes:
            return msg, episodes
    return None, []


# ---------------------------------------------------------------------------
# Edit 57: uploader-link detection (quality + labeled text-links)
# ---------------------------------------------------------------------------
# Ali's screenshots:
# * TeenMovix film post: «دانلود ⬅️ دانلود تریلر» and
#   «دانلود ⬅️ دانلود زیرنویس چسبیده» text-links (uploader bots),
#   plus «خرید VPN ... (کلیک کنید)», «کانال راهنما» and the
#   @TeenMovix signature — promo/guide/channel links that must
#   NEVER be presented as a download («دانلود کنم؟»).
# * AniPlus: قسمت 04..25 × 480p|720p|1080p|720p x265|1080p x265.
# * Download Box: Episode 01..10 × 480|720|1080, plus Season
#   One / Anilist / MyAnimeList links (not uploader links).
# Rule (Ali): quality text-links are UPLOADER links; more than
# two of them in one message = an uploader box (picker, not a
# gate).  Two labeled download links = show both with their own
# text + fetch-both.  One uploader link keeps the normal flow.

_DOWNLOAD_LABEL_WORDS = (
    "دانلود", "دریافت فایل", "دریافت", "download", "get file",
    "تریلر", "زیرنویس", "trailer", "subtitle",
)
# Promo / guide / channel / external-info labels are never
# uploader links, even when they sit next to real ones.
_NEVER_UPLOADER_WORDS = (
    "vpn", "فیلترشکن", "خرید", "قیمت", "کلیک کنید", "فروش",
    "تبلیغ", "اشتراک ویژه", "اشتراک",
    "کانال راهنما", "راهنما", "عضویت", "عضو شو", "جوین",
    "join channel", "anilist", "myanimelist", "imdb",
    "اطلاعات بیشتر",
)


def _is_uploader_label(label):
    """True when a text-link label marks an uploader link:
    a quality label (480p / 720 / 1080p x265) or a download
    label (دانلود تریلر / دانلود زیرنویس چسبیده / Download).
    Promo/guide/external labels never qualify."""
    text = " ".join(str(label or "").split())
    if not text:
        return False
    low = text.lower()
    if any(word in low for word in _NEVER_UPLOADER_WORDS):
        return False
    if _quality_key(text) is not None:
        return True
    return any(word in low for word in _DOWNLOAD_LABEL_WORDS)


def parse_uploader_links(msg):
    """Uploader text-links in a message, in message order:
    [{label, url, bot, param, quality_key, episode}].
    quality_key is (res, codec) for quality labels else None;
    episode is the nearest قسمت/Episode marker before the link
    (None when the post has no episode markers).  Promo, guide
    and channel links are excluded (see _is_uploader_label)."""
    text = message_text(msg)
    if not text:
        return []
    normalized = _norm_digits(text)
    markers = [(m.start(), int(m.group(2)))
               for m in _EPISODE_MARKER_RE.finditer(normalized)]
    links = []
    seen = set()
    for start, _stop, label, url in _entity_links(msg):
        label = " ".join(str(label).split())
        if not _is_uploader_label(label):
            continue
        if url in seen:
            continue
        seen.add(url)
        episode = None
        for pos, number in markers:
            if pos <= start:
                episode = number
            else:
                break
        bot, param = parse_bot_link(url)
        links.append({
            "label": label, "url": url, "bot": bot,
            "param": param, "quality_key": _quality_key(label),
            "episode": episode})
    return links


def parse_download_box(msg):
    """The unified Edit 57 download box in a message, or None.

    Returns {kind, episodes, qualities, labeled, links}:
    * kind 'episodes' — قسمت/Episode × quality grid (AniPlus,
      Download Box); qualities = distinct quality options in
      first-seen order [{label, key, episodes:[numbers]}].
    * kind 'qualities' — quality links without episode
      markers (one film, several qualities).
    * kind 'labeled' — labeled download links only (TeenMovix
      دانلود تریلر / دانلود زیرنویس چسبیده).
    labeled holds the non-quality uploader links (extras next
    to a quality grid, or the whole box when kind='labeled').
    A box needs >=2 uploader links (>2 quality links is the
    classic box; exactly 2 labeled links is the TeenMovix
    case); a single uploader link is NOT a box — it keeps the
    normal single-link flow."""
    links = parse_uploader_links(msg)
    if len(links) < 2:
        return None
    episodes = parse_episode_box(msg)
    quality_links = [l for l in links if l["quality_key"]]
    labeled = [l for l in links if not l["quality_key"]]
    qualities = []
    by_key = {}
    for link in quality_links:
        key = link["quality_key"]
        entry = by_key.get(key)
        if entry is None:
            entry = {"label": link["label"], "key": key,
                     "episodes": [], "link": link}
            by_key[key] = entry
            qualities.append(entry)
        if link["episode"] is not None \
                and link["episode"] not in entry["episodes"]:
            entry["episodes"].append(link["episode"])
    if episodes and quality_links:
        kind = "episodes"
    elif quality_links:
        kind = "qualities"
    else:
        kind = "labeled"
    return {"kind": kind, "episodes": episodes,
            "qualities": qualities, "labeled": labeled,
            "links": links}


def find_download_box(msgs):
    """(msg, box) of the first download box in msgs, else
    (None, None).  Edit 57 replacement for find_episode_box
    in the engine: quality boxes with <3 episodes and
    labeled-link posts are boxes too."""
    for msg in msgs or []:
        box = parse_download_box(msg)
        if box is not None:
            return msg, box
    return None, None


def is_download_box(msg):
    return parse_download_box(msg) is not None


def _btn_norm(text):
    return " ".join(str(text or "").replace("‌", " ").split()).lower()


_CONFIRM_WORDS = (
    "تایید عضویت", "تأیید عضویت", "تایید", "تأیید", "عضوم شدم",
    "عضو شدم", "جوین شدم", "بررسی عضویت", "چک عضویت", "بررسی",
    "دانلود", "دریافت فایل", "دریافت رسانه", "دریافت مدیا",
    "دریافت", "گرفتن فایل", "گرفتن رسانه", "joined", "i joined",
    "check membership", "verify", "download", "get file",
    "get media", "receive file",
)
# Edit 69: after «از پست‌ها بازدید کن و ری اکشن بزن» the confirm
# button is often «دریافت فایل» (or دریافت رسانه / دریافت /
# گرفتن فایل), NOT «ری اکشن زدم».  Those delivery labels ARE
# the reaction/view confirm in that flow, so they belong in
# _REACTION_WORDS too — otherwise find_reaction_button missed
# them and the view step asked «دکمه انجام شد پیدا نشد»
# instead of clicking.  find_confirm_button / strong-confirm
# below treat gate-delivery labels as confirmable, not as a
# pure reaction label to exclude.
_DELIVERY_GATE_WORDS = (
    "دریافت فایل", "دریافت رسانه", "دریافت مدیا", "دریافت",
    "گرفتن فایل", "گرفتن رسانه", "دانلود فایل",
    "get file", "get media", "download file", "receive file",
)
_REACTION_WORDS = (
    "ری اکشن زدم", "ری‌اکشن زدم", "بازدید کردم", "ویو زدم",
    # Edit 95: «مشاهده کردم ✅» (asiiaa_a111_bot) is the same
    # view-gate confirm as «بازدید کردم» — it was missing, so
    # the gate was clicked instantly with no viewing/wait.
    "مشاهده کردم", "مشاهده نمودم", "مشاهده شد", "پست ها را دیدم",
    "پست‌ها را دیدم", "پست ها رو دیدم", "پست‌ها رو دیدم",
    "انجام شد", "انجام دادم", "دیدم", "done", "viewed", "reacted",
    "i viewed", "viewed posts",
) + _DELIVERY_GATE_WORDS
_NEVER_CONFIRM = ("لغو", "بازگشت", "cancel", "back", "بستن")


def is_confirm_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _CONFIRM_WORDS)


def is_reaction_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _REACTION_WORDS)


# Edit 64 (Ali correction): the wait belongs to the
# view/reaction/delivery gate button («ری اکشن زدم» /
# «بازدید کردم» / «دریافت فایل»), NOT to «تایید عضویت» —
# membership confirm is clicked promptly again.  Edit 65/69
# timing: first gate click at 6s, re-clicks at 15s, 25s, 40s
# and 60s (offsets from the gate button appearing) until the
# delivery arrives.
_GATE_WORDS = _REACTION_WORDS
_GATE_PROMO_WORDS = (
    "اشتراک ویژه", "خرید", "تبلیغ", "فروش", "vpn", "فیلترشکن",
)


def is_gate_button(text):
    t = _btn_norm(text)
    if not t:
        return False
    if any(word in t for word in _GATE_PROMO_WORDS):
        return False
    # «تایید عضویت | دانلود» is a membership confirm first.
    if any(word in t for word in (
            "تایید عضویت", "تأیید عضویت", "عضو شدم", "عضوم شدم",
            "جوین شدم", "بررسی عضویت", "چک عضویت",
            "check membership", "i joined")):
        return False
    return any(word in t for word in _GATE_WORDS)


def _is_pure_reaction_button(text):
    """«ری اکشن زدم»-style only — a gate-delivery label
    («دریافت فایل») is reaction-flow confirm AND a delivery
    confirm, so confirm finders must not exclude it."""
    return is_reaction_button(text) and not any(
        word in _btn_norm(text) for word in _DELIVERY_GATE_WORDS)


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
    # Edit 69: a strong membership confirm («تایید عضویت»)
    # wins over a delivery confirm («دریافت فایل») on the
    # same message, whatever the button order; the delivery
    # label is the confirm only when no strong one exists
    # (the reaction/view flow).
    for msg, text in callback_buttons:
        if is_strong_confirm_button(text):
            return msg, text
    for msg, text in callback_buttons:
        if is_confirm_button(text) \
                and not _is_pure_reaction_button(text):
            return msg, text
    usable = [(msg, text) for msg, text in callback_buttons
              if not _is_pure_reaction_button(text)
              and not any(word in _btn_norm(text)
                          for word in _NEVER_CONFIRM)]
    if len(usable) == 1:
        return usable[0]
    return None, None


def find_reaction_button(msg):
    """Button text of the reaction/view confirm button:
    «ری اکشن زدم»/«بازدید کردم»/«انجام دادم» AND the
    delivery-labelled confirm («دریافت فایل»/«دریافت رسانه»/
    «دریافت»/«گرفتن فایل» — Edit 69).  A pure reaction label
    wins over a delivery label when both sit on one message."""
    delivery = None
    for text, url, _data in message_buttons(msg):
        if url or not is_gate_button(text):
            continue
        if _is_pure_reaction_button(text):
            return text
        if delivery is None:
            delivery = text
    return delivery


# Edit 69 name for the same finder (gate = reaction/view/
# delivery confirm button).
find_gate_button = find_reaction_button


# Edit 95 — «مشاهده کانال» view gate (asiiaa_a111_bot):
# «لطفا ابتدا پست های کانال زیر را مشاهده کنید سپس 5 ثانیه
# صبر کنید» + URL «مشاهده کانال» ↗ + callback «مشاهده کردم ✅».
_VIEW_WORDS = ("مشاهده", "بازدید", "ویو", "view")
_VIEW_TARGET_WORDS = ("مشاهده", "بازدید", "کانال", "چنل",
                      "channel", "view")


def parse_view_wait_seconds(text):
    """Seconds a view prompt demands («سپس 5 ثانیه صبر کنید»
    -> 5, Persian digits too), else 0.  The largest N before
    «ثانیه» wins; capped at 120 so a stray number in a caption
    cannot stall the run."""
    found = [int(n) for n in re.findall(
        r"(\d+)\s*ثانیه", _norm_digits(text or ""))]
    return min(120, max(found)) if found else 0


def find_view_channel_targets(msg):
    """[(button_text, url)] of «مشاهده کانال»-style URL buttons
    on a view prompt: view/channel-labelled URL buttons, plus
    any t.me channel/invite URL button when the text itself is
    a view prompt.  Bot links are never view targets."""
    text = _btn_norm(message_text(msg))
    prompt = any(w in text for w in _VIEW_WORDS)
    targets = []
    seen = set()
    for label, url, _data in message_buttons(msg):
        if not url or url in seen:
            continue
        bot, _param = parse_bot_link(url)
        if bot:
            continue
        labelled = any(w in _btn_norm(label)
                       for w in _VIEW_TARGET_WORDS)
        channelish = bool(_INVITE_RE.search(url)
                          or _CHANNEL_LINK_RE.search(url))
        if labelled or (prompt and channelish):
            seen.add(url)
            targets.append((label, url))
    return targets


def is_view_prompt(msg):
    """True for a view/react gate message: «مشاهده پست های
    کانال…» / «از پست‌ها بازدید کن» text, a «مشاهده کانال» URL
    button, or a view-confirm callback («مشاهده کردم» /
    «بازدید کردم» / «ری اکشن زدم») — Edit 95."""
    if msg is None:
        return False
    text = message_text(msg)
    if any(w in text for w in ("مشاهده", "بازدید", "ری اکشن",
                                "ری‌اکشن", "ویو")):
        return True
    if find_view_channel_targets(msg):
        return True
    button = find_reaction_button(msg)
    return bool(button) and _is_pure_reaction_button(button)


# ---------------------------------------------------------------------------
# Edit 55: delivery-candidate ranking + limit classification
# ---------------------------------------------------------------------------

_DELIVERY_WORDS = (
    "دریافت", "گرفتن فایل", "گرفتن رسانه", "بگیرش",
    "فایل رو بگیر", "get file", "get the file", "get media",
    "download file", "receive",
)
_DIRECT_WORDS = (
    "لینک مستقیم", "دانلود مستقیم", "direct link",
    "direct download",
)
_STRONG_CONFIRM_WORDS = (
    "تایید عضویت", "تأیید عضویت", "تایید", "تأیید", "عضوم شدم",
    "عضو شدم", "جوین شدم", "بررسی عضویت", "چک عضویت", "بررسی",
    "joined", "i joined", "check membership", "verify",
)
# Promo/ad buttons and channel-join buttons are never delivery.
# Edit 59: «عضویت 🔗» (TeenMovix_bot) is a JOIN target, never a
# nested delivery bot — it pointed at a referral VPN bot and
# the engine wandered into it instead of clicking
# «بررسی عضویت».  Bare «عضویت»/«عضو شوید» must be here, not
# only «عضویت در».
_NEVER_DELIVERY = (
    "تبلیغ", "اشتراک ویژه", "خرید", "قیمت", "کلیک کنید", "فروش",
    "vpn", "فیلترشکن", "عضویت در", "عضویت", "عضو شوید",
    "عضو شو", "جوین شو", "join channel", "لغو", "بازگشت",
    "cancel", "back",
)

_JOIN_BUTTON_WORDS = (
    "عضویت", "عضو شوید", "عضو شو", "جوین", "join",
)


def is_join_button(text):
    """True for a JOIN-target button («عضویت 🔗», «عضو شوید»,
    «جوین») — Edit 59.  Confirm buttons («بررسی عضویت»,
    «تایید عضویت», «جوین شدم») are NOT join targets."""
    t = _btn_norm(text)
    if not t or is_strong_confirm_button(text) \
            or is_confirm_button(text):
        return False
    return any(word in t for word in _JOIN_BUTTON_WORDS)


def find_join_bot_targets(msgs):
    """[(bot, param, url, button_text)] for join-labeled URL
    buttons pointing at a BOT (Edit 59).  A join target that
    is a channel/invite is joined as a channel (see
    extract_channels); a join target that is a bot with a
    ref_ param is a referral/ad — never started silently,
    only after Ali chooses it in the recovery ask."""
    targets = []
    seen = set()
    for msg in msgs or []:
        for text, url, _data in message_buttons(msg):
            if not url or not is_join_button(text):
                continue
            bot, param = parse_bot_link(url)
            if bot and (bot.lower(), param) not in seen:
                seen.add((bot.lower(), param))
                targets.append((bot, param, url, text))
    return targets
_TEXT_LINK_CONTEXT = (
    "دریافت", "دانلود", "ادامه", "فایل", "لینک بعدی", "اینجا بزن",
    "start", "download", "get file", "continue",
)


def is_delivery_button(text):
    t = _btn_norm(text)
    if any(word in t for word in _DIRECT_WORDS):
        return False
    return any(word in t for word in _DELIVERY_WORDS)


def is_direct_download_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _DIRECT_WORDS)


def is_strong_confirm_button(text):
    t = _btn_norm(text)
    return any(word in t for word in _STRONG_CONFIRM_WORDS) \
        and not _is_pure_reaction_button(text)


def find_strong_confirm_button(msgs):
    for msg in msgs or []:
        for text, url, _data in message_buttons(msg):
            if not url and text.strip() \
                    and is_strong_confirm_button(text):
                return msg, text
    return None, None


def rank_delivery_candidates(msgs, current_bot="",
                             current_param=""):
    """Ranked ways forward from ``msgs`` (Edit 55).  Never pick
    the wrong link: rank 0 delivery URL bot-link («دریافت انیمه»
    ↗ t.me/<bot>?start=...), 1 delivery callback («دریافت
    فایل»), 2 other bot-link (URL button or contextual text
    link), 3 direct-download («دانلود با لینک مستقیم» — last
    resort, AniPlus proved it may deliver nothing).  Promo /
    channel-join buttons and the current bot+param are excluded.
    Returns [{rank, kind, bot, param, url, msg, button_text}]
    sorted by (rank, first-seen order); kind is 'nested' |
    'callback'."""
    candidates = []
    seen = set()
    order = [0]

    def add(rank, kind, bot, param, url, msg, button_text):
        key = (kind, (bot or "").lower(), param or "",
               _btn_norm(button_text), _msg_id(msg))
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "rank": rank, "kind": kind, "bot": bot or "",
            "param": param or "", "url": url or "", "msg": msg,
            "button_text": button_text or "",
            "_order": order[0]})
        order[0] += 1

    current = (str(current_bot or "").lower(),
               str(current_param or ""))
    for msg in msgs or []:
        # Edit 57 — a download box is a picker, never a delivery
        # candidate: its first quality/labeled link must not be
        # followed blindly, and its channel/guide links must
        # never be presented as «دانلود کنم؟».
        if is_download_box(msg):
            continue
        for text, url, _data in message_buttons(msg):
            label = _btn_norm(text)
            if not label or any(w in label
                                for w in _NEVER_DELIVERY):
                continue
            if url:
                bot, param = parse_bot_link(url)
                if not bot or (bot.lower(), param) == current:
                    continue
                rank = 0 if is_delivery_button(text) else 2
                add(rank, "nested", bot, param, url, msg, text)
            elif is_direct_download_button(text):
                add(3, "callback", "", "", "", msg, text)
            elif is_delivery_button(text) \
                    and not is_strong_confirm_button(text):
                add(1, "callback", "", "", "", msg, text)
        # Nested bot link in text/entities: only with delivery /
        # continue context, so a promo mention is not followed.
        text = message_text(msg)
        low = _btn_norm(text)
        if any(w in low for w in _TEXT_LINK_CONTEXT) \
                and "تبلیغ" not in low:
            for bot, param, url in extract_bot_links(msg):
                if (bot.lower(), param) == current:
                    continue
                # Button URLs were already ranked above.
                if any(c["bot"].lower() == bot.lower()
                       and c["param"] == param
                       and c["msg"] is msg for c in candidates):
                    continue
                add(2, "nested", bot, param, url, msg, "")
    candidates.sort(key=lambda c: (c["rank"], c["_order"]))
    for cand in candidates:
        cand.pop("_order", None)
    return candidates


def find_delivery_candidate(msgs, current_bot="",
                            current_param=""):
    ranked = rank_delivery_candidates(msgs, current_bot,
                                      current_param)
    return ranked[0] if ranked else None


def classify_limit_error(exc):
    """Telegram limit kind for an exception, or None.
    'channels_too_much' (500 cap) | 'flood' | 'peer_flood' |
    'banned' | 'private' | 'invite_expired' |
    'already_participant'."""
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    blob = name + " " + text
    if "already" in blob and ("participant" in blob
                              or "member" in blob):
        return "already_participant"
    if "channelstoomuch" in name.replace("_", "") \
            or "toomanychannels" in name.replace("_", "") \
            or "channels too much" in text \
            or "too many channels" in text \
            or "500" in text and "channel" in text:
        return "channels_too_much"
    if _flood_seconds(exc):
        return "flood"
    if "peerflood" in name.replace("_", "") \
            or "peer flood" in text:
        return "peer_flood"
    if "banned" in blob or "restricted" in blob:
        return "banned"
    if "invite" in blob and ("expired" in blob
                             or "invalid" in blob):
        return "invite_expired"
    if "private" in blob or "channelinvalid" in name:
        return "private"
    return None


def select_old_channels(joined_channels, need, protected=()):
    """Exactly ``need`` oldest/unused channels to leave for the
    500 cap.  Unused = oldest last-message first; never a
    protected / pinned / admin / creator channel, never one in
    ``protected`` (just-joined / demanded this run).  Entries:
    dicts {channel|username|id, title, last_message_ts|date,
    protected, pinned, is_admin, is_creator} or bare strings.
    Missing last-message time sorts LAST (unknown != unused)."""
    protected_keys = {str(p).lower().lstrip("@")
                      for p in protected or ()}
    usable = []
    for index, entry in enumerate(joined_channels or []):
        if isinstance(entry, dict):
            channel = entry.get("channel") \
                or entry.get("username") or entry.get("id")
            if channel is None or channel == "":
                continue
            if entry.get("protected") or entry.get("pinned") \
                    or entry.get("is_admin") \
                    or entry.get("is_creator") \
                    or entry.get("admin") or entry.get("creator") \
                    or entry.get("owner"):
                continue
            ts = entry.get("last_message_ts")
            if ts is None:
                ts = entry.get("last_message_date")
            if ts is None:
                ts = entry.get("date")
            if ts is not None and not isinstance(ts, (int, float)):
                try:
                    ts = float(ts.timestamp())
                except Exception:
                    ts = None
            title = entry.get("title") or entry.get("name") or ""
            extra = {"id": entry.get("id"),
                     "username": entry.get("username"),
                     "entity": entry.get("entity")}
        else:
            channel, ts, title = entry, None, ""
            extra = {"id": None, "username": None, "entity": None}
        if str(channel).lower().lstrip("@") in protected_keys:
            continue
        usable.append({
            "channel": channel, "title": str(title or ""),
            "last_message_ts": float(ts) if ts else None,
            "_index": index, **extra})
    usable.sort(key=lambda e: (
        e["last_message_ts"] is None,
        e["last_message_ts"] or 0.0, e["_index"]))
    picked = usable[:max(0, int(need))]
    for entry in picked:
        entry.pop("_index", None)
    return picked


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
                 burst_quiet=3.0, join_delay=None, leave_delay=None,
                 view_wait=6.0, file_timeout=90.0, media_quiet=5.0,
                 choice_timeout=300.0, poll_interval=0.25,
                 max_problems=20, history_limit=15,
                 max_depth=3, join_delay_many=None,
                 gate_wait=6.0, gate_retry=15.0,
                 rng=None, join_daily_cap=20,
                 join_ledger_load=None, join_ledger_save=None,
                 join_safe=False,
                 join_gap_base=5.0, join_gap_step=7.0,
                 join_gap_max=60.0, join_jitter=5.0,
                 leave_gap_base=12.0, leave_gap_step=5.0,
                 leave_gap_max=45.0, leave_jitter=5.0,
                 flood_auto_wait_max=120.0, flood_buffer=2.0,
                 flood_jitter=3.0, peer_flood_cooldown=3600.0):
        self.transport = transport
        self.on_update = on_update
        self.run_id = str(run_id or "1")
        self.clock = clock or RealClock()
        self.response_timeout = float(response_timeout)
        self.burst_window = float(burst_window)
        self.burst_quiet = float(burst_quiet)
        # Edit 73: None = anti-limit pacing (production
        # default).  An explicit join_delay and/or
        # join_delay_many restores the legacy fixed gaps
        # exactly (tests pass join_delay=3); an explicit
        # leave_delay is a fixed leave gap.  The raw values
        # stay readable as passed (None in pacing mode).
        self.join_delay = None if join_delay is None \
            else float(join_delay)
        self.leave_delay = None if leave_delay is None \
            else float(leave_delay)
        self.join_delay_many = None if join_delay_many is None \
            else float(join_delay_many)
        # Edit 77 — «جوین امن» (default ON).  OFF wins over
        # every other gap setting: exactly 5s between join
        # attempts, no escalation/jitter, no daily-cap ask.
        self.join_safe = bool(join_safe)
        self._join_pacing = self.join_safe \
            and join_delay is None and join_delay_many is None
        self._join_fixed_gap = 5.0 if not self.join_safe \
            else 3.0 if join_delay is None \
            else float(join_delay)
        self._join_fixed_gap_many = 5.0 \
            if not self.join_safe or join_delay_many is None \
            else float(join_delay_many)
        self._leave_pacing = leave_delay is None
        self._rng = rng if rng is not None else random.random
        # Rolling-24h successful-join cap; None/0 disables.
        self.join_daily_cap = None if not join_daily_cap \
            or int(join_daily_cap) <= 0 else int(join_daily_cap)
        self.join_ledger_load = join_ledger_load
        self.join_ledger_save = join_ledger_save
        self.join_gap_base = max(0.0, float(join_gap_base))
        self.join_gap_step = max(0.0, float(join_gap_step))
        self.join_gap_max = max(0.0, float(join_gap_max))
        self.join_jitter = max(0.0, float(join_jitter))
        self.leave_gap_base = max(0.0, float(leave_gap_base))
        self.leave_gap_step = max(0.0, float(leave_gap_step))
        self.leave_gap_max = max(0.0, float(leave_gap_max))
        self.leave_jitter = max(0.0, float(leave_jitter))
        self.flood_auto_wait_max = max(0.0, float(flood_auto_wait_max))
        self.flood_buffer = max(0.0, float(flood_buffer))
        self.flood_jitter = max(0.0, float(flood_jitter))
        self.peer_flood_cooldown = max(0.0, float(peer_flood_cooldown))
        # Ledger (see module docstring): successful-join
        # timestamps in the rolling window, FloodWait/PeerFlood
        # cooldown deadline, last join-attempt time (pacing is
        # measured from it, across batches and, with hooks,
        # across runs).
        self._ledger = {"joins": [], "cooldown_until": None,
                        "cooldown_reason": "",
                        "last_attempt_ts": None}
        self._ledger_loaded = False
        self._join_cap_override = False
        self._cooldown_skip_until = None
        self._leave_attempts_run = 0
        self._last_leave_ts = None
        self.pacing_log = []
        self.view_wait = float(view_wait)
        self.file_timeout = float(file_timeout)
        self.media_quiet = float(media_quiet)
        self.choice_timeout = float(choice_timeout)
        self.poll_interval = max(0.01, float(poll_interval))
        self.max_problems = int(max_problems)
        self.history_limit = int(history_limit)
        self.max_depth = int(max_depth)
        # Edit 65/69 (Ali): gate button («ری اکشن زدم»/«بازدید
        # کردم»/«دریافت فایل») first click at gate_wait (6s),
        # re-clicks at gate_retry (15s), then 25s, 40s, 60s —
        # offsets from the gate button appearing, all inside
        # the 90s file window. Membership confirm
        # («تایید عضویت») stays prompt.
        self.gate_wait = float(gate_wait)
        self.gate_retry = float(gate_retry)
        self._gate_waited_for = set()

        self.bot = ""
        self.start_param = ""
        self.phase = "idle"
        self.status = "running"     # running|success|cancelled|
        #                             stopped|failed|timeout
        self.steps = [{"label": label, "state": "pending",
                       "note": ""} for label in STEPS]
        self.joined = []            # channels joined, in order
        # [{channel, title, id, username}] all levels; the raw
        # entity lives in _joined_entities (not in snapshots).
        self.joined_info = []
        self._joined_entities = {}  # channel -> entity (Edit 56)
        self.left = []              # channels left again
        self.leave_results = []     # [{channel, display, ok}]
        self._round_saved = 0       # saved this top-level link
        self._problems_base = 0     # problems before this link
        self._handled_boxes = set()  # episode-box signatures
        self._episode_lines = []    # per-episode report lines
        self._current_episode = ""  # «قسمت 04 — 720p (۲ از ۵)»
        # Edit 100: fast subsequent episodes. Once channels are
        # joined (or an episode had none), later episodes save
        # with 0.5-1s quiet gaps instead of burst_quiet=3 +
        # media_quiet=5 (+ gate waits) per episode — Ali's
        # «قسمت‌های بعدی خیلی کند سیو میشن». A NEW unjoined
        # channel demand drops back to slow join pacing.
        self._fast100 = False
        self._episode_index100 = 0
        self._queue_len100 = 0
        self._channels_seen100 = False
        self._prompt_cols = 1       # glass buttons per row
        self.left_old = []          # old channels left for 500 cap
        self.depth = 0              # nested-bot depth (0 = first)
        self.chain = []             # [(bot, param)] followed
        self._visited = set()       # (bot.lower(), param) loop guard
        self._tried_candidates = set()
        self._kept_channels = False
        self._report = []           # extra checklist report lines
        self.channels = []          # channels demanded this round
        self.saved_count = 0
        self._saved_ids = set()
        self._seen_msgs = {}        # id -> msg (latest version)
        self.problems = []          # [{id, title, detail, choice}]
        self._problem = None
        self._prompt = None         # problem OR success question
        self._choices = []
        self._choice_value = None
        self._choice_event = None   # asyncio.Event, made in run()
        self._cancelled = False
        self._round_started_at = 0.0
        self._last_bot_text = ""
        self._confirm = (None, None)
        self._reaction = (None, None)  # Edit 62: «انجام دادم» gate
        self._reaction_clicks = 0
        self.reaction_reclick = self.gate_retry
        # Edit 69 gate-delivery state: which gate button is
        # being retried, when it first appeared (schedule
        # anchor), whether a delivery is awaited after a gate
        # click (any new bot message then counts), the message
        # ids already seen at the first gate click (history
        # sweep for a missed text delivery), and a log of
        # every gate click attempt.
        self._gate_key = None
        self._gate_started_at = None
        self._awaiting_delivery = False
        self._gate_seen_ids = set()
        self._text_delivered = False
        self.gate_click_log = []
        # Edit 95: view-gate message ids already acted on, so
        # the deadline history sweep never re-runs the same
        # «مشاهده کانال» prompt in a loop.
        self._view_handled_ids = set()

    def _gate_offsets(self):
        """Absolute click offsets from the gate button
        appearing: 6s, 15s, 25s, 40s, 60s (Edit 69), then
        every 30s.  Monotonic even with custom waits."""
        offsets = [self.gate_wait, self.gate_retry,
                   25.0, 40.0, 60.0]
        out = []
        for value in offsets:
            value = float(value)
            if out and value <= out[-1]:
                value = out[-1] + 5.0
            out.append(value)
        return out

    def _gate_gap(self):
        """Seconds from NOW until the next scheduled gate
        re-click (offsets 15/25/40/60s from gate appearance).
        Floored at 5s so a late first click never turns into
        an immediate re-click burst."""
        offsets = self._gate_offsets()
        clicks = max(1, self._reaction_clicks)
        if clicks < len(offsets):
            target_offset = offsets[clicks]
        else:
            target_offset = offsets[-1] \
                + 30.0 * (clicks - len(offsets) + 1)
        if self._gate_started_at is not None:
            gap = self._gate_started_at + target_offset \
                - self.clock.now()
        else:
            prev = offsets[min(clicks - 1, len(offsets) - 1)]
            gap = target_offset - prev
        return max(5.0, gap)

    def _log_gate_click(self, msg, text, ok, error="",
                        source=""):
        """Edit 69: every gate click attempt is logged
        (snapshot + result), never silently swallowed."""
        self.gate_click_log.append({
            "ts": self.clock.now(),
            "bot": self.bot,
            "msg_id": _msg_id(msg),
            "button": text or "",
            "attempt": self._reaction_clicks + (0 if ok else 1),
            "ok": bool(ok),
            "error": str(error or "")[:200],
            "source": source,
        })

    def _note_gate_click(self, msg, text, started_at=None):
        """Record a successful FIRST click on a gate/delivery
        button: arm the retry schedule + delivery await.
        A different gate button starts a fresh schedule."""
        key = (self.bot.lower(), _msg_id(msg), _btn_norm(text))
        if key != self._gate_key:
            self._gate_key = key
            self._reaction_clicks = 0
            self._gate_started_at = started_at \
                if started_at is not None \
                else self.clock.now() - self.gate_wait
            self._gate_seen_ids = {
                mid for (bot, mid) in self._seen_msgs
                if bot == self.bot.lower()}
            self._text_delivered = False
        self._reaction = (msg, text)
        self._reaction_clicks += 1
        self._awaiting_delivery = True
        if _msg_id(msg) and is_view_prompt(msg):
            # Clicked via candidate/confirm path: the deadline
            # sweep must not re-run this prompt as "missed".
            self._view_handled_ids.add(_msg_id(msg))
        self._log_gate_click(msg, text, True)

    # -- join pacing / ledger (Edit 73) ----------------------------------
    def _rng_value(self):
        """Injectable jitter source: callable -> [0,1) or an
        object with .random().  A broken rng must never break
        pacing — it just yields no jitter."""
        try:
            rng = self._rng
            value = rng.random() if hasattr(rng, "random") \
                else rng()
            value = float(value)
        except Exception:
            return 0.0
        if not math.isfinite(value):
            return 0.0
        return min(0.999999, max(0.0, value))

    def _jitter(self, span):
        span = max(0.0, float(span or 0.0))
        return self._rng_value() * span if span else 0.0

    def _prune_ledger(self):
        now = self.clock.now()
        cutoff = now - 86400.0
        self._ledger["joins"] = sorted(
            ts for ts in self._ledger["joins"] if ts > cutoff)
        cooldown = self._ledger.get("cooldown_until")
        if cooldown is not None and cooldown <= now:
            self._ledger["cooldown_until"] = None
            self._ledger["cooldown_reason"] = ""

    def _joins_today(self):
        """Successful joins in the rolling last 24h."""
        self._prune_ledger()
        return len(self._ledger["joins"])

    def _ledger_dict(self):
        self._prune_ledger()
        return {
            "joins": list(self._ledger["joins"]),
            "cooldown_until": self._ledger["cooldown_until"],
            "cooldown_reason": self._ledger["cooldown_reason"],
            "last_attempt_ts": self._ledger["last_attempt_ts"],
            "updated_at": self.clock.now(),
        }

    async def _ensure_ledger(self):
        """Load the persistent ledger once (constructor hook,
        else same-named transport hook; sync or async).  A
        failing/absent hook leaves the in-memory ledger — the
        run must never die because bookkeeping did."""
        if self._ledger_loaded:
            return
        self._ledger_loaded = True
        loader = self.join_ledger_load or getattr(
            self.transport, "join_ledger_load", None)
        if loader is None:
            return
        try:
            data = loader()
            if asyncio.iscoroutine(data):
                data = await data
        except Exception:
            return
        joins = []
        cooldown = None
        reason = ""
        last_attempt = None
        if isinstance(data, dict):
            raw_joins = data.get("joins") or []
            cooldown = data.get("cooldown_until")
            reason = str(data.get("cooldown_reason") or "")
            last_attempt = data.get("last_attempt_ts")
        elif isinstance(data, (list, tuple)):
            raw_joins = data
        else:
            raw_joins = []
        for entry in raw_joins or []:
            ts = entry.get("ts") if isinstance(entry, dict) \
                else entry
            try:
                joins.append(float(ts))
            except (TypeError, ValueError):
                continue
        # Merge, never lose joins already made this run.
        self._ledger["joins"] = sorted(
            set(self._ledger["joins"]) | set(joins))
        for key, value in (("cooldown_until", cooldown),
                           ("last_attempt_ts", last_attempt)):
            try:
                value = float(value) if value else None
            except (TypeError, ValueError):
                value = None
            current = self._ledger.get(key)
            if value and (not current or value > current):
                self._ledger[key] = value
                if key == "cooldown_until" and reason:
                    self._ledger["cooldown_reason"] = reason
        self._prune_ledger()

    async def _save_ledger(self):
        saver = self.join_ledger_save or getattr(
            self.transport, "join_ledger_save", None)
        if saver is None:
            return
        try:
            result = saver(self._ledger_dict())
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            pass

    def _join_pacing_info(self):
        self._prune_ledger()
        return {
            "mode": "pacing" if self._join_pacing
            else "unsafe" if not self.join_safe else "fixed",
            "safe": self.join_safe,
            "today": len(self._ledger["joins"]),
            # Edit 77: no daily cap is enforced/asked when
            # «جوین امن» is OFF.
            "cap": self.join_daily_cap if self.join_safe
            else None,
            "cooldown_until": self._ledger["cooldown_until"],
            "cooldown_reason": self._ledger["cooldown_reason"]
            if self._ledger["cooldown_until"] else "",
            "base_gap": self.join_gap_base,
            "step_gap": self.join_gap_step,
            "max_gap": self.join_gap_max,
            "fixed_gap": None if self._join_pacing
            else self._join_fixed_gap,
            "leave_mode": "pacing" if self._leave_pacing
            else "fixed",
        }

    def _pacing_note(self):
        info = self._join_pacing_info()
        cap = "/%d" % info["cap"] if info["cap"] else ""
        if info["mode"] == "pacing":
            return ("جوین امن: امروز %d%s جوین — فاصله‌ی "
                    "جوین‌ها %d تا %d ثانیه"
                    % (info["today"], cap,
                       int(info["base_gap"]),
                       int(info["max_gap"])))
        if info["mode"] == "unsafe":
            return ("جوین امن خاموشه: امروز %d جوین — هر %g "
                    "ثانیه یه جوین"
                    % (info["today"], info["fixed_gap"]))
        return ("جوین امروز: %d%s — فاصله‌ی ثابت %g ثانیه"
                % (info["today"], cap, info["fixed_gap"]))

    async def _note_join_attempt(self, success=False):
        now = self.clock.now()
        self._ledger["last_attempt_ts"] = now
        if success:
            self._ledger["joins"].append(now)
        self._prune_ledger()
        await self._save_ledger()

    def _note_leave_attempt(self):
        self._last_leave_ts = self.clock.now()
        self._leave_attempts_run += 1

    async def _record_cooldown(self, until, reason):
        current = self._ledger.get("cooldown_until")
        if not current or until > current:
            self._ledger["cooldown_until"] = float(until)
            self._ledger["cooldown_reason"] = str(reason or "")
        self.pacing_log.append({
            "ts": self.clock.now(), "kind": "cooldown",
            "reason": str(reason or ""), "until": float(until),
            "seconds": max(0.0, float(until) - self.clock.now()),
        })
        await self._save_ledger()

    async def _check_join_cap(self, channel):
        """Rolling-24h cap: at the cap, ask the owner —
        continue anyway (once per run) or stop.  Stop ends
        the run stopped/clean via _LeaveRequested, exactly
        like the «لفت دادن» recovery choice.  Edit 77: with
        «جوین امن» OFF there is no daily-cap ask at all."""
        if not self.join_safe:
            return
        await self._ensure_ledger()
        cap = self.join_daily_cap
        if not cap or self._join_cap_override:
            return
        today = self._joins_today()
        if today < cap:
            return
        self.pacing_log.append({
            "ts": self.clock.now(), "kind": "daily_cap",
            "today": today, "cap": cap, "channel": channel})
        choice = await self._ask(
            "join_daily_cap", "به سقف جوین امن امروز رسیدی",
            "توی ۲۴ ساعت گذشته %d چنل جوین شدی و سقف امن "
            "%d تاست (%s). جوین بیشتر ریسک محدودیت تلگرام "
            "رو بالا می‌بره. «متوقف کن» یعنی این اجرا تموم "
            "میشه و از چنل‌هایی که توی همین اجرا جوین شدم "
            "لفت میدم. برای %s چیکار کنم؟"
            % (today, cap, self._pacing_note(),
               channel_display(channel)),
            [("continue_anyway", "با این حال ادامه بده",
              "danger"),
             ("stop_joining", "متوقف کن", "primary")])
        if choice == "continue_anyway":
            self._join_cap_override = True
            self.pacing_log.append({
                "ts": self.clock.now(),
                "kind": "daily_cap_override",
                "today": today, "cap": cap})
            return
        raise _LeaveRequested()

    async def _limit_wait_or_skip(self, exc, kind, ask_id, title,
                                  detail, skip_label, label="",
                                  interactive=True,
                                  step_state="running",
                                  phase="joining"):
        """FloodWait/PeerFlood on a join or leave.  Returns
        True = retry (only after the FULL limit + buffer +
        jitter has elapsed), False = skip this channel.
        <= flood_auto_wait_max auto-waits without asking;
        longer limits and PeerFlood/banned ask wait/skip.
        There is deliberately NO immediate-retry choice:
        retrying before a FloodWait ends worsens limits.
        The cooldown deadline is recorded in the ledger
        either way, so a later run honours it too."""
        await self._ensure_ledger()
        flood = _flood_seconds(exc)
        if flood and kind == "flood":
            wait_total = flood + self.flood_buffer \
                + self._jitter(self.flood_jitter)
            reason = "flood_wait"
        else:
            wait_total = self.peer_flood_cooldown \
                + self.flood_buffer \
                + self._jitter(self.flood_jitter)
            reason = kind or "peer_flood"
        if not self.join_safe:
            # Edit 77: «جوین امن» OFF still honours FloodWait
            # in full — and a short limit never makes the
            # retry land sooner than the exact 5s spacing
            # from the previous join attempt either.
            last = self._ledger.get("last_attempt_ts")
            if last:
                wait_total = max(
                    wait_total,
                    last + 5.0 - self.clock.now())
        deadline = self.clock.now() + wait_total
        await self._record_cooldown(deadline, reason)
        if flood and kind == "flood" \
                and flood <= self.flood_auto_wait_max:
            if not interactive:
                return False
            self.pacing_log.append({
                "ts": self.clock.now(), "kind": "flood_auto_wait",
                "seconds": wait_total, "label": label})
            await self._step(
                2, step_state,
                "محدودیت تلگرام (%d ثانیه) — خودم صبر می‌کنم "
                "و دوباره تلاش می‌کنم%s (%s)"
                % (int(math.ceil(wait_total)),
                   (" — " + label) if label else "",
                   self._pacing_note()),
                phase=phase)
            await self._sleep(max(0.0, deadline - self.clock.now()))
            return True
        if not interactive:
            return False
        choice = await self._ask(
            ask_id, title,
            "%s\nبرای اینکه محدودیت بدتر نشه، قبل از تموم "
            "شدن %d ثانیه دوباره تلاش نمی‌کنم (%s)."
            % (detail, int(math.ceil(wait_total)),
               self._pacing_note()),
            [("wait_retry",
              "%d ثانیه صبر کن و دوباره تلاش کن"
              % int(math.ceil(wait_total)), "success"),
             ("continue_anyway", skip_label, "primary")])
        if choice == "wait_retry":
            # Time spent deciding counts toward the limit.
            await self._sleep(max(0.0, deadline - self.clock.now()))
            return True
        return False

    async def _wait_join_gap(self, channel, batch_index,
                             batch_len):
        """Pace the next join attempt.  Returns False when
        this channel must be skipped (owner chose skip over
        waiting out a recorded cooldown).  Pacing mode waits
        until last_attempt + escalating gap (base 5s default +7s per
        subsequent join today, cap 60s, + jitter); explicit
        mode keeps the legacy fixed between-channel sleep.
        Edit 77 «جوین امن» OFF: exactly 5s from the previous
        attempt (across batches too), no escalation/jitter —
        the recorded-cooldown block above still runs first,
        so a FloodWait is never jumped."""
        await self._ensure_ledger()
        self._prune_ledger()
        cooldown = self._ledger.get("cooldown_until")
        if cooldown and cooldown > self.clock.now():
            remaining = cooldown - self.clock.now()
            if self._cooldown_skip_until \
                    and cooldown <= self._cooldown_skip_until:
                await self._step(
                    2, "running",
                    "محدودیت تلگرام هنوز فعاله — %s رو رد "
                    "می‌کنم (%s)"
                    % (channel_display(channel),
                       self._pacing_note()),
                    phase="joining")
                return False
            if remaining <= self.flood_auto_wait_max:
                self.pacing_log.append({
                    "ts": self.clock.now(),
                    "kind": "cooldown_auto_wait",
                    "seconds": remaining, "channel": channel})
                await self._step(
                    2, "running",
                    "محدودیت قبلی تلگرام — %d ثانیه صبر "
                    "می‌کنم بعد جوین %s (%s)"
                    % (int(math.ceil(remaining)),
                       channel_display(channel),
                       self._pacing_note()),
                    phase="joining")
                await self._sleep(remaining)
            else:
                choice = await self._ask(
                    "join_cooldown", "محدودیت تلگرام هنوز فعاله",
                    "از محدودیت قبلی %d ثانیه مونده و قبل از "
                    "تموم شدنش جوین نمی‌زنم (%s). برای %s "
                    "چیکار کنم؟"
                    % (int(math.ceil(remaining)),
                       self._pacing_note(),
                       channel_display(channel)),
                    [("wait_retry",
                      "%d ثانیه صبر کن و جوین شو"
                      % int(math.ceil(remaining)), "success"),
                     ("continue_anyway",
                      "بدون این چنل ادامه بده", "primary"),
                     ("stop_joining", "متوقف کن", "danger")])
                if choice == "stop_joining":
                    raise _LeaveRequested()
                if choice != "wait_retry":
                    self._cooldown_skip_until = cooldown
                    return False
                await self._sleep(max(
                    0.0, cooldown - self.clock.now()))
        if not self.join_safe:
            # Edit 77 OFF: exactly 5s from the previous
            # attempt — first channel of a new batch waits
            # too when the last attempt was <5s ago; time
            # already spent (prompts, cooldown) counts, and
            # nothing (escalation/jitter/base) is added.
            last = self._ledger.get("last_attempt_ts")
            if last:
                wait = last + 5.0 - self.clock.now()
                if wait > 0:
                    self.pacing_log.append({
                        "ts": self.clock.now(),
                        "kind": "join_gap_unsafe",
                        "seconds": wait, "channel": channel})
                    await self._step(
                        2, "running",
                        "فاصله‌ی جوین: %g ثانیه صبر بعد جوین "
                        "%s (%s)"
                        % (wait, channel_display(channel),
                           self._pacing_note()),
                        phase="joining")
                    await self._sleep(wait)
            return True
        if not self._join_pacing:
            if batch_index:
                gap = self._join_fixed_gap_many \
                    if batch_len > 5 else self._join_fixed_gap
                await self._step(
                    2, "running",
                    "فاصله‌ی جوین: %g ثانیه صبر... (%s)"
                    % (gap, self._pacing_note()),
                    phase="joining")
                await self._sleep(gap)
            return True
        last = self._ledger.get("last_attempt_ts")
        if not last:
            return True
        today = self._joins_today()
        base = min(self.join_gap_max,
                   self.join_gap_base + self.join_gap_step
                   * max(0, today - 1))
        elapsed = self.clock.now() - last
        if elapsed >= base:
            return True
        wait = base - elapsed + self._jitter(self.join_jitter)
        self.pacing_log.append({
            "ts": self.clock.now(), "kind": "join_gap",
            "seconds": wait, "today": today, "channel": channel})
        await self._step(
            2, "running",
            "فاصله‌ی امن جوین: %d ثانیه صبر بعد جوین %s (%s)"
            % (int(math.ceil(wait)), channel_display(channel),
               self._pacing_note()),
            phase="joining")
        await self._sleep(wait)
        return True

    async def _wait_leave_gap(self, label, batch_index,
                              interactive=True):
        """Pace leaves too (12s +5s each subsequent, cap 45s,
        + jitter, from the previous leave attempt).  Cleanup
        leaves (interactive=False) wait at most the base gap
        so a cancelled/failed run still ends promptly;
        explicit leave_delay keeps the legacy fixed sleep."""
        if not self._leave_pacing:
            if batch_index:
                if interactive:
                    await self._sleep(self.leave_delay)
                else:
                    await self.clock.sleep(self.leave_delay)
            return
        if not self._last_leave_ts:
            return
        base = min(self.leave_gap_max,
                   self.leave_gap_base + self.leave_gap_step
                   * max(0, self._leave_attempts_run - 1))
        elapsed = self.clock.now() - self._last_leave_ts
        if elapsed >= base:
            return
        wait = base - elapsed + self._jitter(self.leave_jitter)
        if not interactive:
            wait = min(wait, self.leave_gap_base)
        # Preserve the step state exactly (percent must not
        # move during a pacing wait / cleanup leave).
        state = self.steps[2]["state"]
        await self._step(
            2, state,
            "فاصله‌ی امن لفت: %d ثانیه صبر بعد لفت از %s"
            % (int(math.ceil(wait)), label),
            phase="leaving")
        if interactive:
            await self._sleep(wait)
        else:
            # Edit 94: cleanup leaves (لغو/لفت دادن teardown)
            # must finish every channel — the cancel-aware
            # _sleep raised _Cancelled mid-loop and stranded
            # the remaining channels joined.
            await self.clock.sleep(wait)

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
        if self._prompt is None or self._choice_event is None:
            return False
        if choice_id != "cancel" and choice_id not in \
                [c["id"] for c in self._choices]:
            return False
        self._choice_value = choice_id
        self._choice_event.set()
        return True

    @property
    def waiting_for_choice(self):
        return self._prompt is not None

    def snapshot(self):
        done = sum(1 for s in self.steps
                   if s["state"] in ("done", "skipped"))
        pct = int(done * 100 / len(STEPS))
        if self._prompt is not None:
            buttons = [{"text": c["label"],
                        "callback_data": "hac54:choice:%s:%s"
                        % (self.run_id, c["id"]),
                        "style": c.get("style", "primary")}
                       for c in self._choices]
            cols = max(1, int(self._prompt_cols or 1))
            if cols == 1:
                keyboard = [[b] for b in buttons]
            else:
                # Picker grids (episodes/qualities): pack cols
                # per row; a choice marked full (Edit 57 mode
                # rows under the quality grid) gets its own
                # row; لغو always alone on the last row.
                cancel = [b for b in buttons
                          if b["callback_data"].endswith(":cancel")]
                rest = [b for b in buttons if b not in cancel]
                full = {c["id"] for c in self._choices
                        if c.get("full")}
                keyboard = []
                row = []
                for button in rest:
                    cid = button["callback_data"].rsplit(
                        ":", 1)[-1]
                    if cid in full:
                        if row:
                            keyboard.append(row)
                            row = []
                        keyboard.append([button])
                        continue
                    row.append(button)
                    if len(row) >= cols:
                        keyboard.append(row)
                        row = []
                if row:
                    keyboard.append(row)
                keyboard.extend([[b] for b in cancel])
        elif self.status == "running" or self.phase in (
                "leaving", "leaving_old"):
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
            "prompt": dict(self._prompt) if self._prompt else None,
            "choices": [dict(c) for c in self._choices],
            "joined": list(self.joined),
            "joined_info": [dict(j) for j in self.joined_info],
            "depth": self.depth,
            "chain": list(self.chain),
            "saved": self.saved_count,
            "gate_clicks": [dict(e) for e in self.gate_click_log],
            "join_pacing": self._join_pacing_info(),
            "pacing_log": [dict(e) for e in self.pacing_log],
            "keyboard": keyboard,
        }
        snap["text"] = self._render(snap)
        return snap

    def _info_display(self, info):
        if str(info.get("title") or "").strip():
            return str(info["title"]).strip()
        if info.get("username"):
            return "@" + str(info["username"]).lstrip("@")
        return channel_display(info.get("channel"))

    def _joined_names(self):
        return [self._info_display(info)
                for info in self.joined_info]

    def _render(self, snap):
        lines = ["<b>🤖 شناسایی جوین اجباری</b>", ""]
        if self._current_episode:
            lines.append("📺 %s" % self._current_episode)
            lines.append("")
        if self.depth:
            lines.append("🔗 ربات تو در تو — سطح %d از %d: @%s"
                         % (self.depth, self.max_depth, self.bot))
            lines.append("")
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
        pacing = snap.get("join_pacing") or {}
        if pacing.get("today") or pacing.get("cooldown_until"):
            # Edit 73 checklist note: pacing + today's count,
            # visible whenever joins happened / a cooldown is
            # active (step notes carry it during the waits).
            lines.append("🐢 %s" % self._pacing_note())
        for line in self._report:
            lines.append(line)
        if snap["problem"]:
            lines.append("")
            lines.append("<b>⚠️ مشکل: %s</b>" % snap["problem"]["title"])
            if snap["problem"].get("detail"):
                lines.append(snap["problem"]["detail"])
            lines.append("یکی از گزینه‌ها رو انتخاب کن:")
        elif snap.get("prompt"):
            lines.append("")
            lines.append("<b>%s</b>" % snap["prompt"]["title"])
            if snap["prompt"].get("detail"):
                lines.append(snap["prompt"]["detail"])
        elif self.status == "success" and not self._report:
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
        """Push a checklist snapshot.  Edit 59: a failing
        checklist edit (flood / inline-callback rejection on
        the last episode) must never kill the flow or swallow
        the success + leave-ask — the integrator re-sends a
        fresh message when its edit fails; here we just never
        raise.  Returns the integrator's verdict (False =
        edit failed) or True."""
        if phase:
            self.phase = phase
        if self.on_update is None:
            return True
        try:
            result = self.on_update(self.snapshot())
            if asyncio.iscoroutine(result):
                result = await result
        except Exception:
            return False
        return result is not False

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
        # Edit 69: a previous bot/episode's gate button must
        # never be re-clicked in the next round, and its
        # gate-wait must not suppress this round's 6s wait.
        self._reaction = (None, None)
        self._reaction_clicks = 0
        self._gate_key = None
        self._gate_started_at = None
        self._awaiting_delivery = False
        self._gate_seen_ids = set()
        self._text_delivered = False
        self._gate_waited_for = set()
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
            self._seen_msgs[(self.bot.lower(), mid)] = msg
        text = message_text(msg).strip()
        if text:
            self._last_bot_text = text
        return msg

    async def _history_msgs(self, limit=None):
        try:
            history = await self.transport.history(
                self.bot,
                self.history_limit if limit is None else int(limit))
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

    def _burst_quiet100(self):
        return 0.5 if self._fast100 else self.burst_quiet

    def _media_quiet100(self):
        return 0.7 if self._fast100 else self.media_quiet

    async def _collect_burst(self, first, window=None, quiet=None):
        """Opening burst: first message + everything until quiet,
        merged with history (buttons may arrive by edit / on a
        later message — the Morphin case)."""
        window = (3.0 if self._fast100 else self.burst_window) \
            if window is None else window
        quiet = self._burst_quiet100() if quiet is None else quiet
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
        # Edit 105: in fast episodes the history merge is one
        # more MTProto request per episode; with the click
        # refetches it burst past Telegram's request flood
        # limit around episode 10 of 11-12 (slow, then fast
        # again once the bucket refilled — Ali's report). The
        # live feed already delivers new+edited bot messages,
        # so when the burst already carries media or buttons
        # (everything the gate needs) skip history entirely;
        # a bare-text burst still merges history (Morphin).
        actionable105 = any(
            _msg_media(m) or message_buttons(m)
            for m in msgs.values())
        if not (self._fast100 and actionable105):
            for msg in await self._history_msgs(
                    limit=5 if self._fast100 else None):
                msgs.setdefault(_msg_id(msg) or id(msg), msg)
        return list(msgs.values())

    # -- problem / question asking ---------------------------------------
    async def _ask_prompt(self, prompt_id, title, detail, choices,
                          kind="problem", add_cancel=True,
                          cancel_raises=True, cols=1,
                          timeout=None):
        """Glass-button prompt; returns chosen id.  kind='problem'
        records a problem (Edit 54 recovery); kind='question'
        (success leave-ask) does not.  لغو during any prompt is
        honoured; with cancel_raises=False it returns 'cancel'
        instead (success ask: keep channels, run already done)."""
        if self._cancelled and cancel_raises:
            raise _Cancelled()
        if kind == "problem" and len(self.problems) \
                - self._problems_base >= self.max_problems:
            raise _Failed("too many problems")
        choices = [{"id": c[0], "label": c[1], "style": c[2],
                    "full": bool(c[3]) if len(c) > 3 else False}
                   for c in choices]
        # Edit 69: every recovery ask (دوباره کلیک کن / بیشتر
        # صبر کن / از اول...) also offers «لفت دادن» when this
        # run joined channels — leave them and stop cleanly
        # instead of only لغو (which also leaves, but silently
        # reads as abort).  Handled centrally below via
        # _LeaveRequested, so no caller can misread the choice
        # as its own default branch.  Not on leave_failed
        # itself (already leaving) and not on questions.
        if kind == "problem" and self.joined \
                and prompt_id != "leave_failed" \
                and "leave_channels" not in \
                [c["id"] for c in choices]:
            choices.append({"id": "leave_channels",
                            "label": "لفت دادن",
                            "style": "danger"})
        if add_cancel and "cancel" not in [c["id"] for c in choices]:
            choices.append({"id": "cancel", "label": "لغو",
                            "style": "danger"})
        prompt = {"id": prompt_id, "title": title,
                  "detail": detail, "kind": kind}
        self._prompt = prompt
        self._problem = prompt if kind == "problem" else None
        self._choices = choices
        self._prompt_cols = max(1, int(cols or 1))
        self._choice_value = None
        self._choice_event = asyncio.Event()
        record = None
        if kind == "problem":
            record = {"id": prompt_id, "title": title,
                      "detail": detail, "choice": None}
            self.problems.append(record)
        _shown = await self._emit(
            "problem" if kind == "problem" else "question")
        if not _shown:
            # Edit 61: the ask MUST be visible (leave-ask lost
            # behind a failed edit = «📌 چنل‌ها موندن» with no
            # buttons). One retry; the integrator resends a
            # fresh message on edit failure.
            await self.clock.sleep(1.0)
            await self._emit(
                "problem" if kind == "problem" else "question")
        deadline = self.clock.now() + (
            self.choice_timeout if timeout is None
            else float(timeout))
        while not self._choice_event.is_set():
            if self._cancelled:
                self._choice_value = "cancel"
                break
            if self.clock.now() >= deadline:
                self._prompt = None
                self._problem = None
                self._choices = []
                self._prompt_cols = 1
                if record is not None:
                    record["choice"] = "timeout"
                await self._emit("problem_timeout")
                raise _ChoiceTimeout(prompt_id)
            await self.clock.sleep(min(
                self.poll_interval,
                max(0.01, deadline - self.clock.now())))
        choice = self._choice_value or "cancel"
        if record is not None:
            record["choice"] = choice
        self._prompt = None
        self._problem = None
        self._choices = []
        self._prompt_cols = 1
        if choice == "cancel" or self._cancelled:
            if cancel_raises:
                raise _Cancelled()
            self._cancelled = False
            await self._emit("working")
            return "cancel"
        await self._emit("working")   # choice buttons now gone
        if choice == "leave_channels":
            # Edit 69: run() catches this, leaves every joined
            # channel and ends stopped/clean.
            raise _LeaveRequested()
        return choice

    async def _ask(self, problem_id, title, detail, choices):
        """Show a problem + remedy glass buttons, wait for Ali.
        Returns chosen id; raises _Cancelled / _ChoiceTimeout /
        _Failed.  Snapshot after the choice has buttons removed."""
        return await self._ask_prompt(problem_id, title, detail,
                                      choices, kind="problem")

    # -- media saving --------------------------------------------------------
    async def _save_one(self, msg):
        """Save one media message (forward else download+reupload
        is the transport's job), asking Ali on failure.
        True when saved or deliberately skipped."""
        mid = _msg_id(msg)
        save_key = (self.bot.lower(), mid) if mid else None
        if save_key and save_key in self._saved_ids:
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
                # Edit 94: never claim forwarding is closed —
                # Ali forwards the same file manually in the PV;
                # the save paths (forward/copy/download) failed.
                detail = "فوروارد و دانلود هر دو نشد."
            if ok:
                if save_key:
                    self._saved_ids.add(save_key)
                self.saved_count += 1
                self._round_saved += 1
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
            # Edit 70 defense in depth: a media post carrying a
            # followable nested link is the dual-uploader ad
            # post — bulk saves (gate burst / history sweep)
            # must never save it; callers follow the link first.
            if _msg_media(msg) \
                    and self._nested_candidate([msg]) is None \
                    and await self._save_one(msg):
                saved_now += 1
        return saved_now

    # -- joining ---------------------------------------------------------------
    def _record_joined(self, channel, title="", entity=None,
                       channel_id=None, username=""):
        """Store EVERYTHING known about a joined channel at join
        time (Edit 56): title/id/username in joined_info, the
        raw entity aside.  Leave later uses entity > id >
        username — never a re-resolved "+invitehash"."""
        if channel not in self.joined:
            self.joined.append(channel)
        if entity is not None:
            self._joined_entities[channel] = entity
            channel_id = channel_id or getattr(entity, "id", None)
            username = username or getattr(entity, "username", "")
            title = title or getattr(entity, "title", "")
        for info in self.joined_info:
            if info["channel"] == channel:
                if title and not info.get("title"):
                    info["title"] = str(title)
                if channel_id and not info.get("id"):
                    info["id"] = channel_id
                if username and not info.get("username"):
                    info["username"] = str(username).lstrip("@")
                return info
        info = {"channel": channel, "title": str(title or ""),
                "id": channel_id or None,
                "username": str(username or "").lstrip("@")}
        self.joined_info.append(info)
        return info

    @staticmethod
    def _join_result_info(result):
        """Normalise a join/resolve return: None | title str |
        {title, entity, id/channel_id, username} | entity."""
        info = {"title": "", "entity": None, "id": None,
                "username": ""}
        if result is None:
            return info
        if isinstance(result, str):
            info["title"] = result.strip()
            return info
        if isinstance(result, dict):
            info["title"] = str(result.get("title")
                                or result.get("name") or "")
            info["entity"] = result.get("entity")
            info["id"] = result.get("id") \
                or result.get("channel_id") \
                or result.get("entity_id")
            info["username"] = str(
                result.get("username") or "").lstrip("@")
        else:
            info["entity"] = result
        entity = info["entity"]
        if entity is not None:
            info["id"] = info["id"] or getattr(entity, "id", None)
            info["username"] = info["username"] or str(
                getattr(entity, "username", "") or "").lstrip("@")
            info["title"] = info["title"] or str(
                getattr(entity, "title", "") or "")
        return info

    async def _channel_title(self, channel, join_result=None):
        title = self._join_result_info(join_result)["title"]
        if title:
            return title
        getter = getattr(self.transport, "channel_title", None)
        if getter is not None:
            try:
                title = await getter(channel)
                if title:
                    return str(title)
            except Exception:
                pass
        return ""

    async def _record_join_result(self, channel, result):
        """Record a successful join (or already-participant
        resolve), filling title/entity/id from the transport
        when the join return lacked them."""
        info = self._join_result_info(result)
        if info["entity"] is None and not info["id"] \
                and _invite_hash(channel):
            # Private channel with no entity/id stored = the
            # Edit 55 leave failure.  Resolve it NOW, while the
            # invite is fresh, not at leave time.
            resolver = getattr(self.transport,
                               "resolve_channel", None)
            if resolver is not None:
                try:
                    resolved = self._join_result_info(
                        await resolver(channel))
                except Exception:
                    resolved = None
                if resolved:
                    for key, value in resolved.items():
                        if value and not info.get(key):
                            info[key] = value
        if not info["title"]:
            info["title"] = await self._channel_title(channel)
        return self._record_joined(
            channel, title=info["title"], entity=info["entity"],
            channel_id=info["id"], username=info["username"])

    def _leave_ref(self, info):
        """What leave_channel receives for a joined channel:
        stored entity, else numeric id, else public username,
        else the original string (public channels only — a
        bare "+hash" here means the transport never gave us
        the entity; its error is then shown, not hidden)."""
        entity = self._joined_entities.get(info.get("channel"))
        if entity is not None:
            return entity
        if info.get("id"):
            return info["id"]
        if info.get("username"):
            return info["username"]
        return info.get("channel")

    async def _leave_old_channels(self, need, demanded):
        """500-cap remedy: leave EXACTLY ``need`` oldest/unused
        channels (never protected/just-joined/demanded),
        paced apart (Edit 73; legacy fixed gap when explicit)
        with progress.  Returns how many actually left.
        Asks again on any problem; لغو propagates."""
        lister = getattr(self.transport,
                         "list_joined_channels", None)
        if lister is None:
            choice = await self._ask(
                "channels_too_much_no_list",
                "به سقف ۵۰۰ چنل رسیدی",
                "تلگرام نمیذاره چنل جدید جوین بشی (سقف ۵۰۰ "
                "چنل). لیست چنل‌هات رو ندارم که از قدیمی‌ها لفت "
                "بدم — خودت چندتا لفت بده، بعد دوباره تلاش کن.",
                [("retry_join", "لفت دادم، دوباره جوین شو",
                  "success"),
                 ("continue_anyway", "بدون این چنل ادامه بده",
                  "primary")])
            return -1 if choice == "retry_join" else 0
        while True:
            try:
                all_channels = await lister()
            except _Cancelled:
                raise
            except Exception as exc:
                choice = await self._ask(
                    "old_channels_list_failed",
                    "لیست چنل‌ها نیومد",
                    "برای پیدا کردن چنلای قدیمی خطا داد: %s" % exc,
                    [("retry_list", "دوباره لیست رو بگیر",
                      "success"),
                     ("continue_anyway", "بدون این چنل ادامه بده",
                      "primary")])
                if choice == "continue_anyway":
                    return 0
                continue
            protected = list(self.joined) + list(demanded or []) \
                + [b for b, _p in self.chain] + [self.bot]
            picked = select_old_channels(all_channels, need,
                                         protected=protected)
            if len(picked) < need:
                choice = await self._ask(
                    "old_channels_not_enough",
                    "چنل قدیمیِ بی‌استفاده کمه",
                    "برای جوین %d چنل جدید باید %d تا جا باز "
                    "بشه، ولی فقط %d چنل قدیمیِ قابل لفت پیدا "
                    "کردم (پین‌شده/ادمینی/تازه‌جوین‌شده‌ها رو دست "
                    "نمی‌زنم)." % (need, need, len(picked)),
                    [("leave_found",
                      "همین %d تا رو لفت بده و ادامه بده"
                      % len(picked), "success"),
                     ("continue_anyway", "بدون این چنل ادامه بده",
                      "primary")])
                if choice == "continue_anyway" or not picked:
                    return 0
            left_count = 0
            for index, entry in enumerate(picked):
                channel = entry["channel"]
                label = self._info_display(entry)
                await self._wait_leave_gap(
                    label, index, interactive=True)
                ref = entry.get("entity") or entry.get("id") \
                    or channel
                while True:
                    await self._step(
                        2, "running",
                        "لفت از چنل قدیمی %d از %d: %s"
                        % (index + 1, len(picked), label),
                        phase="leaving_old")
                    try:
                        await self.transport.leave_channel(ref)
                    except _Cancelled:
                        raise
                    except Exception as exc:
                        self._note_leave_attempt()
                        kind = classify_limit_error(exc)
                        if _flood_seconds(exc) or kind in (
                                "flood", "peer_flood", "banned"):
                            # Edit 73: auto-wait short FloodWait,
                            # ask on long/PeerFlood, never an
                            # immediate retry.
                            if await self._limit_wait_or_skip(
                                    exc, kind,
                                    "leave_old_failed",
                                    "لفت از چنل قدیمی نشد",
                                    "از %s نتونستم لفت بدم: %s"
                                    % (label, exc),
                                    "اینو رد کن", label=label,
                                    phase="leaving_old"):
                                continue
                            break
                        choice = await self._ask(
                            "leave_old_failed",
                            "لفت از چنل قدیمی نشد",
                            "از %s نتونستم لفت بدم: %s"
                            % (label, exc),
                            [("retry_leave", "دوباره لفت بده",
                              "success"),
                             ("skip_leave", "اینو رد کن",
                              "primary")])
                        if choice == "skip_leave":
                            break
                        continue
                    self._note_leave_attempt()
                    left_count += 1
                    if channel not in self.left_old:
                        self.left_old.append(channel)
                    break
            return left_count

    async def _join_channels(self, channels):
        """Join paced apart (Edit 73/74: escalating base+7s gap
        capped 60s + jitter and a rolling-24h cap by default;
        legacy fixed 3s/5s gaps when explicitly configured);
        diagnose + ask Ali on every limit/failure, apply the
        remedy, continue.  Returns True when all joined."""
        pending = [c for c in channels if c not in self.joined]
        await self._ensure_ledger()
        all_joined = True
        index = 0
        while index < len(pending):
            channel = pending[index]
            await self._check_join_cap(channel)
            if not await self._wait_join_gap(
                    channel, index, len(pending)):
                all_joined = False
                index += 1
                continue
            while True:
                await self._step(
                    2, "running",
                    "در حال جوین %s..." % channel_display(channel),
                    phase="joining")
                try:
                    result = await self.transport.join_channel(
                        channel)
                except _Cancelled:
                    raise
                except Exception as exc:
                    kind = classify_limit_error(exc)
                    # Every attempt paces the next one; only a
                    # successful join counts toward the cap.
                    await self._note_join_attempt(success=False)
                    if kind == "already_participant":
                        # Join raised, so nothing was stored:
                        # resolve entity/id now (Edit 56) or a
                        # private channel can never be left.
                        await self._record_join_result(
                            channel, None)
                        break
                    if kind == "channels_too_much":
                        need = len([c for c in pending[index:]
                                    if c not in self.joined])
                        choice = await self._ask(
                            "channels_too_much",
                            "به سقف ۵۰۰ چنل رسیدی",
                            "تلگرام اجازه جوین چنل جدید نمیده "
                            "چون به سقف ۵۰۰ چنل رسیدی. برای "
                            "ادامه باید %d چنل جوین بشم. میخوای "
                            "از چنلای قدیمی که هیچ استفاده‌ای "
                            "نداری لفت بدم؟ (فقط %d تا، قدیمی‌ترین‌ها)"
                            % (need, need),
                            [("leave_old",
                              "اره، از قدیمی‌ها لفت بده", "success"),
                             ("retry_join", "دوباره جوین شو",
                              "primary"),
                             ("continue_anyway",
                              "بدون این چنل ادامه بده", "danger")])
                        if choice == "leave_old":
                            freed = await self._leave_old_channels(
                                need, channels)
                            if freed == -1 or freed >= need:
                                continue
                            # Freed some but not enough: ask again
                            # rather than loop silently.
                            choice2 = await self._ask(
                                "channels_too_much_still",
                                "هنوز جا باز نشده",
                                "فقط %d جا باز شد ولی %d تا لازم "
                                "بود." % (freed, need),
                                [("retry_join",
                                  "با همینا دوباره جوین شو",
                                  "success"),
                                 ("continue_anyway",
                                  "بدون این چنل ادامه بده",
                                  "primary")])
                            if choice2 == "retry_join":
                                continue
                            all_joined = False
                            break
                        if choice == "retry_join":
                            continue
                        all_joined = False
                        break
                    if _flood_seconds(exc) or kind in (
                            "flood", "peer_flood", "banned"):
                        # Edit 73: FloodWait <=120s auto-waits
                        # exact+buffer+jitter, no ask; longer /
                        # PeerFlood asks wait-or-skip and the
                        # cooldown lands in the ledger.  Never
                        # an immediate retry.
                        if await self._limit_wait_or_skip(
                                exc, kind, "flood_wait",
                                "تلگرام محدودیت گذاشت (%s)"
                                % (kind or "FloodWait"),
                                "برای جوین %s محدودیت خوردیم: %s"
                                % (channel_display(channel), exc),
                                "بدون این چنل ادامه بده",
                                label=channel_display(channel),
                                phase="joining"):
                            continue
                        all_joined = False
                        break
                    choice = await self._ask(
                        "join_failed", "جوین چنل نشد",
                        "%s جوین نشد: %s — شاید پرایوته یا "
                        "لینکش عوض شده."
                        % (channel_display(channel), exc),
                        [("retry_join", "دوباره جوین شو", "success"),
                         ("continue_anyway",
                          "بدون این چنل ادامه بده", "primary")])
                    if choice == "retry_join":
                        continue
                    all_joined = False
                    break
                else:
                    await self._note_join_attempt(success=True)
                    await self._record_join_result(channel, result)
                    break
            index += 1
        return all_joined

    async def _leave_channels(self, ask=True, progress=False):
        """Leave every joined channel paced apart (Edit 73;
        legacy fixed gap when explicit), by the entity/id
        stored at join time (Edit 56 — never by "+invitehash").
        Reports each channel's result in the checklist; a
        failed/skipped leave stays in ``joined`` and is NOT
        counted as left.  Returns leave_results for this call."""
        infos = [info for info in self.joined_info
                 if info["channel"] in self.joined]
        known = {info["channel"] for info in infos}
        infos.extend({"channel": c, "title": "", "id": None,
                      "username": ""}
                     for c in self.joined if c not in known)
        total = len(infos)
        results = []
        for index, info in enumerate(infos):
            channel = info["channel"]
            display = self._info_display(info)
            # First cleanup leave after لغو still happens at
            # once (legacy); later leaves pace / stop as before.
            if index or not self._cancelled:
                try:
                    await self._wait_leave_gap(
                        display, index, interactive=ask)
                except _Cancelled:
                    break
            ok = False
            while True:
                if progress:
                    # state stays done: percent must not drop
                    # during the success leave progress.
                    await self._step(
                        2, "done",
                        "لفت دادن %d از %d: %s"
                        % (index + 1, total, display),
                        phase="leaving")
                try:
                    await self.transport.leave_channel(
                        self._leave_ref(info))
                except _Cancelled:
                    raise
                except Exception as exc:
                    self._note_leave_attempt()
                    kind = classify_limit_error(exc)
                    is_limit = bool(_flood_seconds(exc)) \
                        or kind in ("flood", "peer_flood",
                                    "banned")
                    if is_limit and not (ask
                                         and not self._cancelled):
                        # Cleanup leave: record the cooldown
                        # for the next run, never wait/retry
                        # inside a cancelled/failed teardown.
                        await self._limit_wait_or_skip(
                            exc, kind, "leave_failed",
                            "لفت دادن از چنل نشد", "",
                            "بیخیال، ولش کن", label=display,
                            interactive=False, phase="leaving")
                        break
                    if ask and not self._cancelled:
                        try:
                            if is_limit:
                                # Edit 73: short FloodWait
                                # auto-waits; long/PeerFlood
                                # asks wait-or-skip; no
                                # immediate retry either way.
                                retry = \
                                    await self._limit_wait_or_skip(
                                        exc, kind, "leave_failed",
                                        "لفت دادن از چنل نشد",
                                        "از %s نتونستم لفت بدم: %s"
                                        % (display, exc),
                                        "بیخیال، ولش کن",
                                        label=display,
                                        step_state="done"
                                        if progress else "running",
                                        phase="leaving")
                                if retry:
                                    continue
                                break
                            choice = await self._ask(
                                "leave_failed",
                                "لفت دادن از چنل نشد",
                                "از %s نتونستم لفت بدم: %s"
                                % (display, exc),
                                [("retry_leave", "دوباره لفت بده",
                                  "success"),
                                 ("skip_leave", "بیخیال، ولش کن",
                                  "primary")])
                        except _ChoiceTimeout:
                            choice = "skip_leave"
                        except _Cancelled:
                            results.append({
                                "channel": channel,
                                "display": display, "ok": False})
                            self.leave_results.extend(results)
                            return results
                        if choice == "retry_leave":
                            continue
                    break
                else:
                    self._note_leave_attempt()
                    ok = True
                    break
            results.append({"channel": channel,
                            "display": display, "ok": ok})
            if ok:
                if channel in self.joined:
                    self.joined.remove(channel)
                if channel not in self.left:
                    self.left.append(channel)
                self._report.append("👋 لفت از %s" % display)
            else:
                self._report.append(
                    "⚠️ لفت از %s نشد — هنوز عضوشی" % display)
            if progress:
                await self._emit("leaving")
        self.leave_results.extend(results)
        if progress and total:
            done = sum(1 for r in results if r["ok"])
            await self._step(
                2, "done",
                "از %d از %d چنل لفت دادم" % (done, total),
                phase="leaving")
        return results


    # -- confirm clicking ------------------------------------------------------
    async def _gate_wait_once(self, msg, text):
        """Edit 65/69: first gate-button click («ری اکشن زدم»/
        «بازدید کردم»/«دریافت فایل») at 6s, once per button;
        re-clicks at 15s/25s/40s/60s in _collect_file.  The
        schedule anchors HERE, when the gate button is first
        acted on."""
        if not is_gate_button(text):
            return
        key = (self.bot.lower(), _msg_id(msg), text)
        if key in self._gate_waited_for:
            return
        self._gate_waited_for.add(key)
        if self._gate_started_at is None \
                or _btn_norm(text) != _btn_norm(
                    (self._reaction or (None, ""))[1]):
            self._gate_started_at = self.clock.now()
        if self.gate_wait <= 0:
            return
        await self._step(
            5, "running",
            "%d ثانیه صبر برای بازدید/ری‌اکشن، بعد کلیک «%s»..."
            % (int(self.gate_wait), text),
            phase="view_react")
        await self._sleep(self.gate_wait)

    async def _fresh_button_msg(self, prefer_text="",
                                prefer_id=0, exclude_id=0):
        """Edit 69/95: refetch history and return the freshest
        (msg, text) carrying the wanted callback button: the
        NEWEST message with the same label (history is
        newest-first).  That covers both bot behaviours — edit
        in place (fresh copy, same id: asiiaa_a111_bot) and
        re-send as a new message (new id, old id invalid:
        Edit 63) — preferring the stored id clicked the dead
        message again in the re-send case.  ``exclude_id``
        drops a known-dead message on the last retry.
        (None, None) when history has none — caller falls back
        to its stored message."""
        exact = []
        gate = []
        for msg in await self._history_msgs():
            if exclude_id and _msg_id(msg) == exclude_id:
                continue
            for text, url, _data in message_buttons(msg):
                if url or not text.strip():
                    continue
                if prefer_text and _btn_norm(text) == \
                        _btn_norm(prefer_text):
                    exact.append((msg, text))
                elif is_gate_button(text):
                    gate.append((msg, text))
        if exact:
            return exact[0]
        return gate[0] if gate else (None, None)

    @staticmethod
    def _is_stale_click_error(exc):
        blob = str(exc)
        return ("message ID is invalid" in blob
                or "MESSAGE_ID_INVALID" in blob
                or "GetBotCallbackAnswerRequest" in blob
                or "message_id_invalid" in blob.lower())

    async def _click_fresh(self, msg, text, source="fresh"):
        """Edit 95: click a callback button on the FRESHEST copy
        of its message.  Before clicking, refetch history and
        prefer the same message id with the same label (the bot
        edits its gate message in place — «✅ عضو شدم | فعال
        سازی» — so the stored object goes stale while the fresh
        copy keeps the SAME id).  On a stale/invalid error:
        refetch same-id fresh again (the edit may land a moment
        later), then another message carrying the same label,
        and only then raise for the caller to ask Ali.  The old
        retry excluded the failed id, guaranteeing the same
        stale object was clicked again.  Returns (msg, text)
        actually clicked; non-stale errors raise at once."""
        last_exc = None
        for attempt in range(3):
            # Edit 105: fast episodes click the live message
            # directly first (no history request); only a stale
            # error falls into the Edit 95 refetch ladder below.
            if attempt == 0 and self._fast100:
                fmsg, ftext = None, None
            elif attempt == 2:
                fmsg, ftext = await self._fresh_button_msg(
                    text, exclude_id=_msg_id(msg))
            else:
                fmsg, ftext = await self._fresh_button_msg(
                    text, _msg_id(msg))
            if fmsg is not None and _btn_norm(ftext) == \
                    _btn_norm(text):
                msg, text = fmsg, ftext
            try:
                await self.transport.click(msg, text)
                return msg, text
            except _Cancelled:
                raise
            except Exception as exc:
                if not self._is_stale_click_error(exc) \
                        or attempt == 2:
                    raise
                last_exc = exc
                if is_gate_button(text):
                    self._log_gate_click(
                        msg, text, False, exc, "stale")
                await self._sleep(1.5)
        raise last_exc  # pragma: no cover - loop always raises

    async def _click_confirm(self, msgs, joined=False):
        """Find + click the confirm button; ask on click failure.
        Returns True clicked, False not found / Ali skipped.
        Edit 64 (Ali correction): «تایید عضویت» is clicked
        PROMPTLY (the Edit 63 15s wait there was a misread);
        the 15s wait + 5s re-clicks belong to the gate button
        («ری اکشن زدم»/«بازدید کردم»/«دریافت فایل» — screenshot:
        visit/react on the channels, then «دریافت فایل»).
        The click uses a FRESH copy of the bot message
        (history refetch): the Edit 63 screenshot bug was
        «The specified message ID is invalid...
        GetBotCallbackAnswerRequest» on a stale message
        object while Ali's manual tap worked at once."""
        msg, text = find_confirm_button(msgs)
        if msg is None:
            return False
        await self._gate_wait_once(msg, text)
        self._confirm = (msg, text)
        while True:
            await self._step(3, "running",
                             "در حال کلیک «%s»..." % text,
                             phase="confirming")
            try:
                # Edit 95: freshest same-id copy before the
                # click; stale/invalid retries same-id fresh,
                # then same-label elsewhere, before asking.
                msg, text = await self._click_fresh(msg, text)
                self._confirm = (msg, text)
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
            if is_gate_button(text):
                # Edit 69: arm the 15/25/40/60s re-click
                # schedule + any-message delivery await.
                self._note_gate_click(
                    msg, text,
                    started_at=self._gate_started_at)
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

    # -- delivery candidate following (Edit 55) ------------------------------
    @staticmethod
    def _candidate_key(cand):
        return (cand["kind"], cand["bot"].lower(), cand["param"],
                _btn_norm(cand["button_text"]),
                _msg_id(cand["msg"]))

    def _candidate_followable(self, cand):
        """Edit 70/73: a nested candidate is followable only
        when it is NEW — not already visited/tried and within
        the depth cap.  A non-followable link never preempts
        saving the message that carries it."""
        return cand is not None \
            and cand["kind"] == "nested" \
            and self.depth < self.max_depth \
            and (cand["bot"].lower(), cand["param"]) \
            not in self._visited \
            and self._candidate_key(cand) \
            not in self._tried_candidates

    def _nested_candidate(self, msgs):
        """Edit 70 — the first FOLLOWABLE nested-bot candidate
        in ``msgs``, or None.  This outranks saving: a media
        post whose caption carries ``t.me/<bot>?start=...``
        (the dual-uploader ad post) is a signpost to the
        second uploader, never the delivery.  Already-visited
        / already-tried links and links past the depth cap do
        NOT preempt a save (a final file whose caption links
        back to an earlier bot in the chain is saved, not
        looped into)."""
        for cand in rank_delivery_candidates(
                msgs, self.bot, self.start_param):
            if self._candidate_followable(cand):
                return cand
        return None

    def _preferred_candidate(self, msgs):
        """The delivery candidate to act on in ``msgs``: the
        top-ranked one, except a stale (visited/tried) text
        link never shadows a NEW nested uploader link ranked
        behind it — the new link is followed (Edit 73).  With
        no new link behind it, a stale text link is not a
        candidate at all: its message is the delivery."""
        cand = find_delivery_candidate(
            msgs, self.bot, self.start_param)
        if cand is not None and cand["kind"] == "nested" \
                and not self._candidate_followable(cand) \
                and not cand["button_text"]:
            return self._nested_candidate(msgs)
        return cand

    async def _follow_candidate(self, cand):
        """Follow a ranked delivery candidate.  Returns 'nested'
        (bot/param/depth already set), 'collect' (delivery
        callback clicked / Ali said wait), or 'restart'."""
        self._tried_candidates.add(self._candidate_key(cand))
        if cand["kind"] == "callback":
            text = cand["button_text"]
            # Edit 69: «دریافت فایل» via the delivery-candidate
            # path gets the same 6s gate wait + 15/25/40/60s
            # re-clicks, on a FRESH copy of the message.
            await self._gate_wait_once(cand["msg"], text)
            while True:
                await self._step(3, "running",
                                 "در حال کلیک «%s»..." % text,
                                 phase="confirming")
                try:
                    # Edit 95: freshest same-id copy + stale
                    # retries before asking Ali.
                    clicked_msg, text = await self._click_fresh(
                        cand["msg"], text, source="delivery")
                    cand = dict(cand, msg=clicked_msg)
                except _Cancelled:
                    raise
                except Exception as exc:
                    self._log_gate_click(
                        cand["msg"], text, False, exc,
                        "delivery")
                    flood = _flood_seconds(exc)
                    choices = [("retry_click", "دوباره کلیک کن",
                                "success"),
                               ("wait_file",
                                "بدون کلیک صبر کن فایل بیاد",
                                "primary")]
                    if flood:
                        choices.insert(0, (
                            "wait_retry",
                            "%d ثانیه صبر کن و دوباره کلیک کن"
                            % int(flood), "success"))
                    choice = await self._ask(
                        "delivery_click_failed",
                        "کلیک روی «%s» نشد" % text,
                        "دکمه تحویل هست ولی کلیکش خطا داد: %s" % exc,
                        choices)
                    if choice == "wait_file":
                        await self._step(3, "failed",
                                         "کلیک نشد، بدون کلیک ادامه")
                        return "collect"
                    if choice == "wait_retry":
                        await self._sleep((flood or 0) + 1)
                    continue
                await self._step(3, "done", "«%s» کلیک شد" % text)
                # Edit 69 ROOT CAUSE: this branch set _reaction
                # but _collect_file only scheduled re-clicks
                # when next_reaction_click was armed at entry /
                # by the view step — a «دریافت فایل» arriving
                # mid-collect was clicked once at 6s and never
                # again.  _note_gate_click arms the schedule
                # state; _collect_file now (re)arms the timer
                # after every gate click (see its loop top).
                self._note_gate_click(
                    cand["msg"], text,
                    started_at=self._gate_started_at)
                return "collect"
        bot, param = cand["bot"], cand["param"]
        if (bot.lower(), param) in self._visited \
                or self.depth >= self.max_depth:
            loop = (bot.lower(), param) in self._visited
            choice = await self._ask(
                "nested_loop" if loop else "nested_too_deep",
                "لینک ربات تکراریه" if loop
                else "ربات‌ها تو در تو شدن",
                "لینک بعدی https://t.me/%s%s %s — ادامه بدم یا "
                "همینجا منتظر فایل بمونم؟" % (
                    bot, ("?start=" + param) if param else "",
                    "قبلا همین ربات رو استارت زدم (لوپ)"
                    if loop else
                    "از %d سطح ربات تو در تو رد شدیم"
                    % self.max_depth),
                [("wait_file", "همینجا منتظر فایل بمون", "success"),
                 ("restart", "از اول استارت بزن", "primary")])
            return "restart" if choice == "restart" else "collect"
        self._visited.add((bot.lower(), param))
        self.chain.append((bot, param))
        self.depth += 1
        # Edit 70: we were sent to this bot FOR the delivery —
        # its plain text/media counts as the final delivery
        # even with no gate click on this level (the dual-
        # uploader second bot often just sends the file/text).
        # Gate-seen ids are per-chat; reset so the previous
        # bot's ids cannot exclude this bot's messages.
        self._awaiting_delivery = True
        self._gate_seen_ids = set()
        self._view_handled_ids = set()
        self._text_delivered = False
        label = cand["button_text"] or ("@" + bot)
        await self._step(
            3, "done",
            "«%s» → ربات بعدی @%s (سطح %d)" % (label, bot,
                                                self.depth),
            phase="nested")
        self.bot, self.start_param = bot, param
        return "nested"

    def _check_episode_box(self, msgs):
        """Raise _EpisodeBox when msgs carry a fresh download
        box (Edit 56 episode box; Edit 57 any uploader-link
        box).  Same box (msg id + uploader-link urls) never
        triggers twice in one run."""
        msg, box = find_download_box(msgs)
        if msg is None:
            return
        signature = (_msg_id(msg) or id(msg),
                     tuple(l["url"] for l in box["links"]))
        if signature in self._handled_boxes:
            return
        self._handled_boxes.add(signature)
        raise _EpisodeBox(msg, box["episodes"], box=box)

    # Edit 57 name; same check.
    _check_download_box = _check_episode_box

    async def _ask_join_ref_bot(self, join_bots):
        """Edit 59: the «عضویت» button points at a bot (usually
        a referral/ad bot, ref_ param).  Never start it
        silently — diagnose and let Ali choose.  Returns a
        gate outcome ('nested'/'collect'/'restart') or None
        when he picks «ردش کن» (caller continues its flow)."""
        bot, param, url, text = join_bots[0]
        choice = await self._ask(
            "join_ref_bot", "دکمه عضویت به یه ربات وصله",
            "دکمه «%s» به چنل وصل نیست، به ربات @%s وصله%s — "
            "معمولاً ربات تبلیغی/رفراله. خودم استارتش نمی‌کنم؛ "
            "چیکار کنم؟" % (
                text, bot,
                (" با پارامتر " + param) if param else ""),
            [("start_ref_bot", "با این حال استارتش کن",
              "success"),
             ("wait_file", "بدون اون صبر کن فایل بیاد",
              "primary"),
             ("restart", "از اول استارت بزن", "primary")])
        if choice == "restart":
            return "restart"
        if choice == "wait_file":
            await self._step(3, "skipped", "ربات عضویت رد شد")
            return "collect"
        return await self._follow_candidate({
            "rank": 2, "kind": "nested", "bot": bot,
            "param": param, "url": url, "msg": None,
            "button_text": text})

    async def _gate(self, msgs):
        """Steps 2-4: channels -> join -> confirm / delivery.
        Returns 'collect', 'saved', 'nested' or 'restart'.
        Edit 55 ranking: after joining, a strong confirm wins;
        otherwise delivery URL bot-link > delivery callback >
        other bot-link > direct-download (AniPlus/Kirtusa)."""
        while True:
            # Edit 56: a download box is a picker, not a gate —
            # its quality links must not be read as channels /
            # delivery candidates, and its poster photo is not
            # the file.  Box wins over media here.
            self._check_episode_box(msgs)
            # An already-handled box (history merge) must not be
            # re-read as channels/candidates on later episodes.
            msgs = [m for m in msgs if not is_download_box(m)]
            # Edit 70: nested link > save-anything.  A burst
            # carrying a followable t.me/<bot>?start= link (the
            # ad post) goes through join/confirm/candidate
            # below and follows the second uploader; its poster
            # photo is NOT saved as the delivery.
            if any(_msg_media(m) for m in msgs) \
                    and self._nested_candidate(msgs) is None:
                await self._step(6, "running", "در حال سیو فایل...",
                                 phase="saving")
                await self._save_media_in(msgs)
                if self._round_saved:
                    return "saved"
            channels = extract_channels(msgs, bot=self.bot)
            self.channels = channels
            if channels:
                self._channels_seen100 = True
                if any(c not in self.joined for c in channels):
                    # New channel demand: slow pacing again
                    # (join-safe rules) for this episode.
                    self._fast100 = False
            candidate = self._preferred_candidate(msgs)
            strong_msg, _strong = find_strong_confirm_button(msgs)
            confirm_msg, _text = find_confirm_button(msgs)
            # Edit 59: «عضویت» URL button to a bot = referral/ad
            # join target, never a nested delivery bot.
            join_bots = find_join_bot_targets(msgs)
            joined_this_gate = False
            # Edit 95: «مشاهده پست های کانال…» + «مشاهده کانال» /
            # «مشاهده کردم» in the opening burst is a VIEW gate,
            # not a join confirm: join its channel if needed,
            # actually view the posts, wait, click «مشاهده
            # کردم».  (With a strong «عضو شدم» also present the
            # join confirm goes first; the view prompt then
            # arrives in _collect_file.)  The old code read
            # «مشاهده کردم» as sole-callback confirm and clicked
            # it instantly with no viewing.
            view_msg = next(
                (m for m in msgs if is_view_prompt(m)
                 and find_reaction_button(m)), None)
            if view_msg is not None and strong_msg is None:
                if channels:
                    await self._step(
                        1, "done", "%d چنل: %s" % (
                            len(channels),
                            " ".join(channel_display(c)
                                     for c in channels[:5])),
                        phase="channels_found")
                    await self._join_channels(channels)
                    await self._step(
                        2, "done",
                        "%d از %d چنل جوین شد" % (
                            len([c for c in channels
                                 if c in self.joined]),
                            len(channels)))
                else:
                    await self._step(1, "skipped", "چنلی نبود")
                    await self._step(2, "skipped", "لازم نبود")
                await self._view_react_step(view_msg)
                return "collect"
            # Edit 73: a stale text link (visited/tried bot)
            # does not block saving a plain-text delivery; a
            # NEW nested link, a URL-button signpost or a
            # delivery callback anywhere in the burst does.
            blocking_candidate = any(
                c["kind"] == "callback" or c["button_text"]
                or self._candidate_followable(c)
                for c in rank_delivery_candidates(
                    msgs, self.bot, self.start_param))
            if not channels and not blocking_candidate \
                    and confirm_msg is None \
                    and strong_msg is None and not join_bots \
                    and (self.depth > 0
                         or self._awaiting_delivery):
                # Edit 70: nested level / delivery awaited and
                # the burst is plain text with no NEW nested
                # link, no channels, no buttons — that IS the
                # final delivery (Edit 69 text saving,
                # gate-burst form).  Save it instead of asking
                # «چنل پیدا نشد».
                plain = [m for m in msgs
                         if self._is_plain_delivery_text(m)]
                if plain:
                    await self._step(
                        6, "running", "در حال سیو فایل...",
                        phase="saving")
                    for m in plain:
                        await self._save_one(m)
                    if self._round_saved:
                        self._text_delivered = True
                        return "saved"
            if channels:
                await self._step(
                    1, "done", "%d چنل: %s" % (
                        len(channels),
                        " ".join(channel_display(c)
                                 for c in channels[:5])),
                    phase="channels_found")
                joined_all = await self._join_channels(channels)
                joined_this_gate = True
                await self._step(
                    2, "done" if joined_all else "failed",
                    "%d از %d چنل جوین شد" % (
                        len([c for c in channels
                             if c in self.joined]), len(channels)))
            elif strong_msg is not None:
                # Edit 59: no channel to join (the «عضویت»
                # button pointed at a referral bot, not a
                # channel) but «بررسی عضویت» is right there —
                # click IT, never wander into the ref bot.
                # If the check does not deliver, _collect_file
                # still follows a real delivery candidate, and
                # a not-joined answer asks Ali about the ref
                # bot instead of starting it silently.
                await self._step(1, "skipped", "چنلی نبود")
                await self._step(2, "skipped", "لازم نبود")
                if await self._click_confirm(msgs):
                    return "collect"
                if join_bots:
                    outcome = await self._ask_join_ref_bot(
                        join_bots)
                    if outcome is not None:
                        return outcome
                if candidate is not None:
                    return await self._follow_candidate(candidate)
                return "collect"
            elif candidate is not None:
                await self._step(1, "skipped", "چنلی نبود")
                await self._step(2, "skipped", "لازم نبود")
                return await self._follow_candidate(candidate)
            elif confirm_msg is None and candidate is None:
                await self._step(1, "failed", "چنلی پیدا نشد")
                choice = await self._ask(
                    "no_channels", "چنل جوین اجباری پیدا نشد",
                    "ربات جواب داد ولی نه چنلی توی دکمه‌ها/متن "
                    "هست نه دکمه تایید/تحویل. آخرین پیام ربات: %s"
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
            # Strong confirm after a join wins (verify membership
            # first); delivery candidate wins otherwise — in
            # particular over «دانلود با لینک مستقیم».
            if strong_msg is not None and joined_this_gate:
                if await self._click_confirm(msgs, joined=True):
                    return "collect"
                if candidate is not None:
                    return await self._follow_candidate(candidate)
            elif candidate is not None:
                return await self._follow_candidate(candidate)
            elif await self._click_confirm(
                    msgs, joined=joined_this_gate):
                return "collect"
            # Not found yet: the bot may add it by edit / later.
            more = await self._collect_burst(
                await self._wait_message(min(10.0, self.burst_window)),
                window=min(6.0, self.burst_window),
                quiet=0.5 if self._fast100 else 2.0)
            msgs = msgs + [m for m in more if m not in msgs]
            if any(_msg_media(m) for m in msgs):
                continue
            candidate = self._preferred_candidate(msgs)
            if candidate is not None \
                    and find_strong_confirm_button(msgs)[0] is None:
                return await self._follow_candidate(candidate)
            if await self._click_confirm(msgs):
                return "collect"
            await self._step(3, "failed", "دکمه تایید پیدا نشد")
            choices = [("recheck", "دوباره بررسی کن", "success"),
                       ("wait_file", "بدون کلیک صبر کن فایل بیاد",
                        "primary"),
                       ("restart", "از اول استارت بزن", "primary")]
            join_bots = find_join_bot_targets(msgs)
            if join_bots:
                # Edit 59: offer the ref bot explicitly, never
                # start it on our own.
                choices.insert(0, (
                    "start_ref_bot",
                    "ربات «عضویت» (@%s) رو استارت کن"
                    % join_bots[0][0], "success"))
            choice = await self._ask(
                "confirm_not_found", "دکمه تایید پیدا نشد",
                "چنل‌ها جوین شدن ولی دکمه‌ای برای تایید عضویت "
                "پیدا نکردم. آخرین پیام ربات: %s"
                % (self._last_bot_text[:200] or "—"),
                choices)
            if choice == "start_ref_bot" and join_bots:
                bot, param, url, text = join_bots[0]
                return await self._follow_candidate({
                    "rank": 2, "kind": "nested", "bot": bot,
                    "param": param, "url": url, "msg": None,
                    "button_text": text})
            if choice == "restart":
                return "restart"
            if choice == "wait_file":
                await self._step(3, "skipped", "بدون کلیک ادامه")
                return "collect"
            fresh = await self._collect_burst(
                await self._wait_message(min(10.0, self.burst_window)),
                window=min(6.0, self.burst_window),
                quiet=0.5 if self._fast100 else 2.0)
            msgs = msgs + [m for m in fresh if m not in msgs]
            candidate = self._preferred_candidate(msgs)
            if candidate is not None \
                    and find_strong_confirm_button(msgs)[0] is None:
                return await self._follow_candidate(candidate)
            if await self._click_confirm(msgs):
                return "collect"
            # Still nothing: loop asks again (never silent).


    async def _perform_view(self, msg):
        """Edit 95: actually view what the bot demanded.  The
        «مشاهده کانال» URL target(s) first (transport.view_channel
        opens the channel, increments post views, read-acks);
        with no button target, the channels joined this run;
        view_react(msg) always runs too (reaction bots).  Never
        raises — a failed view still gets the wait + click +
        scheduled re-clicks, each re-viewing first."""
        targets = [url for _label, url in
                   find_view_channel_targets(msg)]
        if not targets:
            targets = list(self.channels or self.joined)
        view_channel = getattr(self.transport, "view_channel",
                               None)
        if view_channel is not None:
            for target in targets:
                try:
                    await view_channel(target)
                except _Cancelled:
                    raise
                except Exception:
                    pass
        view_react = getattr(self.transport, "view_react", None)
        if view_react is not None:
            try:
                await view_react(msg)
            except _Cancelled:
                raise
            except Exception:
                pass
        return targets

    async def _click_reaction(self):
        """Edit 62/69/95: re-click the gate button NOW
        («انجام دادم»/«مشاهده کردم»/«دریافت فایل»/...).  A view
        gate re-views the channel posts first (the bot may not
        have registered the first view), then clicks the
        FRESHEST copy of the button (same-id refetch, stale
        retries — Edit 95).  Returns True when a click sent."""
        msg, text = self._reaction
        if msg is None or not text:
            # Re-find it on any seen message.
            for other in list(self._seen_msgs.values()):
                text = find_reaction_button(other)
                if text:
                    msg = other
                    self._reaction = (msg, text)
                    break
        if msg is None or not text:
            self._log_gate_click(msg, text, False,
                                 "gate button not found",
                                 "retry")
            return False
        if is_view_prompt(msg):
            await self._perform_view(msg)
        try:
            msg, text = await self._click_fresh(
                msg, text, source="retry")
        except _Cancelled:
            raise
        except Exception as exc:
            self._log_gate_click(msg, text, False, exc, "retry")
            return False
        self._reaction = (msg, text)
        self._gate_key = (self.bot.lower(), _msg_id(msg),
                          _btn_norm(text))
        self._reaction_clicks += 1
        self._awaiting_delivery = True
        self._log_gate_click(msg, text, True, source="fresh")
        return True

    async def _view_react_step(self, msg):
        """Steps 5-6: view/react prompt -> actually view the
        channel posts -> wait -> click done.  The confirm may
        be «مشاهده کردم» / «بازدید کردم» / «ری اکشن زدم» or
        «دریافت فایل» (Edits 69/95).  Wait is max(view_wait,
        seconds the bot demanded) — production view_wait=6s
        covers the «5 ثانیه صبر کنید» demand, first click at
        6s, re-clicks 15/25/40/60s via _note_gate_click."""
        # Anchor the 6/15/25/40/60 schedule at the gate
        # button APPEARING (message date), not at this step:
        # joining its channel first must not push the first
        # click past 6s (Edit 65 timing).
        gate_started_at = _msg_ts(msg)
        now = self.clock.now()
        if not gate_started_at or gate_started_at > now \
                or now - gate_started_at > 120:
            gate_started_at = now
        if _msg_id(msg):
            self._view_handled_ids.add(_msg_id(msg))
        await self._step(4, "done", "پیام بازدید / ری اکشن اومد",
                         phase="view_react")
        targets = await self._perform_view(msg)
        demanded = parse_view_wait_seconds(message_text(msg))
        wait = max(0.0, gate_started_at + max(
            self.view_wait, self.gate_wait, float(demanded))
            - self.clock.now())
        await self._step(
            5, "running",
            "مشاهده کانال انجام شد، صبر %d ثانیه‌ای بازدید..."
            % int(wait) if targets else
            "صبر %d ثانیه‌ای بازدید..." % int(wait))
        await self._sleep(wait)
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
            self._reaction = (msg, text)
            try:
                msg, text = await self._click_fresh(
                    msg, text, source="view_react")
            except _Cancelled:
                raise
            except Exception as exc:
                self._log_gate_click(msg, text, False, exc,
                                     "view_react")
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
            self._note_gate_click(msg, text,
                                  started_at=gate_started_at)
            await self._step(5, "done", "«%s» کلیک شد" % text)
            return

    # Bot texts that are flow control, NOT a delivery, even
    # after a gate click (Edit 69 any-message success).
    _NON_DELIVERY_TEXT = (
        "عضو نیست", "عضو نشد", "هنوز عضو", "جوین نشد",
        "not joined", "بازدید", "مشاهده", "ری اکشن", "ری‌اکشن",
        "صبر کنید", "صبر کن", "لطفا صبر", "لطفاً صبر",
        "در حال ارسال", "در حال آماده", "چند لحظه",
        "please wait", "wait a moment",
    )

    def _is_plain_delivery_text(self, msg):
        """Edit 69: a new bot TEXT after a gate click is the
        delivery (bots may send text/link instead of a file)
        unless it is recognisable flow control: deletion
        timer, view/react prompt, not-joined, waiting notice,
        a gate/confirm/delivery button message, a nested-bot
        delivery candidate, or a download box."""
        text = message_text(msg).strip()
        if not text or _msg_media(msg):
            return False
        if parse_timer_seconds(text):
            return False
        if any(word in text for word in self._NON_DELIVERY_TEXT):
            return False
        if find_reaction_button(msg) is not None:
            return False
        if find_confirm_button([msg])[0] is not None:
            return False
        # Edit 73: only a NEW nested uploader link (or a
        # delivery callback / URL-button signpost) preempts
        # saving this text.  A final text whose only bot link
        # points back to an already-visited/tried bot is the
        # delivery itself — save it, never loop into it.
        for cand in rank_delivery_candidates(
                [msg], self.bot, self.start_param):
            if cand["kind"] == "callback" \
                    or cand["button_text"] \
                    or self._candidate_followable(cand):
                return False
        if is_download_box(msg):
            return False
        # Edit 70: a join demand («عضو چنل شو t.me/<chan>», no
        # buttons) is flow control, never the delivery.
        if extract_channels([msg], bot=self.bot):
            return False
        return True

    async def _collect_file(self):
        """Step 7 (+5/6 prompts, nested links, second gates):
        collect ALL album/burst media, saving each item the
        moment it arrives (before the deletion timer), until
        quiet.  Returns 'saved' | 'nested' | 'restart'."""
        deadline = self.clock.now() + self.file_timeout
        timer_deadline = None
        last_media_at = None
        # Edit 62/69: while a gate is pending and nothing
        # arrived, re-click it at 15s/25s/40s/60s (offsets
        # from the gate button appearing) through the whole
        # wait — uploaders often ignore the first click until
        # their view/react registration lands.  ROOT CAUSE of
        # Ali's «only clicked once at 6s in 90s»: the timer
        # was armed only at collect entry / by the view step,
        # so a «دریافت فایل» clicked mid-collect via the
        # delivery-candidate branch never got a re-click.
        # Now ANY gate click (click count changed) re-arms it
        # at the loop top, whichever branch clicked.
        next_reaction_click = None
        armed_for_clicks = 0
        if self._reaction[0] is not None:
            next_reaction_click = self.clock.now() \
                + self._gate_gap()
            armed_for_clicks = self._reaction_clicks
        await self._step(6, "running", "منتظر فایل...",
                         phase="collecting")
        while True:
            now = self.clock.now()
            if self._round_saved and last_media_at is not None and \
                    now - last_media_at >= self._media_quiet100():
                return "saved"
            if self._reaction[0] is not None \
                    and not self._round_saved \
                    and armed_for_clicks != self._reaction_clicks:
                next_reaction_click = now + self._gate_gap()
                armed_for_clicks = self._reaction_clicks
            if timer_deadline is not None and now >= timer_deadline:
                if self._round_saved:
                    return "saved"
                # Timer fired with nothing saved: fall through to
                # the no-file ask below.
                deadline = min(deadline, now)
            if now >= deadline:
                # History sweep: album items may have arrived
                # while we were clicking.
                history = await self._history_msgs()
                if not self._round_saved:
                    # Edit 70: an ad post missed live (arrived
                    # while clicking) must be FOLLOWED, not
                    # swept into Saved Messages as the delivery.
                    # Messages already seen at the gate click are
                    # excluded — only the post-gate signpost
                    # counts, exactly like the text sweep below.
                    fresh = [m for m in history
                             if not self._awaiting_delivery
                             or _msg_id(m)
                             not in self._gate_seen_ids]
                    nested = self._nested_candidate(fresh)
                    if nested is not None:
                        outcome = await self._follow_candidate(
                            nested)
                        if outcome in ("nested", "restart"):
                            return outcome
                        deadline = self.clock.now() \
                            + self.file_timeout
                        timer_deadline = None
                        await self._step(
                            6, "running", "منتظر فایل...",
                            phase="collecting")
                        continue
                if not self._round_saved:
                    # Edit 95: a «مشاهده کانال» view prompt that
                    # arrived while clicking (missed live) is
                    # acted on now — view posts, wait, click
                    # «مشاهده کردم» — instead of asking «فایل
                    # نیومد» over a gate never handled.
                    missed_view = next(
                        (m for m in history
                         if _msg_id(m)
                         not in self._view_handled_ids
                         and is_view_prompt(m)
                         and find_reaction_button(m)), None)
                    if missed_view is not None:
                        await self._view_react_step(missed_view)
                        deadline = self.clock.now() \
                            + self.file_timeout
                        timer_deadline = None
                        await self._step(
                            6, "running", "منتظر فایل...",
                            phase="collecting")
                        continue
                swept = await self._save_media_in(history)
                if not swept and not self._round_saved \
                        and self._awaiting_delivery:
                    # Edit 69: a TEXT delivery that arrived
                    # while clicking (missed live) counts too —
                    # only messages unseen at the first gate
                    # click, oldest first, flow control excluded.
                    for old in reversed(history):
                        if _msg_id(old) in self._gate_seen_ids:
                            continue
                        if self._is_plain_delivery_text(old) \
                                and await self._save_one(old):
                            swept = 1
                            self._text_delivered = True
                            break
                if swept or self._round_saved:
                    last_media_at = self.clock.now()
                    deadline = self.clock.now() + self._media_quiet100() + 0.3
                    timer_deadline = None
                    continue
                await self._step(6, "failed", "فایل نیومد")
                seen_candidate = find_delivery_candidate(
                    list(self._seen_msgs.values()),
                    self.bot, self.start_param)
                if seen_candidate is not None and (
                        seen_candidate["kind"],
                        seen_candidate["bot"].lower(),
                        seen_candidate["param"],
                        _btn_norm(seen_candidate["button_text"]),
                        _msg_id(seen_candidate["msg"])) \
                        in self._tried_candidates:
                    seen_candidate = None
                # «لفت دادن» is appended by _ask_prompt when
                # channels were joined (Edit 69).
                choices = [("wait_more", "بیشتر صبر کن", "success"),
                           ("click_again", "دوباره کلیک کن",
                            "primary"),
                           ("restart", "از اول استارت بزن",
                            "primary")]
                if seen_candidate is not None:
                    label = seen_candidate["button_text"] or (
                        "@" + seen_candidate["bot"])
                    choices.insert(0, (
                        "follow_link",
                        "لینک «%s» رو دنبال کن" % label, "success"))
                choice = await self._ask(
                    "no_file", "فایل نیومد",
                    "بعد از تایید، توی %d ثانیه هیچ فایلی نیومد. "
                    "آخرین پیام ربات: %s" % (
                        int(self.file_timeout),
                        self._last_bot_text[:200] or "—"),
                    choices)
                if choice == "restart":
                    return "restart"
                if choice == "follow_link" \
                        and seen_candidate is not None:
                    outcome = await self._follow_candidate(
                        seen_candidate)
                    if outcome in ("nested", "restart"):
                        return outcome
                    deadline = self.clock.now() + self.file_timeout
                    timer_deadline = None
                    await self._step(6, "running", "منتظر فایل...",
                                     phase="collecting")
                    continue
                if choice == "click_again":
                    # Edit 62: «بزن روی تایید» must ACTUALLY
                    # click — the reaction «انجام دادم» button
                    # first (that was the missed one), then the
                    # join confirm; and keep re-clicking through
                    # the new wait window.
                    clicked = await self._click_reaction()
                    msg, text = self._confirm
                    # Not the same button twice: when the
                    # confirm IS the gate button («دریافت
                    # فایل»), _click_reaction just clicked it.
                    if msg is not None and text and not (
                            clicked and _btn_norm(text)
                            == _btn_norm(self._reaction[1])):
                        try:
                            await self.transport.click(msg, text)
                            clicked = True
                        except Exception as exc:
                            self._log_gate_click(
                                msg, text, False, exc,
                                "recovery")
                    if not clicked:
                        await self._click_confirm(
                            list(self._seen_msgs.values()))
                    if self._reaction[0] is not None:
                        next_reaction_click = self.clock.now() \
                            + self._gate_gap()
                        armed_for_clicks = \
                            self._reaction_clicks
                await self._step(6, "running", "منتظر فایل...",
                                 phase="collecting")
                deadline = self.clock.now() + self.file_timeout
                timer_deadline = None
                continue
            if next_reaction_click is not None \
                    and not self._round_saved \
                    and now >= next_reaction_click \
                    and self._reaction_clicks < 40:
                if await self._click_reaction():
                    await self._step(
                        5, "running",
                        "دوباره «%s» رو زدم (%d بار)، منتظر فایل..."
                        % (self._reaction[1],
                           self._reaction_clicks),
                        phase="view_react")
                else:
                    await self._step(
                        5, "running",
                        "کلیک دوباره «%s» نشد، بازم تلاش می‌کنم..."
                        % (self._reaction[1] or "دریافت فایل"),
                        phase="view_react")
                next_reaction_click = self.clock.now() \
                    + self._gate_gap()
                armed_for_clicks = self._reaction_clicks
                continue
            wait = min(deadline - now, 20.0)
            if next_reaction_click is not None \
                    and not self._round_saved:
                wait = min(wait, max(
                    0.1, next_reaction_click - now))
            if timer_deadline is not None:
                wait = min(wait, max(0.1, timer_deadline - now))
            if last_media_at is not None:
                wait = min(wait, max(
                    0.1, last_media_at + self._media_quiet100() - now))
            msg = await self._wait_message(max(0.1, wait))
            if msg is None:
                continue
            self._remember(msg)
            text = message_text(msg)
            seconds = parse_timer_seconds(text)
            if not self._round_saved:
                # Edit 56: box (maybe poster+caption) -> picker.
                self._check_episode_box([msg])
            if _msg_media(msg) and not self._round_saved:
                # Edit 70 ROOT CAUSE (Ali screenshot): the first
                # uploader's ad post — photo + «برای تماشا وارد
                # لینک زیر شوید t.me/<bot2>?start=get_...» —
                # hit the media branch below and was saved as
                # «1 فایل سیو شد»; the nested candidate branch
                # further down never ran.  A followable nested
                # link in the caption/buttons is followed FIRST;
                # only the second uploader's final delivery is
                # saved.  (Once something IS saved this round —
                # album in progress — media is never hijacked.)
                nested = self._nested_candidate([msg])
                if nested is not None:
                    outcome = await self._follow_candidate(nested)
                    if outcome in ("nested", "restart"):
                        return outcome
                    deadline = self.clock.now() \
                        + self.file_timeout
                    await self._step(
                        6, "running", "منتظر فایل...",
                        phase="collecting")
                    continue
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
            # Edit 55: ranked delivery candidate in this message
            # (URL «دریافت فایل» to the next bot, delivery
            # callback, contextual bot link, direct-download
            # last) is FOLLOWED, not waited on (Kirtusa).
            if not self._round_saved:
                gate_channels = extract_channels([msg],
                                                 bot=self.bot)
                unjoined = [c for c in gate_channels
                            if c not in self.joined]
                strong_msg, _st = find_strong_confirm_button([msg])
                if unjoined and strong_msg is not None:
                    # Second forced-join gate mid-flow.
                    self.channels = gate_channels
                    await self._step(
                        1, "done", "%d چنل: %s" % (
                            len(gate_channels),
                            " ".join(channel_display(c)
                                     for c in gate_channels[:5])),
                        phase="channels_found")
                    await self._join_channels(gate_channels)
                    await self._click_confirm([msg])
                    deadline = self.clock.now() + self.file_timeout
                    await self._step(6, "running", "منتظر فایل...",
                                     phase="collecting")
                    continue
                candidate = self._preferred_candidate([msg])
                if candidate is not None \
                        and candidate["kind"] == "nested" \
                        and not self._candidate_followable(
                            candidate) \
                        and not candidate["button_text"]:
                    # Edit 73: only a stale text link (visited/
                    # tried bot) — not a new uploader.  This
                    # message is the delivery; fall through to
                    # the plain-text save below.
                    candidate = None
                if candidate is not None:
                    # Edit 69: bot re-sent the SAME gate button
                    # after our click (not eligible yet) — keep
                    # the fresh copy for the scheduled re-click
                    # at 15/25/40/60s instead of clicking again
                    # immediately / resetting the 90s window.
                    if candidate["kind"] == "callback" \
                            and self._awaiting_delivery \
                            and self._reaction_clicks \
                            and _btn_norm(
                                candidate["button_text"]) \
                            == _btn_norm(self._reaction[1]):
                        self._reaction = (
                            msg, candidate["button_text"])
                        await self._step(
                            6, "running",
                            "ربات هنوز «%s» رو می‌خواد، "
                            "سر وقت دوباره کلیک می‌کنم..."
                            % candidate["button_text"],
                            phase="collecting")
                        continue
                    outcome = await self._follow_candidate(candidate)
                    if outcome in ("nested", "restart"):
                        return outcome
                    deadline = self.clock.now() + self.file_timeout
                    await self._step(6, "running", "منتظر فایل...",
                                     phase="collecting")
                    continue
            # Edit 69: ANY new bot message after a gate click
            # is the delivery — text/link counts exactly like a
            # file: save/forward it the same way and complete.
            # Flow-control texts are excluded in
            # _is_plain_delivery_text; multi-part text keeps
            # saving until quiet, like an album.
            if self._awaiting_delivery \
                    and (not self._round_saved
                         or self._text_delivered) \
                    and self._is_plain_delivery_text(msg):
                if await self._save_one(msg):
                    self._text_delivered = True
                    last_media_at = self.clock.now()
                    await self._step(
                        6, "running",
                        "متن ربات سیو شد، منتظر بقیه‌اش...",
                        phase="collecting")
                continue
            # View / react prompt (Edit 95: «مشاهده پست های
            # کانال» + «مشاهده کانال»/«مشاهده کردم» included —
            # it used to fall through to the sole-callback
            # confirm and get clicked with no viewing/wait).
            if is_view_prompt(msg):
                await self._view_react_step(msg)
                if self._reaction[0] is not None:
                    next_reaction_click = self.clock.now() \
                        + self._gate_gap()
                    armed_for_clicks = self._reaction_clicks
                deadline = self.clock.now() + self.file_timeout
                await self._step(6, "running", "منتظر فایل...",
                                 phase="collecting")
                continue
            # Bot says not joined: re-join + re-confirm, asking.
            if any(word in text for word in
                   ("عضو نیست", "عضو نشد", "هنوز عضو", "جوین نشد",
                    "not joined")) and not self._round_saved:
                join_bots = find_join_bot_targets(
                    list(self._seen_msgs.values()))
                choices = [("rejoin_confirm",
                            "دوباره جوین + تایید", "success"),
                           ("restart", "از اول استارت بزن",
                            "primary")]
                if join_bots:
                    # Edit 59: «عضویت» pointed at a ref bot and
                    # the check failed — ask, never wander in.
                    choices.insert(0, (
                        "start_ref_bot",
                        "ربات «عضویت» (@%s) رو استارت کن"
                        % join_bots[0][0], "success"))
                choice = await self._ask(
                    "not_joined", "ربات میگه هنوز عضو نشدی",
                    "پیام ربات: %s" % text[:200], choices)
                if choice == "start_ref_bot" and join_bots:
                    bot, param, url, btn_text = join_bots[0]
                    outcome = await self._follow_candidate({
                        "rank": 2, "kind": "nested", "bot": bot,
                        "param": param, "url": url, "msg": None,
                        "button_text": btn_text})
                    if outcome in ("nested", "restart"):
                        return outcome
                    deadline = self.clock.now() \
                        + self.file_timeout
                    continue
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
            # A fresh confirm gate mid-flow (join + confirm).
            if not self._round_saved:
                confirm_msg, _t = find_confirm_button([msg])
                if confirm_msg is not None:
                    gate_channels = extract_channels(
                        [msg], bot=self.bot)
                    if gate_channels:
                        self.channels = gate_channels
                        await self._join_channels(gate_channels)
                    await self._click_confirm([msg])
                    deadline = self.clock.now() + self.file_timeout
                    continue

    # -- episode box picker (Edit 56) --------------------------------------
    async def _pick_episode(self, prompt_id, title, detail,
                            episodes):
        """Paginated glass episode picker (20/page, 4 per row).
        Returns the episode dict, or 'back'.  لغو raises."""
        page = 0
        per_page = 20
        pages = max(1, (len(episodes) + per_page - 1) // per_page)
        while True:
            chunk = episodes[page * per_page:(page + 1) * per_page]
            choices = [("ep_%d" % ep["episode"], ep["label"],
                        "primary") for ep in chunk]
            if pages > 1:
                if page > 0:
                    choices.append(("ep_prev", "⬅️ قبلی",
                                    "primary"))
                if page < pages - 1:
                    choices.append(("ep_next", "بعدی ➡️",
                                    "primary"))
            choices.append(("ep_back", "بازگشت", "danger"))
            suffix = (" (صفحه %d از %d)" % (page + 1, pages)
                      if pages > 1 else "")
            choice = await self._ask_prompt(
                prompt_id, title + suffix, detail, choices,
                kind="question", cols=4)
            if choice == "ep_prev":
                page = max(0, page - 1)
                continue
            if choice == "ep_next":
                page = min(pages - 1, page + 1)
                continue
            if choice == "ep_back":
                return "back"
            number = int(choice.split("_", 1)[1])
            for ep in episodes:
                if ep["episode"] == number:
                    return ep
            return "back"

    async def _pick_quality(self, prompt_id, title, detail,
                            qualities):
        """Glass quality picker.  Quality dict or 'back'."""
        choices = [("q_%d" % i, q["label"], "success")
                   for i, q in enumerate(qualities)]
        choices.append(("ep_back", "بازگشت", "danger"))
        choice = await self._ask_prompt(
            prompt_id, title, detail, choices,
            kind="question", cols=3)
        if choice == "ep_back":
            return "back"
        return qualities[int(choice.split("_", 1)[1])]

    @staticmethod
    def _episode_item(episode, quality):
        return {"episode": episode["episode"],
                "label": episode["label"],
                "quality": quality["label"],
                "url": quality["url"], "bot": quality["bot"],
                "param": quality["param"]}

    @staticmethod
    def _labeled_item(link):
        return {"episode": link.get("episode"),
                "label": link["label"], "quality": "",
                "url": link["url"], "bot": link["bot"],
                "param": link["param"]}

    def _items_for_quality(self, episodes, quality):
        """Queue items for one quality across episodes;
        episodes lacking it are reported, not silently dropped."""
        items = []
        for ep in episodes:
            match = [q for q in ep["qualities"]
                     if q["key"] == quality["key"]]
            if match:
                items.append(self._episode_item(ep, match[0]))
            else:
                self._episode_lines.append(
                    "⚠️ %s کیفیت %s رو نداره — رد شد"
                    % (ep["label"], quality["label"]))
        return items

    async def _quality_first(self, box, quality, detail):
        """Edit 57 quality-first flow: Ali tapped a quality;
        ask فقط یه قسمت / ادامه تا کدوم قسمت (range) / همه با
        همین کیفیت, then fetch with that same quality.
        Returns items, or 'back'."""
        episodes = [ep for ep in box["episodes"]
                    if any(q["key"] == quality["key"]
                           for q in ep["qualities"])]
        if not episodes:
            # Quality links without episode markers (one film):
            # the tapped quality IS the download.
            return [self._labeled_item(quality["link"])]
        if len(episodes) == 1:
            return self._items_for_quality(episodes, quality)
        while True:
            mode = await self._ask_prompt(
                "quality_mode",
                "📥 کیفیت %s" % quality["label"],
                "%d قسمت با کیفیت %s هست — چجوری بگیرم؟"
                % (len(episodes), quality["label"]),
                [("qm_single", "فقط یه قسمت", "primary"),
                 ("qm_range", "ادامه تا کدوم قسمت؟", "success"),
                 ("qm_all", "همه قسمت‌ها با همین کیفیت",
                  "success"),
                 ("ep_back", "بازگشت", "danger")],
                kind="question")
            if mode == "ep_back":
                return "back"
            if mode == "qm_all":
                return self._items_for_quality(episodes, quality)
            if mode == "qm_single":
                episode = await self._pick_episode(
                    "episode_pick",
                    "کدوم قسمت؟ (کیفیت %s)" % quality["label"],
                    detail, episodes)
                if episode == "back":
                    continue
                return self._items_for_quality([episode], quality)
            # qm_range: از کدوم قسمت تا کدوم قسمت, same quality.
            first = await self._pick_episode(
                "episode_range_from",
                "از قسمت (کیفیت %s)" % quality["label"],
                detail, episodes)
            if first == "back":
                continue
            rest = [ep for ep in episodes
                    if ep["episode"] >= first["episode"]]
            last = await self._pick_episode(
                "episode_range_to", "تا قسمت",
                "از %s تا کدوم قسمت؟ (کیفیت %s)"
                % (first["label"], quality["label"]), rest)
            if last == "back":
                continue
            selected = [ep for ep in box["episodes"]
                        if first["episode"] <= ep["episode"]
                        <= last["episode"]]
            return self._items_for_quality(selected, quality)

    async def _download_box_picker(self, box):
        """Unified Edit 57 picker under the checklist; returns
        [{episode,label,quality,url,bot,param}] to fetch
        sequentially.  لغو raises _Cancelled.

        * episodes×qualities / qualities: quality glass options
          first (tap -> فقط یه قسمت / ادامه تا کدوم قسمت / همه),
          with the Edit 56 «انتخاب تکی» / «انتخاب گرفتن قسمت»
          modes kept below them.
        * labeled links (TeenMovix): each link with its OWN
          text on its button; tap fetches that one, plus
          «هر دو رو بگیر» / «همه رو بگیر».  Channel/guide/promo
          links never appear here."""
        episodes = box["episodes"]
        labeled = box["labeled"]
        if box["kind"] == "labeled":
            choices = [("lbl_%d" % i, link["label"], "success")
                       for i, link in enumerate(labeled)]
            choices.append((
                "lbl_all",
                "هر دو رو بگیر" if len(labeled) == 2
                else "همه رو بگیر (%d)" % len(labeled),
                "primary"))
            choice = await self._ask_prompt(
                "uploader_links", "📥 لینک‌های دانلود",
                "%d لینک آپلودر پیدا شد — کدوم رو بگیرم؟"
                % len(labeled),
                choices, kind="question")
            if choice == "lbl_all":
                return [self._labeled_item(l) for l in labeled]
            return [self._labeled_item(
                labeled[int(choice.split("_", 1)[1])])]
        if episodes:
            detail = "%d قسمت پیدا شد: %s تا %s" % (
                len(episodes), episodes[0]["label"],
                episodes[-1]["label"])
            title = "📺 باکس دانلود چندقسمتی"
        else:
            detail = "%d کیفیت پیدا شد — کدوم رو بگیرم؟" \
                % len(box["qualities"])
            title = "📥 کیفیت‌های دانلود"
        while True:
            choices = [("qual_%d" % i, q["label"], "success")
                       for i, q in enumerate(box["qualities"])]
            if len(episodes) >= 2:
                choices.append(("ep_single", "انتخاب تکی",
                                "primary", True))
                choices.append(("ep_range", "انتخاب گرفتن قسمت",
                                "primary", True))
            for i, link in enumerate(labeled):
                choices.append(("lbl_%d" % i, link["label"],
                                "primary", True))
            mode = await self._ask_prompt(
                "episode_box", title, detail, choices,
                kind="question", cols=3)
            if mode.startswith("qual_"):
                quality = box["qualities"][
                    int(mode.split("_", 1)[1])]
                items = await self._quality_first(
                    box, quality, detail)
                if items == "back":
                    continue
                return items
            if mode.startswith("lbl_"):
                return [self._labeled_item(
                    labeled[int(mode.split("_", 1)[1])])]
            if mode == "ep_single":
                while True:
                    episode = await self._pick_episode(
                        "episode_pick", "کدوم قسمت؟", detail,
                        episodes)
                    if episode == "back":
                        break
                    quality = await self._pick_quality(
                        "episode_quality",
                        "%s — کدوم کیفیت؟" % episode["label"],
                        detail, episode["qualities"])
                    if quality == "back":
                        continue
                    return [self._episode_item(episode, quality)]
                continue
            # Range: از قسمت X تا Y, then one quality for all.
            while True:
                first = await self._pick_episode(
                    "episode_range_from", "از قسمت", detail,
                    episodes)
                if first == "back":
                    break
                rest = [ep for ep in episodes
                        if ep["episode"] >= first["episode"]]
                last = await self._pick_episode(
                    "episode_range_to", "تا قسمت",
                    "از %s تا کدوم قسمت؟" % first["label"], rest)
                if last == "back":
                    continue
                selected = [ep for ep in episodes
                            if first["episode"] <= ep["episode"]
                            <= last["episode"]]
                qualities = []
                seen = set()
                for ep in selected:
                    for quality in ep["qualities"]:
                        if quality["key"] not in seen:
                            seen.add(quality["key"])
                            qualities.append(quality)
                quality = await self._pick_quality(
                    "episode_range_quality",
                    "%s تا %s — کدوم کیفیت؟"
                    % (first["label"], last["label"]),
                    detail, qualities)
                if quality == "back":
                    continue
                return self._items_for_quality(selected, quality)

    async def _episode_box_picker(self, episodes):
        """Edit 56 entry point kept: episodes-only box."""
        qualities = []
        seen = set()
        for ep in episodes:
            for quality in ep["qualities"]:
                if quality["key"] not in seen:
                    seen.add(quality["key"])
                    qualities.append({
                        "label": quality["label"],
                        "key": quality["key"], "episodes": [],
                        "link": quality})
        return await self._download_box_picker({
            "kind": "episodes", "episodes": episodes,
            "qualities": qualities, "labeled": [],
            "links": []})

    async def _run_link_flow(self):
        """One top-level bot link: start -> gate -> collect,
        following nested bots / restarts until a file is saved.
        Raises _EpisodeBox when a download box shows up."""
        while True:
            msgs = await self._start_and_collect()
            outcome = await self._gate(msgs)
            if outcome == "collect":
                outcome = await self._collect_file()
            if outcome == "saved":
                return
            # 'nested' (new bot already set, depth/chain kept,
            # checklist shows the level) or 'restart': fresh
            # checklist, keep joined/saved across levels.
            self._seen_msgs = {}
            self._reset_steps()
            await self._emit("starting")

    # -- main entry --------------------------------------------------------------
    async def run_message(self, msg, link=""):
        """Run invoked ON a message (reply): a download box on
        it opens the Edit 57 picker; a single uploader link is
        fetched directly; otherwise its first bot link.  A
        channel/guide link is never the download."""
        if not link and not is_download_box(msg):
            uploader = parse_uploader_links(msg)
            if len(uploader) == 1:
                link = uploader[0]["url"]
            else:
                links = extract_bot_links(msg)
                link = links[0][2] if links else ""
        return await self.run(link, source_msg=msg)

    async def run(self, link, source_msg=None):
        """Run the whole flow for a bot link.  ``source_msg`` is
        the message the run was invoked on: a download box
        there (episodes×qualities, qualities, or labeled
        uploader links — Edit 57) opens the picker instead of
        starting its first quality/channel link.  Emits the initial snapshot before
        any transport call; always ends with a final snapshot
        (no buttons) and a result dict.  Never raises for flow
        problems."""
        self._choice_event = asyncio.Event()
        # Edit 61: a stale cancel from a previous/duplicate
        # checklist must not poison this run's leave-ask.
        self._cancelled = False
        # Edit 73: a daily-cap override is per run, never a
        # standing permission to exceed the cap.
        self._join_cap_override = False
        self._cooldown_skip_until = None
        self._round_started_at = self.clock.now()
        bot, param = parse_bot_link(link)
        self.bot, self.start_param = bot, param
        if bot:
            self._visited.add((bot.lower(), param))
            self.chain = [(bot, param)]
        await self._emit("starting")     # initial 0% checklist
        try:
            queue = []
            if source_msg is not None:
                box_msg, box = find_download_box([source_msg])
                if box_msg is not None:
                    self._handled_boxes.add((
                        _msg_id(box_msg) or id(box_msg),
                        tuple(l["url"] for l in box["links"])))
                    queue = await self._download_box_picker(box)
            if not queue:
                if not bot:
                    await self._ask(
                        "invalid_link", "لینک ربات پیدا نشد",
                        "این لینک ربات تلگرام نیست: %s"
                        % str(link or "")[:200],
                        [("cancel", "لغو", "danger")])
                    raise _Failed("invalid link")
                queue = [{"episode": None, "label": "",
                          "quality": "", "url": link,
                          "bot": bot, "param": param}]
            self.chain = []
            index = 0
            self._queue_len100 = len(queue)
            _last_ep_start105 = None
            while index < len(queue):
                item = queue[index]
                index += 1
                label = item.get("label") or ""
                desc = label + ((" — " + item["quality"])
                                if item.get("quality") else "")
                if label:
                    self._current_episode = "%s (%d از %d)" % (
                        desc, index, len(queue))
                else:
                    self._current_episode = ""
                if not item.get("bot"):
                    # Quality link that is not a bot deep link:
                    # diagnose, let Ali skip to the next episode.
                    await self._ask(
                        "episode_link_not_bot",
                        "لینک %s ربات نیست" % (label or "قسمت"),
                        "این لینک رو نمیتونم با اتوکلیکر بگیرم: %s"
                        % str(item.get("url") or "")[:200],
                        [("skip_episode", "ردش کن، قسمت بعدی",
                          "primary")])
                    self._episode_lines.append(
                        "❌ %s: لینک ربات نبود" % desc)
                    continue
                self.bot = item["bot"]
                self.start_param = item.get("param") or ""
                self.depth = 0
                self._visited = {(self.bot.lower(),
                                  self.start_param)}
                self._tried_candidates = set()
                self.chain.append((self.bot, self.start_param))
                self._round_saved = 0
                self._episode_index100 = index
                # Edit 105 smooth pacing: fast episodes used to
                # fire start+history+click+forward back-to-back
                # (~1-1.5s apart) until Telegram flood-limited
                # the burst around episode 10, then recovered.
                # Spread episode starts to >=2.5s apart — a few
                # seconds over a 12-episode run, no flood cliff.
                if index > 1 and _last_ep_start105 is not None:
                    _gap105 = 2.5 - (self.clock.now()
                                     - _last_ep_start105)
                    if _gap105 > 0:
                        await self._sleep(_gap105)
                _last_ep_start105 = self.clock.now()
                # Edit 100: every episode after the first is
                # fast (channels already joined / none seen);
                # _gate drops to slow only on a NEW channel.
                self._fast100 = index > 1
                self._problems_base = len(self.problems)
                self._seen_msgs = {}
                self._reset_steps()
                await self._emit("starting")
                try:
                    await self._run_link_flow()
                except _EpisodeBox as box:
                    selected = await self._download_box_picker(
                        box.box) if box.box is not None else \
                        await self._episode_box_picker(
                            box.episodes)
                    queue[index:index] = selected
                    continue
                except (_ChoiceTimeout, _Failed) as exc:
                    if len(queue) == 1 and not self._episode_lines:
                        raise
                    self._prompt = None
                    self._problem = None
                    self._choices = []
                    self._episode_lines.append(
                        "❌ %s نشد: %s" % (desc or "لینک", exc))
                    continue
                except (_Cancelled, _LeaveRequested):
                    # Edit 73: «متوقف کن» at the daily cap (like
                    # لغو / لفت دادن) stops the WHOLE queue,
                    # never just this episode.
                    raise
                except Exception as exc:
                    if len(queue) == 1 and not self._episode_lines:
                        raise
                    self._episode_lines.append(
                        "❌ %s خطا داد: %s" % (desc or "لینک", exc))
                    continue
                if label:
                    self._episode_lines.append(
                        "✅ %s: %d فایل سیو شد"
                        % (desc, self._round_saved))
            self._current_episode = ""
            if not self.saved_count:
                raise _Failed("no file saved")
            # Success: untouched steps were not needed, and a
            # step that failed on the way (confirm click, view
            # prompt) but still delivered must not leave the
            # final checklist under 100% (Edit 59: Ali's last
            # episode sat at 0% with only لغو after every file
            # had arrived).  Notes are preserved.
            for index, step in enumerate(self.steps):
                if step["state"] in ("pending", "running",
                                     "failed"):
                    step["state"] = "skipped"
                    step["note"] = step["note"] or "لازم نبود"
            self.steps[6]["state"] = "done"
            self.steps[6]["note"] = "%d فایل سیو شد" % self.saved_count
            self.status = "success"
            # Edit 55 success report: how many channels joined
            # (all nested levels) + names, then ASK before
            # leaving.  Decline / لغو / no answer = keep them.
            names = self._joined_names()
            self._report = [
                "",
                "<b>✅ تموم شد — %d فایل توی سیو مسیج ذخیره شد</b>"
                % self.saved_count,
            ] + list(self._episode_lines) + [
                "📢 %d چنل جوین شدم%s" % (
                    len(names),
                    (": " + "، ".join(names)) if names else ""),
            ]
            if self.left_old:
                self._report.append(
                    "🧹 برای جا باز کردن از %d چنل قدیمی لفت دادم"
                    % len(self.left_old))
            await self._emit("done")
            if self.joined:
                try:
                    choice = await self._ask_prompt(
                        "leave_joined", "میخوای ازشون لفت بدم؟",
                        "%d چنل جوین شدم: %s"
                        % (len(names), "، ".join(names)),
                        [("leave_joined", "اره، لفت بده", "success"),
                         ("keep_joined", "نه، بمونن", "primary")],
                        kind="question", cancel_raises=False,
                        # Ali may tap long after the file lands;
                        # a 5-min expiry made the tap do nothing.
                        timeout=max(self.choice_timeout, 1800.0))
                except _ChoiceTimeout:
                    choice = "keep_joined"
                if choice == "leave_joined":
                    results = await self._leave_channels(
                        ask=True, progress=True)
                    done = sum(1 for r in results if r["ok"])
                    self._report.append(
                        "👋 از %d از %d چنل لفت دادم"
                        % (done, len(results)))
                else:
                    self._kept_channels = True
                    self._report.append("📌 چنل‌ها موندن")
            await self._emit("done")
        except _Cancelled:
            # Edit 94 (Ali: «وقتی روی لغو زده میشه کار همون لفت
            # دادنو بکنه، دونه دونه از چنلا لفت بده»): لغو now
            # does exactly what لفت دادن does — leaves every
            # joined channel one by one with progress. ROOT of
            # the old behaviour: _cancelled stayed set, so the
            # leave pacing _sleep raised _Cancelled again after
            # the FIRST channel and the rest stayed joined.
            # Clear the flag so the leave loop runs to the end.
            self.status = "cancelled"
            self._prompt = None
            self._problem = None
            self._choices = []
            self._cancelled = False
            await self._emit("cancelled")
            await self._leave_channels(ask=False, progress=True)
            await self._emit("cancelled")
        except _LeaveRequested:
            # Edit 69 «لفت دادن» recovery choice: leave every
            # joined channel, end stopped with no buttons.
            self.status = "stopped"
            self._prompt = None
            self._problem = None
            self._choices = []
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
            "joined_info": [dict(j) for j in self.joined_info],
            "joined_names": self._joined_names(),
            "kept_channels": self._kept_channels,
            "left": list(self.left),
            "left_old": list(self.left_old),
            "leave_results": list(self.leave_results),
            "episode_results": list(self._episode_lines),
            "depth": self.depth,
            "chain": list(self.chain),
            "gate_clicks": [dict(e) for e in self.gate_click_log],
            "join_pacing": self._join_pacing_info(),
            "pacing_log": [dict(e) for e in self.pacing_log],
            "problems": list(self.problems),
            "steps": [dict(s) for s in self.steps],
        }
