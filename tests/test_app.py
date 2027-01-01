"""The app, with a hidden window. No icon, no microphone and no model."""

import gc
import queue
import time
import tkinter as tk

import numpy as np
import pytest
from test_skills import HARMLESS, make

from kardo import app, brain, config
from kardo.actions import direct
from kardo.cli import Kardo


@pytest.fixture(scope="module")
def window():
    root = tk.Tk()  # only one, because Tk sometimes fails when many are opened in a row
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def it(monkeypatch, window):
    root = window
    kardo = Kardo(config.load())
    made = app.App(root, kardo)
    monkeypatch.setattr(made.worker, "prepare", lambda: None)
    yield made
    if made.worker.is_alive():
        made.worker.stopped = True
        made.worker.join(5)
    kardo.loom.close()
    for number in root.tk.call("after", "info"):
        root.after_cancel(number)
    for child in root.winfo_children():
        child.destroy()
    del made
    gc.collect()  # here, because Tk's variables must not be cleaned up by another thread


def until(it, ready):
    for _ in range(200):
        it.root.update()
        if ready():
            return
        time.sleep(0.02)
    pytest.fail("nothing happened")


def texts(it):
    return [it.list.item(row, "values") for row in it.list.get_children()]


def test_typing_does_it_and_shows_it(it, did, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    it.worker.start()
    it.entry.insert(0, "awaaz badha")
    it.send()
    until(it, lambda: texts(it))
    assert did == [("volume", 60)]
    assert texts(it) == [("awaaz badha", "volume_up", "Volume 60%")]
    assert it.popup.text.cget("text") == "Volume 60%"


@pytest.mark.parametrize("yes", [True, False])
def test_risky_ones_wait_for_a_click(it, did, monkeypatch, yes):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("shutdown"))
    it.worker.start()
    it.worker.typed("pc band kar")
    until(it, lambda: it.popup.yes_no.winfo_manager())
    assert did == []
    it.worker.click(yes)
    until(it, lambda: texts(it))
    assert did == ([("power", "shutdown")] if yes else [])


def test_no_click_is_a_no(it, did, monkeypatch):
    monkeypatch.setattr(app, "ANSWER_WITHIN", 0.05)
    assert it.worker.sure("Turn the PC off now?") is False


def test_a_crash_does_not_end_the_worker(it, did, monkeypatch):
    it.worker.start()
    it.worker.jobs.put(lambda: 1 / 0)
    monkeypatch.setattr(brain, "ask", lambda *_: direct("clip_save"))
    it.worker.typed("clip")
    until(it, lambda: texts(it))
    assert did == [("clip",)]


def test_practice_mode(it, did, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("shutdown"))
    it.practice.set(True)
    it.set_practice()
    it.worker.start()
    it.worker.typed("pc band kar")
    until(it, lambda: texts(it))
    assert did == [] and "Would do: shutdown" in it.popup.text.cget("text")


def test_fixing(it, monkeypatch):
    warnings = []
    monkeypatch.setattr(app.messagebox, "showwarning", lambda *a, **_: warnings.append(a[1]))
    steps = direct("clip_save")
    record = {"heard": "kisriya laga", "text": "kisriya laga", "steps": steps}
    fix = app.Fix(it, record)
    fix.said.set("yt pe kesariya laga")
    fix.does.set("music_play what= where=yt ; explode")
    fix.save()
    assert len(warnings) == 1 and len(it.kardo.memory) == 0
    fix.does.set("music_play what=kesariya where=")
    fix.save()
    assert it.kardo.memory.answer("yt pe kesariya laga") == direct("music_play what=kesariya")
    assert it.kardo.memory.repair("kisriya laga") == "yt pe kesariya laga"
    assert it.count.cget("text").startswith("1 ")


def test_every_action_can_be_picked():
    forms = [app.Fix.form(name) for name in app.actions.ACTIONS]
    assert "music_play what= where=" in forms and "clip_save duration=" in forms


def test_the_settings_example_is_right():
    lines = app.SETTINGS_TEXT.splitlines()[3:]
    config.FILE.write_text("\n".join(line.removeprefix("# ") for line in lines))
    assert config.load()["modes"]["gaming"]


def test_connecting_gemini(it, monkeypatch):
    monkeypatch.setattr(it.kardo.gemini, "_call", lambda *_: {})
    it.worker.start()
    box = app.Connect(it)
    box.key.insert(0, "made-up-key")
    box.connect()
    until(it, lambda: it.gemini.cget("text") == "Gemini: on")
    assert box.key.get() == "" and it.kardo.gemini.key == "made-up-key"
    box.remove()
    assert it.gemini.cget("text") == "Connect Gemini"


class FakeTalk:
    """Talking, without a microphone or a speech model."""

    def __init__(self, text):
        self.ears = self.mouth = self
        self.words, self.mic = text, "mic"
        self.said = []

    def listen(self, _):
        return np.ones(16_000, "float32")

    def text(self, _):
        return self.words

    def hear(self):
        return self.words

    def say(self, text):
        self.said.append(text)


def test_hands_free_commands(it, did, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    worker = it.worker
    worker.talk = FakeTalk("awaaz badha")
    me = worker.people.add("Me", "owner", [np.ones(4)])
    friend = worker.people.add("Riya", "allowed", [np.ones(4)])
    heard = [(me, None), (friend, None)]

    class Hands:
        stream = True
        is_owner = staticmethod(lambda id: id == me)
        fresh = staticmethod(lambda: None)
        step = staticmethod(lambda: heard.pop(0) if heard else None)

    worker.hands = Hands()
    worker.start()
    until(it, lambda: len(texts(it)) == 2)
    assert [row[0] for row in texts(it)] == ["Riya: awaaz badha", "awaaz badha"]
    assert worker.talk.said == ["Volume 60%", "Volume 60%"]


def test_recording_the_owner(it, monkeypatch):
    worker = it.worker
    worker.talk = FakeTalk("")
    monkeypatch.setattr(app, "Printer", lambda _: lambda sound: np.ones(4) / 2)
    monkeypatch.setattr(worker.wake, "learn", lambda *_: 6)
    turned = []
    monkeypatch.setattr(worker, "set_hands_free", turned.append)
    worker.start()
    record = app.Record(app.Voices(it), None)
    for number in range(len(app.READ) + app.TIMES):
        record.record()
        until(it, lambda n=number: len(record.read) + len(record.wakes) == n + 1)
    until(it, lambda: worker.people.owner)
    until(it, lambda: record.button.cget("text") == "Close")
    assert len(worker.people.all["1"]["recorded"]) == 6 and turned == [True]


def test_hands_free_without_a_voice_opens_the_voices(it):
    it.hands_free.set(True)
    it.set_hands()
    assert not it.hands_free.get()
    assert any(w.title() == "Voices" for w in it.root.winfo_children() if hasattr(w, "title"))


def titles(it):
    return [w.title() for w in it.root.winfo_children() if hasattr(w, "title")]


@pytest.fixture
def renaming(it, monkeypatch):
    """An owner who can talk. learned has what the new wake word was learned from."""
    worker, learned = it.worker, []
    worker.talk = FakeTalk("haan")
    worker.presses = queue.Queue()
    worker.people.add("Me", "owner", [np.ones(4)])

    def learn(id, phrase, wakes, ordinary):
        learned.append((id, phrase, len(wakes), len(ordinary)))
        worker.wake.phrase = phrase
        return 6

    monkeypatch.setattr(worker.wake, "learn", learn)
    return worker, learned


def test_a_new_name_by_voice(it, renaming):
    worker, learned = renaming
    worker.spoken = True
    assert it.kardo.handle("aaj se tera naam saber hai", spoken=True)
    assert learned == [("1", "oye saber", 6, 1)]
    assert worker.talk.said[0].startswith("Should I change my wake word to oye saber?")
    assert "say oye saber" in worker.talk.said[-1] and "Hands-free is off" in worker.talk.said[-1]
    assert it.kardo.memory.data["used"] == {}


def test_hands_free_comes_back_after_a_new_name(it, renaming, monkeypatch):
    worker, _ = renaming
    stopped, turned = [], []

    class Hands:
        stop = staticmethod(lambda: stopped.append(True))

    worker.hands = Hands()
    monkeypatch.setattr(worker, "set_hands_free", turned.append)
    assert "Hands-free" not in worker.rename("oye saber")
    assert stopped == [True] and turned == [True]


def test_an_unclear_new_name_keeps_the_old_one(it, renaming, monkeypatch):
    worker, _ = renaming

    def unclear(*_):
        raise app.Cant("I only heard it 2 of 6 times.")

    monkeypatch.setattr(worker.wake, "learn", unclear)
    with pytest.raises(app.Cant, match="2 of 6 times. My wake word is still oye kardo"):
        worker.rename("oye saber")
    monkeypatch.setattr(worker.talk, "listen", lambda _: None, raising=False)
    with pytest.raises(app.Cant, match="didn't hear you.*still oye kardo"):
        worker.rename("oye saber")


def test_a_new_name_needs_your_yes(it, renaming):
    worker, learned = renaming
    worker.spoken, worker.talk.words = True, "nahi"
    assert not it.kardo.handle("aaj se tera naam saber hai", spoken=True)
    assert not it.kardo.handle("aaj se tera naam saber hai", spoken=True, guest="Riya")
    assert learned == []


def test_a_new_name_without_a_voice_opens_the_voices(it):
    it.worker.talk = FakeTalk("haan")
    assert not it.kardo.handle("aaj se tera naam saber hai")
    until(it, lambda: "Voices" in titles(it))
    voices = next(w for w in it.root.winfo_children() if "Voices" in getattr(w, "title", str)())
    entries = [e for row in voices.winfo_children() for e in row.winfo_children()]
    assert "oye saber" in [e.get() for e in entries if isinstance(e, app.ttk.Entry)]


def test_the_logs_window(it, did, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    it.kardo.tell = lambda _: None
    box = app.Logs(it)
    until(it, lambda: "0 of 0" in box.note.cget("text"))
    assert it.kardo.handle("awaaz badha")
    monkeypatch.setattr(brain, "ask", lambda *_: direct("explode"))
    assert not it.kardo.handle("kuch aur kar")
    box.load()
    until(it, lambda: "2 of 2" in box.note.cget("text"))
    box.list.selection_set(box.list.get_children()[1])
    it.root.update()
    assert "heard: awaaz badha" in box.text.get("1.0", "end")
    box.problems.set(True)
    box.fill()
    assert [box.list.item(r, "values")[1] for r in box.list.get_children()] == ["kuch aur kar"]
    box.words.insert(0, "awaaz")
    box.fill()
    assert box.list.get_children() == ()
    box.folder()
    assert did[-1] == ("open", config.PERSONAL / "logs")
    box.box.destroy()
    box.load()  # closed while it reads
    for _ in range(10):
        it.root.update()
        time.sleep(0.02)


def test_a_skill_starts_when_its_app_opens(it, did, monkeypatch):
    monkeypatch.setattr(app.starts, "EVERY", 0.01)
    open_now = []
    monkeypatch.setattr(app.windows, "windows", lambda: list(open_now))
    make("study", HARMLESS + 'start = ["when spotify opens"]\n')
    it.kardo.sure = lambda _: True
    assert it.kardo.handle("study setup laga")  # approves it
    did.clear()
    it.worker.start()
    until(it, lambda: it.worker.starts.missing)
    open_now.append((1, "Spotify.exe", "Spotify Free"))
    until(it, lambda: did)
    until(it, lambda: len(texts(it)) == 2)
    assert did == [("skill", "study setup")]
    assert texts(it)[0][0] == "study setup (when spotify opens)"


def test_the_off_limits_window(it, tmp_path):
    box = app.OffLimits(it)

    def rows():
        return [box.list.item(row, "values") for row in box.list.get_children()]

    fixed = len(rows())
    box.add(str(tmp_path / "secret"))
    box.add("")  # cancelled
    box.add("C:/")
    assert "whole drive" in box.note.cget("text") and len(rows()) == fixed + 1
    box.list.selection_set(box.list.get_children()[-1])
    box.remove()
    assert "always stays" in box.note.cget("text") and len(rows()) == fixed + 1
    box.list.selection_set(box.list.get_children()[0])
    box.remove()
    assert len(rows()) == fixed
