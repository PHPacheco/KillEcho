# -*- mode: python ; coding: utf-8 -*-

unused_runtime_binaries = (
    "opencv_videoio_ffmpeg",
    "pil/_avif",
    "pil/_imagingcms",
    "pil/_imagingft",
    "pil/_webp",
)

a = Analysis(
    ["KillEcho.py"],
    pathex=[],
    binaries=[],
    datas=[("Characters", "Characters"), ("assets", "assets"), ("locales", "locales")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["mouseinfo"],  # PyAutoGUI's optional mouse inspection tool is unused.
    noarchive=False,
    optimize=0,
)
a.binaries = [
    entry
    for entry in a.binaries
    if not any(
        marker in entry[0].replace("\\", "/").lower()
        for marker in unused_runtime_binaries
    )
]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    exclude_binaries=False,
    name="KillEcho",
    icon="assets/killecho.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
)
