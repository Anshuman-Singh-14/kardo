"""Answers from Google's Gemini, for what neither the model nor this PC knows.

Nothing is sent without a key. Gemini only gives text back. It can't make kardo do anything.
"""

import ctypes
import json
from ctypes import wintypes
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from kardo.problem import Cant, Unknown

SERVICE = "https://generativelanguage.googleapis.com/v1beta"
WAIT = 15  # seconds
WRITING = 120  # seconds, for a script
LIVE = "NEEDS_LIVE_INFO"
TASK = "NEEDS_A_SKILL"

RULES = f"""\
You are the voice of kardo, a helper on a Windows PC. The user speaks Hinglish or English, and
speech-to-text may have misheard a word. It is now {{now:%A, %d %B %Y, %H:%M}} in India.
- Answer in the user's own language. Write Hindi in English letters.
- One to three short sentences, plain text, no lists, no markdown. It is read out loud.
- You can't do anything on the PC. If they want something done on it, or to know something about
  it or its files, reply with only {TASK}. Never say that you did something.
- If you aren't sure of a fact, say so."""
NO_SEARCH = f"""
- You can't look things up. If a good answer needs current information (weather, scores, prices,
  news, timetables, who holds a post now), reply with only {LIVE}"""


class Gemini:
    def __init__(self, file: Path, model: str, search: bool = False, writer: str = ""):
        self.file, self.model, self.search = file, model, search
        self.writer = writer or model
        self.key = None
        self.hide = lambda key: None  # cli.py keeps the key out of the logs with this
        if file.exists():
            try:
                self.key = _windows("CryptUnprotectData", file.read_bytes()).decode()
            except (OSError, UnicodeDecodeError):
                pass  # damaged, or copied from another account: connect again

    def connect(self, key: str) -> None:
        """Keeps the key if Google accepts it, encrypted by Windows for this account."""
        key = key.strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise Cant("That doesn't look like a key. Copy it again from Google AI Studio.")
        self.hide(key)
        self._call(f"models/{self.model}", key)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_bytes(_windows("CryptProtectData", key.encode()))
        self.key = key

    def disconnect(self) -> None:
        self.file.unlink(missing_ok=True)
        self.key = None

    def answer(self, text: str) -> str | None:
        """None if it needs live information that this plan can't look up."""
        if not self.key:
            raise Cant("Gemini isn't connected.")
        rules = RULES.format(now=datetime.now())
        body = {
            "model": self.model,
            "system_instruction": rules if self.search else rules + NO_SEARCH,
            "input": text,
            "store": False,  # asks Google not to keep the conversation
        }
        if self.search:
            body["tools"] = [{"type": "google_search"}]
        reply = self._call("interactions", self.key, body)
        said = " ".join(_text(reply).replace("*", "").split())
        if not said:
            raise Cant("Gemini gave no answer.")
        if TASK in said:
            raise Unknown("I can't do that yet.")
        return None if LIVE in said else said

    def write(self, rules: str, text: str, schema: dict) -> dict:
        """A longer answer in a fixed form, from the model that writes skills."""
        if not self.key:
            raise Cant("Gemini isn't connected.")
        body = {
            "model": self.writer,
            "system_instruction": rules,
            "input": text,
            "store": False,
            "response_format": {"type": "text", "mime_type": "application/json", "schema": schema},
            "generation_config": {"thinking_level": "medium"},
        }
        reply = self._call("interactions", self.key, body, WRITING)
        if reply.get("status", "completed") != "completed":
            raise Cant("Gemini stopped in the middle. Try again.")
        kinds = {"string": str, "array": list}
        try:
            said = json.loads(_text(reply))
            for key, form in schema["properties"].items():
                if not isinstance(said[key], kinds[form["type"]]):
                    raise TypeError
                if "enum" in form and said[key] not in form["enum"]:
                    raise ValueError
            return said
        except (ValueError, LookupError, TypeError):
            raise Cant("Gemini's answer had the wrong form. Try again.") from None

    def _call(self, path: str, key: str, body: dict | None = None, wait: int = WAIT) -> dict:
        # The key goes in a header, because addresses tend to end up in logs.
        headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
        headers["Api-Revision"] = "2026-05-20"
        data = json.dumps(body).encode() if body else None
        try:
            with urlopen(Request(f"{SERVICE}/{path}", data, headers), timeout=wait) as response:
                return json.load(response)
        except HTTPError as problem:
            raise Cant(_why(problem.code)) from None
        except (OSError, HTTPException, ValueError):
            raise Cant("I can't reach Gemini. Is the internet on?") from None


def _text(reply: dict) -> str:
    try:
        return "".join(
            part["text"]
            for step in reply["steps"]
            if step["type"] == "model_output"
            for part in step["content"]
            if part["type"] == "text"
        )
    except (LookupError, TypeError):
        return ""


def _why(code: int) -> str:
    if code == 429:
        return "Gemini's limit is used up for now. Try again later."
    if code in (400, 401, 403):
        return "Google didn't accept the key or the request. Connect Gemini again."
    if code == 404:
        return "Google doesn't have that Gemini model. Check both Gemini models in the settings."
    return f"Gemini has a problem right now (error {code})."


class _Bytes(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _windows(function: str, data: bytes) -> bytes:
    """Encrypts or decrypts with Windows' own key for this account."""
    source = ctypes.create_string_buffer(data, len(data))
    before, after = _Bytes(len(data), ctypes.addressof(source)), _Bytes()
    job = getattr(ctypes.WinDLL("crypt32", use_last_error=True), function)
    if not job(ctypes.byref(before), None, None, None, None, 1, ctypes.byref(after)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(after.data, after.size)
    finally:
        ctypes.WinDLL("kernel32").LocalFree(ctypes.c_void_p(after.data))
