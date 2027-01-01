"""A secret word that lets the owner's voice stand in for a click, from across the room.

kardo keeps how your own recordings of it sound, some from near and some from where you lie or sit.
When something needs a click, you can say the word instead, twice. Each time has to sound like those
recordings and be in the same voice. Speech-to-text isn't asked, so it can't mishear it into a yes.
Nothing here can be played back, and the file is encrypted by Windows for this account.
"""

import difflib
import json
from collections.abc import Callable
from pathlib import Path

import numpy as np

from kardo.gemini import _windows
from kardo.people import RATE
from kardo.problem import Cant
from kardo.windows import plain

TIMES = 3  # recordings from near, and as many from far
# Measured with computer voices, near and with the echo of a room. The same word: 2.8 at most in 53
# of 54 tries. Other sentences: 2.8 at least, except a real sound-alike, like open sesame and open
# settings. In the same voice 0.65 and up, in others 0.64 at most.
DIFFERENT = 2.8
SAME_VOICE = 0.6
SHORTEST, LONGEST = 50, 300  # hundredths of a second
STRETCH = 1.7  # how much longer or shorter it may be than a recording
ALIKE = 0.85  # for hide(): how close a written word must be
STEP, PART = RATE // 100, RATE // 40


def _filters() -> np.ndarray:
    """How strongly each of 26 bands hears each frequency. Ears hear low ones in more detail."""
    edges = 700 * (10 ** (np.linspace(0, 2595 * np.log10(1 + 7000 / 700), 28) / 2595) - 1)
    low, middle, high = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    tones = np.linspace(0, RATE / 2, 257)
    return np.clip(
        np.minimum((tones - low) / (middle - low), (high - tones) / (high - middle)), 0, 9
    )


FILTERS = _filters()
WAVES = np.cos(np.pi / 26 * (np.arange(26) + 0.5) * np.arange(1, 14)[:, None])


def shape(sound: np.ndarray) -> np.ndarray:
    """How it sounds over time, 13 numbers for each hundredth of a second, without the silence
    around it. How loud it was and how the room colours it are evened out."""
    if len(sound) < 2 * PART:
        return np.zeros((0, 13))
    parts = np.lib.stride_tricks.sliding_window_view(sound, PART)[::STEP] * np.hanning(PART)
    power = np.abs(np.fft.rfft(parts, 512)) ** 2 @ FILTERS.T
    loud = power.sum(axis=1)
    if not loud.max() > 0:
        return np.zeros((0, 13))
    # The quietest moments tell how loud the room is. They may be speech, so there is a limit.
    room = min(3 * np.percentile(loud, 10), 0.05 * loud.max())
    spoken = np.flatnonzero(loud > max(room, 0.003 * loud.max()))
    power = power[spoken[0] : spoken[-1] + 1]
    numbers = np.log(power + power.max() * 1e-4) @ WAVES.T
    return (numbers - numbers.mean(axis=0)) / (numbers.std(axis=0) + 1e-6)


def distance(a: np.ndarray, b: np.ndarray) -> float:
    """How different two shapes are, when one may be said faster here and slower there."""
    if not len(a) / STRETCH <= len(b) <= len(a) * STRETCH:
        return np.inf  # the word and something else
    squares = (a**2).sum(axis=1)[:, None] + (b**2).sum(axis=1)[None] - 2 * a @ b.T
    apart = np.sqrt(np.maximum(squares, 0))
    rows, columns = apart.shape
    before, last = np.full(rows + 1, np.inf), np.full(rows + 1, np.inf)
    before[0] = 0
    for diagonal in range(2, rows + columns + 1):
        row = np.arange(max(1, diagonal - columns), min(rows, diagonal - 1) + 1)
        here = apart[row - 1, diagonal - row - 1]
        now = np.full(rows + 1, np.inf)
        straight = before[row - 1] + here  # counts twice, or a detour would be as cheap
        now[row] = here + np.minimum(np.minimum(last[row - 1], last[row]), straight)
        before, last = last, now
    return float(last[rows]) / (rows + columns)


def _letters(text: str) -> str:
    return plain(text).replace(" ", "")  # speech-to-text may split a word it doesn't know


class SuperWord:
    def __init__(self, file: Path):
        self.file = file
        self.keep_out = lambda spelling: None  # cli.py keeps them out of the logs with this
        self._clear()
        try:
            saved = json.loads(_windows("CryptUnprotectData", file.read_bytes()))
            self.shapes = [np.array(numbers).reshape(-1, 13) for numbers in saved["shapes"]]
            self.voices = [np.array(numbers) for numbers in saved["voices"]]
            self.spellings = [str(text) for text in saved["spellings"]]
        except (OSError, ValueError, TypeError, LookupError):
            self._clear()  # none yet, or damaged, or an older kind: then only a click counts

    def _clear(self) -> None:
        self.shapes: list[np.ndarray] = []
        self.voices: list[np.ndarray] = []  # one print from near, one from far
        self.spellings: list[str] = []  # what speech-to-text makes of it, only to hide it

    def __bool__(self) -> bool:
        return bool(self.shapes)

    def learn(self, groups: list[list], printer: Callable, spellings: list[str]) -> None:
        """groups = the recordings from near, and the ones from far."""
        shapes, voices = [], []
        for recordings in groups:
            new = [shape(recording) for recording in recordings]
            if any(len(one) < SHORTEST for one in new):
                raise Cant("That was too short. Choose a longer word, or two words.")
            if any(len(one) > LONGEST for one in new):
                raise Cant("That was too long. Say only the word, in a quiet room.")
            for number, one in enumerate(new):
                others = new[:number] + new[number + 1 :]
                if min(distance(one, other) for other in others) > DIFFERENT:
                    raise Cant("It sounded different each time. Try again, or choose another word.")
            shapes += new
            voices.append(printer(np.concatenate(recordings)))
        spellings = list(dict.fromkeys(filter(None, map(_letters, spellings))))
        spellings = [text for text in spellings if len(text) >= 5]  # shorter ones hide real words
        for spelling in spellings:
            self.keep_out(spelling)
        saved = {
            "shapes": [one.round(2).tolist() for one in shapes],
            "voices": [voice.tolist() for voice in voices],
            "spellings": spellings,
        }
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_bytes(_windows("CryptProtectData", json.dumps(saved).encode()))
        self.shapes, self.voices, self.spellings = shapes, voices, spellings

    def forget(self) -> None:
        self.file.unlink(missing_ok=True)
        self._clear()

    def is_it(self, sound: np.ndarray, printer: Callable) -> bool:
        """Whether this is the word and nothing else, in the voice that recorded it."""
        said = shape(sound)
        if not self or not SHORTEST <= len(said) <= LONGEST:
            return False
        if min(distance(said, known) for known in self.shapes) > DIFFERENT:
            return False
        voice = printer(sound)
        return max(float(voice @ known) for known in self.voices) >= SAME_VOICE

    def hide(self, text: str) -> str:
        """The sentence without the word, in case you said it there. That gives no power."""
        words = text.split()
        best, rest = ALIKE, text
        for count in range(1, min(4, len(words)) + 1):
            for part, left in ((words[:count], words[count:]), (words[-count:], words[:-count])):
                said = _letters(" ".join(part))
                for known in self.spellings:
                    score = difflib.SequenceMatcher(None, said, known).ratio()
                    if said[:1] == known[0] and score >= best:
                        best, rest = score, " ".join(left).strip(" ,.-")
        return rest
