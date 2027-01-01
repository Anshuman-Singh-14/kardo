import json

import numpy as np
import pytest
from test_app import FakeTalk, it, until, window  # noqa: F401
from test_skills import GOOD, HARMLESS, kardo, make  # noqa: F401

from kardo import app, config, logs
from kardo.problem import Cant
from kardo.super_word import SuperWord

WORD = "alohomora"


@pytest.fixture
def secret(tmp_path):
    made = SuperWord(tmp_path / "s.key")
    made.learn("Alohomora", ["aloha mora", "alohomora", "hello"])
    return made


@pytest.mark.parametrize(
    "said, rest",
    [
        ("alohomora study setup laga", "study setup laga"),
        ("study setup laga alohomora", "study setup laga"),
        ("aloha mora, study setup laga", "study setup laga"),
        ("alohomara study setup laga", "study setup laga"),
        ("alohomora", ""),
    ],
)
def test_the_word_is_taken_out(secret, said, rest):
    assert secret.take(said) == (rest, True)


@pytest.mark.parametrize(
    "said",
    ["study setup laga", "hello study setup laga", "volume 2.5 kar", "study alohomora laga", ""],
)
def test_other_sentences_stay_as_they_are(secret, said):
    assert secret.take(said) == (said, False)


def test_it_is_encrypted_and_comes_back(secret):
    assert b"aloh" not in secret.file.read_bytes()
    again = SuperWord(secret.file)
    assert again.take("alohomora chrome khol") == ("chrome khol", True)
    again.forget()
    assert not secret.file.exists() and SuperWord(secret.file).take(WORD) == (WORD, False)
    secret.file.write_bytes(b"damaged")
    assert SuperWord(secret.file).spellings == []


@pytest.mark.parametrize(
    "word, heard",
    [
        ("open", ["open"] * 3),
        ("अलोहोमोरा", [WORD] * 3),
        (WORD, ["banana", "tractor", "window"]),
        (WORD, [""] * 3),
    ],
)
def test_bad_words_are_refused(tmp_path, word, heard):
    made = SuperWord(tmp_path / "s.key")
    with pytest.raises(Cant):
        made.learn(word, heard)
    assert made.spellings == [] and not made.file.exists()


@pytest.fixture
def room(it, did, monkeypatch):  # noqa: F811
    """say(text, who) is a hands-free command. The next thing heard is the answer, "haan"."""
    worker = it.worker
    worker.talk = FakeTalk("haan")
    monkeypatch.setattr(app, "ANSWER_WITHIN", 0.05)
    owner = worker.people.add("Me", "owner", [np.ones(4)])
    friend = worker.people.add("Riya", "allowed", [-np.ones(4)])
    worker.hands = type("Hands", (), {"is_owner": lambda _, id: id == owner, "stream": None})()
    it.kardo.super.learn(WORD, [WORD] * 3)
    make("study", HARMLESS)

    def say(text, who=owner):
        worker.talk.ears = type("E", (), {"text": staticmethod(lambda _: text)})()
        worker.command(who, None)
        return did

    say.friend, say.worker, say.it, say.did = friend, worker, it, did
    return say


def test_a_spoken_yes_is_not_enough_for_a_new_skill(room):
    assert room("study setup laga") == []
    assert "click Yes on the screen, or say it again with your super word" in " ".join(
        room.worker.talk.said
    )


def test_the_super_word_replaces_the_click(room):
    assert room("alohomora study setup laga") == [("skill", "study setup")]
    assert "new or was changed" in room.worker.talk.said[0]  # it still says what it will do
    assert not room.it.kardo.authority


def test_it_counts_for_one_command(room):
    room("alohomora skills dikhao")
    did = room("study setup laga")
    assert ("skill", "study setup") not in did


def test_it_still_waits_for_a_yes(room):
    room.worker.talk.words = "nahi"
    assert room("alohomora study setup laga") == []


def test_it_does_nothing_for_others(room):
    assert room("alohomora study setup laga", room.friend) == []


def test_the_shortcut_key_has_no_super_word(room, monkeypatch):
    heard = []
    monkeypatch.setattr(
        room.worker.talk,
        "once",
        lambda job: job("alohomora study setup laga", spoken=True),
        raising=False,
    )
    monkeypatch.setattr(room.worker, "post", lambda kind, value: heard.append(str(value)))
    room.worker.listen()
    assert "study setup laga" in heard and not any("aloh" in text for text in heard)
    assert room.did == []


def test_the_word_is_written_nowhere(room):
    shown = []
    room.worker.post = lambda kind, value: shown.append(f"{kind} {value}")
    room("alohomora study setup laga")
    records = logs.load()
    used = [r for r in records if r["event"] == "super_word.used"]
    assert len(used) == 1 and used[0]["data"]["instead_of"] == "click"
    assert any(r["data"].get("super_word") is True for r in records)
    assert any("(super word)" in text for text in shown)
    written = [p.read_bytes().lower() for p in config.PERSONAL.rglob("*") if p.is_file()]
    everything = (
        b"".join(written) + "".join(shown).encode() + json.dumps(records, default=str).encode()
    )
    assert b"alohom" not in everything.lower()


def test_only_the_word(room):
    with pytest.raises(Cant, match="same sentence"):
        room("alohomora")


def test_learning_it_in_the_app(room):
    worker = room.worker
    worker.hands = None
    worker.kardo.super.forget()
    answers = iter(["expelliarmus", "expeliarmus", "expelliarmus"])
    worker._recording = lambda *_, **__: np.zeros(4)
    worker.talk.ears = type("E", (), {"text": staticmethod(lambda _: next(answers))})()
    shown = []
    worker.post = lambda kind, value: shown.append(str(value))
    worker.learn_super("Expelliarmus")
    assert worker.kardo.super.take("expeliarmus chrome khol") == ("chrome khol", True)
    assert not any("expel" in text.lower() for text in shown)


def test_an_approved_skill_needs_no_click(room):
    room("alohomora study setup laga")
    make("study", HARMLESS)
    assert len(room("study setup laga")) == 2


def test_a_skill_that_asks_takes_a_spoken_yes(room):
    make("study", GOOD)
    room("alohomora study setup laga")
    assert len(room("study setup laga")) == 2
