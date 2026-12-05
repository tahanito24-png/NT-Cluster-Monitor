"""
306 GTi cluster PC monitor — v1.2.0
Run:  python main.py
Opens a settings window plus the floating cluster overlay.
Right-click overlay for menu. System tray icon for quick access.
"""
import json
import math
import os
import sys
import tempfile
import time
try:
    import winreg
except Exception:
    winreg = None

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal, QLockFile, QStandardPaths, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QIcon, QPixmap, QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QSystemTrayIcon, QTabWidget,
                               QTabBar, QVBoxLayout, QWidget, QMessageBox, QTextEdit, QPlainTextEdit,
                               QLineEdit, QSizePolicy)

import layout as L
from lights import LightManager
from renderer import Renderer
from sensors import Sensors

HERE = os.path.dirname(os.path.abspath(__file__))
# For frozen exe, use exe directory; for source, use source directory
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = HERE
SETTINGS = os.path.join(BASE_DIR, "settings.json")
ODOMETER = os.path.join(BASE_DIR, "odometer.json")
LIGHT_LOG = os.path.join(BASE_DIR, "light_log.json")

# Windows AppUserModelID for proper taskbar icon
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("306GTIClusterMonitor")
    except Exception:
        pass


def get_app_icon():
    """Get the application icon, works both in frozen (exe) and source mode."""
    if getattr(sys, 'frozen', False):
        # Running as PyInstaller exe - use the exe's icon resource
        exe_path = sys.executable
        icon = QIcon(exe_path)
        # Force loading all sizes from exe resources
        if icon.isNull():
            ico_path = os.path.join(HERE, "Dash_Lights", "my_icon.ico")
            if os.path.exists(ico_path):
                icon = QIcon(ico_path)
        return icon
    else:
        # Running from source - use the .ico file
        ico_path = os.path.join(HERE, "Dash_Lights", "my_icon.ico")
        if os.path.exists(ico_path):
            return QIcon(ico_path)
    # Fallback
    return QIcon()
DEFAULTS = {"x": 60, "y": 60, "scale": 3, "locked": False, "visible": True,
            "topmost": True, "opacity": 100, "warn": 85, "odo": True, "bg_black": False,
            "night": "off", "night_start": 20, "night_end": 7,
            "fullscreen": False, "screen": 0, "bulb": True,
            "lhm_url": "http://localhost:8085/data.json",
            "ping_host": "1.1.1.1", "ping_port": 443,
            "start_minimized": False,
            "autostart": False,
            "ctrl_geom": None}


# Load Silkscreen font for settings window (pixelated retro look)
# This will be initialized after QApplication is created
_SETTINGS_FONT = None
_FONT_PATH = os.path.join(HERE, "fonts", "Silkscreen-Regular.ttf")


def _init_settings_font():
    """Initialize the settings font. Must be called after QApplication is created."""
    global _SETTINGS_FONT
    if _SETTINGS_FONT is not None:
        return

    # Try multiple locations for the font file
    font_paths = [
        _FONT_PATH,  # Source/dev path
    ]
    if getattr(sys, 'frozen', False):
        # PyInstaller frozen exe - check MEIPASS first (where datas are extracted)
        meipass_font = os.path.join(sys._MEIPASS, "fonts", "Silkscreen-Regular.ttf")
        font_paths.insert(0, meipass_font)
        # Also check next to exe (for installed version)
        exe_font = os.path.join(os.path.dirname(sys.executable), "fonts", "Silkscreen-Regular.ttf")
        font_paths.insert(1, exe_font)

    print(f"DEBUG: Checking font paths: {font_paths}", file=sys.stderr)
    for path in font_paths:
        print(f"DEBUG: Checking {path} -> exists: {os.path.exists(path)}", file=sys.stderr)
        if os.path.exists(path):
            font_id = QFontDatabase.addApplicationFont(path)
            if font_id != -1:
                families = QFontDatabase.applicationFontFamilies(font_id)
                if families:
                    _SETTINGS_FONT = QFont(families[0], 9)
                    _SETTINGS_FONT.setStyleHint(QFont.StyleHint.Monospace)
                    print(f"Loaded Silkscreen font from: {path}", file=sys.stderr)
                    return

    # Fallback: try to load by family name if already registered
    if QFontDatabase().hasFamily("Silkscreen"):
        _SETTINGS_FONT = QFont("Silkscreen", 9)
        _SETTINGS_FONT.setStyleHint(QFont.StyleHint.Monospace)
        print("Loaded Silkscreen font by family name", file=sys.stderr)
        return

    print("WARNING: Silkscreen font not found!", file=sys.stderr)


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in data.items():
            if k in DEFAULTS and type(v) is type(DEFAULTS[k]):
                s[k] = v
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(s, f)
    except Exception:
        pass


# ---- lifetime odometer: hours the cluster has been running, never resets ----------
def load_odometer():
    for path in (ODOMETER, ODOMETER + ".bak"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                h = float(json.load(f)["hours"])
            if h >= 0 and math.isfinite(h):
                return h
        except Exception:
            continue
    return 0.0


def save_odometer(hours):
    try:
        tmp = ODOMETER + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"hours": round(hours, 4)}, f)
        if os.path.exists(ODOMETER):
            try:
                os.replace(ODOMETER, ODOMETER + ".bak")      # keep one backup, just in case
            except OSError:
                pass
        os.replace(tmp, ODOMETER)
    except Exception:
        pass


# ---- light log: stores each light that activated with its trigger value ------------
def load_light_log():
    try:
        with open(LIGHT_LOG, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def save_light_log(entries):
    try:
        tmp = LIGHT_LOG + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries, f, indent=2)
        os.replace(tmp, LIGHT_LOG)
    except Exception:
        pass


def log_light_event(entries, light_name, light_label, trigger_key, trigger_value, state_spec, now):
    """Add a light activation event to the log."""
    entry = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "light": light_name,
        "label": light_label,
        "trigger": trigger_key,
        "value": trigger_value,
        "state": state_spec.get("sprite", ""),
        "critical": state_spec.get("critical", False),
        "secs": state_spec.get("secs", 0)
    }
    entries.append(entry)
    # Keep only last 500 entries
    if len(entries) > 500:
        entries[:] = entries[-500:]


# ------------------------------------------------------------------ engine
class Engine(QObject):
    """Reads sensors, evaluates lights, smooths needles, renders frames. No windows in here."""
    frame = Signal(QImage)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.warn_temp = cfg.get("warn", 85)
        self.show_odo = cfg.get("odo", True)
        self.renderer = Renderer(os.path.join(HERE, L.BASE_IMAGE), os.path.join(HERE, L.NIGHT_IMAGE))
        self.lights = LightManager(HERE)
        self.sensors = Sensors(lhm_url=cfg.get("lhm_url", "http://localhost:8085/data.json"),
                            ping_host=cfg.get("ping_host", "1.1.1.1"),
                            ping_port=cfg.get("ping_port", 443))
        self.sensors.start()
        self.disp = {k: g["ticks"][0][0] for k, g in L.GAUGES.items()}
        self.night_mode, self.night_start, self.night_end, self.night_level = "off", 20, 7, 0.0
        self.odo = load_odometer()
        self._odo_saved = time.time()
        # Light log
        self.light_log = load_light_log()
        self._light_log_saved = time.time()
        self._last_light_states = {}  # name -> active state index (or -1)
        self.t0 = self.last = time.perf_counter()
        self.restart_sweep()
        self.last_bytes = None
        self.qimg = None
        self._err = False
        # Blinker easter egg
        self._blinker_side = None
        self._blinker_end = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(int(1000 / L.FPS_CAP))

    def save_odometer(self):
        save_odometer(self.odo)
        self._odo_saved = time.time()

    def _night_target(self):
        if self.night_mode == "on":
            return 1.0
        if self.night_mode == "auto":
            h, a, b = time.localtime().tm_hour, self.night_start, self.night_end
            return 1.0 if ((h >= a or h < b) if a > b else (a <= h < b)) else 0.0
        return 0.0

    def restart_sweep(self):
        self.t0 = time.perf_counter()
        if self.cfg["bulb"]:                              # bulb check: every light on during the sweep
            self.lights.bulb_until = time.time() + L.SWEEP_TIME

    def trigger_blinker(self, side):
        """Easter egg: trigger turn signal for 3 cycles (Ctrl+Left/Right on overlay)"""
        if side in ("left", "right"):
            self._blinker_side = side
            self._blinker_end = time.time() + 2.4  # ~3 blinks at 0.8s each

    def _targets(self, s, now):
        t = now - self.t0
        if t < L.SWEEP_TIME:
            k = 1 - abs(2 * t / L.SWEEP_TIME - 1)
            gt = L.GAUGES["gtemp"]["ticks"]
            return {"cpu": 100 * k, "gpu": 100 * k, "ram": 100 * k, "vram": 100 * k,
                    "gtemp": gt[0][0] + k * (gt[-1][0] - gt[0][0])}
        g = lambda key, d=0.0: s.get(key) if s.get(key) is not None else d
        return {"cpu": g("cpu"), "gpu": g("gpu"), "ram": g("ram"), "vram": g("vram"),
                "gtemp": g("gtemp", L.GAUGES["gtemp"]["ticks"][0][0])}

    def tick(self):
        try:
            now = time.perf_counter()
            raw_dt = now - self.last
            dt = min(0.1, raw_dt)
            self.last = now
            if 0 < raw_dt < 5:                            # ignore sleep/hibernate gaps
                self.odo += raw_dt / 3600.0
            if time.time() - self._odo_saved > 60:
                self.save_odometer()
            s = dict(self.sensors.read())
            # Blinker easter egg - must be in sensor data BEFORE lights.update()
            if self._blinker_side and time.time() < self._blinker_end:
                s["blinker"] = self._blinker_side
            else:
                self._blinker_side = None
            self.lights.update(s)
            # --- Light logging: record newly activated lights ---
            wall_now = time.time()
            for lt in self.lights.lights.values():
                i = self.lights.shown_state(lt, wall_now)
                last_i = self._last_light_states.get(lt.name, -1)
                if i >= 0 and i != last_i:
                    # Light just turned on (or changed state)
                    state_spec = lt.spec["states"][i]
                    trigger_key = "unknown"
                    trigger_value = None
                    # Try to find which key triggered this light
                    when = state_spec.get("when", {})
                    if "key" in when:
                        trigger_key = when["key"]
                        trigger_value = s.get(trigger_key)
                    elif "any" in when:
                        for cond in when["any"]:
                            if "key" in cond:
                                trigger_key = cond["key"]
                                trigger_value = s.get(trigger_key)
                                break
                    elif "all" in when:
                        for cond in when["all"]:
                            if "key" in cond:
                                trigger_key = cond["key"]
                                trigger_value = s.get(trigger_key)
                                break
                    elif when.get("critical"):
                        trigger_key = "critical"
                        trigger_value = True
                    log_light_event(self.light_log, lt.name, lt.label, trigger_key, trigger_value, state_spec, wall_now)
                self._last_light_states[lt.name] = i
            # Save light log periodically (every 30 seconds)
            if wall_now - self._light_log_saved > 30:
                save_light_log(self.light_log)
                self._light_log_saved = wall_now
            k = 1 - math.exp(-dt * L.NEEDLE_SPEED)
            for name, target in self._targets(s, now).items():
                self.disp[name] += (target - self.disp[name]) * k
            state = dict(self.disp)
            state.update(fps=s.get("fps"), ms=s.get("ms"), cpu_temp=s.get("cpu_temp"),
                         uptime=self.odo)                 # lower LCD = lifetime odometer (hours)
            state["warn_l"] = (s.get("cpu_temp") or 0) >= self.warn_temp
            state["warn_r"] = (s.get("gtemp") or 0) >= self.warn_temp
            state["sweep_active"] = (now - self.t0) < L.SWEEP_TIME
            self.night_level += (self._night_target() - self.night_level) * (1 - math.exp(-dt * L.NIGHT_FADE_SPEED))
            data = self.renderer.render(state, now - self.t0, self.night_level,
                                        self.lights.draw_list(), self.warn_temp, self.show_odo).tobytes()
            if data != self.last_bytes:
                self.last_bytes = data
                self.qimg = QImage(data, L.W, L.H, L.W * 4, QImage.Format_RGBA8888).copy()
                self.frame.emit(self.qimg)
        except Exception as ex:                           # never let a frame kill the app
            if not self._err:
                self._err = True
                print("frame error (suppressing repeats):", repr(ex), file=sys.stderr)


# ----------------------------------------------------------------- overlay
class Overlay(QWidget):
    moved = Signal()
    open_settings = Signal()
    quit_requested = Signal()
    exit_fullscreen = Signal()

    def __init__(self, cfg, engine=None):
        super().__init__()
        self.cfg, self.qimg, self.drag = cfg, None, None
        self.engine = engine
        self.setFocusPolicy(Qt.StrongFocus)
        self.apply()

    def apply(self):
        fs = self.cfg["fullscreen"]
        if self.isFullScreen():
            self.showNormal()
        self.setAttribute(Qt.WA_TranslucentBackground, not fs)
        # Allow focus for key events (easter egg) — only disable when locked (click-through)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)
        if fs:
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)   # normal window so Esc/alt-tab work
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            screens = QGuiApplication.screens()
            scr = screens[min(max(self.cfg["screen"], 0), len(screens) - 1)]
            self.setGeometry(scr.geometry())
            self.setWindowOpacity(1.0)
            if self.cfg["visible"]:
                self.showFullScreen()
                self.activateWindow()
                self.setFocus()
            else:
                self.hide()
            return
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.cfg["topmost"]:
            flags |= Qt.WindowStaysOnTopHint
        if self.cfg["locked"]:
            flags |= Qt.WindowTransparentForInput          # click-through
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)  # no focus when locked
        self.setWindowFlags(flags)
        self.setFixedSize(L.W * self.cfg["scale"], L.H * self.cfg["scale"])
        self.setWindowOpacity(self.cfg["opacity"] / 100.0)
        self.move(self.cfg["x"], self.cfg["y"])
        self.show() if self.cfg["visible"] else self.hide()

    def set_frame(self, img):
        self.qimg = img
        self.update()

    def paintEvent(self, _):
        if self.qimg is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        if self.cfg["fullscreen"]:
            p.fillRect(self.rect(), Qt.black)
            k = max(1, min(self.width() // L.W, self.height() // L.H))   # biggest crisp integer scale
            tw, th = L.W * k, L.H * k
            p.drawImage(QRect((self.width() - tw) // 2, (self.height() - th) // 2, tw, th), self.qimg)
            return
        if self.cfg["bg_black"]:
            p.fillRect(self.rect(), Qt.black)               # solid black instead of see-through
        p.drawImage(self.rect(), self.qimg)

    def keyPressEvent(self, e):
        # Easter egg: Ctrl+Left/Right = blinkers
        if e.modifiers() & Qt.ControlModifier:
            if e.key() == Qt.Key_Left:
                self.engine.trigger_blinker("left")
                return
            elif e.key() == Qt.Key_Right:
                self.engine.trigger_blinker("right")
                return
        if e.key() == Qt.Key_Escape and self.cfg["fullscreen"]:
            self.exit_fullscreen.emit()
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.cfg["fullscreen"]:
            self.exit_fullscreen.emit()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.cfg["fullscreen"]:
            self.drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setFocus()  # grab focus for key events (easter egg)
        elif e.button() == Qt.RightButton:
            m = QMenu()
            if self.cfg["fullscreen"]:
                m.addAction("Exit fullscreen", self.exit_fullscreen.emit)
            m.addAction("Settings window", self.open_settings.emit)
            m.addAction("Quit", self.quit_requested.emit)
            m.exec(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, e):
        if self.drag is not None:
            self.drag = None
            self.cfg["x"], self.cfg["y"] = self.x(), self.y()
            self.moved.emit()


# ---------------------------------------------------------------- settings
class Preview(QWidget):
    """Live preview. In 'edit positions' mode you can drag a light (or nudge with arrow keys)."""
    selected = Signal(str)
    changed = Signal()

    def __init__(self, lights):
        super().__init__()
        self.img, self.lights, self.sel, self.drag = None, lights, None, None
        self.setFixedSize(L.W, L.H)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_frame(self, img):
        self.img = img
        self.update()

    def paintEvent(self, _):
        if self.img is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(self.rect(), self.img)
        if self.lights.edit_mode and self.sel in self.lights.lights:
            lt = self.lights.lights[self.sel]
            x0, y0, x1, y1 = lt.states[-1].bbox
            p.setPen(QPen(QColor(255, 106, 61), 1, Qt.DashLine))
            p.drawRect(lt.pos[0] + x0 - 1, lt.pos[1] + y0 - 1, x1 - x0 + 1, y1 - y0 + 1)

    def mousePressEvent(self, e):
        if not self.lights.edit_mode:
            return
        pt = e.position().toPoint()
        self.setFocus()
        name = self.lights.hit_test(pt.x(), pt.y())
        if name:
            lt = self.lights.lights[name]
            self.sel, self.drag = name, (pt.x() - lt.pos[0], pt.y() - lt.pos[1])
            self.selected.emit(name)
            self.update()

    def mouseMoveEvent(self, e):
        if self.drag and self.sel:
            pt = e.position().toPoint()
            self.lights.set_pos(self.sel, pt.x() - self.drag[0], pt.y() - self.drag[1])
            self.changed.emit()

    def mouseReleaseEvent(self, e):
        if self.drag:
            self.drag = None
            self.lights.save_positions()
            self.changed.emit()

    def keyPressEvent(self, e):
        d = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if d and self.lights.edit_mode and self.sel in self.lights.lights:
            lt = self.lights.lights[self.sel]
            self.lights.set_pos(self.sel, lt.pos[0] + d[0], lt.pos[1] + d[1])
            self.lights.save_positions()
            self.changed.emit()
        else:
            super().keyPressEvent(e)


STYLE = """
QWidget { background:#1c1c1e; color:#e4e4e4; }
QGroupBox { border:1px solid #3a3a3d; border-radius:6px; margin-top:12px; padding:10px 8px 8px 8px; }
QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; color:#ff6a3d; font-weight:bold; }
QPushButton { background:#2d2d30; border:1px solid #4a4a4e; border-radius:5px; padding:5px 10px; }
QPushButton:hover { background:#3a3a3e; border-color:#ff6a3d; }
QPushButton:checked { background:#7a2e18; border-color:#ff6a3d; }
QSpinBox, QComboBox { background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; padding:2px 4px; }
QSlider::groove:horizontal { height:4px; background:#3a3a3d; border-radius:2px; }
QSlider::handle:horizontal { background:#ff6a3d; width:14px; margin:-6px 0; border-radius:7px; }
QCheckBox::indicator { width:15px; height:15px; }
QScrollArea { border:none; }
QTabWidget::pane { border:1px solid #3a3a3d; border-radius:6px; top:-1px; }
QTabBar::tab { background:#25252a; padding:6px 14px; border:1px solid #3a3a3d; border-bottom:none;
               border-top-left-radius:6px; border-top-right-radius:6px; margin-right:2px; }
QTabBar::tab:selected { background:#1c1c1e; color:#ff6a3d; }
"""


class Control(QWidget):
    def __init__(self, cfg, engine, overlay):
        super().__init__()
        self.cfg, self.engine, self.overlay, self.lights = cfg, engine, overlay, engine.lights
        self.setWindowTitle("NT cluster monitor")
        self.setWindowIcon(get_app_icon())
        # Ensure normal window flags for taskbar visibility
        self.setWindowFlags(Qt.Window | Qt.WindowMinimizeButtonHint | Qt.WindowCloseButtonHint)
        # Apply Silkscreen font to entire settings window (recursively to all children)
        if _SETTINGS_FONT:
            self.setFont(_SETTINGS_FONT)
            QApplication.setFont(_SETTINGS_FONT, "Control")  # Apply to all Control widgets
        self.setStyleSheet(STYLE)

        self.preview = Preview(self.lights)
        sens = QGroupBox("Live sensors")
        grid = QGridLayout(sens)
        self.vals = {}
        rows = [("cpu", "CPU load"), ("cpu_temp", "CPU temp"), ("gpu", "GPU load"),
                ("gtemp", "GPU temp"), ("ram", "RAM used"), ("vram", "VRAM used"),
                ("fps", "FPS"), ("ms", "Frametime")]
        for i, (key, name) in enumerate(rows):
            r, c = i % 4, (i // 4) * 2
            grid.addWidget(QLabel(name), r, c)
            self.vals[key] = QLabel("--")
            self.vals[key].setStyleSheet("color:#ffb020; font-weight:bold;")
            grid.addWidget(self.vals[key], r, c + 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.RichText)
        sg = QGroupBox("Data sources")
        QVBoxLayout(sg).addWidget(self.status)

        tabs = QTabWidget()
        tabs.addTab(self._tab_overlay(), "Overlay")
        tabs.addTab(self._tab_gauges(), "Gauges")
        tabs.addTab(self._tab_lights(), "Lights")
        tabs.addTab(self._tab_about(), "About")
        # Don't mutate layout module; pass via engine/renderer instead
        self.warn_temp = cfg["warn"]
        self.show_odo = cfg["odo"]

        btns = QHBoxLayout()
        b1, b2, b3, b4 = QPushButton("Test sweep"), QPushButton("Reset position"), QPushButton("Reset ALL settings"), QPushButton("Quit")
        b1.clicked.connect(self.engine.restart_sweep)
        b2.clicked.connect(self.reset_position)
        b3.clicked.connect(self.reset_all_settings)
        b4.clicked.connect(QApplication.instance().quit)
        for b in (b1, b2, b3, b4):
            btns.addWidget(b)

        left = QVBoxLayout()
        left.addWidget(self.preview)
        left.addWidget(sens)
        left.addWidget(sg)
        left.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(tabs)
        right.addLayout(btns)
        main = QHBoxLayout(self)
        main.addLayout(left)
        main.addLayout(right)

        # Restore window geometry
        geom = self.cfg.get("ctrl_geom")
        if geom:
            self.restoreGeometry(bytes.fromhex(geom))
        else:
            self.resize(1000, 700)

        engine.frame.connect(self.preview.set_frame)
        if engine.qimg is not None:
            self.preview.set_frame(engine.qimg)
        self.preview.selected.connect(self._sel_changed)
        self.preview.changed.connect(lambda: self._sel_changed(self.preview.sel))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    # ---- tabs -------------------------------------------------------
    def _tab_overlay(self):
        w = QWidget()
        v = QVBoxLayout(w)
        cfg = self.cfg
        self.cb_show = self._check("Show overlay on screen", "visible")
        self.cb_top = self._check("Always on top", "topmost")
        self.cb_lock = self._check("Lock (click-through, can't be dragged)", "locked")
        self.cb_bg = self._check("Solid black background (not transparent)", "bg_black", apply=False)
        self.cb_bg.toggled.connect(self._bg_changed)
        for cb in (self.cb_show, self.cb_top, self.cb_lock, self.cb_bg):
            v.addWidget(cb)
        self.cb_start_min = self._check("Start minimized (settings window hidden)", "start_minimized", apply=False)
        self.cb_start_min.toggled.connect(lambda v: (self.cfg.__setitem__("start_minimized", v), save_settings(self.cfg)))
        v.addWidget(self.cb_start_min)
        self.cb_autostart = self._check("Start at login (auto-start)", "autostart", apply=False)
        self.cb_autostart.toggled.connect(self._autostart_changed)
        v.addWidget(self.cb_autostart)
        self.lbl_size = QLabel()
        self.sl_size = self._slider(1, 4, cfg["scale"], self._size_changed)
        self.lbl_op = QLabel()
        self.sl_op = self._slider(30, 100, cfg["opacity"], self._opacity_changed)
        for x in (self.lbl_size, self.sl_size, self.lbl_op, self.sl_op):
            v.addWidget(x)
        self._size_changed(cfg["scale"], save=False)
        self._opacity_changed(cfg["opacity"], save=False)

        fg = QGroupBox("Fullscreen")
        fl = QVBoxLayout(fg)
        self.cb_fs = self._check("Fullscreen on black", "fullscreen", apply=False)
        self.cb_fs.toggled.connect(self._fs_changed)
        fl.addWidget(self.cb_fs)
        row = QHBoxLayout()
        row.addWidget(QLabel("Monitor"))
        self.cmb_screen = QComboBox()
        for i, s in enumerate(QGuiApplication.screens()):
            self.cmb_screen.addItem("Screen %d  (%d\u00d7%d)" % (i + 1, s.geometry().width(), s.geometry().height()))
        self.cmb_screen.setCurrentIndex(min(cfg["screen"], max(0, self.cmb_screen.count() - 1)))
        self.cmb_screen.currentIndexChanged.connect(self._screen_changed)
        row.addWidget(self.cmb_screen, 1)
        fl.addLayout(row)
        hint = QLabel("Everything goes black and the cluster is centered at the biggest crisp size. "
                      "Press Esc or double-click it to leave.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9a9a9f;")
        fl.addWidget(hint)
        v.addWidget(fg)
        v.addStretch(1)
        return w

    def _tab_gauges(self):
        w = QWidget()
        v = QVBoxLayout(w)
        cfg = self.cfg
        ag = QGroupBox("Gauges")
        al = QVBoxLayout(ag)
        row = QHBoxLayout()
        row.addWidget(QLabel("Warning arrows blink at (\u00b0C)"))
        self.sp_warn = QSpinBox()
        self.sp_warn.setRange(50, 110)
        self.sp_warn.setValue(cfg["warn"])
        self.sp_warn.valueChanged.connect(self._warn_changed)
        row.addWidget(self.sp_warn)
        al.addLayout(row)
        self.cb_odo = self._check("Lifetime odometer (lower LCD)", "odo", apply=False)
        self.cb_odo.toggled.connect(self._odo_changed)
        al.addWidget(self.cb_odo)
        v.addWidget(ag)

        ng = QGroupBox("Night mode")
        nl = QVBoxLayout(ng)
        self.cmb_night = QComboBox()
        self.cmb_night.addItems(["Off", "On", "Auto (by time of day)"])
        self.cmb_night.setCurrentIndex({"off": 0, "on": 1, "auto": 2}.get(cfg["night"], 0))
        nl.addWidget(self.cmb_night)
        nrow = QHBoxLayout()
        self.sp_ns, self.sp_ne = QSpinBox(), QSpinBox()
        for sp, key in ((self.sp_ns, "night_start"), (self.sp_ne, "night_end")):
            sp.setRange(0, 23)
            sp.setSuffix(":00")
            sp.setValue(cfg[key])
        nrow.addWidget(QLabel("Night from"))
        nrow.addWidget(self.sp_ns)
        nrow.addWidget(QLabel("to"))
        nrow.addWidget(self.sp_ne)
        nl.addLayout(nrow)
        self.cmb_night.currentIndexChanged.connect(self._night_changed)
        self.sp_ns.valueChanged.connect(self._night_changed)
        self.sp_ne.valueChanged.connect(self._night_changed)
        self._night_changed()
        v.addWidget(ng)

        # LHM URL
        lg = QGroupBox("LibreHardwareMonitor")
        ll = QVBoxLayout(lg)
        ll.addWidget(QLabel("Remote Web Server URL"))
        self.le_lhm = QLineEdit(cfg.get("lhm_url", "http://localhost:8085/data.json"))
        self.le_lhm.textChanged.connect(self._lhm_changed)
        ll.addWidget(self.le_lhm)
        v.addWidget(lg)

        # Ping target
        pg = QGroupBox("Ping target")
        pl = QVBoxLayout(pg)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Host"))
        self.le_ping_host = QLineEdit(cfg.get("ping_host", "1.1.1.1"))
        self.le_ping_host.textChanged.connect(self._ping_changed)
        prow.addWidget(self.le_ping_host)
        prow.addWidget(QLabel("Port"))
        self.sp_ping_port = QSpinBox()
        self.sp_ping_port.setRange(1, 65535)
        self.sp_ping_port.setValue(cfg.get("ping_port", 443))
        self.sp_ping_port.valueChanged.connect(self._ping_changed)
        prow.addWidget(self.sp_ping_port)
        pl.addLayout(prow)
        v.addWidget(pg)

        v.addStretch(1)
        return w

    def _tab_lights(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QGroupBox("Test")
        tl = QVBoxLayout(top)
        self.btn_all = QPushButton("Test ALL lights")
        self.btn_all.setCheckable(True)
        self.btn_all.toggled.connect(self._test_all)
        tl.addWidget(self.btn_all)
        row = QHBoxLayout()
        self.cb_bulb = self._check("Bulb check at startup", "bulb", apply=False)
        self.cb_bulb.toggled.connect(lambda v_: (self.cfg.__setitem__("bulb", v_), save_settings(self.cfg)))
        bb = QPushButton("Run bulb check")
        bb.clicked.connect(self.engine.restart_sweep)
        row.addWidget(self.cb_bulb)
        row.addWidget(bb)
        tl.addLayout(row)
        v.addWidget(top)

        pg = QGroupBox("Positions")
        pl = QVBoxLayout(pg)
        self.cb_edit = QCheckBox("Edit positions (drag a light in the preview)")
        self.cb_edit.toggled.connect(self._edit_mode)
        self.lbl_sel = QLabel("Click a light in the preview, drag it, or nudge it with the arrow keys.")
        self.lbl_sel.setWordWrap(True)
        self.lbl_sel.setStyleSheet("color:#9a9a9f;")
        pl.addWidget(self.cb_edit)
        pl.addWidget(self.lbl_sel)
        v.addWidget(pg)

        ig = QGroupBox("Each light (click Test to cycle: off \u2192 on)")
        il = QGridLayout(ig)
        self.light_btns, self.light_stat = {}, {}
        for i, (name, lt) in enumerate(self.lights.lights.items()):
            il.addWidget(QLabel(lt.label), i, 0)
            st = QLabel("off")
            self.light_stat[name] = st
            il.addWidget(st, i, 1)
            b = QPushButton("Test")
            b.setFixedSize(90, 24)
            b.clicked.connect(lambda _=False, n=name: self._cycle(n))
            self.light_btns[name] = b
            il.addWidget(b, i, 2)
        v.addWidget(ig)
        v.addStretch(1)
        sa = QScrollArea()                      # scrolls instead of making the window taller than your screen
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setWidget(w)
        sa.setMinimumHeight(430)
        return sa

    def _tab_about(self):
        """About tab with links to documentation and project info."""
        w = QWidget()
        # Apply Silkscreen font to entire About tab
        if _SETTINGS_FONT:
            w.setFont(_SETTINGS_FONT)
        v = QVBoxLayout(w)

        # Title
        title = QLabel("NT cluster monitor")
        title.setStyleSheet("font-weight:bold; color:#ff6a3d;")
        title.setAlignment(Qt.AlignCenter)
        v.addWidget(title)

        version = QLabel("v1.0.0")
        version.setStyleSheet("color:#9a9a9f;")
        version.setAlignment(Qt.AlignCenter)
        v.addWidget(version)

        v.addSpacing(20)

        # Description
        desc = QLabel(
            "A floating instrument cluster overlay for PC monitoring.<br>"
            "Shows CPU/GPU/RAM/VRAM loads, temperatures, FPS, ping, disk usage, and more.<br>"
            "Built with Python, PySide6, and love for retro dashboards."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color:#e4e4e4;")
        desc.setAlignment(Qt.AlignCenter)
        v.addWidget(desc)

        v.addSpacing(20)

        # Embedded files section
        links_group = QGroupBox("Documentation (Embedded in App)")
        links_layout = QVBoxLayout(links_group)
        links_layout.setSpacing(10)

        # Embedded files - open from install dir (when installed), _MEIPASS (PyInstaller), or source
        import sys, os, subprocess

        def get_embedded_path(filename):
            """Get path to embedded file, checking multiple locations."""
            # 1. When installed: look in the same directory as the exe
            if getattr(sys, 'frozen', False):
                exe_dir = os.path.dirname(sys.executable)
                path = os.path.join(exe_dir, filename)
                if os.path.exists(path):
                    return path
            # 2. When running as PyInstaller bundle: _MEIPASS
            base = getattr(sys, '_MEIPASS', None)
            if base:
                path = os.path.join(base, filename)
                if os.path.exists(path):
                    return path
            # 3. When running from source: look in project root
            src_dir = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(src_dir, filename)
            if os.path.exists(path):
                return path
            # 4. GitHub workflow special case
            if filename == "build.yml":
                path = os.path.join(src_dir, ".github", "workflows", "build.yml")
                if os.path.exists(path):
                    return path
            return None

        def open_embedded(filename):
            """Open an embedded file."""
            path = get_embedded_path(filename)
            if path and os.path.exists(path):
                if sys.platform == "win32":
                    os.startfile(path)
                else:
                    subprocess.Popen(["xdg-open", path])
            else:
                # Fallback: open URL
                url_map = {
                    "README.md": "https://github.com/tahan/306-gti-cluster-monitor/blob/main/README.md",
                    "LICENSE": "https://github.com/tahan/306-gti-cluster-monitor/blob/main/LICENSE",
                    "cluster_monitor.spec": "https://github.com/tahan/306-gti-cluster-monitor/blob/main/cluster_monitor.spec",
                    "build.yml": "https://github.com/tahan/306-gti-cluster-monitor/blob/main/.github/workflows/build.yml",
                }
                QDesktopServices.openUrl(QUrl(url_map.get(filename, "https://github.com/tahan/306-gti-cluster-monitor")))

        embedded_files = [
            ("📖 README.md", "README.md"),
            ("📦 PyInstaller Spec", "cluster_monitor.spec"),
            ("⚙️ GitHub Actions Workflow", "build.yml"),
            ("📄 LICENSE", "LICENSE"),
        ]

        for label, filename in embedded_files:
            btn = QPushButton(label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background:#2d2d30; border:1px solid #4a4a4e; border-radius:5px;
                    padding:8px 12px; text-align:left; font-size:13px;
                }
                QPushButton:hover { background:#3a3a3e; border-color:#ff6a3d; }
            """)
            btn.clicked.connect(lambda _, f=filename: open_embedded(f))
            links_layout.addWidget(btn)

        # External programs - try to launch installed app, else show error + open download page
        v.addSpacing(10)
        ext_group = QGroupBox("External Programs (Required for Full Features)")
        ext_layout = QVBoxLayout(ext_group)
        ext_layout.setSpacing(10)

        def find_lhm():
            """Find LibreHardwareMonitor.exe - search in order: Downloads, Program Files, Program Files (x86), Users"""
            import glob, os
            search_paths = []

            # 1. Downloads folder
            downloads = os.path.join(os.path.expanduser("~"), "Downloads")
            search_paths.append(downloads)
            search_paths.append(os.path.join(downloads, "LibreHardwareMonitor"))

            # 2. Program Files folder
            pf = os.environ.get("ProgramFiles")
            if pf:
                search_paths.append(os.path.join(pf, "LibreHardwareMonitor"))

            # 3. Program Files (x86) folder
            pf86 = os.environ.get("ProgramFiles(x86)")
            if pf86:
                search_paths.append(os.path.join(pf86, "LibreHardwareMonitor"))

            # 4. Users folder (home directory)
            user_home = os.path.expanduser("~")
            search_paths.append(user_home)
            search_paths.append(os.path.join(user_home, "LibreHardwareMonitor"))

            # Also check common install locations
            appdata = os.environ.get("LOCALAPPDATA")
            if appdata:
                search_paths.append(os.path.join(appdata, "LibreHardwareMonitor"))
                search_paths.append(os.path.join(appdata, "Programs", "LibreHardwareMonitor"))

            for folder in search_paths:
                if os.path.isdir(folder):
                    # Look for the exe directly in the folder
                    exe_path = os.path.join(folder, "LibreHardwareMonitor.exe")
                    if os.path.isfile(exe_path):
                        return exe_path
                    # Also check subdirectories recursively
                    for root, dirs, files in os.walk(folder):
                        for file in files:
                            if file.lower() == "librehardwaremonitor.exe":
                                return os.path.join(root, file)
            return None

        def find_rtss():
            """Find RTSS.exe"""
            import glob, os
            for e in ("ProgramFiles(x86)", "ProgramFiles"):
                base = os.environ.get(e)
                if not base:
                    continue
                files = glob.glob(os.path.join(base, "RivaTuner Statistics Server", "RTSS.exe"))
                if files:
                    return files[0]
            return None

        def find_afterburner():
            """Find MSIAfterburner.exe"""
            import glob, os
            for e in ("ProgramFiles(x86)", "ProgramFiles"):
                base = os.environ.get(e)
                if not base:
                    continue
                files = glob.glob(os.path.join(base, "MSI Afterburner", "MSIAfterburner.exe"))
                if files:
                    return files[0]
            return None

        def make_program_button(label, finder, url):
            """Create button that launches program if installed, else opens download page"""
            # Check if installed at button creation time
            installed_path = finder()
            is_installed = bool(installed_path and os.path.exists(installed_path))

            if is_installed:
                btn_text = f"🚀 Launch {label.split(' ', 1)[1] if ' ' in label else label}"
                btn_style = """
                    QPushButton {
                        background:#2a5c2a; border:1px solid #4caf50; border-radius:5px;
                        padding:8px 12px; text-align:left; color:#a8f0a8; font-weight:bold;
                    }
                    QPushButton:hover { background:#3a6c3a; border-color:#66bb6a; }
                """
            else:
                btn_text = f"⬇ Install {label.split(' ', 1)[1] if ' ' in label else label}"
                btn_style = """
                    QPushButton {
                        background:#5c2a2a; border:1px solid #ff6a3d; border-radius:5px;
                        padding:8px 12px; text-align:left; color:#ffaaa8;
                    }
                    QPushButton:hover { background:#6c3a3a; border-color:#ff8a5d; }
                """

            btn = QPushButton(btn_text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(btn_style)

            def on_click():
                path = finder()  # Re-check at click time
                if path and os.path.exists(path):
                    try:
                        if sys.platform == "win32":
                            os.startfile(path)
                        else:
                            subprocess.Popen([path])
                    except Exception as e:
                        QMessageBox.warning(None, "Launch Failed", f"Could not launch {label}:\n{e}")
                else:
                    # Not installed - offer to open download page
                    reply = QMessageBox.question(
                        None, f"{label} Not Installed",
                        f"{label} is not installed on this system.\n\n"
                        f"Open download page?",
                        QMessageBox.Yes | QMessageBox.No
                    )
                    if reply == QMessageBox.Yes:
                        QDesktopServices.openUrl(QUrl(url))
            btn.clicked.connect(on_click)
            return btn

        # Add program buttons
        for label, finder, url in [
            ("LibreHardwareMonitor", find_lhm, "https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases"),
            ("RTSS (RivaTuner Statistics Server)", find_rtss, "https://www.guru3d.com/download/rtss-rivatuner-statistics-server-download/"),
            ("MSI Afterburner", find_afterburner, "https://www.msi.com/Landing/afterburner/graphics-cards"),
        ]:
            ext_layout.addWidget(make_program_button(label, finder, url))

        v.addWidget(links_group)
        v.addWidget(ext_group)

        v.addStretch(1)

        # Footer
        footer = QLabel("Developed by TahaNT, an individual developer, 2026. All rights reserved.")
        footer.setStyleSheet("color:#6a6a6f;")
        footer.setAlignment(Qt.AlignCenter)
        v.addWidget(footer)

        return w

    # ---- helpers ----------------------------------------------------
    def _check(self, text, key, apply=True):
        cb = QCheckBox(text)
        cb.setChecked(self.cfg[key])
        if apply:
            cb.toggled.connect(lambda v, k=key: self._set(k, v))
        return cb

    def _slider(self, lo, hi, val, cb):
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.valueChanged.connect(cb)
        return s

    def _set(self, key, value):
        self.cfg[key] = value
        self.overlay.apply()
        save_settings(self.cfg)

    def _size_changed(self, v, save=True):
        self.lbl_size.setText("Size: x%d  (%d\u00d7%d px)" % (v, L.W * v, L.H * v))
        if save:
            self._set("scale", v)

    def _opacity_changed(self, v, save=True):
        self.lbl_op.setText("Opacity: %d%%" % v)
        if save:
            self._set("opacity", v)

    def _fs_changed(self, v):
        self._set("fullscreen", v)
        self.raise_()                         # keep this window reachable above the fullscreen overlay
        self.activateWindow()

    def _screen_changed(self, i):
        self.cfg["screen"] = max(0, i)
        save_settings(self.cfg)
        if self.cfg["fullscreen"]:
            self.overlay.apply()
            self.raise_()

    def _warn_changed(self, v):
        self.warn_temp = v
        self.engine.warn_temp = v
        self.cfg["warn"] = v
        save_settings(self.cfg)

    def _odo_changed(self, v):
        self.show_odo = v
        self.engine.show_odo = v
        self.cfg["odo"] = v
        save_settings(self.cfg)

    def _autostart_changed(self, enabled):
        self.cfg["autostart"] = enabled
        save_settings(self.cfg)
        self._set_autostart(enabled)

    def _set_autostart(self, enabled):
        if winreg is None:
            return
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_SET_VALUE)
            app_name = "306GtiClusterMonitor"
            if enabled:
                # Use the current executable (python.exe) with main.py, or the frozen exe
                if getattr(sys, 'frozen', False):
                    cmd = f'"{sys.executable}"'
                else:
                    cmd = f'"{sys.executable}" "{os.path.join(HERE, "main.py")}"'
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception as ex:
            print(f"Auto-start registry error: {ex}", file=sys.stderr)

    def _night_changed(self, *_):
        mode = ["off", "on", "auto"][self.cmb_night.currentIndex()]
        self.sp_ns.setEnabled(mode == "auto")
        self.sp_ne.setEnabled(mode == "auto")
        self.cfg.update(night=mode, night_start=self.sp_ns.value(), night_end=self.sp_ne.value())
        self.engine.night_mode = mode
        self.engine.night_start, self.engine.night_end = self.sp_ns.value(), self.sp_ne.value()
        save_settings(self.cfg)

    def _bg_changed(self, v):
        self.cfg["bg_black"] = v
        self.overlay.update()
        save_settings(self.cfg)

    def _lhm_changed(self, text):
        self.cfg["lhm_url"] = text
        save_settings(self.cfg)
        self._restart_sensors()

    def _ping_changed(self):
        self.cfg["ping_host"] = self.le_ping_host.text()
        self.cfg["ping_port"] = self.sp_ping_port.value()
        save_settings(self.cfg)
        self._restart_sensors()

    def _restart_sensors(self):
        self.engine.sensors.stop()
        self.engine.sensors = Sensors(
            lhm_url=self.cfg.get("lhm_url", "http://localhost:8085/data.json"),
            ping_host=self.cfg.get("ping_host", "1.1.1.1"),
            ping_port=self.cfg.get("ping_port", 443)
        )
        self.engine.sensors.start()

    # ---- lights tab
    def _test_all(self, on):
        self.lights.test_all = on
        self.btn_all.setText("Stop test (all lights ON)" if on else "Test ALL lights")

    def _edit_mode(self, on):
        self.lights.edit_mode = on
        if not on:
            self.lights.save_positions()
        self.preview.update()

    def _sel_changed(self, name):
        lt = self.lights.lights.get(name)
        if lt:
            self.lbl_sel.setText("Selected: %s  at (%d, %d)  \u2014 saved to lights.json" % (lt.label, lt.pos[0], lt.pos[1]))

    def _level_name(self, lt, i):
        sprite = lt.states[i].spec.get("sprite", "").lower()
        return next((w for w in ("green", "red", "yellow") if w in sprite), "level %d" % (i + 1))

    def _cycle(self, name):
        lt = self.lights.lights[name]
        n = len(lt.states)
        nxt = (self.lights.forced.get(name, 0) + 1) % (n + 1)
        if nxt:
            self.lights.forced[name] = nxt
        else:
            self.lights.forced.pop(name, None)
        self.light_btns[name].setText("Test" if not nxt else ("ON" if n == 1 else "ON " + self._level_name(lt, nxt - 1)))

    def reset_position(self):
        self.cfg["x"], self.cfg["y"] = 60, 60
        self.overlay.apply()
        save_settings(self.cfg)

    def reset_all_settings(self):
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, "Reset ALL settings", "Reset everything to defaults?\nThis cannot be undone.",
                                QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.cfg.clear()
            self.cfg.update(DEFAULTS)
            save_settings(self.cfg)
            self.engine.warn_temp = DEFAULTS["warn"]
            self.engine.show_odo = DEFAULTS["odo"]
            self.overlay.apply()
            self.close()
            QApplication.instance().quit()  # restart needed for full reset

    def refresh(self):
        try:
            s, st = self.engine.sensors.read(), self.engine.sensors.status()

            def f(k, unit, nd=0):
                v = s.get(k)
                return "--" if v is None else "%.*f%s" % (nd, v, unit)
            self.vals["cpu"].setText(f("cpu", " %"))
            self.vals["cpu_temp"].setText(f("cpu_temp", " \u00b0C"))
            self.vals["gpu"].setText(f("gpu", " %"))
            self.vals["gtemp"].setText(f("gtemp", " \u00b0C"))
            self.vals["ram"].setText(f("ram", " %"))
            self.vals["vram"].setText(f("vram", " %"))
            self.vals["fps"].setText(f("fps", ""))
            self.vals["ms"].setText(f("ms", " ms", 1))
            for name, lt in self.lights.lights.items():       # live status of every light
                i = lt.active()
                self.light_stat[name].setText("off" if i < 0 else "<b style='color:#ff6a3d'>ON</b> " + ("" if len(lt.states) == 1 else self._level_name(lt, i)))
            good, warn = "<span style='color:#6fcf6f'>\u25cf</span> ", "<span style='color:#ff9a3c'>\u25cf</span> "
            lines = [good + "psutil: CPU, RAM, disks, pagefile"]
            lines.append(good + "NVIDIA GPU: connected" if st["nvml"] else
                         warn + "NVIDIA GPU: not found (AMD/Intel GPUs are read via LibreHardwareMonitor)")
            if not st["lhm"]:
                lines.append(warn + "LibreHardwareMonitor: not running. Needed for CPU temp: run it as "
                             "administrator and enable Options \u2192 Remote Web Server")
            elif s.get("cpu_temp") is None:
                lines.append(warn + "LibreHardwareMonitor: connected, but no CPU temperature "
                             "(try running it as administrator)")
            else:
                lines.append(good + "LibreHardwareMonitor: connected")
            if not st["rtss"]:
                lines.append(warn + "RTSS: not running. Needed for FPS and frametime")
            elif s.get("fps") is None:
                lines.append(good + "RTSS: connected, waiting for a game")
            else:
                lines.append(good + "RTSS: connected")
            uv = s.get("undervolt")
            lines.append((warn + "MSI Afterburner profile: not found (undervolt light stays off)") if uv is None else
                         good + "MSI Afterburner profile: found" + (" \u2014 undervolt detected" if uv else ""))
            pg = s.get("ping_ms")
            lines.append(good + "Ping: %.0f ms" % pg if pg is not None else warn + "Ping: no answer")
            self.status.setText("<br>".join(lines))
        except Exception:
            pass

    def closeEvent(self, e):
        self.cfg["ctrl_geom"] = bytes(self.saveGeometry().toHex()).decode()
        save_settings(self.cfg)
        QApplication.instance().quit()
        super().closeEvent(e)


def _on_screen(x, y, w, h):
    r = QRect(x, y, w, h)
    return any(s.availableGeometry().intersects(r) for s in QGuiApplication.screens())


def _make_tray_icon():
    """Create a tray icon from the application icon."""
    return get_app_icon()


# ---- First-run dependency check ---------------------------------------
FIRST_RUN_KEY = "first_run_done"
REQUIREMENTS = [
    {
        "id": "lhm",
        "name": "LibreHardwareMonitor",
        "desc": "CPU temp, GPU (AMD/Intel), voltages",
        "detect": lambda: check_lhm_running(),
        "url": "https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases",
    },
    {
        "id": "afterburner",
        "name": "MSI Afterburner",
        "desc": "Undervolt detection, GPU fan curves, RTSS included",
        "detect": lambda: check_afterburner_profile(),
        "url": "https://www.msi.com/Landing/afterburner",
    },
]


def check_lhm_running():
    """Check if LHM Remote Web Server is accessible."""
    try:
        import urllib.request, json
        with urllib.request.urlopen("http://localhost:8085/data.json", timeout=1.0) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return bool(data)
    except Exception:
        return False


def check_rtss_running():
    """Check if RTSS shared memory is accessible."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes, struct
        k = ctypes.windll.kernel32
        h = k.OpenFileMappingW(0x0004, False, "RTSSSharedMemoryV2")
        if h:
            ptr = k.MapViewOfFile(h, 0x0004, 0, 0, 0)
            k.CloseHandle(h)
            return bool(ptr)
    except Exception:
        pass
    return False


def check_afterburner_profile():
    """Check if Afterburner profile exists for NVIDIA GPU."""
    import glob, os
    for e in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(e)
        if not base:
            continue
        files = glob.glob(os.path.join(base, "MSI Afterburner", "Profiles", "VEN_10DE*.cfg"))
        if files:
            return True
    return False


def is_first_run():
    """Check if this is the first run on this PC (registry)."""
    if winreg is None:
        return False
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\306GtiClusterMonitor",
                             0, winreg.KEY_READ)
        val, _ = winreg.QueryValueEx(key, FIRST_RUN_KEY)
        winreg.CloseKey(key)
        return not bool(val)
    except FileNotFoundError:
        return True


def mark_first_run_done():
    """Mark first run as complete in registry."""
    if winreg is None:
        return
    try:
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               r"Software\306GtiClusterMonitor")
        winreg.SetValueEx(key, FIRST_RUN_KEY, 0, winreg.REG_DWORD, 1)
        winreg.CloseKey(key)
    except Exception:
        pass


class FirstRunDialog(QDialog):
    """First-run dependency check dialog."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("306 GTi Cluster Monitor — Setup")
        self.setWindowIcon(get_app_icon())
        self.setWindowModality(Qt.ApplicationModal)
        self.setMinimumWidth(480)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if _SETTINGS_FONT:
            self.setFont(_SETTINGS_FONT)
        self.setStyleSheet("""
            QDialog { background:#1c1c1e; color:#e4e4e4; }
            QLabel { color:#e4e4e4; }
            QGroupBox { color:#e4e4e4; border:1px solid #4a4a4e; border-radius:5px; margin-top:10px; }
            QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 5px; color:#ff6a3d; }
            QPushButton { background:#2d2d30; border:1px solid #4a4a4e; border-radius:5px; padding:8px 16px; color:#e4e4e4; min-width:80px; }
            QPushButton:hover { background:#3a3a3e; border-color:#ff6a3d; }
            QPushButton:pressed { background:#ff6a3d; border-color:#ff6a3d; }
            QPushButton:disabled { background:#1a1a1c; color:#666; border-color:#333; }
            QDialogButtonBox QPushButton { min-width:100px; }
        """)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        # Title
        title = QLabel("Welcome to 306 GTi Cluster Monitor")
        title.setStyleSheet("font-size:18px; font-weight:bold; color:#ff6a3d;")
        title.setWordWrap(True)
        layout.addWidget(title)

        subtitle = QLabel("Checking for required software...")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color:#9a9a9f; font-size:12px;")
        layout.addWidget(subtitle)

        # RTSS note
        rtss_note = QLabel("ℹ RTSS is bundled with MSI Afterburner installer — enable it there.")
        rtss_note.setWordWrap(True)
        rtss_note.setStyleSheet("color:#7a7a7f; font-size:11px; font-style:italic;")
        layout.addWidget(rtss_note)

        # Requirements list
        self.req_group = QGroupBox("Requirements")
        self.req_layout = QVBoxLayout(self.req_group)
        self.req_layout.setSpacing(8)
        layout.addWidget(self.req_group)

        self.req_widgets = {}
        for req in REQUIREMENTS:
            row = QHBoxLayout()
            row.setSpacing(8)
            lbl = QLabel(f"{req['name']} — {req['desc']}")
            lbl.setWordWrap(True)
            lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            row.addWidget(lbl, 1)
            btn = QPushButton("Check")
            btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _, r=req: self.check_single(r))
            row.addWidget(btn)
            status = QLabel("⏳")
            status.setAlignment(Qt.AlignCenter)
            status.setMinimumWidth(28)
            status.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            row.addWidget(status)
            self.req_group.layout().addLayout(row)
            self.req_widgets[req["id"]] = {"btn": btn, "status": status, "url": req["url"], "detect": req["detect"]}

        layout.addStretch(1)

        # Buttons
        self.button_box = QDialogButtonBox()
        self.skip_btn = self.button_box.addButton("Skip", QDialogButtonBox.RejectRole)
        self.continue_btn = self.button_box.addButton("Continue", QDialogButtonBox.AcceptRole)
        self.continue_btn.setEnabled(False)
        self.button_box.accepted.connect(self.accept)
        # Skip: proceed to app but DON'T mark first_run_done (shows again next launch)
        self.skip_btn.clicked.connect(self.skip_and_continue)
        layout.addWidget(self.button_box)

        # Auto-check on show (use 0ms to run after exec() starts event loop)
        QTimer.singleShot(0, self.check_all)

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        self.setFocus()
        QApplication.processEvents()

    def check_all(self):
        all_ok = True
        for req_id, w in self.req_widgets.items():
            self.check_single_id(req_id, w)
            if w["status"].text() != "✅":
                all_ok = False
        if all_ok:
            self.continue_btn.setEnabled(True)
            self.findChild(QLabel).setText("All set! 🎉")
            self.findChild(QLabel).setStyleSheet("color:#6fcf6f; font-size:14px; font-weight:bold;")

    def check_single(self, req):
        self.check_single_id(req["id"], self.req_widgets[req["id"]])

    def check_single_id(self, req_id, w):
        try:
            ok = w["detect"]()
        except Exception:
            ok = False
        if ok:
            w["status"].setText("✅")
            w["status"].setStyleSheet("color:#6fcf6f;")
            w["btn"].setText("Open")
            w["btn"].setEnabled(True)
            w["btn"].clicked.disconnect()
            w["btn"].clicked.connect(lambda: QDesktopServices.openUrl(QUrl(w["url"])))
        else:
            w["status"].setText("❌")
            w["status"].setStyleSheet("color:#ff6a3d;")
            w["btn"].setText("Download")
            w["btn"].setEnabled(True)
            w["btn"].clicked.disconnect()
            w["btn"].clicked.connect(lambda: QDesktopServices.openUrl(QUrl(w["url"])))

    def skip_and_continue(self):
        """Skip checks, proceed to main app, but show dialog again next launch."""
        # Call super().accept() directly to avoid mark_first_run_done()
        super().accept()

    def accept(self):
        mark_first_run_done()
        super().accept()


def main():
    # Single-instance lock
    lock_path = os.path.join(tempfile.gettempdir(), "306gticluster.lock")
    lock = QLockFile(lock_path)
    if not lock.tryLock(100):
        app = QApplication(sys.argv)  # need app for message box
        app.setWindowIcon(get_app_icon())
        QMessageBox.critical(None, "Already running",
                             "306 GTi Cluster Monitor is already running.\n"
                             "Check the system tray or taskbar.")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setWindowIcon(get_app_icon())
    app.setQuitOnLastWindowClosed(False)  # keep running when settings window closed

    # Initialize settings font after QApplication is created
    _init_settings_font()

    # Apply Silkscreen font globally to ALL widgets in the app
    if _SETTINGS_FONT:
        app.setFont(_SETTINGS_FONT)
        # Also set as default for common widget classes (using class names as strings)
        for class_name in ("QWidget", "QDialog", "QGroupBox", "QLabel", "QPushButton", "QCheckBox",
                           "QSpinBox", "QComboBox", "QSlider", "QTabWidget", "QTabBar", "QScrollArea",
                           "QLineEdit", "QTextEdit", "QPlainTextEdit", "QMessageBox", "QMenu"):
            app.setFont(_SETTINGS_FONT, class_name)

        # Force stylesheet to not override font - include color to prevent black text in sandbox
        app.setStyleSheet(app.styleSheet() + """
            QWidget { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; }
            QLabel { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; }
            QPushButton { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:5px; padding:6px 12px; min-width:80px; }
            QPushButton:hover { background:#3a3a3e; border-color:#ff6a3d; }
            QPushButton:pressed { background:#ff6a3d; }
            QPushButton:disabled { background:#1a1a1c; color:#666; border-color:#333; }
            QCheckBox { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; }
            QGroupBox { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; border:1px solid #4a4a4e; border-radius:5px; margin-top:10px; padding:10px 8px 8px 8px; }
            QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 5px; color:#ff6a3d; }
            QSpinBox { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; padding:2px 4px; }
            QComboBox { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; padding:2px 4px; }
            QSlider { font-family: 'Silkscreen'; font-size: 9pt; }
            QTabWidget { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; }
            QTabBar::tab { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#25252a; padding:6px 14px; border:1px solid #3a3a3d; border-bottom:none; border-top-left-radius:6px; border-top-right-radius:6px; margin-right:2px; }
            QTabBar::tab:selected { background:#1c1c1e; color:#ff6a3d; }
            QScrollArea { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; border:none; }
            QLineEdit { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; padding:2px 4px; }
            QTextEdit { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; }
            QPlainTextEdit { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#2d2d30; border:1px solid #4a4a4e; border-radius:4px; }
            QMenu { font-family: 'Silkscreen'; font-size: 9pt; color:#e4e4e4; background:#1c1c1e; border:1px solid #4a4a4e; }
            QMenu::item { padding:6px 24px; }
            QMenu::item:selected { background:#3a3a3e; }
            QDialog { background:#1c1c1e; color:#e4e4e4; }
            QDialogButtonBox QPushButton { min-width:100px; }
        """)

    cfg = load_settings()
    # First-run dependency check
    if is_first_run():
        dlg = FirstRunDialog()
        if dlg.exec() != QDialog.Accepted:
            sys.exit(0)  # User cancelled
    # Apply auto-start registry setting on launch
    if winreg is not None and cfg.get("autostart", False):
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run",
                                 0, winreg.KEY_SET_VALUE)
            app_name = "306GtiClusterMonitor"
            if getattr(sys, 'frozen', False):
                cmd = f'"{sys.executable}"'
            else:
                cmd = f'"{sys.executable}" "{os.path.join(HERE, "main.py")}"'
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
            winreg.CloseKey(key)
        except Exception:
            pass
    if not _on_screen(cfg["x"], cfg["y"], L.W * cfg["scale"], L.H * cfg["scale"]):
        cfg["x"], cfg["y"] = 60, 60
    if cfg["screen"] >= len(QGuiApplication.screens()):
        cfg["screen"] = 0
    engine = Engine(cfg)
    overlay = Overlay(cfg, engine)
    control = Control(cfg, engine, overlay)
    engine.frame.connect(overlay.set_frame)
    if engine.qimg is not None:
        overlay.set_frame(engine.qimg)
    overlay.moved.connect(lambda: save_settings(cfg))
    overlay.open_settings.connect(lambda: (control.show(), control.raise_(), control.activateWindow()))
    overlay.quit_requested.connect(app.quit)
    overlay.exit_fullscreen.connect(lambda: control.cb_fs.setChecked(False))

    # System tray (optional — may not be available on all Linux DEs)
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(_make_tray_icon(), app)
        tray.setToolTip("306 GTI Cluster Monitor")
        tray_menu = QMenu()
        act_show = tray_menu.addAction("Show Settings")
        act_show.triggered.connect(lambda: (control.show(), control.raise_(), control.activateWindow()))
        act_toggle = tray_menu.addAction("Toggle Overlay")
        act_toggle.triggered.connect(lambda: (overlay.setVisible(not overlay.isVisible()), cfg.__setitem__("visible", overlay.isVisible()), save_settings(cfg)))
        tray_menu.addSeparator()
        act_quit = tray_menu.addAction("Quit")
        act_quit.triggered.connect(app.quit)
        tray.setContextMenu(tray_menu)
        tray.activated.connect(lambda reason: (control.show(), control.raise_(), control.activateWindow()) if reason == QSystemTrayIcon.DoubleClick else None)
        tray.show()
    else:
        print("System tray not available on this desktop", file=sys.stderr)

    app.aboutToQuit.connect(engine.sensors.stop)
    app.aboutToQuit.connect(engine.save_odometer)
    app.aboutToQuit.connect(lambda: save_light_log(engine.light_log))
    if tray:
        app.aboutToQuit.connect(tray.hide)
    if cfg.get("start_minimized", False):
        control.hide()
    else:
        control.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
