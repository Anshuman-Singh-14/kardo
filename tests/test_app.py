"""The app, with a hidden window. No icon, no microphone and no model."""

import time
import tkinter as tk

import pytest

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
    kardo.loom.close()
    for number in root.tk.call("after", "info"):
        root.after_cancel(number)
    for child in root.winfo_children():
        child.destroy()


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
