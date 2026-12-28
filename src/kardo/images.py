"""Smaller images and other formats. The originals are never changed: copies go in a new folder."""

import io
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageOps

from kardo.files import free
from kardo.problem import Cant

FORMATS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "jfif": "JPEG", "webp": "WEBP"}
FORMATS |= {"gif": "GIF", "bmp": "BMP", "avif": "AVIF", "tiff": "TIFF", "tif": "TIFF"}
FORMATS |= {"ico": "ICO", "pdf": "PDF"}
SOLID = {"JPEG", "BMP", "PDF"}  # these can't be see-through
ANY = 10**6


def size_of(text: str) -> tuple[str, float, float]:
    """("scale", 0.5, 0), ("bytes", 512000, 0) or ("box", width, height)."""
    text = text.lower().replace(",", "")
    for pattern, make in (
        (r"(\d+)\s*(?:x|by|\*)\s*(\d+)", lambda w, h: ("box", int(w), int(h))),
        (r"(\d+(?:\.\d+)?)\s*(?:%|percent)", lambda n: ("scale", float(n) / 100, 0)),
        (r"(\d+(?:\.\d+)?)\s*kb", lambda n: ("bytes", float(n) * 1024, 0)),
        (r"(\d+(?:\.\d+)?)\s*mb", lambda n: ("bytes", float(n) * 1024**2, 0)),
        (r"(\d+)\s*p\b", lambda n: ("box", ANY, int(n))),
        (r"\b(\d+)\s*k\b", lambda n: ("box", int(n) * 960, int(n) * 960)),
        (r"(\d+)\s*(?:px|pixels?)?\s*$", lambda n: ("box", int(n), int(n))),
    ):
        if (found := re.search(pattern, text)) and all(float(n) > 0 for n in found.groups()):
            return make(*found.groups())
    raise Cant(f"I'm not sure what size {text} is. Say it like: 800 px, 50% or 500 kb.")


def _open(path: Path) -> Image.Image:
    with Image.open(path) as image:
        if getattr(image, "n_frames", 1) > 1:
            raise ValueError("it moves")  # only its first picture would be left
        image.load()
        return ImageOps.exif_transpose(image)


def _save(image: Image.Image, target, kind: str, quality: int = 90) -> None:
    if kind in SOLID and (image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info):
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(white, image).convert("RGB")
    elif kind in SOLID and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    better = {"quality": quality} if kind in ("JPEG", "WEBP", "AVIF") else {}
    image.save(target, kind, **better)


def _under(image: Image.Image, kind: str, most: float) -> bytes:
    """Lowers the quality first, then the size, until it is small enough."""
    while True:
        for quality in (90, 75, 60, 45):
            out = io.BytesIO()
            _save(image, out, kind, quality)
            if out.tell() <= most:
                return out.getvalue()
        if min(image.size) < 32:
            raise ValueError("it can't get that small")
        image = image.resize([max(1, round(side * 0.8)) for side in image.size])


def _each(paths: list[Path], name: str, job: Callable[[Path, Path], None]):
    """Runs job(image, new folder). Gives (folder, new files, names that didn't work)."""
    folder = free(paths[0].parent / name)
    folder.mkdir()
    failed = []
    for path in paths:
        try:
            job(path, folder)
        except (OSError, ValueError, Image.DecompressionBombError):
            failed.append(path.name)
    made = sorted(folder.iterdir())
    if not made:
        folder.rmdir()
        raise Cant(f"I couldn't read {', '.join(failed[:5])}. Moving images and HEIC don't work.")
    return folder, made, failed


def resize(paths: list[Path], size: str = "50%"):
    how, a, b = size_of(size)

    def job(path: Path, folder: Path) -> None:
        kind = FORMATS.get(path.suffix[1:].lower())
        if kind is None:
            raise ValueError("unknown format")
        image = _open(path)
        if how == "bytes":
            if path.stat().st_size <= a:
                shutil.copy2(path, free(folder / path.name))
                return
            ending = path.suffix if kind in ("JPEG", "WEBP") else ".jpg"
            data = _under(image, FORMATS[ending[1:].lower()], a)
            free(folder / f"{path.stem}{ending}").write_bytes(data)
            return
        # Never bigger than it was, that only makes it blurry.
        scale = min(1, a if how == "scale" else min(a / image.width, b / image.height))
        if scale < 1:
            if image.mode == "P":
                image = image.convert("RGBA")
            image = image.resize([max(1, round(side * scale)) for side in image.size])
        _save(image, free(folder / path.name), kind)

    return _each(paths, "resized", job)


def convert(paths: list[Path], format: str):
    ending = format.lower().strip(" .")
    if ending not in FORMATS:
        raise Cant(f"I can't make {format} images. I can make {', '.join(FORMATS)}.")

    def job(path: Path, folder: Path) -> None:
        _save(_open(path), free(folder / f"{path.stem}.{ending}"), FORMATS[ending])

    return _each(paths, "converted", job)
