"""The check of a script. It is only read, by the real PowerShell reader, and never run."""

from pathlib import Path

import pytest

from kardo import off_limits, script_check
from kardo.problem import Cant
from kardo.script_check import (
    ADMIN,
    CLOSES,
    DELETES,
    FILES,
    HIDDEN,
    INSTALLS,
    INTERNET,
    OPENS,
    SETTINGS,
    of_text,
)


@pytest.fixture(autouse=True)
def real(did, monkeypatch):
    monkeypatch.setattr(script_check, "read", READ)


READ = script_check.read  # before conftest.py replaces it
BIGGEST = """
$place = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'Downloads'
function Get-Size($file) { [math]::Round($file.Length / 1MB) }
Get-ChildItem -LiteralPath $place -File -Recurse | Sort-Object Length -Descending |
    Select-Object -First 5 | ForEach-Object { Write-Output "$($_.Name): $(Get-Size $_) MB" }
"""
RECYCLE = """
Add-Type -AssemblyName Microsoft.VisualBasic
[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($file, 'OnlyErrorDialogs', 'SendToRecycleBin')
"""


@pytest.mark.parametrize(
    "script, refused, does",
    [
        (BIGGEST, [], []),
        (RECYCLE, [], [FILES]),
        ("Get-ChildItem C:\\a | Remove-Item", [DELETES], []),
        ("(Get-Item a).Delete()", [DELETES], []),
        ("$name = 'x'; & $name C:\\a", [HIDDEN], []),
        ("$thing.$name('x')", [HIDDEN], []),
        ("Start-Process notepad -Verb RunAs", [ADMIN], [OPENS]),
        ("winget install VLC", [], [INSTALLS]),
        ("Set-ItemProperty HKCU:\\Software\\A -Name b -Value 1", [], [SETTINGS]),
        ("Move-Item a b; Stop-Process -Name c", [], [FILES, CLOSES]),
        ("Start-Process 'https://example.com'", [], [OPENS, INTERNET]),
    ],
)
def test_what_a_script_does(script, refused, does):
    report = of_text(script)
    assert (report.refused, report.does, report.warnings, report.wrong) == (refused, does, [], [])
    assert report.double == bool({INSTALLS, SETTINGS} & set(does))


def test_mistakes_and_unknown_programs():
    assert of_text("foreach (").wrong
    assert "sometool" in of_text("& 'C:\\Tools\\sometool.exe' -x").text()
    assert of_text("").text() == ""
    assert "own meaning" in of_text("function Get-Date { 1 }; Get-Date").text()


@pytest.mark.parametrize(
    "script, named",
    [
        ("Get-ChildItem 'D:\\secret\\a'", True),
        ("Get-ChildItem D:\\SECRET", True),
        ('Get-ChildItem "$HOME\\diary\\x"', True),
        ("Join-Path $HOME 'diary'", True),
        ("Get-ChildItem D:\\secrets", False),
    ],
)
def test_off_limits_places_get_a_warning(script, named):
    off_limits.add(Path("D:\\secret"))
    off_limits.add(Path.home() / "diary")
    assert ("off limits" in of_text(script).text()) == named


def test_if_it_cannot_be_read_it_does_not_run(monkeypatch):
    monkeypatch.setattr(script_check, "READER", "'nothing'")
    with pytest.raises(Cant, match="couldn't check"):
        of_text("Get-Date")
