"""Reader and writer for the RLE pattern format.

RLE (run-length encoded) is the de-facto exchange format of the Game of
Life community.  A file looks like::

    #N Glider
    #C The smallest spaceship.
    x = 3, y = 3, rule = B3/S23
    bob$2bo$3o!

* ``#`` lines are comments (``#N`` name, ``#C`` body, ``#O`` author, ...).
* The header gives the pattern size (in cells) and, optionally, a rule.
* The body is a stream of runs: an optional decimal count followed by
  ``b`` (dead cells), ``o`` (alive cells) or ``$`` (end of line).  A
  missing count means one.  ``!`` terminates the pattern.  Whitespace and
  line breaks inside the body are ignored.

The module is pure Python (no pygame, no ctypes) so it can be unit tested
headlessly.  ``parse_rle`` never allocates more than ``MAX_CELLS`` alive
cells and raises ``ValueError`` on malformed input instead of guessing.
"""

import os
import re
from dataclasses import dataclass, field

# Safety cap: a hostile or corrupt file must not exhaust memory.
MAX_CELLS = 10_000_000

# "x = 3, y = 3" with an optional ", rule = B3/S23" trailer.
_HEADER_RE = re.compile(
    r"^x\s*=\s*(\d+)\s*,\s*y\s*=\s*(\d+)"
    r"\s*(?:,\s*rule\s*=\s*([^,]*))?$",
    re.IGNORECASE,
)

# One body token: an optional count followed by b, o or $.
_TOKEN_RE = re.compile(r"\d*[bo$]")


@dataclass
class RLEPattern:
    """A parsed RLE pattern.

    ``cells`` holds ``(x, y)`` tuples with the pattern origin at (0, 0).
    ``rule`` is the raw header rule (``None`` when absent); use
    ``normalize_rule`` before handing it to the engine.
    """

    width: int
    height: int
    rule: str | None = None
    cells: list = field(default_factory=list)
    comments: list = field(default_factory=list)


def normalize_rule(spec):
    """Return ``spec`` in canonical ``B.../S...`` form when possible.

    RLE files historically use two rule notations: ``B3/S23`` (birth
    before survival) and ``23/3`` (survival before birth).  The engine
    only understands the former, so convert the latter.  ``Life`` is
    accepted as an alias of B3/S23.  Anything else is returned stripped,
    so the C parser can validate (and reject) it.
    """
    if spec is None:
        return None
    text = str(spec).strip()
    if not text:
        return None
    if text.lower() == "life":
        return "B3/S23"
    m = re.fullmatch(r"[bB]([0-8]*)\s*/\s*[sS]([0-8]*)", text)
    if m:
        return "B%s/S%s" % (m.group(1), m.group(2))
    m = re.fullmatch(r"([0-8]*)\s*/\s*([0-8]*)", text)
    if m:  # survival / birth (older notation)
        return "B%s/S%s" % (m.group(2), m.group(1))
    return text


def parse_rle(text):
    """Parse RLE text into an ``RLEPattern``.

    Raises ``ValueError`` for malformed headers, unknown body symbols,
    zero-length runs, dangling counts or patterns beyond ``MAX_CELLS``.
    A missing ``!`` at the end is tolerated: end-of-file terminates.
    """
    if not isinstance(text, str):
        raise ValueError("RLE text must be a string")

    comments = []
    header = None
    body_lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            comments.append(line.lstrip("#").strip())
            continue
        if header is None and line[0] in "xX":
            m = _HEADER_RE.match(line)
            if m is None:
                raise ValueError("malformed RLE header: %r" % line)
            header = (int(m.group(1)), int(m.group(2)),
                      (m.group(3) or "").strip() or None)
            continue
        body_lines.append(line)

    cells = []
    x = y = 0
    count = 0
    has_digits = False
    for ch in "".join(body_lines):
        if "0" <= ch <= "9":
            has_digits = True
            count = count * 10 + (ord(ch) - ord("0"))
            if count > 1_000_000_000:
                raise ValueError("run length too large")
            continue
        if ch in "bo$":
            if has_digits and count == 0:
                raise ValueError("zero-length run in RLE body")
            n = count if has_digits else 1
            has_digits = False
            count = 0
            if ch == "b":
                x += n
            elif ch == "o":
                if len(cells) + n > MAX_CELLS:
                    raise ValueError(
                        "RLE pattern exceeds %d cells" % MAX_CELLS)
                cells.extend((x + i, y) for i in range(n))
                x += n
            else:  # "$": advance to the next row
                y += n
                x = 0
            continue
        if ch == "!":
            break
        raise ValueError("invalid character %r in RLE body" % ch)
    if has_digits:
        raise ValueError("dangling run length at end of RLE body")

    if header is not None:
        width, height, rule = header
    else:  # no header: derive the size from the cells (lenient import)
        width = max((cx for cx, _ in cells), default=-1) + 1
        height = max((cy for _, cy in cells), default=-1) + 1
        rule = None
    return RLEPattern(width=width, height=height, rule=rule, cells=cells,
                      comments=comments)


def load_rle(path):
    """Read and parse an RLE file (UTF-8, BOM tolerated)."""
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        return parse_rle(fh.read())


def _row_tokens(row):
    """Encode one sorted row of alive x positions as RLE tokens.

    Consecutive alive cells are grouped into ``o`` runs; gaps between
    them become ``b`` runs.  Trailing dead cells are omitted.
    """
    tokens = []
    cursor = 0
    i = 0
    while i < len(row):
        start = row[i]
        end = start
        i += 1
        while i < len(row) and row[i] == end + 1:
            end = row[i]
            i += 1
        if start > cursor:
            tokens.append((start - cursor, "b"))
        tokens.append((end - start + 1, "o"))
        cursor = end + 1
    return tokens


def serialize_rle(cells, rule=None, comments=None, width=None, height=None,
                  line_width=70):
    """Serialize alive cells to RLE text.

    ``cells`` is an iterable of ``(x, y)`` tuples using any (possibly
    negative) coordinates; the pattern is translated so its bounding box
    starts at (0, 0).  ``width``/``height`` default to that bounding box
    and may be given explicitly (cells outside are an error).  ``rule``
    is normalised with ``normalize_rule``.  Comment strings that do not
    already start with ``#`` are emitted as ``#C`` lines.  Body lines
    wrap at ``line_width`` characters (70 by default).
    """
    points = {(int(x), int(y)) for x, y in cells}
    if width is None or height is None:
        if points:
            min_x = min(x for x, _ in points)
            min_y = min(y for _, y in points)
            max_x = max(x for x, _ in points)
            max_y = max(y for _, y in points)
            if width is None:
                width = max_x - min_x + 1
            if height is None:
                height = max_y - min_y + 1
        else:
            width = 0 if width is None else width
            height = 0 if height is None else height
    width = int(width)
    height = int(height)
    if width < 0 or height < 0:
        raise ValueError("width and height must be non-negative")

    if points:
        ox = min(x for x, _ in points)
        oy = min(y for _, y in points)
    else:
        ox = oy = 0

    rows = [[] for _ in range(height)]
    for x, y in points:
        rx = x - ox
        ry = y - oy
        if rx < 0 or ry < 0 or rx >= width or ry >= height:
            raise ValueError("cell (%d, %d) outside %dx%d area"
                             % (x, y, width, height))
        rows[ry].append(rx)

    tokens = []
    for ry, row in enumerate(rows):
        if row:
            tokens.extend(_row_tokens(sorted(row)))
        if ry != height - 1:
            tokens.append((1, "$"))

    # Merge adjacent runs of the same tag (mostly consecutive "$").
    merged = []
    for count, tag in tokens:
        if merged and merged[-1][1] == tag:
            merged[-1][0] += count
        else:
            merged.append([count, tag])

    body = "".join(
        "%s%s" % ("" if count == 1 else count, tag)
        for count, tag in merged
    )

    lines = []
    for comment in comments or ():
        text = str(comment).strip()
        if not text:
            continue
        lines.append(text if text.startswith("#") else "#C " + text)

    header = "x = %d, y = %d" % (width, height)
    if rule:
        header += ", rule = %s" % normalize_rule(rule)

    parts = _TOKEN_RE.findall(body) + ["!"]
    body_lines = []
    current = ""
    for part in parts:
        if current and len(current) + len(part) > line_width:
            body_lines.append(current)
            current = ""
        current += part
    if current:
        body_lines.append(current)

    return "\n".join(lines + [header] + body_lines) + "\n"


def save_rle(path, cells, **kwargs):
    """Serialize ``cells`` and write them to ``path`` (LF newlines).

    Returns the generated text.  Propagates ``OSError``/``ValueError``.
    """
    text = serialize_rle(cells, **kwargs)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return text
