"""Talking to kardo: press the shortcut key, speak, and it does it. All on this PC.

earshot records and notices when you have finished. The microphone is off the rest of the time.
"""

import ctypes
import queue
import re
import threading
import time
import winsound
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from kardo.problem import Cant
from kardo.windows import plain

RATE = 16_000
START_WITHIN = 6  # seconds to begin speaking
WINDOW = 10  # seconds. Shorter is faster, but at 6 it began to lose words
LONGEST = 80  # word pieces. Noise makes the model repeat itself until this
YES = {"yes", "ya", "yeah", "yep", "ha", "haa", "haan", "han", "haan ji", "ha ji", "yes yes"}
YES |= {"haan kar do", "ha kar do", "haan karde", "ha karde", "yes please", "haan haan"}
NO = {"no", "nope", "na", "nahi", "nahin", "nahi nahi", "no no", "mat kar", "mat karo", "stop"}
NO |= {"rehne de", "rehne do", "cancel", "ruk", "ruko"}
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
KEYS = {"space": 0x20, "insert": 0x2D, "pause": 0x13, "home": 0x24, "end": 0x23}
KEYS |= {f"f{n}": 0x6F + n for n in range(1, 25)}
KEYS |= {letter: ord(letter.upper()) for letter in "abcdefghijklmnopqrstuvwxyz0123456789"}


def key_codes(name: str) -> tuple[int, int]:
    """ "ctrl+alt+k" as Windows wants it: (which modifiers, which key)."""
    *held, key = [part.strip() for part in name.lower().split("+")]
    if key not in KEYS or not set(held) <= set(MODIFIERS):
        raise Cant(f"I don't know the key {name}. Set it like ctrl+alt+k in personal\\config.toml.")
    if not held and not re.fullmatch(r"f\d+|insert|pause", key):
        raise Cant(f"{name} alone would block normal typing. Add ctrl or alt.")
    return sum(MODIFIERS[part] for part in set(held)), KEYS[key]


def watch_key(name: str) -> queue.Queue:
    """Every press of the shortcut, in any program, puts something in the queue."""
    held, key = key_codes(name)
    presses: queue.Queue = queue.Queue()
    ready: queue.Queue = queue.Queue()

    def wait() -> None:
        user32 = ctypes.WinDLL("user32")
        ready.put(user32.RegisterHotKey(None, 1, held | 0x4000, key))  # 0x4000: no repeats
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0312:  # WM_HOTKEY
                presses.put(True)

    threading.Thread(target=wait, daemon=True).start()
    if not ready.get():
        raise Cant(f"Another program already uses {name}. Set key in personal\\config.toml.")
    return presses


def empty(waiting: queue.Queue) -> None:
    while not waiting.empty():
        waiting.get_nowait()


def tidy(text: str) -> str:
    """Speech-to-text writes "Clip kar le." and the model learned "clip kar le"."""
    text = re.sub(r"[.,?!।]+(?=\s|$)", " ", text.lower())
    return " ".join(text.split()).lstrip("/ ")  # a slash would skip the model


def is_yes(text: str) -> bool:
    """Only a clear yes. "haan nahi" or a sentence with yes in it is a no."""
    return plain(text) in YES


def is_no(text: str) -> bool:
    return plain(text) in NO


def find_mic(wanted: str) -> str:
    """The full name of a microphone. wanted = part of it, or empty for the one Windows uses."""
    import sounddevice

    names = []
    for number, system in enumerate(sounddevice.query_hostapis()):
        if system["name"] != "Windows WASAPI":  # the others list the same ones again
            continue
        if not wanted and system["default_input_device"] >= 0:
            usual = sounddevice.query_devices(system["default_input_device"])
            return f"{usual['name']}, Windows WASAPI"
        for device in sounddevice.query_devices():
            if device["hostapi"] == number and device["max_input_channels"]:
                names.append(device["name"])
    for name in names:
        if wanted and wanted.lower() in name.lower():
            return f"{name}, Windows WASAPI"
    raise Cant(f"I can't find the microphone {wanted}. There are: {'; '.join(names) or 'none'}.")


class Ears:
    def __init__(self, folder: Path, mic: str = ""):
        if not (folder / "model.bin").exists():
            raise Cant(f"The speech model isn't in {folder}. README.md shows how to get it.")
        from faster_whisper import WhisperModel  # slow to load, so only when talking

        self.mic = find_mic(mic)
        self.model = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=6)

    def text(self, sound) -> str:
        """Whisper normally works through 30 seconds, even for a short command. That takes 7 s on
        the processor. Giving it only WINDOW seconds takes under 2."""
        import ctranslate2
        import numpy as np
        from faster_whisper.tokenizer import Tokenizer

        words = Tokenizer(self.model.hf_tokenizer, True, task="transcribe", language="en")
        seconds = min(30, max(WINDOW, len(sound) / RATE + 2))
        padded = np.concatenate([sound, np.zeros(30 * RATE, "float32")])[: int(seconds * RATE)]
        picture = self.model.feature_extractor(padded)[:, : int(seconds) * 100]
        picture = np.ascontiguousarray(picture[None], "float32")
        start = [*words.sot_sequence, words.no_timestamps]  # "en" here means English letters
        heard = self.model.model.encode(ctranslate2.StorageView.from_array(picture))
        reply = self.model.model.generate(heard, [start], beam_size=1, max_length=LONGEST)
        pieces = reply[0].sequences_ids[0]
        return "" if len(pieces) >= LONGEST - len(start) else tidy(words.decode(pieces))

    def listen(self, presses: queue.Queue):
        """Records one sentence. It ends when you stop speaking or press the key again."""
        from earshot import Sentence, open_microphone

        pieces: queue.Queue = queue.Queue()
        winsound.Beep(880, 90)
        empty(presses)
        try:
            stream = open_microphone(pieces.put, self.mic, block=1600)
        except Exception as problem:  # sounddevice has its own error types
            raise Cant(f"The microphone doesn't work: {problem}") from None
        sentence = Sentence(0.0, START_WITHIN)
        try:
            while presses.empty():
                try:
                    piece = pieces.get(timeout=3)
                except queue.Empty:
                    raise Cant("The microphone gives no sound. Is it unplugged?") from None
                if sentence.hear(piece):
                    break
        finally:
            stream.close()
        empty(presses)
        winsound.Beep(660, 70)
        return sentence.sound


class Mouth:
    """Windows' own voice, so that you hear the answer inside a game."""

    def __init__(self, on: bool):
        self.voice = None
        if on:
            import comtypes.client

            self.voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)

    def say(self, text: str) -> None:
        text = re.sub(r"\S*[A-Za-z]:[\\/].*|https?://\S+", "", text.strip().split("\n")[0])
        if self.voice and text.strip():
            self.voice.Speak(text[:900], 16)  # 16: plain text, never read as commands


class Talk:
    """Joins the parts: key, ears and mouth."""

    def __init__(self, ears: Ears, mouth: Mouth, presses: queue.Queue):
        self.ears, self.mouth, self.presses = ears, mouth, presses

    def hear(self) -> str:
        sound = self.ears.listen(self.presses)
        return "" if sound is None else self.ears.text(sound)

    def tell(self, text: str) -> None:
        print(f"  {text}")
        self.mouth.say(text)

    def sure(self, text: str) -> bool:
        self.tell(text)
        print("  (say haan or yes, anything else is a no)")
        answer = self.hear()
        print(f"  heard: {answer or 'nothing'}")
        return is_yes(answer)

    def once(self, handle: Callable[..., bool]) -> None:
        """One command, from the beep to the answer."""
        try:
            sound = self.ears.listen(self.presses)
            if sound is None:
                self.tell(f"I heard nothing. The microphone is {self.ears.mic}.")
                return
            started = time.perf_counter()
            text = self.ears.text(sound)
            print(f"\n> {text}   ({time.perf_counter() - started:.1f} s)")
            if text:
                handle(text, spoken=True)
            else:
                self.tell("I didn't catch that.")
        except Cant as problem:
            self.tell(str(problem))
        empty(self.presses)

    def run(self, handle: Callable[..., bool]) -> None:
        """Until Ctrl+C."""
        while True:
            try:
                self.presses.get(timeout=0.5)  # short, so that Ctrl+C works
            except queue.Empty:
                continue
            self.once(handle)
