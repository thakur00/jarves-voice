"""Run shell commands — always with spoken confirmation, never destructive ones."""
import os
import re
import subprocess

from .registry import ctx, tool

BLOCKED = re.compile(
    r"\brm\s+-\w*[rf]|\bsudo\b|\bsu\b|\bmkfs|\bdd\s|:\(\)\s*\{|\bshutdown\b|\breboot\b|\bhalt\b"
    r"|>\s*/dev/|\bdiskutil\s+(erase|partition|zero)|\bchmod\s+-R|\bchown\s+-R|\bcsrutil\b"
    r"|\b(curl|wget)\b[^|]*\|\s*(ba|z)?sh|\blaunchctl\s+(unload|remove)|\bkillall\b|\bsrm\b",
    re.I,
)


@tool("Run a shell (zsh) command in the Terminal and return its output. The user is always asked to confirm.",
      {"command": {"type": "string", "description": "the exact shell command"}},
      returns_data=True)
def run_command(command):
    command = command.strip().strip("`")
    if BLOCKED.search(command):
        return "That command is potentially destructive, so I refuse to run it automatically."
    if not ctx.confirm(f"Shall I run: {command}?"):
        return "Cancelled, the command was not run."
    try:
        p = subprocess.run(["/bin/zsh", "-lc", command], cwd=os.path.expanduser("~"),
                           capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return "The command took longer than 30 seconds, so I stopped it."
    out = (p.stdout + p.stderr).strip()
    if len(out) > 1200:
        out = out[:1200] + "\n...(truncated)"
    return f"Exit code {p.returncode}. Output:\n{out or '(no output)'}"
