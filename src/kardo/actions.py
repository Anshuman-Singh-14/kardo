"""Every action this program can do. Anything that isn't here can't happen.

The model only picks a name and copies words from your sentence. Those words are used to look up an
app or as text in a web address, never as a command. To add an action, write a function with @do.
"""

import inspect
import re
import time
import winsound
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from kardo import apps, later, obs, radio, sound, web, when, windows
from kardo.problem import Cant


@dataclass(frozen=True)
class Action:
    job: Callable
    risky: Callable[..., str] | None  # gives the question to ask first


ACTIONS: dict[str, Action] = {}
NOT_YET = {"start_mode", "find_file", "resize_images", "convert_images", "zip_files"}
NOT_YET |= {"clean_folder", "undo"}
SETTINGS: dict = {}  # filled by cli.py
_obs_opened = 0.0


def do(name: str, ask: Callable[..., str] | None = None):
    def add(job: Callable) -> Callable:
        ACTIONS[name] = Action(job, ask)
        return job

    return add


def check(step: dict) -> None:
    """Refuses anything with an unknown name or wrong details, before the first step runs."""
    name = step.get("action")
    if name in NOT_YET:
        raise Cant(f"I understood {name}, but I can't do that one yet.")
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


def question(step: dict) -> str | None:
    """What to ask before doing this, or None if it is harmless."""
    details = {key: value for key, value in step.items() if key != "action"}
    ask = ACTIONS[step["action"]].risky
    return ask(**details) if ask else None


def run(step: dict) -> str:
    details = {key: value for key, value in step.items() if key != "action"}
    return ACTIONS[step["action"]].job(**details)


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
    return f"{kind} at {later.clock(at)}. Keep this window open. Say cancel to stop it."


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


@do("volume_up")
def volume_up(amount: str = "10") -> str:
    return f"Volume {sound.set_volume(sound.volume() + percent(amount))}%"


@do("volume_down")
def volume_down(amount: str = "10") -> str:
    return f"Volume {sound.set_volume(sound.volume() - percent(amount))}%"


@do("volume_set")
def volume_set(level: str) -> str:
    return f"Volume {sound.set_volume(percent(level))}%"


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
    return f"Brightness {windows.set_brightness(windows.brightness() + percent(amount))}%"


@do("brightness_down")
def brightness_down(amount: str = "10") -> str:
    return f"Brightness {windows.set_brightness(windows.brightness() - percent(amount))}%"


@do("brightness_set")
def brightness_set(level: str) -> str:
    return f"Brightness {windows.set_brightness(percent(level))}%"


@do("screenshot")
def screenshot() -> str:
    return f"Saved {windows.screenshot()}"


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


def _ring(text: str) -> None:
    print(f"\n  *** {text} ***")
    for _ in range(3):
        winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)


@do("set_timer")
def set_timer(duration: str) -> str:
    if not when.seconds(duration):
        raise Cant(f"I'm not sure how long {duration} is. Say it like: 10 min.")
    at = when.moment(duration, datetime.now())
    later.plan(at, f"timer {duration}", lambda: _ring(f"{duration} are over"))
    return f"Timer until {at:%H:%M:%S}. Keep this window open."


@do("set_reminder")
def set_reminder(text: str, when: str | None = None) -> str:
    if when is None:
        raise Cant("When should I remind you? Say it like: 10 min baad paani peene ka yaad dilana.")
    at = _time(when)
    later.plan(at, f"reminder {text}", lambda: _ring(text))
    return f"I'll remind you at {later.clock(at)}. Keep this window open."


# --- no action ---


@do("clarify")
def clarify() -> str:
    return "That isn't clear enough. Say what exactly."


@do("none")
def none() -> str:
    return "Nothing to do."
