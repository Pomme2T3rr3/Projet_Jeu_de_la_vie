"""Headless tests for the GIF recorder (Recorder + GUI integration).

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
import recorder  # noqa: E402


def make_args():
    return argparse.Namespace(
        pattern=None, config=None, config_opt=None, speed=None,
        max_speed=False, theme=None, settings=False, settings_file=None,
        width=900, height=640, screenshot=None, frames=0,
        list_patterns=False, list_themes=False, file_from_config=None)


class RecorderUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_recorder_writes_scaled_gif(self):
        path = os.path.join(self.tmp.name, "unit.gif")
        surface = pygame.Surface((320, 200))
        surface.fill((15, 25, 45))
        pygame.draw.rect(surface, (90, 220, 140), (40, 40, 100, 60))
        rec = recorder.Recorder(path, (320, 200), fps=10, seconds=0.5,
                                max_width=160)
        self.assertEqual((rec.width, rec.height), (160, 100))
        start = rec.started
        self.assertTrue(rec.add_frame(surface, start))
        self.assertFalse(rec.add_frame(surface, start + 0.02))
        self.assertTrue(rec.add_frame(surface, start + 0.11))
        self.assertEqual(rec.frames, 2)
        self.assertTrue(rec.active)
        rec.close()
        self.assertFalse(rec.active)
        self.assertGreater(os.path.getsize(path), 100)
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertEqual(data[:6], b"GIF89a")
        self.assertEqual(data[-1:], b";")
        image = pygame.image.load(path)
        self.assertEqual(image.get_size(), (160, 100))

    def test_auto_stop_after_duration(self):
        path = os.path.join(self.tmp.name, "short.gif")
        surface = pygame.Surface((64, 64))
        rec = recorder.Recorder(path, (64, 64), fps=10, seconds=0.1)
        self.assertTrue(rec.add_frame(surface, rec.started))
        self.assertTrue(rec.active)
        self.assertTrue(rec.add_frame(surface, rec.started + 1.0))
        self.assertFalse(rec.active)  # closed by add_frame
        rec.close()  # idempotent
        self.assertEqual(rec.frames, 2)
        self.assertGreater(os.path.getsize(path), 50)

    def test_elapsed_and_remaining(self):
        rec = recorder.Recorder(os.path.join(self.tmp.name, "t.gif"),
                                (32, 32), fps=20, seconds=2.0)
        self.assertAlmostEqual(rec.elapsed(rec.started + 0.5), 0.5)
        self.assertAlmostEqual(rec.remaining(rec.started + 0.5), 1.5)
        rec.close()


class RecorderGuiTests(unittest.TestCase):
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
        self.app.root = self.tmp.name
        self.app.running = False
        self.app.settings["record_fps"] = 10
        self.app.settings["record_seconds"] = 10

    def tearDown(self):
        app = self.app
        app.stop_recording(silent=True)
        app.free_history()
        if app.cur:
            app.lib.chunk_store_free(app.cur)
            app.cur = None
        if app.nxt:
            app.lib.chunk_store_free(app.nxt)
            app.nxt = None
        pygame.event.clear()
        self.tmp.cleanup()

    def recordings(self):
        folder = os.path.join(self.tmp.name, "recordings")
        if not os.path.isdir(folder):
            return []
        return sorted(os.path.join(folder, name)
                      for name in os.listdir(folder)
                      if name.endswith(".gif"))

    def test_G_key_starts_and_saves_recording(self):
        app = self.app
        self.assertFalse(app.recording())
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, {"key": pygame.K_g, "mod": 0, "unicode": "g"}))
        app.handle_events()
        self.assertTrue(app.recording())
        rec = app.recorder
        # Force one frame and push past the configured duration.
        rec.add_frame(app.screen, rec.started)
        rec.add_frame(app.screen, rec.started + 11.0)
        self.assertFalse(rec.active)
        app.stop_recording()
        self.assertIsNone(app.recorder)
        files = self.recordings()
        self.assertEqual(len(files), 1)
        self.assertEqual(os.path.basename(files[0]).startswith("life_"), True)
        with open(files[0], "rb") as fh:
            data = fh.read()
        self.assertEqual(data[:6], b"GIF89a")
        self.assertEqual(data[-1:], b";")

    def test_record_button_and_draw_capture(self):
        app = self.app
        app.layout()
        buttons = [b for b in app.buttons if b.action == "record"]
        self.assertEqual(len(buttons), 1)
        app.do_action("record")
        self.assertTrue(app.recording())
        rec = app.recorder
        rec.next_at = 0.0  # make the next draw due immediately
        app.draw()
        self.assertGreaterEqual(rec.frames, 1)
        app.layout()
        buttons = [b for b in app.buttons if b.action == "record"]
        self.assertTrue(buttons[0].active)
        app.do_action("record")
        self.assertFalse(app.recording())
        self.assertEqual(len(self.recordings()), 1)

    def test_recording_failure_is_reported(self):
        app = self.app
        blocker = os.path.join(self.tmp.name, "blocked")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("not a directory")
        app.root = blocker
        self.assertFalse(app.start_recording())
        self.assertIsNone(app.recorder)
        self.assertIn("Recording failed", app.toast_text)


if __name__ == "__main__":
    unittest.main()
