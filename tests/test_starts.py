from datetime import datetime, timedelta

import pytest
from test_skills import GOOD, HARMLESS, kardo, make  # noqa: F401

from kardo import logs, skills, starts
from kardo.problem import Cant

NOON = datetime(2027, 1, 1, 12, 0)  # a Friday
MINUTE = timedelta(minutes=1)


@pytest.fixture
def began(tmp_path):
    """began(start, signed in, opened) makes the skill and gives look(now, open windows)."""

    def use(start, signed_in=None, opened=NOON):
        make("study", HARMLESS + f'start = ["{start}"]\n')
        it = starts.Starts(tmp_path / "starts.json", opened, signed_in)

        def look(now=NOON, *windows):
            found = it.due(skills.load()[0], now, lambda: list(windows))
            return [(skill.name, why.text) for skill, why in found]

        return look

    return use


@pytest.mark.parametrize(
    "text, hour, minute, days",
    [
        ("at 18:30", 18, 30, range(7)),
        ("At 6:30 PM", 18, 30, range(7)),
        ("at 12:05 am", 0, 5, range(7)),
        ("every day at 12:00 pm", 12, 0, range(7)),
        ("weekdays at 9:00", 9, 0, range(5)),
        ("weekends at 09:00am", 9, 0, (5, 6)),
        ("mon, wed fri at 7:15", 7, 15, (0, 2, 4)),
        ("sunday at 7:15", 7, 15, (6,)),
    ],
)
def test_times(text, hour, minute, days):
    start = starts.read(text)
    assert (start.at.hour, start.at.minute) == (hour, minute) and start.days == set(days)


@pytest.mark.parametrize(
    "text",
    ["at 25:00", "at 13:00 pm", "at 0:10 am"] + ["at 9", "one day at 9:00", "when opens", "", "x"],
)
def test_unclear_starts_are_refused(text):
    with pytest.raises(Cant):
        starts.read(text)
    make("study", HARMLESS + f'start = ["{text}"]\n')
    assert skills.load()[0] == [] and len(skills.load()[1]) == 1


def test_a_time_starts_once_a_day(began, tmp_path):
    look = began("at 12:00")
    assert look(NOON - MINUTE) == []
    assert look(NOON + 2 * MINUTE) == [("study setup", "at 12:00")]
    assert look(NOON + 3 * MINUTE) == []
    assert began("at 12:00")(NOON + 4 * MINUTE) == []  # kardo was restarted
    assert look(NOON + timedelta(days=1)) == [("study setup", "at 12:00")]


def test_late_but_not_too_late(began):
    assert began("at 12:00")(NOON + 16 * MINUTE) == []
    assert began("at 12:00")(NOON + 15 * MINUTE)


def test_only_on_its_days_and_over_midnight(began):
    assert began("weekends at 12:00")(NOON) == []
    after = datetime(2027, 1, 2, 0, 5)  # Saturday, for a start on Friday
    assert began("fri at 23:55")(after) and began("sat at 23:55")(after) == []


def test_sign_in(began):
    look = began("at sign-in", NOON - 2 * MINUTE)
    assert look() and look() == []
    assert began("at sign-in", NOON - 2 * MINUTE)() == []  # restarted soon after
    assert began("at sign-in", NOON - 60 * MINUTE)() == []  # opened by hand, later
    assert began("at sign-in", None)() == []
    again = NOON + timedelta(hours=5)
    assert began("at sign-in", again, again + MINUTE)(again + MINUTE)


def test_an_app_that_opens(began):
    spotify = (1, "Spotify.exe", "Spotify Free")
    look = began("when spotify opens")
    assert look(NOON, (1, "explorer.exe", "Spotify")) == []  # a folder with that name
    assert look(NOON, spotify) and look(NOON, spotify) == []
    assert look() == [] and look(NOON, spotify) == []  # only hidden for a moment
    for _ in range(starts.GONE):
        assert look() == []
    assert look(NOON, spotify)
    assert began("when spotify opens")(NOON, spotify) == []  # it was open before kardo


def test_windows_are_only_read_if_needed(began):
    make("study", HARMLESS + 'start = ["at 12:00"]\n')
    it = starts.Starts(skills.config.PERSONAL / "s", NOON, None)
    it.due(skills.load()[0], NOON, lambda: pytest.fail("not needed"))


def test_only_an_approved_skill_starts(kardo, did):  # noqa: F811
    place = make("study", HARMLESS + 'start = ["at 18:30"]\n')
    assert not kardo.start_by_itself("study setup", "at 18:30")
    assert did == kardo.asked == [] and "Say study setup laga once" in kardo.told[-1]
    assert kardo.handle("study setup laga")
    assert "also starts by itself, at 18:30" in kardo.asked[0]
    assert kardo.start_by_itself("study setup", "at 18:30") and len(kardo.asked) == 1
    command = logs.load()[0]
    assert command["data"]["by_itself"] and command["data"]["heard"] == "study setup (at 18:30)"
    (place / "run.ps1").write_text("changed")
    assert not kardo.start_by_itself("study setup", "at 18:30") and len(did) == 2


def test_ask_first_and_practice_still_count(kardo, did):  # noqa: F811
    make("study", GOOD + 'start = ["at 18:30"]\n')
    assert kardo.handle("study setup laga")
    kardo.yes = False
    assert not kardo.start_by_itself("study setup", "at 18:30")
    kardo.dry = True
    assert kardo.start_by_itself("study setup", "at 18:30") and len(did) == 1


def test_the_list_says_when(kardo):  # noqa: F811
    make("study", HARMLESS + 'start = ["at sign-in", "at 18:30"]\n')
    kardo.handle("skills dikhao")
    assert "Starts by itself at sign-in and at 18:30" in kardo.told[-1]
