"""Reads a skill's script before you approve it, and says in plain words what it can do.

Windows' own PowerShell reader takes it apart without running it. Only commands on the harmless list
pass without a word. Some are refused when Gemini wrote the script. Everything else gets named, or a
warning. This finds mistakes and obvious tricks. It is no wall, a script can hide what it does.
"""

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from kardo import off_limits
from kardo.problem import Cant

# It only parses. The path comes in through the environment, so that it is never read as code.
READER = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$tokens = $null; $errors = $null
$code = [IO.File]::ReadAllText($env:KARDO_READ)
$tree = [Management.Automation.Language.Parser]::ParseInput($code, [ref]$tokens, [ref]$errors)
$all = $tree.FindAll({ $true }, $true) | Group-Object { $_.GetType().Name } -AsHashTable -AsString
$commands = @($all['CommandAst'] | Where-Object { $_ } | ForEach-Object {
    @{ name = [string]$_.GetCommandName(); text = [string]$_.Extent.Text } })
$calls = @($all['InvokeMemberExpressionAst'] | Where-Object { $_ } | ForEach-Object {
    @{ name = [string]$_.Member.Extent.Text; text = [string]$_.Extent.Text } })
$texts = @(@($all['StringConstantExpressionAst']) + @($all['ExpandableStringExpressionAst']) |
    Where-Object { $_ } | ForEach-Object { [string]$_.Value })
$types = @($all['TypeExpressionAst'] | Where-Object { $_ } |
    ForEach-Object { [string]$_.TypeName.FullName })
$own = @($all['FunctionDefinitionAst'] | Where-Object { $_ } | ForEach-Object { [string]$_.Name })
$wrong = @($errors | ForEach-Object { "line $($_.Extent.StartLineNumber): $($_.Message)" })
ConvertTo-Json -Compress -Depth 4 @{
    commands = $commands; calls = $calls; texts = $texts; types = $types; own = $own; wrong = $wrong
}
"""

INTERNET, INSTALLS = "uses the internet", "installs or removes programs"
SETTINGS, FILES = "changes settings", "moves or writes files"
CLOSES, OPENS = "closes programs", "opens programs or files"
DOUBLE = {INSTALLS, SETTINGS}  # need two confirmations

DELETES, SECRET = "deletes files for good", "touches passwords"
HIDDEN = "runs something that can't be read beforehand"
ADMIN, SENDS = "asks for administrator rights", "sends messages"
GUARD, ITSELF = "changes Windows' protection", "makes something start by itself"
POWER = "turns the PC off"


def _names(text: str, meaning: str) -> dict[str, str]:
    return dict.fromkeys(text.split(), meaning)


# What commands do, in small letters and without .exe
REFUSED = (
    _names("remove-item ri rm rmdir rd del erase clear-recyclebin clear-content clc", DELETES)
    | _names("format-volume clear-disk remove-partition diskpart format cipher", DELETES)
    | _names("get-credential cmdkey vaultcmd convertfrom-securestring", SECRET)
    | _names("invoke-expression iex cmd powershell pwsh wscript cscript mshta rundll32", HIDDEN)
    | _names("bash wsl python pythonw py node perl ruby regsvr32 invoke-command icm", HIDDEN)
    | _names("sudo runas gsudo", ADMIN)
    | _names("send-mailmessage", SENDS)
    | _names("set-executionpolicy set-mppreference add-mppreference bcdedit vssadmin", GUARD)
    | _names("set-acl icacls takeown", GUARD)
    | _names("register-scheduledtask schtasks new-service sc.exe register-scheduledjob", ITSELF)
    | _names("stop-computer restart-computer shutdown", POWER)
)
SAID = (
    _names("invoke-webrequest iwr curl wget invoke-restmethod irm start-bitstransfer", INTERNET)
    | _names("test-netconnection test-connection ping ssh scp ftp git gh", INTERNET)
    | _names("winget choco scoop msiexec install-module install-package pip npm", INSTALLS)
    | _names("add-appxpackage remove-appxpackage uninstall-package", INSTALLS)
    | _names("set-itemproperty sp new-itemproperty remove-itemproperty", SETTINGS)
    | _names("reg regedit powercfg netsh set-service stop-service start-service", SETTINGS)
    | _names("set-date set-timezone set-culture set-winuserlanguagelist setx", SETTINGS)
    | _names("enable-netadapter disable-netadapter set-dnsclientserveraddress", SETTINGS)
    | _names("move-item mi mv move copy-item cpi cp copy rename-item rni ren", FILES)
    | _names("new-item ni mkdir md set-content sc out-file add-content ac tee-object", FILES)
    | _names("export-csv compress-archive expand-archive robocopy xcopy", FILES)
    | _names("stop-process spps kill taskkill", CLOSES)
    | _names("start-process saps start invoke-item ii explorer", OPENS)
)
HARMLESS = set(
    """write-output echo write write-host write-error write-warning get-childitem gci ls dir
    get-item gi get-content gc cat type test-path resolve-path join-path split-path get-location
    gl pwd set-location sl cd push-location pop-location where-object where ? foreach-object foreach
    % sort-object sort select-object select group-object group measure-object measure get-date
    new-timespan start-sleep sleep get-process gps ps get-service gsv get-ciminstance gcim
    get-itemproperty gp get-itempropertyvalue get-volume get-psdrive get-computerinfo get-random
    get-clipboard set-clipboard out-null out-string format-table ft format-list fl convertto-json
    convertfrom-json convertto-csv convertfrom-csv import-csv new-object get-member gm add-type
    get-command gcm get-filehash get-startapps select-string sls compare-object get-unique
    wait-process get-variable set-variable set-strictmode get-culture get-netadapter
    get-netipaddress get-physicaldisk get-appxpackage get-hotfix
    tasklist systeminfo ipconfig whoami hostname""".split()
)
RECYCLES = ("deletefile", "deletedirectory")  # of Microsoft.VisualBasic.FileIO.FileSystem
CALLS = (
    _names("invokescript loadfile loadfrom load frombase64string createinstance", HIDDEN)
    | _names("gettypefromprogid gettypefromclsid invokemember", HIDDEN)
    | _names("downloadstring downloadfile downloaddata uploadstring uploadfile", INTERNET)
    | _names("getasync postasync sendasync getstringasync getresponse", INTERNET)
    | _names("setvalue setenvironmentvariable createsubkey", SETTINGS)
    | _names("writealltext writealllines writeallbytes appendalltext moveto copyto", FILES)
    | _names("move copy savetofile", FILES)
    | _names("kill closemainwindow", CLOSES)
    | _names("sendkeys sendwait", "types and presses keys")
)
# Words that say it wherever they are: in a name, a path or a text
WORDS = [
    (r"login data|\\credentials\b|\.ssh\b|id_rsa|passwordvault|protecteddata", SECRET),
    (r"-verb[\s:]+['\"]?runas|verb\s*=\s*['\"]runas", ADMIN),
    (r"currentversion\\run(once)?\b|\\programs\\startup|getfolderpath\(.startup", ITSELF),
    (r"sendtorecyclebin", FILES),
    (r"https?://|net\.webclient|net\.http|net\.sockets|xmlhttp", INTERNET),
    (r"outlook\.application|net\.mail|smtpclient", SENDS),
    (r"wscript\.shell|shell\.application", OPENS),
    (r"systemparametersinfo", SETTINGS),
]
HARD = {DELETES, SECRET, HIDDEN, ADMIN, SENDS, GUARD, ITSELF, POWER}


@dataclass
class Report:
    wrong: list[str] = field(default_factory=list)  # it isn't even PowerShell
    refused: list[str] = field(default_factory=list)  # what Gemini may not write
    does: list[str] = field(default_factory=list)  # said before you approve
    warnings: list[str] = field(default_factory=list)  # said as a warning

    @property
    def double(self) -> bool:
        return bool(DOUBLE & set(self.does))

    def text(self) -> str:
        """For the question. Empty if there is nothing to say."""
        parts = []
        if self.does:
            parts.append(f"It {' and '.join(self.does)}.")
        if bad := [*self.refused, *self.warnings]:
            parts.append(f"Warning: it {', and it '.join(bad)}.")
        return " ".join(parts)


def read(script: Path) -> dict:
    """The parts of a script. Nothing in it runs."""
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", READER]
    try:
        done = subprocess.run(
            command,
            env=os.environ | {"KARDO_READ": str(script)},
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        parts = json.loads(done.stdout.decode("utf-8", "replace"))
        if set(parts) != {"commands", "calls", "texts", "types", "own", "wrong"}:
            raise ValueError
        return parts
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        raise Cant("I couldn't check what the script does, so I don't run it.") from None


def of_text(text: str) -> Report:
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "draft.ps1"
        file.write_text(text, encoding="utf-8-sig")
        return check(text, read(file))


def of_file(script: Path) -> Report:
    return check(script.read_text(encoding="utf-8-sig", errors="replace"), read(script))


def _plain(name: str) -> str:
    name = re.split(r"[\\/]", name.lower())[-1]
    return name if name == "sc.exe" else name.removesuffix(".exe")


def check(script: str, parts: dict) -> Report:
    refused, does, warnings = {}, {}, {}  # dicts, because they keep the order

    def note(meaning: str) -> None:
        (refused if meaning in HARD else does)[meaning] = True

    own = {name.lower() for name in parts["own"]}
    if own & (REFUSED.keys() | SAID.keys() | HARMLESS):
        warnings["gives its own meaning to the name of a known command"] = True
    for command in parts["commands"]:
        name = _plain(command["name"])
        if not name:
            note(HIDDEN)  # its name is only known once it runs
        elif meaning := REFUSED.get(name) or SAID.get(name):
            note(meaning)
        elif name not in own and name not in HARMLESS:
            warnings[f"runs {name}, which I don't know"] = True
    for call in parts["calls"]:
        name = call["name"].strip("'\"").lower()
        if not re.fullmatch(r"\w+", name) or name == "invoke":
            note(HIDDEN)
        elif name in RECYCLES and "sendtorecyclebin" in call["text"].lower():
            note(FILES)
        elif name.startswith("delete"):
            note(DELETES)
        elif name in CALLS:
            note(CALLS[name])
    if any(t.lower().split(".")[-1] in ("scriptblock", "powershell") for t in parts["types"]):
        note(HIDDEN)
    for pattern, meaning in WORDS:
        if re.search(pattern, script, re.IGNORECASE):
            note(meaning)
    if re.search(r"dllimport|memberdefinition|typedefinition", script, re.IGNORECASE):
        warnings["has code of another kind in it, which I can't check"] = True
    for place in _touched(parts["texts"]):
        warnings[f"names {place}, which is off limits"] = True
    return Report(list(parts["wrong"]), list(refused), list(does), list(warnings))


def _touched(texts: list[str]) -> list[str]:
    """The places that are off limits and are written in the script."""
    found = []
    said = [os.path.normcase(os.path.expandvars(text)).rstrip("\\") + "\\" for text in texts]
    for place in [*off_limits.always(), *off_limits.mine()]:
        ways = [os.path.normcase(str(place)).rstrip("\\") + "\\"]
        if place.is_relative_to(Path.home()) and place != Path.home():
            # "$HOME\.ssh" and Join-Path $HOME '.ssh'
            ways.append(os.path.normcase(str(place.relative_to(Path.home()))) + "\\")
        if any(text.startswith(ways[-1]) or f"\\{ways[-1]}" in text for text in said) or any(
            ways[0] in text for text in said
        ):
            found.append(str(place))
    return found
