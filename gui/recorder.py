"""Screenshot recorder writing animated GIFs of the GUI.

Frames are downscaled (default: at most 640 px wide), quantized through a
pygame 8-bit palette and streamed to a `GifWriter`, so memory use stays flat
regardless of the recording length.

The recorder is time-based: `add_frame` ignores calls that arrive before the
next scheduled frame, and `active` turns false once the configured duration
is reached (the file is then finalized automatically).
"""

import time

import pygame

import gif_writer

DEFAULT_FPS = 20
DEFAULT_SECONDS = 20.0
MAX_WIDTH = 640


class Recorder:
    def __init__(self, path, size, fps=DEFAULT_FPS, seconds=DEFAULT_SECONDS,
                 max_width=MAX_WIDTH):
        width, height = size
        width = max(2, int(width))
        height = max(2, int(height))
        scale = min(1.0, float(max_width) / width)
        self.width = max(2, int(width * scale))
        self.height = max(2, int(height * scale))
        self.fps = max(1.0, min(60.0, float(fps)))
        self.seconds = max(0.1, float(seconds))
        self.delay_ms = 1000.0 / self.fps
        self.path = path
        self.frames = 0
        self.started = time.perf_counter()
        self.next_at = self.started
        self.closed = False

        palette = gif_writer.palette_332()
        # SDL converts the 24/32-bit screenshot to these palette indices.
        self._indices = pygame.Surface((self.width, self.height), depth=8)
        self._indices.set_palette(palette)
        self.writer = gif_writer.GifWriter(
            path, self.width, self.height, delay_ms=self.delay_ms)

    @property
    def active(self):
        return not self.closed

    def elapsed(self, now=None):
        if now is None:
            now = time.perf_counter()
        return max(0.0, now - self.started)

    def remaining(self, now=None):
        return max(0.0, self.seconds - self.elapsed(now))

    def add_frame(self, surface, now=None):
        """Capture a surface if due; return True when a frame was written."""
        if self.closed:
            return False
        if now is None:
            now = time.perf_counter()
        if now < self.next_at:
            return False
        try:
            scaled = pygame.transform.smoothscale(
                surface, (self.width, self.height))
            self._indices.blit(scaled, (0, 0))
            indices = pygame.image.tostring(self._indices, "P")
            self.writer.add_frame(indices)
        except (pygame.error, OSError, ValueError):
            self.close()
            raise
        self.frames += 1
        self.next_at = now + 1.0 / self.fps
        if self.elapsed(now) >= self.seconds:
            self.close()
        return True

    def close(self):
        if not self.closed:
            self.closed = True
            self.writer.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
