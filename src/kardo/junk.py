"""Finds files that programs left behind, and moves them to the Recycle Bin.

- Things in the Temp folder, and crash reports, that are older than a week.
- Graphics caches that no game used for a month. Games make them again.
- Steam's graphics caches of games that aren't installed any more.

Prefetch stays: Windows uses it to start programs faster, cleans it itself, and emptying it only
makes the next starts slower. Downloads is never junk.
"""

import ctypes
import os
import re
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from kardo import files
from kardo.off_limits import Limits
from kardo.problem import Cant
from kardo.skills import same_words

DAY = 24 * 3600
CLEAN = ("junk saaf kar", "junk files saaf kar", "pc ka junk saaf kar", "temp files saaf kar")
CLEAN += ("junk hata", "temp files hata", "clean junk", "clean junk files", "clean the junk")
CLEAN += ("clear temp files", "clear junk files", "kachra saaf kar", "pc ka kachra saaf kar")
EMPTY = ("recycle bin khali kar", "recycle bin saaf kar", "empty recycle bin")
EMPTY += ("empty the recycle bin", "clear recycle bin", "clear the recycle bin")
POLITE = {"do", "de", "dena", "dijiye", "please", "na"}


def understand(text: str) -> list[dict] | None:
    if any(letter.isalpha() and not letter.isascii() for letter in text):
        return None
    for name, phrases in (("clean_junk", CLEAN), ("empty_bin", EMPTY)):
        if any(same_words(text, phrase, POLITE) for phrase in phrases):
            return [{"action": name}]
    return None


@dataclass(frozen=True)
class Junk:
    path: Path
    kind: str
    size: int


def _size(path: Path, before: float = float("inf")) -> int | None:
    """Its size, or None as soon as anything in it was made or changed after that moment. Unpacked
    files keep an old date of change, so when they were made counts too."""
    info = os.lstat(path)
    if max(info.st_mtime, info.st_birthtime) >= before:
        return None
    size, todo = 0, [path] if path.is_dir() else []
    while todo:
        with os.scandir(todo.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if max(info.st_mtime, info.st_birthtime) >= before:
                    return None
                if entry.is_symlink() or entry.is_junction():
                    continue  # what it points to is somewhere else
                if entry.is_dir(follow_symlinks=False):
                    todo.append(entry.path)
                size += info.st_size
    return size or info.st_size


def _old(place: Path, days: int, kind: str, limits: Limits) -> list[Junk]:
    """Each thing directly in place that is old as a whole. Part of a folder is never taken."""
    found = []
    for path in sorted(place.iterdir()) if place.is_dir() else []:
        if path.is_symlink() or path.is_junction() or limits.blocks(path) or limits.holds(path):
            continue
        try:
            size = _size(path, time.time() - days * DAY)
        except OSError:
            continue  # no permission, or just gone
        if size is not None:
            found.append(Junk(path, kind, size))
    return found


def _steam() -> list[Path]:
    """Steam's folders with games. Empty if one can't be read, or a game could be missed."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8")
    except OSError:
        return []
    places = [Path(path.replace("\\\\", "\\")) for path in re.findall(r'"path"\s+"(.+?)"', text)]
    return places if all((place / "steamapps").is_dir() for place in places) else []


def _shaders(limits: Limits) -> list[Junk]:
    places = [place / "steamapps" for place in _steam()]
    here = {file.stem.split("_")[1] for p in places for file in p.glob("appmanifest_*.acf")}
    found = []
    for place in places:
        for path in (place / "shadercache").glob("*"):
            gone = path.name.isdigit() and path.name not in here and path.name != "0"
            if gone and not path.is_junction() and not limits.blocks(path):
                found += [Junk(path, "caches of removed games", _size(path))]
    return found


def find() -> list[Junk]:
    limits = Limits()
    home = Path(os.environ["LOCALAPPDATA"])
    found = _old(Path(os.environ["TEMP"]), 7, "temp files", limits)
    found += _old(home / "CrashDumps", 7, "crash reports", limits)
    for name in ("D3DSCache", "NVIDIA/DXCache", "NVIDIA/GLCache", "AMD/DxCache"):
        found += _old(home / name, 30, "unused graphics caches", limits)
    return found + _shaders(limits)


def big(size: float) -> str:
    if size < 1024**2:
        return "under 1 MB"
    return f"{size / 1024**3:.1f} GB" if size >= 1024**3 else f"{size / 1024**2:.0f} MB"


_shown: list[Junk] = []  # what the question was about


def question() -> str:
    _shown[:] = find()
    if not _shown:
        raise Cant("I found no junk. Nothing to clean.")
    lines = []
    for kind in dict.fromkeys(junk.kind for junk in _shown):
        sizes = [junk.size for junk in _shown if junk.kind == kind]
        lines.append(f"\n    {big(sum(sizes))} of {kind}, {len(sizes)} things")
    total = big(sum(junk.size for junk in _shown))
    return f"Move {total} of junk to the Recycle Bin?{''.join(lines)}"


def _in_use(path: Path) -> bool:
    """Windows can't rename a file or folder while a program has something in it open."""
    other = path.with_name(f"{path.name}.kardo")
    try:
        os.rename(path, other)
    except OSError:
        return True
    os.rename(other, path)
    return False


def clean() -> str:
    """Only what the question showed."""
    moved = left = 0
    limits = Limits()
    for junk in _shown:
        try:
            if limits.blocks(junk.path) or limits.holds(junk.path) or _in_use(junk.path):
                left += 1
                continue
            files.recycle(junk.path, quiet=True)
            moved += junk.size
        except (Cant, OSError):
            left += 1
    _shown.clear()
    stayed = f" {left} are in use and stayed." if left else ""
    return (
        f"Moved {big(moved)} to the Recycle Bin.{stayed} "
        "To really free the space, say recycle bin khali karo."
    )


# --- the Recycle Bin ---


class _Bin(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("size", ctypes.c_int64), ("count", ctypes.c_int64)]


def in_bin() -> tuple[int, int]:
    """How many things are in it, on all drives, and how big they are."""
    found = _Bin(ctypes.sizeof(_Bin))
    if ctypes.WinDLL("shell32").SHQueryRecycleBinW(None, ctypes.byref(found)):
        raise Cant("Windows didn't say what is in the Recycle Bin.")
    return found.count, found.size


def ask_empty() -> str:
    count, size = in_bin()
    if not count:
        raise Cant("The Recycle Bin is already empty.")
    return f"Delete all {count} things in the Recycle Bin, {big(size)}? This can't be undone."


def empty() -> str:
    count, size = in_bin()
    # 7: no question, no window and no sound. kardo has already asked.
    if ctypes.WinDLL("shell32").SHEmptyRecycleBinW(None, None, 7):
        raise Cant("Windows didn't empty all of the Recycle Bin.")
    return f"Emptied the Recycle Bin. {big(size)} is free again."
