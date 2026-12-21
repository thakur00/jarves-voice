"""Tool registry: every laptop ability is a plain Python function exposed to the LLM."""
import logging
import subprocess
import sys

log = logging.getLogger("jarvis.tools")


class Context:
    """Hooks the tools use to talk back to the user. main.py replaces these with voice versions."""

    def __init__(self):
        self.speak = lambda text: print(f"JARVIS: {text}")
        self.confirm = self._ask

    @staticmethod
    def _ask(question):
        try:
            return input(f"JARVIS: {question} [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False


ctx = Context()
TOOLS = {}


def tool(description, params=None, required=None, returns_data=False):
    """Register a function as a tool.

    params: {"arg": {"type": "string", "description": "...", "enum": [...]}}
    returns_data: True if the result should go back to the LLM to be summarised
                  (otherwise the result sentence is spoken directly — faster).
    """
    params = params or {}

    def deco(fn):
        TOOLS[fn.__name__] = {
            "fn": fn,
            "description": description,
            "params": params,
            "required": list(params) if required is None else required,
            "returns_data": returns_data,
        }
        return fn

    return deco


def schemas():
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": t["description"],
                "parameters": {"type": "object", "properties": t["params"], "required": t["required"]},
            },
        }
        for name, t in TOOLS.items()
    ]


def returns_data(name):
    return TOOLS.get(name, {}).get("returns_data", False)


def _coerce(value, spec):
    typ = spec.get("type")
    try:
        if typ == "integer":
            return int(float(str(value).strip().rstrip("%")))
        if typ == "number":
            return float(str(value).strip().rstrip("%"))
        if typ == "boolean" and isinstance(value, str):
            return value.lower() in ("true", "yes", "on", "1")
    except ValueError:
        return value
    if isinstance(value, str):
        value = value.strip()
        if "enum" in spec:
            value = value.lower()
    return value


def call(name, args=None):
    t = TOOLS.get(name)
    if not t:
        return f"I don't have an ability called {name}."
    args = args or {}
    clean = {k: _coerce(v, t["params"][k]) for k, v in args.items() if k in t["params"] and v not in (None, "")}
    log.info("tool %s %s", name, clean)
    try:
        result = t["fn"](**clean)
    except subprocess.TimeoutExpired:
        log.warning("tool %s timed out", name)
        if sys.platform == "win32":
            return "That took too long. Windows may be showing a pop-up; please check it, then ask me again."
        return ("That took too long. macOS may be showing a permission pop-up; please click Allow or OK, "
                "then ask me again.")
    except TypeError as e:
        log.warning("bad args for %s: %s", name, e)
        return f"I couldn't do that, I was missing some details: {e}"
    except Exception as e:  # noqa: BLE001 — tools must never crash the assistant
        log.exception("tool %s failed", name)
        msg = str(e)
        if "not allowed" in msg.lower() or "-1743" in msg or "-1719" in msg or "assistive" in msg.lower():
            return ("macOS blocked that. Please allow the terminal app in System Settings, Privacy and Security, "
                    "under Automation and Accessibility, then try again.")
        return f"Something went wrong with {name.replace('_', ' ')}: {msg[:150]}"
    log.info("tool %s -> %s", name, str(result)[:300])
    return str(result)
