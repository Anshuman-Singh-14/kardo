"""Finds and opens installed apps and Steam games. It can only open what Windows or Steam lists."""

import difflib
import json
import os
import re
from pathlib import Path

from kardo.windows import plain, powershell

NICKNAMES = {
    "vs code": "visual studio code", "vscode": "visual studio code", "obs": "obs studio",
    "gta 5": "grand theft auto v", "gta v": "grand theft auto v", "cs2": "counter strike 2",
    "csgo": "counter strike 2", "cs go": "counter strike 2", "rdr2": "red dead redemption 2",
    "browser": "google chrome", "chrome": "google chrome", "edge": "microsoft edge",
    "epic games": "epic games launcher", "cmd": "command prompt", "ppt": "powerpoint",
    "lol": "league of legends", "ea fc": "ea sports fc", "far cry 5": "far cry 5",
}  # fmt: skip
NOT_APPS = re.compile(r"\b(uninstall|help|support|documentation|readme|website|manual|faq)", re.I)
_known: dict[str, str] | None = None


def installed() -> dict[str, str]:
    """Name -> what opens it. Read once, because it takes a second."""
    global _known
    if _known is None:
        found = json.loads(
            powershell(
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                "ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name, AppID)"
            )
        )
        _known = {
            app["Name"]: f"shell:AppsFolder\\{app['AppID']}"
            for app in found
            if not NOT_APPS.search(app["Name"]) and not app["AppID"].startswith("http")
        }
        _known |= steam_games(_steam())
    return _known


def _steam() -> Path:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return Path("no steam")


def steam_games(steam: Path) -> dict[str, str]:
    list_of_folders = steam / "steamapps" / "libraryfolders.vdf"
    if not list_of_folders.exists():
        return {}
    text = list_of_folders.read_text(encoding="utf-8", errors="replace")
    games = {}
    for folder in {
        steam,
        *(Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"(.+?)"', text)),
    }:
        for path in (folder / "steamapps").glob("appmanifest_*.acf"):
            manifest = path.read_text(encoding="utf-8", errors="replace")
            name = re.search(r'"name"\s+"(.+?)"', manifest)
            number = re.search(r'"appid"\s+"(\d+)"', manifest)
            if name and number and "Redistributable" not in name[1]:
                games[name[1]] = f"steam://rungameid/{number[1]}"
    return games


def find(wanted: str, names: list[str], mine: dict[str, str]) -> str | None:
    """The installed name that fits best, or None. mine = your own short names."""
    wanted = plain(wanted)
    own = {plain(short): full for short, full in mine.items()}
    wanted = plain(own.get(wanted) or NICKNAMES.get(wanted, wanted))
    if not wanted:
        return None
    by_name = {plain(name): name for name in sorted(names, reverse=True)}
    if wanted in by_name:
        return by_name[wanted]
    fits = [name for name in by_name if set(wanted.split()) <= set(name.split())]
    if fits:
        return by_name[min(fits, key=lambda name: (len(name), name))]
    joined = {name.replace(" ", ""): name for name in by_name if name}
    close = difflib.get_close_matches(wanted.replace(" ", ""), joined, n=1, cutoff=0.82)
    return by_name[joined[close[0]]] if close else None


def launch(name: str) -> None:
    os.startfile(installed()[name])
