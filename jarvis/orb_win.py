"""Floating JARVIS orb for Windows: the same glowing orb as on macOS, drawn with real per-pixel
transparency (a layered window), so its glow blends smoothly over any wallpaper.

Same protocol as orb.py: JSON lines on stdin
  {"state": "idle|listening|thinking|speaking|offline"}   {"level": 0.0-1.0}   {"text": "...", "who": "you|jarvis"}
and it prints "click" (talk now) or "quit" to stdout.

Click the orb to talk • drag to move it • right-click for the menu.
"""
import ctypes
import json
import queue
import sys
import threading
import time
from ctypes import wintypes

import numpy as np

from .orb_render import OrbRenderer

STATUS = {"idle": 'Say "Hey Jarvis"', "listening": "Listening…", "thinking": "Thinking…",
          "speaking": "", "offline": "Starting up…"}
inbox = queue.Queue()


def emit(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- pure numpy drawing (premultiplied RGBA floats)
def over(dst, src, x, y):
    """Composite premultiplied src (h, w, 4) onto dst at (x, y), clipped to dst."""
    h, w = src.shape[:2]
    H, W = dst.shape[:2]
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if x0 >= x1 or y0 >= y1:
        return
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    d = dst[y0:y1, x0:x1]
    d[...] = s + d * (1 - s[..., 3:4])


def rounded_rect(w, h, r, rgb, alpha):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32) + 0.5
    cx = np.clip(xx, r, w - r)
    cy = np.clip(yy, r, h - r)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    a = np.clip(r - dist + 0.5, 0, 1) * alpha
    out = np.empty((h, w, 4), np.float32)
    out[..., :3] = np.array(rgb, np.float32) * a[..., None]
    out[..., 3] = a
    return out


def text_layer(mask, alpha, shadow=0.0):
    """White text from a coverage mask (h, w floats 0..1), with an optional soft dark shadow below it."""
    h, w = mask.shape
    out = np.zeros((h + 2, w, 4), np.float32)
    if shadow:
        sh = np.zeros((h + 2, w), np.float32)
        sh[1:h + 1] = mask * shadow
        sh[2:] = np.maximum(sh[2:], mask * shadow * 0.6)
        out[..., 3] = sh
    a = mask * alpha
    top = out[:h]
    top[...] = np.dstack([a, a, a, a]) + top * (1 - a[..., None])
    return out


def compose(size, scale, orb_rgba, status_mask, caption_mask, caption_fade):
    W, H = size
    ORB = orb_rgba.shape[0]
    canvas = np.zeros((H, W, 4), np.float32)
    over(canvas, orb_rgba.astype(np.float32) / 255.0, (W - ORB) // 2, 0)
    if status_mask is not None:
        over(canvas, text_layer(status_mask, 0.85, shadow=0.6), (W - status_mask.shape[1]) // 2, ORB + int(2 * scale))
    if caption_mask is not None and caption_fade > 0:
        pad = int(10 * scale)
        ph = min(caption_mask.shape[0] + 2 * pad, H - ORB - int(30 * scale))
        pill = rounded_rect(W - 2 * pad, ph, 16 * scale, (0.08, 0.08, 0.11), 0.82 * caption_fade)
        top = ORB + int(30 * scale)
        over(canvas, pill, pad, top)
        over(canvas, text_layer(caption_mask[:ph - pad], caption_fade), (W - caption_mask.shape[1]) // 2,
             top + max(pad // 2, (ph - caption_mask.shape[0]) // 2))
    return canvas


def to_bgra(canvas):
    px = (np.clip(canvas, 0, 1) * 255 + 0.5).astype(np.uint8)
    return np.ascontiguousarray(px[..., [2, 1, 0, 3]])


# ---------------------------------------------------------------- Windows bits
if sys.platform == "win32":
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.CreateFontW.restype = wintypes.HFONT
    gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
    gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.POINTER(wintypes.SIZE),
                                           wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
                                           ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
    user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]

    def _dib(dc, w, h):
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        return bmp, bits

    class TextMaker:
        """Renders text with Windows' own text engine (correct Hindi joining), as a coverage mask."""

        def __init__(self):
            self.dc = gdi32.CreateCompatibleDC(None)
            self.fonts = {}
            self.cache = {}

        def font(self, px, weight):
            key = (px, weight)
            if key not in self.fonts:  # Nirmala UI covers Latin + Devanagari; grayscale anti-aliasing
                self.fonts[key] = gdi32.CreateFontW(-px, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, "Nirmala UI")
            return self.fonts[key]

        def mask(self, text, width, px, weight=400, max_lines=4):
            key = (text, width, px, weight)
            if key in self.cache:
                return self.cache[key]
            if not text:
                return None
            gdi32.SelectObject(self.dc, self.font(px, weight))
            flags = 0x1 | 0x10 | 0x2000  # DT_CENTER | DT_WORDBREAK | DT_NOPREFIX
            r = wintypes.RECT(0, 0, width, 0)
            user32.DrawTextW(self.dc, text, -1, ctypes.byref(r), flags | 0x400)  # DT_CALCRECT
            h = max(1, min(r.bottom, int(px * 1.45 * max_lines)))
            bmp, bits = _dib(self.dc, width, h)
            old = gdi32.SelectObject(self.dc, bmp)
            gdi32.SetBkMode(self.dc, 1)  # transparent
            gdi32.SetTextColor(self.dc, 0xFFFFFF)
            r = wintypes.RECT(0, 0, width, h)
            user32.DrawTextW(self.dc, text, -1, ctypes.byref(r), flags)
            buf = (ctypes.c_ubyte * (width * h * 4)).from_address(bits.value)
            m = np.frombuffer(buf, np.uint8).reshape(h, width, 4)[..., 1].astype(np.float32) / 255.0
            gdi32.SelectObject(self.dc, old)
            gdi32.DeleteObject(bmp)
            if len(self.cache) > 64:
                self.cache.clear()
            self.cache[key] = m
            return m


class Orb:
    def __init__(self):
        import tkinter as tk

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # sharp on high-DPI laptop screens
        except Exception:  # noqa: BLE001
            pass
        try:
            self.s = user32.GetDpiForSystem() / 96
        except Exception:  # noqa: BLE001
            self.s = 1.0
        s = self.s
        self.W, self.H, self.ORB = int(300 * s), int(340 * s), int(200 * s)
        self.renderer = OrbRenderer(self.ORB)
        self.text = TextMaker()
        self.state, self.level, self.shown_level = "offline", 0.0, 0.0
        self.caption, self.caption_until, self.caption_fade = "", 0.0, 0.0
        self.t0, self.last_frame = time.time(), 0.0
        self.drag = None

        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA (above the taskbar)
        x, y = work.right - self.W - int(16 * s), work.bottom - self.H - int(16 * s)
        self.root.geometry(f"{self.W}x{self.H}+{x}+{y}")
        self.root.update_idletasks()
        self.hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        ex = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, ex | 0x80000 | 0x80 | 0x8000000)  # LAYERED | TOOLWINDOW | NOACTIVATE

        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        self.bmp, self.bits = _dib(self.mem_dc, self.W, self.H)
        gdi32.SelectObject(self.mem_dc, self.bmp)
        self.blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel alpha

        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Talk to Jarvis", command=lambda: emit("click"))
        self.menu.add_command(label="Quit Jarvis", command=lambda: emit("quit"))
        self.root.bind("<ButtonPress-1>", self.press)
        self.root.bind("<B1-Motion>", self.motion)
        self.root.bind("<ButtonRelease-1>", self.release)
        self.root.bind("<ButtonPress-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

    # click = talk, drag = move
    def press(self, e):
        self.drag = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y(), False)

    def motion(self, e):
        if not self.drag:
            return
        x0, y0, wx, wy, moved = self.drag
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 3:
            self.drag = (x0, y0, wx, wy, True)
            self.root.geometry(f"+{wx + dx}+{wy + dy}")

    def release(self, e):
        if self.drag and not self.drag[4]:
            emit("click")
        self.drag = None

    def apply(self, msg):
        if "state" in msg:
            self.state = msg["state"]
            self.renderer.set_state(self.state)
            if self.state != "listening":
                self.level = 0.0
        if "level" in msg:
            self.level = max(0.0, min(1.0, float(msg["level"])))
        if "text" in msg:
            text = msg["text"] if len(msg["text"]) <= 180 else msg["text"][:177] + "…"
            self.caption = ("You: " if msg.get("who") == "you" else "") + text
            self.caption_until = time.time() + max(5, len(text) / 13)
            self.caption_fade = 1.0

    def tick(self):
        while True:
            try:
                msg = inbox.get_nowait()
            except queue.Empty:
                break
            if msg is None:
                self.root.destroy()
                return
            self.apply(msg)
        now = time.time()
        if now > self.caption_until and self.caption_fade > 0:
            self.caption_fade = max(0.0, self.caption_fade - 0.06)
        fps = 15 if self.state in ("idle", "offline") and self.caption_fade in (0.0, 1.0) else 30
        if now - self.last_frame >= 1 / fps - 0.002:
            self.last_frame = now
            self.draw(now)
        self.root.after(16, self.tick)

    def draw(self, now):
        s = self.s
        self.shown_level += (self.level - self.shown_level) * 0.35
        orb = self.renderer.render(now - self.t0, self.shown_level)
        status = self.text.mask(STATUS.get(self.state, ""), self.W, int(12 * s * 1.33), 600, 1)
        caption = self.text.mask(self.caption, self.W - int(52 * s), int(13 * s * 1.33), 400, 4) if self.caption_fade else None
        px = to_bgra(compose((self.W, self.H), s, orb, status, caption, self.caption_fade))
        ctypes.memmove(self.bits, px.ctypes.data, px.nbytes)
        user32.UpdateLayeredWindow(self.hwnd, self.screen_dc, None, ctypes.byref(wintypes.SIZE(self.W, self.H)),
                                   self.mem_dc, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(self.blend), 2)

    def run(self):
        self.root.after(16, self.tick)
        self.root.mainloop()


def read_stdin():
    for line in sys.stdin:
        try:
            inbox.put(json.loads(line))
        except ValueError:
            pass
    inbox.put(None)  # JARVIS exited


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    orb = Orb()
    threading.Thread(target=read_stdin, daemon=True).start()
    orb.run()


if __name__ == "__main__":
    main()
