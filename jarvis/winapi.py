"""Small Windows helpers used by the Windows tools (PowerShell, folders, notifications, keyboard, radios).

Only imported on Windows. Everything here uses what ships with Windows 10/11; no admin rights needed.
"""
import base64
import ctypes
import os
import subprocess
import uuid
from ctypes import wintypes

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def powershell(script, timeout=20, env=None, check=True):
    """Run a Windows PowerShell 5.1 script (it has the WinRT bridge we need) and return its output.
    Pass user text through env (read with $env:NAME), never by pasting it into the script."""
    full = "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n$ErrorActionPreference = 'Stop'\n" + script
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-EncodedCommand", encode(full)],
                       capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                       env=dict(os.environ, **(env or {})))
    out = p.stdout.decode("utf-8", "replace").strip()
    if check and p.returncode != 0:
        lines = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(lines[0] if lines else "PowerShell failed")
    return out


def encode(script):
    return base64.b64encode(script.encode("utf-16-le")).decode()


def ps_literal(s):
    """A PowerShell single-quoted string literal."""
    return "'" + str(s).replace("'", "''") + "'"


# ---------------------------------------------------------------- folders (handles OneDrive-moved folders)
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


KNOWN = {
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    "music": "4BD8D571-6D19-48D3-BE97-422220080E43",
}


def known_folder(name):
    """Real path of Desktop / Downloads / Documents / Pictures / Videos / Music."""
    u = uuid.UUID(KNOWN[name])
    g = _GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
            return out.value
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)
    return os.path.join(os.path.expanduser("~"), name.capitalize())


# ---------------------------------------------------------------- notifications
TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode(TITLE)) > $null
$t.Item(1).AppendChild($x.CreateTextNode(BODY)) > $null
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def toast_script(title, body):
    return TOAST.replace("TITLE", ps_literal(title)).replace("BODY", ps_literal(body))


def notify(title, body):
    """Show a Windows notification now (never raises)."""
    try:
        powershell(toast_script(title, body), timeout=15)
    except Exception:  # noqa: BLE001
        pass


def schedule_notification(when, title, body):
    """Ask Task Scheduler to show a notification at `when`, even if JARVIS isn't running then."""
    action = "-NoProfile -WindowStyle Hidden -EncodedCommand " + encode(toast_script(title, body))
    name = f"JARVIS reminder {when:%Y-%m-%d %H.%M} {uuid.uuid4().hex[:6]}"
    powershell(f"""
$at = [datetime]::ParseExact({ps_literal(when.strftime('%Y-%m-%d %H:%M'))}, 'yyyy-MM-dd HH:mm', [Globalization.CultureInfo]::InvariantCulture)
$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument {ps_literal(action)}
$t = New-ScheduledTaskTrigger -Once -At $at
$t.EndBoundary = $at.AddHours(1).ToString('s')
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -DeleteExpiredTaskAfter (New-TimeSpan -Seconds 0)
Register-ScheduledTask -TaskName {ps_literal(name)} -Action $a -Trigger $t -Settings $s -Force | Out-Null
""", timeout=30)


# ---------------------------------------------------------------- keyboard
ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


KEYUP, UNICODE, EXTENDED = 0x2, 0x4, 0x1


def _send(events):
    arr = (_INPUT * len(events))(*events)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def _key(vk=0, scan=0, flags=0):
    return _INPUT(type=1, u=_INPUTUNION(ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))


def type_unicode(text):
    """Type any text (Hindi too) into the focused window."""
    for ch in text:
        if ch == "\n":
            _send([_key(0x0D), _key(0x0D, flags=KEYUP)])
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            code = int.from_bytes(units[i:i + 2], "little")
            _send([_key(scan=code, flags=UNICODE), _key(scan=code, flags=UNICODE | KEYUP)])


MEDIA = {"toggle": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}


def press_media(action):
    vk = MEDIA[action]
    _send([_key(vk, flags=EXTENDED), _key(vk, flags=EXTENDED | KEYUP)])


# ---------------------------------------------------------------- Wi-Fi / Bluetooth radios (no admin needed)
RADIO = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $m.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$all = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$r = $all | Where-Object { $_.Kind -eq $env:JARVIS_KIND } | Select-Object -First 1
if (-not $r) { 'none'; exit }
$want = $env:JARVIS_STATE
if ($want -eq 'toggle') { $want = if ($r.State -eq 'On') { 'Off' } else { 'On' } }
if ($want -eq 'get') { [string]$r.State; exit }
Await ($r.SetStateAsync($want)) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$want
"""


def radio(kind, state):
    """kind: WiFi | Bluetooth; state: on | off | toggle. Returns 'On'/'Off', or 'none' if there's no such radio."""
    return powershell(RADIO, timeout=20, env={"JARVIS_KIND": kind, "JARVIS_STATE": state.capitalize()
                                               if state in ("on", "off") else state})
