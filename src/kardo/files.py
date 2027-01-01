"""Finding, zipping and tidying files.

Nothing here deletes or overwrites a file. New files get a new name, tidying only moves files, and
undo puts new files in the Recycle Bin.
"""

import ctypes
import os
import re
import zipfile
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from kardo import windows
from kardo.off_limits import Limits
from kardo.problem import Cant
from kardo.windows import plain

MOST_FILES, MOST_BYTES = 300, 2 * 1024**3  # more than this in one go is probably a mistake
OURS = re.compile(r"(resized|converted)( \d+)?")  # folders that images.py makes

TYPES = {
    "Images": "png jpg jpeg jfif webp gif bmp tif tiff avif heic svg ico",
    "Videos": "mp4 mkv mov avi webm m4v",
    "Music": "mp3 wav flac m4a aac ogg opus",
    "Documents": "pdf doc docx ppt pptx xls xlsx csv txt md odt rtf epub",
    "Zips": "zip rar 7z tar gz",
    "Installers": "exe msi msix appx iso",
}
ENDINGS = {name: {f".{e}" for e in ends.split()} for name, ends in TYPES.items()}
IMAGES = ENDINGS["Images"]

# Words that say what kind of file it is.
KINDS = {word: IMAGES for word in "image images photo photos pic pics picture tasveer".split()}
KINDS |= {word: IMAGES for word in ("tasveerein", "tasveeren")}
KINDS |= {word: ENDINGS["Videos"] for word in ("video", "videos")}
KINDS |= {word: ENDINGS["Videos"] | ENDINGS["Music"] for word in ("recording", "recordings")}
KINDS |= {"pdf": {".pdf"}, "pdfs": {".pdf"}, "zip": ENDINGS["Zips"], "python": {".py", ".ipynb"}}
KINDS |= {word: {".ppt", ".pptx"} for word in ("ppt", "ppts", "slides")}
KINDS |= {word: {".xls", ".xlsx", ".csv"} for word in ("excel", "sheet", "spreadsheet")}

FOLDERS = {"download": "Downloads", "downloads": "Downloads", "desktop": "Desktop"}
FOLDERS |= {"document": "Documents", "documents": "Documents", "videos": "Videos"}
FOLDERS |= {"pictures": "Pictures", "music": "Music", "screenshots": "Screenshots"}
FOLDERS |= {"screenshot": "Screenshots"}

FILLER = set(
    "ka ke ki ko wala wale wali ye yeh wo woh in un inhe unhe is us mera mere meri my the a an of "
    "for from to i made se me mein hui hua kiya file files folder saari saare sari sare sab sabhi "
    "dono teeno all both these those this that them it selected and aur".split()
)


@dataclass
class Wanted:
    words: list[str]  # must be in the file's name, or in its folder's name
    endings: set[str] | None
    folder: Path | None
    days: tuple[datetime, datetime] | None

    def says_nothing(self) -> bool:
        return not (self.words or self.folder or self.days)


def folder(name: str, mine: dict[str, str]) -> Path | None:
    """A folder of yours by its name. mine = the ones from personal/config.toml."""
    name = plain(re.sub(r"\b(folder|wala|wale|wali)\b", "", name.lower()))
    own = {plain(short): path for short, path in mine.items()}
    path = Path(own[name]) if name in own else None
    if path is None and name in FOLDERS:
        path = windows.known_folder(FOLDERS[name])
    if path and not path.is_dir():
        raise Cant(f"The folder {path} isn't there.")
    if path and Limits().blocks(path):
        raise Cant(f"{path} is off limits.")
    return path


def understand(text: str, mine: dict[str, str], now: datetime | None = None) -> Wanted:
    today = (now or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    day = timedelta(days=1)
    text, days = f" {plain(text)} ", None
    for said, first, last in (
        (r"(pichle|last) (hafte|week)", today - 7 * day, today + day),
        (r"kal|yesterday", today - day, today),
        (r"aaj|today", today, today + day),
    ):
        if re.search(rf" ({said}) ", text):
            text, days = re.sub(rf" ({said}) ", " ", text), (first, last)
            break
    place = None
    for name in sorted({*map(plain, mine), *FOLDERS}, key=len, reverse=True):
        # "birthday videos" means a kind of file, "downloads wali videos" means the folder.
        if name and name not in KINDS and f" {name} " in text:
            text, place = text.replace(f" {name} ", " ", 1), folder(name, mine)
            break
    words = [word for word in text.split() if word not in FILLER]
    kinds = [KINDS[word] for word in words if word in KINDS]
    return Wanted(
        [word for word in words if word not in KINDS],
        set.union(*map(set, kinds)) if kinds else None,
        place,
        days,
    )


def _has(word: str, name: str) -> bool:
    """notes fits "note 1.pdf", and resume fits "MyResume2.pdf". Short words must start a word."""
    word = word[:-1] if len(word) > 3 and word.endswith("s") else word
    return any(part.startswith(word) for part in name.split()) or (len(word) > 3 and word in name)


def _walk(root: Path, deep: bool):
    limits = Limits()
    for place, folders, names in os.walk(root):
        if limits.blocks(Path(place)):
            folders[:] = []
            continue
        names = [name for name in names if not limits.blocks(Path(place, name))]
        skip = ("node_modules", "site-packages", "__pycache__", "venv")
        folders[:] = [f for f in folders if deep and f not in skip and f[0] not in ".$"]
        yield Path(place), names


def _roots(mine: dict[str, str]) -> list[Path]:
    names = ("Downloads", "Desktop", "Documents", "Pictures", "Videos", "Music")
    found = [windows.known_folder(name) for name in names] + [Path(p) for p in mine.values()]
    return [p for p in dict.fromkeys(found) if p.is_dir()]


def search(wanted: Wanted, mine: dict[str, str], ours: bool = True) -> list[Path]:
    """Files that fit everything that was said, newest first. ours = also what images.py made."""
    found: dict[Path, float] = {}
    for root in [wanted.folder] if wanted.folder else _roots(mine):
        deep = bool(wanted.words) or not wanted.folder  # "downloads wali photos": not subfolders
        for place, names in _walk(root, deep):
            if not ours and OURS.fullmatch(place.name):
                continue
            where = plain(" ".join(place.relative_to(root).parts))
            for name in names:
                path = place / name
                if wanted.endings and path.suffix.lower() not in wanted.endings:
                    continue
                if name.lower() == "desktop.ini" or name.startswith(("~$", ".")):
                    continue
                full = f"{where} {plain(name)}"
                if not all(_has(word, full) for word in wanted.words):
                    continue
                try:
                    changed = path.stat().st_mtime
                except OSError:
                    continue
                if wanted.days:
                    first, last = wanted.days
                    if not first.timestamp() <= changed < last.timestamp():
                        continue
                found[path] = changed
    return sorted(found, key=lambda path: -found[path])


def named_folders(words: list[str], mine: dict[str, str]) -> list[Path]:
    """Folders with these words in their name. Folders inside a found one don't count."""
    found = []
    for root in _roots(mine):
        for place, _ in _walk(root, deep=True):
            inside = any(folder in place.parents for folder in found)
            if place != root and not inside and all(_has(w, plain(place.name)) for w in words):
                found.append(place)
    return list(dict.fromkeys(found))


def find(description: str, mine: dict[str, str]) -> list[Path]:
    wanted = understand(description, mine)
    if wanted.says_nothing() and not wanted.endings:
        raise Cant("Which file? Say a word from its name.")
    if found := search(wanted, mine):
        return found
    raise Cant(f"I found no file for {description}. Try a word from its name.")


def pick(text: str | None, before: list[Path], mine: dict[str, str], images: bool) -> list[Path]:
    """The files a step is about. "photos" alone means those of the step before, or the selected."""
    wanted = understand(text or "", mine)
    if wanted.says_nothing():
        found = before or windows.selected_files()
        if not found:
            raise Cant("Which files? Select them in File Explorer first, or say a folder or name.")
        if wanted.endings:
            found = [p for p in found if p.is_dir() or p.suffix.lower() in wanted.endings]
    else:
        if images and not wanted.endings:
            wanted.endings = IMAGES
        only_words = wanted.words and not (wanted.endings or wanted.folder or wanted.days)
        found = named_folders(wanted.words, mine) if only_words and not images else []
        if len(found) > 1:
            names = "".join(f"\n    {path}" for path in found[:5])
            raise Cant(f"More than one folder fits. Select the right one in Explorer.{names}")
        found = found or search(wanted, mine, ours=False)
    if images:
        found = [path for path in found if path.suffix.lower() in IMAGES]
    if not found:
        raise Cant(f"I found no {'images' if images else 'files'} for that.")
    Limits().check(found)
    if len(found) > MOST_FILES:
        raise Cant(f"That's {len(found)} files. I do {MOST_FILES} at most, so say it more exactly.")
    return found


def free(path: Path) -> Path:
    """The same path, or "name 2" and so on if that name is taken."""
    number, new = 1, path
    while new.exists():
        number += 1
        new = path.with_name(f"{path.stem} {number}{path.suffix}")
    return new


def zip_up(paths: list[Path]) -> Path:
    """One new zip next to the first file."""
    inside: list[tuple[Path, str]] = []
    used: set[str] = set()
    for path in paths:
        name, number = path.name, 1
        while name.lower() in used:  # the same name from two folders
            number += 1
            name = f"{path.stem} {number}{path.suffix}"
        used.add(name.lower())
        if path.is_dir():
            for place, _, names in os.walk(path):
                rest = Path(place).relative_to(path)
                inside += [(Path(place) / n, str(Path(name) / rest / n)) for n in names]
        else:
            inside.append((path, name))
    if not inside:
        raise Cant("There is nothing in it to zip.")
    if sum(path.stat().st_size for path, _ in inside) > MOST_BYTES:
        raise Cant("That's more than 2 GB, so I left it. Say it more exactly.")
    stem = paths[0].stem if len(paths) == 1 else paths[0].parent.name or "files"
    target = free(paths[0].parent / f"{stem}.zip")
    try:
        with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as made:
            for path, name in inside:
                made.write(path, name)
    except BaseException:
        target.unlink(missing_ok=True)  # only our own half-written zip
        raise
    return target


# --- tidying ---


def to_clean(name: str, mine: dict[str, str]) -> Path:
    path = folder(name, mine)
    if path is None:
        raise Cant(f"I don't know the folder {name}. Its path can be set in personal\\config.toml.")
    if path.parent == path or path.resolve() == Path.home().resolve():
        raise Cant(f"I don't tidy {path}, that's too much.")
    return path


def plan(place: Path) -> list[tuple[Path, Path]]:
    """(from, to) for every loose file. Subfolders, shortcuts and half downloads stay."""
    moves, limits = [], Limits()
    for item in sorted(os.scandir(place), key=lambda item: item.name.lower()):
        path = Path(item.path)
        hidden = item.stat(follow_symlinks=False).st_file_attributes & 0x6  # hidden or system
        if limits.blocks(path):
            continue
        stays = {".lnk", ".url", ".crdownload", ".part", ".partial", ".tmp"}
        if not item.is_file(follow_symlinks=False) or hidden or path.suffix.lower() in stays:
            continue
        kind = next((k for k, ends in ENDINGS.items() if path.suffix.lower() in ends), "Other")
        moves.append((path, place / kind / path.name))
    return moves


def move(moves: list[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """Moves what it can and returns what was moved. A file that is in use stays where it is."""
    for parent in {new.parent for _, new in moves}:
        parent.mkdir(exist_ok=True)
    done = []
    for old, new in moves:
        new = free(new)
        try:
            os.rename(old, new)  # on Windows this never overwrites
        except OSError:
            continue
        done.append((old, new))
    return done


def move_back(done: list[tuple[Path, Path]]) -> str:
    back = 0
    for old, new in done:
        try:
            os.rename(new, old)
            back += 1
        except OSError:
            continue
    for parent in {new.parent for _, new in done}:
        try:
            parent.rmdir()  # only works when it is empty
        except OSError:
            pass
    return f"Moved {back} of {len(done)} files back."


# --- the Recycle Bin ---


class _Job(ctypes.Structure):
    _fields_ = [
        ("window", wintypes.HWND),
        ("what", wintypes.UINT),
        ("source", ctypes.c_void_p),
        ("target", ctypes.c_void_p),
        ("flags", wintypes.WORD),
        ("stopped", wintypes.BOOL),
        ("names", ctypes.c_void_p),
        ("title", wintypes.LPCWSTR),
    ]


def recycle(path: Path, quiet: bool = False) -> str:
    """quiet = no window of Windows' own if a file can't be moved."""
    if not path.exists():
        raise Cant(f"{path} is already gone.")
    text = ctypes.create_unicode_buffer(f"{path.resolve()}\0")  # the list ends in two zeros
    # 3 = delete. Flags: allow undo, no question, silent, but warn if it can't go to the bin.
    flags = 0x40 | 0x10 | 0x4 | 0x4000 | (0x400 if quiet else 0)
    job = _Job(None, 3, ctypes.addressof(text), None, flags)
    if ctypes.WinDLL("shell32").SHFileOperationW(ctypes.byref(job)) or job.stopped:
        raise Cant(f"Windows didn't move {path} to the Recycle Bin.")
    return f"Moved {path.name} to the Recycle Bin."
