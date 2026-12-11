"""Headless (SDL dummy) tests for mouse editing in life_gui.

Covers: screen-to-cell mapping, painting/erasing with the brush, line
interpolation, undo/redo, event bindings (mouse + keyboard) and saving
the edited pattern (sparse and RLE).

Run from the repository root with::

    python -m unittest discover -s tests/python -v
"""

import argparse
import os
import sys
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_GUI_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "gui"))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import pygame  # noqa: E402
import life_gui  # noqa: E402
import rle_format  # noqa: E402


def make_args():
    return argparse.Namespace(
        pattern=None, config=None, config_opt=None, speed=None,
        max_speed=False, theme=None, settings=False, settings_file=None,
        width=900, height=640, screenshot=None, frames=0,
        list_patterns=False, list_themes=False, file_from_config=None)


class EditGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib, cls.root = life_gui.load_engine()
        pygame.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        pygame.event.clear()
        cfg = {"file": None, "rule": None, "end": None, "save": None,
               "save_dense": False, "speed": 60.0}
        self.app = life_gui.App(self.lib, self.root, make_args(), cfg)
        app = self.app
        app.zoom = 8.0
        app.cam_x = 0.0
        app.cam_y = 0.0
        app.running = False
        app.done = False
        app.generation = 0
        # Start every test from an empty store.
        app.free_history()
        app.clear_cycle()
        cur, nxt = app.new_stores()
        app.lib.chunk_store_free(app.cur)
        app.lib.chunk_store_free(app.nxt)
        app.cur, app.nxt = cur, nxt
        app.undo_stack.clear()
        app.redo_stack.clear()

    def tearDown(self):
        app = self.app
        app.free_history()
        if app.cur:
            app.lib.chunk_store_free(app.cur)
            app.cur = None
        if app.nxt:
            app.lib.chunk_store_free(app.nxt)
            app.nxt = None
        pygame.event.clear()
        self.tmp.cleanup()

    def screen_pos(self, x, y):
        """Screen position at the centre of world cell (x, y)."""
        rect = self.app.rects["canvas"]
        return (rect.x + int((x + 0.5 - self.app.cam_x) * self.app.zoom),
                rect.y + int((y + 0.5 - self.app.cam_y) * self.app.zoom))

    def alive(self, x, y):
        return self.app.lib.chunk_store_get(self.app.cur, x, y)

    def population(self):
        return self.app.lib.chunk_store_population(self.app.cur)

    def test_cell_at(self):
        rect = self.app.rects["canvas"]
        self.assertEqual(self.app.cell_at(self.screen_pos(5, 5)), (5, 5))
        self.assertEqual(self.app.cell_at((rect.x + 1, rect.y + 1)),
                         (0, 0))
        self.assertIsNone(self.app.cell_at((rect.right + 10, rect.y + 5)))

    def test_paint_erase_undo_redo(self):
        app = self.app
        pos = self.screen_pos(4, 4)
        app.running = True
        app.begin_edit(pos, 1)
        app.end_edit()
        self.assertEqual(self.alive(4, 4), 1)
        self.assertEqual(self.population(), 1)
        self.assertFalse(app.running)  # editing auto-pauses

        app.begin_edit(pos, 0)
        app.end_edit()
        self.assertEqual(self.alive(4, 4), 0)
        self.assertEqual(self.population(), 0)

        app.undo_edit()  # undo the erase
        self.assertEqual(self.alive(4, 4), 1)
        app.undo_edit()  # undo the paint
        self.assertEqual(self.alive(4, 4), 0)
        app.redo_edit()
        self.assertEqual(self.alive(4, 4), 1)

    def test_brush_size(self):
        app = self.app
        app.settings["brush"] = 2
        app.begin_edit(self.screen_pos(5, 5), 1)
        app.end_edit()
        # size 2: footprint (5,5)..(6,6)
        self.assertEqual(self.population(), 4)
        for x, y in ((5, 5), (6, 5), (5, 6), (6, 6)):
            self.assertEqual(self.alive(x, y), 1)

    def test_paint_line_has_no_gaps(self):
        app = self.app
        app.begin_edit(self.screen_pos(0, 0), 1)
        app.paint_line((0, 0), (20, 10), 1)
        app.end_edit()
        self.assertEqual(self.population(), 21)
        for x, y in ((0, 0), (4, 2), (10, 5), (16, 8), (20, 10)):
            self.assertEqual(self.alive(x, y), 1)

    def test_mouse_event_bindings(self):
        app = self.app
        down = pygame.event.Event
        pos = self.screen_pos(3, 3)
        pygame.event.post(down(pygame.MOUSEBUTTONDOWN,
                               {"pos": pos, "button": 1}))
        pygame.event.post(down(pygame.MOUSEMOTION,
                               {"pos": self.screen_pos(6, 3),
                                "buttons": (1, 0, 0)}))
        pygame.event.post(down(pygame.MOUSEBUTTONUP,
                               {"pos": self.screen_pos(6, 3),
                                "button": 1}))
        app.handle_events()
        for x in range(3, 7):
            self.assertEqual(self.alive(x, 3), 1, "gap at x=%d" % x)
        self.assertEqual(len(app.undo_stack), 1)
        self.assertFalse(app.running)

        # Right drag erases the same row.
        pygame.event.post(down(pygame.MOUSEBUTTONDOWN,
                               {"pos": self.screen_pos(3, 3),
                                "button": 3}))
        pygame.event.post(down(pygame.MOUSEMOTION,
                               {"pos": self.screen_pos(6, 3),
                                "buttons": (0, 0, 1)}))
        pygame.event.post(down(pygame.MOUSEBUTTONUP,
                               {"pos": self.screen_pos(6, 3),
                                "button": 3}))
        app.handle_events()
        self.assertEqual(self.population(), 0)

        # Middle drag pans without painting.
        rect = app.rects["canvas"]
        cam = (app.cam_x, app.cam_y)
        start = (rect.centerx, rect.centery)
        pygame.event.post(down(pygame.MOUSEBUTTONDOWN,
                               {"pos": start, "button": 2}))
        pygame.event.post(down(pygame.MOUSEMOTION,
                               {"pos": (start[0] + 40, start[1] + 24),
                                "buttons": (0, 1, 0)}))
        pygame.event.post(down(pygame.MOUSEBUTTONUP,
                               {"pos": (start[0] + 40, start[1] + 24),
                                "button": 2}))
        app.handle_events()
        self.assertAlmostEqual(app.cam_x, cam[0] - 40 / app.zoom, places=5)
        self.assertAlmostEqual(app.cam_y, cam[1] - 24 / app.zoom, places=5)
        self.assertEqual(self.population(), 0)

    def test_ctrl_shortcuts(self):
        app = self.app
        app.begin_edit(self.screen_pos(7, 7), 1)
        app.end_edit()
        out = os.path.join(self.tmp.name, "edited.rle")
        app.save_path = out

        def key(code, mod):
            pygame.event.post(pygame.event.Event(
                pygame.KEYDOWN,
                {"key": code, "mod": mod, "unicode": ""}))
            app.handle_events()

        key(pygame.K_s, pygame.KMOD_CTRL)
        self.assertTrue(os.path.exists(out))
        self.assertEqual(len(rle_format.load_rle(out).cells), 1)

        key(pygame.K_z, pygame.KMOD_CTRL)
        self.assertEqual(self.alive(7, 7), 0)
        key(pygame.K_y, pygame.KMOD_CTRL)
        self.assertEqual(self.alive(7, 7), 1)

    def test_clear_grid_undo_redo(self):
        app = self.app
        app.begin_edit(self.screen_pos(2, 2), 1)
        app.end_edit()
        app.begin_edit(self.screen_pos(4, 4), 1)
        app.end_edit()
        self.assertEqual(self.population(), 2)

        app.generation = 42
        app.clear_grid()
        self.assertEqual(self.population(), 0)
        self.assertEqual(app.generation, 0)
        self.assertEqual(len(app.undo_stack), 3)  # two strokes + the clear

        app.undo_edit()
        self.assertEqual(self.population(), 2)
        app.redo_edit()
        self.assertEqual(self.population(), 0)

    def test_clear_key_and_max_speed_off_on_paint(self):
        app = self.app
        app.max_mode = True
        app.max_batch = 500_000
        app.begin_edit(self.screen_pos(1, 1), 1)
        app.end_edit()
        self.assertFalse(app.max_mode)
        self.assertEqual(app.max_batch, 100)

        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, {"key": pygame.K_c, "mod": 0, "unicode": "c"}))
        app.handle_events()
        self.assertEqual(self.population(), 0)
        self.assertFalse(app.running)

    def test_editing_tab_renders_and_undo_button(self):
        app = self.app
        app.begin_edit(self.screen_pos(8, 8), 1)
        app.end_edit()
        self.assertEqual(self.alive(8, 8), 1)

        app.open_settings("Editing")
        app.layout()
        app.draw()  # exercises the new tab without a real window
        undo_hit = next(h for h in app.settings_hits
                        if h["kind"] == "edit_action" and
                        h["value"] == "undo")
        pygame.event.post(pygame.event.Event(
            pygame.MOUSEBUTTONDOWN,
            {"pos": undo_hit["rect"].center, "button": 1}))
        app.handle_events()
        self.assertEqual(self.alive(8, 8), 0)
        self.assertEqual(app.settings_tab, "Editing")

    def test_save_sparse_and_rle(self):
        app = self.app
        app.begin_edit(self.screen_pos(1, 1), 1)
        app.end_edit()
        sparse = os.path.join(self.tmp.name, "pattern.sparse")
        self.assertTrue(app.save_current(sparse))
        with open(sparse, "r", encoding="ascii") as fh:
            self.assertTrue(fh.readline().startswith("C "))

        rle = os.path.join(self.tmp.name, "pattern.rle")
        self.assertTrue(app.save_current(rle))
        pat = rle_format.load_rle(rle)
        self.assertEqual(sorted(pat.cells), [(0, 0)])
        self.assertEqual(pat.rule, "B3/S23")


if __name__ == "__main__":
    unittest.main()
