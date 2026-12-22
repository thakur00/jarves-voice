"""Windows: apps, volume, brightness, Wi-Fi, Bluetooth, dark mode, power, screenshots, system info.
Same tool names and result sentences as the macOS version, so the brain and phrases work unchanged."""
import ctypes
import datetime as dt
import difflib
import os
import re
import shutil
import socket
import subprocess
import time

from .. import winapi
from ..utils import clock, day_name
from .registry import ctx, tool

# spoken name -> name as it appears in the Start menu
APP_ALIASES = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "edge": "Microsoft Edge",
    "microsoft edge": "Microsoft Edge", "browser": "Microsoft Edge", "safari": "Microsoft Edge",
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "visual studio": "Visual Studio Code",
    "code": "Visual Studio Code", "word": "Word", "excel": "Excel", "powerpoint": "PowerPoint",
    "outlook": "Outlook", "email": "Outlook", "mail": "Outlook", "teams": "Microsoft Teams",
    "brave": "Brave", "store": "Microsoft Store", "app store": "Microsoft Store", "whatsapp": "WhatsApp",
    "calculator": "Calculator", "notepad": "Notepad", "paint": "Paint", "camera": "Camera", "photos": "Photos",
    "terminal": "Terminal", "command prompt": "Command Prompt", "cmd": "Command Prompt",
    "text edit": "Notepad", "textedit": "Notepad", "music": "Media Player", "media player": "Media Player",
    "activity": "Task Manager", "activity monitor": "Task Manager",
}
# names Windows opens with a command instead of a Start-menu entry
SPECIAL = {
    "settings": ("ms-settings:", "Settings"), "system settings": ("ms-settings:", "Settings"),
    "system preferences": ("ms-settings:", "Settings"), "preferences": ("ms-settings:", "Settings"),
    "file explorer": ("explorer.exe", "File Explorer"), "explorer": ("explorer.exe", "File Explorer"),
    "files": ("explorer.exe", "File Explorer"), "finder": ("explorer.exe", "File Explorer"),
    "task manager": ("taskmgr.exe", "Task Manager"), "control panel": ("control.exe", "Control Panel"),
}
# Start-menu name (lower) -> process name, for closing apps
PROCESS = {
    "google chrome": "chrome", "microsoft edge": "msedge", "visual studio code": "Code", "word": "WINWORD",
    "excel": "EXCEL", "powerpoint": "POWERPNT", "outlook": "OUTLOOK", "microsoft teams": "ms-teams",
    "brave": "brave", "calculator": "CalculatorApp", "notepad": "Notepad", "paint": "mspaint",
    "spotify": "Spotify", "whatsapp": "WhatsApp", "task manager": "Taskmgr", "terminal": "WindowsTerminal",
    "command prompt": "cmd", "media player": "Microsoft.Media.Player", "firefox": "firefox", "vlc": "vlc",
    "settings": "SystemSettings", "camera": "WindowsCamera", "photos": "Photos", "slack": "slack",
    "discord": "Discord", "zoom": "Zoom", "telegram": "Telegram",
}
NEVER_CLOSE = {"explorer", "file explorer", "python", "pythonw", "powershell", "jarvis"}

_apps = {"at": 0.0, "list": {}}


def _installed_apps():
    """Every app in the Start menu (desktop programs and Store apps): {lower name: (name, AppID)}."""
    if time.time() - _apps["at"] > 600 or not _apps["list"]:
        out = winapi.powershell("Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }", timeout=20)
        apps = {}
        for line in out.splitlines():
            name, _, appid = line.partition("\t")
            if name and appid and not re.search(r"uninstall|readme|help|documentation", name, re.I):
                apps.setdefault(name.lower(), (name, appid))
        _apps.update(at=time.time(), list=apps)
    return _apps["list"]


def _normalize(spoken):
    s = spoken.strip().lower().rstrip(".!?")
    s = re.sub(r"^(the|my)\s+", "", s)
    return re.sub(r"\s+(app|application)$", "", s).strip()


def _match(s, apps):
    if s in apps:
        return apps[s]
    for low, v in apps.items():
        if low.startswith(s):
            return v
    m = difflib.get_close_matches(s, list(apps), n=1, cutoff=0.6)
    if m:
        return apps[m[0]]
    for low, v in apps.items():
        if s in low:
            return v
    return None


def resolve_app(spoken):
    """-> ("Display Name", target) where target is an AppID, or a command for SPECIAL apps. None if unknown."""
    from ..hindi import app_name  # Devanagari names, e.g. "क्रोम" -> chrome

    s = _normalize(app_name(spoken.strip()))
    if s in SPECIAL:
        cmd, name = SPECIAL[s]
        return name, cmd
    apps = _installed_apps()
    hit = _match(APP_ALIASES.get(s, s).lower(), apps) or _match(s, apps)
    return hit


# ---------------------------------------------------------------- apps

@tool("Open, launch or switch to an application on the computer.",
      {"app": {"type": "string", "description": "Application name, e.g. Chrome, Spotify, Notepad, Settings"}})
def open_app(app):
    hit = resolve_app(app)
    if not hit:
        return f"I couldn't find an application called {app}."
    name, target = hit
    if target in {cmd for cmd, _ in SPECIAL.values()}:  # Settings, File Explorer, Task Manager...
        os.startfile(target)
    else:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"], creationflags=winapi.NO_WINDOW)
    return f"Opening {name}."


def _processes():
    import psutil

    found = {}
    for p in psutil.process_iter(["name"]):
        n = (p.info["name"] or "")
        if n.lower().endswith(".exe"):
            found.setdefault(n[:-4].lower(), n)
    return found


@tool("Quit / close a running application.",
      {"app": {"type": "string", "description": "Application name"}})
def quit_app(app):
    s = _normalize(app)
    hit = resolve_app(app)
    name = hit[0] if hit else app.strip()
    if s in NEVER_CLOSE or name.lower() in NEVER_CLOSE:
        return f"For safety I won't close {name}."
    running = _processes()
    want = PROCESS.get(name.lower(), PROCESS.get(s, "")).lower()
    proc = running.get(want) if want else None
    if not proc:  # guess from the process names that are running
        for key in (s.replace(" ", ""), name.lower().replace(" ", "")):
            m = difflib.get_close_matches(key, list(running), n=1, cutoff=0.75)
            if m and m[0] not in NEVER_CLOSE:
                proc = running[m[0]]
                break
    if not proc:
        return f"{name} isn't running."
    # without /F Windows asks the app to close politely, so it can still offer to save your work
    subprocess.run(["taskkill", "/IM", proc], capture_output=True, creationflags=winapi.NO_WINDOW)
    return f"Closing {name}."


# ---------------------------------------------------------------- sound & display

def _speakers():
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()
    dev = AudioUtilities.GetSpeakers()
    if hasattr(dev, "EndpointVolume"):  # pycaw 2024+
        return dev.EndpointVolume
    iface = dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
    return ctypes.cast(iface, ctypes.POINTER(IAudioEndpointVolume))


@tool("Control the speaker volume.",
      {"action": {"type": "string", "enum": ["set", "up", "down", "mute", "unmute", "get"]},
       "level": {"type": "integer", "description": "0-100, only for action=set"}},
      required=["action"])
def volume(action, level=None):
    ep = _speakers()
    cur = round(ep.GetMasterVolumeLevelScalar() * 100)
    if action == "get":
        return f"Volume is at {cur} percent."
    if action == "mute":
        ep.SetMute(1, None)
        return "Muted."
    if action == "unmute":
        ep.SetMute(0, None)
        return "Sound is back on."
    if action == "up":
        level = min(100, cur + 15)
    elif action == "down":
        level = max(0, cur - 15)
    if level is None:
        return "What volume level would you like?"
    level = max(0, min(100, int(level)))
    ep.SetMute(0, None)
    ep.SetMasterVolumeLevelScalar(level / 100, None)
    return f"Volume set to {level} percent."


@tool("Control screen brightness.",
      {"action": {"type": "string", "enum": ["set", "up", "down"]},
       "level": {"type": "integer", "description": "0-100, only for action=set"}},
      required=["action"])
def brightness(action, level=None):
    import screen_brightness_control as sbc

    try:
        cur = sbc.get_brightness(display=0)[0]
        if action in ("up", "down"):
            sbc.set_brightness(min(100, cur + 20) if action == "up" else max(0, cur - 20), display=0)
            return f"Brightness turned {action}."
        if level is None:
            return "What brightness level would you like?"
        level = max(0, min(100, int(level)))
        sbc.set_brightness(level, display=0)
    except Exception:  # noqa: BLE001 — desktop monitors often don't allow it
        return "I can't change the brightness of this screen from Windows."
    return f"Brightness set to {level} percent."


# ---------------------------------------------------------------- connectivity & appearance

def _set_dark(dark):
    import winreg

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                         r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0,
                         winreg.KEY_READ | winreg.KEY_SET_VALUE)
    if dark is None:  # toggle
        dark = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 1
    for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
        winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if dark else 1)
    winreg.CloseKey(key)
    # tell open windows to repaint in the new theme
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "ImmersiveColorSet", 0x2, 200, None)
    return dark


@tool("Turn Wi-Fi, Bluetooth or dark mode on or off.",
      {"setting": {"type": "string", "enum": ["wifi", "bluetooth", "dark_mode"]},
       "state": {"type": "string", "enum": ["on", "off", "toggle"]}})
def toggle_setting(setting, state):
    setting = setting.replace("-", "").replace(" ", "_")
    if setting in ("wifi", "wi_fi", "bluetooth"):
        kind, label = ("WiFi", "Wi-Fi") if setting != "bluetooth" else ("Bluetooth", "Bluetooth")
        res = winapi.radio(kind, state)
        if res == "none":
            return f"This computer doesn't seem to have {label}."
        return f"{label} turned {res.lower()}."
    if setting in ("dark_mode", "darkmode", "dark"):
        dark = _set_dark({"on": True, "off": False}.get(state))
        return f"Dark mode {'on' if dark else 'off'}."
    return f"I can't change {setting} yet."


# ---------------------------------------------------------------- power & screen

@tool("Lock the screen, sleep, restart, shut down or log out of the computer.",
      {"action": {"type": "string", "enum": ["lock", "sleep", "restart", "shutdown", "logout"]}})
def power(action):
    if action == "lock":
        ctypes.windll.user32.LockWorkStation()
        return "Locking the screen."
    if not ctx.confirm(f"Are you sure you want me to {action.replace('shutdown', 'shut down')} the computer?"):
        return "Cancelled."
    if action == "sleep":
        ctypes.windll.powrprof.SetSuspendState(False, True, False)
        return "Going to sleep."
    flag, verb = {"restart": ("/r", "restart"), "shutdown": ("/s", "shut down"), "logout": ("/l", "log out")}[action]
    subprocess.Popen(["shutdown", flag] + ([] if flag == "/l" else ["/t", "3"]), creationflags=winapi.NO_WINDOW)
    return f"Initiating {verb}."


@tool("Take a screenshot and save it on the Desktop.")
def screenshot():
    from PIL import ImageGrab

    path = os.path.join(winapi.known_folder("desktop"), f"Jarvis Screenshot {dt.datetime.now():%Y-%m-%d at %H.%M.%S}.png")
    ImageGrab.grab(all_screens=True).save(path)
    return "Screenshot saved to your desktop."


# ---------------------------------------------------------------- information

def _local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # sends nothing; just picks the outgoing network
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


@tool("Get the current time, date, battery level, IP address or free disk space.",
      {"what": {"type": "string", "enum": ["time", "date", "battery", "ip", "storage"]}})
def system_info(what):
    now = dt.datetime.now()
    if what == "time":
        return f"It's {clock(now)}."
    if what == "date":
        return f"Today is {day_name(now, year=True)}."
    if what == "battery":
        import psutil

        b = psutil.sensors_battery()
        if b is None:
            return "This computer doesn't have a battery."
        extra = " and charging" if b.power_plugged and b.percent < 100 else ("" if b.power_plugged else " on battery power")
        return f"Battery is at {round(b.percent)} percent{extra}."
    if what == "ip":
        ip = _local_ip()
        return f"Your local IP address is {ip}." if ip and not ip.startswith("127.") else "You're not connected to a network."
    if what == "storage":
        total, used, free = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
        return f"You have {free // 2**30} gigabytes free out of {total // 2**30}."
    return "I don't know that one."
