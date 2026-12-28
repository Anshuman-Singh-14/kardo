import pytest

from kardo import brain, config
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
