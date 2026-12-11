# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Game of Life GUI (one-folder bundle).

Build from the project root with::

    pyinstaller --noconfirm --clean packaging/life_gui.spec

The engine library and the pattern catalogue are copied into the bundle.
Writable files (settings, saves, recordings) are created next to the
executable, which is what `app_root()` returns in a frozen application.
"""

import os
import sys

root = os.path.abspath(os.path.join(SPECPATH, ".."))

if sys.platform == "win32":
    lib_name = "liblife.dll"
elif sys.platform == "darwin":
    lib_name = "liblife.dylib"
else:
    lib_name = "liblife.so"
lib_path = os.path.join(root, "bin", lib_name)
if not os.path.exists(lib_path):
    raise SystemExit("missing %s; build the library first (make all)" % lib_path)

a = Analysis(
    [os.path.join(root, "gui", "life_gui.py")],
    pathex=[os.path.join(root, "gui"), root],
    binaries=[(lib_path, "bin")],
    datas=[(os.path.join(root, "patterns"), "patterns")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GameOfLife",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GameOfLife",
)
