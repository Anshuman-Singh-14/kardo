"""No test may touch the real PC: everything that acts is replaced by a note in `did`."""

import os

import pytest

from kardo import (
    actions,
    apps,
    brain,
    config,
    files,
    gemini,
    junk,
    later,
    obs,
    radio,
    script_check,
    skills,
    sound,
    starts,
    windows,
)


@pytest.fixture(autouse=True)
def did(monkeypatch, tmp_path):
    notes = []

    def note(name, result=None):
        return lambda *args, **_: notes.append((name, *args)) or result

    monkeypatch.setattr(os, "startfile", note("open"))
    monkeypatch.setattr(windows, "power", note("power"))
    monkeypatch.setattr(windows, "lock", note("lock"))
    monkeypatch.setattr(windows, "close", note("close"))
    monkeypatch.setattr(windows, "screenshot", note("screenshot", "x.png"))
    monkeypatch.setattr(windows, "powershell", lambda _: pytest.fail("real PowerShell"))
    monkeypatch.setattr(windows, "brightness", lambda: 50)
    monkeypatch.setattr(windows, "set_brightness", lambda p: notes.append(("light", p)) or p)
    monkeypatch.setattr(windows, "windows", lambda: list(WINDOWS))
    monkeypatch.setattr(sound, "volume", lambda: 50)
    monkeypatch.setattr(sound, "set_volume", lambda p: notes.append(("volume", p)) or p)
    monkeypatch.setattr(sound, "mute", note("mute"))
    monkeypatch.setattr(sound, "muted", lambda: False)
    monkeypatch.setattr(sound, "playing", lambda: None)
    monkeypatch.setattr(radio, "states", lambda: [("Wi-Fi", True), ("Bluetooth", False)])
    monkeypatch.setattr(sound, "media", note("media", True))
    monkeypatch.setattr(radio, "switch", note("radio"))
    monkeypatch.setattr(radio, "hotspot", note("hotspot"))
    monkeypatch.setattr(obs, "switch", note("obs", True))
    monkeypatch.setattr(obs, "clip", note("clip"))
    monkeypatch.setattr(brain, "ask", lambda *_: pytest.fail("real model"))
    monkeypatch.setattr(apps, "_known", {name: f"id:{name}" for name in APPS})
    (tmp_path / "personal").mkdir()
    monkeypatch.setattr(config, "PERSONAL", tmp_path / "personal")
    monkeypatch.setattr(config, "FILE", tmp_path / "personal" / "config.toml")
    monkeypatch.setattr(actions, "SETTINGS", dict(config.DEFAULTS))
    monkeypatch.setattr(later, "_waiting", {})
    monkeypatch.setattr(windows, "known_folder", lambda name: tmp_path / "home" / name)
    monkeypatch.setattr(windows, "selected_files", lambda: [])
    monkeypatch.setattr(windows, "reveal", note("reveal"))
    monkeypatch.setattr(gemini, "urlopen", lambda *_, **__: pytest.fail("real internet"))
    monkeypatch.setattr(files, "recycle", note("recycle", "Recycled."))
    monkeypatch.setattr(junk, "find", lambda: pytest.fail("real junk"))
    monkeypatch.setattr(junk, "in_bin", lambda: (3, 5 * 1024**3))
    monkeypatch.setattr(junk, "empty", note("empty", "Emptied."))
    monkeypatch.setattr(junk, "_shown", [])
    monkeypatch.setattr(
        skills, "start", lambda skill: notes.append(("skill", skill.name)) or (0, "")
    )
    monkeypatch.setattr(skills, "_asked", {})
    monkeypatch.setattr(skills, "failed", {})
    monkeypatch.setattr(script_check, "read", lambda _: dict(NOTHING))  # PowerShell is slow
    monkeypatch.setattr(actions, "EARS", None)
    monkeypatch.setattr(starts, "signed_in", lambda: None)
    monkeypatch.setattr(actions, "_files", [])
    monkeypatch.setattr(actions, "_undo", [])
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("asked something"))
    return notes


NOTHING = {"commands": [], "calls": [], "texts": [], "types": [], "own": [], "wrong": []}
APPS = ["Google Chrome", "OBS Studio", "Visual Studio Code", "Visual Studio Installer", "Steam"]
APPS += ["Counter-Strike 2", "Grand Theft Auto V", "Spotify", "Word", "WordPad", "Hollow Knight"]
WINDOWS = [
    (1, "chrome.exe", "Steam sale - Google Chrome"),
    (2, "obs64.exe", "OBS 30 - Profile: Untitled"),
    (3, "Code.exe", "main.py - Visual Studio Code"),
]
