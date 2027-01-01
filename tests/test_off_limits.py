import pytest
from test_files import do, home  # noqa: F401

from kardo import actions, config, off_limits, windows
from kardo.off_limits import Limits
from kardo.problem import Cant


def test_inside_and_around(tmp_path):
    off_limits.add(tmp_path / "Secret")
    limits = Limits()
    assert limits.blocks(tmp_path / "secret") and limits.blocks(tmp_path / "SECRET" / "a" / "b.txt")
    assert not limits.blocks(tmp_path / "secret plans") and not limits.blocks(tmp_path)
    assert limits.holds(tmp_path) and not limits.holds(tmp_path / "secret plans")
    assert limits.blocks(tmp_path / "x" / ".." / "secret")
    assert limits.blocks(config.PERSONAL / "gemini.key")


def test_search_zip_and_tidy_stay_out(home, did, monkeypatch):  # noqa: F811
    secret = home("Documents/private/bank notes.pdf")
    open_ = home("Documents/bank notes.pdf", 1)
    off_limits.add(secret.parent)
    assert str(secret) not in do("find_file description=bank notes") and did[-1] == (
        "reveal",
        open_,
    )
    for chosen in (secret, secret.parent, secret.parent.parent):
        monkeypatch.setattr(windows, "selected_files", lambda chosen=chosen: [chosen])
        with pytest.raises(Cant, match="off limits"):
            do("zip_files")
    loose = home("Downloads/keys.txt")
    other = home("Downloads/a.txt")
    off_limits.add(loose)
    do("clean_folder folder=downloads")
    assert loose.exists() and not other.exists()
    off_limits.add(loose.parent)
    with pytest.raises(Cant, match="off limits"):
        actions.question({"action": "clean_folder", "folder": "downloads"})


def test_a_damaged_list_stops_everything(home, did):  # noqa: F811
    home("Documents/physics.pdf")
    (config.PERSONAL / "off-limits.json").write_text("[oops")
    with pytest.raises(Cant, match="damaged"):
        do("find_file description=physics")
