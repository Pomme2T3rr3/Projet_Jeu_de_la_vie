"""Minimal dependency-free GIF89a writer.

The GUI records itself into animated GIFs; Pillow/ImageIO are not required.
Frames are quantized to a fixed 3-3-2 RGB palette (8 levels of red, 8 of
green, 4 of blue = 256 colours) and compressed with the standard GIF LZW
variant. Frames are streamed to disk, so a long recording never keeps more
than one image in memory.

Usage::

    writer = GifWriter("out.gif", 320, 200, delay_ms=50)
    writer.add_frame(indices)   # one byte per pixel, 0..255
    writer.close()              # writes the GIF trailer

`palette_332()` is the RGB palette matching those indices; a pygame 8-bit
surface set to that palette can be used to quantize a screenshot quickly.
"""

import struct

PALETTE_SIZE = 256
GIF_TRAILER = b"\x3b"


def palette_332():
    """Return the 256 RGB triples used by 3-3-2 quantisation."""
    colors = []
    for index in range(PALETTE_SIZE):
        r = ((index >> 5) & 0x07) * 255 // 7
        g = ((index >> 2) & 0x07) * 255 // 7
        b = (index & 0x03) * 255 // 3
        colors.append((r, g, b))
    return colors


def write_gif(path, frames, width, height, delay_ms=50, loop=0):
    """Convenience helper writing an iterable of index buffers."""
    with GifWriter(path, width, height, delay_ms=delay_ms, loop=loop) as w:
        for indices in frames:
            w.add_frame(indices)


class GifWriter:
    """Streaming animated GIF writer with a fixed 3-3-2 global palette."""

    def __init__(self, path, width, height, delay_ms=50, loop=0):
        if width <= 0 or height <= 0:
            raise ValueError("invalid GIF dimensions")
        self.path = path
        self.width = int(width)
        self.height = int(height)
        self.delay_ms = max(10, int(delay_ms))
        self.frames = 0
        self.closed = False
        self._fh = open(path, "wb")
        try:
            self._write_header(loop)
        except Exception:
            self._fh.close()
            raise

    # -- low level ------------------------------------------------------

    def _write_header(self, loop):
        colors = palette_332()
        table = bytearray()
        for r, g, b in colors:
            table.extend((r, g, b))
        self._fh.write(b"GIF89a")
        self._fh.write(struct.pack("<HH", self.width, self.height))
        # Global colour table, 8-bit colour resolution, 256 entries.
        self._fh.write(bytes((0xF7, 0, 0)))
        self._fh.write(table)
        # NETSCAPE2.0 looping extension.
        self._fh.write(b"\x21\xff\x0bNETSCAPE2.0\x03\x01")
        self._fh.write(struct.pack("<H", int(loop) & 0xFFFF))
        self._fh.write(b"\x00")

    def add_frame(self, indices):
        """Append one frame; ``indices`` holds width*height palette bytes."""
        if self.closed:
            raise ValueError("GIF is closed")
        if len(indices) != self.width * self.height:
            raise ValueError("frame has the wrong size")
        delay = max(1, int(round(self.delay_ms / 10.0)))
        # Graphic control extension: no transparency, dispose unspecified.
        self._fh.write(b"\x21\xf9\x04\x00")
        self._fh.write(struct.pack("<H", delay))
        self._fh.write(b"\x00\x00")
        # Image descriptor, no local colour table, no interlace.
        self._fh.write(b"\x2c")
        self._fh.write(struct.pack("<HHHH", 0, 0, self.width, self.height))
        self._fh.write(b"\x00")
        self._fh.write(b"\x08")  # LZW minimum code size
        self._write_blocks(_lzw_compress(indices))
        self.frames += 1

    def _write_blocks(self, data):
        for start in range(0, len(data), 255):
            chunk = data[start:start + 255]
            self._fh.write(bytes((len(chunk),)))
            self._fh.write(chunk)
        self._fh.write(b"\x00")

    def close(self):
        if not self.closed:
            self._fh.write(GIF_TRAILER)
            self._fh.close()
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def _lzw_compress(indices, min_code_size=8):
    """Compress palette indices into GIF LZW bytes."""
    clear_code = 1 << min_code_size
    end_code = clear_code + 1
    code_size = min_code_size + 1
    next_code = end_code + 1
    table = {}
    out = bytearray()
    acc = 0
    nbits = 0

    def emit(code, size):
        nonlocal acc, nbits
        acc |= int(code) << nbits
        nbits += size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    emit(clear_code, code_size)
    if indices:
        prefix = indices[0]
        for byte in indices[1:]:
            key = (prefix << 8) | byte
            code = table.get(key)
            if code is not None:
                prefix = code
                continue
            emit(prefix, code_size)
            if next_code < 4096:
                table[key] = next_code
                next_code += 1
                # The decoder learns a code one emission later, so the
                # width increases only past the 2^width boundary.
                if next_code > (1 << code_size) and code_size < 12:
                    code_size += 1
            else:
                emit(clear_code, code_size)
                table.clear()
                code_size = min_code_size + 1
                next_code = end_code + 1
            prefix = byte
        emit(prefix, code_size)
    emit(end_code, code_size)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)
