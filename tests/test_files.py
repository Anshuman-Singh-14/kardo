"""Files, images, modes and undo. Everything happens in pytest's own temporary folder."""

import os
import time
import zipfile

import pytest
from PIL import Image

from kardo import actions, config, files, images, windows
from kardo.actions import direct
from kardo.problem import Cant

DAY = 24 * 3600


@pytest.fixture
def home(tmp_path):
    """put("Downloads/a.pdf", days old) makes a file. A picture's name makes a real picture."""
    root = tmp_path / "home"

    def put(name, days=0, size=(400, 200), mode="RGB"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in (".png", ".jpg"):
            Image.effect_noise(size, 90).convert(mode).save(path)
        else:
            path.write_text(name)
        os.utime(path, (time.time() - days * DAY,) * 2)
        return path

    return put


def do(short):
    actions.start()
    return [actions.run(step) for step in direct(short)][-1]


def everything(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# --- finding ---


@pytest.mark.parametrize(
    "said, name",
    [
        ("resume wali pdf", "Downloads/MyResume_final.pdf"),
        ("physics ke notes", "Documents/sem 4/Physics note 1.docx"),
        ("goa trip ki photos", "Pictures/Goa Trip/IMG_1.jpg"),
        ("kal wala assignment", "Documents/dbms assignment.docx"),
        ("kal download ki hui zip", "Downloads/x.zip"),
    ],
)
def test_finds_the_right_file(home, did, said, name):
    paths = {
        n: home(n, days)
        for n, days in {
            "Downloads/MyResume_final.pdf": 9,
            "Downloads/resume.txt": 9,
            "Downloads/x.zip": 1,
            "Downloads/y.zip": 9,
            "Documents/sem 4/Physics note 1.docx": 9,
            "Documents/old/assignment.docx": 40,
            "Documents/dbms assignment.docx": 1,
            "Pictures/Goa Trip/IMG_1.jpg": 9,
        }.items()
    }
    do(f"find_file description={said}")
    assert did == [("reveal", paths[name])]


def test_find_says_when_there_is_nothing(home, did):
    home("Downloads/a.pdf")
    for said in ("rent agreement", "file", "wo wali"):
        with pytest.raises(Cant):
            do(f"find_file description={said}")
    assert did == []


# --- images ---


@pytest.mark.parametrize(
    "said, size",
    [
        ("50%", (200, 100)),
        ("100 px", (100, 50)),
        ("300x50", (100, 50)),
        ("100p", (200, 100)),
        ("4k", (400, 200)),  # never bigger
    ],
)
def test_resize(home, said, size):
    old = home("Downloads/a.png")
    before = old.read_bytes()
    do(f"resize_images files=downloads wali images size={said}")
    assert Image.open(old.parent / "resized" / "a.png").size == size
    assert old.read_bytes() == before


def test_resize_to_a_file_size(home):
    old = home("Downloads/a.png", size=(900, 700))
    do("resize_images files=downloads ki photos size=50 kb")
    made = old.parent / "resized" / "a.jpg"
    assert 5_000 < made.stat().st_size <= 50 * 1024


@pytest.mark.parametrize("said", ["", "chhota", "0 px", "0%"])
def test_an_unclear_size_does_nothing(home, said):
    old = home("Downloads/a.png")
    with pytest.raises(Cant):
        images.resize([old], said)
    assert list(old.parent.iterdir()) == [old]


@pytest.mark.parametrize("format", [f for f in images.FORMATS if f != "pdf"])
@pytest.mark.parametrize("mode", ["RGB", "RGBA", "P"])
def test_convert(home, format, mode):
    old = home("Downloads/a.png", mode=mode)
    do(f"convert_images files=downloads wali photos format={format}")
    with Image.open(old.parent / "converted" / f"a.{format}") as made:
        assert made.format == images.FORMATS[format]


def test_convert_to_pdf_and_to_something_impossible(home):
    old = home("Downloads/a.png", mode="RGBA")
    do("convert_images files=downloads wali photos format=pdf")
    assert (old.parent / "converted" / "a.pdf").read_bytes().startswith(b"%PDF")
    with pytest.raises(Cant):
        do("convert_images files=downloads wali photos format=heic")


def test_broken_images_are_skipped_and_named(home):
    good, bad = home("Downloads/a.png"), home("Downloads/b.png")
    bad.write_text("not a picture")
    assert "Skipped 1: b.png" in do("resize_images files=downloads wali images")
    good.unlink()
    with pytest.raises(Cant):
        do("resize_images files=downloads wali images")
    assert not (bad.parent / "resized 2").exists()


# --- which files ---


def test_photos_alone_means_the_selected_ones(home, monkeypatch):
    chosen, other = home("Pictures/a.png"), home("Pictures/b.png")
    with pytest.raises(Cant):  # not all the photos on the PC
        do("resize_images files=saari photos")
    monkeypatch.setattr(windows, "selected_files", lambda: [chosen])
    do("resize_images files=ye photos")
    assert [p.name for p in (other.parent / "resized").iterdir()] == ["a.png"]


def test_the_next_step_uses_the_new_files(home):
    old = home("Downloads/a.png")
    do("resize_images files=downloads wali images size=10% ; convert_images format=webp")
    do("find_file description=a photo ; zip_files")
    assert (old.parent / "resized" / "converted" / "a.webp").exists()
    with pytest.raises(Cant):  # but a new sentence doesn't
        do("zip_files")


def test_too_many_files_are_refused(home, monkeypatch):
    monkeypatch.setattr(files, "MOST_FILES", 1)
    home("Downloads/a.png")
    home("Downloads/b.png")
    with pytest.raises(Cant):
        do("zip_files files=downloads wali photos")


# --- zip ---


def test_zip(home):
    first = home("Downloads/a.pdf")
    home("Downloads/b.pdf")
    home("Downloads/c.txt")
    for name in ("Downloads.zip", "Downloads 2.zip"):  # never over an old one
        do("zip_files files=downloads wali pdf")
        with zipfile.ZipFile(first.parent / name) as made:
            assert sorted(made.namelist()) == ["a.pdf", "b.pdf"]


def test_zip_a_folder_by_name(home):
    home("Documents/My project/src/a.txt")
    home("Documents/My project/a.txt")
    do("zip_files files=project folder")
    with zipfile.ZipFile(windows.known_folder("Documents") / "My project.zip") as made:
        assert sorted(made.namelist()) == ["My project/a.txt", "My project/src/a.txt"]
    home("Desktop/project 2/b.txt")
    with pytest.raises(Cant, match="More than one"):
        do("zip_files files=project folder")


# --- tidying and undo ---


def test_tidy_and_back(home, did, tmp_path):
    names = ("a.pdf", "b.png", "c.exe", "d.xyz", "e.lnk", "f.crdownload", "sub/g.pdf")
    paths = [home(f"Downloads/{name}") for name in names]
    root = paths[0].parent
    home("Downloads/Documents/a.pdf").write_text("an older one")
    before = everything(root)
    step = {"action": "clean_folder", "folder": "downloads"}
    assert "4 loose files" in actions.question(step)
    assert everything(root) == before
    actions.run(step)
    after = everything(root)
    assert sorted(after.values()) == sorted(before.values())  # nothing lost
    assert (root / "Documents" / "a 2.pdf").exists() and (root / "Other" / "d.xyz").exists()
    assert all(path.exists() for path in paths[4:])
    do("undo")
    assert everything(root) == before and not (root / "Other").exists()


def test_tidy_refuses_what_it_does_not_know(home, tmp_path):
    actions.SETTINGS["folders"] = {"all": "C:/"}
    for name in ("d drive", "recycle bin", "temp", "all", "windows"):
        with pytest.raises(Cant):
            actions.question({"action": "clean_folder", "folder": name})


def test_undo_goes_back_step_by_step(home, did):
    with pytest.raises(Cant):
        do("undo")
    old = home("Downloads/a.png")
    do("volume_set level=20")
    do("zip_files files=downloads wali photos")
    do("undo")
    do("undo")
    assert did == [
        ("volume", 20),
        ("recycle", old.parent / "a.zip"),
        ("volume", 50),
    ]
    do("open_app app=steam")
    for _ in range(2):  # never quietly undoes something older instead
        with pytest.raises(Cant, match="open_app"):
            do("undo")


# --- modes ---


def test_modes():
    actions.SETTINGS["modes"] = {"Gaming": "open_app app=obs ; buffer_start", "loop": "start_mode"}
    steps = actions.expand(direct("volume_mute ; start_mode mode=gaming mode"))
    assert steps == direct("volume_mute ; open_app app=obs ; buffer_start")
    with pytest.raises(Cant):
        actions.expand(direct("start_mode mode=padhai"))
    for step in actions.expand(direct("start_mode mode=loop")):
        with pytest.raises(Cant):
            actions.check(step)


def test_modes_and_folders_are_settings():
    text = '[modes]\ngaming = "clip_save"\n[folders]\nsem = "D:/sem"'
    config.FILE.write_text(text)
    assert config.load()["modes"] == {"gaming": "clip_save"}
