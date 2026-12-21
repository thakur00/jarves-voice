"""Web search, URLs, music control, weather and news."""
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from ..utils import osascript, q, run
from .registry import tool

UA = {"User-Agent": "curl/8"}


def _fetch(url, timeout=5):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


OFFLINE = "I can't reach the internet right now, so I can't check that."


@tool("Open a website URL in the default browser.",
      {"url": {"type": "string", "description": "e.g. github.com or https://example.com"}})
def open_url(url):
    url = url.strip().replace(" dot ", ".").replace(" ", "")
    if not re.match(r"^[a-z]+://", url):
        url = "https://" + url
    run(["open", url], check=True)
    site = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
    return f"Opening {site}."


@tool("Search the web on Google or YouTube.",
      {"query": {"type": "string"},
       "site": {"type": "string", "enum": ["google", "youtube"], "description": "default google"}},
      required=["query"])
def web_search(query, site="google"):
    qs = urllib.parse.quote_plus(query)
    url = (f"https://www.youtube.com/results?search_query={qs}" if site == "youtube"
           else f"https://www.google.com/search?q={qs}")
    run(["open", url], check=True)
    return f"Searching {'YouTube' if site == 'youtube' else 'Google'} for {query}."


def _player():
    """Prefer Spotify if it's running, otherwise Apple Music."""
    try:
        running = osascript('tell application "System Events" to (name of processes) contains "Spotify"')
        return "Spotify" if running == "true" else "Music"
    except RuntimeError:
        return "Music"


@tool("Control music playback in Spotify or Apple Music.",
      {"action": {"type": "string", "enum": ["play", "pause", "toggle", "next", "previous", "now_playing"]}})
def media_control(action):
    app = _player()
    if action == "now_playing":
        try:
            info = osascript(f'tell application {q(app)} to (name of current track) & " by " & (artist of current track)')
            return f"Now playing {info}."
        except RuntimeError:
            return "Nothing is playing right now."
    cmd = {"play": "play", "pause": "pause", "toggle": "playpause", "next": "next track",
           "previous": "previous track"}[action]
    osascript(f"tell application {q(app)} to {cmd}")
    return {"play": "Playing.", "pause": "Paused.", "toggle": "Done.", "next": "Next track.",
            "previous": "Previous track."}[action]


@tool("Play a specific song, artist or album from the Music library (falls back to YouTube).",
      {"query": {"type": "string", "description": "song / artist / album name"}})
def play_music(query):
    try:
        res = osascript(
            f'tell application "Music"\nset r to (search playlist "Library" for {q(query)})\n'
            f'if r is {{}} then return "none"\nplay item 1 of r\n'
            f'return (name of current track) & " by " & (artist of current track)\nend tell')
        if res != "none":
            return f"Playing {res}."
    except RuntimeError:
        pass
    run(["open", f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"])
    return f"I couldn't find {query} in your library, so I've searched YouTube."


@tool("Get the current weather (needs internet).",
      {"city": {"type": "string", "description": "optional; defaults to current location"}},
      required=[])
def weather(city=""):
    try:
        out = _fetch(f"https://wttr.in/{urllib.parse.quote(city)}?format=%C,+%t,+feels+like+%f,+humidity+%h")
    except Exception:
        return OFFLINE
    out = out.strip().replace("+", "").replace("°C", " degrees").replace("°F", " degrees")
    return f"Currently in {city or 'your area'}: {out.lower()}."


@tool("Read the top news headlines (needs internet).")
def news():
    try:
        root = ET.fromstring(_fetch("https://news.google.com/rss?hl=en"))
    except Exception:
        return OFFLINE
    titles = [re.sub(r"\s+-\s+[^-]+$", "", i.findtext("title", "")) for i in root.iter("item")][:5]
    return "Here are the top headlines. " + ". ".join(titles) + "."
