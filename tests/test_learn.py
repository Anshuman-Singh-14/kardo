"""Learning from corrections. personal/ is a temporary folder here."""

import pytest

from kardo import brain, config
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.learn import Memory
from kardo.problem import Cant


@pytest.fixture
def memory(tmp_path):
    (tmp_path / "bolchaal").mkdir()
    return Memory(tmp_path / "learned.json", str(tmp_path / "bolchaal"))


def test_a_correction_works_at_once_and_after_a_restart(memory):
    memory.teach("kisriya laga", "kesariya laga", direct("music_play what=kesariya"))
    for m in (memory, Memory(memory.file)):
        assert m.repair("Kisriya laga") == "kesariya laga"
        assert m.answer("Kesariya, laga!") == direct("music_play what=kesariya")
        assert m.answer("something else") is None


def test_a_word_is_repaired_after_two_corrections(memory):
    memory.teach("kisriya laga", "kesariya laga", direct("music_play what=kesariya"))
    assert memory.repair("yt pe kisriya chala") == "yt pe kisriya chala"
    memory.teach("kisriya baja de", "kesariya baja de", direct("music_play what=kesariya"))
    assert memory.repair("yt pe Kisriya chala") == "yt pe kesariya chala"


def test_a_word_you_use_is_never_repaired(memory):
    for end in ("a", "b"):
        memory.teach(f"band {end}", f"bana {end}", direct("clip_save"))
    memory.used("wifi band kar", direct("wifi_off"))
    assert memory.repair("pc band kar") == "pc band kar"


def test_details_must_be_in_the_sentence(memory):
    for said, short in (("gaana laga", "music_play what=kesariya"), ("...", "clip_save")):
        with pytest.raises(Cant):
            memory.teach("x", said, direct(short))
    assert not memory.file.exists()


def test_examples_for_bolchaal(memory, tmp_path):
    memory.used("clip maar", direct("clip_save"))
    memory.used("steam khol", direct("open_app app=steam"))
    memory.used("clip maar", direct("clip_save"))
    memory.teach("x", "chrome aur obs chhod ke band", direct("close_all_except apps=chrome, obs"))
    text = (tmp_path / "bolchaal/personal/learned.txt").read_text(encoding="utf-8")
    assert "[clip_save]\nclip maar" in text and "steam" not in text  # said only once
    assert "[close_all_except apps=chrome, obs]\nchrome aur obs chhod ke band" in text


def test_a_damaged_file_is_not_overwritten(tmp_path):
    file = tmp_path / "learned.json"
    file.write_text('{"answers": ')
    with pytest.raises(Cant):
        Memory(file)
    assert file.read_text() == '{"answers": '


def test_kardo_uses_and_fills_it(did, monkeypatch):
    kardo = Kardo(config.load())
    records = []
    kardo.finished = records.append
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_down"))
    assert kardo.handle("awaaz bdha", spoken=True)
    assert "awaaz bdha" in kardo.memory.data["used"] and records[0]["steps"][0]["action"]
    monkeypatch.setattr(brain, "ask", lambda *_: direct("undo"))
    kardo.handle("undo")  # so it was wrong
    assert kardo.memory.data["used"] == {}
    kardo.memory.teach("awaaz bdha", "awaaz badha", direct("volume_up"))
    monkeypatch.setattr(brain, "ask", lambda *_: pytest.fail("asked the model"))
    did.clear()
    assert kardo.handle("awaaz bdha", spoken=True)
    assert did == [("volume", 60)]
    kardo.loom.close()


def test_taught_risky_commands_still_ask(did, monkeypatch):
    kardo = Kardo(config.load())
    kardo.memory.teach("", "chal so ja", direct("shutdown"))
    kardo.sure = lambda _: False
    assert not kardo.handle("chal so ja") and did == []
    kardo.loom.close()


def test_practice_mode_learns_nothing(monkeypatch):
    kardo = Kardo(config.load(), dry=True)
    monkeypatch.setattr(brain, "ask", lambda *_: direct("clip_save"))
    kardo.handle("clip")
    assert not kardo.memory.file.exists()
    kardo.loom.close()
