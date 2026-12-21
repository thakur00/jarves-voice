"""Windows: run PowerShell commands — always with spoken confirmation, never destructive ones."""
import os
import re
import subprocess

from .. import winapi
from .registry import ctx, tool

BLOCKED = re.compile(
    r"\b(Remove-Item|rm|del|erase|rd|rmdir|ri)\b[^|;]*(-r\w*|-Force|/s|/q)"
    r"|\bformat(\.com)?\s+[a-z]:|\bFormat-Volume\b|\bClear-Disk\b|\bInitialize-Disk\b|\bdiskpart\b"
    r"|\b(Stop|Restart)-Computer\b|\bshutdown\b|\bbcdedit\b|\breg\s+delete\b|\bRemove-ItemProperty\b"
    r"|\bSet-ExecutionPolicy\b|\btakeown\b|\bicacls\b|\bcipher\s+/w|\bvssadmin\b|\bwmic\b.*\bdelete\b"
    r"|\b(iex|Invoke-Expression)\b|\b(iwr|irm|curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b[^|]*\|\s*(iex|Invoke-Expression)"
    r"|\bStart-Process\b[^|]*-Verb\s+RunAs|\bStop-Process\b[^|]*-Force|\btaskkill\b[^|]*/f",
    re.I,
)


@tool("Run a PowerShell command and return its output. The user is always asked to confirm.",
      {"command": {"type": "string", "description": "the exact PowerShell command"}},
      returns_data=True)
def run_command(command):
    command = command.strip().strip("`")
    if BLOCKED.search(command):
        return "That command is potentially destructive, so I refuse to run it automatically."
    if not ctx.confirm(f"Shall I run: {command}?"):
        return "Cancelled, the command was not run."
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + command],
                           cwd=os.path.expanduser("~"), capture_output=True, timeout=30,
                           creationflags=winapi.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return "The command took longer than 30 seconds, so I stopped it."
    out = (p.stdout + p.stderr).decode("utf-8", "replace").strip()
    if len(out) > 1200:
        out = out[:1200] + "\n...(truncated)"
    return f"Exit code {p.returncode}. Output:\n{out or '(no output)'}"
