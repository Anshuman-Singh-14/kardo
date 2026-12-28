"""Talking, with made-up sound. No microphone, no speech model and no computer voice."""

import queue

import earshot
import numpy as np
import pytest
import sounddevice

from kardo import brain, config, voice
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.problem import Cant

RATE = 16_000
SPEECH = np.random.default_rng(1).normal(0, 0.2, RATE).astype("float32")
QUIET = np.zeros(RATE, dtype="float32")


class Mic:
    """Gives its sound at once, in the same pieces as a real one."""

    def __init__(self, *parts):
        self.sound, self.closed = np.concatenate(parts), False

    def open(self, on_sound, device, block):
        for start in range(0, len(self.sound), block):
            on_sound(self.sound[start : start + block])
        return self

    def close(self):
        self.closed = True


@pytest.fixture
def ears(monkeypatch):
    monkeypatch.setattr(voice.winsound, "Beep", lambda *_: None)

    def make(*parts):
        ears = voice.Ears.__new__(voice.Ears)
        ears.mic, ears.used = None, Mic(*parts)
        monkeypatch.setattr(earshot, "open_microphone", ears.used.open)
        return ears

    return make


def test_listening_ends_when_you_stop(ears):
    heard = ears(QUIET[:4000], SPEECH, *[QUIET] * 9)
    sound = heard.listen(queue.Queue())
    assert 2 < len(sound) / RATE < 3.5
    assert heard.used.closed


def test_silence_is_nothing(ears):
    heard = ears(*[QUIET] * 9)
    assert heard.listen(queue.Queue()) is None
    assert heard.used.closed


def test_the_microphone_is_closed_after_a_problem(ears, monkeypatch):
    heard = ears(SPEECH)
    monkeypatch.setattr(earshot.Sentence, "hear", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        heard.listen(queue.Queue())
    assert heard.used.closed


@pytest.mark.parametrize("text", ["Haan.", "yes", "Haan, kar do", "Ha!"])
def test_yes(text):
    assert voice.is_yes(text)


@pytest.mark.parametrize(
    "text", ["", "nahi", "haan nahi", "no", "yes no", "mat kar", "haan ruk", "yesterday"]
)
def test_everything_else_is_no(text):
    assert not voice.is_yes(text)


def test_tidy():
    assert voice.tidy(" Clip kar le. ") == "clip kar le"
    assert voice.tidy("Volume 2.5, kar do?") == "volume 2.5 kar do"
    assert not voice.tidy("/shutdown").startswith("/")


def test_keys():
    assert voice.key_codes("Ctrl + Alt + K") == (3, ord("K"))
    assert voice.key_codes("f8") == (0, 0x77)
    for bad in ("k", "space", "ctrl+", "ctrl+foo", "foo+k", ""):
        with pytest.raises(Cant):
            voice.key_codes(bad)


class Said:
    """Ears that hear the given sentences, one after the other."""

    def __init__(self, *texts):
        self.texts = list(texts)

    def listen(self, _):
        return self.texts.pop(0)

    def text(self, sound):
        return voice.tidy(sound)


@pytest.mark.parametrize("answer, works", [("Haan.", True), ("Nahi.", False), (None, False)])
def test_risky_ones_need_a_spoken_yes(did, monkeypatch, answer, works):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("shutdown"))
    kardo = Kardo(config.load())
    talk = voice.Talk(Said(answer), voice.Mouth(False), queue.Queue())
    kardo.sure, kardo.tell = talk.sure, talk.tell
    assert kardo.handle("pc band kar") is works
    assert did == ([("power", "shutdown")] if works else [])
    kardo.loom.close()


def test_paths_are_not_read_out():
    said = []
    mouth = voice.Mouth(False)
    mouth.voice = type("Voice", (), {"Speak": lambda _, text, flags: said.append(text.strip())})()
    mouth.say("Saved C:\\Users\\x\\a.png\nmore")
    mouth.say("C:\\x")
    assert said == ["Saved"]


def test_choosing_a_microphone(monkeypatch):
    systems = [
        {"name": "MME", "default_input_device": 0},
        {"name": "Windows WASAPI", "default_input_device": 1},
    ]
    names = [("Headset Mi", 0, 1), ("Headset Mic", 1, 1), ("Mic Array", 1, 2), ("Speaker", 1, 0)]
    devices = [{"name": n, "hostapi": h, "max_input_channels": c} for n, h, c in names]
    monkeypatch.setattr(sounddevice, "query_hostapis", lambda: systems)
    monkeypatch.setattr(
        sounddevice, "query_devices", lambda i=None: devices if i is None else devices[i]
    )
    assert voice.find_mic("") == "Headset Mic, Windows WASAPI"
    assert voice.find_mic("array") == "Mic Array, Windows WASAPI"
    with pytest.raises(Cant, match="Mic Array"):
        voice.find_mic("speaker")


def test_a_missing_speech_model_is_explained(tmp_path):
    with pytest.raises(Cant, match="speech model"):
        voice.Ears(tmp_path)
