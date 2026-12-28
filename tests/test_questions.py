import pytest

from kardo import brain, config, info
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.questions import question


@pytest.mark.parametrize(
    "text, query",
    [
        ("aaj ka mausam kaisa hai", "aaj ka mausam kaisa hai"),
        ("oye kal baarish hogi kya?", "kal baarish hogi kya"),
        ("ipl ka match kab hai bhai", "ipl ka match kab hai"),
        ("what is the capital of peru", "what is the capital of peru"),
        ("pc band mat kar", None),
        ("tu kaisa hai yaar", None),
        ("kya haal hai bhai", None),
        ("kya tu pc band kar sakta hai", None),
        ("aaj bahut garmi hai", None),
        ("kya yaar", None),
        ("", None),
    ],
)
def test_questions(text, query):
    assert question(text) == query


def test_only_searched_when_the_model_finds_nothing(did, monkeypatch):
    kardo = Kardo(config.load())
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    assert kardo.handle("aaj ka mausam kaisa hai")
    assert did == [("open", "https://www.google.com/search?q=aaj+ka+mausam+kaisa+hai")]
    assert kardo.memory.data["used"] == {}
    did.clear()
    kardo.memory.teach("", "aaj ka mausam kaisa hai", direct("none"))  # your word counts more
    kardo.handle("aaj ka mausam kaisa hai")
    monkeypatch.setattr(brain, "ask", lambda *_: direct("clip_save"))
    kardo.handle("ye clip kaisa tha")
    kardo.settings["search_questions"] = False
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    kardo.handle("ipl ka match kab hai")
    assert did == [("clip",)]
    kardo.loom.close()


@pytest.mark.parametrize(
    "text, word",
    [
        ("volume kitna hai", "volume"),
        ("bhai battery kitni bachi hai?", "battery"),
        ("Battery", "battery"),
        ("kitne baje hai", "baje"),
        ("time kya hua hai", "time"),
        ("aaj kaun sa din hai", "din"),
        ("wifi on hai kya", "wifi"),
        ("ye kaunsa gaana chal raha hai", "gaana"),
        ("what is the time", "time"),
        ("laptop me kitni jagah khali hai", "jagah"),
        # These are commands, or about something else.
        ("volume", None),
        ("volume full kar", None),
        ("volume 50 kar do", None),
        ("wifi off kar do", None),
        ("bluetooth on", None),
        ("gaana laga do", None),
        ("koi gaana chala", None),
        ("brightness kam kar", None),
        ("ipl ka time kya hai", None),
        ("wifi ka password kya hai", None),
        ("battery kitni hai aur volume kitna hai", None),
        ("10 min ka timer laga", None),
        ("wifi kyu nahi chal raha", None),
        ("kya gaana laga du", None),
        ("", None),
    ],
)
def test_questions_about_the_pc(text, word):
    assert info.topic(text) == word


def test_pc_questions_need_no_model_and_no_internet(did):
    kardo, said = Kardo(config.load()), []  # the fake model fails when asked
    kardo.tell = said.append
    for text in ("volume kitna hai", "wifi chal raha hai kya", "timer kitna bacha hai"):
        assert kardo.handle(text)
    assert said[0] == "Volume is 50%"
    assert said[1] == "Wi-Fi is on, Bluetooth is off"
    assert said[2] == "No timer or reminder is running"
    assert did == [] and kardo.memory.data["used"] == {}
    kardo.loom.close()
