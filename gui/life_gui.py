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
    left / right drag       paint / erase cells (auto-pauses)
    middle or Shift+drag    pan the view (arrows also pan)
    Ctrl+Z / Ctrl+Y         undo / redo the last edit strokes
    Ctrl+S                  save the edited pattern
    C                       clear the grid (Ctrl+Z restores it)
    T                       capture a timeline snapshot now
    [ / ]                   rewind / forward to the previous / next snapshot
    G                       start / stop an animated GIF recording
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

import app_settings
import recorder
import rle_format
import rule_presets
import ui_themes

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


class LifeBS(ctypes.Structure):
    """Mirror of life_bs_rule from include/rule.h."""
    _fields_ = [("birth", ctypes.c_uint), ("survive", ctypes.c_uint)]


# Signature of chunk_store_for_each's callback.
FOREACH_CB = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_int,
                              ctypes.c_void_p)

# Timeline snapshots (one cloned store every N generations, capped) and
# cycle detection limits (hashing is O(population), so skip large soups).
TIMELINE_INTERVAL = 50
TIMELINE_MAX = 24
TIMELINE_POP_LIMIT = 100_000
CYCLE_MAX_SAMPLES = 1024
HASH_POP_LIMIT = 200_000
RECORD_FPS_CHOICES = (5, 10, 15, 20, 30, 60)
RECORD_SECONDS_CHOICES = (5, 10, 20, 30, 60)


def app_root():
    """Directory for settings, saves and recordings.

    In a PyInstaller bundle the executable directory is writable, while the
    read-only data (patterns, liblife) lives in ``sys._MEIPASS``. During
    development both are the project root.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(here)


def load_engine():
    """Locate the shared library and declare every prototype used here."""
    root = app_root()
    suffixes = (".dll",) if sys.platform == "win32" else (
        (".dylib", ".so") if sys.platform == "darwin" else (".so", ".dll"))
    bases = []
    if getattr(sys, "frozen", False):
        bases.append(getattr(sys, "_MEIPASS", root))
    bases.extend([root, os.getcwd(), "."])
    path = None
    for base in bases:
        for suffix in suffixes:
            candidate = os.path.join(base, "bin", "liblife" + suffix)
            if os.path.exists(candidate):
                path = candidate
                break
        if path:
            break
    if path is None:
        sys.exit("error: cannot find bin/liblife (run mingw32-make)")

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
    lib.chunk_store_set_cells.restype = ctypes.c_long
    lib.chunk_store_set_cells.argtypes = [ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_int),
                                          ctypes.c_long]
    lib.chunk_store_population.restype = ctypes.c_long
    lib.chunk_store_population.argtypes = [ctypes.c_void_p]
    lib.chunk_store_step.restype = None
    lib.chunk_store_step.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p]
    lib.chunk_store_step_n.restype = ctypes.c_long
    lib.chunk_store_step_n.argtypes = [
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p, ctypes.c_long]
    lib.chunk_store_step_bs.restype = None
    lib.chunk_store_step_bs.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.POINTER(LifeBS)]
    lib.chunk_store_step_bs_n.restype = ctypes.c_long
    lib.chunk_store_step_bs_n.argtypes = [
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(LifeBS), ctypes.c_long]
    lib.life_bs_parse.restype = ctypes.c_int
    lib.life_bs_parse.argtypes = [ctypes.POINTER(LifeBS), ctypes.c_char_p]
    lib.life_bs_format.restype = ctypes.c_char_p
    lib.life_bs_format.argtypes = [ctypes.POINTER(LifeBS), ctypes.c_char_p,
                                   ctypes.c_size_t]
    lib.chunk_store_dump_rect.restype = None
    lib.chunk_store_dump_rect.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte)]
    lib.chunk_store_for_each.restype = None
    lib.chunk_store_for_each.argtypes = [ctypes.c_void_p, FOREACH_CB,
                                         ctypes.c_void_p]
    lib.chunk_store_hash.restype = ctypes.c_uint64
    lib.chunk_store_hash.argtypes = [ctypes.c_void_p]
    lib.chunk_store_clone.restype = ctypes.c_void_p
    lib.chunk_store_clone.argtypes = [ctypes.c_void_p]
    lib.chunk_store_equal.restype = ctypes.c_int
    lib.chunk_store_equal.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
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
    """Mutable palette filled from the selected theme in ui_themes."""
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
    glow = (74, 222, 128)


ui_themes.apply(C, ui_themes.DEFAULT)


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
    """Small taskbar icon: a glider on a rounded theme-coloured square."""
    icon = pygame.Surface((32, 32), pygame.SRCALPHA)
    pygame.draw.rect(icon, C.panel, icon.get_rect(), border_radius=7)
    pygame.draw.rect(icon, C.border, icon.get_rect(), width=1,
                     border_radius=7)
    cells = [(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)]
    size = 6
    ox, oy = 7, 7
    for x, y in cells:
        pygame.draw.rect(icon, C.cell,
                         (ox + x * size, oy + y * size, size - 1, size - 1),
                         border_radius=1)
    return icon


def read_catalog(root):
    """Load patterns/catalog.txt, falling back to a directory scan."""
    patterns_dir = os.path.join(root, "patterns")
    if not os.path.isdir(patterns_dir) and getattr(sys, "frozen", False):
        # One-folder bundles keep the read-only patterns in _internal/.
        bundled = os.path.join(getattr(sys, "_MEIPASS", ""), "patterns")
        if os.path.isdir(bundled):
            patterns_dir = bundled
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
                    cells = pattern_cell_count(path)
                else:
                    cells = -1  # generated content
                entries.append(PatternEntry(category, name, rel, path, cells))
    if entries:
        return entries

    # Fallback: scan sub-directories (category = directory name).
    if os.path.isdir(patterns_dir):
        for dirpath, _dirnames, filenames in os.walk(patterns_dir):
            for filename in sorted(filenames):
                if not (filename.endswith(".sparse") or
                        filename.endswith(".rle")):
                    continue
                path = os.path.join(dirpath, filename)
                rel = os.path.relpath(path, patterns_dir).replace("\\", "/")
                folder = os.path.basename(dirpath).replace("_", " ").title()
                name = os.path.splitext(filename)[0].replace("_", " ").title()
                entries.append(PatternEntry(folder, name, rel, path,
                                            pattern_cell_count(path)))
    return entries


def pattern_cell_count(path):
    """Alive-cell count for a catalogue entry (None when unknown)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".rle":
        try:
            return len(rle_format.load_rle(path).cells)
        except (OSError, ValueError):
            return None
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

        # Settings and theme must exist before any palette is used.
        enabled = getattr(args, "settings", True)
        self.settings_path = None
        if enabled:
            self.settings_path = (getattr(args, "settings_file", None) or
                                  os.path.join(root, "life_settings.json"))
        self.settings = app_settings.load(self.settings_path)
        theme = getattr(args, "theme", None) or self.settings["theme"]
        if theme not in ui_themes.BY_NAME:
            theme = ui_themes.DEFAULT
        self.theme_name = theme
        self.theme = ui_themes.apply(C, theme)

        self.rule_mod = None
        self.rule_fn = None
        self.bs_rule = None
        self.rule_spec = rule_presets.DEFAULT
        self.rule_label = rule_presets.label_for(self.rule_spec)
        self.rule_edit = self.rule_spec
        self.rule_edit_active = False

        # Timeline snapshots (cloned stores) and cycle detection. Hashes are
        # only kept, not states, so recognition costs one clone per interval.
        self.timeline = []
        self.last_snapshot_gen = 0
        self.cycle_seen = {}
        self._cycle_order = []
        self._cycle_last_gen = -1
        self.detected_period = 0
        self.cycle_reported = False

        if self.rule_path:
            self.rule_mod = lib.rule_module_open(
                os.fsencode(self.rule_path))
            if not self.rule_mod:
                sys.exit("error: cannot load rule '%s'" % self.rule_path)
            self.rule_fn = lib.rule_module_get(self.rule_mod)
            self.rule_label = os.path.basename(self.rule_path)
        else:
            self.set_bs_rule(self.settings.get("last_rule") or
                             rule_presets.DEFAULT, save=False, quiet=True)

        self.cur = None
        self.nxt = None
        self.generation = 0
        self.done = False
        self.running = True
        self.extinct_reported = False

        base_speed = cfg["speed"]
        if getattr(args, "speed", None) is None and not getattr(
                args, "config", None):
            base_speed = self.settings["speed"]
        self.target_speed = float(clamp(base_speed, 1, 1_000_000))
        self.max_mode = bool(getattr(args, "max_speed", False) or (
            not getattr(args, "config", None) and self.settings["max_mode"]))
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

        # Mouse editing: one stroke updates the live store and records the
        # previous value of every touched cell for undo/redo.
        self._editing = False
        self._edit_last = None
        self._edit_value = 1
        self._edit_old = {}
        self.undo_stack = []
        self.redo_stack = []
        self._cursor_kind = None

        self.scroll = 0.0
        self.scroll_content = 0.0
        self.scroll_view = 0.0

        self.pattern_key = None
        self.pattern_name = "R-pentomino"
        self.pattern_source = None
        self.recorder = None
        self.toast_text = ""
        self.toast_until = 0.0
        self.toast_start = 0.0

        self.fonts = make_fonts()
        self.buttons = []
        self.pattern_rows = []
        self.rects = {}
        self._buf = None
        self._buf_size = 0
        self._gradient = None
        self._gradient_size = None

        # Settings dialog and animation state.
        self.settings_open = False
        self.settings_tab = "Appearance"
        self.settings_hits = []
        self.settings_tabs = []
        self.settings_modal = None
        self.settings_content = None
        self.settings_close_rect = None
        self.settings_scroll = 0.0
        self.settings_scroll_max = 0.0
        self._resume_after_settings = False
        self.gear_rect = None
        self._blobs = None
        self._blobs_size = None
        self._hover_amt = {}
        self._frame_dt = 1.0 / 60.0
        self._last_draw = time.perf_counter()
        self._theme_fade = None
        self._theme_fade_at = 0.0
        self.anim_t0 = time.perf_counter()

        self.catalog = read_catalog(root)
        win = self.settings.get("window")
        if not (isinstance(win, list) and len(win) == 2 and
                all(isinstance(v, int) and v >= 400 for v in win)):
            win = [1280, 840]
        want_w = getattr(args, "width", None) or win[0]
        want_h = getattr(args, "height", None) or win[1]
        info = pygame.display.Info()
        dw = min(want_w, max(720, info.current_w - 80))
        dh = min(want_h, max(540, info.current_h - 100))
        self.screen = pygame.display.set_mode((dw, dh), pygame.RESIZABLE)
        pygame.display.set_caption("Game of Life - sparse chunks")
        pygame.display.set_icon(make_icon())
        self.clock = pygame.time.Clock()
        self.last_time = time.perf_counter()
        self.frame_count = 0

        self.layout()
        self.load_initial_pattern()
        self.last_time = time.perf_counter()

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
        # Restore the last pattern used with this settings file.
        last = self.settings.get("last_pattern")
        if last:
            for e in self.catalog:
                if e.key == last:
                    self.activate_entry(e)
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
        if path.lower().endswith(".rle"):
            return self.load_rle_pattern(path, name, key=key,
                                         running=running)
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

    def load_rle_pattern(self, path, name, key=None, running=None):
        """Import an RLE file: parse in Python, bulk-load into a store."""
        try:
            pattern = rle_format.load_rle(path)
        except (OSError, ValueError) as exc:
            self.toast("Cannot load %s: %s"
                       % (os.path.basename(path), exc), 5)
            return False
        cur, nxt = self.new_stores()
        if cur is None:
            self.toast("Out of memory", 4)
            return False
        if pattern.cells:
            flat = [0] * (2 * len(pattern.cells))
            for i, (x, y) in enumerate(pattern.cells):
                flat[2 * i] = x
                flat[2 * i + 1] = y
            buf = (ctypes.c_int * len(flat))(*flat)
            added = self.lib.chunk_store_set_cells(cur, buf,
                                                   len(pattern.cells))
            if added < 0:
                self.lib.chunk_store_free(cur)
                self.lib.chunk_store_free(nxt)
                self.toast("Out of memory while loading %s"
                           % os.path.basename(path), 5)
                return False
        rule_ok = self.apply_rle_rule(pattern)
        bb = store_bbox(self.lib, cur)
        self.replace_stores(cur, nxt, bb, name, key, path, running=running)
        if not rule_ok:
            self.toast("Ignoring invalid rule in %s: %s"
                       % (name, pattern.rule), 5)
        return True

    def apply_rle_rule(self, pattern):
        """Apply an RLE header rule when the setting allows it.

        Returns False when the header had a rule but the engine rejected
        it (the pattern is still loaded with the current rule).
        """
        if not pattern.rule or not self.settings.get("apply_rle_rule",
                                                     True):
            return True
        spec = rle_format.normalize_rule(pattern.rule)
        if not spec:
            return True
        return self.set_bs_rule(spec, save=False, quiet=True)

    def drop_pattern(self, path):
        """Handle a file dropped onto the window (drag & drop)."""
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".rle", ".sparse"):
            self.toast("Unsupported file: %s" % os.path.basename(path), 4)
            return
        name = os.path.splitext(os.path.basename(path))[0]
        self.load_pattern(path, name, key=None, running=True)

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
        self.clear_history()
        self.clear_cycle()
        self.snapshot_state(force=True)
        self.center_bbox(bb, fit=True)
        self.toast("Loaded %s" % name)
        self.save_settings()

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
        if self.bs_rule is not None:
            done = self.lib.chunk_store_step_bs_n(
                ctypes.byref(a), ctypes.byref(b), ctypes.byref(self.bs_rule),
                n)
        else:
            done = self.lib.chunk_store_step_n(
                ctypes.byref(a), ctypes.byref(b), self.rule_fn, n)
        if done <= 0:
            return 0
        self.cur, self.nxt = a.value, b.value
        self.generation += done
        # Fast-forward modes clone too often to be useful: automatic
        # snapshots only run when a frame advances a reasonable batch.
        if (not self.max_mode and done <= TIMELINE_INTERVAL and
                self.settings.get("timeline", True) and
                self.generation - self.last_snapshot_gen >=
                TIMELINE_INTERVAL):
            self.snapshot_state()
        if self.settings.get("cycle_detect", True):
            self.check_cycle()
        if self.end is not None and self.generation >= self.end:
            self.finish()
        return done

    def finish(self):
        if self.done:
            return
        self.done = True
        self.running = False
        if self.save_path:
            self.save_current(self.save_path)

    def save_current(self, path=None):
        """Write the live store (sparse/dense or RLE); return True on success.

        Without a configured save path (Ctrl+S), the pattern is written to
        ``edited.sparse`` at the project root so editing is never a dead end.
        """
        if not self.cur:
            return False
        path = path or self.save_path or os.path.join(self.root,
                                                      "edited.sparse")
        try:
            if path.lower().endswith(".rle"):
                ok = self.save_rle_pattern(path)
            else:
                dense = (self.save_dense and self.save_path and
                         path == self.save_path)
                save = (self.lib.pattern_save_dense if dense
                        else self.lib.pattern_save_sparse)
                ok = save(os.fsencode(path), self.cur) == 0
        except (OSError, ValueError) as exc:
            self.toast("SAVE FAILED: %s (%s)" % (path, exc), 5)
            return False
        self.toast("Saved to %s" % path if ok
                   else "SAVE FAILED: %s" % path, 5)
        return ok

    def save_rle_pattern(self, path):
        """Export the live store to RLE (Python-side, no C config change)."""
        cells = []
        self.lib.chunk_store_for_each(
            self.cur,
            FOREACH_CB(lambda x, y, _ctx: cells.append((x, y))), None)
        rule = self.rule_spec if self.bs_rule is not None else None
        rle_format.save_rle(path, cells, rule=rule,
                            comments=["Exported by Game of Life GUI"])
        return True

    # -- GIF recording --------------------------------------------------

    def recording(self):
        return self.recorder is not None and self.recorder.active

    def start_recording(self):
        """Begin a GIF capture of the whole window."""
        if self.recording():
            return False
        fps = clamp(int(self.settings.get("record_fps", 20)), 1, 60)
        seconds = clamp(float(self.settings.get("record_seconds", 20.0)),
                        0.5, 300.0)
        folder = os.path.join(self.root, "recordings")
        path = os.path.join(folder, time.strftime("life_%Y%m%d_%H%M%S.gif"))
        try:
            os.makedirs(folder, exist_ok=True)
            if os.path.exists(path):
                stem, ext = os.path.splitext(path)
                path = "%s_%d%s" % (stem, int(time.time() * 1000) % 1000,
                                    ext)
            self.recorder = recorder.Recorder(
                path, self.screen.get_size(), fps=fps, seconds=seconds)
        except (OSError, ValueError, pygame.error) as exc:
            self.recorder = None
            self.toast("Recording failed: %s" % exc, 4)
            return False
        self.toast("Recording to %s (%d fps, %gs) - G stops"
                   % (os.path.basename(path), fps, seconds), 4)
        return True

    def stop_recording(self, silent=False):
        rec = self.recorder
        if rec is None:
            return
        self.recorder = None
        try:
            rec.close()
        except OSError:
            pass
        if not silent:
            if rec.frames:
                self.toast("Saved %s (%d frames)"
                           % (os.path.relpath(rec.path, self.root),
                              rec.frames), 4)
            else:
                try:
                    os.remove(rec.path)
                except OSError:
                    pass
                self.toast("Recording cancelled (no frames)", 3)

    def toggle_recording(self):
        if self.recording():
            self.stop_recording()
        else:
            self.start_recording()

    def capture_recording_frame(self):
        rec = self.recorder
        if rec is None or not rec.active:
            return
        try:
            rec.add_frame(self.screen)
        except (OSError, ValueError, pygame.error) as exc:
            self.recorder = None
            try:
                rec.close()
            except OSError:
                pass
            self.toast("Recording stopped: %s" % exc, 4)
            return
        if not rec.active:  # duration reached inside add_frame
            self.recorder = None
            self.toast("Saved %s (%d frames)"
                       % (os.path.relpath(rec.path, self.root),
                          rec.frames), 4)

    # -- mouse editing --------------------------------------------------

    def cell_at(self, pos):
        """World cell under a screen position, or None outside the canvas."""
        rect = self.rects.get("canvas")
        if rect is None or not rect.collidepoint(pos):
            return None
        return (math.floor(self.cam_x + (pos[0] - rect.x) / self.zoom),
                math.floor(self.cam_y + (pos[1] - rect.y) / self.zoom))

    def brush_size(self):
        return max(1, int(self.settings.get("brush", 1)))

    def begin_edit(self, pos, alive):
        """Start a paint (alive=1) or erase (alive=0) stroke."""
        if not self.cur:
            return
        self._editing = True
        self._edit_value = 1 if alive else 0
        self._edit_old = {}
        self._edit_last = self.cell_at(pos)
        if self._edit_last is not None:
            self.paint_brush(self._edit_last[0], self._edit_last[1],
                             self._edit_value)
        # Editing is deliberate: stop the simulation and reset the cycle
        # bookkeeping so the edited state is not mistaken for the old one.
        self.running = False
        self.done = False
        self.extinct_reported = False
        self.redo_stack.clear()
        self.clear_cycle()
        # In MAX mode one frame advances hundreds of generations, so a small
        # drawing would die before the user could see it. Painting implies
        # watching the result: fall back to the configured speed.
        if self.max_mode:
            self.max_mode = False
            self.max_batch = 100
            self.measured_rate = 0.0
            self.toast("Max speed off while editing", 2.2)

    def paint_brush(self, cx, cy, alive):
        """Set a square brush footprint, recording old values once."""
        if not self.cur:
            return
        size = self.brush_size()
        ox = cx - (size - 1) // 2
        oy = cy - (size - 1) // 2
        for y in range(oy, oy + size):
            for x in range(ox, ox + size):
                key = (x, y)
                if key in self._edit_old:
                    continue
                old = self.lib.chunk_store_get(self.cur, x, y)
                if old == alive:
                    continue
                self.lib.chunk_store_set(self.cur, x, y, alive)
                self._edit_old[key] = old

    def paint_line(self, start, end, alive):
        """Paint a Bresenham line so fast drags leave no gaps."""
        x0, y0 = start
        x1, y1 = end
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.paint_brush(x0, y0, alive)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def end_edit(self):
        """Finish a stroke and push it onto the undo stack."""
        self._editing = False
        self._edit_last = None
        if self._edit_old:
            new = self._edit_value
            edits = {key: (old, new)
                     for key, old in self._edit_old.items()}
            self.undo_stack.append(edits)
            if len(self.undo_stack) > 100:
                del self.undo_stack[0]
        self._edit_old = {}

    def undo_edit(self):
        if not self.undo_stack or not self.cur:
            self.toast("Nothing to undo", 1.5)
            return
        edits = self.undo_stack.pop()
        for (x, y), (old, _new) in edits.items():
            self.lib.chunk_store_set(self.cur, x, y, old)
        self.redo_stack.append(edits)
        self.running = False
        self.done = False
        self.clear_cycle()
        self.toast("Undo - %d cells" % len(edits), 1.6)

    def redo_edit(self):
        if not self.redo_stack or not self.cur:
            self.toast("Nothing to redo", 1.5)
            return
        edits = self.redo_stack.pop()
        for (x, y), (_old, new) in edits.items():
            self.lib.chunk_store_set(self.cur, x, y, new)
        self.undo_stack.append(edits)
        if len(self.undo_stack) > 100:
            del self.undo_stack[0]
        self.running = False
        self.done = False
        self.clear_cycle()
        self.toast("Redo - %d cells" % len(edits), 1.6)

    def clear_grid(self):
        """Remove every live cell (Ctrl+Z restores the cleared cells)."""
        if not self.cur:
            return
        cells = []
        self.lib.chunk_store_for_each(
            self.cur, FOREACH_CB(lambda x, y, _ctx: cells.append((x, y))),
            None)
        if not cells:
            self.running = False
            self.toast("Grid is already empty", 1.8)
            return
        for x, y in cells:
            self.lib.chunk_store_set(self.cur, x, y, 0)
        self.undo_stack.append({cell: (1, 0) for cell in cells})
        if len(self.undo_stack) > 100:
            del self.undo_stack[0]
        self.redo_stack.clear()
        self.generation = 0
        self.done = False
        self.running = False
        self.extinct_reported = False
        self.accumulator = 0.0
        self.last_snapshot_gen = 0
        self.clear_cycle()
        self.toast("Grid cleared - Ctrl+Z restores %d cells" % len(cells), 3)

    # -- timeline and cycle detection -----------------------------------

    def clear_cycle(self):
        """Forget the hashes of previous generations."""
        self.cycle_seen.clear()
        self._cycle_order = []
        self._cycle_last_gen = -1
        self.detected_period = 0
        self.cycle_reported = False

    def free_history(self):
        """Release every cloned snapshot without touching the live store."""
        for snap in self.timeline:
            self.lib.chunk_store_free(snap["store"])
        self.timeline = []

    def clear_history(self):
        self.free_history()
        self.last_snapshot_gen = self.generation

    def snapshot_state(self, force=False):
        """Clone the live state into the timeline; return True on success."""
        if not self.cur:
            return False
        if not force and not self.settings.get("timeline", True):
            return False
        if max(0, self.generation - self.last_snapshot_gen) < (
                TIMELINE_INTERVAL) and not force:
            return False
        pop = self.lib.chunk_store_population(self.cur)
        if pop > TIMELINE_POP_LIMIT:
            if force:
                self.toast("Pattern too large for a snapshot (%s cells)"
                           % fmt_int(pop), 3)
            self.last_snapshot_gen = self.generation
            return False
        store = self.lib.chunk_store_clone(self.cur)
        if not store:
            return False
        existing = next((s for s in self.timeline
                         if s["generation"] == self.generation), None)
        if existing is not None:
            # Re-running over a rewound generation replaces the old branch.
            self.lib.chunk_store_free(existing["store"])
            self.timeline.remove(existing)
        h = (self.lib.chunk_store_hash(self.cur)
             if pop <= HASH_POP_LIMIT else 0)
        self.timeline.append({"generation": self.generation,
                              "store": store, "pop": pop, "hash": h})
        self.timeline.sort(key=lambda s: s["generation"])
        while len(self.timeline) > TIMELINE_MAX:
            old = self.timeline.pop(0)
            self.lib.chunk_store_free(old["store"])
        self.last_snapshot_gen = self.generation
        return True

    def restore_snapshot(self, index):
        """Load a snapshot into the live stores (future ones are kept)."""
        if index < 0 or index >= len(self.timeline):
            return False
        snap = self.timeline[index]
        cur = self.lib.chunk_store_clone(snap["store"])
        nxt = self.lib.chunk_store_new()
        if not cur or not nxt:
            if cur:
                self.lib.chunk_store_free(cur)
            if nxt:
                self.lib.chunk_store_free(nxt)
            self.toast("Out of memory", 3)
            return False
        if self.cur:
            self.lib.chunk_store_free(self.cur)
        if self.nxt:
            self.lib.chunk_store_free(self.nxt)
        self.cur, self.nxt = cur, nxt
        self.generation = snap["generation"]
        self.last_snapshot_gen = self.generation
        self.done = False
        self.running = False
        self.extinct_reported = False
        self.accumulator = 0.0
        self.clear_cycle()
        self.toast("Restored generation %s (%s cells) - ] goes forward"
                   % (fmt_int(snap["generation"]), fmt_int(snap["pop"])), 2.6)
        return True

    def step_snapshot(self, direction):
        """Rewind to the previous / next snapshot around the current gen."""
        if not self.timeline:
            self.toast("No snapshots yet - press T to capture one", 2.4)
            return
        gen = self.generation
        if direction < 0:
            older = [i for i, s in enumerate(self.timeline)
                     if s["generation"] < gen]
            if older:
                self.restore_snapshot(max(older))
            else:
                self.toast("Already at the oldest snapshot", 1.8)
        else:
            newer = [i for i, s in enumerate(self.timeline)
                     if s["generation"] > gen]
            if newer:
                self.restore_snapshot(min(newer))
            else:
                self.toast("Already at the newest snapshot", 1.8)

    def check_cycle(self):
        """Hash the state and pause when a generation repeats exactly."""
        if not self.cur or not self.settings.get("cycle_detect", True):
            return
        if self.generation == self._cycle_last_gen:
            return
        self._cycle_last_gen = self.generation
        pop = self.lib.chunk_store_population(self.cur)
        if pop == 0 or pop > HASH_POP_LIMIT:
            return
        h = self.lib.chunk_store_hash(self.cur)
        prev = self.cycle_seen.get(h)
        if prev is not None and self.generation > prev:
            self.detected_period = self.generation - prev
            self.cycle_seen[h] = self.generation
            self._cycle_order.append((self.generation, h))
            if not self.cycle_reported:
                self.cycle_reported = True
                if self.running:
                    self.running = False
                    self.toast("Cycle detected: period %d at generation %s"
                               " - paused"
                               % (self.detected_period,
                                  fmt_int(self.generation)), 4)
                else:
                    self.toast("Cycle detected: period %d"
                               % self.detected_period, 3)
            return
        self.cycle_seen[h] = self.generation
        self._cycle_order.append((self.generation, h))
        if len(self._cycle_order) > CYCLE_MAX_SAMPLES:
            # Forget the oldest sample so both structures stay bounded;
            # a hash re-seen later keeps its newer generation mapping.
            old_gen, old_hash = self._cycle_order.pop(0)
            if self.cycle_seen.get(old_hash) == old_gen:
                del self.cycle_seen[old_hash]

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

    # -- settings, theme and animation ----------------------------------

    def save_settings(self):
        """Persist the live values into the settings file (best effort)."""
        if not self.settings_path:
            return
        s = self.settings
        s["theme"] = self.theme_name
        s["speed"] = float(self.target_speed)
        s["max_mode"] = bool(self.max_mode)
        s["last_pattern"] = self.pattern_key
        if self.bs_rule is not None:
            s["last_rule"] = self.rule_spec
        try:
            s["window"] = [self.screen.get_width(),
                           self.screen.get_height()]
        except (pygame.error, AttributeError):
            pass
        app_settings.save(self.settings_path, s)

    def set_bs_rule(self, spec, save=True, quiet=False):
        """Switch to a built-in B/S rule, replacing any dynamic module."""
        rule = LifeBS()
        text = str(spec).strip().encode("ascii", "ignore")
        if self.lib.life_bs_parse(ctypes.byref(rule), text) != 0:
            if not quiet:
                self.toast("Invalid rule: %s (use B3/S23)" % spec, 3.0)
            return False
        buf = ctypes.create_string_buffer(24)
        canonical = self.lib.life_bs_format(
            ctypes.byref(rule), ctypes.cast(buf, ctypes.c_char_p), len(buf))
        self.rule_spec = (canonical.decode("ascii")
                          if canonical else rule_presets.DEFAULT)
        if self.rule_mod:
            self.lib.rule_module_close(self.rule_mod)
            self.rule_mod = None
        self.rule_fn = None
        self.rule_path = None
        self.bs_rule = rule
        self.rule_label = rule_presets.label_for(self.rule_spec)
        self.rule_edit = self.rule_spec
        self.rule_edit_active = False
        self.settings["last_rule"] = self.rule_spec
        self.clear_cycle()
        if save:
            self.save_settings()
            self.toast("Rule: %s" % self.rule_label, 2.2)
        return True

    def set_theme(self, name, fade=True):
        if name not in ui_themes.BY_NAME or name == self.theme_name:
            return
        if fade:
            try:
                self._theme_fade = self.screen.copy()
                self._theme_fade_at = time.perf_counter()
            except pygame.error:
                self._theme_fade = None
        self.theme_name = name
        self.theme = ui_themes.apply(C, name)
        self.settings["theme"] = name
        self._gradient = None
        self._blobs = None
        self._hover_amt.clear()
        try:
            pygame.display.set_icon(make_icon())
        except pygame.error:
            pass
        self.save_settings()

    def toggle_setting(self, key):
        if key not in self.settings:
            return
        self.settings[key] = not bool(self.settings[key])
        if key == "animations" and not self.settings[key]:
            self._hover_amt.clear()
        if key == "cycle_detect" and not self.settings[key]:
            self.clear_cycle()
        self.save_settings()
        self.layout()

    def open_settings(self, tab=None):
        if self.settings_open:
            return
        self._resume_after_settings = self.running
        self.running = False
        self.settings_open = True
        if tab:
            self.settings_tab = tab
        self.settings_scroll = 0.0
        self.layout()

    def close_settings(self):
        if not self.settings_open:
            return
        self.settings_open = False
        self.rule_edit_active = False
        if self._resume_after_settings and not self.done:
            self.running = True
        self._resume_after_settings = False
        self.save_settings()
        self.layout()

    def reset_settings(self):
        win = [self.screen.get_width(), self.screen.get_height()]
        self.settings = dict(app_settings.DEFAULTS)
        self.settings["window"] = win
        self.settings["recent"] = []
        self.set_theme(self.settings["theme"])
        self.set_bs_rule(rule_presets.DEFAULT)
        self.save_settings()
        self.layout()
        self.toast("Settings reset to defaults")

    def build_blobs(self):
        """Cache three soft radial glows used by the animated background."""
        size = 420
        blobs = []
        half = size // 2
        for color in (C.glow, C.cyan, C.accent):
            surf = pygame.Surface((size, size), pygame.SRCALPHA)
            for radius in range(half - 4, 8, -6):
                t = 1.0 - radius / float(half)
                alpha = 6 + int(94 * (t ** 1.6))
                pygame.draw.circle(surf, (*color, alpha), (half, half),
                                   radius)
            blobs.append(surf)
        self._blobs = blobs
        self._blobs_size = size

    def animate_ui(self, dt):
        """Ease hover colours; instant when animations are disabled."""
        if not self.settings["animations"]:
            for btn in self.buttons:
                self._hover_amt[btn.action] = (
                    1.0 if btn.rect.collidepoint(self.hover_pos) else 0.0)
            return
        k = 1.0 - math.exp(-18.0 * dt)
        for btn in self.buttons:
            target = 1.0 if btn.rect.collidepoint(self.hover_pos) else 0.0
            old = self._hover_amt.get(btn.action, target)
            self._hover_amt[btn.action] = old + (target - old) * k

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
        px += 60
        self.buttons.append(Button(
            pygame.Rect(px, controls_y, 52, 34), "record",
            "Record an animated GIF", label="REC",
            active=self.recording()))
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

        self.gear_rect = pygame.Rect(sidebar.right - 40, sidebar.y + 10,
                                     28, 28)
        if self.settings_open:
            self.layout_settings()
        else:
            self.settings_modal = None
            self.settings_hits = []

        self._update_cursor()
        return self.rects

    def layout_settings(self):
        """Geometry for the modal settings dialog and its hit targets."""
        w, h = self.screen.get_size()
        mw = min(760, max(480, w - 60))
        mh = min(620, max(400, h - 50))
        modal = pygame.Rect(0, 0, mw, mh)
        modal.center = (w // 2, h // 2)
        self.settings_modal = modal
        self.settings_hits = []

        close = pygame.Rect(modal.right - 44, modal.y + 14, 28, 28)
        self.settings_close_rect = close
        self.settings_hits.append({"rect": close, "kind": "close",
                                   "value": None})
        tab_y = modal.y + 70
        gap = 8
        tab_w = min(140, (modal.w - 40 - gap * 4) // 5)
        self.settings_tabs = []
        for index, name in enumerate(("Appearance", "Simulation", "Editing",
                                      "History", "About")):
            r = pygame.Rect(modal.x + 20 + index * (tab_w + gap), tab_y,
                            tab_w, 32)
            self.settings_tabs.append((r, name))
            self.settings_hits.append({"rect": r, "kind": "tab",
                                       "value": name})

        content = pygame.Rect(modal.x + 22, tab_y + 46, modal.w - 44,
                              modal.bottom - 54 - (tab_y + 46))
        self.settings_content = content
        footer_y = modal.bottom - 46
        reset = pygame.Rect(modal.x + 22, footer_y + 8, 152, 28)
        done = pygame.Rect(modal.right - 22 - 86, footer_y + 8, 86, 28)
        self.settings_reset_rect = reset
        self.settings_done_rect = done
        self.settings_hits.append({"rect": reset, "kind": "reset",
                                   "value": None})
        self.settings_hits.append({"rect": done, "kind": "close",
                                   "value": None})

        tab = self.settings_tab
        if tab == "Appearance":
            themes = ui_themes.THEMES
            cols = 5 if content.w >= 600 else 4
            g = 8
            item_w = (content.w - g * (cols - 1)) // cols
            item_h = 56
            row_h = item_h + 6
            rows = (len(themes) + cols - 1) // cols
            grid_h = rows * row_h
            toggles = (("animations", "Animated background"),
                       ("show_grid", "Grid lines"),
                       ("cell_glow", "Cell glow"))
            content_h = 6 + grid_h + 10 + len(toggles) * 36
            self.settings_scroll = clamp(
                self.settings_scroll, 0, max(0, content_h - content.h))
            y = content.y + 6 - self.settings_scroll
            for index, theme in enumerate(themes):
                col = index % cols
                row = index // cols
                r = pygame.Rect(content.x + col * (item_w + g),
                                y + row * row_h, item_w, item_h)
                self.settings_hits.append({"rect": r, "kind": "theme",
                                           "value": theme["name"]})
            ty = y + grid_h + 10
            for key, _label in toggles:
                r = pygame.Rect(content.x, ty, content.w, 32)
                self.settings_hits.append({"rect": r, "kind": "toggle",
                                           "value": key})
                ty += 36
        elif tab == "Simulation":
            presets = rule_presets.PRESETS
            cols = 3 if content.w >= 560 else 2
            gap = 8
            chip_h = 30
            chip_w = (content.w - gap * (cols - 1)) // cols
            rows = (len(presets) + cols - 1) // cols
            toggles = (("cycle_detect", "Detect cycles and auto-pause"),
                       ("timeline", "Timeline snapshots"),
                       ("auto_pause_extinct", "Pause when population extinct"),
                       ("apply_rle_rule", "Apply rule stored in RLE files"))
            content_h = (28 + rows * (chip_h + 6) + 12 + 46 + 14 +
                         len(toggles) * 40 + 40 + 2 * 40 + 10)
            self.settings_scroll = clamp(
                self.settings_scroll, 0, max(0, content_h - content.h))
            ty = content.y + 28 - self.settings_scroll
            for index, (name, spec, _desc) in enumerate(presets):
                col = index % cols
                row = index // cols
                r = pygame.Rect(content.x + col * (chip_w + gap),
                                ty + row * (chip_h + 6), chip_w, chip_h)
                self.settings_hits.append({"rect": r,
                                           "kind": "rule_preset",
                                           "value": name})
            ty += rows * (chip_h + 6) + 12
            custom = pygame.Rect(content.x, ty, content.w, 42)
            self.settings_hits.append({"rect": custom,
                                       "kind": "rule_custom",
                                       "value": None})
            ty += 46 + 14
            for key, _label in toggles:
                r = pygame.Rect(content.x, ty, content.w, 38)
                self.settings_hits.append({"rect": r,
                                           "kind": "sim_row",
                                           "value": key})
                ty += 40
            ty += 26
            for key in ("record_fps", "record_seconds"):
                r = pygame.Rect(content.x, ty, content.w, 38)
                self.settings_hits.append({"rect": r,
                                           "kind": "record_opt",
                                           "value": key})
                ty += 40
        elif tab == "Editing":
            brushes = (1, 2, 4, 8)
            actions = (("Undo", "undo"), ("Redo", "redo"), ("Clear", "clear"))
            content_h = 96 + 160 + 48
            self.settings_scroll = clamp(
                self.settings_scroll, 0, max(0, content_h - content.h))
            ty = content.y + 36 - self.settings_scroll
            for index, size in enumerate(brushes):
                r = pygame.Rect(content.x + index * 56, ty, 48, 32)
                self.settings_hits.append({"rect": r, "kind": "brush",
                                           "value": size})
            ty += 48
            for index, (_label, action) in enumerate(actions):
                r = pygame.Rect(content.x + index * 96, ty, 88, 32)
                self.settings_hits.append({"rect": r,
                                           "kind": "edit_action",
                                           "value": action})
            self.settings_scroll_max = max(0, content_h - content.h)
        elif tab == "History":
            rows = len(self.timeline)
            content_h = 6 + 46 + max(1, rows) * 46 + 10
            self.settings_scroll = clamp(
                self.settings_scroll, 0, max(0, content_h - content.h))
            ty = content.y + 6 - self.settings_scroll
            capture = pygame.Rect(content.x, ty, 150, 32)
            clear = pygame.Rect(content.x + 158, ty, 90, 32)
            self.settings_hits.append({"rect": capture,
                                       "kind": "history_action",
                                       "value": "capture"})
            self.settings_hits.append({"rect": clear,
                                       "kind": "history_action",
                                       "value": "clear"})
            ty += 46
            if rows:
                for index in range(rows - 1, -1, -1):
                    r = pygame.Rect(content.x, ty, content.w, 42)
                    self.settings_hits.append({"rect": r,
                                               "kind": "snapshot",
                                               "value": index})
                    ty += 46
            else:
                ty += 26
        else:
            self.settings_scroll_max = 0
            self.settings_scroll = 0.0
            return
        self.settings_scroll_max = max(0, content_h - content.h)

    def _update_cursor(self):
        if self.settings_open:
            hand = any(h["rect"].collidepoint(self.hover_pos)
                       for h in self.settings_hits)
        else:
            hand = any(b.rect.collidepoint(self.hover_pos)
                       for b in self.buttons)
            if not hand:
                hand = (self.gear_rect is not None and
                        self.gear_rect.collidepoint(self.hover_pos))
            if not hand:
                hand = any(r.collidepoint(self.hover_pos)
                           for r, _e in self.pattern_rows)
        canvas = self.rects.get("canvas")
        if hand:
            kind = pygame.SYSTEM_CURSOR_HAND
        elif not self.settings_open and canvas is not None and \
                canvas.collidepoint(self.hover_pos):
            kind = pygame.SYSTEM_CURSOR_CROSSHAIR
        else:
            kind = pygame.SYSTEM_CURSOR_ARROW
        if kind != self._cursor_kind:
            self._cursor_kind = kind
            try:
                pygame.mouse.set_cursor(kind)
            except pygame.error:
                pass  # headless/dummy drivers have no system cursor

    # -- events ---------------------------------------------------------

    def handle_events(self):
        drop_type = getattr(pygame, "DROPFILE", None)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if drop_type is not None and event.type == drop_type:
                self.drop_pattern(os.fsdecode(event.file))
                continue
            if event.type == pygame.VIDEORESIZE:
                self.screen = pygame.display.set_mode(
                    (max(720, event.w), max(540, event.h)), pygame.RESIZABLE)
                self._gradient = None
                self.layout()
                self.save_settings()
                continue
            if event.type == pygame.KEYDOWN:
                if not self.on_key(event):
                    return False
                continue
            if event.type == pygame.MOUSEMOTION:
                self.hover_pos = event.pos
                if self._editing:
                    cell = self.cell_at(event.pos)
                    if cell is not None:
                        if self._edit_last is None:
                            self.paint_brush(cell[0], cell[1],
                                             self._edit_value)
                        else:
                            self.paint_line(self._edit_last, cell,
                                            self._edit_value)
                        self._edit_last = cell
                    else:
                        self._edit_last = None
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
                if self.settings_open:
                    self.on_settings_click(event.pos)
                    continue
                on_canvas = self.rects["canvas"].collidepoint(event.pos)
                shift = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
                if on_canvas and (event.button == 2 or
                                  (event.button == 1 and shift)):
                    # Middle drag (or Shift+left) pans the view.
                    self.dragging = True
                    self.drag_pos = event.pos
                    continue
                if event.button == 1:
                    if self.on_click(event.pos):
                        continue
                    if on_canvas:
                        self.begin_edit(event.pos, 1)
                    continue
                if event.button == 3 and on_canvas:
                    self.begin_edit(event.pos, 0)
                continue
            if event.type == pygame.MOUSEBUTTONUP:
                if self._editing and event.button in (1, 3):
                    self.end_edit()
                self.dragging = False
                self.speed_drag = False
                continue
            if event.type == pygame.MOUSEWHEEL:
                self.on_wheel(event.y)
                continue
        return True

    def on_key(self, event):
        key = event.key
        if self.settings_open:
            if self.rule_edit_active:
                if key == pygame.K_ESCAPE:
                    self.rule_edit_active = False
                    self.rule_edit = self.rule_spec
                elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self.set_bs_rule(self.rule_edit)
                    self.layout()
                elif key == pygame.K_BACKSPACE:
                    self.rule_edit = self.rule_edit[:-1]
                else:
                    ch = event.unicode.upper()
                    if ch in "BS0123456789/ " and len(self.rule_edit) < 20:
                        self.rule_edit += ch
                return True
            if key == pygame.K_ESCAPE or key == pygame.K_F1:
                self.close_settings()
            elif key == pygame.K_TAB:
                names = ["Appearance", "Simulation", "Editing", "History",
                         "About"]
                index = (names.index(self.settings_tab) + 1) % len(names)
                self.settings_tab = names[index]
                self.settings_scroll = 0.0
                self.layout()
            return True
        mods = getattr(event, "mod", 0) or pygame.key.get_mods()
        if mods & pygame.KMOD_CTRL:
            if key == pygame.K_z:
                if mods & pygame.KMOD_SHIFT:
                    self.redo_edit()
                else:
                    self.undo_edit()
                return True
            if key == pygame.K_y:
                self.redo_edit()
                return True
            if key == pygame.K_s:
                self.save_current()
                return True
        if key == pygame.K_ESCAPE:
            return False
        if key == pygame.K_F1:
            self.open_settings()
        elif key == pygame.K_SPACE:
            self.do_action("toggle")
        elif key == pygame.K_s:
            self.do_action("step")
        elif key == pygame.K_r:
            self.do_action("reset")
        elif key == pygame.K_c:
            self.do_action("clear")
        elif key == pygame.K_m:
            self.do_action("speed_max")
        elif key == pygame.K_g:
            self.do_action("record")
        elif key == pygame.K_f or key == pygame.K_HOME:
            self.do_action("fit")
        elif key in (pygame.K_EQUALS, pygame.K_PLUS, pygame.K_KP_PLUS):
            self.change_speed(2.0)
        elif key in (pygame.K_MINUS, pygame.K_KP_MINUS):
            self.change_speed(0.5)
        elif key == pygame.K_t:
            if self.snapshot_state(force=True):
                self.toast("Snapshot at generation %s"
                           % fmt_int(self.generation), 2)
            else:
                self.toast("Cannot snapshot this state", 2.4)
        elif key == pygame.K_LEFTBRACKET:
            self.step_snapshot(-1)
        elif key == pygame.K_RIGHTBRACKET:
            self.step_snapshot(1)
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
        if self.settings_open:
            self.settings_scroll = clamp(
                self.settings_scroll - delta * 42, 0,
                self.settings_scroll_max)
            self.layout()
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
        if self.gear_rect is not None and self.gear_rect.collidepoint(pos):
            self.open_settings()
            return True
        for rect, entry in self.pattern_rows:
            if rect.collidepoint(pos):
                self.activate_entry(entry)
                return True
        return False

    def on_settings_click(self, pos):
        modal = self.settings_modal
        if modal is None:
            return False
        if not modal.collidepoint(pos):
            self.rule_edit_active = False
            self.close_settings()
            return True
        for hit in self.settings_hits:
            rect = hit["rect"]
            if not rect.collidepoint(pos):
                continue
            kind = hit["kind"]
            value = hit["value"]
            if kind != "rule_custom":
                self.rule_edit_active = False
            if kind == "theme":
                if not self.settings_content.colliderect(rect):
                    continue
                self.set_theme(value)
            elif kind == "toggle":
                if not self.settings_content.colliderect(rect):
                    continue
                self.toggle_setting(value)
            elif kind == "tab":
                self.settings_tab = value
                self.settings_scroll = 0.0
                self.layout()
            elif kind == "brush":
                if self.settings_content.colliderect(rect):
                    self.settings["brush"] = int(value)
                    self.save_settings()
                    self.layout()
            elif kind == "edit_action":
                if self.settings_content.colliderect(rect):
                    if value == "undo":
                        self.undo_edit()
                    elif value == "redo":
                        self.redo_edit()
                    else:
                        self.clear_grid()
            elif kind == "sim_row":
                if self.settings_content.colliderect(rect):
                    self.toggle_setting(value)
            elif kind == "record_opt":
                if self.settings_content.colliderect(rect):
                    choices = (RECORD_FPS_CHOICES
                               if value == "record_fps"
                               else RECORD_SECONDS_CHOICES)
                    current = self.settings.get(value, choices[0])
                    index = (choices.index(int(current))
                             + 1) % len(choices) if int(current) in choices \
                        else 0
                    self.settings[value] = choices[index]
                    self.save_settings()
                    self.layout()
            elif kind == "history_action":
                if self.settings_content.colliderect(rect):
                    if value == "capture":
                        if self.snapshot_state(force=True):
                            self.toast("Snapshot at generation %s"
                                       % fmt_int(self.generation), 2)
                        else:
                            self.toast("Cannot snapshot this state", 2.4)
                    else:
                        self.clear_history()
                        self.toast("History cleared", 2)
                    self.layout()
            elif kind == "snapshot":
                if self.settings_content.colliderect(rect):
                    self.restore_snapshot(int(value))
                    self.layout()
            elif kind == "rule_preset":
                if self.settings_content.colliderect(rect):
                    self.set_bs_rule(rule_presets.BY_NAME[value])
                    self.layout()
            elif kind == "rule_custom":
                if self.settings_content.colliderect(rect):
                    self.rule_edit_active = True
                    self.rule_edit = ""
            elif kind == "reset":
                self.reset_settings()
            elif kind == "close":
                self.close_settings()
            return True
        return True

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
        elif action == "clear":
            self.clear_grid()
        elif action == "speed_down":
            self.change_speed(0.5)
        elif action == "speed_up":
            self.change_speed(2.0)
        elif action == "speed_max":
            self.max_mode = not self.max_mode
            if self.max_mode:
                self.max_batch = 100
                self.measured_rate = 0.0
        elif action == "record":
            self.toggle_recording()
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
            if self.settings.get("auto_pause_extinct", True):
                self.running = False
                self.toast("Population extinct - press R to reset", 4)
            else:
                self.toast("Population extinct", 2.4)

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
        self.toast_start = time.perf_counter()
        self.toast_until = self.toast_start + seconds

    def draw(self):
        now = time.perf_counter()
        dt = min(0.08, max(0.0, now - self._last_draw))
        self._last_draw = now
        self._frame_dt = dt
        self.animate_ui(dt)
        self.layout()
        self.draw_background()
        self.draw_header()
        self.draw_sidebar()
        self.draw_canvas()
        self.draw_bottom()
        if self.settings_open:
            self.draw_settings()
        self.draw_toast()
        self.draw_theme_fade()
        pygame.display.flip()
        self.frame_count += 1
        if self.recorder is not None:
            self.capture_recording_frame()

    def draw_theme_fade(self):
        if self._theme_fade is None:
            return
        elapsed = time.perf_counter() - self._theme_fade_at
        if elapsed >= 0.32:
            self._theme_fade = None
            return
        try:
            self._theme_fade.set_alpha(int(255 * (1.0 - elapsed / 0.32)))
            self.screen.blit(self._theme_fade, (0, 0))
        except pygame.error:
            self._theme_fade = None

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

        if not self.settings.get("animations"):
            return
        if self._blobs is None:
            self.build_blobs()
        t = time.perf_counter() - self.anim_t0
        size = self._blobs_size
        alpha = 210 if self.theme.get("dark", True) else 150
        for index, blob in enumerate(self._blobs):
            x = int(w * 0.5 + math.sin(t * 0.045 + index * 2.1) * w * 0.42
                    - size / 2)
            y = int(h * 0.5 + math.cos(t * 0.033 + index * 1.7) * h * 0.40
                    - size / 2)
            blob.set_alpha(alpha)
            self.screen.blit(blob, (x, y))

    def panel(self, rect, fill=C.panel, border=C.border, radius=14,
              alpha=255):
        if alpha >= 255:
            pygame.draw.rect(self.screen, fill, rect, border_radius=radius)
            pygame.draw.rect(self.screen, border, rect, width=1,
                             border_radius=radius)
            return
        surf = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(surf, (*fill, alpha), surf.get_rect(),
                         border_radius=radius)
        pygame.draw.rect(surf, (*border, 255), surf.get_rect(), width=1,
                         border_radius=radius)
        self.screen.blit(surf, rect.topleft)

    def text(self, font, text, color, pos, anchor="topleft"):
        img = font.render(text, True, color)
        rect = img.get_rect(**{anchor: pos})
        self.screen.blit(img, rect)
        return rect

    def draw_header(self):
        rect = self.rects["header"]
        self.panel(rect, C.panel, C.border, alpha=240)
        f = self.fonts
        dot = (rect.x + 22, rect.y + rect.h // 2)
        pygame.draw.circle(self.screen, C.accent, dot, 5)
        pygame.draw.circle(self.screen, C.accent_dim, dot, 10, 2)
        self.text(f["title"], "GAME OF LIFE", C.text,
                  (rect.x + 40, rect.y + 12))
        subtitle = "sparse chunks  ·  %s" % self.pattern_name
        if self.recording():
            subtitle += "  ·  REC %ds" % int(self.recorder.elapsed())
        self.text(f["small"], subtitle, C.muted,
                  (rect.x + 41, rect.y + 42))

        pop = (self.lib.chunk_store_population(self.cur)
               if self.cur else 0)
        rate = self.measured_rate if self.running else 0.0
        chips = [
            ("GEN", fmt_int(self.generation)),
            ("POP", fmt_int(pop)),
            ("RATE", "%s/s" % fmt_rate(rate)),
            ("FPS", "%d" % round(self.clock.get_fps())),
        ]
        if self.detected_period:
            chips.append(("PERIOD", "%d" % self.detected_period))
        right = rect.right - 18
        for label, value in reversed(chips):
            w = max(74, 16 + f["small"].size(label)[0] +
                    8 + f["body_b"].size(value)[0])
            if right - w < rect.x + 260:  # keep room for the title
                break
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
        self.panel(rect, C.panel, C.border, alpha=238)
        f = self.fonts
        self.text(f["tiny"], "PATTERNS", C.faint,
                  (rect.x + 16, rect.y + 14))
        self.text(f["body_b"], "Classic collection", C.text,
                  (rect.x + 16, rect.y + 28))

        gear = self.gear_rect
        if gear is not None:
            hover = gear.collidepoint(self.hover_pos)
            if hover or self.settings_open:
                pygame.draw.rect(self.screen, C.hover, gear,
                                 border_radius=8)
            col = C.accent if self.settings_open else (
                C.text if hover else C.muted)
            cx, cy = gear.center
            angle = (time.perf_counter() - self.anim_t0) * 0.6 \
                if (self.settings_open and self.settings.get("animations")) \
                else 0.0
            pygame.draw.circle(self.screen, col, (cx, cy), 6, 1)
            pygame.draw.circle(self.screen, col, (cx, cy), 2)
            for k in range(8):
                a = angle + k * math.pi / 4.0
                x1 = cx + math.cos(a) * 7
                y1 = cy + math.sin(a) * 7
                x2 = cx + math.cos(a) * 10
                y2 = cy + math.sin(a) * 10
                pygame.draw.line(self.screen, col, (x1, y1), (x2, y2), 2)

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
        self.panel(rect, C.canvas, C.border, alpha=224)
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
        src = pygame.image.frombuffer(memoryview(buf)[:need], (w, h), "P")
        src.set_palette([C.canvas, C.cell])
        if zoom < 1.15:
            surf = src.convert()
            scaled = pygame.transform.smoothscale(
                surf, (max(1, round(w * zoom)), max(1, round(h * zoom))))
        else:
            surf = src
            scaled = pygame.transform.scale(
                surf, (max(1, round(w * zoom)), max(1, round(h * zoom))))

        off_x = (self.cam_x - x0) * zoom
        off_y = (self.cam_y - y0) * zoom
        pos = (round(rect.x - off_x), round(rect.y - off_y))
        old_clip = self.screen.get_clip()
        self.screen.set_clip(rect.inflate(-2, -2))
        self.screen.blit(scaled, pos)

        if self.settings.get("cell_glow") and zoom >= 1.0:
            self.draw_cell_glow(src, scaled, pos, rect)

        if zoom >= 5.0 and self.settings.get("show_grid", True):
            self.draw_grid(rect, x0, y0, w, h)
        if not self.settings_open:
            self.draw_brush_preview(rect)
        self.screen.set_clip(old_clip)

    def draw_brush_preview(self, rect):
        """Outline the brush footprint under the cursor."""
        cell = self.cell_at(self.hover_pos)
        if cell is None or not self.cur:
            return
        size = self.brush_size()
        x0 = cell[0] - (size - 1) // 2
        y0 = cell[1] - (size - 1) // 2
        sx = rect.x + (x0 - self.cam_x) * self.zoom
        sy = rect.y + (y0 - self.cam_y) * self.zoom
        side = max(2.0, size * self.zoom)
        box = pygame.Rect(round(sx), round(sy), round(side), round(side))
        if not rect.colliderect(box):
            return
        pygame.draw.rect(self.screen, C.accent, box, width=1,
                         border_radius=2)

    def draw_cell_glow(self, surf, scaled, pos, rect):
        """Soft halo around living cells, composited additively."""
        mask = surf.copy()
        mask.set_palette([(0, 0, 0), (255, 255, 255)])
        mask = mask.convert()
        small = pygame.transform.smoothscale(
            mask, (max(1, mask.get_width() // 6),
                   max(1, mask.get_height() // 6)))
        glow = pygame.transform.smoothscale(small, scaled.get_size())
        tint = tuple(int(c * 0.5) for c in C.cell)
        glow.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
        self.screen.blit(glow, pos, special_flags=pygame.BLEND_RGB_ADD)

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
        self.panel(rect, C.panel, C.border, alpha=240)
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
        amt = self._hover_amt.get(btn.action, 0.0)
        if btn.primary:
            pulse = 0.0
            if self.running and not self.done and self.settings.get(
                    "animations"):
                pulse = 0.5 + 0.5 * math.sin(
                    (time.perf_counter() - self.anim_t0) * 3.2)
                ring = ui_themes.mix(C.panel, C.accent, 0.20 + 0.15 * pulse)
                pygame.draw.rect(self.screen, ring,
                                 btn.rect.inflate(8, 8), width=1,
                                 border_radius=13)
            fill = ui_themes.mix(C.accent, (255, 255, 255), 0.16 * amt)
            border = ui_themes.mix(C.accent, (255, 255, 255), 0.25 * amt)
        elif btn.action == "record" and btn.active:
            fill = ui_themes.mix(C.red, (255, 255, 255), 0.12 * amt)
            border = C.red
        elif btn.active:
            fill = ui_themes.mix(C.accent_dim, C.hover, 0.35 * amt)
            border = C.accent
        else:
            fill = ui_themes.mix(C.panel2, C.hover, amt)
            border = ui_themes.mix(C.border, C.border_hi, amt)
        pygame.draw.rect(self.screen, fill, btn.rect, border_radius=9)
        pygame.draw.rect(self.screen, border, btn.rect, width=1,
                         border_radius=9)

        ink = C.accent_ink if btn.primary or (
            btn.action == "record" and btn.active) else (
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

    # -- settings dialog ------------------------------------------------

    def draw_settings(self):
        modal = self.settings_modal
        content = self.settings_content
        if modal is None or content is None:
            return
        w, h = self.screen.get_size()
        dim = pygame.Surface((w, h), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 150))
        self.screen.blit(dim, (0, 0))
        shadow = pygame.Surface((modal.w + 24, modal.h + 24),
                                pygame.SRCALPHA)
        pygame.draw.rect(shadow, (0, 0, 0, 90), shadow.get_rect(),
                         border_radius=24)
        self.screen.blit(shadow, (modal.x - 12, modal.y - 12))
        self.panel(modal, C.panel, C.border, radius=18)
        f = self.fonts
        self.text(f["title"], "Settings", C.text, (modal.x + 24, modal.y + 14))
        self.text(f["small"], "Changes are saved automatically", C.muted,
                  (modal.x + 25, modal.y + 44))

        close = self.settings_close_rect
        if close.collidepoint(self.hover_pos):
            pygame.draw.rect(self.screen, C.hover, close, border_radius=8)
        pygame.draw.line(self.screen, C.muted, (close.x + 9, close.y + 9),
                         (close.right - 9, close.bottom - 9), 2)
        pygame.draw.line(self.screen, C.muted, (close.right - 9, close.y + 9),
                         (close.x + 9, close.bottom - 9), 2)

        for rect, name in self.settings_tabs:
            active = name == self.settings_tab
            hover = rect.collidepoint(self.hover_pos)
            if active:
                pygame.draw.rect(self.screen, C.panel2, rect,
                                 border_radius=9)
                pygame.draw.rect(self.screen, C.accent, rect, width=1,
                                 border_radius=9)
            elif hover:
                pygame.draw.rect(self.screen, C.hover, rect,
                                 border_radius=9)
            self.text(f["body_b"] if active else f["body"], name,
                      C.accent if active else C.muted, rect.center, "center")

        old_clip = self.screen.get_clip()
        self.screen.set_clip(content)
        if self.settings_tab == "Appearance":
            self.draw_settings_appearance()
        elif self.settings_tab == "Simulation":
            self.draw_settings_simulation()
        elif self.settings_tab == "Editing":
            self.draw_settings_editing()
        elif self.settings_tab == "History":
            self.draw_settings_history()
        else:
            self.draw_settings_about()
        self.screen.set_clip(old_clip)

        if self.settings_scroll_max > 0:
            track = pygame.Rect(content.right + 7, content.y, 3, content.h)
            pygame.draw.rect(self.screen, C.panel2, track, border_radius=2)
            frac = content.h / (content.h + self.settings_scroll_max)
            hh = max(24, int(track.h * frac))
            pos = self.settings_scroll / self.settings_scroll_max
            handle = pygame.Rect(track.x,
                                 track.y + int(pos * (track.h - hh)),
                                 3, hh)
            pygame.draw.rect(self.screen, C.border_hi, handle,
                             border_radius=2)

        pygame.draw.line(self.screen, C.border, (modal.x + 22,
                                                 modal.bottom - 46),
                         (modal.right - 22, modal.bottom - 46))
        self.draw_modal_button(self.settings_reset_rect, "RESET DEFAULTS",
                               False)
        self.draw_modal_button(self.settings_done_rect, "DONE", True)

    def draw_modal_button(self, rect, label, primary):
        hover = rect.collidepoint(self.hover_pos)
        if primary:
            fill = ui_themes.mix(C.accent, (255, 255, 255), 0.16 if hover
                                 else 0.0)
            border = C.accent
            ink = C.accent_ink
        else:
            fill = C.hover if hover else C.panel2
            border = C.border_hi if hover else C.border
            ink = C.text
        pygame.draw.rect(self.screen, fill, rect, border_radius=8)
        pygame.draw.rect(self.screen, border, rect, width=1,
                         border_radius=8)
        self.text(self.fonts["small"], label, ink, rect.center, "center")

    def draw_switch(self, x, y, on):
        track = pygame.Rect(x, y, 38, 20)
        fill = C.accent if on else C.panel2
        pygame.draw.rect(self.screen, fill, track, border_radius=10)
        pygame.draw.rect(self.screen, C.accent if on else C.border, track,
                         width=1, border_radius=10)
        cx = track.right - 10 if on else track.x + 10
        knob = C.accent_ink if on else C.muted
        pygame.draw.circle(self.screen, knob, (cx, track.centery), 7)
        pygame.draw.circle(self.screen, C.accent_ink if on else C.panel,
                           (cx, track.centery), 3)

    def draw_settings_appearance(self):
        content = self.settings_content
        f = self.fonts
        for hit in self.settings_hits:
            if hit["kind"] != "theme":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            theme = ui_themes.get(hit["value"])
            active = hit["value"] == self.theme_name
            hover = rect.collidepoint(self.hover_pos)
            if active:
                fill = ui_themes.mix(C.panel2, C.accent_dim, 0.7)
            elif hover:
                fill = C.hover
            else:
                fill = C.panel2
            pygame.draw.rect(self.screen, fill, rect, border_radius=9)
            pygame.draw.rect(self.screen, C.accent if active else C.border,
                             rect, width=2 if active else 1,
                             border_radius=9)
            sw = ui_themes.swatch(theme, (rect.w - 12, 30))
            self.screen.blit(sw, (rect.x + 6, rect.y + 5))
            label = theme["label"]
            img = f["small"].render(label, True,
                                    C.accent if active else C.text)
            clip = pygame.Rect(rect.x + 6, rect.y + 38,
                               rect.w - 12, 14)
            old = self.screen.get_clip()
            self.screen.set_clip(clip)
            self.screen.blit(img, (clip.x, clip.y))
            self.screen.set_clip(old)

        labels = {"animations": ("Animated background",
                                 "Slow moving glows and UI easing"),
                  "show_grid": ("Grid lines",
                                "Show cell and chunk boundaries"),
                  "cell_glow": ("Cell glow",
                                "Soft halo around living cells")}
        for hit in self.settings_hits:
            if hit["kind"] != "toggle":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            key = hit["value"]
            title, subtitle = labels[key]
            if rect.collidepoint(self.hover_pos):
                pygame.draw.rect(self.screen, C.panel2, rect,
                                 border_radius=8)
            self.text(f["body"], title, C.text,
                      (rect.x + 6, rect.y + 6))
            self.text(f["small"], subtitle, C.faint,
                      (rect.x + 6, rect.y + 20))
            self.draw_switch(rect.right - 46, rect.y + 6,
                             bool(self.settings.get(key)))

    def draw_settings_simulation(self):
        content = self.settings_content
        f = self.fonts
        self.text(f["tiny"], "RULE PRESETS", C.faint,
                  (content.x, content.y + 8 - self.settings_scroll))
        for hit in self.settings_hits:
            if hit["kind"] != "rule_preset":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            spec = rule_presets.BY_NAME[hit["value"]]
            active = spec == self.rule_spec
            hover = rect.collidepoint(self.hover_pos)
            if active:
                fill = C.accent_dim
                border = C.accent
            else:
                fill = C.hover if hover else C.panel2
                border = C.border
            pygame.draw.rect(self.screen, fill, rect, border_radius=8)
            pygame.draw.rect(self.screen, border, rect, width=1,
                             border_radius=8)
            self.text(f["small"], hit["value"],
                      C.accent if active else C.text,
                      (rect.x + 9, rect.centery), "midleft")
            img = f["tiny"].render(spec, True,
                                   C.accent if active else C.faint)
            self.screen.blit(img, (rect.right - 8 - img.get_width(),
                                   rect.centery - img.get_height() // 2))

        for hit in self.settings_hits:
            if hit["kind"] != "rule_custom":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            active = self.rule_edit_active
            pygame.draw.rect(self.screen, C.panel2, rect, border_radius=8)
            pygame.draw.rect(self.screen,
                             C.accent if active else C.border, rect,
                             width=2 if active else 1, border_radius=8)
            self.text(f["tiny"], "CUSTOM B/S - TYPE A RULE THEN ENTER",
                      C.faint, (rect.x + 9, rect.y - 4))
            shown = self.rule_edit if active else self.rule_spec
            color = C.accent if active else C.text
            if active and not shown:
                shown = self.rule_spec
                color = C.faint
            img = f["body_b"].render(shown, True, color)
            self.screen.blit(img, (rect.x + 10, rect.centery - img.get_height() // 2))
            if active and int(time.perf_counter() * 2) % 2 == 0:
                caret = rect.x + 12 + (0 if not self.rule_edit
                                       else img.get_width())
                pygame.draw.line(self.screen, C.accent,
                                 (caret, rect.centery - 8),
                                 (caret, rect.centery + 8), 2)
            self.text(f["tiny"], "ENTER", C.faint,
                      (rect.right - 10, rect.centery), "midright")

        labels = {
            "cycle_detect": ("Detect cycles and auto-pause",
                             "Hash the grid to find oscillator periods"),
            "timeline": ("Timeline snapshots",
                         "Rewind with the snapshot bar"),
            "auto_pause_extinct": ("Pause when population extinct",
                                   "Stop the run when nothing is left"),
            "apply_rle_rule": ("Apply rule stored in RLE files",
                               "Use the rule embedded in imported patterns"),
        }
        for hit in self.settings_hits:
            if hit["kind"] != "sim_row":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            key = hit["value"]
            title, subtitle = labels[key]
            if rect.collidepoint(self.hover_pos):
                pygame.draw.rect(self.screen, C.panel2, rect,
                                 border_radius=8)
            self.text(f["body"], title, C.text, (rect.x + 6, rect.y + 4))
            self.text(f["small"], subtitle, C.faint,
                      (rect.x + 6, rect.y + 20))
            self.draw_switch(rect.right - 46, rect.y + 8,
                             bool(self.settings.get(key)))

        first = True
        for hit in self.settings_hits:
            if hit["kind"] != "record_opt":
                continue
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            if first:
                self.text(f["tiny"], "GIF RECORDING (G OR REC BUTTON)",
                          C.faint, (rect.x, rect.y - 18))
                first = False
            key = hit["value"]
            if rect.collidepoint(self.hover_pos):
                pygame.draw.rect(self.screen, C.panel2, rect,
                                 border_radius=8)
            if key == "record_fps":
                title = "Frame rate"
                value = "%d fps" % int(self.settings.get(key, 20))
            else:
                title = "Duration"
                value = "%d s" % int(self.settings.get(key, 20))
            self.text(f["body"], title, C.text, (rect.x + 6, rect.y + 4))
            self.text(f["small"], "Click to cycle the value", C.faint,
                      (rect.x + 6, rect.y + 20))
            self.text(f["body_b"], value, C.accent,
                      (rect.right - 12, rect.centery), "midright")

    def draw_settings_editing(self):
        content = self.settings_content
        f = self.fonts
        scroll = self.settings_scroll
        self.text(f["tiny"], "BRUSH SIZE", C.faint,
                  (content.x, content.y + 10 - scroll))
        for hit in self.settings_hits:
            if hit["kind"] == "brush":
                rect = hit["rect"]
                active = (int(hit["value"]) ==
                          int(self.settings.get("brush", 1)))
                hover = rect.collidepoint(self.hover_pos)
                if active:
                    fill = C.accent_dim
                    border = C.accent
                else:
                    fill = C.hover if hover else C.panel2
                    border = C.border
                pygame.draw.rect(self.screen, fill, rect, border_radius=8)
                pygame.draw.rect(self.screen, border, rect, width=1,
                                 border_radius=8)
                self.text(f["body_b"], "%d" % int(hit["value"]),
                          C.accent if active else C.text, rect.center,
                          "center")
            elif hit["kind"] == "edit_action":
                rect = hit["rect"]
                hover = rect.collidepoint(self.hover_pos)
                pygame.draw.rect(self.screen,
                                 C.hover if hover else C.panel2, rect,
                                 border_radius=8)
                pygame.draw.rect(self.screen, C.border, rect, width=1,
                                 border_radius=8)
                label = {"undo": "Undo", "redo": "Redo",
                         "clear": "Clear"}[hit["value"]]
                self.text(f["body_b"], label, C.text, rect.center, "center")
        y = content.y + 140 - scroll
        lines = [
            "Left drag paints, right drag erases.",
            "Middle drag or Shift+drag pans the view.",
            "Ctrl+Z / Ctrl+Y undo and redo. Ctrl+S saves the pattern.",
            "Clear (C) empties the grid; Ctrl+Z restores it.",
            "B3/S23 kills isolated cells: brush-1 strokes often die",
            "within 1-3 generations. Use brush 2+ for stable shapes.",
        ]
        for line in lines:
            self.text(f["small"], line, C.muted, (content.x, y))
            y += 22

    def draw_settings_history(self):
        content = self.settings_content
        f = self.fonts
        scroll = self.settings_scroll
        buttons = {}
        for hit in self.settings_hits:
            if hit["kind"] == "history_action":
                rect = hit["rect"]
                buttons[hit["value"]] = rect
                hover = rect.collidepoint(self.hover_pos)
                pygame.draw.rect(self.screen,
                                 C.hover if hover else C.panel2, rect,
                                 border_radius=8)
                pygame.draw.rect(self.screen, C.border, rect, width=1,
                                 border_radius=8)
                label = ("SNAPSHOT NOW" if hit["value"] == "capture"
                         else "CLEAR")
                self.text(f["small"], label, C.text, rect.center, "center")
        if "capture" in buttons:
            if not self.settings.get("cycle_detect", True):
                status = "Cycle detection off"
            elif self.detected_period:
                status = "Period %d detected" % self.detected_period
            else:
                status = "Watching for cycles"
            self.text(f["small"], status, C.muted,
                      (buttons["clear"].right + 16,
                       buttons["capture"].centery), "midleft")

        rows = [h for h in self.settings_hits if h["kind"] == "snapshot"]
        if not rows:
            self.text(f["small"],
                      "No snapshots yet - they are captured every %d"
                      " generations." % TIMELINE_INTERVAL,
                      C.faint, (content.x, content.y + 58 - scroll))
        for hit in rows:
            rect = hit["rect"]
            if not content.colliderect(rect):
                continue
            snap = self.timeline[int(hit["value"])]
            current = snap["generation"] == self.generation
            hover = rect.collidepoint(self.hover_pos)
            fill = C.accent_dim if current else (
                C.hover if hover else C.panel2)
            border = C.accent if current else C.border
            pygame.draw.rect(self.screen, fill, rect, border_radius=8)
            pygame.draw.rect(self.screen, border, rect, width=1,
                             border_radius=8)
            self.text(f["body_b"], "GEN %s" % fmt_int(snap["generation"]),
                      C.accent if current else C.text,
                      (rect.x + 12, rect.y + 7))
            hashed = ("hash %08x" % (snap["hash"] & 0xFFFFFFFF)
                      if snap["hash"] else "hash not sampled")
            self.text(f["small"], "%s cells  ·  %s"
                      % (fmt_int(snap["pop"]), hashed), C.faint,
                      (rect.x + 12, rect.y + 23))
            delta = self.generation - snap["generation"]
            tag = "CURRENT" if current else (
                "%s gens back" % fmt_int(delta) if delta > 0
                else "%s gens ahead" % fmt_int(-delta))
            self.text(f["small"], tag, C.muted,
                      (rect.right - 12, rect.centery), "midright")

    def draw_settings_about(self):
        content = self.settings_content
        f = self.fonts
        lines = [
            ("GAME OF LIFE", C.text, f["title"], 6),
            ("Sparse 16x16 chunks - infinite grid - B3/S23 engine", C.muted,
             f["body"], 44),
            ("", C.muted, f["body"], 0),
            ("F1 or the gear button    open these settings", C.text,
             f["small"], 0),
            ("Space                    pause / resume", C.text,
             f["small"], 0),
            ("S                        single step", C.text, f["small"], 0),
            ("R                        reset pattern", C.text, f["small"], 0),
            ("M                        MAX throughput", C.text,
             f["small"], 0),
            ("+ / -                    change speed", C.text,
             f["small"], 0),
            ("Wheel                    zoom at the cursor", C.text,
             f["small"], 0),
            ("Left / right drag       paint / erase cells", C.text,
             f["small"], 0),
            ("Middle or Shift+drag    pan the view", C.text,
             f["small"], 0),
            ("Ctrl+Z / Ctrl+Y         undo / redo", C.text,
             f["small"], 0),
            ("Ctrl+S                  save the pattern", C.text,
             f["small"], 0),
            ("C                        clear the grid", C.text,
             f["small"], 0),
            ("T / [ / ]                snapshot / rewind / forward", C.text,
             f["small"], 0),
            ("G                        record an animated GIF", C.text,
             f["small"], 0),
            ("F                        fit the pattern", C.text,
             f["small"], 0),
            ("Esc                      close settings / quit", C.text,
             f["small"], 0),
            ("", C.muted, f["small"], 0),
            ("%d colour themes - animations - painting - undo history" %
             len(ui_themes.THEMES), C.accent, f["small"], 0),
        ]
        y = content.y + 6
        for text, color, font, gap in lines:
            if gap:
                y += gap
            if text:
                self.text(font, text, color, (content.x, y))
                y += font.get_height() + 5

    def draw_toast(self):
        now = time.perf_counter()
        if not self.toast_text or now > self.toast_until:
            return
        age = now - self.toast_start
        remain = self.toast_until - now
        alpha = int(255 * min(1.0, age / 0.16, remain / 0.35))
        if alpha <= 0:
            return
        f = self.fonts["body_b"]
        img = f.render(self.toast_text, True, C.text)
        img.set_alpha(alpha)
        rect = img.get_rect()
        box = pygame.Rect(0, 0, rect.w + 30, 38)
        canvas = self.rects["canvas"]
        box.center = (canvas.centerx, canvas.bottom - 28)
        panel = pygame.Surface(box.size, pygame.SRCALPHA)
        panel.fill((*C.panel2, min(230, alpha)))
        pygame.draw.rect(panel, (*C.border_hi, min(220, alpha)),
                         panel.get_rect(), width=1, border_radius=19)
        self.screen.blit(panel, box.topleft)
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
            self.stop_recording(silent=True)
            self.save_settings()
            if self.rule_mod:
                self.lib.rule_module_close(self.rule_mod)
            self.free_history()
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
    ap.add_argument("--theme", choices=[t["name"] for t in ui_themes.THEMES],
                    help="colour theme for this session")
    ap.add_argument("--settings", dest="settings_file",
                    help="settings file (default: life_settings.json)")
    ap.add_argument("--no-settings", dest="settings", action="store_false",
                    help="do not load or save settings")
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--screenshot", help="save one frame to this PNG and exit")
    ap.add_argument("--frames", type=int, default=0,
                    help="quit after N frames (testing helper)")
    ap.add_argument("--list-patterns", action="store_true",
                    help="print the pattern catalogue and exit")
    ap.add_argument("--list-themes", action="store_true",
                    help="print the colour themes and exit")
    args = ap.parse_args()

    if args.list_themes:
        for theme in ui_themes.THEMES:
            print("%-20s %s" % (theme["name"], theme["label"]))
        return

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
