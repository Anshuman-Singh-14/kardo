"""Reads kardo's own logs for the Logs window. They are in personal/logs, on this PC."""

import json
from datetime import datetime

from logloom import LEVELS, read_logs

from kardo import config

NEWEST = 2000  # records shown. The files have the rest


def load() -> list[dict]:
    """The newest first."""
    try:
        return read_logs(config.PERSONAL / "logs", last=NEWEST)[::-1]
    except FileNotFoundError:
        return []


def clock(record: dict) -> str:
    """The files use UTC. This is the PC's own time."""
    try:
        at = datetime.fromisoformat(record["ts"]).astimezone()
    except ValueError:
        return record["ts"]
    return f"{at:%d %b %Y, %H:%M:%S}"


def is_problem(record: dict) -> bool:
    return LEVELS[record["level"]] >= LEVELS["warning"] or bool(record["data"].get("why"))


def row(record: dict) -> tuple[str, str, str, str]:
    """When, what it is about, how it ended, and the reason."""
    data, error = record["data"], record.get("error") or {}
    about = data.get("heard") or data.get("skill") or record.get("msg") or ""
    why = data.get("why") or error.get("message") or ""
    if not why and "duration_ms" in data:
        why = f"{data['duration_ms'] / 1000:.1f} seconds"
    return clock(record), str(about), record["event"], " ".join(str(why).split())


def matches(record: dict, words: str) -> bool:
    whole = json.dumps(record, ensure_ascii=False).lower()
    return all(word in whole for word in words.lower().split())


def related(record: dict, records: list[dict]) -> list[dict]:
    """Everything that one sentence caused, in the order it happened."""
    trace = record.get("trace")
    return [r for r in reversed(records) if r.get("trace") == trace] if trace else [record]


def full(record: dict) -> str:
    """All of it, for reading."""
    lines = [f"{clock(record)}   {record['channel']} / {record['event']}   ({record['level']})"]
    if record.get("msg"):
        lines.append(record["msg"])
    for name, value in record["data"].items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if "\n" in text.strip():
            lines += [f"{name}:", *(f"    {line}" for line in text.strip().splitlines())]
        else:
            lines.append(f"{name}: {text.strip()}")
    if isinstance(record.get("error"), dict):
        lines += ["error:", *(f"    {x}" for x in str(record["error"].get("stack")).splitlines())]
    return "\n".join(lines)
