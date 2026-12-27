"""Controls OBS through its own built-in WebSocket server, only on this PC.

The password is read from OBS's own settings file, so you never have to type or copy it.
"""

import base64
import hashlib
import json
import os
import time
from pathlib import Path

import psutil
import websocket

from kardo.problem import Cant

SETTINGS = (
    Path(os.environ.get("APPDATA", "")) / "obs-studio/plugin_config/obs-websocket/config.json"
)
TURN_ON = "Turn this on once in OBS: Tools, WebSocket Server Settings, Enable WebSocket server, OK."
NOT_READY = 207


def running() -> bool:
    return any((p.info["name"] or "").lower() == "obs64.exe" for p in psutil.process_iter(["name"]))


def answer(password: str, salt: str, challenge: str) -> str:
    def mix(text: str) -> str:
        return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()

    return mix(mix(password + salt) + challenge)


class Obs:
    def __init__(self, wait: float = 0):
        """wait: how many seconds OBS may still need to start."""
        end = time.monotonic() + wait
        while not running():
            if time.monotonic() > end:
                raise Cant("OBS isn't open. Say: obs khol")
            time.sleep(0.5)
        try:
            settings = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            settings = {}
        if not settings.get("server_enabled"):
            raise Cant(TURN_ON)
        while True:
            try:
                port = int(settings.get("server_port", 4455))
                self.socket = websocket.create_connection(f"ws://127.0.0.1:{port}", timeout=5)
                break
            except (OSError, websocket.WebSocketException):
                if time.monotonic() > end:
                    raise Cant("OBS isn't answering. " + TURN_ON) from None
                time.sleep(0.5)
        self.end = end
        hello = self._read(0)
        reply = {"rpcVersion": 1, "eventSubscriptions": 0}
        if lock := hello.get("authentication"):
            password = settings.get("server_password", "")
            reply["authentication"] = answer(password, lock["salt"], lock["challenge"])
        self.socket.send(json.dumps({"op": 1, "d": reply}))
        self._read(2)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.socket.close()

    def _read(self, kind: int) -> dict:
        try:
            while True:
                message = json.loads(self.socket.recv())
                if message["op"] == kind:
                    return message["d"]
        except (OSError, ValueError, websocket.WebSocketException):
            raise Cant("OBS closed the connection. Restart OBS and try again.") from None

    def ask(self, what: str) -> dict:
        while True:
            self.socket.send(json.dumps({"op": 6, "d": {"requestType": what, "requestId": "1"}}))
            reply = self._read(7)
            status = reply["requestStatus"]
            if status["result"]:
                return reply.get("responseData") or {}
            if status["code"] == NOT_READY and time.monotonic() < self.end:
                time.sleep(0.5)
                continue
            if "ReplayBuffer" in what:
                raise Cant(
                    "OBS has no replay buffer. Turn it on in OBS: Settings, Output, Replay Buffer."
                )
            raise Cant(f"OBS refused: {status.get('comment', status['code'])}")


def switch(what: str, on: bool, wait: float = 0) -> bool:
    """what: ReplayBuffer or Record. False if it already was like that."""
    with Obs(wait) as obs:
        if obs.ask(f"Get{what}Status")["outputActive"] == on:
            return False
        obs.ask(f"{'Start' if on else 'Stop'}{what}")
        return True


def clip() -> None:
    with Obs() as obs:
        if not obs.ask("GetReplayBufferStatus")["outputActive"]:
            raise Cant(
                "The replay buffer isn't running, so there is nothing to clip. Say: buffer on"
            )
        obs.ask("SaveReplayBuffer")
