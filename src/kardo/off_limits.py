"""Files and folders that kardo never searches, moves, zips or cleans.

Yours are in personal/off-limits.json, and the Off limits window changes them. These rules are for
kardo's own actions. A skill's script isn't held back by them.
"""

import json
import os
from pathlib import Path

from kardo import config
from kardo.learn import write
from kardo.problem import Cant

KEYS = (".ssh", ".aws", ".azure", ".gnupg", ".kube")  # folders in your home that hold keys


def always() -> list[Path]:
    return [*(Path.home() / name for name in KEYS), config.PERSONAL]


def _file() -> Path:
    return config.PERSONAL / "off-limits.json"


def mine() -> list[Path]:
    if not _file().exists():
        return []
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
        return [Path(text) for text in saved if text.strip()]
    except (OSError, ValueError, TypeError, AttributeError):
        # Guessing that nothing is off limits would be the wrong way round.
        raise Cant(f"{_file()} is damaged, so I don't touch any files. Repair it first.") from None


def for_scripts() -> str:
    """What a skill's script gets to know, so that it can stay out too."""
    return ";".join(str(path) for path in [*always(), *mine()])


def _save(paths: list[Path]) -> None:
    write(_file(), json.dumps([str(path) for path in paths], ensure_ascii=False, indent=1))


def add(path: Path) -> None:
    path = Path(os.path.abspath(path))
    if path.parent == path:
        raise Cant("A whole drive is too much. Choose a folder in it.")
    if path not in (paths := mine()):
        _save([*paths, path])


def remove(path: Path) -> None:
    _save([other for other in mine() if other != path])


def _plain(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path)).rstrip("\\") + "\\"


class Limits:
    """The list as it is now. Made once for each action, because a search looks at many folders."""

    def __init__(self):
        places = [*always(), *mine()]
        self.places = {_plain(path) for path in places}
        for path in places:  # also where it really is, if it is a link
            try:
                self.places.add(_plain(path.resolve()))
            except OSError:
                continue

    def blocks(self, path: Path) -> bool:
        """Whether this is off limits, or is inside something that is."""
        return any(_plain(path).startswith(place) for place in self.places)

    def holds(self, path: Path) -> bool:
        """Whether something off limits is inside this, so that moving it would move that too."""
        return any(place.startswith(_plain(path)) for place in self.places)

    def check(self, paths: list[Path]) -> None:
        for path in paths:
            if any(self.blocks(p) or self.holds(p) for p in {path, path.resolve()}):
                raise Cant(f"{path} is off limits, or has something off limits in it.")
