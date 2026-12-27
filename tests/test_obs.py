"""Talks to a pretend OBS. The example password is from the obs-websocket documentation."""

import json

import pytest

from kardo import obs
from kardo.problem import Cant

REAL_SWITCH, REAL_CLIP = obs.switch, obs.clip


class Fake:
    """Answers like OBS does."""

    def __init__(self, active, ready_after=0, has_buffer=True):
        self.active, self.ready_after, self.has_buffer = active, ready_after, has_buffer
        self.asked, self.out = (
            [],
            [{"op": 0, "d": {"authentication": {"salt": "s", "challenge": "c"}}}],
        )

    def send(self, text):
        message = json.loads(text)
        if message["op"] == 1:
            assert message["d"]["authentication"] == obs.answer("secret", "s", "c")
            self.out.append({"op": 2, "d": {}})
            return
        what = message["d"]["requestType"]
        self.asked.append(what)
        code = 100
        if len(self.asked) <= self.ready_after:
            code = 207
        elif not self.has_buffer:
            code = 604
        data = {"outputActive": self.active}
        status = {"result": code == 100, "code": code}
        self.out.append({"op": 7, "d": {"requestStatus": status, "responseData": data}})

    def recv(self):
        return json.dumps(self.out.pop(0))

    def close(self):
        pass


@pytest.fixture
def pretend(monkeypatch, tmp_path):
    def use(fake, enabled=True, running=True):
        path = tmp_path / "obs.json"
        path.write_text(json.dumps({"server_enabled": enabled, "server_password": "secret"}))
        monkeypatch.setattr(obs, "SETTINGS", path)
        monkeypatch.setattr(obs, "running", lambda: running)
        monkeypatch.setattr(obs.websocket, "create_connection", lambda *_, **__: fake)
        monkeypatch.setattr(obs.time, "sleep", lambda _: None)
        return fake

    return use


def test_starting_the_buffer(pretend):
    fake = pretend(Fake(active=False))
    assert REAL_SWITCH("ReplayBuffer", True)
    assert fake.asked == ["GetReplayBufferStatus", "StartReplayBuffer"]
    pretend(Fake(active=True))
    assert not REAL_SWITCH("ReplayBuffer", True)


def test_it_waits_until_obs_is_ready(pretend):
    fake = pretend(Fake(active=False, ready_after=2))
    assert REAL_SWITCH("Record", True, wait=30)
    assert fake.asked[-1] == "StartRecord"


def test_clip_needs_a_running_buffer(pretend):
    fake = pretend(Fake(active=True))
    REAL_CLIP()
    assert fake.asked[-1] == "SaveReplayBuffer"
    pretend(Fake(active=False))
    with pytest.raises(Cant, match="buffer isn't running"):
        REAL_CLIP()


@pytest.mark.parametrize(
    "options, text",
    [
        ({"running": False}, "obs khol"),
        ({"enabled": False}, "WebSocket Server Settings"),
    ],
)
def test_clear_help_when_obs_cant_be_reached(pretend, options, text):
    pretend(Fake(active=True), **options)
    with pytest.raises(Cant, match=text):
        REAL_CLIP()


def test_clear_help_without_a_replay_buffer(pretend):
    pretend(Fake(active=False, has_buffer=False))
    with pytest.raises(Cant, match="Settings, Output"):
        REAL_SWITCH("ReplayBuffer", True)
