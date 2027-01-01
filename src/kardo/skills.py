"""Things you taught kardo. Each is a folder in personal/skills with a skill.toml and a run.ps1.

What you say only picks a skill. It is never given to the script. A new or changed skill always asks
first, and the files you said yes to are remembered by their fingerprint in personal/skills.json.
"""

import difflib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from logloom import Loom

from kardo import config, off_limits, script_check, starts
from kardo.learn import write
from kardo.problem import Broken, Cant
from kardo.questions import CALLS
from kardo.windows import plain

LIST = {"skills", "skills dikha", "skills dikhao", "skills batao", "show skills", "list skills"}
LIST |= {"mere skills", "mere skills dikhao", "show my skills", "my skills"}
KINDS = {"name": str, "say": list, "about": str, "ask_first": bool, "timeout": int}
KINDS |= {"start": list, "double_check": bool}
ALIKE = 0.8  # how alike two words must be, from 0 to 1. Speech-to-text spells as it likes
LONGEST = 600  # seconds
TAIL = 3500  # letters of a script's output that are logged. The end says what went wrong
LOG = Loom("kardo").channel("skills")  # cli.py puts the one that writes to files here
_asked: dict[str, str] = {}  # the fingerprint that a question was about
_reports: dict[str, script_check.Report] = {}  # by fingerprint, because a check takes a second
failed: dict[str, str] = {}  # what a skill wrote when it failed, to repair it


@dataclass(frozen=True)
class Skill:
    name: str
    say: tuple[str, ...]
    about: str
    ask_first: bool
    timeout: int
    folder: Path
    start: tuple[starts.Start, ...] = ()
    double_check: bool = False

    @property
    def script(self) -> Path:
        return self.folder / "run.ps1"

    def print(self) -> str:
        """Changes when any file of the skill does."""
        whole = hashlib.sha256()
        for file in sorted(path for path in self.folder.rglob("*") if path.is_file()):
            whole.update(str(file.relative_to(self.folder)).encode() + b"\0")
            whole.update(hashlib.sha256(file.read_bytes()).digest())
        return whole.hexdigest()


def read(folder: Path) -> Skill:
    try:
        said = tomllib.loads((folder / "skill.toml").read_text(encoding="utf-8-sig"))
    except OSError:
        raise Cant("skill.toml is missing.") from None
    except ValueError as error:
        raise Cant(f"skill.toml has a mistake in it: {error}") from None
    for key, value in said.items():
        if key not in KINDS or type(value) is not KINDS[key]:
            raise Cant(f"{key} is not a setting, or its value is wrong.")
    if missing := [key for key in ("name", "say", "about") if not said.get(key)]:
        raise Cant(f"{missing[0]} is missing.")
    if not plain(said["name"]):
        raise Cant("The name needs normal letters.")
    for phrase in said["say"]:
        if not isinstance(phrase, str) or not phrase.isascii() or len(_words(phrase)) < 2:
            raise Cant("Every phrase in say needs two words or more, in normal letters.")
    timeout = said.get("timeout", 120)
    if not 1 <= timeout <= LONGEST:
        raise Cant(f"timeout must be from 1 to {LONGEST} seconds.")
    ask = said.get("ask_first", True)
    if not all(isinstance(text, str) for text in said.get("start", [])):
        raise Cant(f"start is wrong. {starts.HELP}")
    start = tuple(starts.read(text) for text in said.get("start", []))
    skill = Skill(
        said["name"],
        tuple(said["say"]),
        said["about"],
        ask,
        timeout,
        folder,
        start,
        said.get("double_check", False),
    )
    if not skill.script.is_file():
        raise Cant("run.ps1 is missing.")
    return skill


def load() -> tuple[list[Skill], list[str]]:
    """Every skill, and what is wrong with the ones that don't work. Read again each time, so a new
    one works at once."""
    good: dict[str, Skill] = {}
    wrong = []
    place = config.PERSONAL / "skills"
    for folder in sorted(place.iterdir()) if place.is_dir() else []:
        if not folder.is_dir():
            continue
        try:
            skill = read(folder)
            if plain(skill.name) in good:
                raise Cant(f"Another skill is called {skill.name} too.")
            good[plain(skill.name)] = skill
        except (Cant, OSError) as problem:
            wrong.append(f"{folder.name}: {problem}")
    return list(good.values()), wrong


def _words(text: str) -> list[str]:
    return [word for word in plain(text).split() if word not in CALLS]


def _same(said: list[str], phrase: list[str]) -> bool:
    """The same words, maybe spelled a little differently. An extra one, like "mat", is a no."""
    if "".join(said) == "".join(phrase):  # "set up" and "setup"
        return True
    return len(said) == len(phrase) and all(
        a == b
        # The first letter must fit, or "unlock" would be "lock".
        or (a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= ALIKE)
        for a, b in zip(said, phrase)
    )


def same_words(text: str, phrase: str, extra: set[str]) -> bool:
    """For built-in phrases. Words in extra may follow: "junk saaf kar" and "junk saaf kar do"."""
    said = _words(text)
    while said and said[-1] in extra:
        said = said[:-1]
    return bool(said) and _same(said, _words(phrase))


def understand(text: str) -> list[dict] | None:
    """The step for this sentence, if a skill has a phrase like it."""
    if any(letter.isalpha() and not letter.isascii() for letter in text):
        return None  # plain() would drop those words, and one could be a "no"
    if plain(text) in LIST:
        return [{"action": "list_skills"}]
    said = _words(text)
    if not said:
        return None
    found = [s for s in load()[0] if any(_same(said, _words(phrase)) for phrase in s.say)]
    if len(found) > 1:
        exact = [s for s in found if any(said == _words(phrase) for phrase in s.say)]
        if len(exact) != 1:
            raise Cant(f"That fits more than one skill: {', '.join(s.name for s in found)}.")
        found = exact
    return [{"action": "run_skill", "name": found[0].name}] if found else None


def find(name: str) -> Skill:
    for skill in load()[0]:
        if plain(skill.name) == plain(name):
            return skill
    raise Cant(f"I have no working skill called {name}. Say: skills dikhao")


def _approved() -> dict[str, str]:
    try:
        saved = json.loads((config.PERSONAL / "skills.json").read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}  # then it only asks again


def question(name: str) -> str:
    """What to ask first. Empty if it is harmless and you approved exactly these files."""
    skill = find(name)
    now = skill.print()
    _asked[plain(name)] = now
    if _approved().get(plain(name)) != now:
        alone = f" It also starts by itself, {_starts(skill)}." if skill.start else ""
        does = f" {text}" if (text := _report(skill).text()) else ""
        return (
            f"The skill {skill.name} is new or was changed. {skill.about}.{does}{alone} Run it?"
            f"\n{skill.script}"
        )
    return f"{skill.about}. Should I?" if skill.ask_first or skill.double_check else ""


def _report(skill: Skill) -> script_check.Report:
    if (now := skill.print()) not in _reports:
        _reports[now] = script_check.of_file(skill.script)
    return _reports[now]


def is_double(name: str) -> bool:
    """Installs something or changes settings, so one yes isn't enough."""
    skill = find(name)
    return skill.double_check or (is_new(name) and _report(skill).double)


def approve(skill: Skill) -> None:
    now = skill.print()
    write(
        config.PERSONAL / "skills.json",
        json.dumps(_approved() | {plain(skill.name): now}, indent=1),
    )
    LOG.info("skill.approved", skill=skill.name, files=now)


def is_new(name: str) -> bool:
    """New or changed since you approved it."""
    return _approved().get(plain(name)) != find(name).print()


def _starts(skill: Skill) -> str:
    return " and ".join(start.text for start in skill.start)


def may_start(name: str) -> None:
    """Nobody may be there to answer, so only exactly what you approved starts by itself."""
    skill = find(name)
    if skill.double_check:
        raise Cant(f"{skill.name} needs your yes every time, so it can't start by itself.")
    if is_new(name):
        raise Cant(
            f"{skill.name} should start now, but it is new or was changed. "
            f"Say {skill.say[0]} once, to check it."
        )


def run(name: str) -> str:
    skill = find(name)
    now = skill.print()
    if _approved().get(plain(name)) != now:
        if _asked.get(plain(name)) != now:
            raise Cant(f"{skill.name} was changed just now. Say it again.")
        approve(skill)
    with LOG.span("skill.run", level="info", skill=skill.name) as result:
        code, text = start(skill)
        result["code"] = code
        result["output"] = text[-TAIL:]
        result["output_cut"] = len(text) > TAIL
        if code is None:
            why = f"{skill.name} took longer than {skill.timeout} seconds, so I stopped it."
        elif code:
            why = f"{skill.name} didn't work. {reason(text)}"
        else:
            failed.pop(plain(name), None)
            return _answer(text) or f"Done: {skill.name}."
        failed[plain(name)] = f"{why}\n{text[-TAIL:]}"
        raise Broken(why, skill.name)


def _answer(text: str) -> str:
    """The last line that the script wrote, if it is something to say."""
    lines = text.strip().splitlines()
    return lines[-1].strip()[:300] if lines else ""


def reason(text: str) -> str:
    """The useful part of what a script wrote. PowerShell adds lines about where it went wrong."""
    text = re.split(r"\n\s*(?:At .+:\d+ char:\d+|\+ )", text.replace("\r", ""))[0].strip()
    if re.search(r"\.ps1 : ", flat := " ".join(text.split())):
        return flat.rsplit(".ps1 : ", 1)[1][:200]
    return text.split("\n")[-1].strip()[:200] or "It gave no reason."


def start(skill: Skill) -> tuple[int | None, str]:
    """Runs the script. Gives its exit code, None if it was stopped, and what it wrote."""
    command = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    # A file and not a pipe: a program the script opens could keep a pipe open for hours.
    with tempfile.TemporaryFile() as out:
        script = subprocess.Popen(
            [*command, "-File", str(skill.script)],
            cwd=skill.folder,
            env=os.environ | {"KARDO_OFF_LIMITS": off_limits.for_scripts()},
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            code = script.wait(skill.timeout)
        except subprocess.TimeoutExpired:
            script.kill()
            script.wait()
            code = None
        out.seek(0)
        return code, out.read().decode("utf-8", "replace")


def show() -> str:
    good, wrong = load()
    names = ", ".join(skill.name for skill in good)
    count = f"{len(good)} skill{'' if len(good) == 1 else 's'}"
    lines = [f"You have {count}: {names}." if good else "You have no skills yet."]
    for skill in good:
        alone = f". Starts by itself {_starts(skill)}" if skill.start else ""
        lines.append(f"{skill.name}: say {skill.say[0]}{alone}")
    lines += [f"Broken: {problem}" for problem in wrong]
    return "\n".join(lines)
