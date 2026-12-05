"""
Warning lights.
  - sprites live in lights/ (your PNG tiles), rules + positions live in lights.json
  - this file decides which lights are ON and hands the renderer a draw list
Nothing in here can crash the cluster: a bad rule or a missing PNG just disables that light.
"""
import copy
import json
import os
import sys
import time

from PIL import Image

import layout as L

# Defaults, written to lights.json the first time the app runs (edit that file, not this one).
DEFAULT_CONFIG = {"lights": {
    "full_c": {"label": "Low C: space", "pos": [385, 72], "states": [
        {"sprite": "Full_C_Drive.png", "when": {"key": "c_used", "gte": 90}}]},
    "pagination": {"label": "Pagefile in use", "pos": [413, 72], "states": [
        {"sprite": "Pagination_ON.png", "when": {"key": "pagefile", "gte": 30, "margin": 3}, "secs": 5}]},
    "ping": {"label": "High ping", "pos": [393, 89], "states": [
        {"sprite": "High_Ping.png", "secs": 5, "when": {"any": [
            {"key": "ping_ms", "gte": 100, "margin": 15}, {"key": "ping_fail", "is": True}]}}]},
    "gpu_load": {"label": "GPU load", "pos": [421, 89], "states": [
        {"sprite": "High_Gpu_Load_Green.png", "when": {"key": "gpu", "gte": 95}, "secs": 5},
        {"sprite": "High_GPU_Load_Red.png", "when": {"key": "gpu", "gte": 99}, "secs": 30}]},
    "cpu_load": {"label": "CPU load", "pos": [56, 89], "states": [
        {"sprite": "High_Cpu_Load_Green.png", "when": {"key": "cpu", "gte": 85}, "secs": 3},
        {"sprite": "High_Cpu_Load_Red.png", "when": {"key": "cpu", "gte": 95}, "secs": 10, "critical": True}]},
    "throttling": {"label": "Throttling", "pos": [31, 89], "states": [
        {"sprite": "Throttling.png", "secs": 2, "critical": True, "when": {"any": [
            {"key": "gpu_throttle", "is": True}, {"key": "cpu_temp", "gte": 95}]}}]},
    "ram_fill": {"label": "RAM full", "pos": [206, 30], "states": [
        {"sprite": "RAM_Fill.png", "when": {"key": "ram", "gte": 85}, "secs": 3}]},
    "storage": {"label": "Storage full", "pos": [227, 30], "states": [
        {"sprite": "Storage_Use_Full.png", "when": {"key": "storage_used", "gte": 90}}]},
    "low_vlt": {"label": "Low 12V", "pos": [253, 30], "states": [
        {"sprite": "Low_VLT.png", "when": {"key": "v12", "lte": 11.4, "margin": 0.1}, "secs": 3}]},
    "undervolt": {"label": "Undervolt applied", "pos": [60, 73], "states": [
        {"sprite": "Undervolt.png", "when": {"key": "undervolt", "is": True}, "secs": 2}]},
    "stop": {"label": "STOP", "pos": [210, 100], "states": [
        {"sprite": "STOP.png", "when": {"any": [
            {"critical": True}, {"key": "cpu_temp", "gte": 95}, {"key": "gtemp", "gte": 90},
            {"key": "ram", "gte": 97}, {"key": "c_used", "gte": 98}]}}]},
}}


class State:
    def __init__(self, spec, img):
        self.spec, self.img = spec, img
        self.when = spec.get("when", {})
        self.secs = float(spec.get("secs", 0))
        self.critical = bool(spec.get("critical", False))
        self.blink = bool(spec.get("blink", False))
        self.since, self.on = None, False
        self.bbox = img.getchannel("A").getbbox() or (0, 0, img.width, img.height)
        # "late" lights depend on _any_critical (other lights' critical states).
        # They are evaluated AFTER non-late lights to avoid circular deps.
        self.late = "critical" in json.dumps(self.when)


class Light:
    def __init__(self, name, spec, states):
        self.name, self.spec, self.states = name, spec, states
        self.label = spec.get("label", name)
        self.pos = [int(spec.get("pos", [0, 0])[0]), int(spec.get("pos", [0, 0])[1])]
        self.late = any(s.late for s in states)

    def active(self):
        idx = -1
        for i, s in enumerate(self.states):
            if s.on:
                idx = i                                   # last matching state wins (red over green)
        return idx


class LightManager:
    def __init__(self, base_dir):
        self.dir = base_dir
        self.cfg_path = os.path.join(base_dir, "lights.json")
        self.sprite_dir = os.path.join(base_dir, L.LIGHTS_DIR)
        self.raw = self._load_raw()
        self.lights = self._build()
        self.forced = {}            # name -> 1-based state to force on (test buttons)
        self.test_all = False
        self.edit_mode = False
        self.bulb_until = 0.0
        self._any_critical = False

    # ---- config ------------------------------------------------------
    def _load_raw(self):
        try:
            with open(self.cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("lights"), dict):
                return data
            raise ValueError("no 'lights' section")
        except FileNotFoundError:
            data = copy.deepcopy(DEFAULT_CONFIG)
            self._write(data)
            return data
        except Exception as ex:                           # broken file: run on defaults, don't overwrite it
            print("lights.json ignored (%s), using defaults" % ex, file=sys.stderr)
            return copy.deepcopy(DEFAULT_CONFIG)

    def _write(self, data):
        try:
            tmp = self.cfg_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self.cfg_path)
        except Exception as ex:
            print("could not save lights.json:", ex, file=sys.stderr)

    def _build(self):
        out = {}
        for name, spec in self.raw["lights"].items():
            states = []
            for st in spec.get("states", []):
                try:
                    img = Image.open(os.path.join(self.sprite_dir, st["sprite"])).convert("RGBA")
                    states.append(State(st, img))
                except Exception as ex:
                    print("light '%s': sprite skipped (%s)" % (name, ex), file=sys.stderr)
            if states:
                try:
                    out[name] = Light(name, spec, states)
                except Exception as ex:
                    print("light '%s' disabled (%s)" % (name, ex), file=sys.stderr)
        return out

    def save_positions(self):
        for name, lt in self.lights.items():
            self.raw["lights"][name]["pos"] = list(lt.pos)
        self._write(self.raw)

    # ---- rules -------------------------------------------------------
    def _leaf(self, c, data, latched):
        if c.get("critical"):
            return self._any_critical
        v = data.get(c.get("key"))
        if v is None:
            return False
        m = float(c.get("margin", 2)) if latched else 0.0
        if "is" in c:
            return v == c["is"]
        if "gte" in c:
            return v >= c["gte"] - m
        if "lte" in c:
            return v <= c["lte"] + m
        return False

    def _raw_cond(self, c, data, latched):
        if "any" in c:
            return any(self._raw_cond(x, data, latched) for x in c["any"])
        if "all" in c:
            return all(self._raw_cond(x, data, latched) for x in c["all"])
        return self._leaf(c, data, latched)

    def _update_state(self, st, data, now):
        try:
            raw = self._raw_cond(st.when, data, st.on)
        except Exception:
            raw = False
        if raw:
            if st.since is None:
                st.since = now
            st.on = (now - st.since) >= st.secs
        else:
            st.since, st.on = None, False

    def update(self, data, now=None):
        now = time.time() if now is None else now
        for late in (False, True):
            if late:
                self._any_critical = any(s.on and s.critical for lt in self.lights.values()
                                         if not lt.late for s in lt.states)
            for lt in self.lights.values():
                if lt.late == late:
                    for st in lt.states:
                        self._update_state(st, data, now)

    # ---- output ------------------------------------------------------
    def shown_state(self, lt, now):
        """index of the state to draw, or -1 for 'off'"""
        n = len(lt.states)
        f = self.forced.get(lt.name, 0)
        if f:
            return min(f, n) - 1
        if self.test_all or self.edit_mode or now < self.bulb_until:
            return n - 1
        i = lt.active()
        if i >= 0 and lt.states[i].blink and int(now * 1.5) % 2:
            return -1
        return i

    def draw_list(self, now=None):
        now = time.time() if now is None else now
        out = []
        for lt in self.lights.values():
            i = self.shown_state(lt, now)
            if i >= 0:
                out.append((lt.states[i].img, lt.pos[0], lt.pos[1]))
        return out

    def hit_test(self, x, y):
        for lt in reversed(list(self.lights.values())):
            bx0, by0, bx1, by1 = lt.states[-1].bbox
            if lt.pos[0] + bx0 <= x < lt.pos[0] + bx1 and lt.pos[1] + by0 <= y < lt.pos[1] + by1:
                return lt.name
        return None

    def set_pos(self, name, x, y):
        lt = self.lights.get(name)
        if lt:
            bx0, by0, bx1, by1 = lt.states[-1].bbox
            lt.pos = [max(-bx0, min(L.W - bx1, int(x))), max(-by0, min(L.H - by1, int(y)))]
