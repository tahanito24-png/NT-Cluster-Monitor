# NT Cluster Monitor

A floating instrument cluster overlay for PC system monitoring. (Now is based on the 306 GTI, other themes will be added in future updates.)

![Preview](https://img.shields.io/badge/Windows-10%2F11-blue) ![Python](https://img.shields.io/badge/Python-3.10%2B-green) ![License](https://img.shields.io/badge/License-Custom-yellow)

---

## Features

| Gauge / Light | Source | Threshold |
|---------------|--------|-----------|
| **CPU load** (needle) | psutil | 0–100% |
| **GPU load** (needle) | NVML (NVIDIA) / LHM (AMD/Intel) | 0–100% |
| **RAM** (small needle) | psutil | 0–100% |
| **VRAM** (small needle) | NVML / LHM | 0–100% |
| **GPU temp** (tiny needle) | NVML / LHM | 35–95°C |
| **CPU temp** (LCD) | LibreHardwareMonitor | — |
| **FPS / Frametime** (Central LCD) | RTSS (RivaTuner) | — |
| **Lifetime odometer** (lower LCD) | Uptime | Hours running |

### Warning Lights (14 total)

| Light | Trigger |
|-------|---------|
| 🟢 **Low C: space** | C: drive ≥ 90% |
| 🟡 **Low memory** | Available RAM ≤ 1 GB |
| 🔴 **High ping** | Ping ≥ 100ms or timeout |
| 🟢🔴 **GPU load** | Green ≥ 95%, Red ≥ 99% |
| 🟢🔴 **CPU load** | Green ≥ 85%, Red ≥ 95% (critical) |
| ⚠️ **Throttling** | GPU throttle or CPU ≥ 95°C (critical) |
| 🔵 **RAM full** | RAM ≥ 85% |
| 🟣 **Storage full** | Any fixed drive ≥ 90% |
| ⚡ **Low 12V** | 12V rail ≤ 11.4V |
| 🔧 **Undervolt applied** | Afterburner profile detects undervolt |
| 🛑 **STOP** | Any critical OR CPU≥95°C / GPU≥90°C / RAM≥97% / C:≥98% |
| ⬅️➡️ **Blinkers** | **Easter egg**: Ctrl+Left / Ctrl+Right on overlay |

### Special Modes
- **Night mode** — Off / On / Auto (scheduled), smooth fade
- **Fullscreen** — Black background, centered at max integer scale
- **Click-through lock** — Overlay becomes transparent to mouse
- **System tray** — Show/hide settings, toggle overlay, quit

---

## Requirements

| Component | Purpose | Setup |
|-----------|---------|-------|
| **Python 3.10+** | Runtime | `python.org` |
| **LibreHardwareMonitor** | CPU temp, GPU (AMD/Intel), voltages | Run as **Administrator**, enable *Options → Remote Web Server* (default `http://localhost:8085/data.json`) |
| **RTSS (RivaTuner Statistics Server)** | FPS / Frametime | Install with MSI Afterburner or standalone; must be running |
| **MSI Afterburner** (optional) | Undervolt detection, GPU fan curve | Enable *Profile → Save*; profile auto-detected |
| **NVIDIA GPU** | GPU load, VRAM, temp via NVML | Drivers installed (works out of the box) |

---

## Quick Start

```bash
# 1. Clone / download
cd cluster_monitor

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run
python main.py
```

**First run** creates `settings.json` and `lights.json` with defaults.

---

## Configuration

All settings editable via the **Settings window** (right-click overlay → *Settings window* or system tray).

### `settings.json` (auto-managed)
```json
{
  "x": 60, "y": 60,          // Overlay position
  "scale": 3,                // 1–4 (pixel multiplier)
  "locked": false,           // Click-through
  "visible": true,
  "topmost": true,
  "opacity": 100,
  "warn": 85,                // Temp warning (°C)
  "odo": true,               // Show lifetime hours
  "bg_black": false,         // Solid black bg
  "night": "auto",           // off / on / auto
  "night_start": 20, "night_end": 7,
  "fullscreen": false,
  "screen": 0,               // Monitor index
  "bulb": true,              // Startup sweep
  "lhm_url": "http://localhost:8085/data.json",
  "ping_host": "1.1.1.1", "ping_port": 443,
  "start_minimized": false,
  "autostart": false         // Windows startup
}
```

### `lights.json` (per-light rules)
Each light has position, sprite, and trigger condition (`when`). Edit in Settings → *Lights* tab or manually.

**Example — change Low memory threshold:**
```json
"pagination": {
  "label": "Low memory",
  "pos": [413, 72],
  "states": [{
    "sprite": "Pagination_ON.png",
    "when": { "key": "mem_available_mb", "lte": 1536, "margin": 100 },
    "secs": 5
  }]
}
```

---

## Building the Executable

```bash
# Install PyInstaller
pip install pyinstaller

# Build (from repo root)
pyinstaller cluster_monitor.spec

# Output: dist/cluster_monitor.exe
```

**Includes:** `lights/`, `Dash_Lights/`, `cluster_306_base.png`, `cluster_306_night.png`, `layout.py`, `renderer.py`, `sensors.py`, `lights.py`, `lights.json`, `settings.json`

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| **No CPU temp** | Run LibreHardwareMonitor as Admin, enable Remote Web Server |
| **No FPS** | Start RTSS before launching; FPS appears only in-game |
| **Undervolt light off** | Apply profile in Afterburner, save; light checks `VEN_10DE*.cfg` |
| **Overlay off-screen** | Right-click tray → *Show Settings* → *Reset position* |
| **High memory light false** | Threshold is 1 GB available; close apps or raise `lte` in `lights.json` |
| **Blinkers not working** | Click overlay once (grabs focus), then Ctrl+← / Ctrl+→ |

---

## License

See [LICENSE](LICENSE).

---

## Credits

- **Art & concept:** TahaNT cluster recreation
- **Libraries:** PySide6, psutil, nvidia-ml-py, Pillow
- **Data sources:** LibreHardwareMonitor, RTSS, MSI Afterburner

---

## Important

- The .ico files may not match the resolution indicated in their filenames. check if so, and upscale/downscale if needed.
- The program bare files are not all open source. Please check the [LICENSE](LICENSE) for detailed informations.
- Please contact us in the following address: **tahanito24@gmail.com** for any found problems or bugs, that will help us improve and continue developing. Or, send us a feedback directly from the repo page.
