"""Type a command, and it is done. Risky ones ask first.

.\\kardo            opens the prompt
.\\kardo --dry      only shows what would happen
.\\kardo clip kar   does one command and stops
"""

import argparse
import ctypes
import re
import sys

from logloom import setup

from kardo import actions, apps, brain, config, later
from kardo.problem import Cant
from kardo.windows import TITLE, plain

HELP = """Type a command, like:  yt pe kesariya laga
/clip_save or /open_app app=obs  does an action directly, without the model.
Empty line = stop."""


def direct(line: str) -> list[dict]:
    """Reads "/open_app app=obs ; buffer_start", the short way bolchaal writes answers."""
    steps = []
    for part in line.removeprefix("/").split(";"):
        name, _, rest = part.strip().partition(" ")
        pieces = re.split(r"(?:^|\s)([a-z]+)=", rest)
        step: dict = {"action": name}
        for key, value in zip(pieces[1::2], pieces[2::2]):
            value = value.strip()
            step[key] = [v.strip() for v in value.split(",")] if key == "apps" else value
        steps.append(step)
    return steps


def show(steps: list[dict]) -> str:
    def one(step: dict) -> str:
        details = [
            f"{key}={', '.join(value) if isinstance(value, list) else value}"
            for key, value in step.items()
            if key != "action"
        ]
        return " ".join([str(step.get("action")), *details])

    return " ; ".join(map(one, steps))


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
        actions.SETTINGS.update(settings)
        self.loom = setup("kardo", directory=config.PERSONAL / "logs", console=None, backups=20)
        self.log = self.loom.channel("actions")

    def handle(self, text: str) -> bool:
        """Understands one sentence and does it. True if everything worked."""
        steps, done = [], []
        try:
            if text.startswith("/"):
                steps = direct(text)
            else:
                steps = brain.ask(text, self.settings["model"], self.settings["use_gpu"])
                copied(text, steps)
            print(f"  = {show(steps)}")
            for step in steps:
                actions.check(step)
            for step in steps:
                if self.dry:
                    continue
                if (ask := actions.question(step)) and not sure(ask):
                    raise Cant("OK, stopped.")
                message = actions.run(step)
                done.append(step["action"])
                print(f"  {message}")
        except Cant as problem:
            print(f"  {problem}")
            self.log.info("stopped", text=text, steps=steps, done=done, why=str(problem))
            return False
        except Exception as problem:  # one failed action must not end the program
            print(f"  That didn't work: {type(problem).__name__}: {problem}")
            self.log.info("failed", text=text, steps=steps, done=done, why=repr(problem))
            return False
        self.log.info("done", text=text, steps=steps, done=done, dry=self.dry)
        return True


def main() -> int:
    parser = argparse.ArgumentParser(prog="kardo", description="Does what you say, in Hinglish.")
    parser.add_argument("--dry", action="store_true", help="only show what would happen")
    parser.add_argument("words", nargs="*", help="one command. Leave it out for the prompt")
    options = parser.parse_args()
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
