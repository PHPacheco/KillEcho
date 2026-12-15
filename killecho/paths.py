import os
import shutil
import sys
from pathlib import Path


def resource_root() -> Path:
    """Return the source tree or the PyInstaller data directory."""
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        return Path(bundle_root)
    return Path(__file__).resolve().parents[1]


def characters_dir() -> Path:
    bundled = resource_root() / "Characters"
    if not getattr(sys, "frozen", False):
        return bundled

    # A one-file PyInstaller build extracts bundled data to a temporary folder.
    # Keep editable messages in AppData so user changes survive the next launch.
    destination = app_data_dir() / "Characters"
    for source_file in bundled.rglob("*"):
        if not source_file.is_file():
            continue
        relative_path = source_file.relative_to(bundled)
        destination_file = destination / relative_path
        destination_file.parent.mkdir(parents=True, exist_ok=True)
        if destination_file.suffix.casefold() == ".txt" and destination_file.exists():
            continue
        shutil.copy2(source_file, destination_file)
    return destination


def app_data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home()))
    path = base / "KillEcho"
    path.mkdir(parents=True, exist_ok=True)
    return path
