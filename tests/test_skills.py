import json

import pytest

from kardo import actions, brain, config, naming, skills
from kardo.actions import direct
from kardo.cli import Kardo
from kardo.problem import Cant

GOOD = 'name = "study setup"\nsay = ["study setup laga", "padhai wali windows khol"]\n'
GOOD += 'about = "Opens both"\n'
HARMLESS = GOOD + "ask_first = false\n"


def make(folder, toml=HARMLESS, script="exit 0"):
    place = config.PERSONAL / "skills" / folder
    place.mkdir(parents=True, exist_ok=True)
    (place / "skill.toml").write_text(toml, encoding="utf-8")
    if script is not None:
        (place / "run.ps1").write_text(script, encoding="utf-8")
    return place


@pytest.fixture
def kardo(monkeypatch):
    it = Kardo(config.load())
    it.asked, it.told, it.yes = [], [], True
    it.sure = lambda text: it.asked.append(text) or it.yes
    it.tell = it.told.append
    monkeypatch.setattr(brain, "ask", lambda *_: direct("none"))
    yield it
    it.loom.close()


@pytest.mark.parametrize(
    "said",
    ["study setup laga", "oye bhai study setup laga", "Study set up laga!", "stady setup lagaa"],
)
def test_a_phrase_finds_its_skill(said):
    make("study")
    assert skills.understand(said) == [{"action": "run_skill", "name": "study setup"}]


@pytest.mark.parametrize(
    "said",
    ["study setup mat laga", "study setup laga mat", "study setup", "setup laga", "", "oye"]
    + ["study setup hata", "study setup मत laga", "study setup nahi laga"],
)
def test_other_sentences_do_not(said):
    make("study")
    assert skills.understand(said) is None


def test_the_opposite_is_not_the_same():
    make("lock", HARMLESS.replace("study setup laga", "folder lock karo"))
    assert skills.understand("folder lock karo") and not skills.understand("folder unlock karo")


def test_new_and_changed_skills_ask_even_if_harmless(kardo, did):
    place = make("study")
    for _ in range(2):
        assert kardo.handle("study setup laga")
    assert len(kardo.asked) == 1 and "is new or was changed" in kardo.asked[0]
    assert str(place / "run.ps1") in kardo.asked[0]
    (place / "run.ps1").write_text("something else")
    kardo.yes = False
    assert not kardo.handle("study setup laga")
    assert not kardo.handle("study setup laga")  # a no isn't remembered as a yes
    assert len(kardo.asked) == 3 and did == [("skill", "study setup")] * 2
    (place / "helper.ps1").write_text("a new file counts too")
    assert not kardo.handle("study setup laga") and len(kardo.asked) == 4


def test_ask_first_is_the_default(kardo, did):
    make("study", GOOD)
    assert kardo.handle("study setup laga") and kardo.handle("study setup laga")
    assert kardo.asked[1] == "Opens both. Should I?"


def test_changed_between_the_question_and_the_yes(kardo, did):
    place = make("study")
    kardo.sure = lambda _: (place / "run.ps1").write_text("swapped") or True
    assert not kardo.handle("study setup laga")
    assert did == [] and "changed just now" in kardo.told[-1]


def test_guests_and_practice_run_nothing(kardo, did):
    make("study")
    assert kardo.handle("study setup laga")
    did.clear()
    assert not kardo.handle("study setup laga", guest="Riya")
    kardo.dry = True
    assert kardo.handle("study setup laga") and did == []


def test_what_went_wrong_is_said(kardo, monkeypatch):
    make("study")
    for result, text in [((1, "line\nIt is gone\n"), "It is gone"), ((None, ""), "120 seconds")]:
        monkeypatch.setattr(skills, "start", lambda _, result=result: result)
        assert not kardo.handle("study setup laga") and text in kardo.told[-1]


@pytest.mark.parametrize(
    "toml, script, problem",
    [
        ("name = ", "x", "mistake"),
        (GOOD.replace("about", "abuot"), "x", "abuot"),
        ('name = "a"\nabout = "b"\n', "x", "say is missing"),
        (GOOD + "timeout = 9999\n", "x", "timeout"),
        (GOOD + "timeout = true\n", "x", "timeout"),
        (GOOD + 'ask_first = "no"\n', "x", "ask_first"),
        (GOOD.replace("study setup laga", "study"), "x", "two words"),
        (GOOD.replace("study setup laga", "स्टडी सेटअप"), "x", "two words"),
        (GOOD, None, "run.ps1"),
    ],
)
def test_a_broken_skill_is_reported_and_the_others_work(kardo, toml, script, problem):
    make("broken", toml, script)
    make("fine", HARMLESS.replace("study setup", "music setup"))
    good, wrong = skills.load()
    assert [s.name for s in good] == ["music setup"] and len(wrong) == 1 and problem in wrong[0]
    assert kardo.handle("skills dikhao")
    assert "1 skill: music setup" in kardo.told[-1] and "Broken: broken" in kardo.told[-1]


def test_two_skills_for_one_phrase(kardo, did):
    make("a")
    make("b", HARMLESS.replace('"study setup"', '"other"'))
    assert not kardo.handle("study setup laga")
    assert did == [] and "more than one" in kardo.told[-1]


def test_without_any_skills(kardo):
    assert kardo.handle("skills dikhao") and "no skills yet" in kardo.told[-1]


def test_bolchaal_never_trains_on_them(kardo, tmp_path):
    make("study")
    for _ in range(3):
        assert kardo.handle("study setup laga")
    kardo.memory.bolchaal = str(tmp_path)
    kardo.memory.teach("x", "study setup", direct("run_skill name=study setup"))
    kardo.memory.teach("y", "clip kar", direct("clip_save"))
    text = (tmp_path / "personal" / "learned.txt").read_text()
    assert "clip_save" in text and "run_skill" not in text
    assert kardo.memory.data["used"] == {}


def test_approvals_are_only_prints(kardo):
    make("study")
    kardo.handle("study setup laga")
    saved = json.loads((config.PERSONAL / "skills.json").read_text())
    assert list(saved) == ["study setup"] and len(saved["study setup"]) == 64


@pytest.mark.parametrize(
    "said, name",
    [
        ("aaj se tera naam saber hai", "saber"),
        ("oye kardo, aaj se tera naam saber hai bhai", "saber"),
        ("ab se tumhara naam iron man hoga", "iron man"),
        ("apna naam saber rakh le", "saber"),
        ("apna naam badal ke saber rakh", "saber"),
        ("tera naam hey saber kar de", "hey saber"),
        ("change your name to saber", "saber"),
        ("your new name is saber", "saber"),
        ("wake word oye saber kar do", "oye saber"),
        ("tera naam kya hai", None),
        ("aaj se tera naam kya hai", None),
        ("tera naam saber mat rakh", None),
        ("aaj se tera naam saber nahi hai", None),
        ("tera naam saber hai", None),
        ("aaj se tera naam मत saber hai", None),
        ("mera naam saber hai", None),
        ("resume ka naam badal de", None),
    ],
)
def test_new_names(said, name):
    assert naming.new_name(said) == name


def test_one_word_is_not_enough_for_a_wake_word():
    assert naming.phrase("saber") == "oye saber" and naming.phrase("Hey Saber") == "hey saber"
    assert naming.phrase("iron man") == "oye iron man"


def test_a_new_name_needs_the_app(kardo):
    assert not kardo.handle("aaj se tera naam saber hai") and "kardo app" in kardo.told[-1]
    with pytest.raises(Cant):
        actions.change_wake_word("saber")


@pytest.mark.parametrize(
    "text, why",
    [
        ("Opening\r\nThe app is gone\r\n", "The app is gone"),
        (
            "C:\\a b\\run.ps1 : the disk \r\nis full\r\n    + CategoryInfo : x\r\n",
            "the disk is full",
        ),
        ("No such file.\r\nAt C:\\run.ps1:3 char:1\r\n+ x\r\n", "No such file."),
        ("", "It gave no reason."),
    ],
)
def test_powershell_errors_are_readable(text, why):
    assert skills.reason(text) == why
