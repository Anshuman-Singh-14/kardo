"""The app: an icon near the clock, a small pop-up, and a window with your last commands.

Three threads: the window (tkinter only allows one), the worker that does the commands, and the
icon. The worker never touches the window. It sends messages, and the window reads them.
"""

import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
import winreg
import winsound
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import comtypes
import numpy as np

from kardo import (
    actions,
    apps,
    brain,
    config,
    later,
    logs,
    off_limits,
    skills,
    sound,
    starts,
    web,
    windows,
)
from kardo.actions import short
from kardo.cli import Kardo, copied
from kardo.handsfree import HandsFree, Wake
from kardo.people import ALLOWED, IGNORED, LOWEST, OWNER, People, Printer, download
from kardo.people import MODEL as VOICE_MODEL
from kardo.problem import Cant
from kardo.super_word import TIMES as SUPER_TIMES
from kardo.windows import TITLE

DARK, LIGHT, SOFT, BLUE = "#1b1c20", "#f2f2f4", "#9a9ca5", "#3b82f6"
GREEN, ORANGE, CARD = "#22c55e", "#f59e0b", "#2a2c35"
STAY = 8000  # milliseconds that the pop-up stays
SUPER_NEEDED = 2  # times that you have to say the super word
WALK = 20  # seconds to get to your bed, before the recordings from there
READING = 300  # seconds for yes or no, when there is a script to read
ANSWER_WITHIN = 30  # seconds for yes or no. After that it is a no
KEYS = "https://aistudio.google.com/apikey"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

SETTINGS_TEXT = """# kardo's settings. Remove the # in front of a line to use it, then restart it.
# All of them are explained in README.md.

# key = "ctrl+alt+k"
# music = "spotify"
# mic = "microphone array"

# [modes]
# gaming = "open_app app=obs ; buffer_start ; volume_set level=60"
"""


class Worker(threading.Thread):
    """Listens, understands and does things. post(kind, value) tells the window about it."""

    def __init__(self, kardo: Kardo, post: Callable):
        super().__init__(daemon=True)
        self.kardo, self.post = kardo, post
        self.jobs: queue.Queue = queue.Queue()
        self.clicked: queue.Queue = queue.Queue()
        self.answers: queue.Queue = queue.Queue()
        self.presses: queue.Queue = queue.Queue()
        self.talk = None
        self.spoken = self.stopped = False
        self.by_owner = False  # hands-free, in the owner's voice. Only then the super word counts
        self.people = People(config.PERSONAL / "people.json")
        self.wake = Wake(config.PERSONAL / "wake.json")
        self.hands: HandsFree | None = None
        file = config.PERSONAL / "starts.json"
        self.starts = starts.Starts(file, datetime.now(), starts.signed_in())
        self.looked = 0.0  # when it last looked what should start
        kardo.sure, kardo.tell, kardo.ask = self.sure, self.tell, self.ask
        kardo.show_script = lambda name, script: post("script", (name, script))
        actions.EARS = self
        kardo.finished = lambda record: post("finished", record)

    def run(self) -> None:
        comtypes.CoInitialize()
        self.guard(self.prepare)
        while not self.stopped:
            if time.monotonic() - self.looked >= starts.EVERY:
                self.guard(self.look)
                self.looked = time.monotonic()
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                job = self.next_job()
            if job:
                self.guard(job)
                self.guard(self.hear_afresh)

    def look(self) -> None:
        """Starts the skills whose time has come, after what you already asked for."""
        self.people.expire(datetime.now())
        good = skills.load()[0]
        for skill, start in self.starts.due(good, datetime.now(), windows.windows):
            self.jobs.put(lambda name=skill.name, why=start.text: self.alone(name, why))

    def alone(self, name: str, why: str) -> None:
        self.spoken = self.by_owner = False  # nobody is talking to it, so it doesn't talk either
        self.kardo.start_by_itself(name, why)

    def next_job(self) -> Callable | None:
        """Waits a moment for the shortcut key or the wake word."""
        listening = self.hands and self.hands.stream
        try:
            self.presses.get(timeout=0.01 if listening else 0.2)
            return self.listen
        except queue.Empty:
            pass
        found = []
        if listening:
            self.guard(lambda: found.append(self.hands.step()))
        if not found or not found[0]:
            return None
        id, sound = found[0]
        return lambda: self.command(id, sound)

    def hear_afresh(self) -> None:
        if self.hands and self.hands.stream:
            self.hands.fresh()

    def set_hands_free(self, on: bool) -> None:
        """Turns the wake word on or off. The microphone is only on all the time while it is on."""
        if self.hands:
            self.hands.stop()
        self.hands = None
        self.post("hands", False)  # in case something below doesn't work
        if on:
            if not self.talk:
                raise Cant("Talking isn't ready. The kardo window says why.")
            printer = Printer(config.PERSONAL)
            hands = HandsFree(self.wake, self.people, printer, self.talk.ears.mic, self.post)
            hands.start()
            self.hands = hands
        self.wake.on = on
        self.wake.save()
        self.ready()

    def ready(self) -> None:
        key = self.kardo.settings["key"]
        say = f'Say "{self.wake.phrase}", or press' if self.hands else "Press"
        self.post("status", f"Ready. {say} {key} anywhere and speak.")
        self.post("hands", bool(self.hands))

    def command(self, id: str, spoken) -> None:
        """What somebody said after the wake word."""
        person = self.people.all[id]
        guest = "" if self.hands.is_owner(id) else person["name"]
        self.spoken = True
        text = self.talk.ears.text(spoken)
        if not text:
            raise Cant("I didn't catch that.")
        text = self.kardo.super.hide(text)
        if not text:
            raise Cant("Say what to do first. I ask for the super word when I need it.")
        self.post("heard", f"{person['name']}: {text}")
        self.by_owner = not guest
        try:
            self.kardo.handle(text, spoken=True, guest=guest)
        finally:
            self.by_owner = False

    def guard(self, job: Callable) -> None:
        """A problem must never end this thread, because then the app would seem dead."""
        try:
            job()
        except Exception as problem:
            text = str(problem) if isinstance(problem, Cant) else f"That didn't work: {problem!r}"
            if not isinstance(problem, Cant):
                self.kardo.loom.channel("app").error("app.problem", exc=problem)
            self.post("answer", text)

    def prepare(self) -> None:
        self.post("status", "Starting...")
        try:
            brain.start()
            brain.warm(self.kardo.settings["model"], self.kardo.settings["use_gpu"])
            apps.installed()
        except Cant as problem:
            self.post("status", str(problem))
            return
        try:
            from kardo import voice  # slow to load

            settings = self.kardo.settings
            ears = voice.Ears(config.PERSONAL / "speech", settings["mic"])
            mouth = voice.Mouth(settings["speak"])
            self.presses = voice.watch_key(settings["key"])
        except Cant as problem:
            self.post("status", f"Typing works, talking doesn't. {problem}")
            return
        self.talk = voice.Talk(ears, mouth, self.presses)
        self.talk.tell = self.tell
        if self.wake.on:
            self.set_hands_free(True)
        else:
            self.ready()
        if wrong := skills.load()[1]:
            self.post("answer", f"A skill doesn't work. {wrong[0]}")

    def can_rename(self, phrase: str) -> None:
        """Asked before the yes or no, so that you don't say yes to something impossible."""
        if not self.talk:
            raise Cant("Talking isn't ready. The kardo window says why.")
        if not self.people.owner:
            self.post("voices", phrase)
            raise Cant(
                "I don't know your voice yet. Click Record my voice in the window I opened. "
                f"That also teaches me {phrase}."
            )

    def rename(self, phrase: str) -> str:
        """Learns a new wake word from the owner. If it isn't clear, the old one stays."""
        self.can_rename(phrase)
        owner, old, was_on = self.people.owner, self.wake.phrase, bool(self.hands)
        others = [id for id in self.wake.spellings if id != owner]
        if self.hands:
            self.hands.stop()  # or it would listen to the recordings too
        try:
            # A normal sentence shows which sounds must not wake it up.
            ordinary = self._recording(READ[1], f"First, say: {READ[1]}")
            self.tell(f"Now say {phrase}, {TIMES} times. Once after each beep.")
            wakes = [
                self._recording(phrase, f"{number} of {TIMES}. Say: {phrase}", aloud=False)
                for number in range(1, TIMES + 1)
            ]
            self.post("answer", "Learning it...")
            self.wake.learn(owner, phrase, wakes, [ordinary])
        except Cant as problem:
            raise Cant(f"{problem} My wake word is still {old}.") from None
        finally:
            if was_on:
                self.set_hands_free(True)
        text = f"Done. From now on, say {self.wake.phrase}."
        if not was_on:
            text += " Hands-free is off. Tick it in my window to use it."
        if others and self.wake.phrase != old:
            text += " The other people have to record it too, under Voices."
        return text

    def learn_super(self) -> None:
        """Records the word from near, and then everything that should work from far."""
        if not self.talk:
            raise Cant("Talking isn't ready. The kardo window says why.")
        people, owner = self.people, self.people.owner
        if not owner:
            raise Cant("Record your voice first, under Voices.")
        was_on = bool(self.hands)
        if self.hands:
            self.hands.stop()
        self.spoken = True  # the questions are read out, because you'll be away from the screen
        try:
            printer = Printer(config.PERSONAL)
            word = "Say only your super word"
            near = self._several("it", word, SUPER_TIMES)
            if people.alike(owner, printer(np.concatenate(near))) < LOWEST:
                raise Cant("That didn't sound like you, so I kept nothing. Try again.")
            self.tell(
                f"Good. Now go to where you want to use it, like your bed. I'll go on in {WALK} "
                "seconds."
            )
            self._walk()
            sentences = [self._recording(text, f"Say: {text}") for text in READ[:2]]
            phrase = self.wake.phrase
            wakes = self._several(phrase, f"Say: {phrase}", SUPER_TIMES)
            far = self._several("it", word, SUPER_TIMES)
            self.tell("Learning it...")
            heard = [self.talk.ears.text(sound) for sound in near]
            self.kardo.super.learn([near, far], printer, heard)
            people.record_far(owner, printer(np.concatenate([*sentences, *wakes, *far])))
            self.wake.learn_far(owner, wakes, sentences)
        finally:
            if was_on:
                self.set_hands_free(True)
        self.tell("Done. When something needs a click, you can say your super word, twice.")

    def _walk(self) -> None:
        try:
            self.presses.get(timeout=WALK)  # the shortcut key goes on at once
        except queue.Empty:
            pass

    def _several(self, words: str, ask: str, times: int) -> list:
        return [
            self._recording(words, f"{number} of {times}. {ask}") for number in range(1, times + 1)
        ]

    def _recording(self, words: str, ask: str, aloud: bool = True):
        for _ in range(3):
            self.tell(ask) if aloud else self.post("answer", ask)
            sound = self.talk.ears.listen(self.presses)
            if sound is not None:
                return sound
        raise Cant(f"I didn't hear you say {words}.")

    def tell(self, text: str) -> None:
        silent = self.spoken and self.talk and (sound.volume() == 0 or sound.muted())
        self.post("answer", f"{text}\n(The volume is off, so I can't say it.)" if silent else text)
        if self.spoken and self.talk:
            self.talk.mouth.say(text)

    def listen(self) -> None:
        if not self.talk:
            raise Cant("Talking isn't ready. The kardo window says why.")
        self.post("listening", None)

        def handle(text: str, spoken: bool) -> None:
            text = self.kardo.super.hide(text)
            self.post("heard", text)
            self.kardo.handle(text, spoken=spoken)

        self.spoken = True
        self.talk.once(handle)

    def typed(self, text: str) -> None:
        def job() -> None:
            self.spoken = False
            self.post("heard", text)
            self.kardo.handle(text)

        self.jobs.put(job)

    def click(self, yes: bool) -> None:
        self.clicked.put(yes)
        self.presses.put(True)  # stops listening for a spoken answer

    def ask(self, text: str) -> str:
        """An answer in words: spoken if you were talking, otherwise typed."""
        self.tell(text)
        if self.spoken:
            return self.talk.hear()
        while not self.answers.empty():
            self.answers.get_nowait()
        self.post("question", text)
        try:
            return self.answers.get(timeout=READING)
        except queue.Empty:
            return ""

    def sure(self, text: str) -> bool:
        """Yes or no, by a click or, when you were talking, by voice."""
        while not self.clicked.empty():
            self.clicked.get_nowait()
        self.post("ask", text)
        try:
            if self.spoken and self.kardo.click_only:
                about = text.split("\n")[0]
                can_say = self.by_owner and self.hands and self.kardo.super
                other = ", or say your super word" if can_say else " on the screen"
                self.talk.mouth.say(f"{about} For this, click Yes{other}.")
                if can_say and (answer := self.hear_super()) is not None:
                    return answer
            if not self.spoken or self.kardo.click_only:
                return self.clicked.get(timeout=READING if self.kardo.patient else ANSWER_WITHIN)
            from kardo.voice import is_yes

            self.talk.mouth.say(text)
            answer = self.talk.hear() if self.clicked.empty() else ""
            return is_yes(answer) if self.clicked.empty() else self.clicked.get_nowait()
        except queue.Empty:
            return False
        finally:
            while not self.presses.empty():
                self.presses.get_nowait()

    def hear_super(self) -> bool | None:
        """The super word, twice, so that no single mistake is a yes. None = click."""
        from kardo.voice import is_no

        said = 0
        for _ in range(SUPER_NEEDED + 1):  # one may go wrong
            sound = self.talk.ears.listen(self.presses)
            if not self.clicked.empty() or sound is None:
                return None
            if self.kardo.super.is_it(sound, self.hands.printer):
                said += 1
                if said == SUPER_NEEDED:
                    self.kardo.super_used = True
                    return True
                self.talk.mouth.say("Once more.")
            elif is_no(self.talk.ears.text(sound)):
                return False
            else:
                self.talk.mouth.say("That wasn't it. Say only the super word.")
        self.talk.mouth.say("I'm not sure, so you have to click.")
        return None


class Popup:
    """Shows what is going on, above everything else, without taking the keyboard from a game.

    Big, at the top, with a bright border: blue = listening, green = answer, orange = a question.
    """

    def __init__(self, root: tk.Tk, answer: Callable[[bool], None], fix: Callable[[], None]):
        self.root, self.timer = root, None
        self.box = tk.Toplevel(root, bg=BLUE)
        self.box.overrideredirect(True)
        self.box.attributes("-topmost", True)
        self.box.withdraw()
        self.card = tk.Frame(self.box, bg=CARD, padx=30, pady=20)
        self.card.pack(fill="both", expand=True, padx=5, pady=5)
        tk.Frame(self.card, bg=CARD, width=560).pack()  # never narrower than this
        self.heard = tk.Label(self.card, bg=CARD, fg="#c3c6d1", font=("Segoe UI", 13))
        self.text = tk.Label(self.card, bg=CARD, fg="white", font=("Segoe UI Semibold", 20))
        for label in (self.heard, self.text):
            label.config(wraplength=760, justify="left")
            label.pack(anchor="w")
        self.yes_no = self._buttons(("Yes", lambda: answer(True)), ("No", lambda: answer(False)))
        self.wrong = self._buttons(("Wrong? Fix it", fix))
        self.box.update_idletasks()
        handle = ctypes.windll.user32.GetParent(self.box.winfo_id())
        style = ctypes.windll.user32.GetWindowLongW(handle, -20)
        # 0x08000000: never becomes the active window. 0x80: not in Alt+Tab.
        ctypes.windll.user32.SetWindowLongW(handle, -20, style | 0x08000000 | 0x80)

    def _buttons(self, *buttons) -> tk.Frame:
        row = tk.Frame(self.card, bg=CARD)
        for text, job in buttons:
            button = tk.Button(row, text=text, command=job, bg="#444754", fg="white", relief="flat")
            button.config(font=("Segoe UI", 12), padx=18, pady=4, activebackground=BLUE)
            button.pack(side="left", padx=(0, 10), pady=(12, 0))
        return row

    def show(
        self, text: str, heard: str | None = None, ask=False, wrong=False, stay=False, color=GREEN
    ) -> None:
        if heard is not None:
            self.heard.config(text=heard)
        self.box.config(bg=ORANGE if ask else color)
        # Long answers get smaller letters, so that they fit.
        size = 20 if len(text) < 120 else 15
        self.text.config(text=text[:900], font=("Segoe UI Semibold", size))
        for row, wanted in ((self.yes_no, ask), (self.wrong, wrong)):
            row.pack(anchor="w") if wanted else row.pack_forget()
        self.box.update_idletasks()
        width, height = self.box.winfo_reqwidth(), self.box.winfo_reqheight()
        x = (self.box.winfo_screenwidth() - width) // 2
        self.box.geometry(f"{width}x{height}+{x}+60")
        self.box.deiconify()
        self.box.lift()
        if self.timer:
            self.root.after_cancel(self.timer)
        stays = max(STAY, 70 * len(text))
        self.timer = None if stay else self.root.after(stays, self.box.withdraw)


class Fix:
    """Teaches kardo one sentence."""

    def __init__(self, app: "App", record: dict):
        self.app, self.record = app, record
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Fix this")
        self.said, self.does = tk.StringVar(value=record["text"]), tk.StringVar()
        self.does.set(short(record["steps"]))
        self._label(f"I heard: {record['heard']}", SOFT)
        self._label("What did you really say?")
        self._entry(self.said)
        ttk.Button(box, text="Ask the model again", command=self.again).pack(anchor="w")
        self._label("What should it do? Pick one, or write it. Put ; between two steps.")
        names = [self.form(name) for name in sorted(actions.ACTIONS)]
        names.append("start_mode mode=")
        self.pick = ttk.Combobox(box, values=names, state="readonly", width=60, height=18)
        self.pick.bind("<<ComboboxSelected>>", lambda _: self.does.set(self.pick.get()))
        self.pick.pack(fill="x", pady=(0, 6))
        self._entry(self.does)
        self._label("Copy the details from your sentence, like: music_play what=kesariya where=yt")
        row = tk.Frame(box, bg=DARK)
        row.pack(anchor="e", pady=(12, 0))
        ttk.Button(row, text="Cancel", command=box.destroy).pack(side="right")
        ttk.Button(row, text="Remember this", command=self.save).pack(side="right", padx=8)
        box.lift()
        box.focus_force()

    @staticmethod
    def form(name: str) -> str:
        return " ".join([name, *(f"{d}=" for d in actions.details(name))])

    def _label(self, text: str, color: str = LIGHT) -> None:
        label = tk.Label(self.box, text=text, bg=DARK, fg=color, font=("Segoe UI", 10))
        label.config(wraplength=520, justify="left")
        label.pack(anchor="w", pady=(8, 2))

    def _entry(self, variable: tk.StringVar) -> None:
        ttk.Entry(self.box, textvariable=variable, font=("Segoe UI", 11)).pack(fill="x", pady=4)

    def again(self) -> None:
        text, app = self.said.get().strip(), self.app

        def job() -> None:
            settings = app.kardo.settings
            steps = brain.ask(text, settings["model"], settings["use_gpu"])
            copied(text, steps)
            app.post("call", lambda: self.does.set(short(steps)))

        app.worker.jobs.put(job)

    def save(self) -> None:
        try:
            # An empty "where=" from the list just means it wasn't said.
            steps = [
                {key: value for key, value in step.items() if value not in ("", [""])}
                for step in actions.direct(self.does.get())
            ]
            for step in actions.expand(steps):
                actions.check(step)
            self.app.kardo.memory.teach(self.record["heard"], self.said.get(), steps)
        except Cant as problem:
            messagebox.showwarning(TITLE, str(problem), parent=self.box)
            return
        self.box.destroy()
        self.app.learned()


READ = (
    "volume thoda kam kar do yaar",
    "chrome khol aur youtube pe gaana laga do",
    "aaj ka mausam kaisa hai bhai",
    "ye wala band kar do aur recording chalu kar",
)
TIMES = 6  # recordings of the wake word


class Record:
    """Records somebody's voice and wake word, one sentence at a time."""

    def __init__(self, voices: "Voices", id: str | None):
        self.voices, self.id, self.worker = voices, id, voices.app.worker
        self.read: list = []
        self.wakes: list = []
        self.phrase = voices.phrase.get().strip() or self.worker.wake.phrase
        first = not self.worker.people.owner
        box = self.box = tk.Toplevel(voices.box, bg=DARK, padx=24, pady=18)
        box.title("Record a voice")
        self.name = tk.StringVar(value="Me" if first else "")
        if id:
            self.name.set(self.worker.people.all[id]["name"])
        self._label("Name", 10).pack(anchor="w")
        ttk.Entry(box, textvariable=self.name, font=("Segoe UI", 11)).pack(fill="x", pady=(2, 12))
        self.step = self._label("", 10)
        self.step.pack(anchor="w")
        self.say = self._label("", 18)
        self.say.config(fg="white", height=2)
        self.say.pack(anchor="w")
        self.note = self._label("Press Record, wait for the beep, and say it as you always do.", 10)
        self.note.pack(anchor="w", pady=8)
        self.button = ttk.Button(box, text="Record", command=self.record)
        self.button.pack(anchor="e")
        self.next()
        box.lift()

    def _label(self, text: str, size: int) -> tk.Label:
        label = tk.Label(self.box, text=text, bg=DARK, fg=SOFT, font=("Segoe UI", size))
        label.config(wraplength=520, justify="left")
        return label

    def next(self) -> None:
        number = len(self.read) + len(self.wakes) + 1
        text = READ[len(self.read)] if len(self.read) < len(READ) else self.phrase
        self.step.config(text=f"{number} of {len(READ) + TIMES}. Say:")
        self.say.config(text=text)
        self.button.config(state="normal")

    def record(self) -> None:
        self.button.config(state="disabled")
        self.note.config(text="Speak after the beep...")

        def job() -> None:
            text, heard = "Good. Next one.", None
            try:
                if not self.worker.talk:
                    raise Cant("Talking isn't ready. The kardo window says why.")
                heard = self.worker.talk.ears.listen(self.worker.presses)
                if heard is None:
                    text = "I heard nothing. Try again, a bit louder."
            except Cant as problem:
                text = str(problem)
            self.worker.post("call", lambda: self.recorded(heard, text))

        self.worker.jobs.put(job)

    def recorded(self, heard, text: str) -> None:
        if not self.box.winfo_exists():
            return
        self.note.config(text=text)
        if heard is not None:
            (self.read if len(self.read) < len(READ) else self.wakes).append(heard)
        if len(self.wakes) < TIMES:
            self.next()
            return
        self.note.config(text="Learning your voice...")
        name = self.name.get().strip()

        def job() -> None:
            try:
                text, good = self.learn(name), True
            except Cant as problem:
                text, good = str(problem), False
            self.worker.post("call", lambda: self.finished(text, good))

        self.worker.jobs.put(job)

    def learn(self, name: str) -> str:
        """In the worker, because it takes a few seconds."""
        people, wake = self.worker.people, self.worker.wake
        id = self.id or str(max(map(int, people.all), default=0) + 1)
        heard = wake.learn(id, self.phrase, self.wakes, self.read)
        printer = Printer(config.PERSONAL)
        half = TIMES // 2  # the wake word alone is too short for a good print
        parts = [*self.read, np.concatenate(self.wakes[:half]), np.concatenate(self.wakes[half:])]
        prints = [printer(part) for part in parts]
        if self.id:
            people.record(id, prints)
            people.rename(id, name)
        else:
            people.add(name, ALLOWED if people.owner else OWNER, prints)
        self.worker.set_hands_free(True)
        return f"Done. I heard the wake word in {heard} of {TIMES} recordings. Hands-free is on."

    def finished(self, text: str, good: bool) -> None:
        self.voices.fill()
        if not self.box.winfo_exists():
            return
        self.note.config(text=text)
        if good:
            self.say.config(text="All done")
            self.step.config(text="")
            self.button.config(text="Close", state="normal", command=self.box.destroy)
        else:
            self.wakes.clear()  # only the wake word has to be said again
            self.phrase = self.voices.phrase.get().strip() or self.phrase
            self.next()


class Voices:
    """The people kardo knows, and what they may do."""

    def __init__(self, app: "App", phrase: str = ""):
        self.app, self.worker = app, app.worker
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Voices")
        row = ttk.Frame(box)
        row.pack(fill="x")
        ttk.Label(row, text="Wake word").pack(side="left")
        self.phrase = ttk.Entry(row, font=("Segoe UI", 11), width=24)
        self.phrase.insert(0, phrase or self.worker.wake.phrase)
        self.phrase.pack(side="left", padx=10)
        self.note = ttk.Label(box, foreground=SOFT, wraplength=640)
        self.note.pack(anchor="w", pady=8)
        columns = {"name": ("Name", 200), "role": ("May use kardo", 190)}
        columns |= {"times": ("Heard", 80), "last": ("Last time", 160)}
        self.list = ttk.Treeview(box, columns=list(columns), show="headings", height=8)
        for name, (title, width) in columns.items():
            self.list.heading(name, text=title, anchor="w")
            self.list.column(name, width=width)
        self.list.pack(fill="both", expand=True)
        for buttons in (
            (
                ("Record my voice", self.record_owner),
                ("Add a person", lambda: Record(self, None)),
                ("Super word", self.super_word),
            ),
            (
                ("Listen", lambda: self.change(self.listen)),
                ("Allow", lambda: self.change(lambda id: self.people.set_role(id, ALLOWED))),
                ("Ignore", lambda: self.change(lambda id: self.people.set_role(id, IGNORED))),
                ("Record", lambda: self.change(lambda id: Record(self, id))),
                ("Rename", lambda: self.change(self.rename)),
                ("That's me", lambda: self.change(self.is_me)),
                ("Delete", lambda: self.change(self.delete)),
            ),
        ):
            row = ttk.Frame(box)
            row.pack(anchor="w", pady=(10, 0))
            for text, job in buttons:
                ttk.Button(row, text=text, command=self.ready_for(job)).pack(
                    side="left", padx=(0, 8)
                )
        self.fill()
        box.lift()

    @property
    def people(self) -> People:
        return self.worker.people

    def ready_for(self, job: Callable) -> Callable:
        """Everything here needs the voice model. The first click offers to download it."""

        def click() -> None:
            if (config.PERSONAL / VOICE_MODEL).exists():
                job()
                return
            question = "kardo needs a voice model for this, 26 MB from github.com. Download it?"
            if messagebox.askyesno(TITLE, question, parent=self.box):
                self.note.config(text="Downloading...")
                self.worker.jobs.put(self.download)

        return click

    def download(self) -> None:
        try:
            download(config.PERSONAL)
            text = "Downloaded. Now record your voice."
        except Cant as problem:
            text = str(problem)
        self.worker.post("call", lambda: self.note.config(text=text))

    def fill(self) -> None:
        if not self.box.winfo_exists():
            return
        self.list.delete(*self.list.get_children())
        roles = {OWNER: "everything", ALLOWED: "yes, nothing risky", IGNORED: "no, ignored"}
        for id, person in self.people.all.items():
            name = person["name"] + (" (you)" if person["role"] == OWNER else "")
            role = roles[person["role"]]
            if until := person.get("until"):
                ends = datetime.fromisoformat(until)
                role = f"no, until {ends.day} {ends:%b %H:%M}"
            row = (name, role, person["times"], person["last"])
            self.list.insert("", "end", iid=id, values=row)
        if self.people.owner:
            text = (
                "New voices that say the wake word appear here for 2 days. Listen to one, then "
                "rename, allow or ignore it to keep it. That deletes its recording."
            )
        else:
            text = "Record your voice first. The first person is the owner."
        self.note.config(text=text)

    def super_word(self) -> None:
        secret = self.worker.kardo.super
        text = (
            "A secret word, in your voice, that replaces a click. When kardo needs one, you say "
            f"the word twice.\n\nYou say it {SUPER_TIMES} times here, and then again from where "
            "you want to use it, like your bed. kardo tells you what to say, so turn the volume "
            "up.\n\nChoose one or two long words that you never say otherwise. "
        )
        if secret:
            text += "You have one already.\n\nYes = record a new one. No = remove it."
            answer = messagebox.askyesnocancel(TITLE, text, parent=self.box)
        else:
            text += "Start?"
            answer = messagebox.askyesno(TITLE, text, parent=self.box) or None
        if answer:
            self.worker.jobs.put(self.worker.learn_super)
        elif answer is False:
            secret.forget()
            self.note.config(text="Removed. Now only a click counts.")

    def record_owner(self) -> None:
        Record(self, self.people.owner)

    def change(self, job: Callable[[str], object]) -> None:
        chosen = self.list.selection()
        if not chosen or chosen[0] not in self.people.all:
            self.note.config(text="Choose a person in the list first.")
            return
        try:
            job(chosen[0])
            self.fill()
        except Cant as problem:
            self.note.config(text=str(problem))

    def listen(self, id: str) -> None:
        if not self.people.clip(id).exists():
            raise Cant("There is no recording of this voice. Only new, unsaved ones have one.")
        winsound.PlaySound(str(self.people.clip(id)), winsound.SND_FILENAME | winsound.SND_ASYNC)

    def rename(self, id: str) -> None:
        old = self.people.all[id]["name"]
        if name := simpledialog.askstring(TITLE, "Name:", initialvalue=old, parent=self.box):
            self.people.rename(id, name)

    def is_me(self, id: str) -> None:
        owner = self.people.owner
        if not owner or id == owner:
            raise Cant("Choose the other profile that is really you.")
        self.people.merge(id, owner)
        self.worker.wake.forget(id)

    def delete(self, id: str) -> None:
        person = self.people.all[id]
        question = f"Delete {person['name']} and everything kardo learned about this voice?"
        if person["role"] == OWNER:
            question += " Hands-free turns off until an owner is recorded again."
        if not messagebox.askyesno(TITLE, question, parent=self.box):
            return
        if person["role"] == OWNER:
            self.worker.jobs.put(lambda: self.worker.set_hands_free(False))
        self.people.remove(id)
        self.worker.wake.forget(id)


class OffLimits:
    """Files and folders that kardo stays out of."""

    def __init__(self, app: "App"):
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Off limits")
        self.note = ttk.Label(box, foreground=SOFT, wraplength=640)
        self.note.pack(anchor="w", pady=(0, 8))
        self.list = ttk.Treeview(box, columns=("path", "who"), show="headings", height=12)
        for name, title, width in (("path", "File or folder", 500), ("who", "", 140)):
            self.list.heading(name, text=title, anchor="w")
            self.list.column(name, width=width)
        self.list.pack(fill="both", expand=True)
        row = ttk.Frame(box)
        row.pack(anchor="w", pady=(10, 0))
        for text, job in (
            ("Add a folder", lambda: self.add(filedialog.askdirectory(parent=box))),
            ("Add a file", lambda: self.add(filedialog.askopenfilename(parent=box))),
            ("Remove", self.remove),
        ):
            ttk.Button(row, text=text, command=job).pack(side="left", padx=(0, 8))
        self.fill()
        box.lift()

    def fill(self) -> None:
        self.list.delete(*self.list.get_children())
        try:
            for path in off_limits.mine():
                self.list.insert("", "end", values=(str(path), ""))
            text = "kardo never searches, moves, zips or cleans these. A skill's script still can."
        except Cant as problem:
            text = str(problem)
        for path in off_limits.always():
            self.list.insert("", "end", values=(str(path), "always"))
        self.note.config(text=text)

    def add(self, chosen: str) -> None:
        if chosen:
            self.change(lambda: off_limits.add(Path(chosen)))

    def remove(self) -> None:
        if not (chosen := self.list.selection()):
            self.note.config(text="Choose one in the list first.")
            return
        path, who = self.list.item(chosen[0], "values")
        if who:
            self.note.config(text="This one always stays, because it can hold keys and passwords.")
        else:
            self.change(lambda: off_limits.remove(Path(path)))

    def change(self, job: Callable[[], None]) -> None:
        try:
            job()
            self.fill()
        except Cant as problem:
            self.note.config(text=str(problem))


class Script:
    """Shows a script that waits for your yes. The pop-up asks."""

    def __init__(self, app: "App", name: str, script: str):
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title(f"The script of {name}")
        box.geometry("900x560")
        text = tk.Text(box, bg=CARD, fg=LIGHT, relief="flat", padx=12, pady=10)
        text.config(font=("Consolas", 10), wrap="word")
        text.insert("1.0", script)
        text.config(state="disabled")
        text.pack(fill="both", expand=True)
        box.lift()


class Logs:
    """Everything kardo logged. Choose a line to see all that the sentence caused."""

    def __init__(self, app: "App"):
        self.app = app
        self.records: list[dict] = []
        self.shown: dict[str, dict] = {}
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Logs")
        box.geometry("1040x680")
        top = ttk.Frame(box)
        top.pack(fill="x")
        ttk.Label(top, text="Search").pack(side="left")
        self.words = ttk.Entry(top, font=("Segoe UI", 11), width=30)
        self.words.pack(side="left", padx=10)
        self.words.bind("<KeyRelease>", lambda _: self.fill())
        self.problems = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Only problems", variable=self.problems, command=self.fill).pack(
            side="left"
        )
        ttk.Button(top, text="Open folder", command=self.folder).pack(side="right")
        ttk.Button(top, text="Refresh", command=self.load).pack(side="right", padx=8)
        self.note = ttk.Label(box, text="Reading...", foreground=SOFT)
        self.note.pack(anchor="w", pady=8)
        columns = {"at": ("When", 180), "about": ("About", 320), "end": ("What", 130)}
        columns |= {"why": ("Details", 360)}
        self.list = ttk.Treeview(box, columns=list(columns), show="headings", height=10)
        for name, (title, width) in columns.items():
            self.list.heading(name, text=title, anchor="w")
            self.list.column(name, width=width)
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", lambda _: self.choose())
        self.text = tk.Text(box, bg=CARD, fg=LIGHT, relief="flat", height=14, padx=12, pady=10)
        self.text.config(font=("Consolas", 10), wrap="word", state="disabled")
        self.text.pack(fill="both", expand=True, pady=(10, 0))
        self.load()
        box.lift()

    def load(self) -> None:
        """In its own thread, because there can be many files."""

        def job() -> None:
            try:
                records, problem = logs.load(), ""
            except OSError as error:
                records, problem = [], f"I can't read the logs: {error}"
            self.app.post("call", lambda: self.loaded(records, problem))

        threading.Thread(target=job, daemon=True).start()

    def loaded(self, records: list[dict], problem: str) -> None:
        if self.box.winfo_exists():
            self.records = records
            self.fill()
            if problem:
                self.note.config(text=problem)

    def fill(self) -> None:
        self.list.delete(*self.list.get_children())
        self.show("")
        self.shown = {}
        for record in self.records:
            if self.problems.get() and not logs.is_problem(record):
                continue
            if logs.matches(record, self.words.get()):
                self.shown[self.list.insert("", "end", values=logs.row(record))] = record
        self.note.config(text=f"{len(self.shown)} of {len(self.records)}, the newest first.")

    def choose(self) -> None:
        if chosen := self.list.selection():
            found = logs.related(self.shown[chosen[0]], self.records)
            self.show("\n\n".join(map(logs.full, found)))

    def show(self, text: str) -> None:
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.config(state="disabled")

    def folder(self) -> None:
        place = config.PERSONAL / "logs"
        place.mkdir(parents=True, exist_ok=True)
        os.startfile(place)


class Connect:
    """Asks for a Gemini key. The key is never shown, logged or printed."""

    def __init__(self, app: "App"):
        self.app = app
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Gemini")
        text = (
            "Gemini answers what your model and this PC can't. Only those sentences are sent to "
            "Google, with the date and time. On the free plan, Google may use them to improve its "
            "products. Your key is encrypted by Windows and stays on this PC."
        )
        label = tk.Label(box, text=text, bg=DARK, fg=LIGHT, font=("Segoe UI", 10))
        label.config(wraplength=460, justify="left")
        label.pack(anchor="w", pady=(0, 10))
        self.key = ttk.Entry(box, show="\u2022", font=("Segoe UI", 11))
        self.key.pack(fill="x", pady=4)
        self.result = tk.Label(box, bg=DARK, fg=SOFT, font=("Segoe UI", 10), wraplength=460)
        self.result.pack(anchor="w")
        row = tk.Frame(box, bg=DARK)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Get a key", command=lambda: web.show(KEYS)).pack(side="left")
        ttk.Button(row, text="Connect", command=self.connect).pack(side="right")
        if app.kardo.gemini.key:
            self.result.config(text="Connected.")
            ttk.Button(row, text="Remove key", command=self.remove).pack(side="right", padx=8)
        box.lift()
        self.key.focus_force()

    def connect(self) -> None:
        key, app = self.key.get(), self.app
        self.result.config(text="Checking with Google...")

        def job() -> None:
            try:
                app.kardo.gemini.connect(key)
                text = "Connected. You can close this."
            except Cant as problem:
                text = str(problem)
            app.post("call", lambda: self.finished(text))

        app.worker.jobs.put(job)

    def finished(self, text: str) -> None:
        self.app.show_gemini()
        if self.box.winfo_exists():
            self.key.delete(0, "end")
            self.result.config(text=text)

    def remove(self) -> None:
        self.app.kardo.gemini.disconnect()
        self.finished("Removed.")


class App:
    def __init__(self, root: tk.Tk, kardo: Kardo):
        self.root, self.kardo = root, kardo
        self.messages: queue.Queue = queue.Queue()
        self.records: dict[str, dict] = {}
        self.last: dict | None = None
        self.script: Script | None = None
        self.worker = Worker(kardo, self.post)
        actions.alarm = lambda text: self.post("alarm", text)
        self.build()
        self.popup = Popup(root, self.worker.click, lambda: self.fix(self.last))
        self.read()

    def post(self, kind: str, value) -> None:
        """Safe from every thread."""
        self.messages.put((kind, value))

    def build(self) -> None:
        root = self.root
        root.title(TITLE)
        root.configure(bg=DARK, padx=16, pady=14)
        root.geometry("1160x580")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=DARK, foreground=LIGHT, font=("Segoe UI", 10))
        edges = {name: "#3a3c44" for name in ("bordercolor", "lightcolor", "darkcolor")}
        for kind in ("TEntry", "TCombobox", "Treeview", "Treeview.Heading"):
            style.configure(kind, **edges)
        style.configure("TButton", background="#33353c", borderwidth=0, padding=(12, 6))
        style.map("TButton", background=[("active", BLUE)])
        style.configure("TEntry", fieldbackground="#2a2b31", insertcolor=LIGHT)
        style.configure("TCombobox", fieldbackground="#2a2b31", arrowcolor=LIGHT)
        style.map("TCombobox", fieldbackground=[("readonly", "#2a2b31")])
        style.map("TCheckbutton", background=[("active", DARK)])
        style.configure("Treeview", background="#232429", fieldbackground="#232429", rowheight=28)
        style.configure("Treeview.Heading", background="#33353c")
        style.map("Treeview", background=[("selected", BLUE)])

        self.status = tk.StringVar(value="Starting...")
        ttk.Label(root, textvariable=self.status, foreground=SOFT, wraplength=780).pack(anchor="w")
        top = ttk.Frame(root)
        top.pack(fill="x", pady=10)
        self.entry = ttk.Entry(top, font=("Segoe UI", 12))
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", lambda _: self.send())
        ttk.Button(top, text="Do it", command=self.send).pack(side="left", padx=8)
        ttk.Button(top, text="Talk", command=lambda: self.worker.presses.put(True)).pack(
            side="left"
        )
        columns = {"said": ("You said", 300), "did": ("It understood", 290), "end": ("Result", 170)}
        self.list = ttk.Treeview(root, columns=list(columns), show="headings", selectmode="browse")
        for name, (title, width) in columns.items():
            self.list.heading(name, text=title, anchor="w")
            self.list.column(name, width=width)
        self.list.bind("<Double-1>", lambda _: self.fix_selected())
        self.list.pack(fill="both", expand=True)
        bottom = ttk.Frame(root)
        bottom.pack(fill="x", pady=(10, 0))
        ttk.Button(bottom, text="Wrong? Fix it", command=self.fix_selected).pack(side="left")
        self.gemini = ttk.Button(bottom, command=lambda: Connect(self))
        self.gemini.pack(side="left", padx=(8, 0))
        ttk.Button(bottom, text="Voices", command=lambda: Voices(self)).pack(side="left", padx=8)
        ttk.Button(bottom, text="Logs", command=lambda: Logs(self)).pack(side="left", padx=(0, 8))
        ttk.Button(bottom, text="Off limits", command=lambda: OffLimits(self)).pack(
            side="left", padx=(0, 8)
        )
        self.hands_free = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            bottom, text="Hands-free", variable=self.hands_free, command=self.set_hands
        ).pack(side="left")
        self.practice = tk.BooleanVar(value=self.kardo.dry)
        ttk.Checkbutton(
            bottom, text="Only show, don't do", variable=self.practice, command=self.set_practice
        ).pack(side="left", padx=14)
        self.count = ttk.Label(bottom, foreground=SOFT)
        self.count.pack(side="right")
        self.learned()
        self.show_gemini()

    def learned(self) -> None:
        number = len(self.kardo.memory)
        self.count.config(text=f"{number} {'thing' if number == 1 else 'things'} learned")

    def show_gemini(self) -> None:
        self.gemini.config(text="Gemini: on" if self.kardo.gemini.key else "Connect Gemini")

    def set_hands(self) -> None:
        wanted = self.hands_free.get()
        self.hands_free.set(not wanted)  # the worker ticks it once it really works
        if wanted and not self.worker.people.owner:
            Voices(self)
        else:
            self.worker.jobs.put(lambda: self.worker.set_hands_free(wanted))

    def set_practice(self) -> None:
        self.kardo.dry = self.practice.get()

    def send(self) -> None:
        if text := self.entry.get().strip():
            self.entry.delete(0, "end")
            self.worker.typed(text)

    def fix_selected(self) -> None:
        chosen = self.list.selection()
        self.fix(self.records[chosen[0]] if chosen else self.last)

    def fix(self, record: dict | None) -> None:
        if record:
            self.kardo.memory.wrong(record["text"])
            Fix(self, record)

    def read(self) -> None:
        """Runs in the window's thread, 20 times a second."""
        while not self.messages.empty():
            self.show(*self.messages.get_nowait())
        self.root.after(50, self.read)

    def show(self, kind: str, value) -> None:
        if kind == "call":
            value()
        elif kind == "status":
            self.status.set(value)
        elif kind == "listening":
            self.popup.show("Listening...", heard="", stay=True, color=BLUE)
        elif kind == "heard":
            self.popup.show("...", heard=value, stay=True, color=BLUE)
        elif kind == "question":
            answer = simpledialog.askstring(TITLE, value, parent=self.root)
            self.worker.answers.put(answer or "")
        elif kind == "script":
            if self.script and self.script.box.winfo_exists():
                self.script.box.destroy()
            self.script = Script(self, *value)
        elif kind == "voices":
            Voices(self, value)
        elif kind == "hands":
            self.hands_free.set(value)
        elif kind == "hide":
            self.popup.box.withdraw()
        elif kind == "ignored":
            self.popup.show(f"{value} spoke. I ignore this voice.", heard="", color=ORANGE)
        elif kind == "ask":
            self.popup.show(value, ask=True, stay=True)
        elif kind == "answer":
            self.popup.show(value)
        elif kind == "alarm":
            self.popup.show(value, heard="Time's up", stay=True)
            self.root.after(20_000, self.popup.box.withdraw)
        elif kind == "finished":
            self.last = value
            result = value["why"] or ("only shown" if value["dry"] else value["said"])
            said = f"{value['guest']}: {value['text']}" if value["guest"] else value["text"]
            row = (said, short(value["steps"]), result.split("\n")[0])
            self.records[self.list.insert("", 0, values=row)] = value
            text = self.popup.text.cget("text")
            if value["dry"]:
                text = value["why"] or f"Would do: {short(value['steps'])}"
            self.popup.show(text, wrong=True)

    # --- the icon near the clock ---

    def icon(self):
        import pystray

        def later_on(job: Callable) -> Callable:
            return lambda *_: self.post("call", job)

        item = pystray.MenuItem
        return pystray.Icon(
            TITLE,
            picture(),
            TITLE,
            pystray.Menu(
                item("Open", later_on(self.open), default=True),
                item("Talk", lambda *_: self.worker.presses.put(True)),
                item("Settings", later_on(open_settings)),
                item("Logs", later_on(lambda: Logs(self))),
                item(
                    "Start with Windows",
                    later_on(lambda: start_with_windows(not starts_with_windows())),
                    checked=lambda _: starts_with_windows(),
                ),
                pystray.Menu.SEPARATOR,
                item("Quit", later_on(self.quit)),
            ),
        )

    def open(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.entry.focus_force()

    def quit(self) -> None:
        waiting = ", ".join(later.waiting())
        if waiting and not messagebox.askyesno(TITLE, f"Stop and forget {waiting}?"):
            return
        self.root.quit()


def picture():
    """A white K with a small sound wave, on blue."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 248, 248), 56, fill=BLUE)
    draw.line((84, 64, 84, 192), fill="white", width=26)
    draw.line((156, 64, 92, 130, 156, 192), fill="white", width=26, joint="curve")
    draw.arc((130, 88, 210, 168), -50, 50, fill="white", width=14)
    return image


def open_settings() -> None:
    if not config.FILE.exists():
        config.FILE.parent.mkdir(exist_ok=True)
        config.FILE.write_text(SETTINGS_TEXT, encoding="utf-8")
    os.startfile(config.FILE, "edit")


def command() -> list[str]:
    """How Windows starts the app without a black window."""
    return [os.path.join(sys.prefix, "Scripts", "pythonw.exe"), "-m", "kardo.app"]


def starts_with_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, TITLE)
            return True
    except OSError:
        return False


def start_with_windows(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            program, *rest = command()
            line = " ".join([f'"{program}"', *rest, "--hidden"])
            winreg.SetValueEx(key, TITLE, 0, winreg.REG_SZ, line)
        else:
            winreg.DeleteValue(key, TITLE)


def install() -> str:
    """Puts kardo in the Start menu."""
    import comtypes.client

    icon = config.PERSONAL / "kardo.ico"
    icon.parent.mkdir(exist_ok=True)
    picture().save(icon, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    path = os.path.join(shell.SpecialFolders("Programs"), "kardo.lnk")
    program, *rest = command()
    link = shell.CreateShortcut(path)
    link.TargetPath, link.Arguments = program, " ".join(rest)
    link.IconLocation = str(icon)
    link.WorkingDirectory = str(config.PERSONAL.parent)
    link.Save()
    return "kardo is in the Start menu now."


def main() -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW(None, False, "kardo-app")
    if ctypes.get_last_error() == 183:  # it already exists
        ctypes.windll.user32.MessageBoxW(
            None, "kardo is already running, near the clock.", TITLE, 0
        )
        return 0
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("kardo.app")
    root = tk.Tk()
    try:
        kardo = Kardo(config.load())
    except Cant as problem:
        root.withdraw()
        messagebox.showerror(TITLE, str(problem))
        return 1
    from PIL import ImageTk

    small = ImageTk.PhotoImage(picture().resize((64, 64)))
    root.iconphoto(True, small)
    app = App(root, kardo)
    root.protocol("WM_DELETE_WINDOW", root.withdraw)  # the X only hides it
    if "--hidden" in sys.argv:
        root.withdraw()
    icon = app.icon()
    icon.run_detached()
    app.worker.start()
    try:
        root.mainloop()
    finally:
        icon.stop()
        kardo.loom.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
