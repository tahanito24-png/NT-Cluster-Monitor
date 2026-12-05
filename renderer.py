"""Draws one cluster frame (Pillow only, no Qt) so it can be tested headless."""
import math
import os
import sys
from PIL import Image, ImageDraw
import layout as L

# 5x7 pixel digits
_G = {
 "0": ".###.|#...#|#..##|#.#.#|##..#|#...#|.###.",
 "1": "..#..|.##..|..#..|..#..|..#..|..#..|.###.",
 "2": ".###.|#...#|....#|...#.|..#..|.#...|#####",
 "3": ".###.|#...#|....#|..##.|....#|#...#|.###.",
 "4": "...#.|..##.|.#.#.|#..#.|#####|...#.|...#.",
 "5": "#####|#....|####.|....#|....#|#...#|.###.",
 "6": "..##.|.#...|#....|####.|#...#|#...#|.###.",
 "7": "#####|....#|...#.|..#..|.#...|.#...|.#...",
 "8": ".###.|#...#|#...#|.###.|#...#|#...#|.###.",
 "9": ".###.|#...#|#..##|.####|....#|...#.|.##..",
 ".": ".|.|.|.|.|.|#",
 "-": ".....|.....|.....|#####|.....|.....|.....",
}
FONT = {k: v.split("|") for k, v in _G.items()}


def angle_for(ticks, v):
    v = float(v)
    if v <= ticks[0][0]:
        return ticks[0][1]
    if v >= ticks[-1][0]:
        return ticks[-1][1]
    for (v0, a0), (v1, a1) in zip(ticks, ticks[1:]):
        if v0 <= v <= v1:
            return a0 + (a1 - a0) * (v - v0) / (v1 - v0)
    return ticks[0][1]


def fmt(v, mode):
    if v is None:
        return "---" if mode in ("fps", "cpu_temp") else "--"
    if mode == "fps":
        return str(int(min(999, max(0, round(v)))))
    if mode == "ms":
        return "%.1f" % v if v < 10 else str(int(min(999, round(v))))
    if mode == "cpu_temp":
        return str(int(min(999, max(0, round(v)))))
    if mode == "odo":
        return "%.1f" % min(9999.9, max(0.0, v))
    return str(v)


def _load_base(path):
    img = Image.open(path).convert("RGBA")
    if img.size != (L.W, L.H):
        raise ValueError("%s must be %dx%d, got %s" % (path, L.W, L.H, img.size))
    # Make the black area outside the cluster body transparent.
    # Try multiple corner seeds in case art doesn't have black at all four corners.
    corner_seeds = [(0, 0), (L.W - 1, 0), (0, L.H - 1), (L.W - 1, L.H - 1)]
    for seed in corner_seeds:
        try:
            px = img.getpixel(seed)
            # Flood-fill any opaque dark pixel (near-black) at corners
            if px[3] == 255 and max(px[:3]) < 32:
                ImageDraw.floodfill(img, seed, (0, 0, 0, 0), thresh=16)
        except Exception:
            pass
    return img


class Renderer:
    def __init__(self, path, night_path=None):
        self.base = _load_base(path)
        self.night = None
        if night_path and os.path.exists(night_path):
            try:
                self.night = _load_base(night_path)
            except Exception as ex:       # a bad night file must not break the day look
                print(f"night image ignored: {ex}", file=sys.stderr)
        else:
            print(f"night image not found at {night_path}, using day image only", file=sys.stderr)
        self._blend_cache = {}
        self._bpx = self.base.load()

    def _base_for(self, level):
        if self.night is None or level <= 0.01:
            return self.base
        if level >= 0.99:
            return self.night
        k = int(round(level * 20))
        if k not in self._blend_cache:
            self._blend_cache[k] = Image.blend(self.base, self.night, k / 20.0)
        return self._blend_cache[k]

    # ---- primitives -------------------------------------------------
    def _stroke(self, px, cx, cy, ang, length, hw, color, hi=None):
        a = math.radians(ang)
        dx, dy = math.sin(a), -math.cos(a)
        ex, ey = cx + dx * length, cy + dy * length
        x0, x1 = int(math.floor(min(cx, ex) - 3)), int(math.ceil(max(cx, ex) + 3))
        y0, y1 = int(math.floor(min(cy, ey) - 3)), int(math.ceil(max(cy, ey) + 3))
        for y in range(max(0, y0), min(L.H, y1 + 1)):
            for x in range(max(0, x0), min(L.W, x1 + 1)):
                rx, ry = x - cx, y - cy
                t = rx * dx + ry * dy
                if t < 0 or t > length:
                    continue
                d = abs(rx * dy - ry * dx)
                w = hw[0] + (hw[1] - hw[0]) * (t / length)
                if d <= w and px[x, y][3]:
                    c = hi if (hi and d <= w * 0.35) else color
                    px[x, y] = (c[0], c[1], c[2], 255)

    def _text_right(self, px, right, top, s, color):
        x = right
        for ch in reversed(s):
            rows = FONT.get(ch)
            if not rows:
                continue
            w = len(rows[0])
            x0 = x - w + 1
            for ry, row in enumerate(rows):
                for rx, c in enumerate(row):
                    if c == "#" and 0 <= x0 + rx < L.W and 0 <= top + ry < L.H:
                        px[x0 + rx, top + ry] = color + (255,)
            x = x0 - 2

    def _draw_fuel_bulb(self, px, cx, cy, radius, color):
        """Draw a glowing bulb (filled circle with soft edge) at cx, cy."""
        r = radius
        for y in range(int(cy - r - 1), int(cy + r + 2)):
            for x in range(int(cx - r - 1), int(cx + r + 2)):
                if 0 <= x < L.W and 0 <= y < L.H:
                    dx, dy = x - cx, y - cy
                    dist = math.hypot(dx, dy)
                    if dist <= r:
                        # Solid center
                        px[x, y] = color + (255,)
                    elif dist <= r + 1.5:
                        # Soft glow edge (alpha fade)
                        alpha = int(255 * (1 - (dist - r) / 1.5))
                        if alpha > 0:
                            existing = px[x, y]
                            px[x, y] = (color[0], color[1], color[2], alpha)

    # ---- frame ------------------------------------------------------
    def _needle(self, px, name, s):
        g = L.GAUGES[name]
        v = s.get(name)
        if v is None:
            v = g["ticks"][0][0]
        ang = angle_for(g["ticks"], v)
        cx, cy = g["pivot"]
        self._stroke(px, cx + 1, cy + 1, ang, g["length"], g["hw"], L.NEEDLE_SHADOW)
        self._stroke(px, cx, cy, ang, g["length"], g["hw"], L.NEEDLE_MAIN, L.NEEDLE_HIGHLIGHT)

    def _hub(self, px, name):
        cx, cy = L.GAUGES[name]["pivot"]
        r = L.GAUGES[name]["hub_r"]
        for y in range(int(cy - r - 1), int(cy + r + 2)):
            for x in range(int(cx - r - 1), int(cx + r + 2)):
                if 0 <= x < L.W and 0 <= y < L.H and (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    px[x, y] = self._bpx[x, y]

    # ---- frame ------------------------------------------------------
    def render(self, s, t=0.0, night=0.0, lights=None, warn_temp=85, show_odo=True):
        base = self._base_for(night)
        self._bpx = base.load()
        f = base.copy()
        px = f.load()
        # 1) digital readouts first, so the needles can sweep over them
        vals = {"fps": s.get("fps"), "ms": s.get("ms"), "cpu_temp": s.get("cpu_temp"),
                "odo": s.get("uptime")}
        for key, pos in L.READOUTS.items():
            if key == "odo" and not show_odo:
                continue
            self._text_right(px, pos["right"], pos["top"], fmt(vals[key], key), L.READOUT_COLOR)
        # GPU% label amber glow in night mode when VRAM ≥ 90%
        vram = s.get("vram")
        if night > 0.5 and vram is not None and vram >= 90:
            self._text_right(px, L.GPU_PCT_POS["right"], L.GPU_PCT_POS["top"], "GPU%", L.GPU_PCT_AMBER)
        # Fuel bulb (VRAM ≥ 90%) - draw glowing bulb on the cluster
        # During startup sweep, keep it on for the full sweep (bulb check)
        sweep = s.get("sweep_active", False)
        if vram is not None and (vram >= 90 or sweep):
            self._draw_fuel_bulb(px, L.FUEL_BULB_POS[0], L.FUEL_BULB_POS[1], L.FUEL_BULB_RADIUS, L.FUEL_BULB_COLOR)
        # 1b) warning lights (tiles from lights/), under the needles
        for img, lx, ly in (lights or ()):
            f.paste(img, (lx, ly), img)
        px = f.load()
        # 2) small temp needle, then the big needles on top of it and of the LCD
        for name in ("gtemp", "ram", "vram", "gpu", "cpu"):
            self._needle(px, name, s)
        for name in L.GAUGES:
            self._hub(px, name)
        # warning arrows (temp warnings)
        blink = int(t * 2.5) % 2 == 0
        for side, flag in (("left", s.get("warn_l")), ("right", s.get("warn_r"))):
            if flag and blink:
                x, y, w, h = L.ARROWS[side]
                for yy in range(y, y + h):
                    for xx in range(x, x + w):
                        if max(px[xx, yy][:3]) >= 50:
                            px[xx, yy] = L.WARN_COLOR + (255,)
        # Blinkers now rendered via lights system (Left_Arrow.png / Right_Arrow.png)
        return f
