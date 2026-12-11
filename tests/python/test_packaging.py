"""Tests for the PyInstaller path logic (frozen vs development layout)."""

import os
import sys
import tempfile
import unittest
from unittest import mock

_GUI_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "gui"))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import life_gui  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


class PackagingPathTests(unittest.TestCase):
    def test_app_root_in_development(self):
        expected = os.path.dirname(_GUI_DIR)
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(life_gui.app_root(), expected)

    def test_app_root_frozen_uses_executable_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "GameOfLife", "GameOfLife.exe")
            os.makedirs(os.path.dirname(exe), exist_ok=True)
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "executable", exe):
                self.assertEqual(life_gui.app_root(),
                                 os.path.dirname(exe))

    def test_catalog_falls_back_to_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = os.path.join(tmp, "app")
            bundle = os.path.join(app_dir, "_internal")
            pattern = os.path.join(bundle, "patterns", "blinker.sparse")
            os.makedirs(app_dir, exist_ok=True)
            write(pattern, "C 3\n0 0\n1 0\n2 0\n")
            write(os.path.join(bundle, "patterns", "catalog.txt"),
                  "# test\nTest|Blinker|blinker.sparse\n")
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", bundle, create=True):
                entries = life_gui.read_catalog(app_dir)
            self.assertEqual(len(entries), 1)
            entry = entries[0]
            self.assertEqual((entry.category, entry.name), ("Test", "Blinker"))
            self.assertEqual(entry.cells, 3)
            self.assertTrue(os.path.samefile(entry.path, pattern))

    def test_app_catalog_overrides_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = os.path.join(tmp, "app")
            patterns = os.path.join(app_dir, "patterns")
            write(os.path.join(patterns, "boat.sparse"),
                  "C 5\n0 0\n1 0\n0 1\n1 1\n2 1\n")
            write(os.path.join(patterns, "catalog.txt"),
                  "Local|Boat|boat.sparse\n")
            bundle = os.path.join(app_dir, "_internal")
            write(os.path.join(bundle, "patterns", "catalog.txt"),
                  "Bundled|Ship|ship.sparse\n")
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", bundle, create=True):
                entries = life_gui.read_catalog(app_dir)
            self.assertEqual([e.name for e in entries], ["Boat"])


if __name__ == "__main__":
    unittest.main()
