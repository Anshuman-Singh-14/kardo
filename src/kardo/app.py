"""The app: an icon near the clock, a small pop-up, and a window with your last commands.

Three threads: the window (tkinter only allows one), the worker that does the commands, and the
icon. The worker never touches the window. It sends messages, and the window reads them.
"""

import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
import winreg
from collections.abc import Callable
from tkinter import messagebox, ttk

import comtypes

from kardo import actions, apps, brain, config, later, web
from kardo.actions import short
from kardo.cli import Kardo, copied
from kardo.problem import Cant
from kardo.windows import TITLE

DARK, LIGHT, SOFT, BLUE = "#1b1c20", "#f2f2f4", "#9a9ca5", "#3b82f6"
STAY = 6000  # milliseconds that the pop-up stays
ANSWER_WITHIN = 30  # seconds for yes or no. After that it is a no
KEYS = "https://aistudio.google.com/apikey"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

SETTINGS_TEXT = """# kardo's settings. Remove the # in front of a line to use it, then restart it.
# All of them are explained in README.md.

# key = "ctrl+alt+k"
# music = "spotify"
# mic = "microphone array"

# [modes]
# gaming = "open_app app=obs ; buffer_start ; volume_set level=60"
"""


class Worker(threading.Thread):
    """Listens, understands and does things. post(kind, value) tells the window about it."""

    def __init__(self, kardo: Kardo, post: Callable):
        super().__init__(daemon=True)
        self.kardo, self.post = kardo, post
        self.jobs: queue.Queue = queue.Queue()
        self.clicked: queue.Queue = queue.Queue()
        self.presses: queue.Queue = queue.Queue()
        self.talk = None
        self.spoken = False
        kardo.sure, kardo.tell = self.sure, self.tell
        kardo.finished = lambda record: post("finished", record)

    def run(self) -> None:
        comtypes.CoInitialize()
        self.guard(self.prepare)
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                try:
                    self.presses.get(timeout=0.2)
                except queue.Empty:
                    continue
                job = self.listen
            self.guard(job)
            self.post("idle", None)

    def guard(self, job: Callable) -> None:
        """A problem must never end this thread, because then the app would seem dead."""
        try:
            job()
        except Exception as problem:
            text = str(problem) if isinstance(problem, Cant) else f"That didn't work: {problem!r}"
            self.post("answer", text)

    def prepare(self) -> None:
        self.post("status", "Starting...")
        try:
            brain.start()
            brain.warm(self.kardo.settings["model"], self.kardo.settings["use_gpu"])
            apps.installed()
        except Cant as problem:
            self.post("status", str(problem))
            return
        try:
            from kardo import voice  # slow to load

            settings = self.kardo.settings
            ears = voice.Ears(config.PERSONAL / "speech", settings["mic"])
            mouth = voice.Mouth(settings["speak"])
            self.presses = voice.watch_key(settings["key"])
        except Cant as problem:
            self.post("status", f"Typing works, talking doesn't. {problem}")
            return
        self.talk = voice.Talk(ears, mouth, self.presses)
        self.talk.tell = self.tell
        self.post("status", f"Ready. Press {settings['key']} anywhere and speak.")

    def tell(self, text: str) -> None:
        self.post("answer", text)
        if self.spoken and self.talk:
            self.talk.mouth.say(text)

    def listen(self) -> None:
        if not self.talk:
            raise Cant("Talking isn't ready. The kardo window says why.")
        self.post("listening", None)

        def handle(text: str, spoken: bool) -> None:
            self.post("heard", text)
            self.kardo.handle(text, spoken=spoken)

        self.spoken = True
        self.talk.once(handle)

    def typed(self, text: str) -> None:
        def job() -> None:
            self.spoken = False
            self.post("heard", text)
            self.kardo.handle(text)

        self.jobs.put(job)

    def click(self, yes: bool) -> None:
        self.clicked.put(yes)
        self.presses.put(True)  # stops listening for a spoken answer

    def sure(self, text: str) -> bool:
        """Yes or no, by a click or, when you were talking, by voice."""
        while not self.clicked.empty():
            self.clicked.get_nowait()
        self.post("ask", text)
        try:
            if not self.spoken:
                return self.clicked.get(timeout=ANSWER_WITHIN)
            from kardo.voice import is_yes

            self.talk.mouth.say(text)
            answer = self.talk.hear() if self.clicked.empty() else ""
            return is_yes(answer) if self.clicked.empty() else self.clicked.get_nowait()
        except queue.Empty:
            return False
        finally:
            while not self.presses.empty():
                self.presses.get_nowait()


class Popup:
    """Shows what is going on, above everything else, without taking the keyboard from a game."""

    def __init__(self, root: tk.Tk, answer: Callable[[bool], None], fix: Callable[[], None]):
        self.root, self.timer = root, None
        self.box = tk.Toplevel(root, bg=DARK, padx=18, pady=12)
        self.box.overrideredirect(True)
        self.box.attributes("-topmost", True)
        self.box.withdraw()
        self.heard = tk.Label(self.box, bg=DARK, fg=SOFT, font=("Segoe UI", 10), wraplength=460)
        self.text = tk.Label(self.box, bg=DARK, fg=LIGHT, font=("Segoe UI", 12), wraplength=460)
        self.text.config(justify="left")
        self.heard.pack(anchor="w")
        self.text.pack(anchor="w")
        self.yes_no = self._buttons(("Yes", lambda: answer(True)), ("No", lambda: answer(False)))
        self.wrong = self._buttons(("Wrong? Fix it", fix))
        self.box.update_idletasks()
        handle = ctypes.windll.user32.GetParent(self.box.winfo_id())
        style = ctypes.windll.user32.GetWindowLongW(handle, -20)
        # 0x08000000: never becomes the active window. 0x80: not in Alt+Tab.
        ctypes.windll.user32.SetWindowLongW(handle, -20, style | 0x08000000 | 0x80)

    def _buttons(self, *buttons) -> tk.Frame:
        row = tk.Frame(self.box, bg=DARK)
        for text, job in buttons:
            button = tk.Button(row, text=text, command=job, bg="#33353c", fg=LIGHT, relief="flat")
            button.config(font=("Segoe UI", 10), padx=12, activebackground=BLUE)
            button.pack(side="left", padx=(0, 8), pady=(8, 0))
        return row

    def show(self, text: str, heard: str | None = None, ask=False, wrong=False, stay=False) -> None:
        if heard is not None:
            self.heard.config(text=heard)
        self.text.config(text=text[:600])
        for row, wanted in ((self.yes_no, ask), (self.wrong, wrong)):
            row.pack(anchor="w") if wanted else row.pack_forget()
        self.box.update_idletasks()
        width, height = self.box.winfo_reqwidth(), self.box.winfo_reqheight()
        x = (self.box.winfo_screenwidth() - width) // 2
        self.box.geometry(f"{width}x{height}+{x}+{self.box.winfo_screenheight() - height - 90}")
        self.box.deiconify()
        self.box.lift()
        if self.timer:
            self.root.after_cancel(self.timer)
        self.timer = None if stay else self.root.after(max(STAY, 70 * len(text)), self.box.withdraw)


class Fix:
    """Teaches kardo one sentence."""

    def __init__(self, app: "App", record: dict):
        self.app, self.record = app, record
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Fix this")
        self.said, self.does = tk.StringVar(value=record["text"]), tk.StringVar()
        self.does.set(short(record["steps"]))
        self._label(f"I heard: {record['heard']}", SOFT)
        self._label("What did you really say?")
        self._entry(self.said)
        ttk.Button(box, text="Ask the model again", command=self.again).pack(anchor="w")
        self._label("What should it do? Pick one, or write it. Put ; between two steps.")
        names = [self.form(name) for name in sorted(actions.ACTIONS)]
        names.append("start_mode mode=")
        self.pick = ttk.Combobox(box, values=names, state="readonly", width=60, height=18)
        self.pick.bind("<<ComboboxSelected>>", lambda _: self.does.set(self.pick.get()))
        self.pick.pack(fill="x", pady=(0, 6))
        self._entry(self.does)
        self._label("Copy the details from your sentence, like: music_play what=kesariya where=yt")
        row = tk.Frame(box, bg=DARK)
        row.pack(anchor="e", pady=(12, 0))
        ttk.Button(row, text="Cancel", command=box.destroy).pack(side="right")
        ttk.Button(row, text="Remember this", command=self.save).pack(side="right", padx=8)
        box.lift()
        box.focus_force()

    @staticmethod
    def form(name: str) -> str:
        return " ".join([name, *(f"{d}=" for d in actions.details(name))])

    def _label(self, text: str, color: str = LIGHT) -> None:
        label = tk.Label(self.box, text=text, bg=DARK, fg=color, font=("Segoe UI", 10))
        label.config(wraplength=520, justify="left")
        label.pack(anchor="w", pady=(8, 2))

    def _entry(self, variable: tk.StringVar) -> None:
        ttk.Entry(self.box, textvariable=variable, font=("Segoe UI", 11)).pack(fill="x", pady=4)

    def again(self) -> None:
        text, app = self.said.get().strip(), self.app

        def job() -> None:
            settings = app.kardo.settings
            steps = brain.ask(text, settings["model"], settings["use_gpu"])
            copied(text, steps)
            app.post("call", lambda: self.does.set(short(steps)))

        app.worker.jobs.put(job)

    def save(self) -> None:
        try:
            # An empty "where=" from the list just means it wasn't said.
            steps = [
                {key: value for key, value in step.items() if value not in ("", [""])}
                for step in actions.direct(self.does.get())
            ]
            for step in actions.expand(steps):
                actions.check(step)
            self.app.kardo.memory.teach(self.record["heard"], self.said.get(), steps)
        except Cant as problem:
            messagebox.showwarning(TITLE, str(problem), parent=self.box)
            return
        self.box.destroy()
        self.app.learned()


class Connect:
    """Asks for a Gemini key. The key is never shown, logged or printed."""

    def __init__(self, app: "App"):
        self.app = app
        box = self.box = tk.Toplevel(app.root, bg=DARK, padx=18, pady=14)
        box.title("Gemini")
        text = (
            "Gemini answers what your model and this PC can't. Only those sentences are sent to "
            "Google, with the date and time. On the free plan, Google may use them to improve its "
            "products. Your key is encrypted by Windows and stays on this PC."
        )
        label = tk.Label(box, text=text, bg=DARK, fg=LIGHT, font=("Segoe UI", 10))
        label.config(wraplength=460, justify="left")
        label.pack(anchor="w", pady=(0, 10))
        self.key = ttk.Entry(box, show="\u2022", font=("Segoe UI", 11))
        self.key.pack(fill="x", pady=4)
        self.result = tk.Label(box, bg=DARK, fg=SOFT, font=("Segoe UI", 10), wraplength=460)
        self.result.pack(anchor="w")
        row = tk.Frame(box, bg=DARK)
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Get a key", command=lambda: web.show(KEYS)).pack(side="left")
        ttk.Button(row, text="Connect", command=self.connect).pack(side="right")
        if app.kardo.gemini.key:
            self.result.config(text="Connected.")
            ttk.Button(row, text="Remove key", command=self.remove).pack(side="right", padx=8)
        box.lift()
        self.key.focus_force()

    def connect(self) -> None:
        key, app = self.key.get(), self.app
        self.result.config(text="Checking with Google...")

        def job() -> None:
            try:
                app.kardo.gemini.connect(key)
                text = "Connected. You can close this."
            except Cant as problem:
                text = str(problem)
            app.post("call", lambda: self.finished(text))

        app.worker.jobs.put(job)

    def finished(self, text: str) -> None:
        self.app.show_gemini()
        if self.box.winfo_exists():
            self.key.delete(0, "end")
            self.result.config(text=text)

    def remove(self) -> None:
        self.app.kardo.gemini.disconnect()
        self.finished("Removed.")


class App:
    def __init__(self, root: tk.Tk, kardo: Kardo):
        self.root, self.kardo = root, kardo
        self.messages: queue.Queue = queue.Queue()
        self.records: dict[str, dict] = {}
        self.last: dict | None = None
        self.worker = Worker(kardo, self.post)
        actions.alarm = lambda text: self.post("alarm", text)
        self.build()
        self.popup = Popup(root, self.worker.click, lambda: self.fix(self.last))
        self.read()

    def post(self, kind: str, value) -> None:
        """Safe from every thread."""
        self.messages.put((kind, value))

    def build(self) -> None:
        root = self.root
        root.title(TITLE)
        root.configure(bg=DARK, padx=16, pady=14)
        root.geometry("820x520")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=DARK, foreground=LIGHT, font=("Segoe UI", 10))
        edges = {name: "#3a3c44" for name in ("bordercolor", "lightcolor", "darkcolor")}
        for kind in ("TEntry", "TCombobox", "Treeview", "Treeview.Heading"):
            style.configure(kind, **edges)
        style.configure("TButton", background="#33353c", borderwidth=0, padding=(12, 6))
        style.map("TButton", background=[("active", BLUE)])
        style.configure("TEntry", fieldbackground="#2a2b31", insertcolor=LIGHT)
        style.configure("TCombobox", fieldbackground="#2a2b31", arrowcolor=LIGHT)
        style.map("TCombobox", fieldbackground=[("readonly", "#2a2b31")])
        style.map("TCheckbutton", background=[("active", DARK)])
        style.configure("Treeview", background="#232429", fieldbackground="#232429", rowheight=28)
        style.configure("Treeview.Heading", background="#33353c")
        style.map("Treeview", background=[("selected", BLUE)])

        self.status = tk.StringVar(value="Starting...")
        ttk.Label(root, textvariable=self.status, foreground=SOFT, wraplength=780).pack(anchor="w")
        top = ttk.Frame(root)
        top.pack(fill="x", pady=10)
        self.entry = ttk.Entry(top, font=("Segoe UI", 12))
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", lambda _: self.send())
        ttk.Button(top, text="Do it", command=self.send).pack(side="left", padx=8)
        ttk.Button(top, text="Talk", command=lambda: self.worker.presses.put(True)).pack(
            side="left"
        )
        columns = {"said": ("You said", 300), "did": ("It understood", 290), "end": ("Result", 170)}
        self.list = ttk.Treeview(root, columns=list(columns), show="headings", selectmode="browse")
        for name, (title, width) in columns.items():
            self.list.heading(name, text=title, anchor="w")
            self.list.column(name, width=width)
        self.list.bind("<Double-1>", lambda _: self.fix_selected())
        self.list.pack(fill="both", expand=True)
        bottom = ttk.Frame(root)
        bottom.pack(fill="x", pady=(10, 0))
        ttk.Button(bottom, text="Wrong? Fix it", command=self.fix_selected).pack(side="left")
        self.gemini = ttk.Button(bottom, command=lambda: Connect(self))
        self.gemini.pack(side="left", padx=(8, 0))
        self.practice = tk.BooleanVar(value=self.kardo.dry)
        ttk.Checkbutton(
            bottom, text="Only show, don't do", variable=self.practice, command=self.set_practice
        ).pack(side="left", padx=14)
        self.count = ttk.Label(bottom, foreground=SOFT)
        self.count.pack(side="right")
        self.learned()
        self.show_gemini()

    def learned(self) -> None:
        self.count.config(text=f"{len(self.kardo.memory)} things learned from you")

    def show_gemini(self) -> None:
        self.gemini.config(text="Gemini: on" if self.kardo.gemini.key else "Connect Gemini")

    def set_practice(self) -> None:
        self.kardo.dry = self.practice.get()

    def send(self) -> None:
        if text := self.entry.get().strip():
            self.entry.delete(0, "end")
            self.worker.typed(text)

    def fix_selected(self) -> None:
        chosen = self.list.selection()
        self.fix(self.records[chosen[0]] if chosen else self.last)

    def fix(self, record: dict | None) -> None:
        if record:
            self.kardo.memory.wrong(record["text"])
            Fix(self, record)

    def read(self) -> None:
        """Runs in the window's thread, 20 times a second."""
        while not self.messages.empty():
            self.show(*self.messages.get_nowait())
        self.root.after(50, self.read)

    def show(self, kind: str, value) -> None:
        if kind == "call":
            value()
        elif kind == "status":
            self.status.set(value)
        elif kind == "listening":
            self.popup.show("Listening...", heard="", stay=True)
        elif kind == "heard":
            self.popup.show("...", heard=value, stay=True)
        elif kind == "ask":
            self.popup.show(value, ask=True, stay=True)
        elif kind == "answer":
            self.popup.show(value)
        elif kind == "alarm":
            self.popup.show(value, heard="Time's up", stay=True)
            self.root.after(20_000, self.popup.box.withdraw)
        elif kind == "finished":
            self.last = value
            result = value["why"] or ("only shown" if value["dry"] else value["said"])
            row = (value["text"], short(value["steps"]), result.split("\n")[0])
            self.records[self.list.insert("", 0, values=row)] = value
            text = self.popup.text.cget("text")
            if value["dry"]:
                text = value["why"] or f"Would do: {short(value['steps'])}"
            self.popup.show(text, wrong=True)

    # --- the icon near the clock ---

    def icon(self):
        import pystray

        def later_on(job: Callable) -> Callable:
            return lambda *_: self.post("call", job)

        item = pystray.MenuItem
        return pystray.Icon(
            TITLE,
            picture(),
            TITLE,
            pystray.Menu(
                item("Open", later_on(self.open), default=True),
                item("Talk", lambda *_: self.worker.presses.put(True)),
                item("Settings", later_on(open_settings)),
                item(
                    "Start with Windows",
                    later_on(lambda: start_with_windows(not starts_with_windows())),
                    checked=lambda _: starts_with_windows(),
                ),
                pystray.Menu.SEPARATOR,
                item("Quit", later_on(self.quit)),
            ),
        )

    def open(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.entry.focus_force()

    def quit(self) -> None:
        waiting = ", ".join(later.waiting())
        if waiting and not messagebox.askyesno(TITLE, f"Stop and forget {waiting}?"):
            return
        self.root.quit()


def picture():
    """A white K with a small sound wave, on blue."""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, 248, 248), 56, fill=BLUE)
    draw.line((84, 64, 84, 192), fill="white", width=26)
    draw.line((156, 64, 92, 130, 156, 192), fill="white", width=26, joint="curve")
    draw.arc((130, 88, 210, 168), -50, 50, fill="white", width=14)
    return image


def open_settings() -> None:
    if not config.FILE.exists():
        config.FILE.parent.mkdir(exist_ok=True)
        config.FILE.write_text(SETTINGS_TEXT, encoding="utf-8")
    os.startfile(config.FILE, "edit")


def command() -> list[str]:
    """How Windows starts the app without a black window."""
    return [os.path.join(sys.prefix, "Scripts", "pythonw.exe"), "-m", "kardo.app"]


def starts_with_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, TITLE)
            return True
    except OSError:
        return False


def start_with_windows(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            program, *rest = command()
            line = " ".join([f'"{program}"', *rest, "--hidden"])
            winreg.SetValueEx(key, TITLE, 0, winreg.REG_SZ, line)
        else:
            winreg.DeleteValue(key, TITLE)


def install() -> str:
    """Puts kardo in the Start menu."""
    import comtypes.client

    icon = config.PERSONAL / "kardo.ico"
    icon.parent.mkdir(exist_ok=True)
    picture().save(icon, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
    shell = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    path = os.path.join(shell.SpecialFolders("Programs"), "kardo.lnk")
    program, *rest = command()
    link = shell.CreateShortcut(path)
    link.TargetPath, link.Arguments = program, " ".join(rest)
    link.IconLocation = str(icon)
    link.WorkingDirectory = str(config.PERSONAL.parent)
    link.Save()
    return "kardo is in the Start menu now."


def main() -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW(None, False, "kardo-app")
    if ctypes.get_last_error() == 183:  # it already exists
        ctypes.windll.user32.MessageBoxW(
            None, "kardo is already running, near the clock.", TITLE, 0
        )
        return 0
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("kardo.app")
    root = tk.Tk()
    try:
        kardo = Kardo(config.load())
    except Cant as problem:
        root.withdraw()
        messagebox.showerror(TITLE, str(problem))
        return 1
    from PIL import ImageTk

    small = ImageTk.PhotoImage(picture().resize((64, 64)))
    root.iconphoto(True, small)
    app = App(root, kardo)
    root.protocol("WM_DELETE_WINDOW", root.withdraw)  # the X only hides it
    if "--hidden" in sys.argv:
        root.withdraw()
    icon = app.icon()
    icon.run_detached()
    app.worker.start()
    try:
        root.mainloop()
    finally:
        icon.stop()
        kardo.loom.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
