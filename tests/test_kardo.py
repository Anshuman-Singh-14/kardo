import pytest

from kardo import actions, apps, brain, config, later, web, windows
from kardo.actions import direct
from kardo.actions import short as show
from kardo.cli import Kardo
from kardo.problem import Cant


@pytest.fixture
def say(monkeypatch):
    """say(sentence, model's answer, your replies to questions)"""
    made = []

    def use(text, answer, *replies, dry=False):
        waiting = iter(replies)
        monkeypatch.setattr("builtins.input", lambda _: next(waiting))
        monkeypatch.setattr(brain, "ask", lambda *_: direct(answer))
        made.append(Kardo(config.load(), dry))
        good = made[-1].handle(text)
        assert not list(waiting)
        return good

    yield use
    for kardo in made:
        kardo.loom.close()


def test_a_list_of_steps_runs_in_order(say, did):
    assert say(
        "obs khol, buffer laga aur hollow knight khol",
        "open_app app=obs ; buffer_start ; open_app app=hollow knight",
    )
    assert [d[:2] for d in did] == [
        ("open", "id:OBS Studio"),
        ("obs", "ReplayBuffer"),
        ("open", "id:Hollow Knight"),
    ]


@pytest.mark.parametrize("short", ["shutdown", "restart", "sleep", "close_app app=chrome"])
def test_risky_ones_need_a_yes(say, did, short):
    for reply in ("", "no", "ok"):
        assert not say("chrome pc", short, reply)
    assert did == []
    assert say("chrome pc", short, "yes")
    assert len(did) == 1


def test_a_no_also_stops_the_steps_after_it(say, did):
    assert not say("pc off, volume 5", "shutdown ; volume_set level=5", "no")
    assert did == []


def test_dry_does_nothing(say, did):
    assert say("pc band kar", "shutdown", dry=True)
    assert did == []


@pytest.mark.parametrize(
    "short",
    [
        "format_disk",
        "zip_files files=photos",  # nothing is selected
        "start_mode mode=photos",  # not set up
        "open_app",
        "volume_up app=x",
        "volume_set level=5 ; explode",  # the first step must not run either
        "bluetooth_on what=x",
    ],
)
def test_unknown_or_broken_answers_do_nothing(say, did, short):
    assert not say("photos x 5", short)
    assert did == []


def test_details_the_model_made_up_are_refused(say, did):
    assert not say("chrome khol", "open_app app=steam")
    assert did == []


def test_words_never_become_a_command_or_another_kind_of_address(did):
    actions.run({"action": "web_search", "query": 'x" & calc.exe'})
    assert did == [("open", "https://www.google.com/search?q=x%22+%26+calc.exe")]
    for bad in ("file:///c:/windows", "http://a.b", "calc.exe", "javascript:x"):
        with pytest.raises(Cant):
            web.show(bad)
    assert web.site("c:/windows", {}) is None


def test_planned_power_can_be_cancelled(say, did):
    assert say("2 ghante baad pc band", "shutdown when=2 ghante baad", "yes")
    assert later.waiting() and did == []
    assert say("cancel", "cancel_power")
    assert not later.waiting()


def test_an_unclear_time_never_turns_the_pc_off(say, did):
    assert not say("thodi der baad band", "shutdown when=thodi der baad")
    assert did == [] and not later.waiting()


@pytest.mark.parametrize(
    "said, name",
    [
        ("chrome", "Google Chrome"),
        ("vs code", "Visual Studio Code"),
        ("obs", "OBS Studio"),
        ("gta 5", "Grand Theft Auto V"),
        ("CS2", "Counter-Strike 2"),
        ("word", "Word"),
        ("hollow night", "Hollow Knight"),
        ("holo", None),
        ("photoshop", None),
        ("", None),
    ],
)
def test_finding_apps(said, name):
    assert apps.find(said, conftest_apps(), {}) == name


def conftest_apps():
    return list(apps.installed())


def test_your_own_names_win():
    assert apps.find("code", conftest_apps(), {"Code": "Steam"}) == "Steam"


def test_steam_games_are_found(tmp_path):
    folder = tmp_path / "steamapps"
    folder.mkdir()
    (folder / "libraryfolders.vdf").write_text('"path"  "Z:\\\\nowhere"')
    (folder / "appmanifest_1.acf").write_text('"appid" "367520"\n"name" "Hollow Knight"')
    assert apps.steam_games(tmp_path) == {"Hollow Knight": "steam://rungameid/367520"}


def test_an_app_that_is_a_website_opens_there(did):
    actions.run({"action": "open_app", "app": "netflix"})
    assert did == [("open", "https://www.netflix.com/")]
    with pytest.raises(Cant):
        actions.run({"action": "open_app", "app": "photoshop"})


def test_windows_belong_to_the_right_app():
    assert windows.belongs("chrome.exe", "Steam sale - Google Chrome", "chrome")
    assert not windows.belongs("chrome.exe", "Steam sale - Google Chrome", "steam")
    assert windows.belongs("ApplicationFrameHost.exe", "Calculator", "calculator")


def test_close_all_except_keeps_the_right_ones(did):
    step = {"action": "close_all_except", "apps": ["chrome", "obs"]}
    assert "main.py" in actions.question(step)
    actions.run(step)
    assert did == [("close", [3])]
    with pytest.raises(Cant):  # a kept app that isn't open: better close nothing
        actions.question({"action": "close_all_except", "apps": ["spotify"]})


def test_songs(did, monkeypatch):
    page = '{"videoRenderer":{"videoId":"abcdefghijk","x":1}}'
    monkeypatch.setattr(web, "urlopen", lambda *_, **__: Page(page))
    actions.run({"action": "music_play", "what": "tum hi ho", "where": "yt"})
    actions.run({"action": "music_play", "what": "tum hi ho", "where": "spotify"})
    monkeypatch.setattr(web, "urlopen", lambda *_, **__: Page("nothing"))
    actions.run({"action": "music_play", "what": "tum hi ho"})
    assert [address for _, address in did] == [
        "https://www.youtube.com/watch?v=abcdefghijk",
        "spotify:search:tum%20hi%20ho",
        "https://www.youtube.com/results?search_query=tum+hi+ho",
    ]


class Page:
    def __init__(self, text):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def read(self):
        return self.text.encode()


def test_volume_words(did):
    for step in ("volume_up", "volume_down amount=20%", "volume_set level=full"):
        actions.run(direct(step)[0])
    assert did == [("volume", 60), ("volume", 30), ("volume", 100)]


@pytest.mark.parametrize("reply", ["", "hi", "[]", '{"steps":[]}', '{"steps":["x"]}', '{"a":1}'])
def test_broken_model_text(reply):
    with pytest.raises(Cant):
        brain.read(reply)


def test_model_text_and_short_form():
    text = '{"steps":[{"action":"volume_set","level":30}]}"'
    assert brain.read(text) == direct("/volume_set level=30")
    short = "close_all_except apps=vs code, chrome ; clip_save"
    assert show(direct(short)) == short


def test_settings(tmp_path):
    config.FILE.write_text('music = "spotify"\n[apps]\ngta = "Grand Theft Auto V"')
    assert config.load()["music"] == "spotify" and config.load()["model"] == "bolchaal"
    for bad in ("colour = 1", 'use_gpu = "yes"', "music ="):
        config.FILE.write_text(bad)
        with pytest.raises(Cant):
            config.load()
