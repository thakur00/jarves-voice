"""Talks to the orb process (jarvis/orb.py). Every method is a safe no-op if the orb isn't running."""
import json
import logging
import subprocess
import sys
import threading

log = logging.getLogger("jarvis.ui")


class OrbClient:
    def __init__(self, enabled=True):
        self.clicked = threading.Event()
        self.quit = threading.Event()
        self.proc = None
        self._lock = threading.Lock()
        if not enabled:
            return
        try:
            module = "jarvis.orb_win" if sys.platform == "win32" else "jarvis.orb"
            self.proc = subprocess.Popen([sys.executable, "-m", module], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True, bufsize=1, encoding="utf-8")
            threading.Thread(target=self._read, daemon=True).start()
        except Exception as e:  # noqa: BLE001
            log.warning("orb unavailable: %s", e)
            self.proc = None

    def _read(self):
        for line in self.proc.stdout:
            cmd = line.strip()
            if cmd == "click":
                self.clicked.set()
            elif cmd == "quit":
                self.quit.set()
                self.clicked.set()

    def send(self, **msg):
        if not self.proc or self.proc.poll() is not None:
            return
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError):
                self.proc = None

    def state(self, s):
        self.send(state=s)

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=2)
            except Exception:  # noqa: BLE001
                self.proc.kill()
