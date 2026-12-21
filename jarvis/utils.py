import datetime as dt
import re
import subprocess
import sys

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def clock(d):
    """'6:05 PM' (no leading zero, works on every OS)."""
    return d.strftime("%I:%M %p").lstrip("0")


def day_name(d, year=False):
    """'Monday, December 21' (+ ', 2026')."""
    return f"{d:%A, %B} {d.day}" + (f", {d.year}" if year else "")


def run(cmd, timeout=15, check=False, input=None):
    """Run a command (list) and return its stripped stdout. Raises on failure if check=True."""
    extra = {"creationflags": 0x08000000} if IS_WIN else {}  # CREATE_NO_WINDOW: no console flashing up
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input,
                       encoding="utf-8", errors="replace", **extra)
    if check and p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip() or f"{cmd[0]} failed")
    return p.stdout.strip()


def osascript(script, timeout=20):
    """Run AppleScript and return its output. Raises RuntimeError with the AppleScript error."""
    return run(["osascript", "-e", script], timeout=timeout, check=True)


def q(s):
    """Quote a Python string as an AppleScript string literal."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def applescript_date(d, var="theDate"):
    """AppleScript lines that build a date variable without locale-dependent parsing."""
    return (
        f"set {var} to current date\n"
        f"set day of {var} to 1\n"
        f"set year of {var} to {d.year}\n"
        f"set month of {var} to {d.month}\n"
        f"set day of {var} to {d.day}\n"
        f"set hours of {var} to {d.hour}\n"
        f"set minutes of {var} to {d.minute}\n"
        f"set seconds of {var} to 0\n"
    )


_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?\b", re.I)
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _hindi_to_english(s):
    """Rewrite Hindi / Hinglish time words ('कल शाम 6 बजे', 'do ghante mein') into English ones."""
    s = s.translate(_DEVA_DIGITS)
    s = re.sub(r"परसों|parson", " dayaftertomorrow ", s)
    s = re.sub(r"(?<![\w\u0900-\u097F])(कल|kal)(?![\w\u0900-\u097F])", " tomorrow ", s)
    s = re.sub(r"आज|\baaj\b", " today ", s)
    s = re.sub(r"(\d+)\s*(घंटे|घंटा|ghante|ghanta)\s*(में|बाद|mein|baad)?", r" in \1 hours ", s)
    s = re.sub(r"(\d+)\s*(मिनट|minute|min)\s*(में|बाद|mein|baad)", r" in \1 minutes ", s)
    pm = re.search(r"शाम|रात|दोपहर|shaam|sham|raat|dopahar", s)
    am = re.search(r"सुबह|subah", s)
    suffix = "pm" if pm else "am" if am else ""
    if re.search(r"\d+\s*(बजे|baje)", s):
        s = re.sub(r"(\d+)(?::(\d+))?\s*(बजे|baje)", lambda m: f" {m.group(1)}:{m.group(2) or '00'}{suffix} ", s)
    return s


def parse_when(text, now=None):
    """Parse ISO ('2026-12-21T18:00') or simple natural phrases ('6pm', 'in 10 minutes',
    'tomorrow at 9am', 'noon', 'कल शाम 6 बजे', '2 घंटे में'). Returns a datetime or None."""
    if not text:
        return None
    now = now or dt.datetime.now()
    s = _hindi_to_english(str(text).strip().lower())
    try:
        return dt.datetime.fromisoformat(s.replace("z", ""))
    except ValueError:
        pass
    m = re.search(r"in\s+(\d+|an?|one)\s*(second|sec|minute|min|hour|hr|day)s?", s)
    if m:
        n = 1 if m.group(1) in ("a", "an", "one") else int(m.group(1))
        unit = m.group(2)
        delta = {"s": dt.timedelta(seconds=n), "m": dt.timedelta(minutes=n),
                 "h": dt.timedelta(hours=n), "d": dt.timedelta(days=n)}[unit[0]]
        return now + delta
    day = now.date()
    explicit_day = False
    if "dayaftertomorrow" in s:
        day, explicit_day = day + dt.timedelta(days=2), True
    elif "tomorrow" in s:
        day, explicit_day = day + dt.timedelta(days=1), True
    elif "today" in s or "tonight" in s:
        explicit_day = True
    else:
        for i, name in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")):
            if name in s or re.search(rf"\b{name[:3]}\b", s):
                ahead = (i - now.weekday()) % 7 or 7  # "friday" on a friday means next week
                day, explicit_day = day + dt.timedelta(days=ahead), True
                break
    hour = minute = None
    if "noon" in s:
        hour, minute = 12, 0
    elif "midnight" in s:
        hour, minute = 0, 0
    else:
        for tm in _TIME_RE.finditer(s):
            h, mi, ap = int(tm.group(1)), int(tm.group(2) or 0), tm.group(3)
            if not ap and not tm.group(2):
                continue  # bare number, not a time
            if ap and ap.startswith("p") and h < 12:
                h += 12
            if ap and ap.startswith("a") and h == 12:
                h = 0
            if h < 24 and mi < 60:
                hour, minute = h, mi
                break
    if hour is None:
        if explicit_day:
            hour, minute = 9, 0
        else:
            return None
    result = dt.datetime.combine(day, dt.time(hour, minute))
    if result < now and not explicit_day:
        result += dt.timedelta(days=1)
    return result


def say_time(d):
    return clock(d).replace(":00 ", " ")
