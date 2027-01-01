"""Learning new skills, with a made-up Gemini. Nothing is run and nothing is sent."""

import io
import json

import pytest
from test_app import FakeTalk, it, texts, until, window  # noqa: F401
from test_skills import HARMLESS, make

from kardo import brain, config, gemini, logs, off_limits, script_check, skills, writer
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.gemini import TASK
from kardo.problem import Cant

ASK = "sabse badi files dikha"
SKILL = {
    "kind": "skill",
    "text": "",
    "name": "Big files",
    "say": ["badi files dikha", "show big files", "files"],
    "about": "Names the five biggest files in Downloads.",
    "script": "Write-Output 'done'",
}


def uses(*names):
    """What the check finds in every script."""
    found = {"commands": [{"name": n, "text": n} for n in names]}
    return lambda _: {"calls": [], "texts": [], "types": [], "own": [], "wrong": []} | found


@pytest.fixture
def google(monkeypatch):
    """It says `answers` one after the other, and then keeps saying the last one."""

    class Google:
        answers, asked = [TASK, SKILL], []

        def open(self, request, timeout):
            self.asked.append(json.loads(request.data))
            says = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            text = says if isinstance(says, str) else json.dumps(says)
            steps = [{"type": "model_output", "content": [{"type": "text", "text": text}]}]
            return io.StringIO(json.dumps({"status": "completed", "steps": steps}))

    fake = Google()
    fake.answers, fake.asked = [TASK, SKILL], []
    monkeypatch.setattr(gemini, "urlopen", fake.open)
    return fake


@pytest.fixture
def kardo(google, monkeypatch):
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    made = Kardo(config.load())
    made.gemini.key = "made-up-key"
    made.asked, made.told, made.clicks, made.shown = [], [], [], []
    made.no_to = None

    def sure(text):
        made.asked.append(text)
        made.clicks.append(made.click_only)
        return not (made.no_to and made.no_to in text)

    made.sure, made.tell = sure, made.told.append
    made.ask = lambda text: pytest.fail("asked something")
    made.show_script = lambda *script: made.shown.append(script)
    yield made
    made.loom.close()


def saved():
    return [skill.name for skill in skills.load()[0]]


def left():
    return (config.PERSONAL / "skill-drafts" / "draft").exists()


def test_it_offers_writes_shows_and_runs(kardo, google, did):
    assert kardo.handle(ASK)
    offer, approve = kardo.asked
    assert "Should I learn it?" in offer and ASK in offer
    assert (
        "nothing risky" in approve and "five biggest" in approve and "Should I save it" in approve
    )
    assert kardo.clicks == [False, True]  # a spoken yes starts it, a click approves it
    assert kardo.shown == [("big files", "Write-Output 'done'\n")]
    assert did == [("skill", "big files")] and saved() == ["big files"] and not left()
    assert kardo.handle(ASK) and kardo.handle("badi files dikha")  # now it knows
    assert len(kardo.asked) == 2 and len(google.asked) == 2


def test_what_is_sent(kardo, google):
    off_limits.add(config.PERSONAL / "diary")
    kardo.handle(ASK)
    body = google.asked[1]
    assert body["model"] == config.DEFAULTS["writer_model"] and body["store"] is False
    assert body["input"] == f"The request: {ASK}"
    assert "diary" not in json.dumps(google.asked)
    assert str(config.PERSONAL / "diary") in off_limits.for_scripts()


@pytest.mark.parametrize("no_to", ["Should I learn", "Should I save"])
def test_a_no_leaves_nothing(kardo, google, did, no_to):
    kardo.no_to = no_to
    assert not kardo.handle(ASK)
    assert (
        did == []
        and saved() == []
        and not left()
        and not (config.PERSONAL / "skills.json").exists()
    )


def test_it_may_ask_two_questions(kardo, google):
    question = SKILL | {"kind": "ask", "text": "Which folder?"}
    google.answers = [TASK, question, question, question, SKILL]
    asked = []
    kardo.ask = lambda text: asked.append(text) or "downloads"
    assert kardo.handle(ASK)
    assert asked == ["Which folder?"] * 2
    assert "The answer: downloads" in google.asked[-1]["input"]
    assert "No more questions" in google.asked[-1]["input"]


def test_no_answer_stops_it(kardo, google):
    google.answers = [TASK, SKILL | {"kind": "ask", "text": "Which?"}]
    kardo.ask = lambda _: ""
    assert not kardo.handle(ASK) and saved() == []


def test_it_says_why_it_cannot(kardo, google):
    google.answers = [TASK, SKILL | {"kind": "cannot", "text": "That needs a hand."}]
    assert not kardo.handle(ASK) and "needs a hand" in kardo.told[-1]


def test_forbidden_scripts_never_reach_you(kardo, google, monkeypatch, did):
    monkeypatch.setattr(script_check, "read", uses("Remove-Item"))
    assert not kardo.handle(ASK)
    assert len(google.asked) == 1 + writer.TRIES and "3 tries" in kardo.told[-1]
    assert "deletes files for good" in google.asked[-1]["input"]
    assert len(kardo.asked) == 1 and did == [] and saved() == []


def test_settings_need_two_clicks_every_time(kardo, google, monkeypatch, did):
    monkeypatch.setattr(script_check, "read", uses("powercfg"))
    kardo.no_to = "Really sure"
    assert not kardo.handle(ASK) and saved() == []
    google.answers = [TASK, SKILL]
    kardo.no_to = None
    kardo.clicks.clear()
    assert kardo.handle(ASK)
    assert "It changes settings." in kardo.asked[-2] and kardo.clicks == [False, True, True]
    assert kardo.handle(ASK) and kardo.clicks[3:] == [True, True]
    assert did == [("skill", "big files")] * 2
    with pytest.raises(Cant, match="every time"):
        skills.may_start("big files")


def test_the_super_word_is_both_confirmations(kardo, monkeypatch):
    monkeypatch.setattr(script_check, "read", uses("winget"))

    def sure(text):
        kardo.asked.append(text)
        kardo.super_used = kardo.click_only
        return True

    kardo.sure = sure
    assert kardo.handle(ASK) and len(kardo.asked) == 2


def test_warnings_are_said(kardo, monkeypatch):
    monkeypatch.setattr(script_check, "read", uses("sometool", "curl"))
    assert kardo.handle(ASK)
    assert "It uses the internet. Warning: it runs sometool" in kardo.asked[1]
    assert skills.find("big files").ask_first


def test_phrases_that_mean_something_else_are_left_out(kardo, google):
    make("study", HARMLESS)
    google.answers = [
        TASK,
        SKILL | {"say": ["study setup laga", "junk saaf kar", "show big files"]},
    ]
    assert kardo.handle(ASK)
    assert skills.find("big files").say == (ASK, "show big files")


def test_a_broken_one_is_repaired(kardo, google, monkeypatch, did):
    place = make("study", HARMLESS, "old")
    assert kardo.handle("study setup laga")
    results = [(1, "It is gone"), (0, "Snapped both.")]
    monkeypatch.setattr(skills, "start", lambda _: results.pop(0))
    google.answers = [SKILL | {"script": "new"}]
    assert kardo.handle("study setup laga")
    assert "ask Gemini to repair study setup" in kardo.asked[1]
    assert "old" in google.asked[0]["input"] and "It is gone" in google.asked[0]["input"]
    assert (place / "run.ps1").read_text(encoding="utf-8-sig") == "new\n"
    before = config.PERSONAL / "skills-before" / "study" / "run.ps1"
    assert before.read_text(encoding="utf-8-sig") == "old"
    assert kardo.told[-1] == "Learned. Snapped both." and saved() == ["study setup"]
    assert not skills.is_new("study setup")


def test_a_new_one_that_fails_can_be_repaired_at_once(kardo, google, monkeypatch):
    results = [(1, "No such folder"), (0, "")]
    monkeypatch.setattr(skills, "start", lambda _: results.pop(0))
    assert kardo.handle(ASK)
    assert len(kardo.asked) == 4 and "No such folder" in google.asked[-1]["input"]


def test_repair_on_request_asks_what_is_wrong(kardo, google):
    make("study", HARMLESS)
    google.answers = [SKILL]
    kardo.ask = lambda _: "only one window moves"
    assert kardo.handle("study setup skill theek kar do")
    assert "only one window moves" in google.asked[0]["input"]


def test_nothing_is_offered_to_others_or_without_a_key(kardo, google, monkeypatch, did):
    assert not kardo.handle(ASK, spoken=True, guest="Riya")
    assert kardo.asked == [] and len(google.asked) == 1
    make("study", HARMLESS)
    kardo.handle("study setup laga")
    monkeypatch.setattr(skills, "start", lambda _: (1, "no"))
    kardo.start_by_itself("study setup", "sign-in")  # nobody may be there
    assert len(kardo.asked) == 1
    kardo.gemini.key = None
    assert not kardo.handle("study setup laga") and len(kardo.asked) == 1
    assert not kardo.handle("learn to sort my photos") and "Connect Gemini" in kardo.told[-1]


@pytest.mark.parametrize(
    "said, steps",
    [
        ("ek skill bana jo badi files dikhaye", "make_skill request=badi files dikhaye"),
        ("oye kardo, make a skill that empties temp", "make_skill request=empties temp"),
        ("learn how to rename photos", "make_skill request=rename photos"),
        ("fix the study setup skill", "repair_skill name=study setup"),
        ("skill mat bana", None),
        ("skills dikhao", None),
        ("volume kam kar", None),
    ],
)
def test_asking_for_it(said, steps):
    assert writer.understand(said) == (direct(steps) if steps else None)


def test_the_logs_tell_the_story(kardo):
    kardo.handle(ASK)
    events = [record["event"] for record in logs.load()]
    assert "skill.approved" in events and "skill.run" in " ".join(events)


def test_a_wrong_form_is_an_error(kardo, google):
    for bad in ("no json", {"kind": "skill"}, SKILL | {"kind": "run"}, SKILL | {"script": 3}):
        google.answers = [bad]
        with pytest.raises(Cant, match="wrong form"):
            kardo.gemini.write("", "", writer.SCHEMA)


def test_in_the_app(it, did, google, monkeypatch):  # noqa: F811
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    it.kardo.gemini.key = "made-up-key"
    it.worker.start()
    it.worker.typed(ASK)
    until(it, lambda: "learn it" in it.popup.text.cget("text"))
    it.worker.click(True)
    until(it, lambda: "save it" in it.popup.text.cget("text"))
    assert did == [] and it.script.box.winfo_exists()
    it.worker.click(True)
    until(it, lambda: did and len(texts(it)) == 2)
    assert did == [("skill", "big files")]


def test_answers_in_the_app(it, monkeypatch):  # noqa: F811
    from kardo import app

    monkeypatch.setattr(app.simpledialog, "askstring", lambda *_, **__: "downloads")
    got = []
    it.worker.jobs.put(lambda: got.append(it.worker.ask("Which folder?")))
    it.worker.start()
    until(it, lambda: got)
    assert got == ["downloads"]
    it.worker.spoken, it.worker.talk = True, FakeTalk("desktop")
    assert it.worker.ask("Which?") == "desktop"
