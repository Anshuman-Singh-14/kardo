"""Answers questions about this PC, without the internet and without a model.

To add one, write a function with @about and the words that ask for it.
"""

import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime

import psutil

from kardo import later, radio, sound, windows
from kardo.problem import Cant
from kardo.questions import ASKING, CALLS
from kardo.windows import plain

TOPICS: dict[str, Callable[[], str]] = {}

# A PC question has only these words, a topic and maybe a question word. One other word, like "ipl"
# in "ipl ka time kya hai", and it is about something else.
SMALL = set(
    "hai he h hain abhi ab ka ki ke ko mera meri mere apna is iss ye pc laptop computer system "
    "me mein par pe pr bacha bachi bache baki baaki left khali full chal raha rahi rahe ho hua hui "
    "gaya gayi bata batao bta btao de do zara jara the my of on it s much many percent level use "
    "usage aaj today now right kaunsa konsa kaun sa si status check kar karke dikha "
    "bhara bhari free garam total c drive or off nahi current currently playing are".split()
)
WHY = {"kyu", "kyun", "kyon", "why", "how", "kaise"}  # a number doesn't answer these
ASKS = (ASKING - WHY) | {"bata", "batao", "bta", "btao", "check", "status", "dikha"}


def about(*words: str) -> Callable:
    def add(job: Callable[[], str]) -> Callable[[], str]:
        TOPICS.update(dict.fromkeys(words, job))
        return job

    return add


def topic(text: str) -> str | None:
    """The topic word if this is clearly a question about the PC, else None."""
    words = [word for word in plain(text).split() if word not in CALLS]
    topics = [word for word in words if word in TOPICS]
    if len({TOPICS[word] for word in topics}) != 1:
        return None
    others = [word for word in words if word not in TOPICS and not word.isdigit()]
    if any(word not in SMALL | ASKS for word in others) or any(w.isdigit() for w in words):
        return None
    if len(words) > 1 and not set(words) & ASKS:
        return None
    # "volume" alone could want anything. "battery" or "time" alone can only be a question.
    return topics[0] if len(words) > 1 or TOPICS[topics[0]] in ALONE else None


def answer(word: str) -> str:
    if job := TOPICS.get(plain(word)):
        return job()
    raise Cant(f"I can't look up {word} on this PC.")


def _gb(size: float) -> str:
    return f"{size / 1024**3:.0f} GB"


@about("volume", "awaaz", "awaz", "awaj", "sound")
def volume() -> str:
    return f"Volume is {sound.volume()}%{', but muted' if sound.muted() else ''}"


@about("brightness")
def brightness() -> str:
    return f"Brightness is {windows.brightness()}%"


@about("battery", "charge", "charging")
def battery() -> str:
    now = psutil.sensors_battery()
    if now is None:
        raise Cant("This PC has no battery.")
    if now.power_plugged:
        return f"Battery is at {now.percent:.0f}% and plugged in"
    # Windows gives a negative number while it is still working it out.
    minutes = now.secsleft // 60 if now.secsleft > 0 else 0
    left = f", about {minutes // 60} h {minutes % 60} min left" if minutes else ""
    return f"Battery is at {now.percent:.0f}%{left}"


@about("time", "baje", "samay")
def time() -> str:
    return f"It's {datetime.now():%I:%M %p}".replace(" 0", " ")


@about("date", "tareekh", "tarikh", "din", "day")
def date() -> str:
    now = datetime.now()
    return f"It's {now:%A}, {now.day} {now:%B %Y}"


@about("wifi", "bluetooth")
def radios() -> str:
    return ", ".join(f"{name} is {'on' if on else 'off'}" for name, on in radio.states())


@about("ram", "memory")
def memory() -> str:
    now = psutil.virtual_memory()
    return f"RAM: {_gb(now.used)} of {_gb(now.total)} used, {now.percent:.0f}%"


@about("cpu", "processor")
def cpu() -> str:
    return f"CPU is at {psutil.cpu_percent(interval=0.5):.0f}%"


@about("gpu", "graphics", "temperature", "temp")
def gpu() -> str:
    fields = "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total"
    try:
        done = subprocess.run(
            ["nvidia-smi", fields, "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        load, heat, used, total = map(str.strip, done.stdout.splitlines()[0].split(","))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        raise Cant("I can only read NVIDIA graphics cards.") from None
    room = f"{int(used) / 1024:.1f} of {int(total) / 1024:.0f} GB"
    return f"GPU is at {load}% and {float(heat):.0f} °C, {room}"


@about("storage", "space", "disk", "jagah")
def storage() -> str:
    disk = shutil.disk_usage("C:/")
    return f"{_gb(disk.free)} free of {_gb(disk.total)} on C"


@about("gaana", "gana", "song", "music")
def song() -> str:
    return sound.playing() or "Nothing is playing"


@about("timer", "timers", "reminder", "reminders")
def timers() -> str:
    return ", ".join(later.waiting()) or "No timer or reminder is running"


ALONE = {battery, time, date, memory, cpu, gpu, storage}
