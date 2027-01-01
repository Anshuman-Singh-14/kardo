import pytest
from test_skills import make

from kardo import actions, brain, config, logs, skills
from kardo.actions import direct
from kardo.cli import Kardo


@pytest.fixture
def kardo(monkeypatch):
    it = Kardo(config.load())
    it.sure, it.tell = lambda _: True, lambda _: None
    monkeypatch.setattr(brain, "ask", lambda *_: direct("volume_up"))
    yield it
    it.loom.close()


def test_a_skill_logs_what_its_script_did(kardo, monkeypatch):
    make("study")
    monkeypatch.setattr(skills, "start", lambda _: (0, "x" * 9000 + "the end"))
    assert kardo.handle("study setup laga")
    command, run, approved = logs.load()
    assert (command["channel"], run["event"], approved["event"]) == (
        "actions",
        "skill.run",
        "skill.approved",
    )
    data = run["data"]
    assert data["output"].endswith("the end") and len(data["output"]) == skills.TAIL
    assert data["output_cut"] and data["code"] == 0 and data["ok"] and data["duration_ms"] >= 0
    assert logs.related(command, logs.load()) == [approved, run, command]


@pytest.mark.parametrize("result, code", [((3, "a\nIt is gone"), 3), ((None, "so far"), None)])
def test_a_failed_script_is_a_problem_with_its_output(kardo, monkeypatch, result, code):
    make("study")
    monkeypatch.setattr(skills, "start", lambda _: result)
    assert not kardo.handle("study setup laga")
    command, run, _ = logs.load()
    assert (command["level"], run["level"]) == ("warning", "error")
    assert run["data"]["output"] == result[1] and run["data"].get("code") == code
    assert logs.is_problem(command) and logs.is_problem(run)
    assert result[1].split("\n")[-1] in logs.full(run)


def test_a_crash_keeps_its_details_but_a_no_is_no_problem(kardo, monkeypatch):
    def crash(*_):
        raise RuntimeError("boom")

    monkeypatch.setattr(actions.sound, "set_volume", crash)
    assert not kardo.handle("awaaz badha")
    assert logs.load()[0]["level"] == "error" and "RuntimeError: boom" in logs.full(logs.load()[0])
    make("study")
    kardo.sure = lambda _: False
    assert not kardo.handle("study setup laga")
    assert logs.load()[0]["level"] == "info"


def test_sentences_are_kept_apart(kardo):
    for _ in range(2):
        assert kardo.handle("awaaz badha")
    first, second = logs.load()
    assert first["trace"] != second["trace"] and logs.related(first, logs.load()) == [first]


def test_the_gemini_key_never_reaches_the_logs(kardo, monkeypatch):
    monkeypatch.setattr(kardo.gemini, "_call", lambda *_: {})
    kardo.gemini.connect("very-secret-key")
    monkeypatch.setattr(skills, "start", lambda _: (1, "used very-secret-key here"))
    make("study")
    kardo.handle("study setup laga")
    written = "".join(f.read_text("utf-8") for f in (config.PERSONAL / "logs").iterdir())
    assert "used [REDACTED] here" in written and "very-secret" not in written


def test_old_and_odd_records_can_be_shown():
    old = {"ts": "2026-12-28T05:15:22.142Z", "level": "info", "channel": "actions"}
    old |= {"event": "stopped", "data": {"heard": "clip kar", "why": "No OBS"}}
    assert logs.is_problem(old) and logs.related(old, [old]) == [old]
    assert logs.row(old)[1:] == ("clip kar", "stopped", "No OBS")
    assert logs.matches(old, "obs CLIP") and not logs.matches(old, "obs music")
    assert logs.clock({"ts": "broken"}) == "broken"


def test_without_logs():
    assert logs.load() == []
