"""Windows: reminders, notes, calendar, timers, typing and clipboard.

Windows has no scriptable Reminders/Notes apps, so:
  reminders -> Windows notifications scheduled with Task Scheduler (they appear even if JARVIS is closed;
               JARVIS also says them out loud if it's running), plus a list in Documents\\JARVIS Notes
  notes     -> text files in Documents\\JARVIS Notes
  calendar  -> an event file opened in your calendar app (Outlook / Calendar), ready to save
"""
import datetime as dt
import os
import re
import tempfile
import threading
import uuid

from .. import winapi
from ..utils import day_name, parse_when, say_time
from .registry import ctx, tool


def _notes_dir():
    d = os.path.join(winapi.known_folder("documents"), "JARVIS Notes")
    os.makedirs(d, exist_ok=True)
    return d


def _when_phrase(d):
    today = dt.date.today()
    day = "today" if d.date() == today else "tomorrow" if d.date() == today + dt.timedelta(days=1) else day_name(d)
    return f"{day} at {say_time(d)}"


def _later(when, fn):
    secs = (when - dt.datetime.now()).total_seconds()
    if 0 < secs < 7 * 86400:
        t = threading.Timer(secs, fn)
        t.daemon = True
        t.start()


@tool("Create a reminder (a Windows notification at the due time).",
      {"text": {"type": "string", "description": "what to be reminded about"},
       "due": {"type": "string", "description": "the user's own words for when, e.g. 'in 2 hours', '6pm', 'tomorrow at 9am'"}},
      required=["text"])
def create_reminder(text, due=None):
    when = parse_when(due) if due else None
    if not when:  # the time is sometimes left inside the text: "my meeting tomorrow at 10am"
        when = parse_when(text)
        if when:
            text = re.sub(r"\s*\b(?:at|by|on)?\s*(?:today|tomorrow|tonight)?\s*(?:at\s*)?\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)"
                          r"|\s*\b(?:today|tomorrow|tonight)\b|\s*in \d+ (?:minutes?|hours?)", "", text, flags=re.I).strip() or text
    with open(os.path.join(_notes_dir(), "Reminders.txt"), "a", encoding="utf-8") as f:
        f.write(f"[{when:%Y-%m-%d %H:%M}] {text}\n" if when else f"[ ] {text}\n")
    if when:
        winapi.schedule_notification(when, "JARVIS reminder", text)
        _later(when, lambda: ctx.speak(f"Excuse me, a reminder: {text}."))
        return f"I'll remind you to {text} {_when_phrase(when)}."
    return f"Added a reminder: {text}."


@tool("Create a note (saved as a text file in Documents, JARVIS Notes).",
      {"title": {"type": "string"}, "body": {"type": "string", "description": "note content"}},
      required=["title"])
def create_note(title, body=""):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip()[:80] or "Note"
    path = os.path.join(_notes_dir(), safe + ".txt")
    is_new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8") as f:  # same title again: add to that note
        f.write(f"{title}\n\n{body}\n" if is_new else f"\n{body}\n")
    return f"Saved a note called {title}."


def _ics_time(d):
    return d.strftime("%Y%m%dT%H%M%S")


@tool("Add an event to the calendar app.",
      {"title": {"type": "string"},
       "start": {"type": "string", "description": "the user's own words for when, e.g. 'tomorrow at 3pm', 'friday 10am', or ISO YYYY-MM-DDTHH:MM"},
       "duration_minutes": {"type": "integer", "description": "default 60"}},
      required=["title", "start"])
def create_event(title, start, duration_minutes=60):
    when = parse_when(start)
    if not when:
        return f"I didn't understand the time {start}."
    end = when + dt.timedelta(minutes=int(duration_minutes))
    clean = title.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", " ")
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//JARVIS//EN\r\nBEGIN:VEVENT\r\n"
           f"UID:{uuid.uuid4()}@jarvis\r\nDTSTAMP:{dt.datetime.utcnow():%Y%m%dT%H%M%SZ}\r\n"
           f"DTSTART:{_ics_time(when)}\r\nDTEND:{_ics_time(end)}\r\nSUMMARY:{clean}\r\n"
           "BEGIN:VALARM\r\nTRIGGER:-PT10M\r\nACTION:DISPLAY\r\nDESCRIPTION:Reminder\r\nEND:VALARM\r\n"
           "END:VEVENT\r\nEND:VCALENDAR\r\n")
    path = os.path.join(tempfile.gettempdir(), f"jarvis-event-{uuid.uuid4().hex[:8]}.ics")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(ics)
    os.startfile(path)
    return f"I've opened {title} for {_when_phrase(when)} in your calendar app. Just press Save."


_timers = []


@tool("Set a countdown timer. JARVIS announces when it's done.",
      {"seconds": {"type": "integer", "description": "total seconds, e.g. 300 for five minutes"},
       "label": {"type": "string", "description": "optional name, e.g. pasta"}},
      required=["seconds"])
def set_timer(seconds, label=""):
    seconds = int(seconds)
    if seconds <= 0:
        return "The timer needs a positive duration."
    name = f"{label} timer" if label else "timer"

    def done():
        threading.Thread(target=winapi.notify, args=("JARVIS", f"Your {name} is done"), daemon=True).start()
        ctx.speak(f"Excuse me, your {name} is done.")

    t = threading.Timer(seconds, done)
    t.daemon = True
    t.start()
    _timers.append(t)
    mins, secs = divmod(seconds, 60)
    parts = ([f"{mins} minute{'s' * (mins != 1)}"] if mins else []) + ([f"{secs} second{'s' * (secs != 1)}"] if secs else [])
    return f"{name.capitalize()} set for {' and '.join(parts)}."


@tool("Type text into the currently focused app, as if typed on the keyboard.",
      {"text": {"type": "string"}})
def type_text(text):
    winapi.type_unicode(text)
    return "Typed it."


@tool("Read what is currently on the clipboard.")
def read_clipboard():
    text = winapi.powershell("Get-Clipboard -Raw", timeout=10, check=False)
    if not text:
        return "The clipboard is empty."
    return "Your clipboard says: " + (text[:400] + "..." if len(text) > 400 else text)
