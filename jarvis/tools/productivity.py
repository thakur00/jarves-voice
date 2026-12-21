"""Reminders, notes, calendar, timers, typing and clipboard."""
import datetime as dt
import re
import threading

from ..utils import applescript_date, osascript, parse_when, q, run, say_time
from .registry import ctx, tool


def _when_phrase(d):
    today = dt.date.today()
    day = "today" if d.date() == today else "tomorrow" if d.date() == today + dt.timedelta(days=1) \
        else d.strftime("%A, %B %-d")
    return f"{day} at {say_time(d)}"


@tool("Create a reminder in the Reminders app, optionally with a due time.",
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
    if when:
        script = (applescript_date(when) +
                  f'tell application "Reminders" to tell default list to make new reminder with properties '
                  f'{{name:{q(text)}, due date:theDate, remind me date:theDate}}')
        osascript(script)
        return f"I'll remind you to {text} {_when_phrase(when)}."
    osascript(f'tell application "Reminders" to tell default list to make new reminder with properties {{name:{q(text)}}}')
    return f"Added a reminder: {text}."


@tool("Create a note in the Notes app.",
      {"title": {"type": "string"}, "body": {"type": "string", "description": "note content"}},
      required=["title"])
def create_note(title, body=""):
    html = f"<h1>{title}</h1><div>{body}</div>".replace("\n", "<br>")
    try:
        osascript(f'tell application "Notes" to make new note at default folder of default account '
                  f'with properties {{body:{q(html)}}}')
    except RuntimeError:
        osascript(f'tell application "Notes" to make new note at folder 1 of default account '
                  f'with properties {{body:{q(html)}}}')
    return f"Saved a note called {title}."


@tool("Add an event to the Calendar app.",
      {"title": {"type": "string"},
       "start": {"type": "string", "description": "the user's own words for when, e.g. 'tomorrow at 3pm', 'friday 10am', or ISO YYYY-MM-DDTHH:MM"},
       "duration_minutes": {"type": "integer", "description": "default 60"}},
      required=["title", "start"])
def create_event(title, start, duration_minutes=60):
    when = parse_when(start)
    if not when:
        return f"I didn't understand the time {start}."
    script = (applescript_date(when) +
              'tell application "Calendar"\n'
              'set cal to first calendar whose writable is true\n'
              f'tell cal to make new event with properties {{summary:{q(title)}, start date:theDate, '
              f'end date:theDate + ({int(duration_minutes)} * minutes)}}\n'
              'end tell')
    osascript(script, timeout=40)
    return f"Added {title} to your calendar for {_when_phrase(when)}."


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
        run(["osascript", "-e", f'display notification "Your {name} is done" with title "JARVIS" sound name "Glass"'])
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
    osascript(f'tell application "System Events" to keystroke {q(text)}')
    return "Typed it."


@tool("Read what is currently on the clipboard.")
def read_clipboard():
    text = run(["pbpaste"])
    if not text:
        return "The clipboard is empty."
    return "Your clipboard says: " + (text[:400] + "..." if len(text) > 400 else text)
