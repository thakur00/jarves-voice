"""The thinking part.

1. Instant matcher (router.py / hindi.py) handles common commands in English, Hindi and Hinglish.
2. Everything else goes to ONE local model (Gemma 3 4B via Ollama), so nothing has to reload:
   - requests that sound like a command get "act" mode: the model may answer with tool JSON;
   - everything else gets "talk" mode: a natural spoken reply.
"""
import argparse
import datetime as dt
import json
import logging
import re
import threading

from . import hindi, phrases, router, tools
from .config import load_config
from .utils import IS_WIN, clock

log = logging.getLogger("jarvis.brain")

PERSONA = """You are Jarvis, a warm, friendly, smart young Indian woman who helps {title_en} with their MacBook.
Talk exactly like a real person chatting with someone they know: relaxed, natural, kind, a little playful.
Sound spoken, not written: now and then use small natural fillers and pauses ("hmm", "oh", "okay so...", "हाँ जी",
"अच्छा", "अरे", "लीजिए") but don't overdo it.
Short spoken replies: at most 2 short sentences. No emojis, lists, markdown, file paths,
transliterations or translations in brackets. Never say you are an AI or a model.
Be correct; if you're not sure about a fact, say so honestly.

LANGUAGE: reply in the language of the user's message.
- English: natural, with contractions. Call the user "{title_en}" now and then.
- Hindi or Hinglish: easy everyday spoken Hindi in Devanagari script (बोलचाल वाली हिंदी, not formal).
  Use feminine verbs for yourself ("मैं बताती हूँ", "मैंने कर दिया"), call the user "आप" (never तुम), sometimes "{title_hi}".
  No pet names.

Actions on the computer are done by a separate system; never claim you did something unless the message
says it was done."""

ACT_PROMPT = """You turn a user's request (English, Hindi or Hinglish) into actions on their computer.
Output JSON: {{"actions": [{{"tool": "<tool name>", "args": {{...}}}}, ...]}} in the order they should happen.
If the request is only a question, a fact, chit-chat, feelings or a joke, output {{"actions": []}}.
Keep names, search queries and texts as the user said them. For reminder/event times copy the user's own words
exactly (e.g. "in 2 hours", "शाम 6 बजे"); never add "today/tomorrow/कल" yourself and never calculate dates. Use run_command only if no other tool fits.

Tools:
{tools}"""
HINDI_TITLES = {"sir": "सर", "madam": "मैडम", "ma'am": "मैडम"}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")

# Words that suggest the user wants an action (otherwise it's conversation)
ACTION = re.compile(
    r"\b(open|close|quit|launch|start|switch|set|turn|increase|decrease|raise|lower|mute|unmute|play|pause|stop|"
    r"skip|next|previous|search|google|look ?up|find|locate|show|create|make|add|new|remind|reminder|note|schedule|"
    r"timer|alarm|run|execute|move|rename|delete|trash|remove|type|write|copy|paste|clipboard|take|screenshot|lock|"
    r"sleep|restart|shut|log ?out|brightness|volume|wi-?fi|bluetooth|dark mode|weather|news|folder|file|kholo|"
    r"band|chalao|lagao|bajao|banao|dhundo|karo|kar do)\b"
    r"|खोल|बंद|चला|बजा|लगा|बना|ढूंढ|खोज|याद दिला|रिमाइंडर|नोट|टाइमर|अलार्म|सर्च|भेज|लिख|मिटा|हटा|डिलीट|"
    r"स्क्रीनशॉट|लॉक|आवाज़|आवाज|ब्राइटनेस|वाईफाई|वाई-फाई|ब्लूटूथ|फ़ोल्डर|फोल्डर|फ़ाइल|फाइल|मौसम|खबर|न्यूज़|चालू|कम कर|बढ़ा",
    re.I)


# Clear questions / chat ("what's new?", "write me a poem", "how are you") skip action planning,
# saving a whole extra model call, unless they name something JARVIS would actually do.
CHAT = re.compile(
    r"^(?:(?:hey|so|okay|ok|jarvis|well)[, ]+)*(?:what|what's|whats|why|how|who|whom|whose|when|where|which|"
    r"is|are|am|was|were|do|does|did|can you tell|could you tell|tell me|explain|describe|define|"
    r"(?:write|compose|make|create) (?:me )?(?:a |an |some )?(?:[\w-]+ ){0,4}(?:poem|story|joke|song|essay|shayari|rhyme|haiku)s?|make me (?:laugh|smile)|"
    r"say something|give me (?:a|an|some) (?:idea|tip|advice|fact|joke|quote)|i (?:am|feel|think|want to talk)|"
    r"kya|kaise|kyun|kaun|kab|kahan|क्या|कैसे|क्यों|कौन|कब|कहाँ|कहां|मुझे बताइए|बताओ)\b", re.I)
STRONG_ACTION = re.compile(
    r"\b(open|close|quit|launch|play|pause|resume|mute|unmute|turn|set|remind|reminder|search|google|look ?up|"
    r"find|locate|create|delete|trash|move|rename|screenshot|lock|run|execute|type|timer|alarm|volume|brightness|"
    r"wi-?fi|bluetooth|dark mode|weather|news|battery|clipboard|folder|file|files|calendar|note|notes|schedule|"
    r"copy|paste|kholo|band|chalao|bajao|lagao)\b"
    r"|खोल|बंद|चला|बजा|लगा|याद दिला|रिमाइंडर|नोट|टाइमर|अलार्म|सर्च|स्क्रीनशॉट|लॉक|आवाज़|आवाज|ब्राइटनेस|"
    r"वाईफाई|वाई-फाई|ब्लूटूथ|फ़ोल्डर|फोल्डर|फ़ाइल|फाइल|मौसम|खबर|न्यूज़|बैटरी", re.I)

TYPE_ASKED = re.compile(r"\b(type|typing|type ?karo)\b|टाइप", re.I)


def wants_action(text):
    if CHAT.match(text.strip()) and not STRONG_ACTION.search(text):
        return False
    return bool(ACTION.search(text))

def _clean_reply(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    if hindi.DEVANAGARI.search(text):
        text = re.sub(r"\([^()\u0900-\u097F]{8,}\)", "", text)  # drop romanised copies "(Namaste sir...)"
        for a, b in (("तुम्हारी", "आपकी"), ("तुम्हारा", "आपका"), ("तुम्हारे", "आपके"), ("तुमसे", "आपसे"), ("तुम्हें", "आपको")):
            text = text.replace(a, b)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = EMOJI.sub("", text)
    text = re.sub(r"[*_#`>|{}\[\]]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_calls(content):
    """Pull tool calls out of the model's reply: one object, a list, or several objects on separate lines."""
    calls, text = [], content or ""
    try:  # structured output: {"actions": [...]}
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("actions"), list):
            text = json.dumps(data["actions"])
    except json.JSONDecodeError:
        pass
    for blob in re.findall(r"\[[^\[\]]*\{.*?\}[^\[\]]*\]|\{(?:[^{}]|\{[^{}]*\})*\}", text, re.S):
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            name = item.get("tool") or item.get("name")
            args = item.get("args", item.get("arguments", {}))
            if name not in tools.TOOLS:
                continue
            if isinstance(args, list):  # positional args -> first parameters
                args = dict(zip(tools.TOOLS[name]["params"], args))
            calls.append((name, args if isinstance(args, dict) else {}))
    return calls


def _tool_list():
    lines = []
    for name, t in tools.TOOLS.items():
        params = []
        for k, v in t["params"].items():
            p = k + ("" if k in t["required"] else " (optional)")
            if "enum" in v:
                p += "=" + "|".join(v["enum"])
            params.append(p)
        lines.append(f"- {name}({', '.join(params)}): {t['description']}")
    return "\n".join(lines)


def _closing(stream):
    """Iterate a model stream and always close it, so an interrupted reply stops generating at once
    instead of keeping the model busy (and the next question waiting)."""
    try:
        yield from stream
    finally:
        close = getattr(stream, "close", None)
        if close:
            close()


class Brain:
    def __init__(self, cfg):
        self.cfg = cfg
        self.llm = cfg["llm"]
        self.title = cfg["assistant"].get("user_title", "sir")
        self.system = PERSONA.format(title_en=self.title, title_hi=HINDI_TITLES.get(self.title, self.title))
        self.act_system = ACT_PROMPT.format(tools=_tool_list())
        self.act_schema = {
            "type": "object", "required": ["actions"],
            "properties": {"actions": {"type": "array", "items": {
                "type": "object", "required": ["tool", "args"],
                "properties": {"tool": {"type": "string", "enum": list(tools.TOOLS)}, "args": {"type": "object"}}}}}}
        self.history = []
        self.cancel = threading.Event()  # set by main.py when the user interrupts
        import ollama  # address: config llm.host, else OLLAMA_HOST, else localhost (also where Docker publishes it)
        self.client = ollama.Client(host=self.llm.get("host") or None)

    def warm(self):
        """Load the model into memory (and cache the chat prompt) before the first question, so it
        doesn't cost ~10 s of loading then. Safe to call in a background thread."""
        try:
            self.client.chat(model=self.llm["model"], keep_alive=self.llm.get("keep_alive", "30m"),
                             messages=[{"role": "system", "content": self.system}, {"role": "user", "content": "hi"}],
                             options={"num_ctx": 4096, "num_predict": 1})
            log.info("brain warmed up")
        except Exception as e:  # noqa: BLE001
            log.warning("brain warm-up failed: %s", e)

    def _remember(self, user, reply):
        self.history += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        self.history = self.history[-2 * self.llm.get("history_turns", 6):]

    def handle(self, text):
        """Turn a spoken request into actions + a spoken reply (whole reply at once)."""
        return " ".join(self.respond(text))

    def respond(self, text):
        """Like handle(), but yields the reply in pieces as soon as each is ready, so speaking can start
        while the model is still writing the rest."""
        lang = "hi" if hindi.DEVANAGARI.search(text) or hindi.match(text) else "en"
        self.cancel.clear()
        said = []
        try:
            fast = router.match(text)
            if fast:
                name, args = fast
                log.info("fast path: %s %s", name, args)
                pieces = [phrases.humanize(tools.call(name, args), lang)]
            elif wants_action(text):
                pieces = self._act(text, lang)
            else:
                pieces = self._talk(text, lang)
            try:
                for piece in pieces:
                    said.append(piece)
                    yield piece
            finally:
                if hasattr(pieces, "close"):
                    pieces.close()  # stopped early (interrupted): end the model's stream now
        finally:
            if said:
                self._remember(text, " ".join(said))

    # ------------------------------------------------------------ model calls
    def _talk(self, text, lang, facts=()):
        """Stream a spoken reply: the first sentence as soon as it's written, then the rest in one piece."""
        hint = "Just talk."
        if facts:
            hint += " Answer using this information from the computer: " + " | ".join(facts)
        hint += " Reply in easy spoken Hindi (Devanagari)." if lang == "hi" else " Reply in English."
        now = dt.datetime.now()
        now = f"{now:%A %d %B %Y}, {clock(now)}"
        msgs = [{"role": "system", "content": self.system}] + self.history
        msgs.append({"role": "user", "content": f"{text}\n\n[{now}. {hint}]"})
        sent_any = False
        try:
            stream = self.client.chat(model=self.llm["model"], messages=msgs, stream=True,
                                 keep_alive=self.llm.get("keep_alive", "30m"),
                                 options={"temperature": self.llm.get("temperature", 0.4), "num_ctx": 4096,
                                          "num_predict": 120})
            buf, first_done = "", False
            for part in _closing(stream):
                if self.cancel.is_set():  # interrupted: stop writing right away, keep only what was said
                    return
                buf += part.message.content or ""
                if not first_done:
                    m = re.match(r"(.{12,}?[.!?।])\s", buf, re.S)
                    if m:
                        first_done = True
                        piece, buf = _clean_reply(m.group(1)), buf[m.end():]
                        if piece:
                            sent_any = True
                            yield piece
            rest = _clean_reply(buf)
            if rest:
                sent_any = True
                yield rest
        except Exception as e:  # noqa: BLE001
            if not sent_any:
                yield self._offline(e, lang)
            return
        if not sent_any:
            yield self._sorry(lang)

    def _plan(self, text):
        """Ask the model which tools to run. Structured output guarantees valid JSON in our format."""
        msgs = [{"role": "system", "content": self.act_system}]
        last = [m for m in self.history if m["role"] == "user"][-1:]  # context for "close it", "do that again"
        if last:
            msgs.append({"role": "user", "content": "(previous request, for context only) " + last[0]["content"]})
            msgs.append({"role": "assistant", "content": '{"actions": []}'})
        msgs.append({"role": "user", "content": text})
        r = self.client.chat(model=self.llm["model"], messages=msgs, format=self.act_schema,
                        keep_alive=self.llm.get("keep_alive", "30m"),
                        options={"temperature": 0, "num_ctx": 4096, "num_predict": 250})
        return _parse_calls(r.message.content)

    def _act(self, text, lang):
        """Generator: run the planned actions, then yield what to say."""
        try:
            calls = self._plan(text)
        except Exception as e:  # noqa: BLE001
            yield self._offline(e, lang)
            return
        log.info("plan: %s", calls)
        if not calls:
            yield from self._talk(text, lang)
            return
        spoken, facts = [], []
        for name, args in calls[:4]:
            if name == "type_text" and not TYPE_ASKED.search(text):
                # never type into the user's apps unless they asked for typing: say it instead
                if args.get("text"):
                    spoken.append(str(args["text"]))
                continue
            result = tools.call(name, args)
            if result.startswith("Cancelled"):  # the user said no: stop, never retry
                yield phrases.humanize("Cancelled.", lang)
                return
            if tools.returns_data(name):
                facts.append(result)
                continue
            nice = phrases.humanize(result, lang)
            if lang == "hi" and not hindi.DEVANAGARI.search(nice):
                facts.append(result)  # no ready-made Hindi phrase: let the model say it
            else:
                spoken.append(nice)
        if spoken:
            yield " ".join(spoken)
        if facts:
            yield from self._talk(text, lang, facts)
        elif not spoken:
            yield self._sorry(lang)

    @staticmethod
    def _sorry(lang):
        return "माफ़ कीजिए, मैं ठीक से समझ नहीं पाई। एक बार फिर बोलिए?" if lang == "hi" else \
            "Sorry, I didn't quite get that. Could you say it again?"

    @staticmethod
    def _offline(err, lang):
        log.error("ollama failed: %s", err)
        if "connect" in str(err).lower():
            if IS_WIN:
                return "My thinking engine isn't running. Please start Docker Desktop, then run: docker compose up -d."
            return "My thinking engine isn't running. Please start Ollama with: brew services start ollama."
        return "माफ़ कीजिए, कुछ गड़बड़ हो गई।" if lang == "hi" else "Sorry, something went wrong while thinking."


def main():
    ap = argparse.ArgumentParser(description="Test the brain with typed text (no microphone).")
    ap.add_argument("--text", required=True)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    print("JARVIS:", Brain(load_config()).handle(args.text))


if __name__ == "__main__":
    main()
