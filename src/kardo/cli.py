"""Type a command, and it is done. Risky ones ask first.

.\\kardo            opens the prompt
.\\kardo --app      opens the app
.\\kardo --voice    listens when you press the shortcut key
.\\kardo --dry      only shows what would happen
.\\kardo clip kar   does one command and stops
"""

import argparse
import ctypes
import secrets
import subprocess
import sys

from logloom import setup

from kardo import actions, apps, brain, config, info, junk, later, naming, skills, writer
from kardo.actions import direct
from kardo.actions import short as show
from kardo.gemini import Gemini
from kardo.learn import NOT_FOR_BOLCHAAL, Memory
from kardo.problem import Broken, Cant, Declined, Unknown
from kardo.questions import for_gemini, question
from kardo.super_word import SuperWord
from kardo.windows import TITLE, plain

HELP = """Type a command, like:  yt pe kesariya laga
/clip_save or /open_app app=obs  does an action directly, without the model.
Empty line = stop."""


def copied(text: str, steps: list[dict]) -> None:
    """Every detail must come from the sentence. If not, the model made it up."""
    said = plain(text)
    for step in steps:
        for key, value in step.items():
            for word in value if isinstance(value, list) else [value]:
                if key != "action" and plain(str(word)) not in said:
                    raise Cant(f"I heard {word}, but you didn't say that. Say it another way.")


def sure(text: str) -> bool:
    return input(f"  {text}\n  (yes/no) ").strip().lower() in ("yes", "y", "haan", "ha")


class Kardo:
    def __init__(self, settings: dict, dry: bool = False):
        self.settings, self.dry = settings, dry
        self.sure, self.tell = sure, lambda text: print(f"  {text}")  # voice and app use their own
        self.finished = lambda record: None  # the app shows these
        actions.SETTINGS.update(settings)
        self.memory = Memory(config.PERSONAL / "learned.json", settings["bolchaal"])
        self.gemini = actions.GEMINI = Gemini(
            config.PERSONAL / "gemini.key",
            settings["gemini_model"],
            settings["gemini_search"],
            settings["writer_model"],
        )
        actions.WRITER = writer.Writer(self)
        self.ask = lambda text: input(f"  {text}\n  ")  # an answer in words
        self.show_script = lambda name, script: print(f"\n--- {name} ---\n{script}\n---")
        self.loom = setup("kardo", directory=config.PERSONAL / "logs", console=None, backups=20)
        self.log = self.loom.channel("actions")
        skills.LOG = self.loom.channel("skills")
        self.gemini.hide = lambda key: self.loom.add_secret(key) if len(key) >= 4 else None
        if self.gemini.key:
            self.gemini.hide(self.gemini.key)
        self.super = SuperWord(config.PERSONAL / "super-word.key")
        self.super.keep_out = self.gemini.hide
        for spelling in self.super.spellings:
            self.super.keep_out(spelling)
        self.click_only = False  # whether the question being asked needs a click
        self.patient = False  # whether there is a script to read before answering
        self.super_used = False  # the app sets this, if the super word answered the question
        self.guessed = False  # True if this was a question, and not a command
        self.before = ""  # the last command that worked, in case you say undo

    def understand(self, text: str) -> list[dict]:
        self.guessed = False
        if text.startswith("/"):
            return direct(text)
        if steps := self.memory.answer(text):
            return steps
        if steps := skills.understand(text):
            return steps
        if steps := writer.understand(text):
            return steps
        if steps := junk.understand(text):
            return steps
        if name := naming.new_name(text):
            return [{"action": "change_wake_word", "name": name}]
        if word := info.topic(text):
            self.guessed = True  # bolchaal has no such action, and doesn't need one
            return [{"action": "pc_info", "about": word}]
        steps = brain.ask(text, self.settings["model"], self.settings["use_gpu"])
        copied(text, steps)
        if steps == [{"action": "none"}]:
            if self.gemini.key and for_gemini(text):
                self.guessed = True
                return [{"action": "ask_gemini", "question": text}]
            if self.settings["search_questions"] and (query := question(text)):
                self.guessed = True
                return [{"action": "web_search", "query": query}]
        return steps

    def handle(self, heard: str, spoken: bool = False, guest: str = "") -> bool:
        """Understands one sentence and does it. True if everything worked.

        guest = the name of somebody who isn't the owner. They can't do anything risky.
        """
        # The same trace on everything this sentence causes, so the logs show what belongs together.
        with self.loom.context(trace=secrets.token_hex(4)):
            good, offer = self._handle(heard, spoken, guest)
            while offer:  # one yes can lead to the next question: write it, then repair it
                good, offer = self._handle(heard, spoken, guest, offer)
            return good

    def confirm(self, text: str, click: bool, twice: bool = False, patient: bool = False) -> None:
        """Asks, and raises Declined unless it is a yes. Saying the super word is twice already."""
        for ask in (text, "This installs something or changes settings. Really sure?"):
            self.click_only, self.super_used, self.patient = click, False, patient
            try:
                if not self.sure(ask):
                    raise Declined("OK, stopped.")
            finally:
                self.click_only = self.patient = False
            if self.super_used:
                self.super_spoken = True
                self.log.warning("super_word.used", instead_of="click")
            if not twice or self.super_used:
                return

    def start_by_itself(self, name: str, why: str) -> bool:
        """A skill whose time has come. It goes the same way as if you had asked for it."""
        with self.loom.context(trace=secrets.token_hex(4)):
            return self._handle(f"{name} ({why})", False, "", skill=name)[0]

    def _handle(
        self, heard: str, spoken: bool, guest: str, offer: list[dict] | None = None, skill: str = ""
    ) -> tuple[bool, list[dict] | None]:
        """(whether it worked, what to offer next). offer = steps that kardo suggests itself."""
        text = self.memory.repair(heard) if spoken else heard
        if text != heard:
            print(f"  you mean: {text}")
        meant, steps, done, why, message = [], [], [], None, ""
        level, crash, after = "info", None, None
        self.super_spoken = False
        try:
            if skill:
                self.guessed = True  # nobody said it, so there is nothing to learn
                meant = steps = [{"action": "run_skill", "name": skill}]
                skills.may_start(skill)
            elif offer:
                self.guessed = True
                meant = steps = offer
            else:
                meant = steps = self.understand(text)
            print(f"  = {show(steps)}")
            if (whole := actions.expand(steps)) != steps:
                steps = whole
                print(f"  = {show(steps)}")
            for step in steps:
                actions.check(step)
            if guest and any(actions.ACTIONS[step["action"]].risky for step in steps):
                raise Cant("Only the owner can do that.")
            actions.start()
            for step in steps:
                if self.dry:
                    continue
                if ask := actions.question(step):
                    self.confirm(ask, actions.needs_click(step), actions.needs_two(step))
                message = actions.run(step)
                done.append(step["action"])
                self.tell(message)
        except Cant as problem:
            why = str(problem)
            level = "info" if isinstance(problem, Declined) else "warning"
            if self.gemini.key and not guest and not skill and not self.dry:
                if isinstance(problem, Unknown):
                    after = [{"action": "make_skill", "request": text}]
                elif isinstance(problem, Broken):
                    after = [{"action": "repair_skill", "name": problem.skill}]
            self.tell(why)
        except Exception as problem:  # one failed action must not end the program
            level, crash = "error", problem
            why = f"That didn't work: {type(problem).__name__}: {problem}"
            self.tell(why)
        result = "stopped" if why else "done"
        self.log.log(
            level,
            result,
            exc=crash,
            spoken=spoken,
            by_itself=bool(skill),
            super_word=self.super_spoken,
            heard=heard,
            text=text,
            steps=steps,
            done=done,
            why=why,
            dry=self.dry,
            guest=guest,
        )
        # A guess is no good example, and a guest doesn't talk like you.
        if not why and not self.dry and not self.guessed and not guest:
            self._learn(text, meant)
        self.finished(
            {
                "heard": heard,
                "text": text,
                "steps": meant,
                "why": why,
                "dry": self.dry,
                "said": message,
                "guest": guest,
            }
        )
        return not why, after

    def _learn(self, text: str, steps: list[dict]) -> None:
        names = {step["action"] for step in steps}
        if "undo" in names:
            self.memory.wrong(self.before)
        elif names & NOT_FOR_BOLCHAAL:
            self.before = ""  # so that undo doesn't blame the command before it
        elif not names & {"none", "clarify"} and not text.startswith("/"):
            self.memory.used(text, steps)
            self.before = text


def listen(kardo: Kardo) -> int:
    from kardo import voice  # only here, because the speech parts take a while to load

    settings = kardo.settings
    print("Loading the speech model...")
    ears = voice.Ears(config.PERSONAL / "speech", settings["mic"])
    presses = voice.watch_key(settings["key"])
    talk = voice.Talk(ears, voice.Mouth(settings["speak"]), presses)
    kardo.sure = lambda text: sure(text) if kardo.click_only else talk.sure(text)
    kardo.tell = talk.tell

    def ask(text: str) -> str:
        talk.tell(text)
        return talk.hear()

    kardo.ask = ask
    print(f"Microphone: {ears.mic}")
    print(f"Ready. Press {settings['key']}, wait for the beep and speak. Ctrl+C = stop.")
    print("DRY RUN: nothing is carried out." if kardo.dry else "")

    def handle(text: str, spoken: bool) -> bool:
        return kardo.handle(kardo.super.hide(text), spoken=spoken)

    talk.run(handle)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="kardo", description="Does what you say, in Hinglish.")
    parser.add_argument("--dry", action="store_true", help="only show what would happen")
    parser.add_argument("--app", action="store_true", help="open the app, without this window")
    parser.add_argument("--install", action="store_true", help="put the app in the Start menu")
    parser.add_argument("--voice", action="store_true", help="talk to it with a shortcut key")
    parser.add_argument("words", nargs="*", help="one command. Leave it out for the prompt")
    options = parser.parse_args()
    if options.app or options.install:
        from kardo import app

        if options.install:
            print(app.install())
        else:
            subprocess.Popen(app.command())
        return 0
    ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
    kardo = None
    try:
        kardo = Kardo(config.load(), options.dry)
        brain.start()
        if options.words:
            good = kardo.handle(" ".join(options.words))
            if later.waiting():
                input(f"  Waiting: {', '.join(later.waiting())}. Enter = cancel and stop. ")
            return 0 if good else 1
        apps.installed()
        for problem in skills.load()[1]:
            print(f"A skill doesn't work. {problem}")
        if options.voice:
            return listen(kardo)
        print(HELP + ("\nDRY RUN: nothing is carried out." if options.dry else ""))
        while True:
            line = input("\n> ").strip()
            if line:
                kardo.handle(line)
            elif not later.waiting() or sure(f"Stop and forget {', '.join(later.waiting())}?"):
                return 0
    except Cant as problem:
        print(problem)
        return 1
    except (KeyboardInterrupt, EOFError):
        print()
        return 0
    finally:
        if kardo:
            kardo.loom.close()


if __name__ == "__main__":
    sys.exit(main())
