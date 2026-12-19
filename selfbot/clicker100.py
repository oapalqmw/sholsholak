"""Edit 100 — flexible autoclicker builder (pure logic).

A saved clicker is a JSON dict:
  id, name, chat_id, target_sender_id, target_username,
  command (text to send, may be ''), reply_to_msg_id,
  steps: [{label, row, col, delay}], mode: single|sequence|all,
  repeat: {count, interval}, schedule: {kind, interval, time, weekdays},
  stop: {max_runs, max_minutes, text_contains, on_missing},
  enabled, created_at, last_run_at, runs
Wizard state is also a plain dict so it can persist in selfbot_state
and survive a restart mid-wizard.
"""
import html
import re
import time

WIZARD_STEPS = (
    "name", "need_command", "command_text", "wait_buttons",
    "pick_buttons", "pick_mode", "delay", "repeat_count",
    "repeat_interval", "schedule", "schedule_value", "stop",
    "stop_text", "confirm",
)

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
                           "01234567890123456789")


def _num(text):
    t = str(text or "").strip().translate(_FA_DIGITS)
    m = re.search(r"\d+(?:\.\d+)?", t)
    return float(m.group(0)) if m else None


def parse_seconds(text, default=None):
    """'۵ ثانیه' / '2 دقیقه' / '90' -> seconds (float)."""
    if text is None:
        return default
    t = str(text).strip().translate(_FA_DIGITS)
    n = _num(t)
    if n is None:
        return default
    if "دقیقه" in t:
        n *= 60
    elif "ساعت" in t:
        n *= 3600
    return max(0.0, n)


def parse_count(text, default=1):
    n = _num(text)
    if n is None:
        return default
    return max(0, min(100000, int(n)))


def parse_clock(text):
    """'۲۱:۳۰' -> '21:30' or None."""
    t = str(text or "").strip().translate(_FA_DIGITS)
    m = re.search(r"(\d{1,2})[:٫.](\d{2})", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return "%02d:%02d" % (h, mi)


WEEKDAYS_FA = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه",
               "جمعه", "شنبه", "یکشنبه")  # python weekday(): Mon=0


def parse_weekdays(text):
    t = str(text or "")
    if "هر روز" in t or "همه" in t:
        return list(range(7))
    out = []
    aliases = {"دوشنبه": 0, "سه شنبه": 1, "سه‌شنبه": 1,
               "چهارشنبه": 2, "پنجشنبه": 3, "پنج شنبه": 3,
               "جمعه": 4, "شنبه": 5, "یکشنبه": 6, "یک شنبه": 6}
    for name, idx in aliases.items():
        if name in t and idx not in out:
            out.append(idx)
    return sorted(out)


def extract_button_rows(msg):
    """Telethon message -> [[{text,data,url}], ...] exact layout."""
    rows = []
    buttons = getattr(msg, "buttons", None) or []
    for row in buttons:
        out = []
        for b in row or []:
            text = str(getattr(b, "text", "") or "")
            data = getattr(b, "data", None)
            if isinstance(data, bytes):
                try:
                    data = data.decode("utf-8", "replace")
                except Exception:
                    data = ""
            url = str(getattr(b, "url", "") or "")
            if text:
                out.append({"text": text, "data": str(data or ""),
                            "url": url})
        if out:
            rows.append(out)
    return rows


def mirror_keyboard(rows, token, selected=()):
    """Helper keyboard mirroring the target layout EXACTLY (same
    rows/cols/order); selected buttons get a ✅ prefix. Callback:
    hck100:pick:<token>:<row>:<col>. URL buttons stay selectable
    (the runner opens/follows them only if chosen as url step)."""
    sel = {(int(r), int(c)) for r, c in selected}
    kb = []
    for ri, row in enumerate(rows or []):
        out = []
        for ci, b in enumerate(row):
            label = ("✅ " if (ri, ci) in sel else "") + b["text"]
            out.append({
                "text": label[:64],
                "callback_data": "hck100:pick:%s:%d:%d"
                                 % (token, ri, ci),
                "style": "success" if (ri, ci) in sel else "primary",
            })
        if out:
            kb.append(out)
    return kb


def new_wizard(chat_id, reply_msg_id=0, sender_id=0,
               sender_username="", button_rows=None, token=""):
    return {
        "token": token, "chat_id": int(chat_id or 0),
        "reply_msg_id": int(reply_msg_id or 0),
        "target_sender_id": int(sender_id or 0),
        "target_username": str(sender_username or ""),
        "step": "name", "name": "", "need_command": None,
        "command": "", "button_rows": button_rows or [],
        "buttons_msg_id": int(reply_msg_id or 0),
        "selected": [], "mode": "sequence", "delay": 1.0,
        "repeat_count": 1, "repeat_interval": 0.0,
        "schedule": {"kind": "now", "interval": 0,
                     "time": "", "weekdays": []},
        "stop": {"max_runs": 0, "max_minutes": 0,
                 "text_contains": "", "on_missing": "stop"},
        "created_at": int(time.time()),
    }


def wizard_to_clicker(wiz, clicker_id):
    rows = wiz.get("button_rows") or []
    steps = []
    for ri, ci in wiz.get("selected") or []:
        try:
            b = rows[int(ri)][int(ci)]
        except Exception:
            continue
        steps.append({"label": b["text"], "row": int(ri),
                      "col": int(ci), "url": b.get("url") or "",
                      "delay": float(wiz.get("delay") or 0)})
    return {
        "id": str(clicker_id),
        "name": wiz.get("name") or "کلیکر",
        "chat_id": int(wiz.get("chat_id") or 0),
        "target_sender_id": int(wiz.get("target_sender_id") or 0),
        "target_username": wiz.get("target_username") or "",
        "command": wiz.get("command") or "",
        "reply_to_msg_id": int(wiz.get("reply_msg_id") or 0),
        "steps": steps, "mode": wiz.get("mode") or "sequence",
        "repeat": {"count": int(wiz.get("repeat_count") or 1),
                   "interval": float(
                       wiz.get("repeat_interval") or 0)},
        "schedule": dict(wiz.get("schedule") or {"kind": "now"}),
        "stop": dict(wiz.get("stop") or {}),
        "enabled": True, "created_at": int(time.time()),
        "last_run_at": 0, "runs": 0,
    }


def summary_text(c):
    steps = " ← ".join(s.get("label") or "؟"
                        for s in c.get("steps") or []) or "—"
    sched = c.get("schedule") or {}
    kind = sched.get("kind") or "now"
    if kind == "interval":
        when = "هر %s ثانیه" % int(sched.get("interval") or 0)
    elif kind == "daily":
        days = sched.get("weekdays") or []
        when = "ساعت %s%s" % (
            sched.get("time") or "؟",
            (" (" + "، ".join(WEEKDAYS_FA[d] for d in days
                               if 0 <= d < 7) + ")")
            if days and len(days) < 7 else " هر روز")
    else:
        when = "همین حالا / دستی"
    rep = c.get("repeat") or {}
    stop = c.get("stop") or {}
    lines = [
        "<b>🖱 کلیکر «%s»</b>" % html.escape(c.get("name") or ""),
        "دستور: <code>%s</code>" % html.escape(
            c.get("command") or "— (بدون دستور)"),
        "دکمه‌ها: %s" % html.escape(steps),
        "حالت: %s | مکث قبل کلیک: %s ثانیه" % (
            {"single": "تکی", "sequence": "به ترتیب",
             "all": "همه با هم"}.get(c.get("mode"), c.get("mode")),
            c.get("steps", [{}])[0].get("delay", 0)
            if c.get("steps") else 0),
        "تکرار: %s بار%s" % (
            rep.get("count") or 1,
            (" هر %s ثانیه" % int(rep.get("interval") or 0))
            if rep.get("interval") else ""),
        "زمان‌بندی: %s" % when,
    ]
    if stop.get("text_contains"):
        lines.append("توقف وقتی متن «%s» بیاد"
                     % html.escape(stop["text_contains"]))
    if stop.get("max_minutes"):
        lines.append("حداکثر %s دقیقه اجرا"
                     % stop["max_minutes"])
    lines.append("وضعیت: %s | اجراها: %s" % (
        "روشن ✅" if c.get("enabled") else "خاموش ❌",
        c.get("runs") or 0))
    return "\n".join(lines)


def due_clickers(clickers, now_ts, tehran_hhmm, weekday,
                 running_ids=()):
    """Clickers whose schedule fires at this minute/second.
    interval: every N sec since last_run (or creation).
    daily: exact HH:MM + weekday, once per day (last_run guard)."""
    out = []
    running = set(running_ids or ())
    for c in clickers or []:
        if not c.get("enabled") or c.get("id") in running:
            continue
        sched = c.get("schedule") or {}
        kind = sched.get("kind") or "now"
        last = int(c.get("last_run_at") or 0)
        if kind == "interval":
            every = int(sched.get("interval") or 0)
            base = last or int(c.get("created_at") or 0)
            if every >= 5 and now_ts - base >= every:
                out.append(c)
        elif kind == "daily":
            days = sched.get("weekdays") or list(range(7))
            if (sched.get("time") == tehran_hhmm
                    and weekday in days
                    and now_ts - last >= 3600):
                out.append(c)
    return out


def match_saved(clickers, chat_id, sender_id=0, name=""):
    """Saved clickers for «شروع» on a replied message: same chat,
    preferring same target sender, then name match."""
    same_chat = [c for c in clickers or []
                 if int(c.get("chat_id") or 0) == int(chat_id or 0)]
    if name:
        named = [c for c in same_chat
                 if (c.get("name") or "").strip() == name.strip()]
        if named:
            return named
    if sender_id:
        same_sender = [c for c in same_chat
                       if int(c.get("target_sender_id") or 0)
                       == int(sender_id)]
        if same_sender:
            return same_sender
    return same_chat
