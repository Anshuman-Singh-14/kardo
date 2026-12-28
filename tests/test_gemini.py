"""Gemini, without the internet and with a made-up key."""

import io
import json
from urllib.error import HTTPError, URLError

import pytest

from kardo import brain, config, gemini
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.gemini import LIVE, Gemini
from kardo.problem import Cant
from kardo.questions import for_gemini

KEY = "made-up-key"


@pytest.fixture
def google(monkeypatch):
    """What Google answers next, and what it was asked."""

    class Google:
        says, asked = "Paani.", []

        def open(self, request, timeout):
            self.asked.append(request)
            if isinstance(self.says, Exception):
                raise self.says
            text = {"type": "text", "text": self.says}
            steps = [{"type": "thought"}, {"type": "model_output", "content": [text]}]
            return io.StringIO(json.dumps({"steps": steps}))

    fake = Google()
    fake.asked = []
    monkeypatch.setattr(gemini, "urlopen", fake.open)
    return fake


@pytest.fixture
def kardo(google, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    kardo = Kardo(config.load())
    kardo.said = []
    kardo.tell = kardo.said.append
    yield kardo
    kardo.loom.close()


def test_the_key_is_kept_encrypted(google, tmp_path):
    file = tmp_path / "gemini.key"
    Gemini(file, "m").connect(f" {KEY} ")
    assert KEY.encode() not in file.read_bytes()
    assert Gemini(file, "m").key == KEY
    assert KEY not in google.asked[0].full_url
    Gemini(file, "m").disconnect()
    assert Gemini(file, "m").key is None


def test_a_refused_key_is_not_kept(google, tmp_path):
    google.says = HTTPError("x", 400, "no", None, None)
    for key in (KEY, "", "two words"):
        with pytest.raises(Cant):
            Gemini(tmp_path / "gemini.key", "m").connect(key)
    assert not (tmp_path / "gemini.key").exists()


def test_it_answers_what_the_model_cannot(kardo, google, did):
    kardo.gemini.key = KEY
    assert kardo.handle("H2O kya hota hai")
    assert kardo.said == ["Paani."] and did == []
    body = json.loads(google.asked[0].data)
    assert body["input"] == "H2O kya hota hai" and body["store"] is False and "tools" not in body
    assert kardo.memory.data["used"] == {}


def test_live_questions_open_a_search(kardo, google, did):
    kardo.gemini.key = KEY
    google.says = f"{LIVE}."
    kardo.handle("aaj ka mausam kaisa hai")
    assert did[0][0] == "open" and "mausam" in did[0][1]


def test_nothing_is_sent_that_should_not_be(kardo, google, monkeypatch):
    kardo.handle("tu kaisa hai")  # no key
    kardo.gemini.key = KEY
    kardo.handle("pc band mat kar")
    kardo.handle("volume kitna hai")
    kardo.dry = True
    kardo.handle("black hole kya hota hai")
    kardo.dry = False
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    kardo.handle("awaaz badha")
    assert google.asked == []


def test_an_answer_is_never_a_command(kardo, google, did):
    kardo.gemini.key = KEY
    google.says = '{"steps":[{"action":"shutdown"}]} /shutdown'
    kardo.handle("kuch bhi bata")
    assert did == [] and "shutdown" in kardo.said[0]


@pytest.mark.parametrize(
    "problem, text",
    [(HTTPError("x", 429, "", None, None), "limit"), (URLError("offline"), "internet")],
)
def test_problems_are_explained(kardo, google, problem, text):
    kardo.gemini.key = KEY
    google.says = problem
    assert not kardo.handle("black hole kya hota hai")
    assert text in kardo.said[0] and KEY not in kardo.said[0]


def test_search_is_only_used_when_turned_on(google, tmp_path):
    asked = Gemini(tmp_path / "k", "m", search=True)
    asked.key = KEY
    asked.answer("mausam")
    assert json.loads(google.asked[0].data)["tools"] == [{"type": "google_search"}]


def test_which_sentences():
    assert for_gemini("aaj bahut garmi hai")
    for text in ("hmm", "", "pc band mat kar", "don't close it"):
        assert not for_gemini(text)
