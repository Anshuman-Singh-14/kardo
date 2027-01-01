"""Who is speaking. Each person has a profile, which gets better every time they are recognised.

A profile holds "prints", lists of numbers that describe a voice, in personal/people.json.
A stranger who says the wake word gets a profile for 2 days, with a short recording in
personal/voices, so that you can hear who it was. Both are deleted unless you save the person. Once
you do, only the recording is. This is handy, but no lock: a recording of you can fool it.
"""

import hashlib
import json
import threading
import wave
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

import numpy as np

from kardo.learn import write
from kardo.problem import Cant

MODEL = "voice-id.onnx"
MODEL_FROM = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
    "wespeaker_en_voxceleb_resnet34_LM.onnx"
)
MODEL_HASH = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
RATE = 16_000

# How alike two voices are, from -1 to 1. Measured with computer voices: the same one 0.86 and up,
# or 0.54 with a lot of noise. Different ones up to 0.50, but two very similar ones up to 0.88.
LOWEST, HIGHEST = 0.55, 0.62  # each person's own limit is somewhere here, see limit()
STRANGER = 0.45  # below this for everyone, it is a new person. In between, kardo isn't sure
SURER = 0.08  # so much above the limit, the profile learns from it. Then it can't drift away
SHORTEST = 1.0  # seconds. A new profile from less would be useless
KEEP = 20  # learned prints for each person. The recorded ones always stay
STAYS = timedelta(days=2)  # a stranger that you don't save
CLIP = 8  # seconds of a stranger's recording, at most
OWNER, ALLOWED, IGNORED = "owner", "allowed", "ignored"


def download(folder: Path) -> None:
    """26 MB, once. Kept only if it is exactly the file it should be."""
    try:
        with urlopen(MODEL_FROM, timeout=60) as response:
            data = response.read()
    except OSError:
        raise Cant("I couldn't download the voice model. Is the internet on?") from None
    if hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise Cant("The voice model arrived damaged. Try again.")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MODEL).write_bytes(data)


class Printer:
    """Turns sound into a print."""

    def __init__(self, folder: Path):
        if not (folder / MODEL).exists():
            raise Cant("The voice model isn't downloaded yet.")
        import sherpa_onnx

        settings = sherpa_onnx.SpeakerEmbeddingExtractorConfig(str(folder / MODEL), num_threads=2)
        self.model = sherpa_onnx.SpeakerEmbeddingExtractor(settings)

    def __call__(self, sound: np.ndarray) -> np.ndarray:
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, sound)
        stream.input_finished()
        return _unit(np.array(self.model.compute(stream)))


def _unit(numbers: np.ndarray) -> np.ndarray:
    return numbers / max(float(np.linalg.norm(numbers)), 1e-9)


class People:
    def __init__(self, file: Path):
        self.file = file
        self._lock = threading.RLock()
        self.all: dict[str, dict] = {}
        if file.exists():
            try:
                self.all = json.loads(file.read_text(encoding="utf-8"))
                assert all(
                    {"name", "role", "recorded", "learned"} <= set(p) for p in self.all.values()
                )
            except (ValueError, AssertionError, AttributeError, TypeError):
                raise Cant(f"{file} is damaged. Rename or repair it, then start again.") from None

    @property
    def owner(self) -> str | None:
        return next((id for id, person in self.all.items() if person["role"] == OWNER), None)

    def add(self, name: str, role: str, prints: list[np.ndarray], recorded: bool = True) -> str:
        with self._lock:
            id = str(max(map(int, self.all), default=0) + 1)
            self.all[id] = {"name": name or f"Person {id}", "role": role, "times": 0, "last": ""}
            self.all[id] |= {"recorded": [], "learned": []}
            self.record(id, prints) if recorded else self._learn(id, prints)
            self.save()
            return id

    def record(self, id: str, prints: list[np.ndarray]) -> None:
        """From the recording window. These are trusted, and never thrown away."""
        with self._lock:
            self.all[id]["recorded"] += [_short(p) for p in prints]
            self.keep(id)

    def _learn(self, id: str, prints: list[np.ndarray]) -> None:
        person = self.all[id]
        person["learned"] = [*person["learned"], *(_short(p) for p in prints)][-KEEP:]

    def record_far(self, id: str, print_: np.ndarray) -> None:
        """How they sound from across the room, which is so different that it is kept apart."""
        with self._lock:
            self.all[id]["far"] = _short(print_)
            self.save()

    def alike(self, id: str, print_: np.ndarray) -> float:
        far = self.all[id].get("far")
        near = self._alike_near(id, print_)
        return max(near, float(np.array(far) @ print_)) if far else near

    def _alike_near(self, id: str, print_: np.ndarray) -> float:
        """Compared with the average of the profile. Recorded prints count twice."""
        person = self.all[id]
        prints = np.array([*person["recorded"], *person["recorded"], *person["learned"]])
        return float(_unit(prints.mean(axis=0)) @ print_) if len(prints) else -1.0

    def limit(self, id: str) -> float:
        """How alike a voice must be to count as this person. Stricter if their own recordings are
        very alike, less strict if they vary, for example in a noisy room."""
        prints = np.array(self.all[id]["recorded"])
        if len(prints) < 3:
            return HIGHEST
        others = [_unit(np.delete(prints, n, axis=0).mean(axis=0)) for n in range(len(prints))]
        own = min(float(other @ _unit(print_)) for other, print_ in zip(others, prints))
        return min(HIGHEST, max(LOWEST, own - 0.08))

    def who(self, print_: np.ndarray, seconds: float) -> str | None:
        """The person's id. A stranger gets a new, ignored profile. None if it isn't sure."""
        with self._lock:
            scores = sorted(((self.alike(id, print_), id) for id in self.all), reverse=True)
            best, id = scores[0] if scores else (-1.0, "")
            if best < STRANGER:
                if seconds < SHORTEST:
                    return None
                id = self.add("", IGNORED, [print_], recorded=False)
                self.all[id]["until"] = f"{datetime.now() + STAYS:%Y-%m-%d %H:%M}"
            elif best < self.limit(id) or (len(scores) > 1 and best - scores[1][0] < 0.05):
                return None  # not like anyone, or like two people
            elif self._alike_near(id, print_) >= self.limit(id) + SURER:
                self._learn(id, [print_])
            person = self.all[id]
            person["times"] += 1
            person["last"] = f"{datetime.now():%Y-%m-%d %H:%M}"
            self.save()
            return id

    def set_role(self, id: str, role: str) -> None:
        if self.all[id]["role"] == OWNER or role not in (ALLOWED, IGNORED):
            raise Cant("The owner always stays the owner.")
        self.all[id]["role"] = role
        self.keep(id)

    def rename(self, id: str, name: str) -> None:
        if name.strip():
            self.all[id]["name"] = name.strip()[:40]
            self.keep(id)

    def remove(self, id: str) -> None:
        with self._lock:
            del self.all[id]
            self.clip(id).unlink(missing_ok=True)
            self.save()

    def merge(self, id: str, into: str) -> None:
        """The same person had two profiles, for example you with a cold."""
        with self._lock:
            old = self.all.pop(id)
            self.all[into]["recorded"] += [*old["recorded"], *old["learned"][-5:]]
            self.all[into]["times"] += old["times"]
            self.clip(id).unlink(missing_ok=True)
            self.save()

    # --- strangers, for 2 days ---

    def clip(self, id: str) -> Path:
        return self.file.parent / "voices" / f"{id}.wav"

    def keep_clip(self, id: str, sound: np.ndarray) -> None:
        """The first thing a stranger said. Nobody else is ever recorded to a file."""
        if "until" not in self.all[id] or self.clip(id).exists():
            return
        self.clip(id).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(self.clip(id)), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(RATE)
            loud = np.clip(sound[: CLIP * RATE], -1, 1) * 32767
            file.writeframes(loud.astype("<i2").tobytes())

    def keep(self, id: str) -> None:
        """You saved this person, so the profile stays and the recording goes."""
        self.all[id].pop("until", None)
        self.clip(id).unlink(missing_ok=True)
        self.save()

    def expire(self, now: datetime) -> None:
        """Deletes the strangers whose time is over."""
        with self._lock:
            today = f"{now:%Y-%m-%d %H:%M}"
            for id in [i for i, person in self.all.items() if person.get("until", "9") <= today]:
                self.remove(id)
            for file in self.clip("0").parent.glob("*.wav"):
                if "until" not in self.all.get(file.stem, {}):
                    file.unlink(missing_ok=True)  # left behind by a crash

    def save(self) -> None:
        write(self.file, json.dumps(self.all))


def _short(print_: np.ndarray) -> list[float]:
    return [round(float(number), 4) for number in print_]
