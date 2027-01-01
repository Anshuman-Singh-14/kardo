"""Learns new things: Gemini writes a skill, kardo checks it, and you approve it.

Gemini gets your request and the rules below, never your files or your off-limits list. What comes
back is only text until you say yes. kardo's own check says what the script does, because a
description written by Gemini could be wrong.
"""

import json
import re
import shutil
from pathlib import Path

from kardo import config, info, junk, naming, script_check, skills
from kardo.problem import Broken, Cant, Declined
from kardo.windows import plain

TRIES = 3  # scripts that Gemini may write for one request
QUESTIONS = 2  # that it may ask you
LONGEST_SCRIPT = 20_000  # letters

RULES = """\
You write small PowerShell 5.1 scripts for kardo, a voice assistant on one person's Windows 11 PC.
They speak Hinglish or English, and speech-to-text may have misheard a word.

Answer with kind:
- "skill": name, say, about and script are filled in.
- "ask": the request is unclear and a wrong guess would matter. Put one short question in text.
- "cannot": no script under these rules can do it. Put the reason in text, in one short sentence.
Leave fields that you don't need empty.

name: two or three lower-case words. say: three to five phrases that the person might say for it, in
Hinglish or English, each of two words or more, only the letters a to z. about: one plain sentence
about everything the script does and changes. It is read out loud before they approve it.

Rules for the script:
- It is complete and runs without anybody at the keyboard. No Read-Host, no message boxes.
- Start it with $ErrorActionPreference = 'Stop'.
- The last line it writes with Write-Output is read out loud, so make it a short, useful sentence.
- If it can't do its job, it writes the reason with Write-Output as the last line, then exit 1.
- Find folders with [Environment]::GetFolderPath, never with a made-up user name.
- Never delete for good. If files must go, use Add-Type -AssemblyName Microsoft.VisualBasic, then
  [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile(
  $path, 'OnlyErrorDialogs', 'SendToRecycleBin')
- $env:KARDO_OFF_LIMITS holds folders and files, separated by ;, that the script must not read,
  change or list. If it looks through folders, skip everything that is one of them or inside one.
- Never overwrite a file that is already there.
- No administrator rights, passwords, payments, messages to people, scheduled tasks or autostart.
- No other interpreters, no Invoke-Expression, and no command whose name is in a variable.
  Everything it does must be readable in the script.
- The internet, installing programs and changing settings only if the request needs it.
- Don't guess a path, a program or a setting. Look whether it exists, or ask."""

SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["skill", "ask", "cannot"]},
        "text": {"type": "string"},
        "name": {"type": "string"},
        "say": {"type": "array", "items": {"type": "string"}},
        "about": {"type": "string"},
        "script": {"type": "string"},
    },
    "required": ["kind", "text", "name", "say", "about", "script"],
}

NOT = {"mat", "nahi", "nahin", "not", "dont", "never"}
NEW = [
    r"(?:(?:ek|naya|nayi|new|a) )*skill (?:bana|banao|likh|likho)(?: (?:de|do|le|lo))?"
    r"(?: (?:jo|ki|that|which|to|for))? (?P<what>.+)",
    r"(?:(?:ye|yeh) )?(?:seekh|sikh)(?: (?:le|lo))?(?: (?:ki|ke))? (?P<what>.+)",
    r"(?:make|create|write|build)(?: me)? (?:a |an )?(?:new )?skill (?:that|which|to|for) "
    r"(?P<what>.+)",
    r"learn (?:how )?to (?P<what>.+)",
]
FIX = [
    r"(?:fix|repair) (?:the |my )?(?P<what>.+?) skill",
    r"(?P<what>.+?) skill (?:theek|thik|fix|repair) (?:kar|karo|karde|kardo)(?: (?:de|do))?",
]


def understand(text: str) -> list[dict] | None:
    """ "skill bana jo ..." and "fix the ... skill", for when you ask for it yourself."""
    words = plain(text).split()
    while words and words[0] in skills.CALLS:
        words = words[1:]
    if NOT & set(words) or "don't" in text.lower():
        return None
    for ways, action, key in ((FIX, "repair_skill", "name"), (NEW, "make_skill", "request")):
        for way in ways:
            if found := re.fullmatch(way, " ".join(words)):
                return [{"action": action, key: found["what"]}]
    return None


def _line(text: object, longest: int = 300) -> str:
    return " ".join(str(text).split())[:longest]


class Writer:
    """Uses kardo's own way of asking, so that a click, your voice and the terminal all work."""

    def __init__(self, kardo):
        self.kardo = kardo

    def ready(self) -> None:
        if not self.kardo.gemini.key:
            raise Cant("To learn new things I need Gemini. Click Connect Gemini in my window.")

    def make(self, request: str) -> str:
        self.ready()
        return self._learn([f"The request: {request}"], request)

    def repair(self, name: str) -> str:
        self.ready()
        skill = skills.find(name)
        wrote = skills.failed.get(plain(skill.name))
        if wrote is None:
            wrote = self.kardo.ask("What is wrong with it?")
            if not wrote.strip():
                raise Declined("OK, I leave it as it is.")
        script = skill.script.read_text(encoding="utf-8-sig", errors="replace")
        notes = [
            f"This skill, {skill.name}, doesn't work. It is for: {skill.about}",
            f"Its script:\n{script}",
            f"What went wrong:\n{wrote[-skills.TAIL :]}",
            "Repair the script and answer with the whole of it. Change only what is needed. If the "
            "script can't be the reason, answer cannot and say what the person should do.",
        ]
        return self._learn(notes, "", skill)

    def _learn(self, notes: list[str], request: str, old: skills.Skill | None = None) -> str:
        draft = config.PERSONAL / "skill-drafts" / "draft"
        try:
            skill, report = self._write(notes, request, draft, old)
            before = skill.print()
            self._approve(skill, report, old)
            if skill.print() != before:
                raise Cant("The script was changed while you were reading it. Ask me again.")
            name = self._keep(skill, old)
        finally:
            shutil.rmtree(draft, ignore_errors=True)
        try:
            return f"Learned. {skills.run(name)}"
        except Broken as problem:
            raise Broken(f"I saved it, but {problem}", name) from None

    def _write(self, notes, request, draft, old) -> tuple[skills.Skill, script_check.Report]:
        asked = tries = 0
        self.kardo.tell("Writing it. This can take a minute.")
        while tries < TRIES:
            reply = self.kardo.gemini.write(RULES, "\n\n".join(notes), SCHEMA)
            if reply["kind"] == "cannot":
                raise Cant(
                    f"I can't learn that. {_line(reply['text']) or 'Gemini gave no reason.'}"
                )
            if reply["kind"] == "ask":
                if asked == QUESTIONS:
                    tries += 1
                    notes.append("No more questions. Choose the safest meaning, or answer cannot.")
                    continue
                asked += 1
                question = _line(reply["text"])
                answer = self.kardo.ask(question)
                if not answer.strip():
                    raise Declined("OK, I don't learn it.")
                notes.append(f"You asked: {question}\nThe answer: {answer}")
                self.kardo.tell("OK, writing it.")
                continue
            tries += 1
            try:
                return self._check(reply, request, draft, old)
            except Cant as problem:
                skills.LOG.info("skill.draft_refused", number=tries, why=str(problem))
                notes.append(
                    f"Your script:\n{reply['script'][:LONGEST_SCRIPT]}\n\n"
                    f"It was refused: {problem}\nWrite it again without that."
                )
        raise Cant(
            f"Gemini didn't manage it in {TRIES} tries. Say it another way, or more exactly."
        )

    def _check(self, reply, request, draft, old) -> tuple[skills.Skill, script_check.Report]:
        """Saves the draft and looks at it. Cant says what Gemini has to change."""
        script = reply["script"].strip()
        script = re.sub(r"^```\w*\n|\n```$", "", script)
        if not script or len(script) > LONGEST_SCRIPT:
            raise Cant("The script is empty or much too long.")
        report = script_check.of_text(script)
        if report.wrong:
            raise Cant(f"It isn't correct PowerShell. {'; '.join(report.wrong[:5])}")
        if report.refused:
            raise Cant(f"The script {' and '.join(report.refused)}.")
        shutil.rmtree(draft, ignore_errors=True)
        if old:
            shutil.copytree(old.folder, draft)
            settings = (draft / "skill.toml").read_text(encoding="utf-8-sig")
            if report.double and not old.double_check:
                settings = re.sub(r"(?m)^double_check.*\n?", "", settings)
                settings = settings.rstrip() + "\ndouble_check = true\n"
        else:
            draft.mkdir(parents=True)
            settings = self._settings(reply, request, report)
        (draft / "skill.toml").write_text(settings, encoding="utf-8")
        # With a BOM, or PowerShell 5.1 reads other letters wrongly.
        (draft / "run.ps1").write_text(script + "\n", encoding="utf-8-sig")
        return skills.read(draft), report

    def _settings(self, reply, request: str, report: script_check.Report) -> str:
        name = plain(_line(reply["name"], 40))
        good, _ = skills.load()
        if not name or name in {plain(skill.name) for skill in good}:
            raise Cant(f"The name {name!r} is empty or taken. Choose another name.")
        say = [request, *map(str, reply["say"])]
        say = [plain(text) for text in say if text.isascii()]
        say = [text for text in dict.fromkeys(say) if self._free(text)][:6]
        if not say:
            raise Cant("Every phrase in say is too short, or already means something else.")
        settings = {
            "name": name,
            "say": say,
            "about": _line(reply["about"], 200).rstrip("."),
            "ask_first": bool(report.does or report.warnings),
            "double_check": report.double,
        }
        # JSON writes texts, lists and true the way TOML does.
        return "".join(f"{key} = {json.dumps(value)}\n" for key, value in settings.items())

    @staticmethod
    def _free(phrase: str) -> bool:
        if not 2 <= len([w for w in phrase.split() if w not in skills.CALLS]) <= 8:
            return False
        others = (skills.understand, junk.understand, naming.new_name, info.topic, understand)
        return not any(other(phrase) for other in others)

    def _approve(self, skill, report, old) -> None:
        said = f"{'The repaired' if old else 'New skill,'} {skill.name}."
        check = report.text() or "I found nothing risky in the script."
        when = "" if old else f' You would say "{skill.say[0]}".'
        text = (
            f"{said} {check} {skill.about}.{when} Should I save it and run it?"
            "\nThe script is in the other window."
        )
        script = skill.script.read_text(encoding="utf-8-sig")
        self.kardo.show_script(skill.name, script)
        self.kardo.confirm(text, click=True, twice=report.double, patient=True)

    def _keep(self, skill: skills.Skill, old: skills.Skill | None) -> str:
        if old:
            place = old.folder
            last = config.PERSONAL / "skills-before" / place.name
            shutil.rmtree(last, ignore_errors=True)  # only the version before this one is kept
            shutil.copytree(place, last)
            shutil.copy2(skill.script, place / "run.ps1")
            shutil.copy2(skill.folder / "skill.toml", place / "skill.toml")
        else:
            place = _unused(config.PERSONAL / "skills", plain(skill.name).replace(" ", "-"))
            place.parent.mkdir(exist_ok=True)
            shutil.copytree(skill.folder, place)
        skills.approve(skills.read(place))
        skills.failed.pop(plain(skill.name), None)
        return skill.name


def _unused(folder: Path, name: str) -> Path:
    place, number = folder / name, 2
    while place.exists():
        place, number = folder / f"{name}-{number}", number + 1
    return place
