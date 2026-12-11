"""Unit tests for the dependency-free GIF encoder.

The tests parse the produced file at the block level and decode the LZW
stream back to palette indices, so the writer is verified without Pillow.
"""

import os
import struct
import sys
import tempfile
import unittest

_GUI_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "gui"))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import gif_writer  # noqa: E402


def parse_gif(data):
    assert data[:6] == b"GIF89a", data[:6]
    width, height = struct.unpack("<HH", data[6:10])
    packed = data[10]
    pos = 13
    if packed & 0x80:
        pos += 3 * (2 ** ((packed & 0x07) + 1))
    loop = None
    frames = []
    while True:
        marker = data[pos]
        if marker == 0x3B:
            assert pos == len(data) - 1
            break
        if marker == 0x21:
            label = data[pos + 1]
            pos += 2
            if label == 0xF9:
                size = data[pos]
                delay = struct.unpack("<H", data[pos + 2:pos + 4])[0]
                pos += 1 + size
                assert data[pos] == 0
                pos += 1
            else:
                if label == 0xFF:
                    size = data[pos]
                    ident = data[pos + 1:pos + 1 + size]
                    pos += 1 + size
                    if ident == b"NETSCAPE2.0":
                        sub = data[pos]
                        assert sub == 3 and data[pos + 1] == 1
                        loop = struct.unpack("<H", data[pos + 2:pos + 4])[0]
                        pos += 1 + sub
                    assert data[pos] == 0
                    pos += 1
                else:
                    pos += 1
                    while data[pos]:
                        pos += 1 + data[pos]
                    pos += 1
        elif marker == 0x2C:
            left, top, fw, fh = struct.unpack("<HHHH", data[pos + 1:pos + 9])
            flags = data[pos + 9]
            pos += 10
            if flags & 0x80:
                pos += 3 * (2 ** ((flags & 0x07) + 1))
            min_code = data[pos]
            pos += 1
            blocks = bytearray()
            while data[pos]:
                size = data[pos]
                pos += 1
                blocks += data[pos:pos + size]
                pos += size
            pos += 1
            frames.append({"left": left, "top": top, "width": fw,
                           "height": fh, "delay": delay,
                           "min_code": min_code, "data": bytes(blocks)})
        else:
            raise AssertionError("unknown GIF block 0x%02x" % marker)
    return width, height, loop, frames


def lzw_decode(data, min_code_size=8):
    clear = 1 << min_code_size
    end = clear + 1
    size = min_code_size + 1
    table = [bytes((i,)) for i in range(clear)] + [b"", b""]
    out = bytearray()
    bit = 0
    prev = None

    def read(nbits):
        nonlocal bit
        value = 0
        for shift in range(nbits):
            value |= ((data[bit >> 3] >> (bit & 7)) & 1) << shift
            bit += 1
        return value

    while True:
        code = read(size)
        if code == clear:
            table = [bytes((i,)) for i in range(clear)] + [b"", b""]
            size = min_code_size + 1
            prev = None
            continue
        if code == end:
            break
        if prev is None:
            entry = table[code]
        elif code < len(table):
            entry = table[code]
        elif code == len(table):
            entry = prev + prev[:1]
        else:
            raise AssertionError("invalid LZW code %d" % code)
        out += entry
        if prev is not None:
            table.append(prev + entry[:1])
            if len(table) == (1 << size) and size < 12:
                size += 1
        prev = entry
    return bytes(out)


def lcg_bytes(count, seed=12345):
    out = bytearray(count)
    value = seed
    for i in range(count):
        value = (value * 1103515245 + 12345) & 0x7FFFFFFF
        out[i] = (value >> 16) & 0xFF
    return bytes(out)


class GifWriterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name="test.gif"):
        return os.path.join(self.tmp.name, name)

    def test_palette_is_332(self):
        palette = gif_writer.palette_332()
        self.assertEqual(len(palette), 256)
        self.assertEqual(len(set(palette)), 256)
        self.assertEqual(palette[0], (0, 0, 0))
        self.assertEqual(palette[255], (255, 255, 255))
        self.assertEqual(palette[7 << 5], (255, 0, 0))
        self.assertEqual(palette[7 << 2], (0, 255, 0))
        self.assertEqual(palette[3], (0, 0, 255))

    def test_structure_and_delays(self):
        width, height = 7, 5
        frames = [bytes([i % 256 for i in range(width * height)])
                  for _ in range(3)]
        path = self.path()
        gif_writer.write_gif(path, frames, width, height, delay_ms=50,
                             loop=0)
        with open(path, "rb") as fh:
            data = fh.read()
        w, h, loop, parsed = parse_gif(data)
        self.assertEqual((w, h), (width, height))
        self.assertEqual(loop, 0)
        self.assertEqual(len(parsed), 3)
        for frame in parsed:
            self.assertEqual(frame["width"], width)
            self.assertEqual(frame["height"], height)
            self.assertEqual(frame["delay"], 5)  # 50 ms in 1/100 s
            self.assertEqual(frame["min_code"], 8)

    def test_lzw_roundtrip_short_and_long(self):
        for width, height, seed in ((13, 7, 1), (220, 140, 77)):
            indices = lcg_bytes(width * height, seed)
            path = self.path("round_%d.gif" % width)
            gif_writer.write_gif(path, [indices], width, height)
            with open(path, "rb") as fh:
                data = fh.read()
            _w, _h, _loop, frames = parse_gif(data)
            self.assertEqual(len(frames), 1)
            decoded = lzw_decode(frames[0]["data"],
                                 frames[0]["min_code"])
            self.assertEqual(decoded, indices)

    def test_empty_and_invalid_arguments(self):
        path = self.path()
        gif_writer.write_gif(path, [], 2, 2)
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertEqual(parse_gif(data)[3], [])
        with self.assertRaises(ValueError):
            gif_writer.GifWriter(path, 0, 10)
        writer = gif_writer.GifWriter(self.path("bad.gif"), 3, 3)
        with self.assertRaises(ValueError):
            writer.add_frame(b"\x00")
        writer.close()
        writer.close()  # idempotent
        with self.assertRaises(ValueError):
            writer.add_frame(b"\x00" * 9)


if __name__ == "__main__":
    unittest.main()
