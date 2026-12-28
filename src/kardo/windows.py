"""Small things Windows does itself: power, lock, brightness, screenshot, and closing windows."""

import ctypes
import os
import re
import subprocess
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import comtypes
import comtypes.client
import psutil
from PIL import ImageGrab

from kardo.problem import Cant

TITLE = "kardo"
user32 = ctypes.WinDLL("user32", use_last_error=True)
WM_CLOSE = 0x0010
SHELL = {"explorer.exe": {"Progman", "WorkerW", "Shell_TrayWnd"}}


def powershell(script: str) -> str:
    """Runs one of the fixed scripts in this program. Never put a sentence's words in it."""
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if done.returncode:
        raise Cant("Windows refused that.")
    return done.stdout.strip()


def power(kind: str) -> None:
    if kind == "sleep":
        if not ctypes.WinDLL("powrprof").SetSuspendState(False, False, False):
            raise Cant("Windows refused to sleep.")
        return
    # Without /f, and with /t 0, Windows still lets programs ask about unsaved work.
    flag = {"shutdown": "/s", "restart": "/r"}[kind]
    subprocess.run(["shutdown", flag, "/t", "0"], check=True)


def lock() -> None:
    if not user32.LockWorkStation():
        raise Cant("Windows refused to lock.")


FOLDER_IDS = {
    "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "Pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "Videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
    "Music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "Screenshots": "{B7BEDE81-DF94-4682-A7D8-57A52620B86F}",
}


def known_folder(name: str) -> Path:
    """Where Windows really keeps it. OneDrive often moves Desktop, Documents and Pictures."""
    where = ctypes.c_wchar_p()
    code = ctypes.WinDLL("shell32").SHGetKnownFolderPath(
        ctypes.byref(comtypes.GUID(FOLDER_IDS[name])), 0, None, ctypes.byref(where)
    )
    path = Path(where.value) if code == 0 and where.value else Path.home() / name
    ctypes.WinDLL("ole32").CoTaskMemFree(where)
    return path


def selected_files() -> list[Path]:
    """What is selected in the open File Explorer window."""
    explorer = comtypes.client.CreateObject("Shell.Application", dynamic=True).Windows()
    chosen = []
    for number in range(explorer.Count):
        try:
            items = explorer.Item(number).Document.SelectedItems()
            paths = [Path(items.Item(i).Path) for i in range(items.Count)]
        except (OSError, AttributeError):  # COMError: a window that isn't a normal folder
            continue
        if paths := [path for path in paths if path.exists()]:
            chosen.append(paths)
    if len(chosen) > 1:
        raise Cant("Files are selected in more than one File Explorer window. Keep only one.")
    return chosen[0] if chosen else []


def reveal(path: Path) -> None:
    """Opens File Explorer with this file selected. It doesn't open the file."""
    subprocess.Popen(f'explorer /select,"{path}"')  # a Windows file name can't have a quote in it


def screenshot() -> Path:
    folder = known_folder("Screenshots")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"kardo {datetime.now():%Y-%m-%d %H%M%S}.png"
    ImageGrab.grab().save(path)
    return path


def brightness() -> int:
    script = "(Get-CimInstance -Namespace root/WMI WmiMonitorBrightness).CurrentBrightness"
    return int(powershell(script).split()[0])


def set_brightness(percent: int) -> int:
    percent = max(0, min(100, int(percent)))
    powershell(
        "Get-CimInstance -Namespace root/WMI WmiMonitorBrightnessMethods | Invoke-CimMethod "
        f"-MethodName WmiSetBrightness -Arguments @{{Timeout=0; Brightness={percent}}} | Out-Null"
    )
    return percent


# --- windows of other programs ---


def windows() -> list[tuple[int, str, str]]:
    """(handle, program, title) of every normal window, without this one."""
    mine = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(handle, _):
        text = ctypes.create_unicode_buffer(300)
        user32.GetWindowTextW(handle, text, 300)
        if not user32.IsWindowVisible(handle) or not text.value or user32.GetWindow(handle, 4):
            return True
        hidden = wintypes.DWORD()
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(handle, 14, ctypes.byref(hidden), 4)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        kind = ctypes.create_unicode_buffer(100)
        user32.GetClassNameW(handle, kind, 100)
        try:
            program = psutil.Process(pid.value).name()
        except psutil.Error:
            return True
        ours = pid.value in mine or text.value == TITLE
        if not hidden.value and not ours and kind.value not in SHELL.get(program.lower(), ()):
            found.append((handle, program, text.value))
        return True

    user32.EnumWindows(look, 0)
    return found


def plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def belongs(program: str, title: str, app: str) -> bool:
    """Is this a window of the app? Titles often end in the app's name: "News - Google Chrome"."""
    stem = re.sub(r"(64|32)?\.exe$", "", program.lower())  # OBS's program is obs64.exe
    names = {plain(stem), plain(re.split(r" [-–—|] ", title)[-1])}
    wanted = plain(app)
    return any(wanted == name or f" {wanted} " in f" {name} " for name in names if name)


def close(handles: list[int]) -> None:
    """Asks the windows to close, like the X button. They may still ask to save. Never by force."""
    for handle in handles:
        user32.PostMessageW(handle, WM_CLOSE, 0, 0)
