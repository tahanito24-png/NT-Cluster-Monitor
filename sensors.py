"""
Sensor reading, all in a background thread so the overlay never stalls.
Every source is optional: if one is missing or fails, that gauge just rests
at zero and the app keeps running.

  psutil               -> CPU %, RAM %, uptime
  NVML (NVIDIA)        -> GPU %, VRAM %, GPU temp
  LibreHardwareMonitor -> CPU temp (and GPU stuff for AMD/Intel cards)
  RTSS shared memory   -> FPS and frametime (RTSS must be running)
"""
import glob
import json
import os
import re
import socket
import struct
import sys
import threading
import time
import urllib.request

import psutil

import layout as L

try:
    import pynvml
except Exception:          # not installed / no NVIDIA
    pynvml = None


def _try(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


# ---------------------------------------------------------------- NVIDIA
class NvmlProvider:
    def __init__(self, index=0):
        self.ok = False
        if pynvml is None:
            return
        try:
            pynvml.nvmlInit()
            self.h = pynvml.nvmlDeviceGetHandleByIndex(index)
            self.ok = True
        except Exception:
            pass

    def read(self):
        if not self.ok:
            return {}
        out = {}
        v = _try(lambda: float(pynvml.nvmlDeviceGetUtilizationRates(self.h).gpu))
        if v is not None:
            out["gpu"] = v
        m = _try(lambda: pynvml.nvmlDeviceGetMemoryInfo(self.h))
        if m is not None and m.total:
            out["vram"] = 100.0 * m.used / m.total
        v = _try(lambda: float(pynvml.nvmlDeviceGetTemperature(self.h, pynvml.NVML_TEMPERATURE_GPU)))
        if v is not None:
            out["gtemp"] = v
        r = _try(self._throttle_reasons)
        if r is not None:
            out["gpu_throttle"] = bool(r & 0xE8)   # HW slowdown, SW/HW thermal, power brake (not plain power cap)
        return out

    def _throttle_reasons(self):
        for name in ("nvmlDeviceGetCurrentClocksEventReasons", "nvmlDeviceGetCurrentClocksThrottleReasons"):
            fn = getattr(pynvml, name, None)
            if fn:
                return int(fn(self.h))
        return None


# ------------------------------------------------- LibreHardwareMonitor
def _num(text):
    m = re.search(r"-?\d+(?:[.,]\d+)?", text or "")
    return float(m.group().replace(",", ".")) if m else None   # handles "45,0 C" locales


def _walk(node, path, out):
    kids = node.get("Children") or []
    val = node.get("Value")
    if not kids and val:
        out.append((path, node.get("Text", ""), val))
    for k in kids:
        _walk(k, path + [node.get("Text", "")], out)


_CPU_TEMP_PREF = ["cpu package", "core (tctl/tdie)", "core (tdie)", "cpu (tctl/tdie)",
                  "tctl/tdie", "core max", "core average", "cpu core #1", "core #1"]


def parse_lhm(tree):
    leaves = []
    _walk(tree, [], leaves)
    temps = [(n.lower(), _num(v)) for _, n, v in leaves if v.strip().endswith("C") and _num(v) is not None]
    out = {}
    for pref in _CPU_TEMP_PREF:
        hit = next((val for n, val in temps if n == pref), None)
        if hit is not None:
            out["cpu_temp"] = hit
            break
    else:
        hit = next((val for n, val in temps if n.startswith(("cpu", "core"))), None)
        if hit is not None:
            out["cpu_temp"] = hit
    g = next((val for n, val in temps if n == "gpu core"), None)
    if g is not None:
        out["gtemp"] = g
    load = next((_num(v) for _, n, v in leaves if n.lower() == "gpu core" and "%" in v), None)
    if load is not None:
        out["gpu"] = load

    def mb(name):
        for _, n, v in leaves:
            if n.lower() == name:
                x = _num(v)
                if x is not None:
                    return x * 1024 if "GB" in v else x
        return None
    used, total = mb("gpu memory used"), mb("gpu memory total")
    if used is not None and total:
        out["vram"] = 100.0 * used / total
    for _, n, v in leaves:                           # motherboard +12V rail, if the board exposes it
        if v.strip().endswith("V") and n.lower().replace(" ", "").startswith(("+12v", "12v")):
            x = _num(v)
            if x is not None and 5 < x < 20:
                out["v12"] = x
                break
    return out


class LhmProvider:
    def __init__(self, url="http://localhost:8085/data.json"):
        self.url, self.next_try, self.last_ok = url, 0.0, 0.0
        self._warned = False

    def read(self):
        now = time.time()
        if now < self.next_try:
            return {}
        try:
            with urllib.request.urlopen(self.url, timeout=0.6) as r:
                out = parse_lhm(json.loads(r.read().decode("utf-8", "replace")))
            self.last_ok = time.time()
            self._warned = False
            return out
        except Exception as ex:
            if not self._warned:
                print(f"LHM: {ex} — enable 'Remote Web Server' in LHM options, run as Administrator", file=sys.stderr)
                self._warned = True
            self.next_try = now + 5.0
            return {}


# ------------------------------------------------------------ RTSS FPS
def parse_rtss(buf, tick):
    """buf = bytes of RTSS shared memory, tick = GetTickCount(). -> (fps, ms) or (None, None)"""
    if len(buf) < 36:
        return None, None
    sig, ver, ent_size, arr_off, arr_cnt = struct.unpack_from("<5I", buf, 0)
    if sig != 0x52545353 or ver < 0x00020000 or ent_size < 284:
        return None, None
    best = None
    for i in range(arr_cnt):
        o = arr_off + i * ent_size
        if o + 284 > len(buf):
            break
        pid = struct.unpack_from("<I", buf, o)[0]
        if not pid:
            continue
        t0, t1, frames, ftime = struct.unpack_from("<4I", buf, o + 268)
        age = (tick - t1) & 0xFFFFFFFF
        if t0 and t1 > t0 and frames and age < 2000 and (best is None or age < best[0]):
            fps = 1000.0 * frames / (t1 - t0)
            ms = ftime / 1000.0 if ftime else 1000.0 / fps
            best = (age, fps, ms)
    return (best[1], best[2]) if best else (None, None)


class RtssProvider:
    def __init__(self):
        self.ptr = None
        self.ok = sys.platform == "win32"
        if self.ok:
            import ctypes
            from ctypes import wintypes
            self.ct = ctypes
            k = ctypes.windll.kernel32
            k.OpenFileMappingW.restype = wintypes.HANDLE
            k.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
            k.MapViewOfFile.restype = ctypes.c_void_p
            k.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                        wintypes.DWORD, ctypes.c_size_t]
            k.GetTickCount.restype = wintypes.DWORD
            self.k = k

    def _open(self):
        h = self.k.OpenFileMappingW(0x0004, False, "RTSSSharedMemoryV2")   # FILE_MAP_READ
        if h:
            self.ptr = self.k.MapViewOfFile(h, 0x0004, 0, 0, 0)

    def read(self):
        if not self.ok:
            return None, None
        try:
            if not self.ptr:
                self._open()
                if not self.ptr:
                    return None, None
            hdr = struct.unpack("<5I", self.ct.string_at(self.ptr, 20))
            total = hdr[3] + hdr[4] * hdr[2]
            if hdr[0] != 0x52545353 or not (0 < total < 8 * 1024 * 1024):
                return None, None
            return parse_rtss(self.ct.string_at(self.ptr, total), self.k.GetTickCount())
        except Exception:
            self.ptr = None          # RTSS restarted? reopen next time
            return None, None



# ------------------------------------------------- disks / ping / Afterburner
class DiskProvider:
    """System drive usage and the fullest other fixed drive. Refreshed every 20 s."""
    def __init__(self, every=20.0):
        self.every, self.next, self.vals = every, 0.0, {}

    def read(self, now):
        if now < self.next:
            return self.vals
        self.next = now + self.every
        vals = {}
        win = sys.platform == "win32"
        sysdrive = os.environ.get("SystemDrive", "C:") if win else "/"
        root = sysdrive + "\\" if win else "/"
        u = _try(lambda: psutil.disk_usage(root))
        if u is not None:
            vals["c_used"] = u.percent
        # Other fixed drives (Windows) or all mounts (non-Windows)
        worst = None
        for p in _try(lambda: psutil.disk_partitions(all=False), []):
            if win and ("fixed" not in p.opts or p.mountpoint.upper().startswith(sysdrive.upper())):
                continue
            if not win and p.mountpoint == "/":
                continue
            du = _try(lambda: psutil.disk_usage(p.mountpoint))
            if du is not None:
                worst = du.percent if worst is None else max(worst, du.percent)
        if worst is not None:
            vals["storage_used"] = worst
        self.vals = vals
        return vals


class PingProvider:
    """Own thread: a quick TCP connect is a good-enough ping and needs no admin rights."""
    def __init__(self, host, port):
        self.host, self.port = host, port
        self.ms, self.fails = None, 0
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self._stop.is_set():
            t = time.perf_counter()
            try:
                with socket.create_connection((self.host, self.port), timeout=1.0):
                    pass
                self.ms, self.fails = (time.perf_counter() - t) * 1000.0, 0
            except Exception:
                self.fails += 1
                if self.fails >= 3:
                    self.ms = None
            self._stop.wait(2.0)

    def stop(self):
        self._stop.set()

    def read(self):
        return {"ping_ms": self.ms, "ping_fail": self.fails >= 3}


def _ab_dirs():
    return [os.path.join(os.environ[e], "MSI Afterburner", "Profiles")
            for e in ("ProgramFiles(x86)", "ProgramFiles") if os.environ.get(e)]


def _read_sections(text):
    sec, out = None, {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1]
            out[sec] = {}
        elif sec is not None and "=" in line:
            k, v = line.split("=", 1)
            out[sec][k.strip()] = v.strip()
    return out


def decode_curve(hexstr):
    """Afterburner VFCurve -> [(voltage_mV, effective_MHz)] or None if it doesn't look right.
    Layout: u32 version (0x00020000), u32 point count, then per point 3 floats:
    frequency offset, voltage (mV), base frequency."""
    try:
        raw = bytes.fromhex(hexstr)
        ver, count = struct.unpack_from("<II", raw, 0)
        if ver != 0x00020000 or not (0 < count <= 256) or len(raw) < 8 + 12 * count:
            return None
        pts = []
        for i in range(count):
            off, volt, base = struct.unpack_from("<3f", raw, 8 + 12 * i)
            pts.append((volt, base + off))
        v = [p[0] for p in pts]
        if not (all(b >= a for a, b in zip(v, v[1:])) and 200 < v[0] < 1500):
            return None                       # not the format we expect: say "unknown", never guess
        return pts
    except Exception:
        return None


def undervolt_from_cfg(text, tol):
    """True only if the applied settings are LOWER than stock by more than `tol` MHz."""
    sec = _read_sections(text)
    st, df = sec.get("Startup"), sec.get("Defaults")
    if not st:
        return None
    try:
        if int(st.get("CoreClkBoost") or 0) / 1000.0 <= -tol:     # kHz offset
            return True
        if int(st.get("CoreVoltageBoost") or 0) < 0:
            return True
    except ValueError:
        pass
    if not df:
        return False
    a, b = decode_curve(st.get("VFCurve", "")), decode_curve(df.get("VFCurve", ""))
    if not a or not b or len(a) != len(b):
        return False
    return sum(1 for (_, fa), (_, fb) in zip(a, b) if fb > 0 and fa <= fb - tol) >= 5


class AfterburnerProvider:
    """Reads the profile file Afterburner keeps in its Profiles folder (read-only).
    Supports NVIDIA (VEN_10DE), AMD (VEN_1002), Intel (VEN_8086)."""
    def __init__(self, tol):
        self.tol, self.next, self.val = tol, 0.0, None
        self._run, self._next_proc = False, 0.0
        self._warned_missing = False

    def _running(self, now):
        if now >= self._next_proc:
            self._next_proc = now + 10
            self._run = any((p.info.get("name") or "").lower().startswith("msiafterburner")
                            for p in psutil.process_iter(["name"]))
        return self._run

    def _check(self, now):
        # Priority: NVIDIA (10DE) first, then AMD (1002), Intel (8086), then any
        # This ensures we read the profile matching the actual GPU
        vendor_patterns = [
            ("VEN_10DE*.cfg", "NVIDIA"),
            ("VEN_1002*.cfg", "AMD"),
            ("VEN_8086*.cfg", "Intel"),
            ("*.cfg", "generic"),
        ]
        chosen_path = None
        chosen_vendor = None
        for d in _ab_dirs():
            for pat, vendor in vendor_patterns:
                matches = glob.glob(os.path.join(d, pat))
                if matches:
                    # Pick newest among this vendor
                    path = max(matches, key=os.path.getmtime)
                    chosen_path = path
                    chosen_vendor = vendor
                    break
            if chosen_path:
                break
        if not chosen_path:
            if not self._warned_missing:
                print("Afterburner: no profile files found in Profiles folder", file=sys.stderr)
                self._warned_missing = True
            return None
        fresh = os.path.getmtime(chosen_path) >= psutil.boot_time() - 5
        if not (fresh or self._running(now)):
            return False
        try:
            with open(chosen_path, "r", encoding="latin-1") as f:
                result = undervolt_from_cfg(f.read(), self.tol)
                return result
        except Exception:
            return None

    def read(self, now):
        if now >= self.next:
            self.next = now + 5
            self.val = _try(lambda: self._check(now))
        return {"undervolt": self.val}

# ------------------------------------------------------------- manager
class Sensors:
    def __init__(self, gpu_index=0, use_rtss=True, interval=0.5,
                 lhm_url="http://localhost:8085/data.json",
                 ping_host="1.1.1.1", ping_port=443):
        self.interval = interval
        psutil.cpu_percent(None)                 # prime the counter
        self.nvml = NvmlProvider(gpu_index)
        self.lhm = LhmProvider(lhm_url)
        self.rtss = RtssProvider() if use_rtss else None
        self.disk = DiskProvider()
        self.ping = PingProvider(ping_host, ping_port)
        self.ab = AfterburnerProvider(L.UNDERVOLT_TOLERANCE_MHZ)
        self._data = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.ping.stop()

    def read(self):
        return self._data           # replaced as a whole, so always consistent

    def status(self):
        return {"nvml": self.nvml.ok,
                "lhm": time.time() - self.lhm.last_ok < 8,
                "rtss": bool(self.rtss and self.rtss.ptr)}

    def _poll(self):
        d = {"cpu": psutil.cpu_percent(None),
             "ram": psutil.virtual_memory().percent,
             "uptime": (time.time() - psutil.boot_time()) / 3600.0}
        d.update(self.nvml.read())
        for k, v in self.lhm.read().items():
            d.setdefault(k, v)                   # NVML wins for GPU values
        d["fps"], d["ms"] = self.rtss.read() if self.rtss else (None, None)
        now = time.time()
        d.update(self.disk.read(now))
        d["pagefile"] = _try(lambda: psutil.swap_memory().percent)
        vm = psutil.virtual_memory()
        d["mem_available_mb"] = vm.available / 1024 / 1024
        d.update(self.ping.read())
        d.update(self.ab.read(now))
        return d

    def _loop(self):
        while not self._stop.is_set():
            self._data = _try(self._poll, self._data) or self._data
            self._stop.wait(self.interval)
