"""Windows: web search, URLs, music control, weather and news."""
import re
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET

from .. import winapi
from .registry import tool

UA = {"User-Agent": "curl/8"}
OFFLINE = "I can't reach the internet right now, so I can't check that."


def _fetch(url, timeout=5):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


@tool("Open a website URL in the default browser.",
      {"url": {"type": "string", "description": "e.g. github.com or https://example.com"}})
def open_url(url):
    url = url.strip().replace(" dot ", ".").replace(" ", "")
    if not re.match(r"^[a-z]+://", url):
        url = "https://" + url
    webbrowser.open(url)
    site = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
    return f"Opening {site}."


@tool("Search the web on Google or YouTube.",
      {"query": {"type": "string"},
       "site": {"type": "string", "enum": ["google", "youtube"], "description": "default google"}},
      required=["query"])
def web_search(query, site="google"):
    qs = urllib.parse.quote_plus(query)
    webbrowser.open(f"https://www.youtube.com/results?search_query={qs}" if site == "youtube"
                    else f"https://www.google.com/search?q={qs}")
    return f"Searching {'YouTube' if site == 'youtube' else 'Google'} for {query}."


NOW_PLAYING = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $m.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$mgrT = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$mgr = Await ($mgrT::RequestAsync()) $mgrT
$s = $mgr.GetCurrentSession()
if (-not $s) { exit }
$p = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime])
$st = [string]$s.GetPlaybackInfo().PlaybackStatus
"$st`t$($p.Title)`t$($p.Artist)"
"""


def _now_playing():
    """-> (status, title, artist) of whatever app is playing (Spotify, browser, Media Player...), or None."""
    try:
        out = winapi.powershell(NOW_PLAYING, timeout=10)
    except Exception:  # noqa: BLE001
        return None
    parts = out.split("\t")
    return tuple(parts) if len(parts) == 3 and parts[1] else None


@tool("Control music playback (Spotify, browser, Media Player, any app that's playing).",
      {"action": {"type": "string", "enum": ["play", "pause", "toggle", "next", "previous", "now_playing"]}})
def media_control(action):
    info = _now_playing() if action in ("play", "pause", "now_playing") else None
    if action == "now_playing":
        if not info:
            return "Nothing is playing right now."
        return f"Now playing {info[1]}" + (f" by {info[2]}." if info[2] else ".")
    if action in ("play", "pause"):
        playing = bool(info) and info[0] == "Playing"
        if (action == "play") == playing:  # already in the wanted state
            return {"play": "Playing.", "pause": "Paused."}[action]
        winapi.press_media("toggle")
    else:
        winapi.press_media(action)
    return {"play": "Playing.", "pause": "Paused.", "toggle": "Done.", "next": "Next track.",
            "previous": "Previous track."}[action]


@tool("Play a specific song, artist or album (on YouTube, or Spotify if it's installed).",
      {"query": {"type": "string", "description": "song / artist / album name"}})
def play_music(query):
    import winreg

    try:  # Spotify app installed: open its search
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "spotify"))
        webbrowser.open("spotify:search:" + urllib.parse.quote(query))
        return f"I've searched Spotify for {query}."
    except OSError:
        pass
    webbrowser.open(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}")
    return f"Searching YouTube for {query}."


@tool("Get the current weather (needs internet).",
      {"city": {"type": "string", "description": "optional; defaults to current location"}},
      required=[])
def weather(city=""):
    try:
        out = _fetch(f"https://wttr.in/{urllib.parse.quote(city)}?format=%C,+%t,+feels+like+%f,+humidity+%h")
    except Exception:  # noqa: BLE001
        return OFFLINE
    out = out.strip().replace("+", "").replace("°C", " degrees").replace("°F", " degrees")
    return f"Currently in {city or 'your area'}: {out.lower()}."


@tool("Read the top news headlines (needs internet).")
def news():
    try:
        root = ET.fromstring(_fetch("https://news.google.com/rss?hl=en"))
    except Exception:  # noqa: BLE001
        return OFFLINE
    titles = [re.sub(r"\s+-\s+[^-]+$", "", i.findtext("title", "")) for i in root.iter("item")][:5]
    return "Here are the top headlines. " + ". ".join(titles) + "."
