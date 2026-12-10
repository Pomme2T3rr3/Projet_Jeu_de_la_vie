#!/usr/bin/env python3
"""pygame front-end for the Game of Life C engine (ctypes bridge).

Usage:
    python gui/life_gui.py -c sim.conf
    python gui/life_gui.py sim.conf [--width W] [--height H] [--zoom Z]

Run from the project root so that relative paths in the config
(file=, rule=, save=) resolve exactly like they do for the CLI.

Controls:
    Space     pause / resume
    S         single step (while paused)
    + / -     increase / decrease the target fps
    arrows    pan
    drag      pan with the left mouse button
    wheel     zoom around the mouse cursor
    Esc       quit
"""

import argparse
import ctypes
import math
import os
import sys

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
    lib.chunk_store_dump_rect.restype = None
    lib.chunk_store_dump_rect.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte)]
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

    return lib


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

BG = (8, 11, 20)          # dead cell / palette index 0
FG = (90, 255, 170)       # alive cell / palette index 1
TEXT = (220, 225, 235)
HUD_BG = (0, 0, 0, 170)


def main():
    ap = argparse.ArgumentParser(
        description="Game of Life - pygame front-end over the C engine")
    ap.add_argument("-c", "--config", dest="config_opt",
                    help="simulation config file (key=value)")
    ap.add_argument("config", nargs="?", help="simulation config file")
    ap.add_argument("--width", type=int, default=1100)
    ap.add_argument("--height", type=int, default=760)
    ap.add_argument("--zoom", type=int, default=4, help="pixels per cell")
    args = ap.parse_args()

    config_path = args.config_opt or args.config
    if not config_path:
        ap.error("a config file is required (-c FILE)")

    lib = load_engine()

    # Parse the config with the C parser (single source of truth).
    cfg = SimConfig()
    if lib.sim_config_parse_file(config_path.encode(),
                                 ctypes.byref(cfg)) != 0:
        sys.exit("error: invalid config file")
    pattern_path = cfg.file.decode() if cfg.file else None
    rule_path = cfg.rule  # bytes or None (None => built-in Life)
    fps = max(1, cfg.fps)
    step = max(1, cfg.step)
    end = cfg.end if cfg.has_end else None
    save_path = cfg.save.decode() if (cfg.has_save and cfg.save) else None
    save_dense = (cfg.savetype == 1)
    lib.sim_config_free(ctypes.byref(cfg))

    if pattern_path is None:
        sys.exit("error: config has no 'file' entry")

    # Engine state: two stores, ping-ponged after every step.
    cur = lib.chunk_store_new()
    nxt = lib.chunk_store_new()
    if not cur or not nxt:
        sys.exit("error: out of memory")
    if lib.pattern_load(pattern_path.encode(), cur) != 0:
        lib.chunk_store_free(cur)
        lib.chunk_store_free(nxt)
        sys.exit("error: cannot load pattern '%s'" % pattern_path)

    rule_mod = lib.rule_module_open(rule_path)
    if not rule_mod:
        lib.chunk_store_free(cur)
        lib.chunk_store_free(nxt)
        sys.exit("error: cannot load rule")
    rule_fn = lib.rule_module_get(rule_mod)  # opaque pointer for chunk_store_step

    pygame.init()
    pygame.display.set_caption("Game of Life - sparse chunks")
    screen = pygame.display.set_mode((args.width, args.height),
                                     pygame.RESIZABLE)
    font = pygame.font.SysFont(None, 20)
    clock = pygame.time.Clock()

    zoom = max(1, args.zoom)
    cam_x = -args.width / zoom / 2.0   # world cell coords of the top-left corner
    cam_y = -args.height / zoom / 2.0
    running = True
    done = False
    generation = 0
    status = ""
    dragging = False
    drag_pos = (0, 0)

    def advance(n):
        """Step the simulation n generations (bounded by 'end')."""
        nonlocal cur, nxt, generation, done, status, running
        for _ in range(n):
            if end is not None and generation >= end:
                break
            lib.chunk_store_step(cur, nxt, rule_fn)
            cur, nxt = nxt, cur
            generation += 1
        if end is not None and generation >= end and not done:
            done = True
            running = False
            if save_path:
                save = (lib.pattern_save_dense if save_dense
                        else lib.pattern_save_sparse)
                rc = save(save_path.encode(), cur)
                status = ("saved to %s" % save_path if rc == 0
                          else "SAVE FAILED: %s" % save_path)

    try:
        while True:
            dt_zoom = 0
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return
                    if event.key == pygame.K_SPACE:
                        running = not running
                    elif event.key == pygame.K_s:
                        running = False
                        advance(1)
                    elif event.key in (pygame.K_EQUALS, pygame.K_PLUS,
                                       pygame.K_KP_PLUS):
                        fps = min(240, fps + 5)
                    elif event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                        fps = max(1, fps - 5)
                    elif event.key == pygame.K_LEFT:
                        cam_x -= 8
                    elif event.key == pygame.K_RIGHT:
                        cam_x += 8
                    elif event.key == pygame.K_UP:
                        cam_y -= 8
                    elif event.key == pygame.K_DOWN:
                        cam_y += 8
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button == 1:
                        dragging = True
                        drag_pos = event.pos
                    elif event.button == 4:      # wheel up (older pygame)
                        dt_zoom += 1
                    elif event.button == 5:      # wheel down
                        dt_zoom -= 1
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                    dragging = False
                elif event.type == pygame.MOUSEMOTION and dragging:
                    dx = event.pos[0] - drag_pos[0]
                    dy = event.pos[1] - drag_pos[1]
                    drag_pos = event.pos
                    cam_x -= dx / zoom
                    cam_y -= dy / zoom
                elif event.type == pygame.MOUSEWHEEL:
                    dt_zoom += event.y

            if dt_zoom != 0:
                mx, my = pygame.mouse.get_pos()
                wx = cam_x + mx / zoom
                wy = cam_y + my / zoom
                zoom = max(1, min(64, zoom + dt_zoom))
                cam_x = wx - mx / zoom
                cam_y = wy - my / zoom

            if running and not done:
                advance(step)

            # Render the visible cell rectangle.
            sw, sh = screen.get_size()
            w = sw // zoom + 1
            h = sh // zoom + 1
            x0 = math.floor(cam_x)
            y0 = math.floor(cam_y)
            buf = (ctypes.c_ubyte * (w * h))()
            lib.chunk_store_dump_rect(cur, x0, y0, w, h, buf)
            surf = pygame.image.frombuffer(bytes(buf), (w, h), "P")
            surf.set_palette([BG, FG])
            scaled = pygame.transform.scale(surf, (w * zoom, h * zoom))
            screen.fill(BG)
            screen.blit(scaled, (0, 0))

            # HUD.
            pop = lib.chunk_store_population(cur)
            state = "done" if done else ("running" if running else "paused")
            lines = [
                "gen %d   pop %d   %s   fps %d   zoom %dx"
                % (generation, pop, state, fps, zoom),
                "Space pause   S step   +/- speed   drag pan   "
                "wheel zoom   Esc quit",
            ]
            if status:
                lines.append(status)
            hud = pygame.Surface((sw, 24 * len(lines) + 8), pygame.SRCALPHA)
            hud.fill(HUD_BG)
            for i, text in enumerate(lines):
                hud.blit(font.render(text, True, TEXT), (10, 6 + i * 24))
            screen.blit(hud, (0, 0))
            pygame.display.flip()

            clock.tick(fps if running and not done else 30)
    finally:
        lib.rule_module_close(rule_mod)
        lib.chunk_store_free(cur)
        lib.chunk_store_free(nxt)
        pygame.quit()


if __name__ == "__main__":
    main()
