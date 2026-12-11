"""Headless (SDL dummy) tests for the RLE integration in life_gui.

Covers: bulk import through the C API, rule headers, the
``apply_rle_rule`` setting, export from ``finish()``, drag & drop and the
catalogue fallback scan.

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

GLIDER_RLE = "x = 3, y = 3, rule = B3/S23\nbob$2bo$3o!\n"
GLIDER_CELLS = [(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)]


def make_args():
    return argparse.Namespace(
        pattern=None, config=None, config_opt=None, speed=None,
        max_speed=False, theme=None, settings=False, settings_file=None,
        width=900, height=640, screenshot=None, frames=0,
        list_patterns=False, list_themes=False, file_from_config=None)


class RleGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib, cls.root = life_gui.load_engine()
        pygame.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = {"file": None, "rule": None, "end": None, "save": None,
               "save_dense": False, "speed": 60.0}
        self.app = life_gui.App(self.lib, self.root, make_args(), cfg)

    def tearDown(self):
        app = self.app
        app.free_history()
        if app.cur:
            app.lib.chunk_store_free(app.cur)
            app.cur = None
        if app.nxt:
            app.lib.chunk_store_free(app.nxt)
            app.nxt = None
        self.tmp.cleanup()
        pygame.event.pump()

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return path

    def test_load_rle_bulk(self):
        path = self.write("glider.rle", GLIDER_RLE)
        self.assertTrue(self.app.load_rle_pattern(path, "Glider",
                                                  running=False))
        self.assertEqual(
            self.app.lib.chunk_store_population(self.app.cur), 5)
        self.assertEqual(self.app.pattern_name, "Glider")
        self.assertFalse(self.app.running)
        # Rule header was applied through the C validator.
        self.assertEqual(self.app.rule_spec, "B3/S23")

    def test_rle_rule_setting(self):
        # "23/36" is the old S/B notation of HighLife (B36/S23).
        high = self.write("high.rle",
                          "x = 3, y = 3, rule = 23/36\nbob$2bo$3o!\n")
        self.app.settings["apply_rle_rule"] = True
        self.assertTrue(self.app.load_rle_pattern(high, "HighLife",
                                                  running=False))
        self.assertEqual(self.app.rule_spec, "B36/S23")

        # With the setting off, the current rule must be kept.
        life = self.write("life.rle",
                          "x = 3, y = 3, rule = B3/S23\nbob$2bo$3o!\n")
        self.app.settings["apply_rle_rule"] = False
        self.assertTrue(self.app.load_rle_pattern(life, "Life",
                                                  running=False))
        self.assertEqual(self.app.rule_spec, "B36/S23")
        self.app.settings["apply_rle_rule"] = True

    def test_invalid_rle_keeps_current_pattern(self):
        old_name = self.app.pattern_name
        old_pop = self.app.lib.chunk_store_population(self.app.cur)
        path = self.write("bad.rle", "x = 3, y = 3\nzzz!")
        self.assertFalse(self.app.load_rle_pattern(path, "Bad",
                                                   running=False))
        self.assertIn("Cannot load bad.rle", self.app.toast_text)
        self.assertEqual(self.app.pattern_name, old_name)
        self.assertEqual(
            self.app.lib.chunk_store_population(self.app.cur), old_pop)

    def test_export_rle_from_finish(self):
        path = self.write("glider.rle", GLIDER_RLE)
        self.assertTrue(self.app.load_rle_pattern(path, "Glider",
                                                  running=False))
        out = os.path.join(self.tmp.name, "exported.rle")
        self.app.save_path = out
        self.app.finish()
        self.assertTrue(self.app.done)
        self.assertTrue(os.path.exists(out))
        pat = rle_format.load_rle(out)
        self.assertEqual(sorted(pat.cells), sorted(GLIDER_CELLS))
        self.assertEqual(pat.rule, "B3/S23")
        self.assertTrue(any("Exported by" in c for c in pat.comments))

    def test_drop_pattern(self):
        path = self.write("glider.rle", GLIDER_RLE)
        self.app.drop_pattern(path)
        self.assertEqual(self.app.pattern_name, "glider")
        self.assertTrue(self.app.running)
        other = self.write("notes.txt", "not a pattern")
        self.app.drop_pattern(other)
        self.assertIn("Unsupported file", self.app.toast_text)

    def test_catalog_fallback_accepts_rle(self):
        patterns = os.path.join(self.tmp.name, "patterns", "Ships")
        os.makedirs(patterns)
        with open(os.path.join(patterns, "glider.rle"), "w",
                  encoding="utf-8", newline="\n") as fh:
            fh.write(GLIDER_RLE)
        entries = life_gui.read_catalog(self.tmp.name)
        self.assertIn(("Glider", 5), [(e.name, e.cells) for e in entries])


if __name__ == "__main__":
    unittest.main()
