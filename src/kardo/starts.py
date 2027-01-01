"""Skills that start by themselves: at sign-in, at a time, or when an app opens.

The app's worker asks due() every few seconds. What already started is in personal/starts.json, so
that restarting kardo doesn't start it twice. It only works while kardo is open.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from kardo.learn import write
from kardo.problem import Cant
from kardo.windows import belongs, plain

EVERY = 5.0  # seconds between two looks
LATE = timedelta(minutes=15)  # the PC was asleep or busy. Any later, and it waits for the next day
SIGN_IN = timedelta(minutes=5)  # kardo opened this soon after you signed in
GONE = 3  # looks without a window until an app counts as closed. Some hide theirs for a moment
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
GROUPS = {"every day": range(7), "weekdays": range(5), "weekends": range(5, 7)}
HELP = 'Write it like "at sign-in", "at 18:30", "weekdays at 9:00 am" or "when spotify opens".'


@dataclass(frozen=True)
class Start:
    text: str  # as you wrote it
    at: time | None = None
    days: frozenset[int] = frozenset(range(7))
    app: str = ""  # without a time and an app, it is at sign-in


def read(text: str) -> Start:
    said = " ".join(text.lower().split())
    if said in ("at sign-in", "at sign in"):
        return Start(text)
    if found := re.fullmatch(r"when (.+) opens", said):
        if app := plain(found[1]):
            return Start(text, app=app)
    if found := re.fullmatch(r"(?:(.+) )?at (\d{1,2}):(\d\d)(?: ?(am|pm))?", said):
        days, hour, minute, half = found[1], int(found[2]), int(found[3]), found[4]
        if half and not 1 <= hour <= 12:
            raise Cant(f"{text} has no such time. {HELP}")
        if half:
            hour = hour % 12 + (12 if half == "pm" else 0)
        if hour > 23 or minute > 59:
            raise Cant(f"{text} has no such time. {HELP}")
        return Start(text, time(hour, minute), _days(days, text))
    raise Cant(f"I don't understand the start {text}. {HELP}")


def _days(said: str | None, text: str) -> frozenset[int]:
    if not said:
        return frozenset(range(7))
    if said in GROUPS:
        return frozenset(GROUPS[said])
    names = ["monday tuesday wednesday thursday friday saturday sunday".split(), DAYS]
    found = set()
    for word in re.split(r"[ ,]+", said):
        for names_ in names:
            if word in names_:
                found.add(names_.index(word))
                break
        else:
            raise Cant(f"I don't know the day {word} in {text}. {HELP}")
    return frozenset(found)


class Starts:
    def __init__(self, file: Path, opened: datetime, signed_in: datetime | None):
        """opened = when kardo was. signed_in = when you signed in to Windows."""
        self.file = file
        self.signed_in = signed_in
        self.at_sign_in = bool(signed_in) and opened - signed_in <= SIGN_IN
        self.missing: dict[str, int] = {}  # for each app, how many looks it had no window
        try:
            saved = json.loads(file.read_text(encoding="utf-8"))
            self.done = {key: datetime.fromisoformat(at) for key, at in saved.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.done = {}

    def due(self, skills: list, now: datetime, windows) -> list[tuple]:
        """(skill, start) for everything that should start now. windows() gives the open ones.

        It counts as started at once, even if it fails later. Otherwise it would try for 15 minutes.
        """
        pairs = [(skill, start) for skill in skills for start in skill.start]
        opened = self._opened({start.app for _, start in pairs if start.app}, windows)
        found, known = [], {}
        for skill, start in pairs:
            key = f"{plain(skill.name)}: {start.text}"
            last = self.done.get(key)
            if start.app:
                if start.app in opened:
                    found.append((skill, start))
                continue
            since = self._since(start, now)
            if since and (not last or last < since):
                found.append((skill, start))
                last = now
            if last:
                known[key] = last
        if known != self.done:
            self.done = known
            write(self.file, json.dumps({key: f"{at}" for key, at in known.items()}, indent=1))
        return found

    def _since(self, start: Start, now: datetime) -> datetime | None:
        """From when on it should have started, or None if it isn't time."""
        if not start.at:
            return self.signed_in if self.at_sign_in else None
        for day in (now.date(), now.date() - timedelta(days=1)):  # 23:55 can be late too
            at = datetime.combine(day, start.at)
            if day.weekday() in start.days and at <= now <= at + LATE:
                return at
        return None

    def _opened(self, apps: set[str], windows) -> set[str]:
        """The apps that had no window before, and have one now."""
        here = windows() if apps else []
        opened = set()
        for app in apps:
            # A folder in File Explorer can be called like an app.
            if any(p.lower() != "explorer.exe" and belongs(p, title, app) for _, p, title in here):
                if self.missing.get(app, 0) >= GONE:
                    opened.add(app)
                self.missing[app] = 0
            else:
                # An app that is closed when kardo first looks may open at the next look.
                self.missing[app] = self.missing.get(app, GONE) + 1
        self.missing = {app: self.missing[app] for app in apps}
        return opened


def signed_in() -> datetime | None:
    import psutil

    times = [user.started for user in psutil.users()]
    return datetime.fromtimestamp(max(times)) if times else None
