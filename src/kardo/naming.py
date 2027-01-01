"""Notices when you give kardo a new name: "aaj se tera naam saber hai"."""

import re

from kardo.questions import CALLS
from kardo.windows import plain

NAME = r"(?P<name>[a-z0-9]+(?: [a-z0-9]+){0,2}?)"
FROM_NOW = r"(?:a+j se|ab se|abse|from now on|from today) "
YOUR_NAME = r"(?:tera|tumhara|aapka|apna) (?:naya )?(?:naa?m|name) (?:badal (?:ke|kar) )?"
WAYS = [
    rf"{FROM_NOW}{YOUR_NAME}{NAME}(?: (?:hai|he|hoga|rahega))?",
    rf"(?:{FROM_NOW})?{YOUR_NAME}{NAME} (?:rakh|kar)(?: (?:de|do|le|lo|dena|lena))?",
    rf"{FROM_NOW}your (?:new )?name is {NAME}",
    rf"your (?:new name is|name is now) {NAME}",
    rf"change (?:your name|(?:the |your )?wake word) to {NAME}",
    rf"wake word {NAME} (?:rakh|kar)(?: (?:de|do|le|lo|dena|lena))?",
]
# "tera naam kya hai" asks, and "saber mat rakh" says no.
NO_NAME = set("kya kaun what who mat nahi nahin not dont don badal change hai tha kuch".split())
CALLED = {"oye", "hey", "ok", "okay", "hello", "sun"}


def new_name(text: str) -> str | None:
    if any(letter.isalpha() and not letter.isascii() for letter in text):
        return None
    words = plain(text).split()
    while words and words[0] in CALLS:
        words = words[1:]
    while words and words[-1] in {"bhai", "yaar", "yar", "bro", "please"}:
        words = words[:-1]
    for way in WAYS:
        if found := re.fullmatch(way, " ".join(words)):
            name = found["name"]
            return None if NO_NAME & set(name.split()) else name
    return None


def phrase(name: str) -> str:
    """One word would wake it up by mistake, so "saber" becomes "oye saber"."""
    words = plain(name).split()
    return " ".join(words if len(words) > 1 and words[0] in CALLED else ["oye", *words])
