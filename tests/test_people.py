"""Voices and hands-free, with made-up prints instead of real voices."""

import json
import wave
from datetime import datetime, timedelta

import earshot
import numpy as np
import pytest

from kardo import brain, config, handsfree, people
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.handsfree import HandsFree, Wake
from kardo.people import ALLOWED, IGNORED, KEEP, OWNER, People
from kardo.problem import Cant


def voice(number, noise=0.0, seed=0):
    """A print. Different numbers are different voices, noise makes the same one less alike."""
    base = np.eye(8)[number]
    other = np.random.default_rng(seed).normal(0, 1, 8)
    return people._unit(base + noise * people._unit(other))


@pytest.fixture
def known(tmp_path):
    known = People(tmp_path / "people.json")
    known.add("Me", OWNER, [voice(0), voice(0, 0.2)])
    return known


def test_the_owner_is_recognised_and_the_profile_grows(known):
    for seed in range(KEEP + 5):
        assert known.who(voice(0, 0.3, seed), 3) == known.owner
    me = known.all[known.owner]
    assert len(me["learned"]) == KEEP and len(me["recorded"]) == 2 and me["times"] == KEEP + 5


def test_a_stranger_gets_one_ignored_profile(known):
    first = known.who(voice(3), 3)
    assert known.all[first]["role"] == IGNORED and known.all[first]["name"] == "Person 2"
    assert known.who(voice(3, 0.2), 3) == first
    assert len(known.all) == 2


def test_a_short_sound_makes_no_profile(known):
    assert known.who(voice(3), 0.5) is None and len(known.all) == 1


def test_not_sure_means_nobody_and_learns_nothing(known):
    between = people._unit(voice(0) * 0.52 + voice(3) * 0.85)
    assert known.who(between, 3) is None
    known.add("Twin", ALLOWED, [people._unit(voice(0) + 0.1 * voice(4))])
    assert known.who(voice(0), 3) is None  # like two people
    assert known.all[known.owner]["learned"] == []


def test_each_person_has_their_own_limit(known):
    alike = known.add("A", ALLOWED, [voice(5, 0.1, n) for n in range(5)])
    varied = known.add("B", ALLOWED, [voice(6, 1.3, n) for n in range(5)])
    assert known.limit(alike) == people.HIGHEST
    assert people.LOWEST <= known.limit(varied) < people.HIGHEST


def test_roles_names_and_merging(known):
    other = known.who(voice(3), 3)
    known.set_role(other, ALLOWED)
    known.rename(other, " Riya ")
    known.rename(other, " ")
    again = People(known.file)
    assert again.all[other]["name"] == "Riya" and again.all[other]["role"] == ALLOWED
    with pytest.raises(Cant):
        known.set_role(known.owner, IGNORED)
    known.merge(other, known.owner)
    assert list(known.all) == [known.owner] and len(known.all[known.owner]["recorded"]) == 3


def test_a_damaged_file_is_not_overwritten(tmp_path):
    file = tmp_path / "people.json"
    for text in ("{", '{"1": {"name": "x"}}', "[1]"):
        file.write_text(text)
        with pytest.raises(Cant):
            People(file)
        assert file.read_text() == text


def test_a_damaged_download_is_thrown_away(tmp_path, monkeypatch):
    class Page:
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda *_: None  # noqa: E731
        read = lambda _: b"not a model"  # noqa: E731

    monkeypatch.setattr(people, "urlopen", lambda *_, **__: Page())
    with pytest.raises(Cant):
        people.download(tmp_path)
    assert not (tmp_path / people.MODEL).exists()


def test_the_wake_word_must_be_heard_again(tmp_path, monkeypatch):
    class Word:
        def __init__(self, spellings):
            pass

        def is_in(self, recording):
            return bool(recording.any())

    good, bad = np.ones(10), np.zeros(10)
    monkeypatch.setattr(earshot, "WakeWord", Word)
    monkeypatch.setattr(earshot, "learn", lambda *_: ["A B"])
    wake = Wake(tmp_path / "wake.json")
    with pytest.raises(Cant, match="two words"):
        wake.learn("1", "kardo", [good] * 6, [])
    with pytest.raises(Cant, match="2 of 6"):
        wake.learn("1", "oye kardo", [good, good, bad, bad, bad, bad], [])
    assert wake.all() == []
    assert wake.learn("1", "Oye kardo!", [good] * 6, []) == 6
    wake.learn("2", "oye kardo", [good] * 6, [])
    assert set(Wake(wake.file).spellings) == {"1", "2"}
    wake.learn("1", "hey computer", [good] * 6, [])  # the others must say the new one too
    assert set(wake.spellings) == {"1"} and wake.phrase == "hey computer"


def test_only_people_with_permission_get_through(known, tmp_path, monkeypatch):
    monkeypatch.setattr(handsfree.winsound, "Beep", lambda *_: None)
    shown, now = [], {}
    hands = HandsFree(
        Wake(tmp_path / "w"), known, lambda _: now["print"], "mic", lambda *a: shown.append(a)
    )
    second = np.ones(16_000, "float32")
    now["print"] = voice(0)
    assert hands.recognise(second) == known.owner and hands.is_owner(known.owner)
    now["print"] = voice(3)
    assert hands.recognise(second) is None and shown[-1] == ("ignored", "Person 2")
    known.set_role("2", ALLOWED)
    assert hands.recognise(second) == "2" and not hands.is_owner("2")


def test_hands_free_needs_an_owner(tmp_path):
    hands = HandsFree(Wake(tmp_path / "w"), People(tmp_path / "p"), None, "mic", None)
    with pytest.raises(Cant):
        hands.start()


def test_a_guest_can_do_nothing_risky(did, monkeypatch):
    kardo = Kardo(config.load())
    kardo.sure = lambda _: True
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up ; shutdown"))
    assert not kardo.handle("awaaz badha aur pc band kar", guest="Riya")
    assert did == []  # the harmless first step doesn't run either
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    assert kardo.handle("awaaz badha", guest="Riya")
    assert did == [("volume", 60)] and kardo.memory.data["used"] == {}
    kardo.loom.close()


def test_prints_are_all_that_is_saved(known):
    saved = json.loads(known.file.read_text())
    assert all(len(p) == 8 for p in saved["1"]["recorded"])


def test_a_stranger_is_kept_for_two_days_with_a_recording(known, tmp_path, monkeypatch):
    monkeypatch.setattr(handsfree.winsound, "Beep", lambda *_: None)
    now = {"print": voice(3)}
    hands = HandsFree(Wake(tmp_path / "w"), known, lambda _: now["print"], "mic", lambda *_: None)
    assert hands.recognise(np.ones(20 * 16_000, "float32")) is None
    with wave.open(str(known.clip("2"))) as file:
        assert file.getnframes() == people.CLIP * 16_000
    known.expire(datetime.now() + timedelta(days=1, hours=23))
    assert "2" in known.all and known.clip("2").exists()
    known.expire(datetime.now() + timedelta(days=2, minutes=1))
    assert set(known.all) == {known.owner} and not known.clip("2").exists()
    now["print"] = voice(0)
    assert hands.recognise(np.ones(16_000, "float32")) == known.owner
    assert list(known.clip("1").parent.iterdir()) == []  # people you know are never recorded


@pytest.mark.parametrize(
    "save",
    [
        lambda p: p.rename("2", "Riya"),
        lambda p: p.set_role("2", ALLOWED),
        lambda p: p.set_role("2", IGNORED),
        lambda p: p.record("2", [voice(3)]),
    ],
)
def test_saving_a_stranger_keeps_the_profile_and_not_the_recording(known, save):
    known.who(voice(3), 3.0)
    known.keep_clip("2", np.ones(16_000, "float32"))
    assert known.clip("2").exists()
    save(known)
    assert not known.clip("2").exists()
    known.expire(datetime.now() + timedelta(days=99))
    assert "2" in People(known.file).all


def test_a_recording_goes_with_its_person(known):
    for number, job in ((3, known.remove), (4, lambda id: known.merge(id, known.owner))):
        id = known.who(voice(number), 3.0)
        known.keep_clip(id, np.ones(16_000, "float32"))
        job(id)
        assert not known.clip(id).exists()
    known.clip("9").write_bytes(b"left behind")
    known.expire(datetime.now())
    assert not known.clip("9").exists()


def test_the_voice_from_far_is_kept_apart(known):
    me = known.owner
    assert known.who(voice(5), 0.5) is None
    known.record_far(me, voice(5))
    assert People(known.file).who(voice(5, 0.3), 3) == me and known.who(voice(0, 0.3), 3) == me
    learned = len(known.all[me]["learned"])
    assert known.who(voice(5), 3) == me
    assert len(known.all[me]["learned"]) == learned  # the near profile doesn't drift
    assert known.who(voice(6), 3) != me


def test_the_wake_word_from_far_is_added(tmp_path, monkeypatch):
    wake = Wake(tmp_path / "wake.json")
    wake.spellings["1"] = ["a", "b"]
    monkeypatch.setattr(earshot, "learn", lambda *_: ["b", "c"])
    wake.learn_far("1", [np.ones(9)], [np.ones(9)])
    assert Wake(wake.file).spellings == {"1": ["a", "b", "c"]}
