import ctypes
import os

from .paths import resource_root


FR_PRIVATE = 0x10
DISPLAY_FONT = "Barlow Condensed"
FALLBACK_DISPLAY_FONT = "Bahnschrift SemiCondensed"
_registered = False


def register_bundled_font() -> str:
    """Register the bundled display font for this process only."""
    global _registered
    if _registered:
        return DISPLAY_FONT
    if os.name != "nt":
        return FALLBACK_DISPLAY_FONT

    font_directory = resource_root() / "assets" / "fonts"
    font_paths = (
        font_directory / "BarlowCondensed-Regular.ttf",
        font_directory / "BarlowCondensed-Bold.ttf",
    )
    loaded_any = False
    for font_path in font_paths:
        if font_path.is_file():
            loaded = ctypes.windll.gdi32.AddFontResourceExW(str(font_path), FR_PRIVATE, 0)
            loaded_any = bool(loaded) or loaded_any
    if not loaded_any:
        return FALLBACK_DISPLAY_FONT
    _registered = True
    return DISPLAY_FONT
