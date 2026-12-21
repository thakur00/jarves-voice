"""Apps, volume, brightness, Wi-Fi, Bluetooth, dark mode, power, screenshots, system info."""
import datetime as dt
import difflib
import glob
import os
import re
import shutil
import subprocess

from ..utils import osascript, q, run
from .registry import ctx, tool

APP_ALIASES = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code", "visual studio": "Visual Studio Code", "code": "Visual Studio Code",
    "settings": "System Settings", "system preferences": "System Settings", "preferences": "System Settings",
    "music": "Music", "apple music": "Music", "email": "Mail", "imessage": "Messages",
    "finder": "Finder", "zoom": "zoom.us", "teams": "Microsoft Teams", "word": "Microsoft Word",
    "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint", "brave": "Brave Browser",
    "quicktime": "QuickTime Player", "iterm": "iTerm", "whatsapp": "WhatsApp", "app store": "App Store",
    "facetime": "FaceTime", "text edit": "TextEdit", "activity": "Activity Monitor",
}
APP_DIRS = ["/Applications", "/Applications/Utilities", "/System/Applications",
            "/System/Applications/Utilities", os.path.expanduser("~/Applications")]


def _installed_apps():
    apps = {}
    for d in APP_DIRS:
        for p in glob.glob(os.path.join(d, "*.app")):
            name = os.path.basename(p)[:-4]
            apps[name.lower()] = name
    return apps


def _normalize(spoken):
    s = spoken.strip().lower().rstrip(".!?")
    s = re.sub(r"^(the|my)\s+", "", s)
    return re.sub(r"\s+(app|application|browser)$", "", s).strip()


def _match(s, apps):
    if s in apps:
        return apps[s]
    for low, name in apps.items():
        if low.startswith(s):
            return name
    m = difflib.get_close_matches(s, list(apps), n=1, cutoff=0.6)
    if m:
        return apps[m[0]]
    for low, name in apps.items():
        if s in low:
            return name
    return None


def resolve_app(spoken):
    from ..hindi import app_name  # Devanagari names, e.g. "क्रोम" -> chrome

    s = _normalize(app_name(spoken.strip()))
    if s in APP_ALIASES:
        return APP_ALIASES[s]
    return _match(s, _installed_apps())


# ---------------------------------------------------------------- apps

@tool("Open, launch or switch to an application on the Mac.",
      {"app": {"type": "string", "description": "Application name, e.g. Safari, Chrome, Spotify, Notes"}})
def open_app(app):
    name = resolve_app(app)
    if not name:
        return f"I couldn't find an application called {app}."
    run(["open", "-a", name], check=True)
    return f"Opening {name}."


@tool("Quit / close a running application.",
      {"app": {"type": "string", "description": "Application name"}})
def quit_app(app):
    name = resolve_app(app)
    if not name:
        return f"I couldn't find an application called {app}."
    # `is running` never launches the app; macOS still asks to save unsaved work.
    res = osascript(f"if application {q(name)} is running then\ntell application {q(name)} to quit\nreturn \"ok\"\nend if\nreturn \"no\"")
    return f"Closing {name}." if res == "ok" else f"{name} isn't running."


# ---------------------------------------------------------------- sound & display

@tool("Control the speaker volume.",
      {"action": {"type": "string", "enum": ["set", "up", "down", "mute", "unmute", "get"]},
       "level": {"type": "integer", "description": "0-100, only for action=set"}},
      required=["action"])
def volume(action, level=None):
    cur = int(osascript("output volume of (get volume settings)") or 50)
    if action == "get":
        return f"Volume is at {cur} percent."
    if action == "mute":
        osascript("set volume output muted true")
        return "Muted."
    if action == "unmute":
        osascript("set volume output muted false")
        return "Sound is back on."
    if action == "up":
        level = min(100, cur + 15)
    elif action == "down":
        level = max(0, cur - 15)
    if level is None:
        return "What volume level would you like?"
    level = max(0, min(100, int(level)))
    osascript(f"set volume output muted false\nset volume output volume {level}")
    return f"Volume set to {level} percent."


def _brightness_keys(key_code, times):
    osascript(f'tell application "System Events"\nrepeat {times} times\nkey code {key_code}\nend repeat\nend tell')


@tool("Control screen brightness.",
      {"action": {"type": "string", "enum": ["set", "up", "down"]},
       "level": {"type": "integer", "description": "0-100, only for action=set"}},
      required=["action"])
def brightness(action, level=None):
    if action in ("up", "down"):
        _brightness_keys(144 if action == "up" else 145, 3)
        return f"Brightness turned {action}."
    if level is None:
        return "What brightness level would you like?"
    level = max(0, min(100, int(level)))
    if shutil.which("brightness"):
        p = subprocess.run(["brightness", str(level / 100)], capture_output=True, text=True)
        if p.returncode == 0 and "failed" not in (p.stderr + p.stdout).lower():
            return f"Brightness set to {level} percent."
    # Fallback for Apple Silicon built-in displays: 16 brightness steps via the keyboard keys
    _brightness_keys(145, 16)
    if level:
        _brightness_keys(144, round(level / 100 * 16))
    return f"Brightness set to about {level} percent."


# ---------------------------------------------------------------- connectivity & appearance

def _wifi_device():
    out = run(["networksetup", "-listallhardwareports"])
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\w+)", out)
    return m.group(1) if m else "en0"


@tool("Turn Wi-Fi, Bluetooth or dark mode on or off.",
      {"setting": {"type": "string", "enum": ["wifi", "bluetooth", "dark_mode"]},
       "state": {"type": "string", "enum": ["on", "off", "toggle"]}})
def toggle_setting(setting, state):
    setting = setting.replace("-", "").replace(" ", "_")
    if setting in ("wifi", "wi_fi"):
        dev = _wifi_device()
        if state == "toggle":
            state = "off" if "On" in run(["networksetup", "-getairportpower", dev]) else "on"
        run(["networksetup", "-setairportpower", dev, state], check=True)
        return f"Wi-Fi turned {state}."
    if setting == "bluetooth":
        if not shutil.which("blueutil"):
            return "I need the blueutil tool to control Bluetooth. Install it with brew install blueutil."
        if state == "toggle":
            state = "off" if run(["blueutil", "-p"]) == "1" else "on"
        run(["blueutil", "-p", "1" if state == "on" else "0"], check=True)
        return f"Bluetooth turned {state}."
    if setting in ("dark_mode", "darkmode", "dark"):
        val = {"on": "true", "off": "false", "toggle": "not dark mode"}[state]
        osascript(f'tell application "System Events" to tell appearance preferences to set dark mode to {val}')
        return "Appearance updated." if state == "toggle" else f"Dark mode {state}."
    return f"I can't change {setting} yet."


# ---------------------------------------------------------------- power & screen

@tool("Lock the screen, sleep, restart, shut down or log out of the Mac.",
      {"action": {"type": "string", "enum": ["lock", "sleep", "restart", "shutdown", "logout"]}})
def power(action):
    if action == "lock":
        osascript('tell application "System Events" to keystroke "q" using {control down, command down}')
        return "Locking the screen."
    if not ctx.confirm(f"Are you sure you want me to {action.replace('shutdown', 'shut down')} the computer?"):
        return "Cancelled."
    if action == "sleep":
        run(["pmset", "sleepnow"])
        return "Going to sleep."
    verb = {"restart": "restart", "shutdown": "shut down", "logout": "log out"}[action]
    osascript(f'tell application "System Events" to {verb}')
    return f"Initiating {verb}."


@tool("Take a screenshot and save it on the Desktop.")
def screenshot():
    path = os.path.expanduser(f"~/Desktop/Jarvis Screenshot {dt.datetime.now():%Y-%m-%d at %H.%M.%S}.png")
    run(["screencapture", "-x", path], check=True)
    return "Screenshot saved to your desktop."


# ---------------------------------------------------------------- information

@tool("Get the current time, date, battery level, IP address or free disk space.",
      {"what": {"type": "string", "enum": ["time", "date", "battery", "ip", "storage"]}})
def system_info(what):
    now = dt.datetime.now()
    if what == "time":
        return f"It's {now:%-I:%M %p}."
    if what == "date":
        return f"Today is {now:%A, %B %-d, %Y}."
    if what == "battery":
        out = run(["pmset", "-g", "batt"])
        m = re.search(r"(\d+)%;\s*([\w ]+);", out)
        if not m:
            return "I couldn't read the battery."
        status = m.group(2).strip()
        extra = " and charging" if status == "charging" else (" on battery power" if status == "discharging" else "")
        return f"Battery is at {m.group(1)} percent{extra}."
    if what == "ip":
        ip = run(["ipconfig", "getifaddr", _wifi_device()])
        return f"Your local IP address is {ip}." if ip else "You're not connected to a network."
    if what == "storage":
        total, used, free = shutil.disk_usage("/")
        return f"You have {free // 2**30} gigabytes free out of {total // 2**30}."
    return "I don't know that one."
