"""Opens things in your normal browser, or a search in Spotify."""

import os
import re
from urllib.error import URLError
from urllib.parse import quote, quote_plus
from urllib.request import Request, urlopen

from kardo.problem import Cant
from kardo.windows import plain

SITES = {
    "youtube": "https://www.youtube.com/", "yt": "https://www.youtube.com/",
    "youtube music": "https://music.youtube.com/", "github": "https://github.com/",
    "chatgpt": "https://chatgpt.com/", "claude": "https://claude.ai/",
    "gemini": "https://gemini.google.com/", "amazon": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/", "reddit": "https://www.reddit.com/",
    "leetcode": "https://leetcode.com/", "instagram": "https://www.instagram.com/",
    "insta": "https://www.instagram.com/", "linkedin": "https://www.linkedin.com/",
    "wikipedia": "https://www.wikipedia.org/", "netflix": "https://www.netflix.com/",
    "twitter": "https://x.com/", "x": "https://x.com/", "facebook": "https://www.facebook.com/",
    "irctc": "https://www.irctc.co.in/", "cricbuzz": "https://www.cricbuzz.com/",
    "stackoverflow": "https://stackoverflow.com/", "google": "https://www.google.com/",
    "stack overflow": "https://stackoverflow.com/", "google drive": "https://drive.google.com/",
    "google docs": "https://docs.google.com/", "google sheets": "https://sheets.google.com/",
    "google meet": "https://meet.google.com/", "google maps": "https://maps.google.com/",
    "geeksforgeeks": "https://www.geeksforgeeks.org/", "twitch": "https://www.twitch.tv/",
    "pinterest": "https://www.pinterest.com/", "canva": "https://www.canva.com/",
    "hotstar": "https://www.hotstar.com/", "prime video": "https://www.primevideo.com/",
    "whatsapp": "https://web.whatsapp.com/", "whatsapp web": "https://web.whatsapp.com/",
    "codeforces": "https://codeforces.com/", "kaggle": "https://www.kaggle.com/",
    "notion": "https://www.notion.so/", "gmail": "https://mail.google.com/",
    "swiggy": "https://www.swiggy.com/", "zomato": "https://www.zomato.com/",
    "spotify": "https://open.spotify.com/",
}  # fmt: skip
YOUTUBE = {"youtube", "yt", "you tube", "browser", "chrome", "google", "edge", "firefox", "brave"}
DOMAIN = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}", re.I)


def show(address: str) -> None:
    if not address.startswith(("https://", "spotify:")):
        raise Cant("Only https addresses can be opened.")
    os.startfile(address)


def site(name: str, mine: dict[str, str]) -> str | None:
    own = {plain(short): address for short, address in mine.items()}
    if address := own.get(plain(name)) or SITES.get(plain(name)):
        return address
    return f"https://{name.strip().lower()}/" if DOMAIN.fullmatch(name.strip()) else None


def search(words: str, where: str = "google") -> str:
    if plain(where) in YOUTUBE - {"google", "browser", "chrome", "edge", "firefox", "brave"}:
        return f"https://www.youtube.com/results?search_query={quote_plus(words)}"
    if plain(where) == "spotify":
        return f"spotify:search:{quote(words)}"
    return f"https://www.google.com/search?q={quote_plus(words)}"


def first_video(page: str) -> str | None:
    found = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', page)
    return found[1] if found else None


def play(words: str, where: str) -> tuple[str, str]:
    """(address, what will happen) for a song or video."""
    where = plain(where)
    if where == "spotify":
        return search(words, where), f"Spotify is showing {words}. Press play there."
    if where == "soundcloud":
        return f"https://soundcloud.com/search?q={quote_plus(words)}", "Pick one on SoundCloud."
    if where not in YOUTUBE | {"youtube music", "yt music"}:
        raise Cant(f"I can't play on {where} yet. Say yt or spotify.")
    results = search(words, "youtube")
    try:
        # Without a language and region, YouTube may answer with a cookie question instead.
        request = Request(results, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
        with urlopen(request, timeout=8) as response:
            video = first_video(response.read().decode("utf-8", errors="replace"))
    except (URLError, OSError):
        video = None
    if not video:
        return results, f"Couldn't pick a video for {words}, so here is the list."
    start = "https://music.youtube.com" if where.endswith("music") else "https://www.youtube.com"
    return f"{start}/watch?v={video}", f"Playing {words}"
