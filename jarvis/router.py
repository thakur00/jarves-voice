"""Fast path: common commands are matched with regexes and run instantly, skipping the LLM."""
import re

from . import hindi

WORD_NUMS = {"zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
             "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "a hundred": 100, "max": 100,
             "maximum": 100, "full": 100, "half": 50, "one": 1, "two": 2, "three": 3, "four": 4,
             "five": 5, "fifteen": 15}
NUM = r"(\d{1,3}|" + "|".join(sorted(WORD_NUMS, key=len, reverse=True)) + r")"
UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600}


def _n(s):
    return int(s) if s.isdigit() else WORD_NUMS[s]


def _timer(m):
    total = 0
    for amount, unit in re.findall(r"(\d+|a|an|one|two|three|four|five|ten|fifteen|twenty|thirty)\s*(second|sec|minute|min|hour)s?", m.group(0)):
        n = 1 if amount in ("a", "an") else _n(amount)
        total += n * UNITS[unit]
    return ("set_timer", {"seconds": total}) if total else None


# (pattern, handler) — the handler returns (tool_name, args) or None to fall back to the LLM.
RULES = [
    (r"^(?:what(?:'s| is) the )?time(?: is it)?$|^what time is it$", lambda m: ("system_info", {"what": "time"})),
    (r"^what(?:'s| is) (?:the |today's )?date(?: today)?$|^what day is (?:it|today)$", lambda m: ("system_info", {"what": "date"})),
    (r"^(?:what(?:'s| is) (?:my |the )?)?battery(?: level| status| percentage)?$|^how much battery(?: do i have| is left)?$", lambda m: ("system_info", {"what": "battery"})),
    (r"^(?:set )?(?:the )?volume (?:to |at )?" + NUM + r"(?: ?%| percent)?$", lambda m: ("volume", {"action": "set", "level": _n(m.group(1))})),
    (r"^(?:turn (?:the )?volume up|volume up|louder|increase (?:the )?volume)$", lambda m: ("volume", {"action": "up"})),
    (r"^(?:turn (?:the )?volume down|volume down|quieter|lower (?:the )?volume|decrease (?:the )?volume)$", lambda m: ("volume", {"action": "down"})),
    (r"^mute(?: the)?(?: sound| volume| audio)?$", lambda m: ("volume", {"action": "mute"})),
    (r"^unmute(?: the)?(?: sound| volume| audio)?$", lambda m: ("volume", {"action": "unmute"})),
    (r"^(?:set )?(?:the )?brightness (?:to |at )?" + NUM + r"(?: ?%| percent)?$", lambda m: ("brightness", {"action": "set", "level": _n(m.group(1))})),
    (r"^(?:turn )?(?:the )?brightness (up|down)$|^(?:turn )?(up|down) (?:the )?brightness$",
     lambda m: ("brightness", {"action": m.group(1) or m.group(2)})),
    (r"^turn (on|off) (?:the )?(wi-?fi|bluetooth|dark mode)$|^turn (?:the )?(wi-?fi|bluetooth|dark mode) (on|off)$",
     lambda m: ("toggle_setting", {"setting": (m.group(2) or m.group(3)).replace("-", "").replace(" ", "_"),
                                   "state": m.group(1) or m.group(4)})),
    (r"^(?:pause|stop)(?: the)?(?: music| song| playback)?$", lambda m: ("media_control", {"action": "pause"})),
    (r"^(?:play|resume)(?: the)?(?: music| song| playback)?$", lambda m: ("media_control", {"action": "play"})),
    (r"^(?:next|skip)(?: the)?(?: song| track)?$|^skip (?:this )?(?:song|track)$", lambda m: ("media_control", {"action": "next"})),
    (r"^previous(?: song| track)?$|^go back a (?:song|track)$", lambda m: ("media_control", {"action": "previous"})),
    (r"^what(?:'s| is| song is) (?:this song|playing)$|^what song is (?:this|playing)$", lambda m: ("media_control", {"action": "now_playing"})),
    (r"^lock (?:the |my )?(?:screen|computer|mac|laptop)$", lambda m: ("power", {"action": "lock"})),
    (r"^take a screenshot$|^screenshot$", lambda m: ("screenshot", {})),
    (r"^(?:search|look up) (.+?) on youtube$|^youtube (.+)$", lambda m: ("web_search", {"query": m.group(1) or m.group(2), "site": "youtube"})),
    (r"^(?:google|search (?:google )?for|search google|look up) (.+)$", lambda m: ("web_search", {"query": m.group(1)})),
    (r"^(?:set )?(?:a )?timer (?:for )?.+$|^.+ timer$", _timer),
    (r"^(?:open|go to) ([\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|ai|dev|in|co|edu|gov)(?:/\S*)?)$", lambda m: ("open_url", {"url": m.group(1)})),
    (r"^open (?:my |the )?(desktop|downloads|documents|pictures|movies|music|home)(?: folder)?$", lambda m: ("open_file", {"path": m.group(1)})),
    (r"^(?:open|launch|start|switch to) ([\w .'&+-]{2,40})$", lambda m: ("open_app", {"app": m.group(1)})),
    (r"^(?:close|quit|exit) ([\w .'&+-]{2,40})$", lambda m: ("quit_app", {"app": m.group(1)})),
    (r"^(?:what(?:'s| is) the )?weather(?: like)?(?: today)?(?: in ([\w ]+))?$", lambda m: ("weather", {"city": m.group(1) or ""})),
    (r"^(?:read |what(?:'s| is| are) )?(?:the )?(?:latest |top )?(?:news|headlines)(?: today)?$", lambda m: ("news", {})),
]
COMPILED = [(re.compile(p, re.I), h) for p, h in RULES]

# Phrases that look like "open X" but need more thinking (multi-step, files, etc.) go to the LLM.
LLM_HINTS = re.compile(r"\b(and|then|after|file|files|folder|called|named|my .* (resume|document|project))\b", re.I)


MULTI = re.compile(r"\b(and|then|also|after that)\b", re.I)


def normalize(text):
    t = text.strip().lower()
    t = re.sub(r"^(hey |ok |okay )?jarvis[,.!]?\s*", "", t)
    t = re.sub(r"^(please |could you |can you |would you |will you )+", "", t)
    t = re.sub(r"[.!?]+$", "", t)
    t = re.sub(r",?\s*(please|thanks|thank you)$", "", t)
    return t.strip()


def match(text):
    """Return (tool_name, args) for a simple command, or None."""
    hit = hindi.match(text)
    if hit or hindi.DEVANAGARI.search(text):
        return hit
    t = normalize(text)
    for rx, handler in COMPILED:
        m = rx.match(t)
        if not m:
            continue
        if handler is not _timer and MULTI.search(t):
            return None  # multi-part request: let the LLM split it into several tool calls
        if rx.pattern.startswith("^(?:open|launch") and LLM_HINTS.search(t):
            return None
        return handler(m)
    return None
