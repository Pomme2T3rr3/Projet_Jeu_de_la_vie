#!/usr/bin/env python3
"""Modern pygame front-end for the sparse-chunk Game of Life engine.

Usage:
    python gui/life_gui.py                    # built-in pattern catalogue
    python gui/life_gui.py -c sim.conf        # start from a config file
    python gui/life_gui.py --pattern acorn    # pick a catalogue pattern

Run from the project root so relative paths in the config (file=, rule=,
save=) resolve exactly like they do for the CLI.

Controls:
    Space / click play      pause / resume
    S                       single step (while paused)
    R                       reset the current pattern
    M                       toggle MAX simulation speed
    +/-                     double / halve the target speed
    arrows or drag          pan
    wheel                   zoom around the cursor
    F / Home                fit the current pattern on screen
    Esc                     quit

The window is resizable; all controls are also clickable.
"""

import argparse
import ctypes
import math
import os
import random
import sys
import time

try:
    import pygame
except ImportError:
    sys.exit("error: pygame is required (python -m pip install pygame)")

# ---------------------------------------------------------------------------
# C engine bindings
# ---------------------------------------------------------------------------

class SimConfig(ctypes.Structure):
    """Mirror of sim_config from include/sim_config.h (stable layout)."""
    _fields_ = [
        ("file", ctypes.c_char_p),
        ("rule", ctypes.c_char_p),
        ("end", ctypes.c_longlong),
        ("has_end", ctypes.c_int),
        ("fps", ctypes.c_int),
        ("step", ctypes.c_int),
        ("save", ctypes.c_char_p),
        ("has_save", ctypes.c_int),
        ("savetype", ctypes.c_int),
        ("has_savetype", ctypes.c_int),
    ]


# Signature of chunk_store_for_each's callback.
FOREACH_CB = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int,
                              ctypes.c_void_p)


def load_engine():
    """Locate bin/liblife.dll and declare every prototype used here."""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    candidates = [
        os.path.join(root, "bin", "liblife.dll"),
        os.path.join(os.getcwd(), "bin", "liblife.dll"),
        os.path.join("bin", "liblife.dll"),
    ]
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        sys.exit("error: cannot find bin/liblife.dll (run mingw32-make)")

    lib = ctypes.CDLL(path)

    lib.chunk_store_new.restype = ctypes.c_void_p
    lib.chunk_store_new.argtypes = []
    lib.chunk_store_free.restype = None
    lib.chunk_store_free.argtypes = [ctypes.c_void_p]
    lib.chunk_store_get.restype = ctypes.c_int
    lib.chunk_store_get.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                    ctypes.c_int]
    lib.chunk_store_set.restype = None
    lib.chunk_store_set.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int]
    lib.chunk_store_population.restype = ctypes.c_long
    lib.chunk_store_population.argtypes = [ctypes.c_void_p]
    lib.chunk_store_step.restype = None
    lib.chunk_store_step.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p]
    lib.chunk_store_step_n.restype = ctypes.c_long
    lib.chunk_store_step_n.argtypes = [
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.c_long]
    lib.chunk_store_dump_rect.restype = None
    lib.chunk_store_dump_rect.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte)]
    lib.chunk_store_for_each.restype = None
    lib.chunk_store_for_each.argtypes = [ctypes.c_void_p, FOREACH_CB,
                                         ctypes.c_void_p]
    lib.pattern_load.restype = ctypes.c_int
    lib.pattern_load.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    lib.pattern_save_sparse.restype = ctypes.c_int
    lib.pattern_save_sparse.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    lib.pattern_save_dense.restype = ctypes.c_int
    lib.pattern_save_dense.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    lib.rule_module_open.restype = ctypes.c_void_p
    lib.rule_module_open.argtypes = [ctypes.c_char_p]
    lib.rule_module_get.restype = ctypes.c_void_p
    lib.rule_module_get.argtypes = [ctypes.c_void_p]
    lib.rule_module_close.restype = None
    lib.rule_module_close.argtypes = [ctypes.c_void_p]
    lib.sim_config_init.restype = None
    lib.sim_config_init.argtypes = [ctypes.POINTER(SimConfig)]
    lib.sim_config_parse_file.restype = ctypes.c_int
    lib.sim_config_parse_file.argtypes = [ctypes.c_char_p,
                                          ctypes.POINTER(SimConfig)]
    lib.sim_config_free.restype = None
    lib.sim_config_free.argtypes = [ctypes.POINTER(SimConfig)]

    return lib, root


# ---------------------------------------------------------------------------
# Theme and small helpers
# ---------------------------------------------------------------------------

class C:
    """Dark, modern palette."""
    bg_top = (9, 12, 20)
    bg_bot = (16, 21, 33)
    panel = (17, 22, 34)
    panel2 = (23, 29, 43)
    hover = (31, 39, 56)
    border = (36, 47, 66)
    border_hi = (57, 72, 97)
    text = (232, 237, 246)
    muted = (139, 151, 172)
    faint = (92, 105, 127)
    accent = (74, 222, 128)
    accent_dim = (24, 60, 45)
    accent_ink = (7, 20, 12)
    cyan = (56, 189, 248)
    red = (248, 113, 113)
    canvas = (7, 10, 17)
    cell = (74, 222, 128)
    grid = (17, 24, 35)
    chunk_grid = (30, 41, 58)


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def fmt_int(n):
    return "{:,}".format(int(n)).replace(",", " ")


def fmt_rate(v):
    if v < 1000:
        return "%d" % round(v)
    if v < 1_000_000:
        return "%.1fk" % (v / 1000.0)
    return "%.2fM" % (v / 1_000_000.0)


def fmt_zoom(z):
    if z >= 1:
        return ("%d" % round(z)) if abs(z - round(z)) < 0.05 else "%.1f" % z
    return "%.2f" % z


def make_fonts():
    def font(size, bold=False):
        return pygame.font.SysFont("segoeui,arial,helvetica", size,
                                   bold=bold)
    return {
        "tiny": font(10, True),
        "small": font(11),
        "body": font(14),
        "body_b": font(14, True),
        "item": font(15),
        "item_b": font(15, True),
        "title": font(23, True),
        "big": font(17, True),
        "icon": font(20, True),
    }


class PatternEntry:
    __slots__ = ("category", "name", "rel", "path", "cells", "key")

    def __init__(self, category, name, rel, path, cells):
        self.category = category
        self.name = name
        self.rel = rel
        self.path = path
        self.cells = cells
        self.key = rel


def make_icon():
    """Small taskbar icon: a glider on a dark rounded square."""
    icon = pygame.Surface((32, 32), pygame.SRCALPHA)
    pygame.draw.rect(icon, (12, 17, 27), icon.get_rect(), border_radius=7)
    pygame.draw.rect(icon, (36, 47, 66), icon.get_rect(), width=1,
                     border_radius=7)
    cells = [(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)]
    size = 6
    ox, oy = 7, 7
    for x, y in cells:
        pygame.draw.rect(icon, (74, 222, 128),
                         (ox + x * size, oy + y * size, size - 1, size - 1),
                         border_radius=1)
    return icon


def read_catalog(root):
    """Load patterns/catalog.txt, falling back to a directory scan."""
    patterns_dir = os.path.join(root, "patterns")
    entries = []
    catalog = os.path.join(patterns_dir, "catalog.txt")
    if os.path.exists(catalog):
        with open(catalog, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("|")
                if len(parts) != 3:
                    continue
                category, name, rel = (p.strip() for p in parts)
                path = None if rel == "@random" else os.path.join(
                    patterns_dir, rel)
                if path is not None and not os.path.exists(path):
                    continue
                cells = None
                if path is not None:
                    cells = sparse_cell_count(path)
                else:
                    cells = -1  # generated content
                entries.append(PatternEntry(category, name, rel, path, cells))
    if entries:
        return entries

    # Fallback: scan sub-directories (category = directory name).
    if os.path.isdir(patterns_dir):
        for dirpath, _dirnames, filenames in os.walk(patterns_dir):
            for filename in sorted(filenames):
                if not filename.endswith(".sparse"):
                    continue
                path = os.path.join(dirpath, filename)
                rel = os.path.relpath(path, patterns_dir).replace("\\", "/")
                folder = os.path.basename(dirpath).replace("_", " ").title()
                name = os.path.splitext(filename)[0].replace("_", " ").title()
                entries.append(PatternEntry(folder, name, rel, path,
                                            sparse_cell_count(path)))
    return entries


def sparse_cell_count(path):
    try:
        with open(path, "r", encoding="ascii") as fh:
            head = fh.readline().split()
        if len(head) == 2 and head[0] == "C":
            return int(head[1])
    except (OSError, ValueError):
        pass
    return None


def store_bbox(lib, store):
    """Bounding box (min_x, min_y, max_x, max_y) of a store, or None."""
    box = [2**31 - 1, 2**31 - 1, -2**31, -2**31]
    empty = [True]

    def visit(x, y, _ctx):
        if empty[0]:
            empty[0] = False
            box[0] = box[2] = x
            box[1] = box[3] = y
        else:
            if x < box[0]:
                box[0] = x
            if x > box[2]:
                box[2] = x
            if y < box[1]:
                box[1] = y
            if y > box[3]:
                box[3] = y

    lib.chunk_store_for_each(store, FOREACH_CB(visit), None)
    return None if empty[0] else tuple(box)


class Button:
    __slots__ = ("rect", "action", "tip", "icon", "primary", "active",
                 "label")

    def __init__(self, rect, action, tip="", icon=None, primary=False,
                 active=False, label=None):
        self.rect = rect
        self.action = action
        self.tip = tip
        self.icon = icon
        self.primary = primary
        self.active = active
        self.label = label


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

class App:
    def __init__(self, lib, root, args, cfg):
        self.lib = lib
        self.root = root
        self.args = args
        self.end = cfg["end"]
        self.save_path = cfg["save"]
        self.save_dense = cfg["save_dense"]
        self.rule_path = cfg["rule"]

        self.rule_mod = None
        self.rule_fn = None
        if self.rule_path:
            self.rule_mod = lib.rule_module_open(
                os.fsencode(self.rule_path))
            if not self.rule_mod:
                sys.exit("error: cannot load rule '%s'" % self.rule_path)
            self.rule_fn = lib.rule_module_get(self.rule_mod)

        self.cur = None
        self.nxt = None
        self.generation = 0
        self.done = False
        self.running = True
        self.extinct_reported = False

        self.target_speed = float(clamp(cfg["speed"], 1, 1_000_000))
        self.max_mode = bool(getattr(args, "max_speed", False))
        self.accumulator = 0.0
        self.max_batch = 100
        self.gen_cost = 50e-6  # conservative seconds/generation estimate
        self.measured_rate = 0.0
        self.speed_drag = False

        self.zoom = 6.0
        self.cam_x = -60.0
        self.cam_y = -60.0
        self.dragging = False
        self.drag_pos = (0, 0)
        self.hover_pos = (0, 0)

        self.scroll = 0.0
        self.scroll_content = 0.0
        self.scroll_view = 0.0

        self.pattern_key = None
        self.pattern_name = "R-pentomino"
        self.pattern_source = None
        self.toast_text = ""
        self.toast_until = 0.0

        self.fonts = make_fonts()
        self.buttons = []
        self.pattern_rows = []
        self.rects = {}
        self._buf = None
        self._buf_size = 0
        self._gradient = None
        self._gradient_size = None
        self._cursor_hand = False

        self.catalog = read_catalog(root)
        info = pygame.display.Info()
        dw = min(args.width, max(980, info.current_w - 80))
        dh = min(args.height, max(680, info.current_h - 100))
        self.screen = pygame.display.set_mode((dw, dh), pygame.RESIZABLE)
        pygame.display.set_caption("Game of Life - sparse chunks")
        pygame.display.set_icon(make_icon())
        self.clock = pygame.time.Clock()
        self.last_time = time.perf_counter()
        self.frame_count = 0

        self.layout()
        self.load_initial_pattern()

    # -- engine ---------------------------------------------------------

    def load_initial_pattern(self):
        wanted = self.args.pattern
        entry = None
        if wanted:
            key = wanted.lower()
            for e in self.catalog:
                if e.rel.lower() == key or e.name.lower() == key:
                    entry = e
                    break
                if e.path and os.path.splitext(os.path.basename(e.path))[0].lower() == key:
                    entry = e
                    break
            if entry is None and os.path.exists(wanted):
                self.load_pattern(wanted, os.path.basename(wanted),
                                  running=True)
                return
        if entry is not None:
            self.activate_entry(entry)
            return
        if wanted:
            sys.exit("error: unknown pattern '%s' (try --list-patterns)"
                     % wanted)
        if self.args.config or self.args.config_opt:
            path = self.args.file_from_config
            if path:
                self.load_pattern(path, os.path.basename(path),
                                  running=True)
                return
        # Default: R-pentomino when available, otherwise the first entry.
        preferred = ("r_pentomino.sparse", "acorn.sparse", "pulsar.sparse")
        for suffix in preferred:
            for e in self.catalog:
                if e.rel.endswith(suffix):
                    self.activate_entry(e)
                    return
        for e in self.catalog:
            if e.path is not None:
                self.activate_entry(e)
                return
        self.toast("No patterns found in patterns/", 6)

    def new_stores(self):
        cur = self.lib.chunk_store_new()
        nxt = self.lib.chunk_store_new()
        if not cur or not nxt:
            if cur:
                self.lib.chunk_store_free(cur)
            if nxt:
                self.lib.chunk_store_free(nxt)
            return None, None
        return cur, nxt

    def activate_entry(self, entry):
        if entry.path is None:  # generated random soup
            ok = self.load_random_soup(entry)
        else:
            ok = self.load_pattern(entry.path, entry.name, key=entry.key,
                                   running=True)
        if ok:
            self.scroll_to_key(entry.key)

    def scroll_to_key(self, key):
        """Center the pattern list on the active entry."""
        rect = self.rects.get("sidebar")
        if rect is None or key is None:
            return
        list_top = rect.y + 54
        view = max(1, (rect.bottom - 14) - list_top)
        y = 0
        category = None
        category_y = 0
        target = None
        for entry in self.catalog:
            if entry.category != category:
                category = entry.category
                category_y = y
                y += 26
            if entry.key == key:
                target = category_y
            y += 34
        total = y
        if target is None:
            return
        self.scroll = clamp(target - 4, 0, max(0, total - view))

    def load_pattern(self, path, name, key=None, running=None):
        cur, nxt = self.new_stores()
        if cur is None:
            self.toast("Out of memory", 4)
            return False
        if self.lib.pattern_load(os.fsencode(path), cur) != 0:
            self.lib.chunk_store_free(cur)
            self.lib.chunk_store_free(nxt)
            self.toast("Cannot load %s" % os.path.basename(path), 4)
            return False
        bb = store_bbox(self.lib, cur)
        self.replace_stores(cur, nxt, bb, name, key, path,
                            running=running)
        return True

    def load_random_soup(self, entry):
        cur, nxt = self.new_stores()
        if cur is None:
            self.toast("Out of memory", 4)
            return False
        side = 200
        half = side // 2
        rnd = random.Random()
        for y in range(-half, half):
            for x in range(-half, half):
                if rnd.getrandbits(8) < 71:  # ~28% density
                    self.lib.chunk_store_set(cur, x, y, 1)
        bb = (-half, -half, half - 1, half - 1)
        self.replace_stores(cur, nxt, bb, entry.name, entry.key, "@random",
                            running=True)
        return True

    def replace_stores(self, cur, nxt, bb, name, key, source, running):
        if self.cur:
            self.lib.chunk_store_free(self.cur)
        if self.nxt:
            self.lib.chunk_store_free(self.nxt)
        self.cur, self.nxt = cur, nxt
        self.generation = 0
        self.done = False
        self.extinct_reported = False
        self.accumulator = 0.0
        self.pattern_name = name
        self.pattern_key = key
        self.pattern_source = source
        if running is not None:
            self.running = running
        self.max_batch = 100
        self.center_bbox(bb, fit=True)
        self.toast("Loaded %s" % name)

    def reset_pattern(self, keep_running=False):
        source = self.pattern_source
        if source is None:
            return
        if source == "@random":
            entry = next((e for e in self.catalog
                          if e.rel == "@random"),
                         PatternEntry("Generators", "Random Soup", "@random",
                                      None, None))
            self.load_random_soup(entry)
            if not keep_running:
                self.running = False
            return
        if self.load_pattern(source, self.pattern_name, key=self.pattern_key,
                             running=keep_running):
            if not keep_running:
                self.running = False
            self.toast("Reset - %s" % self.pattern_name)

    def advance(self, n):
        if n <= 0 or self.done or not self.cur:
            return 0
        if self.end is not None:
            remaining = self.end - self.generation
            if remaining <= 0:
                self.finish()
                return 0
            n = min(n, remaining)
        a = ctypes.c_void_p(self.cur)
        b = ctypes.c_void_p(self.nxt)
        done = self.lib.chunk_store_step_n(ctypes.byref(a), ctypes.byref(b),
                                           self.rule_fn, n)
        if done <= 0:
            return 0
        self.cur, self.nxt = a.value, b.value
        self.generation += done
        if self.end is not None and self.generation >= self.end:
            self.finish()
        return done

    def finish(self):
        if self.done:
            return
        self.done = True
        self.running = False
        if self.save_path:
            save = (self.lib.pattern_save_dense if self.save_dense
                    else self.lib.pattern_save_sparse)
            rc = save(os.fsencode(self.save_path), self.cur)
            self.toast("Saved to %s" % self.save_path if rc == 0
                       else "SAVE FAILED: %s" % self.save_path, 5)

    # -- view -----------------------------------------------------------

    def min_zoom(self, rect):
        area = max(1, rect.w * rect.h)
        return max(0.08, math.sqrt(area / 8_000_000.0))

    def center_bbox(self, bb, fit):
        rect = self.rects.get("canvas")
        if rect is None or rect.w <= 2 or rect.h <= 2:
            if bb:
                self.cam_x = bb[0] - 40
                self.cam_y = bb[1] - 40
            return
        if bb:
            cx = (bb[0] + bb[2] + 1) / 2.0
            cy = (bb[1] + bb[3] + 1) / 2.0
        else:
            cx = cy = 0.0
        if fit and bb:
            bw = bb[2] - bb[0] + 1
            bh = bb[3] - bb[1] + 1
            z = min(rect.w / (bw * 1.7), rect.h / (bh * 1.7))
            z = clamp(z, self.min_zoom(rect), 26.0)
            self.zoom = z
        self.cam_x = cx - rect.w / (2.0 * self.zoom)
        self.cam_y = cy - rect.h / (2.0 * self.zoom)

    def zoom_at(self, factor, pos=None):
        rect = self.rects.get("canvas")
        if rect is None or rect.w <= 2:
            return
        if pos is None:
            pos = (rect.centerx, rect.centery)
        mx = clamp(pos[0] - rect.x, 0, rect.w)
        my = clamp(pos[1] - rect.y, 0, rect.h)
        wx = self.cam_x + mx / self.zoom
        wy = self.cam_y + my / self.zoom
        self.zoom = clamp(self.zoom * factor, self.min_zoom(rect), 64.0)
        self.cam_x = wx - mx / self.zoom
        self.cam_y = wy - my / self.zoom

    def fit_view(self):
        if not self.cur:
            return
        bb = store_bbox(self.lib, self.cur)
        self.center_bbox(bb, fit=True)
        self.toast("View fitted")

    # -- speed ----------------------------------------------------------

    def speed_t(self):
        return math.log10(max(1.0, self.target_speed)) / 6.0

    def set_speed_t(self, t):
        self.max_mode = False
        self.target_speed = clamp(10 ** (clamp(t, 0.0, 1.0) * 6.0),
                                  1, 1_000_000)

    def speed_label(self):
        if self.max_mode:
            return "MAX"
        return "%s gen/s" % fmt_rate(self.target_speed)

    def change_speed(self, factor):
        if self.max_mode:
            if factor < 1:
                self.max_mode = False
                self.target_speed = 1_000_000
                self.max_batch = 100
            return
        self.target_speed = clamp(self.target_speed * factor, 1, 1_000_000)

    # -- UI layout ------------------------------------------------------

    def layout(self):
        w, h = self.screen.get_size()
        m = 18
        header_h = 66
        bottom_h = 88
        gap = 14
        sidebar_w = 252 if w >= 1180 else 214

        header = pygame.Rect(m, m, max(10, w - 2 * m), header_h)
        bottom = pygame.Rect(m, h - m - bottom_h,
                             max(10, w - 2 * m), bottom_h)
        top = header.bottom + gap
        body_h = max(10, bottom.top - gap - top)
        sidebar = pygame.Rect(m, top, sidebar_w, body_h)
        canvas = pygame.Rect(sidebar.right + gap, top,
                             max(10, w - m - (sidebar.right + gap)), body_h)
        self.rects = {"header": header, "bottom": bottom,
                      "sidebar": sidebar, "canvas": canvas}

        self.buttons = []
        f = self.fonts

        # Bottom bar: transport buttons.
        by = bottom.y + 18
        play = pygame.Rect(bottom.x + 16, by, 52, 52)
        self.buttons.append(Button(play, "toggle",
                                   "Pause" if self.running else "Play",
                                   icon="pause" if self.running else "play",
                                   primary=True))
        sx = play.right + 10
        self.buttons.append(Button(pygame.Rect(sx, by + 5, 42, 42), "step",
                                   "Single step", icon="step"))
        self.buttons.append(Button(pygame.Rect(sx + 50, by + 5, 42, 42),
                                   "reset", "Reset pattern", icon="reset"))

        sep_x = sx + 50 + 42 + 18

        # Speed group.
        speed_x = sep_x + 16
        self._label_speed_pos = (speed_x, bottom.y + 12)
        controls_y = bottom.y + 34
        self.buttons.append(Button(
            pygame.Rect(speed_x, controls_y, 32, 34), "speed_down",
            "Slower", label="-"))
        slider_w = 150 if bottom.w > 1050 else 90
        slider = pygame.Rect(speed_x + 38, controls_y + 8, slider_w, 18)
        self._slider_rect = slider
        px = slider.right + 6
        self.buttons.append(Button(
            pygame.Rect(px, controls_y, 32, 34), "speed_up", "Faster",
            label="+"))
        px += 38
        self.buttons.append(Button(
            pygame.Rect(px, controls_y, 52, 34), "speed_max",
            "Maximum throughput", label="MAX",
            active=self.max_mode))
        self._speed_end = px + 52

        # Zoom group, right aligned.
        self._label_zoom_pos = None
        zfit = pygame.Rect(bottom.right - 16 - 52, controls_y, 52, 34)
        self.buttons.append(Button(zfit, "fit", "Fit pattern", icon="fit",
                                   label="FIT"))
        zplus = pygame.Rect(zfit.x - 38, controls_y, 32, 34)
        self.buttons.append(Button(zplus, "zoom_in", "Zoom in", label="+"))
        zminus = pygame.Rect(zplus.x - 38, controls_y, 32, 34)
        self.buttons.append(Button(zminus, "zoom_out", "Zoom out", label="-"))
        self._label_zoom_pos = (zminus.x, bottom.y + 12)

        # Sidebar list rows.
        self.pattern_rows = []
        if sidebar.h > 80:
            list_top = sidebar.y + 54
            list_bottom = sidebar.bottom - 14
            self.scroll_view = max(0, list_bottom - list_top)
            y = list_top - self.scroll
            category = None
            for entry in self.catalog:
                if entry.category != category:
                    category = entry.category
                    y += 26
                row = pygame.Rect(sidebar.x + 10, y, sidebar.w - 20, 31)
                if row.bottom > list_top and row.y < list_bottom:
                    self.pattern_rows.append((row, entry))
                y += 34
            self.scroll_content = max(0, y + self.scroll - list_top)
            max_scroll = max(0, self.scroll_content - self.scroll_view)
            self.scroll = clamp(self.scroll, 0, max_scroll)

        self._update_cursor()
        return self.rects

    def _update_cursor(self):
        hand = any(b.rect.collidepoint(self.hover_pos) for b in self.buttons)
        if not hand:
            hand = any(r.collidepoint(self.hover_pos)
                       for r, _e in self.pattern_rows)
        if hand != self._cursor_hand:
            self._cursor_hand = hand
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand
                                    else pygame.SYSTEM_CURSOR_ARROW)

    # -- events ---------------------------------------------------------

    def handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.VIDEORESIZE:
                self.screen = pygame.display.set_mode(
                    (max(720, event.w), max(540, event.h)), pygame.RESIZABLE)
                self._gradient = None
                self.layout()
                continue
            if event.type == pygame.KEYDOWN:
                if not self.on_key(event):
                    return False
                continue
            if event.type == pygame.MOUSEMOTION:
                self.hover_pos = event.pos
                if self.dragging:
                    dx = event.pos[0] - self.drag_pos[0]
                    dy = event.pos[1] - self.drag_pos[1]
                    self.drag_pos = event.pos
                    self.cam_x -= dx / self.zoom
                    self.cam_y -= dy / self.zoom
                if self.speed_drag:
                    self.drag_speed_to(event.pos[0])
                self._update_cursor()
                continue
            if event.type == pygame.MOUSEBUTTONDOWN:
                if event.button in (4, 5):  # legacy wheel events
                    self.on_wheel(1 if event.button == 4 else -1)
                    continue
                if event.button == 1:
                    if self.on_click(event.pos):
                        continue
                    if self.rects["canvas"].collidepoint(event.pos):
                        self.dragging = True
                        self.drag_pos = event.pos
                continue
            if event.type == pygame.MOUSEBUTTONUP:
                self.dragging = False
                self.speed_drag = False
                continue
            if event.type == pygame.MOUSEWHEEL:
                self.on_wheel(event.y)
                continue
        return True

    def on_key(self, event):
        key = event.key
        if key == pygame.K_ESCAPE:
            return False
        if key == pygame.K_SPACE:
            self.do_action("toggle")
        elif key == pygame.K_s:
            self.do_action("step")
        elif key == pygame.K_r:
            self.do_action("reset")
        elif key == pygame.K_m:
            self.do_action("speed_max")
        elif key == pygame.K_f or key == pygame.K_HOME:
            self.do_action("fit")
        elif key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
            self.change_speed(2.0)
        elif key in (pygame.K_MINUS, pygame.K_KP_MINUS):
            self.change_speed(0.5)
        elif key == pygame.K_LEFT:
            self.cam_x -= 50 / self.zoom
        elif key == pygame.K_RIGHT:
            self.cam_x += 50 / self.zoom
        elif key == pygame.K_UP:
            self.cam_y -= 50 / self.zoom
        elif key == pygame.K_DOWN:
            self.cam_y += 50 / self.zoom
        return True

    def on_wheel(self, delta):
        if delta == 0:
            return
        pos = pygame.mouse.get_pos()
        if self.rects["sidebar"].collidepoint(pos):
            self.scroll -= delta * 54
            self.layout()
        elif self.rects["canvas"].collidepoint(pos):
            self.zoom_at(1.16 ** delta, pos)

    def drag_speed_to(self, x):
        slider = self._slider_rect
        t = (x - slider.x) / max(1, slider.w - 1)
        self.set_speed_t(t)

    def on_click(self, pos):
        for btn in reversed(self.buttons):
            if btn.rect.collidepoint(pos):
                self.do_action(btn.action)
                return True
        if getattr(self, "_slider_rect", None) and \
                self._slider_rect.inflate(6, 12).collidepoint(pos):
            self.speed_drag = True
            self.drag_speed_to(pos[0])
            return True
        for rect, entry in self.pattern_rows:
            if rect.collidepoint(pos):
                self.activate_entry(entry)
                return True
        return False

    def do_action(self, action):
        if action == "toggle":
            if self.done:
                self.reset_pattern(keep_running=True)
                return
            self.running = not self.running
        elif action == "step":
            if self.done:
                self.reset_pattern(keep_running=False)
            self.running = False
            self.advance(1)
        elif action == "reset":
            self.reset_pattern(keep_running=False)
        elif action == "speed_down":
            self.change_speed(0.5)
        elif action == "speed_up":
            self.change_speed(2.0)
        elif action == "speed_max":
            self.max_mode = not self.max_mode
            if self.max_mode:
                self.max_batch = 100
                self.measured_rate = 0.0
        elif action == "zoom_in":
            self.zoom_at(1.3)
        elif action == "zoom_out":
            self.zoom_at(1 / 1.3)
        elif action == "fit":
            self.fit_view()

    # -- simulation update ---------------------------------------------

    def update(self):
        now = time.perf_counter()
        dt = min(now - self.last_time, 0.1)
        self.last_time = now
        if not self.running or self.done:
            return
        gen0 = self.generation
        if self.max_mode:
            # Spend ~10 ms per frame stepping, leaving time to render.
            budget = 0.010
            n = max(1, int(self.max_batch))
            done, elapsed = self.run_batch(n)
            if done > 0 and elapsed > 0:
                if elapsed < budget:
                    grown = int(n * (budget / elapsed) * 0.8) + 1
                    self.max_batch = clamp(min(grown, n * 4),
                                           200, 2_000_000)
                else:
                    self.max_batch = clamp(int(n * 0.4), 100, 2_000_000)
        else:
            self.accumulator += dt * self.target_speed
            n = int(self.accumulator)
            self.accumulator -= n
            if n > 0:
                # Never let one frame monopolise the UI: cap the work at
                # roughly 12 ms using the measured cost per generation.
                cap = max(1, int(0.012 / max(self.gen_cost, 1e-9)))
                if n > cap:
                    n = cap
                    self.accumulator = 0.0
                self.run_batch(n)

        if dt > 0:
            inst = (self.generation - gen0) / dt
            self.measured_rate = (inst if self.measured_rate <= 0
                                  else 0.85 * self.measured_rate + 0.15 * inst)

        pop = self.lib.chunk_store_population(self.cur)
        if pop == 0 and not self.extinct_reported and self.generation > 0:
            self.extinct_reported = True
            self.running = False
            self.toast("Population extinct - press R to reset", 4)

    def run_batch(self, n):
        """Advance n generations and refresh the cost-per-generation EMA."""
        t0 = time.perf_counter()
        done = self.advance(n)
        elapsed = time.perf_counter() - t0
        if done > 0 and elapsed > 0:
            cost = elapsed / done
            self.gen_cost = 0.8 * self.gen_cost + 0.2 * cost
        return done, elapsed

    # -- drawing --------------------------------------------------------

    def toast(self, text, seconds=2.4):
        self.toast_text = text
        self.toast_until = time.perf_counter() + seconds

    def draw(self):
        self.layout()
        self.draw_background()
        self.draw_header()
        self.draw_sidebar()
        self.draw_canvas()
        self.draw_bottom()
        self.draw_toast()
        pygame.display.flip()
        self.frame_count += 1

    def draw_background(self):
        w, h = self.screen.get_size()
        if self._gradient is None or self._gradient_size != (w, h):
            grad = pygame.Surface((w, h))
            for y in range(h):
                t = y / max(1, h - 1)
                col = (round(C.bg_top[0] + (C.bg_bot[0] - C.bg_top[0]) * t),
                       round(C.bg_top[1] + (C.bg_bot[1] - C.bg_top[1]) * t),
                       round(C.bg_top[2] + (C.bg_bot[2] - C.bg_top[2]) * t))
                pygame.draw.line(grad, col, (0, y), (w, y))
            self._gradient = grad
            self._gradient_size = (w, h)
        self.screen.blit(self._gradient, (0, 0))

    def panel(self, rect, fill=C.panel, border=C.border, radius=14):
        pygame.draw.rect(self.screen, fill, rect, border_radius=radius)
        pygame.draw.rect(self.screen, border, rect, width=1,
                         border_radius=radius)

    def text(self, font, text, color, pos, anchor="topleft"):
        img = font.render(text, True, color)
        rect = img.get_rect(**{anchor: pos})
        self.screen.blit(img, rect)
        return rect

    def draw_header(self):
        rect = self.rects["header"]
        self.panel(rect, C.panel, C.border)
        f = self.fonts
        dot = (rect.x + 22, rect.y + rect.h // 2)
        pygame.draw.circle(self.screen, C.accent, dot, 5)
        pygame.draw.circle(self.screen, C.accent_dim, dot, 10, 2)
        self.text(f["title"], "GAME OF LIFE", C.text,
                  (rect.x + 40, rect.y + 12))
        self.text(f["small"], "sparse chunks  ·  %s" % self.pattern_name,
                  C.muted, (rect.x + 41, rect.y + 42))

        pop = (self.lib.chunk_store_population(self.cur)
               if self.cur else 0)
        rate = self.measured_rate if self.running else 0.0
        chips = [
            ("GEN", fmt_int(self.generation)),
            ("POP", fmt_int(pop)),
            ("RATE", "%s/s" % fmt_rate(rate)),
            ("FPS", "%d" % round(self.clock.get_fps())),
        ]
        right = rect.right - 18
        for label, value in reversed(chips):
            w = max(74, 16 + f["small"].size(label)[0] +
                    8 + f["body_b"].size(value)[0])
            chip = pygame.Rect(right - w, rect.y + 12, w, 42)
            pygame.draw.rect(self.screen, C.panel2, chip,
                             border_radius=10)
            pygame.draw.rect(self.screen, C.border, chip, width=1,
                             border_radius=10)
            self.text(f["tiny"], label, C.faint, (chip.x + 10, chip.y + 6))
            self.text(f["body_b"], value, C.text, (chip.x + 10, chip.y + 20))
            right = chip.x - 8

    def draw_sidebar(self):
        rect = self.rects["sidebar"]
        self.panel(rect, C.panel, C.border)
        f = self.fonts
        self.text(f["tiny"], "PATTERNS", C.faint,
                  (rect.x + 16, rect.y + 14))
        self.text(f["body_b"], "Classic collection", C.text,
                  (rect.x + 16, rect.y + 28))

        list_top = rect.y + 54
        list_bottom = rect.bottom - 14
        if list_bottom <= list_top:
            return
        view = pygame.Rect(rect.x + 8, list_top, rect.w - 16,
                           list_bottom - list_top)
        old_clip = self.screen.get_clip()
        self.screen.set_clip(view)

        # Category headers are recomputed from row ordering.
        y = list_top - self.scroll
        category = None
        for entry in self.catalog:
            if entry.category != category:
                category = entry.category
                cat_rect = pygame.Rect(rect.x + 16, y + 6, rect.w - 32, 20)
                if view.colliderect(cat_rect):
                    self.text(f["tiny"], category.upper(), C.faint,
                              (cat_rect.x, cat_rect.y))
                y += 26
            row = pygame.Rect(rect.x + 10, y, rect.w - 20, 31)
            if view.colliderect(row):
                self.draw_pattern_row(row, entry)
            y += 34
        self.screen.set_clip(old_clip)

        if self.scroll_content > self.scroll_view > 0:
            track = pygame.Rect(rect.right - 8, list_top + 2, 3,
                                self.scroll_view - 4)
            pygame.draw.rect(self.screen, C.panel2, track,
                             border_radius=2)
            frac = self.scroll_view / self.scroll_content
            hh = max(24, int(track.h * frac))
            max_scroll = max(1.0, self.scroll_content - self.scroll_view)
            pos = self.scroll / max_scroll
            handle = pygame.Rect(track.x, track.y + int(pos * (track.h - hh)),
                                 3, hh)
            pygame.draw.rect(self.screen, C.border_hi, handle,
                             border_radius=2)

    def draw_pattern_row(self, row, entry):
        active = entry.key == self.pattern_key
        hover = row.collidepoint(self.hover_pos)
        if active:
            pygame.draw.rect(self.screen, C.accent_dim, row,
                             border_radius=9)
            pygame.draw.rect(self.screen, C.accent, row, width=1,
                             border_radius=9)
            pygame.draw.circle(self.screen, C.accent,
                               (row.x + 11, row.centery), 3)
        elif hover:
            pygame.draw.rect(self.screen, C.hover, row, border_radius=9)
        color = C.accent if active else C.text
        self.text(self.fonts["item"], entry.name, color,
                  (row.x + 20, row.centery), "midleft")
        if entry.cells is not None:
            label = "random" if entry.cells < 0 else fmt_int(entry.cells)
            self.text(self.fonts["small"], label, C.muted,
                      (row.right - 10, row.centery), "midright")

    def draw_canvas(self):
        rect = self.rects["canvas"]
        self.panel(rect, C.canvas, C.border)
        if not self.cur or rect.w < 4 or rect.h < 4:
            return

        zoom = self.zoom
        w = int(rect.w / zoom) + 3
        h = int(rect.h / zoom) + 3
        if w < 1 or h < 1:
            return
        x0 = math.floor(self.cam_x)
        y0 = math.floor(self.cam_y)
        need = w * h
        if self._buf is None or self._buf_size < need:
            self._buf = (ctypes.c_ubyte * need)()
            self._buf_size = need
        buf = self._buf
        self.lib.chunk_store_dump_rect(self.cur, x0, y0, w, h, buf)

        # Exact-length view: pygame validates the buffer size, while the
        # cached allocation may be larger than this frame's rectangle.
        surf = pygame.image.frombuffer(memoryview(buf)[:need], (w, h), "P")
        surf.set_palette([C.canvas, C.cell])
        if zoom < 1.15:
            surf = surf.convert()
            scaled = pygame.transform.smoothscale(
                surf, (max(1, round(w * zoom)), max(1, round(h * zoom))))
        else:
            scaled = pygame.transform.scale(
                surf, (max(1, round(w * zoom)), max(1, round(h * zoom))))

        off_x = (self.cam_x - x0) * zoom
        off_y = (self.cam_y - y0) * zoom
        old_clip = self.screen.get_clip()
        self.screen.set_clip(rect.inflate(-2, -2))
        self.screen.blit(scaled, (round(rect.x - off_x),
                                  round(rect.y - off_y)))

        if zoom >= 5.0:
            self.draw_grid(rect, x0, y0, w, h)
        self.screen.set_clip(old_clip)

    def draw_grid(self, rect, x0, y0, w, h):
        left = rect.x + 1
        right = rect.right - 1
        top = rect.y + 1
        bottom = rect.bottom - 1
        z = self.zoom
        for x in range(x0, x0 + w + 1):
            sx = round(rect.x + (x - self.cam_x) * z)
            if sx < left or sx > right:
                continue
            col = C.chunk_grid if x % 16 == 0 else C.grid
            pygame.draw.line(self.screen, col, (sx, top), (sx, bottom))
        for y in range(y0, y0 + h + 1):
            sy = round(rect.y + (y - self.cam_y) * z)
            if sy < top or sy > bottom:
                continue
            col = C.chunk_grid if y % 16 == 0 else C.grid
            pygame.draw.line(self.screen, col, (left, sy), (right, sy))

    def draw_bottom(self):
        rect = self.rects["bottom"]
        self.panel(rect, C.panel, C.border)
        f = self.fonts

        sep_x = self.buttons[2].rect.right + 18
        pygame.draw.line(self.screen, C.border,
                         (sep_x, rect.y + 21), (sep_x, rect.bottom - 21))

        for btn in self.buttons:
            self.draw_button(btn)

        # Speed label + slider.
        lx, ly = self._label_speed_pos
        self.text(f["tiny"], "SPEED", C.faint, (lx, ly))
        self.text(f["body_b"], self.speed_label(), C.text, (lx + 44, ly - 3))
        slider = self._slider_rect
        pygame.draw.rect(self.screen, C.panel2, slider, border_radius=8)
        t = 1.0 if self.max_mode else self.speed_t()
        fill = pygame.Rect(slider.x, slider.y,
                           max(8, int(slider.w * t)), slider.h)
        pygame.draw.rect(self.screen, C.accent_dim, fill, border_radius=8)
        pygame.draw.rect(self.screen, C.border, slider, width=1,
                         border_radius=8)
        hx = slider.x + int((slider.w - 1) * t)
        pygame.draw.circle(self.screen, C.accent if not self.max_mode
                           else C.cyan, (hx, slider.centery), 7)
        pygame.draw.circle(self.screen, C.accent_ink, (hx, slider.centery), 3)

        # Zoom label.
        zx, zy = self._label_zoom_pos
        self.text(f["tiny"], "ZOOM", C.faint, (zx, zy))
        self.text(f["body_b"], "%s×" % fmt_zoom(self.zoom), C.text,
                  (zx + 40, zy - 3))

    def draw_button(self, btn):
        hover = btn.rect.collidepoint(self.hover_pos)
        if btn.primary:
            fill = C.accent if not hover else (108, 235, 158)
            border = C.accent
        elif btn.active:
            fill = C.accent_dim
            border = C.accent
        elif hover:
            fill = C.hover
            border = C.border_hi
        else:
            fill = C.panel2
            border = C.border
        pygame.draw.rect(self.screen, fill, btn.rect, border_radius=9)
        pygame.draw.rect(self.screen, border, btn.rect, width=1,
                         border_radius=9)

        ink = C.accent_ink if btn.primary else (
            C.accent if btn.active else C.text)
        if btn.label:
            font = (self.fonts["tiny"] if btn.label == "MAX"
                    else self.fonts["body_b"])
            self.text(font, btn.label, ink, btn.rect.center, "center")
            return
        cx, cy = btn.rect.center
        if btn.icon == "play":
            pts = [(cx - 6, cy - 8), (cx - 6, cy + 8), (cx + 9, cy)]
            pygame.draw.polygon(self.screen, ink, pts)
        elif btn.icon == "pause":
            bar_w, bar_h = 5, 16
            pygame.draw.rect(self.screen, ink,
                             (cx - 7, cy - bar_h // 2, bar_w, bar_h),
                             border_radius=2)
            pygame.draw.rect(self.screen, ink,
                             (cx + 2, cy - bar_h // 2, bar_w, bar_h),
                             border_radius=2)
        elif btn.icon == "step":
            pygame.draw.polygon(self.screen, ink,
                                [(cx - 7, cy - 7), (cx - 7, cy + 7),
                                 (cx + 3, cy)])
            pygame.draw.rect(self.screen, ink,
                             (cx + 6, cy - 7, 3, 14), border_radius=1)
        elif btn.icon == "reset":
            r = pygame.Rect(cx - 9, cy - 9, 18, 18)
            pygame.draw.arc(self.screen, ink, r, math.radians(40),
                            math.radians(330), 2)
            tip = (cx + 8, cy - 6)
            pygame.draw.polygon(self.screen, ink,
                                [tip, (tip[0] - 6, tip[1] - 1),
                                 (tip[0] - 1, tip[1] + 6)])
        elif btn.icon == "fit":
            for dx, dy, ax, ay in ((-8, -8, 1, 1), (8, -8, -1, 1),
                                   (-8, 8, 1, -1), (8, 8, -1, -1)):
                x, y = cx + dx, cy + dy
                pygame.draw.line(self.screen, ink, (x, y),
                                 (x + 6 * ax, y), 2)
                pygame.draw.line(self.screen, ink, (x, y),
                                 (x, y + 6 * ay), 2)

    def draw_toast(self):
        if not self.toast_text or time.perf_counter() > self.toast_until:
            return
        f = self.fonts["body_b"]
        img = f.render(self.toast_text, True, C.text)
        rect = img.get_rect()
        box = pygame.Rect(0, 0, rect.w + 30, 38)
        canvas = self.rects["canvas"]
        box.center = (canvas.centerx, canvas.bottom - 28)
        pygame.draw.rect(self.screen, (13, 18, 28), box, border_radius=19)
        pygame.draw.rect(self.screen, C.border_hi, box, width=1,
                         border_radius=19)
        self.screen.blit(img, (box.centerx - rect.w // 2,
                               box.centery - rect.h // 2))

    # -- main loop ------------------------------------------------------

    def run(self):
        shots = self.args.screenshot
        limit = self.args.frames
        if shots and limit == 0:
            limit = 45
        try:
            while True:
                self.layout()
                if not self.handle_events():
                    break
                self.update()
                self.draw()
                if limit and self.frame_count >= limit:
                    break
                self.clock.tick(60 if (self.running and not self.done) else 30)
            if shots:
                pygame.image.save(self.screen, shots)
                print("screenshot saved to %s" % shots)
        finally:
            if self.rule_mod:
                self.lib.rule_module_close(self.rule_mod)
            if self.cur:
                self.lib.chunk_store_free(self.cur)
            if self.nxt:
                self.lib.chunk_store_free(self.nxt)
            pygame.quit()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_config(lib, config_path):
    cfg = {"file": None, "rule": None, "end": None, "save": None,
           "save_dense": False, "speed": 60.0}
    if not config_path:
        return cfg
    c = SimConfig()
    if lib.sim_config_parse_file(os.fsencode(config_path),
                                 ctypes.byref(c)) != 0:
        sys.exit("error: invalid config file '%s'" % config_path)
    cfg["file"] = c.file.decode() if c.file else None
    if c.rule:
        cfg["rule"] = c.rule.decode()
    if c.has_end:
        cfg["end"] = c.end
    if c.has_save and c.save:
        cfg["save"] = c.save.decode()
        cfg["save_dense"] = (c.savetype == 1)
    cfg["speed"] = max(1, c.fps) * max(1, c.step)
    lib.sim_config_free(ctypes.byref(c))
    return cfg


def main():
    ap = argparse.ArgumentParser(
        description="Game of Life - modern pygame front-end over the C engine")
    ap.add_argument("-c", "--config", dest="config_opt",
                    help="simulation config file (key=value)")
    ap.add_argument("config", nargs="?", help="simulation config file")
    ap.add_argument("--pattern", help="start with a catalogue pattern "
                                     "(name or file stem)")
    ap.add_argument("--speed", type=float,
                    help="initial simulation speed in generations/second")
    ap.add_argument("--max", dest="max_speed", action="store_true",
                    help="start in MAX mode (as fast as the engine allows)")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=840)
    ap.add_argument("--screenshot", help="save one frame to this PNG and exit")
    ap.add_argument("--frames", type=int, default=0,
                    help="quit after N frames (testing helper)")
    ap.add_argument("--list-patterns", action="store_true",
                    help="print the pattern catalogue and exit")
    args = ap.parse_args()

    lib, root = load_engine()

    if args.list_patterns:
        for e in read_catalog(root):
            if e.cells is None:
                count = ""
            elif e.cells < 0:
                count = " (generated)"
            else:
                count = " (%d cells)" % e.cells
            print("%-14s %-22s %s%s" % (e.category, e.name, e.rel, count))
        return

    config_path = args.config_opt or args.config
    cfg = parse_config(lib, config_path)
    if args.speed is not None:
        cfg["speed"] = clamp(args.speed, 1, 1_000_000)
    args.file_from_config = cfg["file"]
    args.config = config_path

    pygame.init()
    app = App(lib, root, args, cfg)
    app.run()


if __name__ == "__main__":
    main()
