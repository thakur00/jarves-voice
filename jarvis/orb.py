"""Floating Siri-style orb (native macOS window) that shows what JARVIS is doing.

Runs as its own process (macOS needs GUIs on the main thread). main.py sends it JSON lines on stdin:
  {"state": "idle|listening|thinking|speaking|offline"}   {"level": 0.0-1.0}   {"text": "...", "who": "you|jarvis"}
It prints "click" (talk now) or "quit" to stdout.

Click the orb to talk • drag to move it • right-click for the menu.
"""
import json
import queue
import sys
import threading
import time

import AppKit
import objc
import Quartz
from Foundation import NSObject

from .orb_render import OrbRenderer

W, H = 300, 340          # window size (points)
ORB = 200                # orb view size (points)
PIXELS = 240             # orb render resolution (scaled smoothly by macOS)
STATUS = {"idle": 'Say "Hey Jarvis"', "listening": "Listening…", "thinking": "Thinking…",
          "speaking": "", "offline": "Starting up…"}

inbox = queue.Queue()


def emit(msg):
    print(msg, flush=True)


def to_cgimage(rgba):
    h, w = rgba.shape[:2]
    data = rgba.tobytes()
    provider = Quartz.CGDataProviderCreateWithData(None, data, len(data), None)
    return Quartz.CGImageCreate(w, h, 8, 32, w * 4, Quartz.CGColorSpaceCreateDeviceRGB(),
                                Quartz.kCGImageAlphaPremultipliedLast, provider, None, True,
                                Quartz.kCGRenderingIntentDefault)


class OrbView(AppKit.NSView):
    def initWithFrame_(self, frame):
        self = objc.super(OrbView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.image = None
        self.drag_start = None
        self.dragged = False
        return self

    def isOpaque(self):
        return False

    def acceptsFirstMouse_(self, event):
        return True

    def drawRect_(self, rect):
        if self.image is None:
            return
        ctx = AppKit.NSGraphicsContext.currentContext().CGContext()
        Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationHigh)
        Quartz.CGContextDrawImage(ctx, self.bounds(), self.image)

    # click = talk, drag = move the window
    def mouseDown_(self, event):
        self.drag_start = (AppKit.NSEvent.mouseLocation(), self.window().frame().origin)
        self.dragged = False

    def mouseDragged_(self, event):
        if not self.drag_start:
            return
        (m0, o0), m = self.drag_start, AppKit.NSEvent.mouseLocation()
        dx, dy = m.x - m0.x, m.y - m0.y
        if abs(dx) + abs(dy) > 3:
            self.dragged = True
            self.window().setFrameOrigin_((o0.x + dx, o0.y + dy))

    def mouseUp_(self, event):
        if not self.dragged:
            emit("click")
        self.drag_start = None

    def rightMouseDown_(self, event):
        AppKit.NSMenu.popUpContextMenu_withEvent_forView_(self.window().delegate().menu, event, self)


class Controller(NSObject):
    def init(self):
        self = objc.super(Controller, self).init()
        self.renderer = OrbRenderer(PIXELS)
        self.state, self.level, self.shown_level = "offline", 0.0, 0.0
        self.caption_until = 0.0
        self.t0 = time.time()
        self.last_frame = 0.0
        self.build()
        return self

    # ------------------------------------------------------------ window
    @objc.python_method
    def build(self):
        screen = AppKit.NSScreen.mainScreen().visibleFrame()
        rect = AppKit.NSMakeRect(screen.origin.x + screen.size.width - W - 16, screen.origin.y + 16, W, H)
        style = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel
        p = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, AppKit.NSBackingStoreBuffered, False)
        p.setOpaque_(False)
        p.setBackgroundColor_(AppKit.NSColor.clearColor())
        p.setHasShadow_(False)
        p.setLevel_(AppKit.NSStatusWindowLevel)
        p.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | AppKit.NSWindowCollectionBehaviorStationary
                                 | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        p.setHidesOnDeactivate_(False)
        p.setDelegate_(self)
        self.panel = p
        content = p.contentView()

        self.orb = OrbView.alloc().initWithFrame_(AppKit.NSMakeRect((W - ORB) / 2, H - ORB, ORB, ORB))
        content.addSubview_(self.orb)

        self.status = self._label(12, AppKit.NSFontWeightSemibold, 0.85)
        self.status.setFrame_(AppKit.NSMakeRect(0, H - ORB - 4, W, 18))
        content.addSubview_(self.status)

        # frosted-glass caption pill
        self.pill = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(10, 0, W - 20, 40))
        self.pill.setMaterial_(AppKit.NSVisualEffectMaterialHUDWindow)
        self.pill.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        self.pill.setState_(AppKit.NSVisualEffectStateActive)
        self.pill.setWantsLayer_(True)
        self.pill.layer().setCornerRadius_(16)
        self.pill.layer().setMasksToBounds_(True)
        self.pill.setAlphaValue_(0)
        self.caption = self._label(13, AppKit.NSFontWeightRegular, 1.0)
        self.caption.setMaximumNumberOfLines_(4)
        self.caption.setPreferredMaxLayoutWidth_(W - 52)
        self.pill.addSubview_(self.caption)
        content.addSubview_(self.pill)

        self.menu = AppKit.NSMenu.alloc().init()
        for title, sel in (("Talk to Jarvis", "talk:"), ("Quit Jarvis", "quit:")):
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, "")
            item.setTarget_(self)
            self.menu.addItem_(item)

        p.orderFrontRegardless()
        self.apply_state("offline")

    @objc.python_method
    def _label(self, size, weight, alpha):
        lab = AppKit.NSTextField.labelWithString_("")
        lab.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        lab.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, alpha))
        lab.setAlignment_(AppKit.NSTextAlignmentCenter)
        lab.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        shadow = AppKit.NSShadow.alloc().init()  # readable on light wallpapers too
        shadow.setShadowColor_(AppKit.NSColor.colorWithWhite_alpha_(0, 0.6))
        shadow.setShadowBlurRadius_(3)
        shadow.setShadowOffset_((0, -1))
        lab.setShadow_(shadow)
        return lab

    def talk_(self, sender):
        emit("click")

    def quit_(self, sender):
        emit("quit")

    # ------------------------------------------------------------ updates
    @objc.python_method
    def apply_state(self, state):
        self.state = state
        self.renderer.set_state(state)
        self.status.setStringValue_(STATUS.get(state, ""))
        if state != "listening":
            self.level = 0.0

    @objc.python_method
    def set_caption(self, text, who):
        text = text if len(text) <= 180 else text[:177] + "…"
        self.caption.setStringValue_(("You: " if who == "you" else "") + text)
        size = self.caption.fittingSize()
        ph = min(size.height + 20, H - ORB - 30)
        self.pill.setFrame_(AppKit.NSMakeRect(10, H - ORB - 30 - ph, W - 20, ph))
        self.caption.setFrame_(AppKit.NSMakeRect(16, (ph - size.height) / 2, W - 52, size.height))
        self.pill.setAlphaValue_(1)
        self.caption_until = time.time() + max(5, len(text) / 13)

    def tick_(self, timer):
        while True:
            try:
                msg = inbox.get_nowait()
            except queue.Empty:
                break
            if msg is None:
                AppKit.NSApp().terminate_(None)
                return
            if "state" in msg:
                self.apply_state(msg["state"])
            if "level" in msg:
                self.level = max(0.0, min(1.0, float(msg["level"])))
            if "text" in msg:
                self.set_caption(msg["text"], msg.get("who", "jarvis"))
        now = time.time()
        if self.pill.alphaValue() > 0 and now > self.caption_until:
            self.pill.setAlphaValue_(max(0, self.pill.alphaValue() - 0.06))
        # idle/offline: 15 fps is plenty and saves battery; active states: 30 fps
        if self.state in ("idle", "offline") and now - self.last_frame < 1 / 15:
            return
        self.last_frame = now
        self.shown_level += (self.level - self.shown_level) * 0.35
        self.orb.image = to_cgimage(self.renderer.render(now - self.t0, self.shown_level))
        self.orb.setNeedsDisplay_(True)


def read_stdin():
    for line in sys.stdin:
        try:
            inbox.put(json.loads(line))
        except ValueError:
            pass
    inbox.put(None)  # JARVIS exited


def main():
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)  # no Dock icon
    ctl = Controller.alloc().init()
    threading.Thread(target=read_stdin, daemon=True).start()
    AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1 / 30, ctl, "tick:", None, True)
    app.run()


if __name__ == "__main__":
    main()
