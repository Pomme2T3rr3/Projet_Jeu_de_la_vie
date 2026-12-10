"""Built-in outer-totalistic B/S rules offered in the settings dialog.

The C engine parses and evaluates these masks natively; the names are only
used for display and for the settings file.  ``Custom`` entries typed by the
user are accepted as long as the C parser returns success.
"""

PRESETS = [
    ("Life", "B3/S23", "Conway's classic rule"),
    ("HighLife", "B36/S23", "Has a replicator"),
    ("Day & Night", "B3678/S34678", "Symmetric, explosive growth"),
    ("Seeds", "B2/S", "Everything dies every generation"),
    ("Maze", "B3/S12345", "Grows maze-like corridors"),
    ("Mazectric", "B3/S1234", "Maze variant with longer corridors"),
    ("Coral", "B3/S45678", "Slowly expanding coral"),
    ("Diamoeba", "B35678/S5678", "Blob-shaped colonies"),
    ("2x2", "B36/S125", "Gliders made of 2x2 blocks"),
    ("Replicator", "B1357/S1357", "Copies every pattern"),
    ("Anneal", "B4678/S35678", "Smoothing, blob growth"),
    ("Coagulations", "B378/S235678", "Clumps of live cells"),
    ("Gnarl", "B1/S1", "Thin, branching structures"),
    ("Serviettes", "B234/S", "Tablecloth-like growth"),
    ("Long Life", "B345/S5", "Stable, long-lived structures"),
    ("Move", "B368/S245", "Moving islands"),
    ("Pseudo Life", "B357/S238", "Life-like but different"),
    ("Stains", "B3678/S235678", "Spreading stains"),
    ("Vote", "B5678/S45678", "Voting-like dynamics"),
    ("Walled Cities", "B45678/S2345", "Compartmented growth"),
    ("Assimilation", "B345/S4567", "Absorbs dead space"),
    ("Life w/o Death", "B3/S012345678", "Cells never die"),
    ("DryLife", "B37/S23", "Life plus a B7 birth"),
    ("Pedestrian Life", "B38/S23", "Life plus a B8 birth"),
    ("34 Life", "B34/S34", "Chaotic, fast growth"),
]

BY_NAME = {name: spec for name, spec, _desc in PRESETS}
BY_SPEC = {spec: name for name, spec, _desc in PRESETS}
DEFAULT = "B3/S23"


def name_for(spec):
    """Human name for a canonical spec, or ``Custom``."""
    return BY_SPEC.get(spec, "Custom")


def label_for(spec):
    """Compact ``Name (B/S)`` label used in the HUD and settings."""
    return "%s (%s)" % (name_for(spec), spec)
