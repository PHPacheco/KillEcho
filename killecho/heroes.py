from dataclasses import dataclass
from pathlib import Path

from .paths import characters_dir


DISPLAY_NAME_OVERRIDES = {
    "Doorman": "The Doorman",
    "McGinnis": "McGinnis",
    "Mo_&_Krill": "Mo & Krill",
}


@dataclass(frozen=True)
class Hero:
    slug: str
    display_name: str
    directory: Path
    image_path: Path
    text_path: Path


def display_name_for(slug: str) -> str:
    return DISPLAY_NAME_OVERRIDES.get(slug, slug.replace("_", " "))


def _case_insensitive_file(directory: Path, expected_name: str) -> Path | None:
    expected = expected_name.casefold()
    return next(
        (path for path in directory.iterdir() if path.is_file() and path.name.casefold() == expected),
        None,
    )


def discover_heroes(root: Path | None = None) -> list[Hero]:
    root = root or characters_dir()
    if not root.is_dir():
        raise FileNotFoundError(f"Character directory not found: {root}")

    heroes: list[Hero] = []
    for directory in sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name.casefold()):
        slug = directory.name
        stem = slug.lower()
        image_path = _case_insensitive_file(directory, f"{stem}.png")
        text_path = _case_insensitive_file(directory, f"{stem}.txt")
        if image_path and text_path:
            heroes.append(
                Hero(
                    slug=slug,
                    display_name=display_name_for(slug),
                    directory=directory,
                    image_path=image_path,
                    text_path=text_path,
                )
            )

    if not heroes:
        raise FileNotFoundError(f"No complete character folders found in: {root}")
    return heroes
