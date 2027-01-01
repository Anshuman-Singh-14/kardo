"""A secret word that lets the owner's voice stand in for a click, from across the room.

It counts for one command, only hands-free, and only in the owner's voice. kardo still says what it
will do and waits for a yes. take() removes the word before anything else sees the sentence, so it
isn't shown, logged, learned or sent anywhere. The file is encrypted by Windows for this account.
"""

import difflib
import json
from pathlib import Path

from kardo.gemini import _windows
from kardo.problem import Cant
from kardo.windows import plain

ALIKE = 0.85  # how close a heard word must be to one of the spellings
AGREE = 0.7  # how close two recordings must be, to count as the same word
SHORTEST = 5  # letters. Short words are misheard too easily
TIMES = 3  # recordings


def _alike(a: str, b: str) -> float:
    if not a or not b or a[0] != b[0]:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _letters(text: str) -> str:
    return plain(text).replace(" ", "")  # speech-to-text may split a word it doesn't know


class SuperWord:
    def __init__(self, file: Path):
        self.file = file
        self.spellings: list[str] = []
        self.hide = lambda spelling: None  # cli.py keeps them out of the logs with this, too
        try:
            saved = json.loads(_windows("CryptUnprotectData", file.read_bytes()))
            self.spellings = [text for text in saved if isinstance(text, str) and text]
        except (OSError, ValueError, TypeError):
            pass  # none yet, or damaged, or from another account: then only a click counts

    def learn(self, word: str, heard: list[str]) -> None:
        """word = as you typed it, heard = what speech-to-text made of your recordings."""
        if len(_letters(word)) < SHORTEST:
            raise Cant(f"Use a longer word, with at least {SHORTEST} English letters.")
        takes = [_letters(text) for text in heard]
        good = [
            take
            for number, take in enumerate(takes)
            if len(take) >= SHORTEST
            and any(_alike(take, b) >= AGREE for n, b in enumerate(takes) if n != number)
        ]
        if not good:
            raise Cant("It sounded different each time. Try again, or choose another word.")
        spellings = list(dict.fromkeys([_letters(word), *good]))
        for spelling in spellings:
            self.hide(spelling)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_bytes(_windows("CryptProtectData", json.dumps(spellings).encode()))
        self.spellings = spellings

    def forget(self) -> None:
        self.file.unlink(missing_ok=True)
        self.spellings = []

    def take(self, text: str) -> tuple[str, bool]:
        """(the sentence without the word, whether it was there). Only at the start or the end."""
        words = text.split()
        best, rest = 0.0, text
        for count in range(1, min(4, len(words)) + 1):
            for part, left in ((words[:count], words[count:]), (words[-count:], words[:-count])):
                said = _letters(" ".join(part))
                score = max((_alike(said, known) for known in self.spellings), default=0.0)
                if score > best:
                    best, rest = score, " ".join(left)
        return (rest.strip(" ,.-"), True) if best >= ALIKE else (text, False)
