"""Learns from you. All of it stays in personal/learned.json, on this PC.

- A correction works at once: the same sentence gets your answer, without asking the model.
- A word that speech-to-text got wrong twice in the same way is repaired from then on.
- Corrections, and commands you use often, become training examples for bolchaal. The model itself
  only gets better when you train it again.
"""

import difflib
import json
import re
import threading
from pathlib import Path

from kardo.problem import Cant
from kardo.windows import plain

EMPTY = {"answers": {}, "heard": {}, "words": {}, "used": {}}
# bolchaal has no such actions. In its training examples they would be mistakes.
NOT_FOR_BOLCHAAL = {"run_skill", "list_skills", "change_wake_word", "clean_junk", "empty_bin"}
NOT_FOR_BOLCHAAL |= {"make_skill", "repair_skill"}
OFTEN = 2  # so many times makes a repaired word, or a good example


def values(steps: list[dict]) -> list[str]:
    found = []
    for step in steps:
        for key, value in step.items():
            if key != "action":
                found += value if isinstance(value, list) else [value]
    return found


class Memory:
    def __init__(self, file: Path, bolchaal: str = ""):
        self.file, self.bolchaal = file, bolchaal
        self._lock = threading.RLock()
        self.data = {key: {} for key in EMPTY}
        if file.exists():
            try:
                saved = json.loads(file.read_text(encoding="utf-8"))
                self.data |= {key: dict(saved.get(key, {})) for key in EMPTY}
            except (ValueError, TypeError, AttributeError):
                raise Cant(f"{file} is damaged. Rename or repair it, then start again.") from None

    def __len__(self) -> int:
        return len(self.data["answers"])

    def repair(self, heard: str) -> str:
        """What you probably said, from earlier corrections."""
        if said := self.data["heard"].get(plain(heard)):
            return said
        known = {
            word for item in self.data["used"].values() for word in plain(item["text"]).split()
        }

        def better(found: re.Match) -> str:
            right, times = self.data["words"].get(found[0].lower(), ("", 0))
            # Never touch a word that you do use yourself.
            return right if times >= OFTEN and found[0].lower() not in known else found[0]

        return re.sub(r"[A-Za-z0-9]+", better, heard)

    def answer(self, text: str) -> list[dict] | None:
        item = self.data["answers"].get(plain(text))
        return json.loads(json.dumps(item["steps"])) if item else None

    def teach(self, heard: str, said: str, steps: list[dict]) -> None:
        """heard = what kardo wrote, said = what you really said, steps = what it should do."""
        said = " ".join(said.split())
        if not plain(said):
            raise Cant("Write what you said.")
        for value in values(steps):
            if value not in said:
                raise Cant(f"{value} must be in the sentence, written the same way.")
        with self._lock:
            self.data["answers"][plain(said)] = {"text": said, "steps": steps}
            self.data["used"].pop(plain(said), None)
            self.data["used"].pop(plain(heard), None)
            if plain(heard) and plain(heard) != plain(said):
                self.data["heard"][plain(heard)] = said
                self.data["answers"].pop(plain(heard), None)
                self._learn_words(plain(heard).split(), plain(said).split())
            self._save()

    def _learn_words(self, heard: list[str], said: list[str]) -> None:
        changes = difflib.SequenceMatcher(None, heard, said, autojunk=False).get_opcodes()
        for kind, a, b, c, d in changes:
            if kind == "replace" and b - a == d - c:
                for wrong, right in zip(heard[a:b], said[c:d]):
                    old, times = self.data["words"].get(wrong, (right, 0))
                    self.data["words"][wrong] = [right, times + 1 if old == right else 1]

    def used(self, text: str, steps: list[dict]) -> None:
        """A command that worked and that you didn't correct."""
        key = plain(text)
        if not key or key in self.data["answers"] or any(v not in text for v in values(steps)):
            return
        with self._lock:
            item = self.data["used"].get(key)
            times = item["times"] + 1 if item and item["steps"] == steps else 1
            self.data["used"][key] = {"text": text, "steps": steps, "times": times}
            self._save()

    def wrong(self, text: str) -> None:
        """You undid it or said it was wrong, so it is no good example."""
        with self._lock:
            if self.data["used"].pop(plain(text), None):
                self._save()

    def examples(self) -> list[tuple[str, list[dict]]]:
        often = [item for item in self.data["used"].values() if item["times"] >= OFTEN]
        return [
            (item["text"], item["steps"])
            for item in [*self.data["answers"].values(), *often]
            if not NOT_FOR_BOLCHAAL & {step["action"] for step in item["steps"]}
        ]

    def _save(self) -> None:
        write(self.file, json.dumps(self.data, ensure_ascii=False, indent=1))
        if self.bolchaal and Path(self.bolchaal).is_dir():
            from kardo.actions import short

            lines = ["# Written by kardo from your corrections. Private."]
            for text, steps in self.examples():
                lines += ["", f"[{short(steps)}]", text]
            write(Path(self.bolchaal) / "personal" / "learned.txt", "\n".join(lines) + "\n")


def write(path: Path, text: str) -> None:
    """All or nothing, so that a crash can't leave half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
