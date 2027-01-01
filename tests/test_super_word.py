"""The super word. Made-up sounds stand in for words. The first sample says whose voice it is."""

import json

import numpy as np
import pytest
from test_app import FakeTalk, it, until, window  # noqa: F401
from test_skills import GOOD, HARMLESS, kardo, make  # noqa: F401

from kardo import app, config, logs
from kardo.people import RATE
from kardo.problem import Cant
from kardo.super_word import SuperWord, distance, shape

WORD, OTHER = (300, 900, 2500, 500, 1500), (2000, 400, 600, 3000, 350)
ME, FRIEND = np.array([1.0, 0, 0, 0]), np.array([0, 1.0, 0, 0])


def sound(tones=WORD, slow=1.0, who=0.001, noise=0.0005):
    """Five tones, with silence around them like in a recording."""
    parts = []
    for tone in tones:
        at = np.arange(int(0.18 * slow * RATE)) / RATE
        parts.append(sum(np.sin(2 * np.pi * tone * n * at) / n for n in (1, 2, 3)) * 0.2)
    quiet = np.zeros(RATE // 2)
    whole = np.concatenate([quiet, *parts, quiet])
    whole += np.random.default_rng(1).normal(0, noise, len(whole))
    whole[0] = who
    return whole.astype("float32")


def printer(heard):
    return ME if heard[0] > 0 else FRIEND


def groups(*slow):
    return [[sound(slow=s) for s in slow or (1, 1.1, 0.9)]] * 2


@pytest.fixture
def secret(tmp_path):
    made = SuperWord(tmp_path / "s.key")
    made.learn(groups(), printer, ["aloha mora", "alohomora", "haan"])
    return made


def test_shapes():
    assert distance(shape(sound()), shape(sound())) < 0.01
    assert distance(shape(sound()), shape(sound(slow=1.3) * 0.1)) < 1.5
    assert distance(shape(sound()), shape(sound(OTHER))) > 3
    assert len(shape(np.zeros(RATE))) == len(shape(np.zeros(3))) == 0


def test_only_the_word_in_my_voice(secret):
    assert secret.is_it(sound(slow=1.2), printer)
    assert not secret.is_it(sound(OTHER), printer)
    assert not secret.is_it(sound(who=-0.001), printer)
    assert not secret.is_it(sound(WORD + OTHER), printer)
    assert not secret.is_it(sound(WORD[:2]), printer)
    assert not secret.is_it(np.zeros(RATE, "float32"), printer)


def test_it_is_encrypted_and_comes_back(secret):
    assert b"aloh" not in secret.file.read_bytes()
    again = SuperWord(secret.file)
    assert again and again.is_it(sound(), printer)
    again.forget()
    assert not secret.file.exists() and not SuperWord(secret.file)
    assert not again.is_it(sound(), printer)
    secret.file.write_bytes(b"damaged")
    assert not SuperWord(secret.file)


@pytest.mark.parametrize(
    "recordings, why",
    [
        ([sound(), sound(OTHER), sound(OTHER[::-1])], "different"),
        ([sound(WORD[:2])] * 3, "short"),
        ([sound(WORD * 4)] * 3, "long"),
    ],
)
def test_bad_recordings_are_refused(tmp_path, recordings, why):
    made = SuperWord(tmp_path / "s.key")
    with pytest.raises(Cant, match=why):
        made.learn([groups()[0], recordings], printer, [])
    assert not made and not made.file.exists()


@pytest.mark.parametrize(
    "said, rest",
    [
        ("alohomora study setup laga", "study setup laga"),
        ("study setup laga aloha mora", "study setup laga"),
        ("alohomara, study setup laga", "study setup laga"),
        ("alohomora", ""),
        ("haan study setup laga", "haan study setup laga"),
        ("volume 2.5 kar", "volume 2.5 kar"),
        ("", ""),
    ],
)
def test_it_is_hidden_in_a_sentence(secret, said, rest):
    assert secret.hide(said) == rest


class Room(FakeTalk):
    """say(text) is a hands-free command. Then it hears the sounds in `next`, one by one."""

    def __init__(self):
        super().__init__("")
        self.next, self.click = [], None

    def listen(self, _):
        if not self.next:
            return None
        return self.next.pop(0)

    def text(self, heard):
        return heard if isinstance(heard, str) else "nahi" if heard[0] == 0.5 else "kuch"


NO = sound(OTHER, who=0.5)


@pytest.fixture
def room(it, did, monkeypatch):  # noqa: F811
    worker = it.worker
    worker.talk = Room()
    monkeypatch.setattr(app, "ANSWER_WITHIN", 0.05)
    owner = worker.people.add("Me", "owner", [np.ones(4)])
    friend = worker.people.add("Riya", "allowed", [-np.ones(4)])
    worker.hands = type("Hands", (), {"stream": None, "printer": staticmethod(printer)})()
    worker.hands.is_owner = lambda id: id == owner
    it.kardo.super.learn(groups(), printer, ["alohomora"])
    make("study", HARMLESS)

    def say(text, *heard, who=owner):
        worker.talk.next = list(heard)
        worker.command(who, text)
        return did

    say.friend, say.worker, say.it, say.did = friend, worker, it, did
    return say


DONE = [("skill", "study setup")]


def test_twice_replaces_the_click(room):
    assert room("study setup laga", sound(), sound(slow=1.1)) == DONE
    said = room.worker.talk.said
    assert "new or was changed" in said[0] and "or say your super word" in said[0]
    assert "Once more." in said


@pytest.mark.parametrize(
    "heard",
    [
        [sound()],
        [sound(), NO],
        [sound(OTHER), sound(OTHER), sound()],
        [sound(), sound(OTHER), sound(OTHER)],
        [sound(who=-0.001)] * 3,
        [],
    ],
)
def test_less_than_twice_does_not(room, heard):
    assert room("study setup laga", *heard) == []


def test_one_mistake_is_allowed(room):
    assert room("study setup laga", sound(), sound(OTHER), sound()) == DONE


def test_a_click_still_works_while_it_listens(room):
    worker, listen = room.worker, room.worker.talk.listen

    def click(presses):
        worker.click(True)
        return listen(presses)

    worker.talk.listen = click
    assert room("study setup laga") == DONE


def test_it_does_nothing_for_others(room):
    assert room("study setup laga", sound(), sound(), who=room.friend) == []


def test_it_counts_for_one_question(room):
    room("study setup laga", sound(), sound())
    make("study", script="exit 1")
    assert room("study setup laga") == DONE


def test_in_the_sentence_it_has_no_power(room):
    assert room("alohomora study setup laga") == []
    with pytest.raises(Cant, match="first"):
        room("alohomora")


def test_the_shortcut_key_has_no_super_word(room, monkeypatch):
    talk = room.worker.talk
    talk.next = [sound(), sound()]
    monkeypatch.setattr(
        talk, "once", lambda job: job("study setup laga", spoken=True), raising=False
    )
    room.worker.listen()
    assert room.did == [] and len(talk.next) == 2
    assert "click Yes on the screen" in " ".join(talk.said)


def test_the_logs_say_it_was_used_but_not_the_word(room):
    shown = []
    room.worker.post = lambda kind, value: shown.append(f"{kind} {value}")
    room("alohomora study setup laga", sound(), sound())
    records = logs.load()
    used = [r for r in records if r["event"] == "super_word.used"]
    assert len(used) == 1 and used[0]["data"]["instead_of"] == "click"
    assert any(r["data"].get("super_word") is True for r in records)
    written = [p.read_bytes().lower() for p in config.PERSONAL.rglob("*") if p.is_file()]
    everything = b"".join(written) + "".join(shown).encode()
    everything += json.dumps(records, default=str).encode()
    assert b"alohom" not in everything.lower()


def test_learning_it_in_the_app(room, monkeypatch):
    worker = room.worker
    worker.hands = None
    worker.kardo.super.forget()
    monkeypatch.setattr(app, "WALK", 0.01)
    monkeypatch.setattr(app, "Printer", lambda _: lambda heard: np.ones(4) / 2)
    learned = []
    monkeypatch.setattr(worker.wake, "learn_far", lambda *all: learned.append(all))
    worker.talk.next = [sound()] * 11  # 3 from near, then 2 sentences, 3 wake words and 3 more
    worker.talk.text = lambda _: "alohomora"
    shown = []
    worker.post = lambda kind, value: shown.append(str(value))
    worker.learn_super()
    assert worker.kardo.super and worker.talk.next == [] and len(learned) == 1
    assert "far" in worker.people.all[worker.people.owner]
    assert any("bed" in text for text in shown) and not any("aloh" in text for text in shown)


def test_somebody_else_cannot_record_it(room, monkeypatch):
    worker = room.worker
    worker.hands = None
    worker.kardo.super.forget()
    monkeypatch.setattr(app, "Printer", lambda _: lambda heard: -np.ones(4) / 2)
    worker.talk.next = [sound()] * 11
    with pytest.raises(Cant, match="sound like you"):
        worker.learn_super()
    assert not worker.kardo.super


def test_an_approved_skill_needs_no_click(room):
    room("study setup laga", sound(), sound())
    assert len(room("study setup laga")) == 2


def test_a_skill_that_asks_takes_a_spoken_yes(room):
    make("study", GOOD)
    room("study setup laga", sound(), sound())
    room.worker.talk.words = "haan"
    assert len(room("study setup laga")) == 2
