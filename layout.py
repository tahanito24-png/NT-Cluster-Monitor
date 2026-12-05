"""
Every number that ties the code to YOUR pixel art lives here.
If you redraw the cluster, this is the only file you should need to touch.
Coordinates are pixels in the 480x216 base image.
Angles are degrees, clockwise from 12 o'clock.
"""

BASE_IMAGE = "cluster_306_base.png"
NIGHT_IMAGE = "cluster_306_night.png"   # optional: night version of the base art
NIGHT_FADE_SPEED = 2.5                  # higher = faster day/night fade
W, H = 480, 216

# (value, needle angle) pairs measured from the ticks in the art.
# The needle interpolates between them, so uneven tick spacing is handled.
MAIN_TICKS = [(0, -152), (10, -125.8), (20, -97), (30, -72.2), (40, -42.8),
              (50, -15.8), (60, 15.8), (70, 42.8), (80, 72.8), (90, 97),
              (100, 125.8)]
RAM_TICKS = [(0, -65), (30, -32.5), (60, 0), (90, 32.5), (100, 43.3)]
VRAM_TICKS = [(0, -88), (20, -60.8), (40, -33.2), (60, -1), (80, 32), (100, 60.2)]
GTEMP_TICKS = [(35, -69), (40, -57.5), (65, 0), (90, 58), (95, 69)]  # degrees C

# pivot = hub centre, length = needle length, hub_r = radius of the hub that
# is pasted back over the needle root, hw = needle half-width at base / tip.
GAUGES = {
    "cpu":   dict(pivot=(154.5, 98.0),  length=50, hub_r=11.5, hw=(1.4, 0.6), ticks=MAIN_TICKS),
    "gpu":   dict(pivot=(324.0, 98.0),  length=50, hub_r=11.5, hw=(1.4, 0.6), ticks=MAIN_TICKS),
    "ram":   dict(pivot=(56.0, 150.0),  length=27, hub_r=7.5,  hw=(1.1, 0.5), ticks=RAM_TICKS),
    "vram":  dict(pivot=(423.5, 150.0), length=27, hub_r=7.5,  hw=(1.1, 0.5), ticks=VRAM_TICKS),
    "gtemp": dict(pivot=(324.5, 134.0), length=15, hub_r=4.0,  hw=(0.9, 0.45), ticks=GTEMP_TICKS),
}

NEEDLE_MAIN = (255, 72, 40)
NEEDLE_HIGHLIGHT = (255, 150, 110)
NEEDLE_SHADOW = (22, 22, 22)

# Digital readouts: right edge x and top y of a 5x7 pixel font.
READOUTS = {
    "fps":      dict(right=237, top=53),
    "ms":       dict(right=237, top=71),
    "cpu_temp": dict(right=159, top=130),
    "odo":      dict(right=176, top=142),
}
READOUT_COLOR = (255, 176, 32)
# Amber glow for GPU% label in night mode when VRAM critical
GPU_PCT_AMBER = (255, 176, 0)
GPU_PCT_POS = dict(right=338, top=65)   # "GPU%" label position (5x7 font, right-aligned)
# Fuel bulb (VRAM ≥ 90%) - painted on base/night art at this position
FUEL_BULB_POS = (401, 148)      # center coordinates
FUEL_BULB_RADIUS = 3            # pixels
FUEL_BULB_COLOR = (255, 176, 0) # amber
SHOW_ODOMETER = True            # lower LCD shows PC uptime in hours, like an odometer

# Turn-signal arrows used as warning lights (x, y, w, h).
ARROWS = {"left": (195, 33, 12, 9), "right": (273, 33, 12, 9)}
WARN_COLOR = (255, 176, 0)
WARN_TEMP = 85                  # left arrow: CPU temp, right arrow: GPU temp (deg C)

SWEEP_TIME = 1.6                # startup needle sweep, like a real cluster self-test
NEEDLE_SPEED = 9.0              # higher = snappier needles
FPS_CAP = 30                    # overlay refresh rate

# ---- warning lights / sensors
LIGHTS_DIR = "lights"             # folder with your light PNG tiles
UNDERVOLT_TOLERANCE_MHZ = 30      # GPU curve must be this much BELOW stock to count as undervolted
PING_HOST, PING_PORT = "1.1.1.1", 443   # used to measure ping (a quick TCP connect) — override in settings.json
