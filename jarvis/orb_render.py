"""Renders the glowing JARVIS orb as an RGBA image with numpy (premultiplied alpha)."""
import math

import numpy as np


def _rgb(h):
    return np.array([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)], np.float32)


# state -> blob colours, glow colour, base (deep) colour, energy
STATES = {
    "idle":      dict(blobs=["#2f6bff", "#16c6e8", "#6b4dff"], glow="#3b7bff", base="#070b1f", energy=0.35, size=0.78),
    "listening": dict(blobs=["#19d3ff", "#3d6bff", "#b44dff"], glow="#2fd0ff", base="#05102a", energy=1.0, size=0.95),
    "thinking":  dict(blobs=["#a24dff", "#ff4fb4", "#5b5bff"], glow="#a855f7", base="#0e0624", energy=0.8, size=0.9),
    "speaking":  dict(blobs=["#ff4f9a", "#ff9a3c", "#b44dff"], glow="#ff5fa8", base="#1a0614", energy=0.9, size=0.95),
    "offline":   dict(blobs=["#4b5563", "#6b7280", "#374151"], glow="#6b7280", base="#0b0b0f", energy=0.15, size=0.7),
}


class OrbRenderer:
    def __init__(self, size=240):
        self.n = size
        c = (size - 1) / 2
        y, x = np.mgrid[0:size, 0:size].astype(np.float32)
        self.x, self.y = (x - c) / c, (y - c) / c  # -1..1
        self.d = np.sqrt(self.x ** 2 + self.y ** 2)
        self.theta = np.arctan2(self.y, self.x)
        self.px = 1.0 / c  # one pixel in normalised units
        self.cur = None
        self.state = "offline"

    def _target(self, state):
        s = STATES[state]
        return {"blobs": np.stack([_rgb(b) for b in s["blobs"]]), "glow": _rgb(s["glow"]),
                "base": _rgb(s["base"]), "energy": s["energy"], "size": s["size"]}

    def set_state(self, state):
        self.state = state if state in STATES else "idle"

    def render(self, t, level=0.0):
        tgt = self._target(self.state)
        if self.cur is None:
            self.cur = tgt
        k = 0.12  # smooth colour/size transitions between states
        for key in tgt:
            self.cur[key] = self.cur[key] + (tgt[key] - self.cur[key]) * k
        cur = self.cur

        # radius: breathing when idle, follows your voice when listening, pulses when speaking
        r = 0.46 * cur["size"]
        if self.state == "idle":
            r *= 1 + 0.025 * math.sin(t * 1.7)
        elif self.state == "listening":
            r *= 1 + 0.18 * level
        elif self.state == "speaking":
            r *= 1 + 0.04 * math.sin(t * 8.3) + 0.03 * math.sin(t * 13.1 + 1)
        elif self.state == "thinking":
            r *= 1 + 0.02 * math.sin(t * 4)

        x, y, d = self.x, self.y, self.d
        e = cur["energy"]

        # ---- body: deep base + soft flowing colour blobs (additive), like liquid light
        col = np.zeros((self.n, self.n, 3), np.float32) + cur["base"]
        speed = 0.5 + 1.4 * e
        for i in range(3):
            a = t * speed * (0.7 + 0.25 * i) + i * 2.09
            cx = math.cos(a) * r * 0.42 + math.sin(t * 0.9 + i) * r * 0.12
            cy = math.sin(a * 1.17 + i) * r * 0.42
            sig = r * (0.40 + 0.10 * math.sin(t * 1.3 + i * 1.7))
            g = np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * sig * sig))
            col += g[..., None] * cur["blobs"][i] * (0.95 + 0.4 * e)
        col = 1 - np.exp(-col * 1.1)  # soft tone-map so overlaps glow instead of clipping
        grey = col.mean(axis=2, keepdims=True)
        col = np.clip(grey + (col - grey) * 1.45, 0, 1)  # richer, more saturated colours

        # ---- sphere shading + rim light (gives depth / glassiness)
        rn = np.clip(d / r, 0, 1)
        z = np.sqrt(np.clip(1 - rn ** 2, 0, 1))
        col *= (0.55 + 0.45 * z)[..., None]
        rim = rn ** 6
        if self.state == "thinking":  # colour sweeping around the rim
            sweep = 0.5 + 0.5 * np.sin(self.theta * 2 + t * 5)
            rimcol = cur["blobs"][0] * sweep[..., None] + cur["blobs"][1] * (1 - sweep)[..., None]
        else:
            rimcol = cur["glow"]
        col += rim[..., None] * rimcol * 0.55
        # specular highlight (top-left)
        hx, hy = -0.34 * r, -0.40 * r
        spec = np.exp(-((x - hx) ** 2 / (2 * (0.26 * r) ** 2) + (y - hy) ** 2 / (2 * (0.16 * r) ** 2)))
        col += spec[..., None] * 0.22
        col = np.clip(col, 0, 1)

        body_a = np.clip((r - d) / (1.5 * self.px), 0, 1)  # anti-aliased edge

        # ---- outer glow + ripples
        out = np.clip(d - r, 0, None)
        glow = np.exp(-out / (0.10 + 0.08 * e)) * (0.30 + 0.35 * e)
        if self.state == "speaking" or (self.state == "listening" and level > 0.05):
            for j in range(2):
                ph = ((t * 0.9 + j * 0.5) % 1.0)
                rr = r + ph * (0.98 - r)
                ring = np.exp(-((d - rr) / (0.012 + 0.01 * ph)) ** 2) * (1 - ph) ** 2
                glow += ring * (0.4 if self.state == "speaking" else 0.2 + 0.6 * level)
        glow *= (1 - body_a)
        glow = np.clip(glow, 0, 1) * (d < 0.995)

        # ---- composite (premultiplied RGBA)
        alpha = np.clip(body_a + glow, 0, 1)
        rgb = col * body_a[..., None] + cur["glow"] * glow[..., None]
        rgba = np.empty((self.n, self.n, 4), np.uint8)
        rgba[..., :3] = np.clip(rgb * 255, 0, 255)
        rgba[..., 3] = alpha * 255
        return rgba
