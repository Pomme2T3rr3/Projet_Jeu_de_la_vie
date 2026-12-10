"""Tiny JSON settings store for the GUI.

The file is optional: missing, unreadable or malformed settings fall back to
the defaults.  Writes are atomic (temporary file + replace) so a crash cannot
leave a truncated file behind.
"""

import json
import os

DEFAULTS = {
    "theme": "midnight",
    "animations": True,
    "show_grid": True,
    "cell_glow": False,
    "cycle_detect": True,
    "auto_pause_extinct": True,
    "apply_rle_rule": True,
    "timeline": True,
    "speed": 60.0,
    "max_mode": False,
    "brush": 1,
    "window": [1280, 840],
    "last_pattern": None,
    "last_rule": "B3/S23",
    "view": None,
    "record_fps": 20,
    "record_seconds": 20,
    "recent": [],
}


def load(path):
    """Return a settings dict, merged over the defaults."""
    data = dict(DEFAULTS)
    data["window"] = list(DEFAULTS["window"])
    data["recent"] = []
    if not path or not os.path.exists(path):
        return data
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    for key, value in raw.items():
        if key not in DEFAULTS:
            continue
        default = DEFAULTS[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                data[key] = value
        elif isinstance(default, (int, float)) and not isinstance(default, bool):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                data[key] = value
        elif isinstance(default, list):
            if isinstance(value, list):
                data[key] = value
        elif default is None or isinstance(default, str):
            if value is None or isinstance(value, (str, dict)):
                data[key] = value
    return data


def save(path, data):
    """Atomically write the settings; return True on success."""
    if not path:
        return False
    merged = {}
    for key, default in DEFAULTS.items():
        merged[key] = data.get(key, default)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(merged, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
