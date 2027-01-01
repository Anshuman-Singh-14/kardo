"""Hands-free: hears the wake word, finds out who said it, and gives the command to kardo.

The microphone stays on while this is on. Sound is only kept in memory for a few seconds, apart from
a short recording of a stranger who says the wake word. See people.py. Only a person with permission
is ever turned into text.
"""

import json
import queue
import winsound
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy as np

from kardo.learn import write
from kardo.people import IGNORED, OWNER, RATE, People
from kardo.problem import Cant
from kardo.windows import plain

BLOCK = 1600  # samples, a tenth of a second
BEFORE = 1.5  # seconds kept from before the wake word was noticed, to know the voice
FEWEST = 3  # recordings of the wake word that must be heard again


class Wake:
    """The wake phrase, and how each person says it."""

    def __init__(self, file: Path):
        self.file = file
        self.phrase, self.on = "oye kardo", False
        self.spellings: dict[str, list[str]] = {}
        if file.exists():
            try:
                saved = json.loads(file.read_text(encoding="utf-8"))
                self.phrase, self.on = saved["phrase"], bool(saved["on"])
                self.spellings = saved["spellings"]
            except (ValueError, LookupError, TypeError):
                pass  # it only has to be recorded again

    def save(self) -> None:
        saved = {"phrase": self.phrase, "on": self.on, "spellings": self.spellings}
        write(self.file, json.dumps(saved, ensure_ascii=False, indent=1))

    def all(self) -> list[str]:
        return list(dict.fromkeys(s for spellings in self.spellings.values() for s in spellings))

    def learn(self, id: str, phrase: str, recordings: list, ordinary: list) -> int:
        """Learns how someone says it. Gives how many of the recordings it hears again."""
        from earshot import WakeWord, learn

        words = len(plain(phrase).split())
        if words < 2:
            raise Cant("Use at least two words, like oye kardo. One word wakes it up by mistake.")
        together = np.concatenate(ordinary) if ordinary else None
        spellings = learn(recordings, words, together)
        heard = 0
        if spellings:
            word = WakeWord(spellings)
            heard = sum(word.is_in(recording) for recording in recordings)
        if heard < min(FEWEST, len(recordings)):
            raise Cant(
                f"I only heard it {heard} of {len(recordings)} times. Try again, or change it."
            )
        if plain(phrase) != plain(self.phrase):
            self.spellings = {}  # the others have to say the new one too
        self.phrase = plain(phrase)
        self.spellings[id] = spellings
        self.save()
        return heard

    def learn_far(self, id: str, recordings: list, ordinary: list) -> None:
        """Adds how it sounds from across the room. If that isn't clear, nothing changes."""
        from earshot import learn

        new = learn(recordings, len(self.phrase.split()), np.concatenate(ordinary))
        self.spellings[id] = list(dict.fromkeys([*self.spellings.get(id, []), *new]))
        self.save()

    def forget(self, id: str) -> None:
        self.spellings.pop(id, None)
        self.save()


class HandsFree:
    """step() is called again and again by the worker. It returns after a tenth of a second."""

    def __init__(self, wake: Wake, people: People, printer: Callable, mic: str, show: Callable):
        self.wake, self.people, self.printer = wake, people, printer
        self.mic, self.show = mic, show
        self.pieces: queue.Queue = queue.Queue()
        self.stream = None
        self.word = None
        self.recent: deque = deque(maxlen=int(BEFORE * RATE / BLOCK))
        self.voice = np.zeros(0, "float32")
        self.found: list = []

    def start(self) -> None:
        from earshot import WakeWord, open_microphone

        if not self.wake.all() or not self.people.owner:
            raise Cant("Record your voice first, under Voices.")
        self.stop()
        self.word = WakeWord(self.wake.all())  # slow to load, so only once
        self.fresh()
        try:
            self.stream = open_microphone(self.pieces.put, self.mic, block=BLOCK)
        except Exception as problem:  # sounddevice has its own error types
            raise Cant(f"The microphone doesn't work: {problem}") from None

    def stop(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None

    def fresh(self) -> None:
        """Forgets everything it heard. Needed after speaking, or it would hear itself."""
        import earshot

        self.ears = earshot.HandsFree(self.word, self._woke, self.found.append)
        self.found.clear()
        self.recent.clear()
        while not self.pieces.empty():
            self.pieces.get_nowait()

    def _woke(self) -> None:
        self.voice = np.concatenate(self.recent) if self.recent else np.zeros(0, "float32")
        self.show("listening", None)
        winsound.Beep(880, 60)

    def step(self) -> tuple[str, np.ndarray] | None:
        """(who, what they said) once somebody with permission has given a command."""
        try:
            piece = self.pieces.get(timeout=0.1)
        except queue.Empty:
            return None
        self.recent.append(piece)
        self.ears.hear(piece)
        if not self.found:
            return None
        sound = self.found.pop()
        if sound is None:
            self.show("hide", None)
            return None
        id = self.recognise(sound)
        return (id, sound) if id else None

    def recognise(self, sound: np.ndarray) -> str | None:
        """The speaker, if they may use kardo. The wake word helps, because commands are short."""
        whole = np.concatenate([self.voice, sound])
        id = self.people.who(self.printer(whole), len(whole) / RATE)
        if id is None:
            self.show("answer", "I'm not sure who that is. Please say it again.")
            return None
        person = self.people.all[id]
        if person["role"] == IGNORED:
            self.people.keep_clip(id, whole)
            self.show("ignored", person["name"])
            return None
        return id

    def is_owner(self, id: str) -> bool:
        return self.people.all[id]["role"] == OWNER
