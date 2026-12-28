"""Asks the bolchaal model, which runs in Ollama on this PC, what a sentence means."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from kardo.problem import Cant

ADDRESS = "http://127.0.0.1:11434"


def _call(path: str, body: dict | None = None, timeout: float = 60) -> dict:
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(ADDRESS + path, data), timeout=timeout) as response:
        return json.load(response)


def start() -> None:
    for attempt in range(40):
        try:
            _call("/api/version", timeout=3)
            return
        except (URLError, OSError):
            if attempt == 0:
                usual = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"
                program = shutil.which("ollama") or (str(usual) if usual.exists() else None)
                if not program:
                    raise Cant("Ollama isn't installed: https://ollama.com/download") from None
                quiet = subprocess.DEVNULL
                hidden = subprocess.CREATE_NO_WINDOW
                subprocess.Popen(
                    [program, "serve"], stdout=quiet, stderr=quiet, creationflags=hidden
                )
            time.sleep(0.5)
    raise Cant("Ollama didn't start.")


def ask(text: str, model: str, use_gpu: bool) -> list[dict]:
    body = {"model": model, "prompt": text, "stream": False, "keep_alive": "30m"}
    if not use_gpu:
        body["options"] = {"num_gpu": 0}
    try:
        reply = _call("/api/generate", body)["response"]
    except HTTPError as error:
        if error.code == 404:
            raise Cant(f"Ollama has no model called {model}. Train bolchaal first.") from None
        raise Cant(f"Ollama answered with error {error.code}.") from None
    except (URLError, OSError):
        raise Cant("Ollama isn't answering.") from None
    return read(reply)


def warm(model: str, use_gpu: bool) -> None:
    """Loads the model, so that your first command isn't slow."""
    try:
        ask("hello", model, use_gpu)
    except Cant as problem:
        if "no model" in str(problem):
            raise


def read(reply: str) -> list[dict]:
    """The steps in the model's reply. Numbers become text, like everywhere else."""
    try:
        decoder = json.JSONDecoder(parse_int=str, parse_float=str)
        steps = decoder.raw_decode(reply.strip())[0]["steps"]
    except (ValueError, TypeError, KeyError):
        steps = None
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps):
        raise Cant("I didn't understand that. Say it another way.")
    return steps
