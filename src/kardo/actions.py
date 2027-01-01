"""Every action this program can do. Anything that isn't here can't happen.

The model only picks a name and copies words from your sentence. Those words are used to look up an
app or as text in a web address, never as a command. To add an action, write a function with @do.
"""

import inspect
import re
import time
import winsound
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kardo import (
    apps,
    files,
    images,
    info,
    junk,
    later,
    naming,
    obs,
    radio,
    skills,
    sound,
    web,
    when,
    windows,
)
from kardo.gemini import Gemini
from kardo.problem import Cant
from kardo.windows import plain


@dataclass(frozen=True)
class Action:
    job: Callable
    risky: Callable[..., str] | None  # gives the question to ask first


ACTIONS: dict[str, Action] = {}
SETTINGS: dict = {}  # filled by cli.py
_obs_opened = 0.0
_files: list[Path] = []  # what the step before found or made, for "resize them and zip them"
_undo: list[tuple[str, Callable[[], str] | None]] = []  # what was done, and how to take it back
_back: Callable[[], str] | None = None


def do(name: str, ask: Callable[..., str] | None = None):
    def add(job: Callable) -> Callable:
        ACTIONS[name] = Action(job, ask)
        return job

    return add


def check(step: dict) -> None:
    """Refuses anything with an unknown name or wrong details, before the first step runs."""
    name = step.get("action")
    if name == "start_mode":
        raise Cant("A mode can't start another mode.")
    if name not in ACTIONS:
        raise Cant(f"I don't know the action {name}.")
    details = {key: value for key, value in step.items() if key != "action"}
    try:
        inspect.signature(ACTIONS[name].job).bind(**details)
    except TypeError:
        raise Cant(f"The answer for {name} has wrong details. Say it another way.") from None
    for key, value in details.items():
        values = value if key == "apps" and isinstance(value, list) else [value]
        if not values or not all(isinstance(v, str) and v.strip() for v in values):
            raise Cant(f"The answer for {name} has wrong details. Say it another way.")


def details(name: str) -> list[str]:
    """The details an action can have, like ["what", "where"]."""
    return list(inspect.signature(ACTIONS[name].job).parameters)


def question(step: dict) -> str | None:
    """What to ask before doing this, or None if it is harmless."""
    details = {key: value for key, value in step.items() if key != "action"}
    ask = ACTIONS[step["action"]].risky
    return ask(**details) if ask else None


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


def short(steps: list[dict]) -> str:
    """The other way round."""

    def one(step: dict) -> str:
        details = [
            f"{key}={', '.join(value) if isinstance(value, list) else value}"
            for key, value in step.items()
            if key != "action"
        ]
        return " ".join([str(step.get("action")), *details])

    return " ; ".join(map(one, steps))


def expand(steps: list[dict]) -> list[dict]:
    """Puts the steps of a mode, from personal/config.toml, in place of start_mode."""
    whole = []
    for step in steps:
        if step.get("action") != "start_mode":
            whole.append(step)
            continue
        said = plain(str(step.get("mode", ""))).removesuffix(" mode")
        modes = {plain(name): short for name, short in SETTINGS["modes"].items()}
        if not isinstance(short := modes.get(said), str) or not short.strip():
            raise Cant(f"The mode {said} isn't set up yet. README.md shows how, under modes.")
        whole += direct(short)
    return whole


def start() -> None:
    """A new sentence: "them" no longer means the files of the last one."""
    _files.clear()


def needs_click(step: dict) -> bool:
    """A spoken yes isn't enough for this, unless the owner used the super word."""
    return step["action"] == "run_skill" and (
        skills.is_new(step["name"]) or skills.is_double(step["name"])
    )


def needs_two(step: dict) -> bool:
    """Installing and changing settings are confirmed twice."""
    return step["action"] == "run_skill" and skills.is_double(step["name"])


def run(step: dict) -> str:
    global _back
    details = {key: value for key, value in step.items() if key != "action"}
    _back = None
    message = ACTIONS[step["action"]].job(**details)
    if step["action"] not in ("undo", "none", "clarify"):
        _undo.append((step["action"], _back))
    return message


def can_undo(back: Callable[[], str]) -> None:
    """An action calls this to say how to take it back."""
    global _back
    _back = back


def percent(text: str) -> int:
    words = {"zero": 0, "full": 100, "max": 100, "half": 50, "aadha": 50, "aadhi": 50}
    if found := re.search(r"\d+", text):
        return int(found[0])
    for word in text.lower().split():
        if word in words:
            return words[word]
    raise Cant(f"I don't know how much {text} is.")


# --- power. All of these ask first. ---

NAMES = {"shutdown": "Turn the PC off", "restart": "Restart the PC", "sleep": "Put it to sleep"}


def _time(text: str) -> datetime:
    if at := when.moment(text, datetime.now()):
        return at
    raise Cant(f"I'm not sure when {text} is. Say it like: 10 min baad, or raat 11 baje.")


def _power(kind: str, text: str | None) -> str:
    if text is None:
        windows.power(kind)
        return "OK."
    at = _time(text)
    later.plan(at, kind, lambda: windows.power(kind), power=True)
    can_undo(cancel_power)
    return f"{kind} at {later.clock(at)}. Keep kardo open. Say cancel to stop it."


def _ask_power(kind: str):
    return lambda when=None: f"{NAMES[kind]} {'at ' + later.clock(_time(when)) if when else 'now'}?"


@do("shutdown", _ask_power("shutdown"))
def shutdown(when: str | None = None) -> str:
    return _power("shutdown", when)


@do("restart", _ask_power("restart"))
def restart(when: str | None = None) -> str:
    return _power("restart", when)


@do("sleep", _ask_power("sleep"))
def sleep(when: str | None = None) -> str:
    return _power("sleep", when)


@do("cancel_power")
def cancel_power() -> str:
    gone = later.cancel_power()
    return f"Cancelled: {', '.join(gone)}." if gone else "Nothing was planned."


@do("lock_pc")
def lock_pc() -> str:
    windows.lock()
    return "Locked."


# --- sound and screen ---


def _volume(level: int) -> str:
    before = sound.volume()
    can_undo(lambda: _volume(before))
    return f"Volume {sound.set_volume(level)}%"


def _brightness(level: int) -> str:
    before = windows.brightness()
    can_undo(lambda: _brightness(before))
    return f"Brightness {windows.set_brightness(level)}%"


@do("volume_up")
def volume_up(amount: str = "10") -> str:
    return _volume(sound.volume() + percent(amount))


@do("volume_down")
def volume_down(amount: str = "10") -> str:
    return _volume(sound.volume() - percent(amount))


@do("volume_set")
def volume_set(level: str) -> str:
    return _volume(percent(level))


@do("volume_mute")
def volume_mute() -> str:
    sound.mute(True)
    return "Muted."


@do("volume_unmute")
def volume_unmute() -> str:
    sound.mute(False)
    return "Sound is on."


@do("brightness_up")
def brightness_up(amount: str = "10") -> str:
    return _brightness(windows.brightness() + percent(amount))


@do("brightness_down")
def brightness_down(amount: str = "10") -> str:
    return _brightness(windows.brightness() - percent(amount))


@do("brightness_set")
def brightness_set(level: str) -> str:
    return _brightness(percent(level))


@do("screenshot")
def screenshot() -> str:
    return f"Saved {windows.screenshot()}"


# --- files. Nothing is ever deleted or overwritten. ---


@do("find_file")
def find_file(description: str) -> str:
    found = files.find(description, SETTINGS["folders"])
    _files[:] = found[:1]
    windows.reveal(found[0])
    more = f"\n  {len(found) - 5} more." if len(found) > 5 else ""
    return "Newest first:" + "".join(f"\n    {path}" for path in found[:5]) + more


def _made(folder: Path, made: list[Path], failed: list[str]) -> str:
    _files[:] = made
    can_undo(lambda: files.recycle(folder))
    skipped = f" Skipped {len(failed)}: {', '.join(failed[:5])}." if failed else ""
    return f"{len(made)} images saved in {folder}. The originals are unchanged.{skipped}"


@do("resize_images")
def resize_images(files: str | None = None, size: str = "50%") -> str:
    return _made(*images.resize(_pick(files, images=True), size))


@do("convert_images")
def convert_images(format: str, files: str | None = None) -> str:
    return _made(*images.convert(_pick(files, images=True), format))


@do("zip_files")
def zip_files(files: str | None = None) -> str:
    made = _zip(_pick(files, images=False))
    _files[:] = [made]
    return f"Saved {made}"


def _pick(text: str | None, images: bool) -> list[Path]:
    return files.pick(text, list(_files), SETTINGS["folders"], images)


def _zip(paths: list[Path]) -> Path:
    made = files.zip_up(paths)
    can_undo(lambda: files.recycle(made))
    return made


def _ask_clean(folder: str) -> str:
    place = files.to_clean(folder, SETTINGS["folders"])
    if not (moves := files.plan(place)):
        raise Cant(f"{place} has no loose files, it's already tidy.")
    kinds = Counter(new.parent.name for _, new in moves)
    text = "".join(f"\n    {count} to {kind}" for kind, count in kinds.most_common())
    return f"Sort the {len(moves)} loose files in {place} into folders? Nothing is deleted.{text}"


@do("clean_folder", _ask_clean)
def clean_folder(folder: str) -> str:
    moves = files.plan(files.to_clean(folder, SETTINGS["folders"]))
    done = files.move(moves)
    can_undo(lambda: files.move_back(done))
    left = f" {len(moves) - len(done)} are in use and stayed." if len(done) < len(moves) else ""
    return f"Sorted {len(done)} files.{left} Say undo to put them back."


@do("clean_junk", junk.question)
def clean_junk() -> str:
    return junk.clean()


@do("empty_bin", junk.ask_empty)
def empty_bin() -> str:
    return junk.empty()


@do("undo")
def undo() -> str:
    if not _undo:
        raise Cant("There is nothing to undo since kardo was opened.")
    name, back = _undo[-1]
    if back is None:
        raise Cant(f"The last thing was {name}. I can't undo that one.")
    message = back()
    _undo.pop()
    return message


# --- connections ---


def _switch(name: str, job: Callable, *start) -> None:
    for word, on in (("on", True), ("off", False)):

        def switch(on: bool = on, word: str = word) -> str:
            job(*start, on)
            return f"{name} is {word}."

        do(f"{name.lower().replace('-', '')}_{word}")(_no_details(switch))


def _no_details(job: Callable) -> Callable:
    return lambda: job()


_switch("Wi-Fi", radio.switch, "WI_FI")
_switch("Bluetooth", radio.switch, "BLUETOOTH")
_switch("Hotspot", radio.hotspot)


# --- apps, games and the web ---


@do("open_app")
def open_app(app: str) -> str:
    global _obs_opened
    name = apps.find(app, list(apps.installed()), SETTINGS["apps"])
    if name:
        apps.launch(name)
        if name == "OBS Studio":
            _obs_opened = time.monotonic()
        return f"Opening {name}"
    if address := web.site(app, SETTINGS["sites"]):
        web.show(address)
        return f"{app} isn't installed, so I opened its website."
    raise Cant(f"I can't find {app} on this PC. Its name can be set in personal\\config.toml.")


def _windows_of(app: str) -> list[tuple[int, str, str]]:
    full = apps.find(app, list(apps.installed()), SETTINGS["apps"]) or app
    return [
        w for w in windows.windows() if any(windows.belongs(w[1], w[2], a) for a in (app, full))
    ]


def _list(found: list[tuple[int, str, str]]) -> str:
    return "".join(f"\n    {title[:70]}  ({program})" for _, program, title in found)


def _ask_close(app: str) -> str:
    if not (found := _windows_of(app)):
        raise Cant(f"{app} has no open window.")
    return f"Close {app}?{_list(found)}"


@do("close_app", _ask_close)
def close_app(app: str) -> str:
    windows.close([handle for handle, _, _ in _windows_of(app)])
    return f"Asked {app} to close. It may ask you to save."


def _others(keep: list[str]) -> list[tuple[int, str, str]]:
    kept = {handle for app in keep for handle, _, _ in _windows_of(app)}
    return [window for window in windows.windows() if window[0] not in kept]


def _ask_close_all(apps: list[str]) -> str:
    for app in apps:
        if not _windows_of(app):
            raise Cant(f"{app} isn't open, so I'd close everything. I left it all open.")
    if not (found := _others(apps)):
        raise Cant("Nothing else is open.")
    return f"Close all of these and keep {', '.join(apps)}?{_list(found)}"


@do("close_all_except", _ask_close_all)
def close_all_except(apps: list[str]) -> str:
    windows.close([handle for handle, _, _ in _others(apps)])
    return "Asked them to close. Some may ask you to save."


@do("open_mail")
def open_mail() -> str:
    web.show(SETTINGS["mail"])
    return "Opening your mail"


@do("open_site")
def open_site(site: str) -> str:
    if address := web.site(site, SETTINGS["sites"]):
        web.show(address)
        return f"Opening {address}"
    web.show(web.search(site))
    return f"I don't know the address of {site}, so I searched for it."


@do("web_search")
def web_search(query: str, where: str = "google") -> str:
    web.show(web.search(query, where))
    return f"Searching for {query}"


# --- music and video ---


@do("music_play")
def music_play(what: str | None = None, where: str | None = None) -> str:
    if what is None and where is None and sound.media("play"):
        return "Playing"
    address, message = web.play(what or SETTINGS["any_music"], where or SETTINGS["music"])
    web.show(address)
    return message


def _media(what: str, done: str) -> str:
    if not sound.media(what):
        raise Cant("Nothing is playing.")
    return done


@do("music_pause")
def music_pause() -> str:
    return _media("pause", "Paused")


@do("music_next")
def music_next() -> str:
    return _media("skip_next", "Next one")


@do("music_previous")
def music_previous() -> str:
    return _media("skip_previous", "Previous one")


# --- OBS ---


def _obs(what: str, on: bool, name: str) -> str:
    just_opened = time.monotonic() - _obs_opened < 60
    changed = obs.switch(what, on, wait=30 if just_opened else 0)
    return f"{name} is {'' if changed else 'already '}{'running' if on else 'off'}."


@do("buffer_start")
def buffer_start() -> str:
    return _obs("ReplayBuffer", True, "Replay buffer")


@do("buffer_stop")
def buffer_stop() -> str:
    return _obs("ReplayBuffer", False, "Replay buffer")


@do("record_start")
def record_start() -> str:
    return _obs("Record", True, "Recording")


@do("record_stop")
def record_stop() -> str:
    return _obs("Record", False, "Recording")


@do("clip_save")
def clip_save(duration: str | None = None) -> str:
    obs.clip()
    note = " Its length is the one set in OBS." if duration else ""
    return f"Clip saved.{note}"


# --- timers ---


def alarm(text: str) -> None:
    """The app puts its own in place, which shows it on the screen."""
    print(f"\n  *** {text} ***")


def _ring(text: str) -> None:
    alarm(text)
    for _ in range(3):
        winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)


@do("set_timer")
def set_timer(duration: str) -> str:
    if not when.seconds(duration):
        raise Cant(f"I'm not sure how long {duration} is. Say it like: 10 min.")
    at = when.moment(duration, datetime.now())
    later.plan(at, f"timer {duration}", lambda: _ring(f"{duration} are over"))
    return f"Timer until {at:%H:%M:%S}. Keep kardo open."


@do("set_reminder")
def set_reminder(text: str, when: str | None = None) -> str:
    if when is None:
        raise Cant("When should I remind you? Say it like: 10 min baad paani peene ka yaad dilana.")
    at = _time(when)
    later.plan(at, f"reminder {text}", lambda: _ring(text))
    return f"I'll remind you at {later.clock(at)}. Keep kardo open."


# --- questions about this PC ---


@do("pc_info")
def pc_info(about: str) -> str:
    return info.answer(about)


# --- questions about anything else ---

GEMINI: Gemini | None = None  # filled by cli.py


@do("ask_gemini")
def ask_gemini(question: str) -> str:
    if not GEMINI or not GEMINI.key:
        raise Cant("Gemini isn't connected. The button for it is in the kardo window.")
    if said := GEMINI.answer(question):
        return said
    if not SETTINGS["search_questions"]:
        raise Cant("That needs live information, which free Gemini can't look up.")
    web.show(web.search(question))
    return "That needs live information, so I opened a search."


# --- skills, and kardo itself ---

EARS = None  # the app's worker, which has the microphone. Filled by app.py


@do("run_skill", skills.question)
def run_skill(name: str) -> str:
    return skills.run(name)


WRITER = None  # writes skills with Gemini. Filled by cli.py


def _ask_make(request: str) -> str:
    WRITER.ready()
    return (
        f"I can't do that yet. Should I learn it? Gemini would write a script for: {request}. "
        "You see it before anything runs."
    )


@do("make_skill", _ask_make)
def make_skill(request: str) -> str:
    return WRITER.make(request)


def _ask_repair(name: str) -> str:
    WRITER.ready()
    return (
        f"Should I ask Gemini to repair {skills.find(name).name}? That sends Google its script and "
        "what went wrong. You see the new one first."
    )


@do("repair_skill", _ask_repair)
def repair_skill(name: str) -> str:
    return WRITER.repair(name)


@do("list_skills")
def list_skills() -> str:
    return skills.show()


def _ask_name(name: str) -> str:
    if not EARS:
        raise Cant("I can only change my name in the kardo app. Open it from the Start menu.")
    wanted = naming.phrase(name)
    EARS.can_rename(wanted)
    return f"Should I change my wake word to {wanted}? You'll have to say it a few times."


@do("change_wake_word", _ask_name)
def change_wake_word(name: str) -> str:
    if not EARS:
        raise Cant("I can only change my name in the kardo app. Open it from the Start menu.")
    return EARS.rename(naming.phrase(name))


# --- no action ---


@do("clarify")
def clarify() -> str:
    return "That isn't clear enough. Say what exactly."


@do("none")
def none() -> str:
    return "Nothing to do."
