"""Windows: finding, opening, moving, creating and recycling files. Destructive actions need confirmation."""
import os
import re
import shutil
import subprocess
import time

from .. import winapi
from .registry import ctx, tool

HOME = os.path.expanduser("~")
ALIASES = {"download": "downloads", "document": "documents", "photos": "pictures", "movies": "videos",
           "video": "videos", "picture": "pictures"}
SKIP = re.compile(r"\\(AppData|node_modules|\.git|\.venv|venv|__pycache__|\$Recycle\.Bin)(\\|$)", re.I)


def _folder(key):
    key = ALIASES.get(key, key)
    if key in winapi.KNOWN:
        return winapi.known_folder(key)
    if key == "home":
        return HOME
    return None


def _resolve(path):
    p = path.strip().strip("'\"")
    key = re.sub(r"^(the|my)\s+|\s+(folder|directory)$", "", p.lower()).strip()
    base = _folder(key)
    if base:
        return base
    p = os.path.expanduser(p.replace("/", "\\"))
    if not os.path.isabs(p):
        first, _, rest = p.partition("\\")
        base = _folder(first.lower())
        p = os.path.join(base, rest) if base else os.path.join(winapi.known_folder("desktop"), p)
    return os.path.normpath(p)


def _inside_home(p):
    return os.path.normcase(os.path.realpath(p)).startswith(os.path.normcase(HOME) + os.sep)


SEARCH = r"""
$q = $env:JARVIS_Q.Replace("'", "''")
$scope = $env:JARVIS_HOME.Replace('\', '/')
$c = New-Object -ComObject ADODB.Connection
$c.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
$rs = $c.Execute("SELECT TOP 25 System.ItemPathDisplay FROM SYSTEMINDEX WHERE System.FileName LIKE '%$q%' AND SCOPE='file:$scope' ORDER BY System.DateModified DESC")
while (-not $rs.EOF) { $rs.Fields.Item('System.ItemPathDisplay').Value; $rs.MoveNext() }
"""


def _walk(query, limit, seconds=4):
    """Slow fallback when Windows Search isn't indexing: look through the usual folders for a few seconds."""
    q, hits, end = query.lower(), [], time.time() + seconds
    roots = [winapi.known_folder(k) for k in ("desktop", "documents", "downloads")] + [HOME]
    seen = set()
    for root in roots:
        for d, dirs, files in os.walk(root):
            if time.time() > end:
                return hits
            if d in seen or SKIP.search(d):
                dirs[:] = []
                continue
            seen.add(d)
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            hits += [os.path.join(d, n) for n in files + dirs if q in n.lower()]
            if len(hits) >= limit * 4:
                return hits
    return hits


def _search(query, limit=5):
    try:
        out = winapi.powershell(SEARCH, timeout=10, env={"JARVIS_Q": query, "JARVIS_HOME": HOME})
        hits = [h for h in out.splitlines() if h and not SKIP.search(h)]
    except Exception:  # noqa: BLE001
        hits = []
    if not hits:
        hits = _walk(query, limit)
    hits = list(dict.fromkeys(hits))
    hits.sort(key=lambda h: os.path.getmtime(h) if os.path.exists(h) else 0, reverse=True)
    return hits[:limit]


def _locate(name):
    p = _resolve(name)
    if os.path.exists(p):
        return p
    hits = _search(os.path.basename(name.replace("/", "\\")))
    return hits[0] if hits else None


def _pretty(p):
    """'C:\\Users\\me\\Documents\\Taxes' -> '~/Documents/Taxes' (what the voice phrases expect)."""
    if os.path.normcase(p).startswith(os.path.normcase(HOME)):
        p = "~" + p[len(HOME):]
    return p.replace("\\", "/")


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
    if re.sub(r"^(the|my)\s+|\s+(folder|bin)$", "", path.strip().lower()) in ("trash", "recycle", "recycle bin"):
        os.startfile("shell:RecycleBinFolder")
        return "Opening Recycle Bin."
    p = _locate(path)
    if not p:
        return f"I couldn't find {path}."
    os.startfile(p)
    return f"Opening {os.path.basename(p) or p}."


@tool("Create a new folder. Relative names are created on the Desktop.",
      {"path": {"type": "string", "description": "folder name or path, e.g. 'Projects' or 'Documents/Taxes 2026'"}})
def create_folder(path):
    p = _resolve(path)
    if not _inside_home(os.path.join(os.path.dirname(p), "x")):
        return "I can only create folders inside your home folder."
    os.makedirs(p, exist_ok=True)
    subprocess.Popen(["explorer.exe", "/select,", p])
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
    if not (_inside_home(src) and _inside_home(os.path.join(os.path.dirname(dst), "x"))):
        return "For safety I only move files inside your home folder."
    if os.path.exists(dst):
        return f"There's already something at {_pretty(dst)}."
    if not ctx.confirm(f"Move {os.path.basename(src)} to {_pretty(os.path.dirname(dst))}?"):
        return "Cancelled."
    shutil.move(src, dst)
    return f"Moved {os.path.basename(src)} to {_pretty(os.path.dirname(dst))}."


@tool("Move a file or folder to the Recycle Bin (recoverable).",
      {"path": {"type": "string", "description": "file name or path"}})
def trash_file(path):
    from send2trash import send2trash

    p = _locate(path)
    if not p:
        return f"I couldn't find {path}."
    protected = {os.path.normcase(winapi.known_folder(k)) for k in winapi.KNOWN} | {os.path.normcase(HOME)}
    if not _inside_home(p) or os.path.normcase(p.rstrip("\\")) in protected:
        return "For safety I won't delete that."
    if not ctx.confirm(f"Move {os.path.basename(p)} from {_pretty(os.path.dirname(p))} to the Recycle Bin?"):
        return "Cancelled."
    send2trash(p)
    return f"{os.path.basename(p)} is in the Trash."
