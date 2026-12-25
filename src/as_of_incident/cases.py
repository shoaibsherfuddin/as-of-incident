"""Load cases from disk and convert between instants and case-local clock times."""

from __future__ import annotations

import re
from datetime import datetime
from importlib.resources import as_file, files
from pathlib import Path
from zoneinfo import ZoneInfo

from .records import parse_instant
from .replay import Case
from .settings import CaseSettings

RECORDS, SETTINGS = "records.jsonl", "case.json"


def load_case(folder: Path) -> Case:
    settings = CaseSettings.load(folder / SETTINGS)
    with (folder / RECORDS).open(encoding="utf-8") as lines:
        return Case.from_lines(lines, settings)


def bundled_case() -> Case:
    with as_file(files("as_of_incident").joinpath("example")) as folder:
        return load_case(folder)


def clock(instant: int, zone: str) -> str:
    return datetime.fromtimestamp(instant / 1000, ZoneInfo(zone)).strftime("%H:%M:%S")


def stamp(instant: int, zone: str) -> str:
    """Date, time and offset, for text that will be read away from the case."""
    local = datetime.fromtimestamp(instant / 1000, ZoneInfo(zone))
    return local.strftime("%Y-%m-%d %H:%M:%S %z")


def short(instant: int, settings: CaseSettings) -> str:
    """Clock time on the case day, with the date added for any other day."""
    zone = settings.timezone
    if stamp(instant, zone)[:10] == stamp(parse_instant(settings.window_start), zone)[:10]:
        return clock(instant, zone)
    return stamp(instant, zone)[:19]


def parse_when(text: str, settings: CaseSettings) -> int:
    """Accept '09:14' or '09:14:30' on the case day, or a full timestamp with an offset."""
    match = re.fullmatch(r"(\d{2}):(\d{2})(?::(\d{2}))?", text)
    if not match:
        return parse_instant(text)
    zone = ZoneInfo(settings.timezone)
    day = datetime.fromtimestamp(parse_instant(settings.window_start) / 1000, zone)
    hour, minute, second = (int(g or 0) for g in match.groups())
    try:
        local = day.replace(hour=hour, minute=minute, second=second, microsecond=0, fold=0)
    except ValueError:
        raise ValueError(f"not a clock time: {text!r}") from None
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError(
            f"{text} is skipped or repeated by a clock change; give a full time with an offset"
        )
    return round(local.timestamp() * 1000)
