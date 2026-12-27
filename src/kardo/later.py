"""Things that happen later: timers, reminders and a planned shutdown.

They wait inside this program, so they are gone when it is closed. Windows' own planned shutdown
isn't used, because it closes programs by force and unsaved work is lost.
"""

import threading
import time
from collections.abc import Callable
from datetime import datetime

_waiting: dict[int, tuple[datetime, str, bool]] = {}
_lock = threading.Lock()
_next = 0


def plan(at: datetime, name: str, job: Callable[[], object], power: bool = False) -> None:
    global _next
    with _lock:
        _next += 1
        number = _next
        _waiting[number] = (at, name, power)

    def wait() -> None:
        # Short sleeps, so that it is still on time after the laptop has slept.
        while (left := (at - datetime.now()).total_seconds()) > 0:
            time.sleep(min(left, 1))
            if number not in _waiting:
                return
        with _lock:
            if _waiting.pop(number, None) is None:
                return
        try:
            job()
        except Exception as problem:  # a thread has nobody else to tell
            print(f"\n  {name} didn't work: {problem}")

    threading.Thread(target=wait, daemon=True).start()


def cancel_power() -> list[str]:
    with _lock:
        numbers = [number for number, (_, _, power) in _waiting.items() if power]
        return [_waiting.pop(number)[1] for number in numbers]


def waiting() -> list[str]:
    return [
        f"{name} at {at:%H:%M}" for at, name, _ in sorted(_waiting.values(), key=lambda w: w[0])
    ]


def clock(at: datetime) -> str:
    return f"{at:%H:%M}" if at.date() == datetime.now().date() else f"{at:%a %d %b, %H:%M}"
