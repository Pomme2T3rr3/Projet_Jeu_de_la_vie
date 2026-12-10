"""Colour themes for the pygame front-end.

Each theme is a flat palette with the same keys.  ``apply`` copies a palette
onto the mutable ``C`` class of ``life_gui`` so the existing drawing helpers
keep working.  Twenty themes ship by default, ranging from very dark to light.
"""

import pygame

# Keys every palette must define.
KEYS = (
    "bg_top", "bg_bot", "panel", "panel2", "hover", "border", "border_hi",
    "text", "muted", "faint", "accent", "accent_dim", "accent_ink", "cyan",
    "red", "canvas", "cell", "grid", "chunk_grid", "glow",
)


def _t(name, label, dark, **colors):
    return {"name": name, "label": label, "dark": dark, **colors}


THEMES = [
    _t("midnight", "Midnight", True,
       bg_top=(9, 12, 20), bg_bot=(16, 21, 33), panel=(17, 22, 34),
       panel2=(23, 29, 43), hover=(31, 39, 56), border=(36, 47, 66),
       border_hi=(57, 72, 97), text=(232, 237, 246), muted=(139, 151, 172),
       faint=(92, 105, 127), accent=(74, 222, 128), accent_dim=(24, 60, 45),
       accent_ink=(7, 20, 12), cyan=(56, 189, 248), red=(248, 113, 113),
       canvas=(7, 10, 17), cell=(74, 222, 128), grid=(17, 24, 35),
       chunk_grid=(30, 41, 58), glow=(74, 222, 128)),
    _t("black", "Pure Black", True,
       bg_top=(0, 0, 0), bg_bot=(0, 0, 0), panel=(8, 8, 8),
       panel2=(16, 16, 16), hover=(26, 26, 26), border=(34, 34, 34),
       border_hi=(64, 64, 64), text=(245, 245, 245), muted=(150, 150, 150),
       faint=(100, 100, 100), accent=(255, 255, 255), accent_dim=(40, 40, 40),
       accent_ink=(0, 0, 0), cyan=(180, 220, 255), red=(255, 120, 120),
       canvas=(0, 0, 0), cell=(255, 255, 255), grid=(24, 24, 24),
       chunk_grid=(42, 42, 42), glow=(200, 200, 200)),
    _t("white", "Snow", False,
       bg_top=(245, 247, 250), bg_bot=(232, 236, 242), panel=(255, 255, 255),
       panel2=(243, 246, 250), hover=(232, 238, 246), border=(214, 221, 231),
       border_hi=(190, 200, 214), text=(28, 34, 44), muted=(94, 106, 124),
       faint=(140, 150, 166), accent=(22, 163, 74), accent_dim=(214, 240, 224),
       accent_ink=(255, 255, 255), cyan=(2, 132, 199), red=(220, 38, 38),
       canvas=(248, 250, 252), cell=(16, 122, 54), grid=(232, 237, 243),
       chunk_grid=(209, 218, 230), glow=(34, 197, 94)),
    _t("gruvbox", "Gruvbox Dark", True,
       bg_top=(29, 32, 33), bg_bot=(40, 40, 40), panel=(50, 48, 47),
       panel2=(60, 56, 54), hover=(80, 73, 69), border=(102, 92, 84),
       border_hi=(146, 131, 116), text=(235, 219, 178), muted=(168, 153, 132),
       faint=(124, 111, 100), accent=(184, 187, 38), accent_dim=(60, 56, 30),
       accent_ink=(29, 32, 33), cyan=(131, 165, 152), red=(251, 73, 52),
       canvas=(20, 20, 20), cell=(184, 187, 38), grid=(40, 40, 40),
       chunk_grid=(60, 56, 54), glow=(250, 189, 47)),
    _t("catppuccin_mocha", "Catppuccin Mocha", True,
       bg_top=(30, 30, 46), bg_bot=(24, 24, 37), panel=(30, 30, 46),
       panel2=(49, 50, 68), hover=(57, 58, 80), border=(69, 71, 90),
       border_hi=(88, 91, 112), text=(205, 214, 244), muted=(166, 173, 200),
       faint=(127, 132, 156), accent=(166, 227, 161), accent_dim=(40, 64, 52),
       accent_ink=(30, 30, 46), cyan=(137, 220, 235), red=(243, 139, 168),
       canvas=(17, 17, 27), cell=(166, 227, 161), grid=(30, 32, 48),
       chunk_grid=(45, 47, 66), glow=(166, 227, 161)),
    _t("catppuccin_latte", "Catppuccin Latte", False,
       bg_top=(239, 241, 245), bg_bot=(230, 233, 239), panel=(255, 255, 255),
       panel2=(239, 241, 245), hover=(230, 233, 239), border=(220, 224, 232),
       border_hi=(188, 192, 204), text=(76, 79, 105), muted=(108, 111, 133),
       faint=(140, 143, 161), accent=(64, 160, 43), accent_dim=(223, 240, 216),
       accent_ink=(255, 255, 255), cyan=(4, 165, 229), red=(210, 15, 57),
       canvas=(250, 250, 252), cell=(64, 160, 43), grid=(232, 234, 240),
       chunk_grid=(214, 218, 226), glow=(64, 160, 43)),
    _t("tokyonight", "Tokyo Night", True,
       bg_top=(26, 27, 38), bg_bot=(22, 22, 30), panel=(36, 40, 59),
       panel2=(41, 46, 66), hover=(52, 59, 88), border=(59, 66, 97),
       border_hi=(84, 92, 126), text=(192, 202, 245), muted=(169, 177, 214),
       faint=(115, 122, 162), accent=(158, 206, 106), accent_dim=(42, 58, 38),
       accent_ink=(26, 27, 38), cyan=(125, 207, 255), red=(247, 118, 142),
       canvas=(18, 19, 28), cell=(158, 206, 106), grid=(30, 34, 50),
       chunk_grid=(44, 50, 72), glow=(122, 162, 247)),
    _t("dracula", "Dracula", True,
       bg_top=(40, 42, 54), bg_bot=(30, 31, 41), panel=(40, 42, 54),
       panel2=(68, 71, 90), hover=(60, 63, 80), border=(68, 71, 90),
       border_hi=(98, 114, 164), text=(248, 248, 242), muted=(180, 184, 200),
       faint=(130, 135, 155), accent=(80, 250, 123), accent_dim=(30, 60, 45),
       accent_ink=(40, 42, 54), cyan=(139, 233, 253), red=(255, 85, 85),
       canvas=(30, 31, 41), cell=(80, 250, 123), grid=(45, 47, 60),
       chunk_grid=(68, 71, 90), glow=(189, 147, 249)),
    _t("nord", "Nord", True,
       bg_top=(46, 52, 64), bg_bot=(36, 41, 51), panel=(46, 52, 64),
       panel2=(59, 66, 82), hover=(67, 76, 94), border=(76, 86, 106),
       border_hi=(94, 104, 126), text=(236, 239, 244), muted=(180, 190, 202),
       faint=(129, 139, 156), accent=(136, 192, 208), accent_dim=(44, 68, 80),
       accent_ink=(46, 52, 64), cyan=(143, 188, 187), red=(191, 97, 106),
       canvas=(36, 41, 51), cell=(163, 190, 140), grid=(52, 59, 73),
       chunk_grid=(76, 86, 106), glow=(136, 192, 208)),
    _t("one_dark", "One Dark", True,
       bg_top=(40, 44, 52), bg_bot=(33, 37, 43), panel=(40, 44, 52),
       panel2=(50, 54, 62), hover=(60, 64, 72), border=(70, 74, 82),
       border_hi=(92, 99, 112), text=(220, 223, 228), muted=(160, 166, 176),
       faint=(120, 126, 136), accent=(152, 195, 121), accent_dim=(44, 60, 40),
       accent_ink=(40, 44, 52), cyan=(86, 182, 194), red=(224, 108, 117),
       canvas=(28, 31, 37), cell=(152, 195, 121), grid=(46, 50, 58),
       chunk_grid=(62, 68, 78), glow=(97, 175, 239)),
    _t("solarized_dark", "Solarized Dark", True,
       bg_top=(0, 43, 54), bg_bot=(0, 36, 46), panel=(7, 54, 66),
       panel2=(0, 43, 54), hover=(17, 68, 82), border=(20, 72, 84),
       border_hi=(38, 99, 114), text=(147, 161, 161), muted=(131, 148, 150),
       faint=(88, 110, 117), accent=(133, 153, 0), accent_dim=(40, 52, 10),
       accent_ink=(253, 246, 227), cyan=(42, 161, 152), red=(220, 50, 47),
       canvas=(0, 36, 46), cell=(181, 137, 0), grid=(7, 54, 66),
       chunk_grid=(20, 72, 84), glow=(181, 137, 0)),
    _t("solarized_light", "Solarized Light", False,
       bg_top=(253, 246, 227), bg_bot=(238, 232, 213), panel=(255, 252, 240),
       panel2=(238, 232, 213), hover=(228, 221, 200), border=(213, 205, 184),
       border_hi=(181, 174, 154), text=(88, 110, 117), muted=(101, 123, 131),
       faint=(147, 161, 161), accent=(133, 153, 0), accent_dim=(235, 238, 205),
       accent_ink=(255, 255, 255), cyan=(42, 161, 152), red=(220, 50, 47),
       canvas=(253, 246, 227), cell=(133, 153, 0), grid=(238, 232, 213),
       chunk_grid=(213, 205, 184), glow=(181, 137, 0)),
    _t("monokai", "Monokai", True,
       bg_top=(39, 40, 34), bg_bot=(30, 31, 28), panel=(39, 40, 34),
       panel2=(49, 50, 44), hover=(62, 61, 50), border=(73, 72, 62),
       border_hi=(117, 113, 94), text=(248, 248, 242), muted=(166, 162, 137),
       faint=(117, 113, 94), accent=(166, 226, 46), accent_dim=(50, 62, 20),
       accent_ink=(39, 40, 34), cyan=(102, 217, 239), red=(249, 38, 114),
       canvas=(30, 31, 28), cell=(166, 226, 46), grid=(45, 46, 40),
       chunk_grid=(62, 61, 50), glow=(249, 38, 114)),
    _t("synthwave", "Synthwave", True,
       bg_top=(18, 10, 32), bg_bot=(29, 14, 48), panel=(26, 15, 44),
       panel2=(38, 20, 60), hover=(54, 27, 82), border=(66, 34, 96),
       border_hi=(110, 54, 150), text=(245, 233, 255), muted=(190, 158, 215),
       faint=(140, 110, 170), accent=(255, 64, 160), accent_dim=(70, 22, 52),
       accent_ink=(25, 10, 30), cyan=(0, 229, 255), red=(255, 80, 80),
       canvas=(12, 6, 24), cell=(255, 64, 160), grid=(30, 16, 50),
       chunk_grid=(50, 26, 80), glow=(0, 229, 255)),
    _t("rose_pine", "Rose Pine", True,
       bg_top=(25, 23, 36), bg_bot=(31, 29, 46), panel=(25, 23, 36),
       panel2=(38, 35, 58), hover=(44, 40, 66), border=(64, 61, 82),
       border_hi=(110, 106, 134), text=(224, 222, 244), muted=(144, 140, 170),
       faint=(110, 106, 134), accent=(156, 207, 216), accent_dim=(32, 56, 60),
       accent_ink=(25, 23, 36), cyan=(156, 207, 216), red=(235, 111, 146),
       canvas=(21, 19, 31), cell=(156, 207, 216), grid=(35, 32, 50),
       chunk_grid=(52, 49, 72), glow=(235, 111, 146)),
    _t("everforest", "Everforest", True,
       bg_top=(45, 53, 59), bg_bot=(39, 46, 51), panel=(45, 53, 59),
       panel2=(52, 63, 68), hover=(60, 72, 77), border=(72, 84, 88),
       border_hi=(102, 114, 113), text=(211, 198, 170), muted=(157, 160, 145),
       faint=(122, 128, 120), accent=(167, 192, 128), accent_dim=(48, 60, 44),
       accent_ink=(45, 53, 59), cyan=(131, 192, 146), red=(230, 126, 128),
       canvas=(39, 46, 51), cell=(167, 192, 128), grid=(52, 63, 68),
       chunk_grid=(72, 84, 88), glow=(167, 192, 128)),
    _t("kanagawa", "Kanagawa", True,
       bg_top=(31, 31, 40), bg_bot=(26, 26, 34), panel=(31, 31, 40),
       panel2=(42, 42, 55), hover=(51, 51, 66), border=(64, 64, 82),
       border_hi=(96, 96, 120), text=(220, 215, 186), muted=(160, 155, 130),
       faint=(120, 116, 100), accent=(126, 156, 216), accent_dim=(35, 48, 70),
       accent_ink=(31, 31, 40), cyan=(127, 180, 202), red=(195, 90, 90),
       canvas=(24, 24, 32), cell=(126, 156, 216), grid=(38, 38, 50),
       chunk_grid=(56, 56, 74), glow=(195, 90, 90)),
    _t("cyberpunk", "Cyberpunk", True,
       bg_top=(10, 6, 20), bg_bot=(18, 10, 34), panel=(16, 10, 28),
       panel2=(28, 18, 48), hover=(40, 26, 64), border=(56, 38, 84),
       border_hi=(95, 66, 140), text=(240, 248, 255), muted=(160, 180, 200),
       faint=(110, 125, 150), accent=(252, 238, 33), accent_dim=(62, 56, 10),
       accent_ink=(16, 10, 28), cyan=(0, 255, 214), red=(255, 46, 99),
       canvas=(8, 4, 16), cell=(252, 238, 33), grid=(26, 16, 44),
       chunk_grid=(44, 28, 66), glow=(0, 255, 214)),
    _t("paper", "Paper", False,
       bg_top=(244, 238, 224), bg_bot=(232, 224, 206), panel=(250, 246, 236),
       panel2=(238, 231, 215), hover=(226, 217, 198), border=(210, 199, 178),
       border_hi=(180, 166, 141), text=(60, 52, 40), muted=(112, 100, 82),
       faint=(150, 138, 118), accent=(146, 84, 45), accent_dim=(240, 225, 210),
       accent_ink=(255, 250, 240), cyan=(48, 110, 130), red=(168, 62, 48),
       canvas=(247, 242, 230), cell=(108, 58, 28), grid=(230, 222, 206),
       chunk_grid=(205, 193, 172), glow=(146, 84, 45)),
    _t("ocean", "Deep Ocean", True,
       bg_top=(8, 24, 38), bg_bot=(10, 34, 52), panel=(12, 32, 48),
       panel2=(18, 44, 64), hover=(24, 58, 82), border=(32, 72, 98),
       border_hi=(52, 104, 136), text=(222, 240, 250), muted=(150, 190, 210),
       faint=(105, 150, 175), accent=(64, 224, 208), accent_dim=(18, 62, 60),
       accent_ink=(8, 24, 38), cyan=(96, 203, 255), red=(255, 120, 110),
       canvas=(6, 18, 30), cell=(64, 224, 208), grid=(16, 38, 56),
       chunk_grid=(26, 58, 80), glow=(96, 203, 255)),
]

BY_NAME = {t["name"]: t for t in THEMES}
DEFAULT = "midnight"


def get(name):
    """Return a theme palette by name, falling back to the default."""
    return BY_NAME.get(name, BY_NAME[DEFAULT])


def apply(cls, name):
    """Copy palette *name* onto *cls* and return the palette."""
    theme = get(name)
    for key in KEYS:
        setattr(cls, key, theme[key])
    return theme


def mix(a, b, t):
    """Linear RGB interpolation, useful for hover and transition effects."""
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return (round(a[0] + (b[0] - a[0]) * t),
            round(a[1] + (b[1] - a[1]) * t),
            round(a[2] + (b[2] - a[2]) * t))


def readable_ink(color):
    """Black or white, whichever contrasts best with *color*."""
    luma = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
    return (8, 10, 14) if luma > 150 else (245, 248, 252)


def swatch(theme, size=(64, 34)):
    """Small preview surface: canvas, cell grid and accent bar."""
    surf = pygame.Surface(size)
    surf.fill(theme["canvas"])
    cell = max(3, size[1] // 5)
    for i in range(3):
        for j in range(2):
            pygame.draw.rect(surf, theme["cell"],
                             (6 + i * (cell + 2), 6 + j * (cell + 2),
                              cell, cell), border_radius=1)
    pygame.draw.rect(surf, theme["accent"],
                     (size[0] - 20, 6, 12, 12), border_radius=3)
    pygame.draw.rect(surf, theme["panel2"],
                     (size[0] - 20, 22, 12, 8), border_radius=3)
    pygame.draw.rect(surf, theme["border"], surf.get_rect(), width=1,
                     border_radius=4)
    return surf
