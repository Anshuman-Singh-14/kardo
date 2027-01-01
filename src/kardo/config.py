"""Your own settings, in personal/config.toml. Git ignores that folder. See README.md."""

import tomllib
from pathlib import Path

from kardo.problem import Cant

PERSONAL = Path(__file__).parents[2] / "personal"
FILE = PERSONAL / "config.toml"

DEFAULTS = {
    "model": "bolchaal",
    "use_gpu": False,  # the CPU needs about a second, and games keep the whole graphics card
    "key": "ctrl+alt+k",  # press it, then speak
    "mic": "",  # part of a microphone's name. Empty = the one Windows uses
    "speak": True,  # say the answers out loud when you talk to it
    "music": "youtube",  # where to play when you don't say it: youtube or spotify
    "any_music": "top hindi songs",  # what to play when you don't say what
    "mail": "https://mail.google.com/",
    "apps": {},  # your short names: gta = "Grand Theft Auto V"
    "gemini_model": "gemini-3.5-flash-lite",  # small and quick, and has a free plan
    "writer_model": "gemini-3.8-flash",  # writes skills. Slower and better, and free too
    "gemini_search": False,  # let Gemini search the web. Only with billing, so it can cost money
    "search_questions": True,  # search Google for a question that no action fits
    "bolchaal": "",  # bolchaal's folder. Then your corrections go into its next training
    "modes": {},  # what a mode does: gaming = "open_app app=obs ; buffer_start"
    "folders": {},  # your folders: "semester 6" = "D:/college/sem6"
    "sites": {},  # your sites: "college portal" = "https://..."
}


def load() -> dict:
    if not FILE.exists():
        return dict(DEFAULTS)
    try:
        mine = tomllib.loads(FILE.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise Cant(f"personal\\config.toml has a mistake in it: {error}") from None
    for key, value in mine.items():
        if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
            raise Cant(f"personal\\config.toml: {key} is not a setting, or its value is wrong.")
    return DEFAULTS | mine
