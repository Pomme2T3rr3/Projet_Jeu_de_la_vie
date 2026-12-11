"""Headless tests for the timeline, cycle detection and auto-pause.

Covers: state hashing/cloning through the GUI, automatic snapshots,
rewinding (including truncation of later snapshots), period detection for
oscillators and still lifes, the History settings tab, keyboard shortcuts
and the extinct-population pause setting.

Run from the repository root with::

    python -m unittest discover -s tests/python -v
"""

import argparse
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_GUI_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "gui"))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import pygame  # noqa: E402
import life_gui  # noqa: E402


def make_args():
    return argparse.Namespace(
        pattern=None, config=None, config_opt=None, speed=None,
        max_speed=False, theme=None, settings=False, settings_file=None,
        width=900, height=640, screenshot=None, frames=0,
        list_patterns=False, list_themes=False, file_from_config=None)


class TimelineGuiTests(unittest.TestCase):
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
        app.free_history()
        app.clear_cycle()
        cur, nxt = app.new_stores()
        app.lib.chunk_store_free(app.cur)
        app.lib.chunk_store_free(app.nxt)
        app.cur, app.nxt = cur, nxt
        app.generation = 0
        app.running = False
        app.done = False
        app.target_speed = 0.0
        app.settings["cycle_detect"] = True
        app.settings["timeline"] = True
        app.settings["auto_pause_extinct"] = True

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

    def put(self, cells, alive=1):
        for x, y in cells:
            self.app.lib.chunk_store_set(self.app.cur, x, y, alive)

    def alive(self, x, y):
        return self.app.lib.chunk_store_get(self.app.cur, x, y)

    def population(self):
        return self.app.lib.chunk_store_population(self.app.cur)

    def test_blinker_period_two_auto_pauses(self):
        app = self.app
        self.put([(0, 0), (1, 0), (2, 0)])
        app.check_cycle()  # seed generation 0
        app.running = True
        app.advance(1)
        self.assertTrue(app.running)
        self.assertEqual(app.detected_period, 0)
        app.advance(1)  # back to the horizontal blinker
        self.assertFalse(app.running)
        self.assertEqual(app.detected_period, 2)
        self.assertIn("period 2", app.toast_text)

    def test_still_life_period_one(self):
        app = self.app
        self.put([(0, 0), (1, 0), (0, 1), (1, 1)])
        app.check_cycle()
        app.running = True
        app.advance(1)
        self.assertFalse(app.running)
        self.assertEqual(app.detected_period, 1)

    def test_cycle_detection_can_be_disabled(self):
        app = self.app
        app.settings["cycle_detect"] = False
        self.put([(0, 0), (1, 0), (2, 0)])
        app.running = True
        app.advance(1)
        app.advance(1)
        app.advance(1)
        self.assertTrue(app.running)
        self.assertEqual(app.detected_period, 0)
        self.assertEqual(app.cycle_seen, {})

    def test_snapshot_restore_is_independent_and_reversible(self):
        app = self.app
        self.put([(0, 0)])
        self.assertTrue(app.snapshot_state(force=True))
        app.generation = 50
        self.put([(0, 0)], alive=0)
        self.put([(5, 5)])
        self.assertTrue(app.snapshot_state(force=True))
        self.assertEqual(len(app.timeline), 2)

        self.assertTrue(app.restore_snapshot(0))
        self.assertEqual(app.generation, 0)
        self.assertEqual(self.population(), 1)
        self.assertEqual(self.alive(0, 0), 1)
        self.assertEqual(self.alive(5, 5), 0)
        self.assertEqual(len(app.timeline), 2)  # future kept for ] jumps
        self.assertFalse(app.running)

        app.step_snapshot(1)
        self.assertEqual(app.generation, 50)
        self.assertEqual(self.alive(5, 5), 1)
        self.assertEqual(self.alive(0, 0), 0)

        # Snapshot stores are clones: editing the live grid must not leak
        # back into the recorded state.
        app.restore_snapshot(0)
        self.put([(9, 9)])
        self.assertTrue(app.restore_snapshot(0))
        self.assertEqual(self.alive(9, 9), 0)
        self.assertEqual(self.population(), 1)

    def test_snapshots_capture_every_interval(self):
        app = self.app
        self.put([(0, 0), (1, 0), (2, 0)])
        app.settings["cycle_detect"] = False
        app.advance(life_gui.TIMELINE_INTERVAL)
        self.assertEqual(app.generation, life_gui.TIMELINE_INTERVAL)
        self.assertEqual(len(app.timeline), 1)
        self.assertEqual(app.timeline[0]["generation"],
                         life_gui.TIMELINE_INTERVAL)
        app.advance(life_gui.TIMELINE_INTERVAL)
        self.assertEqual(len(app.timeline), 2)

        # Rewinding then re-running the same span replaces the branch.
        app.restore_snapshot(0)
        app.advance(life_gui.TIMELINE_INTERVAL)
        self.assertEqual(len(app.timeline), 2)
        gens = [snap["generation"] for snap in app.timeline]
        self.assertEqual(gens, [life_gui.TIMELINE_INTERVAL,
                                2 * life_gui.TIMELINE_INTERVAL])

    def test_manual_snapshot_key(self):
        app = self.app
        self.put([(3, 3)])
        pygame.event.post(pygame.event.Event(
            pygame.KEYDOWN, {"key": pygame.K_t, "mod": 0, "unicode": "t"}))
        app.handle_events()
        self.assertEqual(len(app.timeline), 1)
        self.assertEqual(app.timeline[0]["generation"], 0)
        self.assertEqual(app.timeline[0]["pop"], 1)

    def test_history_tab_renders_and_click_restores(self):
        app = self.app
        self.put([(0, 0)])
        self.assertTrue(app.snapshot_state(force=True))
        app.generation = 50
        self.put([(4, 4)])
        self.assertTrue(app.snapshot_state(force=True))
        app.open_settings("History")
        app.layout()
        kinds = {hit["kind"] for hit in app.settings_hits}
        self.assertIn("history_action", kinds)
        self.assertIn("snapshot", kinds)
        app.draw()  # Headless render must not raise.

        target = next(hit for hit in app.settings_hits
                      if hit["kind"] == "snapshot" and hit["value"] == 0)
        app.on_settings_click(target["rect"].center)
        self.assertEqual(app.generation, 0)
        self.assertEqual(self.alive(0, 0), 1)
        self.assertEqual(self.alive(4, 4), 0)

    def test_extinct_pause_setting(self):
        app = self.app
        app.generation = 1
        app.running = True
        app.settings["auto_pause_extinct"] = False
        app.last_time = time.perf_counter() - 0.1
        app.update()
        self.assertTrue(app.running)
        self.assertTrue(app.extinct_reported)

        app.generation += 1
        app.extinct_reported = False
        app.settings["auto_pause_extinct"] = True
        app.last_time = time.perf_counter() - 0.1
        app.update()
        self.assertFalse(app.running)

    def test_header_period_chip_renders(self):
        app = self.app
        self.put([(0, 0), (1, 0), (2, 0)])
        app.check_cycle()
        app.advance(2)
        self.assertEqual(app.detected_period, 2)
        app.draw()  # PERIOD chip path must not raise.


if __name__ == "__main__":
    unittest.main()
