"""Headless tests for gui/rle_format.py.

Run from the repository root with::

    python -m unittest discover -s tests/python -v

or ``mingw32-make py_test``.
"""

import os
import sys
import tempfile
import unittest

_GUI_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "gui"))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import rle_format  # noqa: E402  (path set up above)


class ParseTests(unittest.TestCase):
    def test_glider(self):
        text = (
            "#N Glider\n"
            "#C The smallest spaceship.\n"
            "x = 3, y = 3, rule = B3/S23\n"
            "bob$2bo$3o!\n"
        )
        pat = rle_format.parse_rle(text)
        self.assertEqual((pat.width, pat.height), (3, 3))
        self.assertEqual(pat.rule, "B3/S23")
        self.assertEqual(pat.cells,
                         [(1, 0), (2, 1), (0, 2), (1, 2), (2, 2)])
        self.assertEqual(pat.comments,
                         ["N Glider", "C The smallest spaceship."])

    def test_run_counts_and_multiline_body(self):
        text = (
            "x = 10, y = 5, rule = 23/3\n"
            "10o$5b5o$\n"
            "2$3o2b!\n"
        )
        pat = rle_format.parse_rle(text)
        self.assertEqual(pat.rule, "23/3")
        expected = [(x, 0) for x in range(10)]
        expected += [(x, 1) for x in range(5, 10)]
        expected += [(0, 4), (1, 4), (2, 4)]
        self.assertEqual(pat.cells, expected)

    def test_missing_header_is_derived(self):
        pat = rle_format.parse_rle("bob$2bo$3o!")
        self.assertEqual((pat.width, pat.height), (3, 3))
        self.assertIsNone(pat.rule)
        self.assertEqual(len(pat.cells), 5)

    def test_missing_terminator_is_tolerated(self):
        pat = rle_format.parse_rle("x = 3, y = 1\n3o")
        self.assertEqual(pat.cells, [(0, 0), (1, 0), (2, 0)])
        self.assertEqual((pat.width, pat.height), (3, 1))

    def test_comments_without_header(self):
        pat = rle_format.parse_rle("#C hello\no!")
        self.assertEqual(pat.comments, ["C hello"])
        self.assertEqual(pat.cells, [(0, 0)])

    def test_blank_lines_inside_body(self):
        pat = rle_format.parse_rle("x = 4, y = 2\n\n2o$\n\n2o!\n\n")
        self.assertEqual(pat.cells, [(0, 0), (1, 0), (0, 1), (1, 1)])

    def test_invalid_inputs_raise(self):
        bad = [
            "x = 3 y = 3\n3o!",        # malformed header
            "x = 3, y = 3\nab!",       # unknown symbol
            "x = 3, y = 3\n0o!",       # zero-length run
            "x = 3, y = 3\n3",         # dangling count
            "x = 3, y = 3\n3o!",       # fine; kept as a sanity baseline
        ]
        for text in bad[:-1]:
            with self.assertRaises(ValueError, msg=text):
                rle_format.parse_rle(text)
        self.assertEqual(len(rle_format.parse_rle(bad[-1]).cells), 3)

    def test_non_string_input_raises(self):
        with self.assertRaises(ValueError):
            rle_format.parse_rle(123)

    def test_alive_run_cap(self):
        big = rle_format.MAX_CELLS + 1
        with self.assertRaises(ValueError):
            rle_format.parse_rle("x = 1, y = 1\n%do!" % big)


class RuleTests(unittest.TestCase):
    def test_normalize(self):
        n = rle_format.normalize_rule
        self.assertEqual(n("B3/S23"), "B3/S23")
        self.assertEqual(n("b36/s23"), "B36/S23")
        self.assertEqual(n("23/3"), "B3/S23")
        self.assertEqual(n("Life"), "B3/S23")
        self.assertEqual(n("  3/23  "), "B23/S3")
        self.assertEqual(n("HighLife"), "HighLife")
        self.assertIsNone(n(None))
        self.assertIsNone(n("  "))


class SerializeTests(unittest.TestCase):
    def test_empty_pattern(self):
        text = rle_format.serialize_rle([])
        self.assertEqual(text, "x = 0, y = 0\n!\n")
        pat = rle_format.parse_rle(text)
        self.assertEqual((pat.width, pat.height), (0, 0))
        self.assertEqual(pat.cells, [])

    def test_header_rule_and_comments(self):
        text = rle_format.serialize_rle(
            [(0, 0)], rule="23/3", comments=["Round trip", "#N Named"])
        self.assertIn("x = 1, y = 1, rule = B3/S23", text)
        self.assertIn("#C Round trip", text)
        self.assertIn("#N Named", text)

    def test_negative_coordinates_are_shifted(self):
        cells = [(-2, -3), (-1, -3), (-2, -2)]
        text = rle_format.serialize_rle(cells)
        pat = rle_format.parse_rle(text)
        self.assertEqual((pat.width, pat.height), (2, 2))
        self.assertEqual(sorted(pat.cells), [(0, 0), (0, 1), (1, 0)])

    def test_explicit_size_and_out_of_bounds(self):
        text = rle_format.serialize_rle([(0, 0)], width=4, height=3)
        self.assertIn("x = 4, y = 3", text)
        pat = rle_format.parse_rle(text)
        self.assertEqual((pat.width, pat.height), (4, 3))
        self.assertEqual(pat.cells, [(0, 0)])
        # The bounding box of these cells is 5 wide, one more than allowed.
        with self.assertRaises(ValueError):
            rle_format.serialize_rle([(0, 0), (4, 0)], width=4, height=3)

    def test_wrapping_keeps_lines_short(self):
        # Alternating cells produce an "obobob..." body much wider than 70.
        cells = [(x * 2, 0) for x in range(200)]
        text = rle_format.serialize_rle(cells)
        body = text.splitlines()[1:]  # skip the header line
        self.assertTrue(all(len(line) <= 70 for line in body),
                        [len(line) for line in body])
        self.assertTrue(body[-1].endswith("!"))
        pat = rle_format.parse_rle(text)
        self.assertEqual(sorted(pat.cells), sorted(cells))

    def test_roundtrip_random_pattern(self):
        cells = set()
        seed = 12345
        for _ in range(500):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            x = seed % 120 - 60
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            y = seed % 90 - 45
            cells.add((x, y))
        min_x = min(x for x, _ in cells)
        min_y = min(y for _, y in cells)
        text = rle_format.serialize_rle(cells, rule="B3/S23")
        pat = rle_format.parse_rle(text)
        self.assertEqual(pat.rule, "B3/S23")
        expected = sorted((x - min_x, y - min_y) for x, y in cells)
        self.assertEqual(sorted(pat.cells), expected)
        self.assertEqual(pat.width,
                         max(x for x, _ in expected) + 1)
        self.assertEqual(pat.height,
                         max(y for _, y in expected) + 1)


class FileTests(unittest.TestCase):
    def test_save_and_load(self):
        cells = [(0, 0), (1, 0), (0, 1)]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pattern.rle")
            rle_format.save_rle(path, cells, rule="B3/S23")
            pat = rle_format.load_rle(path)
            self.assertEqual(sorted(pat.cells), sorted(cells))
            self.assertEqual(pat.rule, "B3/S23")

    def test_load_missing_file_raises(self):
        with self.assertRaises(OSError):
            rle_format.load_rle("does-not-exist-anywhere.rle")


if __name__ == "__main__":
    unittest.main()
