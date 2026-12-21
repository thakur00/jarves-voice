"""Finding, opening, moving, creating and trashing files. Destructive actions need confirmation."""
import os
import re
import shutil

from ..utils import osascript, q, run
from .registry import ctx, tool

HOME = os.path.expanduser("~")
FOLDERS = {
    "desktop": "~/Desktop", "downloads": "~/Downloads", "download": "~/Downloads",
    "documents": "~/Documents", "document": "~/Documents", "pictures": "~/Pictures",
    "photos": "~/Pictures", "movies": "~/Movies", "videos": "~/Movies", "music": "~/Music",
    "home": "~", "applications": "/Applications", "trash": "~/.Trash",
}


def _resolve(path):
    p = path.strip().strip("'\"")
    key = re.sub(r"^(the|my)\s+|\s+(folder|directory)$", "", p.lower()).strip()
    if key in FOLDERS:
        return os.path.expanduser(FOLDERS[key])
    p = os.path.expanduser(p)
    if not os.path.isabs(p):
        first, _, rest = p.partition("/")
        base = FOLDERS.get(first.lower())
        p = os.path.join(os.path.expanduser(base), rest) if base else os.path.join(HOME, "Desktop", p)
    return os.path.normpath(p)


def _inside_home(p):
    return os.path.realpath(p).startswith(HOME + os.sep)


def _search(query, limit=5):
    out = run(["mdfind", "-onlyin", HOME, "-name", query], timeout=10)
    hits = [h for h in out.splitlines() if h and "/Library/" not in h and "/." not in h
            and "/node_modules/" not in h]
    hits.sort(key=lambda h: os.path.getmtime(h) if os.path.exists(h) else 0, reverse=True)
    return hits[:limit]


def _locate(name):
    p = _resolve(name)
    if os.path.exists(p):
        return p
    hits = _search(os.path.basename(name))
    return hits[0] if hits else None


def _pretty(p):
    return p.replace(HOME, "~")


@tool("Search for files or folders by name in the home folder. Returns full paths.",
      {"query": {"type": "string", "description": "part of the file name, e.g. resume or invoice.pdf"}},
      returns_data=True)
def find_files(query):
    hits = _search(query)
    if not hits:
        return f"No files matching '{query}' were found."
    return "Found: " + "; ".join(f"{os.path.basename(h)} at {h}" for h in hits)


@tool("Open a file or folder (Desktop, Downloads, Documents, a path or a file name).",
      {"path": {"type": "string"}})
def open_file(path):
    p = _locate(path)
    if not p:
        return f"I couldn't find {path}."
    run(["open", p], check=True)
    return f"Opening {os.path.basename(p) or p}."


@tool("Create a new folder. Relative names are created on the Desktop.",
      {"path": {"type": "string", "description": "folder name or path, e.g. 'Projects' or 'Documents/Taxes 2026'"}})
def create_folder(path):
    p = _resolve(path)
    if not _inside_home(os.path.dirname(p) + "/x"):
        return "I can only create folders inside your home folder."
    os.makedirs(p, exist_ok=True)
    run(["open", "-R", p])
    return f"Created the folder {os.path.basename(p)} in {_pretty(os.path.dirname(p))}."


@tool("Move or rename a file or folder.",
      {"source": {"type": "string", "description": "file name or path"},
       "destination": {"type": "string", "description": "destination folder or new path"}})
def move_file(source, destination):
    src = _locate(source)
    if not src:
        return f"I couldn't find {source}."
    dst = _resolve(destination)
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    if not (_inside_home(src) and _inside_home(os.path.dirname(dst) + "/x")):
        return "For safety I only move files inside your home folder."
    if os.path.exists(dst):
        return f"There's already something at {_pretty(dst)}."
    if not ctx.confirm(f"Move {os.path.basename(src)} to {_pretty(os.path.dirname(dst))}?"):
        return "Cancelled."
    shutil.move(src, dst)
    return f"Moved {os.path.basename(src)} to {_pretty(os.path.dirname(dst))}."


@tool("Move a file or folder to the Trash (recoverable).",
      {"path": {"type": "string", "description": "file name or path"}})
def trash_file(path):
    p = _locate(path)
    if not p:
        return f"I couldn't find {path}."
    if not _inside_home(p) or p.rstrip("/") in {os.path.expanduser(v) for v in FOLDERS.values()}:
        return "For safety I won't trash that."
    if not ctx.confirm(f"Move {os.path.basename(p)} from {_pretty(os.path.dirname(p))} to the Trash?"):
        return "Cancelled."
    osascript(f'tell application "Finder" to delete (POSIX file {q(p)} as alias)')
    return f"{os.path.basename(p)} is in the Trash."
