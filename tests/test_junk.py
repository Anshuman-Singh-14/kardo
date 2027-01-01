import os
import time

import pytest

from kardo import brain, config, junk, off_limits
from kardo.actions import direct
from kardo.cli import Kardo

FIND = junk.find  # the real one, before conftest.py replaces it


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """make(path, days) makes a file that was made and changed so long ago."""
    monkeypatch.setattr(junk, "find", FIND)
    monkeypatch.setenv("TEMP", str(tmp_path / "temp"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(junk, "_steam", lambda: [tmp_path / "steam"])
    ages, now = {}, time.time()

    class Info:
        def __init__(self, real, path):
            old = ages.get(os.path.normcase(path), 99) * junk.DAY
            self.st_size, self.st_mtime, self.st_birthtime = (
                real.st_size,
                now - 99 * junk.DAY,
                now - old,
            )

    class Entry:
        def __init__(self, real):
            self.real, self.path = real, real.path

        def stat(self, **_):
            return Info(self.real.stat(), self.path)

        def __getattr__(self, name):
            return getattr(self.real, name)

    class Entries(list):
        __enter__, __exit__ = lambda self: self, lambda *_: None

    lstat, scandir = os.lstat, os.scandir
    fake = type("os", (), {k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
    fake.lstat = staticmethod(lambda path: Info(lstat(path), str(path)))
    fake.scandir = staticmethod(lambda path: Entries(map(Entry, scandir(path))))
    for name in ("rename", "environ"):
        setattr(fake, name, staticmethod(getattr(os, name)) if name == "rename" else os.environ)
    monkeypatch.setattr(junk, "os", fake)

    def make(name, days=99, size=10):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        ages[os.path.normcase(path)] = days
        return path

    return make


def names():
    return sorted(junk_.path.name for junk_ in junk.find())


def test_only_what_is_old_as_a_whole(pc):
    pc("temp/old.tmp", 8)
    pc("temp/new.tmp", 6)
    pc("temp/dead/a/b.txt", 30)
    pc("temp/alive/a.txt", 30)
    pc("temp/alive/deep/b.txt", 1)  # an unpacked file: changed long ago, made yesterday
    pc("local/CrashDumps/game.dmp", 9)
    pc("local/D3DSCache/used/x", 20)
    pc("local/D3DSCache/unused/x", 40)
    assert names() == ["dead", "game.dmp", "old.tmp", "unused"]


def test_only_games_that_are_gone(pc, tmp_path, monkeypatch):
    pc("steam/steamapps/appmanifest_10.acf")
    for app in ("10", "20", "0", "other"):
        pc(f"steam/steamapps/shadercache/{app}/x")
    assert names() == ["20"]


def test_off_limits_is_never_junk(pc, tmp_path):
    pc("temp/mine/keep.txt")
    pc("temp/junk/x")
    off_limits.add(tmp_path / "temp" / "mine" / "keep.txt")
    assert names() == ["junk"]


@pytest.fixture
def kardo(monkeypatch):
    it = Kardo(config.load())
    it.asked, it.told, it.yes = [], [], True
    it.sure = lambda text: it.asked.append(text) or it.yes
    it.tell = it.told.append
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    yield it
    it.loom.close()


def test_it_asks_and_only_moves_what_it_showed(pc, kardo, did, tmp_path):
    old = pc("temp/old.tmp", size=3 * 1024**2)
    kardo.yes = False
    assert not kardo.handle("junk saaf kar do") and did == []
    assert (
        "Move 3 MB of junk" in kardo.asked[0] and "3 MB of temp files, 1 things" in kardo.asked[0]
    )
    kardo.sure = lambda _: pc("temp/later.tmp")  # appears after the question
    assert kardo.handle("junk saaf kar do")
    assert did == [("recycle", old)] and "Moved 3 MB" in kardo.told[-1]


def test_what_is_in_use_stays(pc, kardo, did):
    free, used = pc("temp/free/x"), pc("temp/used/x")
    with open(used, "rb"):
        assert kardo.handle("temp files saaf karo")
    assert did == [("recycle", free.parent)] and "1 are in use" in kardo.told[-1]
    assert used.exists() and free.exists() and not list(used.parent.parent.glob("*.kardo"))


def test_no_junk(pc, kardo):
    assert not kardo.handle("clean junk") and "no junk" in kardo.told[-1]


def test_emptying_the_bin_always_asks(kardo, did):
    kardo.yes = False
    assert not kardo.handle("recycle bin khali kar do") and did == []
    assert "all 3 things" in kardo.asked[0] and "5.0 GB" in kardo.asked[0]
    assert "can't be undone" in kardo.asked[0]
    kardo.yes = True
    assert not kardo.handle("recycle bin khali karo", guest="Riya") and did == []
    assert kardo.handle("recycle bin khali karo") and did == [("empty",)]


@pytest.mark.parametrize(
    "said",
    ["junk mat saaf kar", "recycle bin khali mat kar", "recycle bin khol", "downloads saaf kar"],
)
def test_other_sentences(said):
    assert junk.understand(said) is None
