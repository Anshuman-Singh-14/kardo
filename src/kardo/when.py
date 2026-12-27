"""Turns "10 min baad", "raat 11 baje" or "at 6:30 pm" into a time.

Anything it isn't sure about gives None. A wrong guess could turn the PC off too early.
"""

import re
from datetime import datetime, timedelta

NUMBERS = {
    "ek": 1, "one": 1, "an": 1, "a": 1, "do": 2, "two": 2, "teen": 3, "three": 3, "char": 4,
    "chaar": 4, "four": 4, "paanch": 5, "panch": 5, "five": 5, "chhe": 6, "six": 6, "saat": 7,
    "seven": 7, "aath": 8, "eight": 8, "nau": 9, "nine": 9, "das": 10, "ten": 10, "gyarah": 11,
    "barah": 12, "pandrah": 15, "fifteen": 15, "bees": 20, "twenty": 20, "tees": 30, "thirty": 30,
    "aadha": 0.5, "aadhe": 0.5, "half": 0.5, "dedh": 1.5, "dhai": 2.5,
}  # fmt: skip
UNITS = {"s": 1, "m": 60, "h": 3600}
UNIT = re.compile(r"(sec|second|min|minute|hour|hr|ghant)[a-z]*$")
PART = {"sawa": 0.25, "saade": 0.5, "sadhe": 0.5, "paune": -0.25}
FILLER = {"baad", "mein", "me", "in", "after", "ke", "ki", "ka", "ko", "pe", "par", "at", "aaj"}
FILLER |= {"baje", "today", "the", "by", "on", "for"}
MORNING, DAY = {"subah", "morning", "am"}, {"dopahar", "sham", "shaam", "pm", "evening"}
DAY |= {"afternoon"}
NIGHT = {"raat", "tonight", "night"}


def _words(text: str) -> list[str]:
    text = re.sub(r"(\d)([a-z])", r"\1 \2", text.lower())
    return re.findall(r"\d+:\d+|\d+(?:\.\d+)?|[a-z]+", text)


def _number(word: str) -> float | None:
    if re.fullmatch(r"\d+(\.\d+)?", word):
        return float(word)
    return NUMBERS.get(word)


def seconds(text: str) -> float | None:
    """How long "1 ghanta 20 min" is."""
    total, number, part = 0.0, None, 0.0
    for word in _words(text):
        if word in PART:
            part = PART[word]
        elif UNIT.match(word):
            if number is None:
                if part != 0.25 and part != -0.25:
                    return None
                number = 1  # "sawa ghanta" is 1.25 hours, "paune ghanta" is 0.75
            total += (number + part) * UNITS[word[0] if word[0] != "g" else "h"]
            number, part = None, 0.0
        elif (found := _number(word)) is not None:
            # "half an hour": the "an" adds nothing. Two real numbers in a row are unclear.
            if number is not None and word not in ("a", "an"):
                return None
            number = found if number is None else number
        elif word not in FILLER:
            return None
    return total if total > 0 and number is None and part == 0 else None


def moment(text: str, now: datetime) -> datetime | None:
    """When "10 min baad" or "kal subah 8 baje" is."""
    if length := seconds(text):
        return now + timedelta(seconds=length)
    words = _words(text)
    if any(UNIT.match(word) for word in words):
        return None
    days = 1 if {"kal", "tomorrow"} & set(words) else 2 if "parso" in words else None
    kinds = [kind for kind in (MORNING, DAY, NIGHT) if kind & set(words)]
    rest = [w for w in words if w not in FILLER | MORNING | DAY | NIGHT | {"kal", "parso"}]
    rest = [w for w in rest if w != "tomorrow"]
    if rest in (["midnight"], ["noon"]):
        hour, minute = (0, 0) if rest == ["midnight"] else (12, 0)
        options = [(hour, minute)]
    else:
        part = PART.get(rest[0], 0) if rest else 0
        rest = rest[1:] if part else rest
        if len(rest) != 1 or len(kinds) > 1 and NIGHT not in kinds:
            return None
        if ":" in rest[0]:
            hour, minute = map(int, rest[0].split(":"))
        elif (number := _number(rest[0])) is not None and number == int(number):
            hour, minute = divmod(round((number + part) * 60), 60)
        else:
            return None
        if not (0 <= hour < 24 and 0 <= minute < 60):
            return None
        if hour > 12 or hour == 0:
            options = [(hour, minute)]
        elif MORNING in kinds:
            options = [(hour % 12, minute)]
        elif DAY in kinds:
            options = [(hour % 12 + 12, minute)]
        elif NIGHT in kinds:  # raat 12 to 5 is after midnight, raat 7 to 11 is before it
            options = (
                [(hour % 12, minute)] if hour in (12, 1, 2, 3, 4, 5) else [(hour + 12, minute)]
            )
        elif days:
            return None  # "kal 8 baje": morning or evening?
        else:
            options = [(hour % 12, minute), (hour % 12 + 12, minute)]  # whichever comes first
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if days:
        late = (NIGHT in kinds or rest == ["midnight"]) and options[0][0] < 6
        base = today + timedelta(days=days + late)
        return base.replace(hour=options[0][0], minute=options[0][1])
    found = [
        today.replace(hour=h, minute=m) + timedelta(days=d) for h, m in options for d in (0, 1)
    ]
    return min(time for time in found if time > now)
