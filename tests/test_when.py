import time
from datetime import datetime, timedelta

import pytest

from kardo import later
from kardo.when import moment, seconds

NOW = datetime(2026, 12, 27, 21, 30)  # a Sunday, half past nine in the evening


@pytest.mark.parametrize(
    "text, minutes",
    [
        ("10 min baad", 10), ("in 45 mins", 45), ("30 sec mein", 0.5), ("ek ghante baad", 60),
        ("aadhe ghante mein", 30), ("dedh ghante baad", 90), ("dhai ghante", 150),
        ("sawa ghante", 75), ("half an hour", 30), ("in half an hour", 30), ("in an hour", 60),
        ("1 ghanta 20 min", 80), ("do ghante baad", 120), ("saade teen ghante", 210),
        ("pandrah minute", 15), ("2hours", 120), ("after 1 hour", 60),
        ("thodi der baad", None), ("10", None), ("kal", None), ("10 20 min", None),
    ],
)  # fmt: skip
def test_how_long(text, minutes):
    assert seconds(text) == (minutes and minutes * 60)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("10 min baad", "27 21:40"), ("raat 11 baje", "27 23:00"), ("raat ko 12 baje", "28 00:00"),
        ("raat 1 baje", "28 01:00"), ("11:30 pe", "27 23:30"), ("11 baje", "27 23:00"),
        ("9 baje", "28 09:00"), ("subah 6 baje", "28 06:00"), ("kal subah 8 baje", "28 08:00"),
        ("sham 7 baje", "28 19:00"), ("at 11 pm", "27 23:00"), ("9 pm ko", "28 21:00"),
        ("at midnight", "28 00:00"), ("saade 10 baje", "27 22:30"), ("paune 11 baje", "27 22:45"),
        ("aaj raat 2 baje", "28 02:00"), ("kal raat 9 baje", "28 21:00"),
        ("tonight at 10", "27 22:00"), ("tomorrow at 9 am", "28 09:00"), ("23:15", "27 23:15"),
        ("parso subah 10 baje", "29 10:00"), ("dopahar 12 baje", "28 12:00"),
        ("kal 8 baje", None), ("kal sham ko", None), ("somvar ko 11 baje", None),
        ("thodi der baad", None), ("25 baje", None), ("", None), ("subah", None),
    ],
)  # fmt: skip
def test_when(text, expected):
    found = moment(text, NOW)
    assert (found and f"{found:%d %H:%M}") == expected


def test_later_runs_once_and_cancelled_ones_dont(monkeypatch):
    ran = []
    soon = datetime.now() + timedelta(seconds=0.2)
    later.plan(soon, "timer", lambda: ran.append("timer"))
    later.plan(soon, "shutdown", lambda: ran.append("shutdown"), power=True)
    assert later.cancel_power() == ["shutdown"]
    time.sleep(0.6)
    assert ran == ["timer"] and not later.waiting()
