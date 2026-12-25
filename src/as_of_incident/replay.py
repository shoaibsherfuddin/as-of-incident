"""Answer "what was known at T?" for any T.

`CaseLog.visible_at` is the only way rows reach the rules in an as-of view. Everything shown for
time T, including when a conclusion was first known, is computed from what that method returns.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .records import (
    Delivery,
    Event,
    Quarantined,
    Unplaceable,
    collapse,
    iso,
    parse_instant,
    parse_line,
)
from .rules import Conclusion, conclude
from .settings import CaseSettings

Key = tuple[str, tuple[str, ...]]


@dataclass(frozen=True)
class Snapshot:
    at: int
    mode: str
    events: list[Event]
    conclusions: list[Conclusion]
    quarantined: list[Quarantined]

    def to_json(self) -> dict[str, Any]:
        return {
            "at": iso(self.at),
            "mode": self.mode,
            "events": [e.to_json() for e in self.events],
            "conclusions": [c.to_json() for c in self.conclusions],
            "quarantined": [q.to_json() for q in self.quarantined],
        }


@dataclass(frozen=True)
class Diff:
    start: int
    end: int
    events_added: list[Event]
    events_updated: list[Event]
    added: list[Conclusion]
    withdrawn: list[Conclusion]
    changed: list[tuple[Conclusion, Conclusion]]

    @property
    def conclusions_moved(self) -> bool:
        return bool(self.added or self.withdrawn or self.changed)

    def to_json(self) -> dict[str, Any]:
        return {
            "from": iso(self.start),
            "to": iso(self.end),
            "events_added": [e.to_json() for e in self.events_added],
            "events_updated": [e.to_json() for e in self.events_updated],
            "added": [c.to_json() for c in self.added],
            "withdrawn": [c.to_json() for c in self.withdrawn],
            "changed": [{"before": a.to_json(), "after": b.to_json()} for a, b in self.changed],
        }


class CaseLog:
    """Rows in arrival order. Input order is irrelevant."""

    def __init__(self, rows: Iterable[Delivery | Quarantined]) -> None:
        ordered = sorted(rows, key=lambda r: (r.available_at, r.delivery_id, repr(r)))
        self._rows = _reject_reused_ids(ordered)
        self._arrivals = [r.available_at for r in self._rows]
        self.change_points: tuple[int, ...] = tuple(sorted(set(self._arrivals)))

    def visible_at(self, at: int) -> Sequence[Delivery | Quarantined]:
        """Every row that had arrived by `at`, inclusive. The gate for as-of views."""
        return self._rows[: bisect_right(self._arrivals, at)]

    def everything(self) -> Sequence[Delivery | Quarantined]:
        """All rows regardless of arrival. Only hindsight may call this."""
        return self._rows


def _reject_reused_ids(
    ordered: Sequence[Delivery | Quarantined],
) -> list[Delivery | Quarantined]:
    seen: dict[str, Delivery] = {}
    kept: list[Delivery | Quarantined] = []
    for row in ordered:
        if isinstance(row, Delivery):
            earlier = seen.setdefault(row.delivery_id, row)
            if earlier is not row:
                if earlier == row:
                    continue
                reason = "delivery_id: already used by a different row"
                row = Quarantined(row.available_at, row.delivery_id, reason)
        kept.append(row)
    return kept


class Case:
    def __init__(
        self, log: CaseLog, settings: CaseSettings, unplaceable: Sequence[Unplaceable] = ()
    ) -> None:
        self.log = log
        self.settings = settings
        self.unplaceable = tuple(unplaceable)
        self._concluded: dict[int, tuple[list[Event], list[Conclusion]]] = {}

    @classmethod
    def from_lines(cls, lines: Iterable[str], settings: CaseSettings) -> Case:
        rows: list[Delivery | Quarantined] = []
        unplaceable = []
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            row = parse_line(line, number)
            if isinstance(row, Unplaceable):
                unplaceable.append(row)
            else:
                rows.append(row)
        return cls(CaseLog(rows), settings, unplaceable)

    @staticmethod
    def instant(value: str | int) -> int:
        return value if isinstance(value, int) else parse_instant(value)

    def snapshot(self, at: str | int) -> Snapshot:
        """What could have been known at `at`."""
        when = self.instant(at)
        events, conclusions = self._evaluate(when)
        since = self._known_since(when, {c.key for c in conclusions})
        return Snapshot(
            when,
            "as_of",
            events,
            [replace(c, known_since=since[c.key]) for c in conclusions],
            [r for r in self.log.visible_at(when) if isinstance(r, Quarantined)],
        )

    def hindsight(self, at: str | int) -> Snapshot:
        """What had happened by `at` according to every row that ever arrived.

        This is also exactly what a replay that filters on event time alone would show at `at`.
        """
        when = self.instant(at)
        rows = self.log.everything()
        events = collapse(r for r in rows if isinstance(r, Delivery) and r.event_time <= when)
        conclusions = conclude(events, self.settings)
        last = self.log.change_points[-1] if self.log.change_points else when
        since = self._known_since(last, {c.key for c in conclusions})
        return Snapshot(
            when,
            "hindsight",
            events,
            [replace(c, known_since=since.get(c.key)) for c in conclusions],
            [r for r in rows if isinstance(r, Quarantined)],
        )

    def diff(self, start: str | int, end: str | int) -> Diff:
        a, b = self.snapshot(start), self.snapshot(end)
        if a.at > b.at:
            raise ValueError("the start of a comparison must not be after its end")
        old_events = {e.key: e for e in a.events}
        old, new = {c.key: c for c in a.conclusions}, {c.key: c for c in b.conclusions}
        shared = [(old[k], new[k]) for k in new if k in old]
        return Diff(
            a.at,
            b.at,
            [e for e in b.events if e.key not in old_events],
            [e for e in b.events if e.key in old_events and e != old_events[e.key]],
            [c for k, c in new.items() if k not in old],
            [c for k, c in old.items() if k not in new],
            [
                (x, y)
                for x, y in shared
                if (x.status, x.person, x.statement) != (y.status, y.person, y.statement)
            ],
        )

    def changes(self, start: str | int, end: str | int) -> list[Diff]:
        """Each arrival in (start, end] that added, withdrew or altered a conclusion."""
        first, last = self.instant(start), self.instant(end)
        points = [p for p in self.log.change_points if first < p <= last]
        diffs = (self.diff(p - 1, p) for p in points)
        return [d for d in diffs if d.conclusions_moved]

    def neighbour_change(self, at: str | int, direction: str) -> Diff | None:
        """The closest conclusion change strictly before or after `at`, within the case window."""
        when = self.instant(at)
        first, last = (
            self.instant(self.settings.window_start),
            self.instant(self.settings.window_end),
        )
        points = [p for p in self.log.change_points if first < p <= last]
        if direction == "next":
            candidates = [p for p in points if p > when]
        elif direction == "previous":
            candidates = [p for p in reversed(points) if p < when]
        else:
            raise ValueError("direction must be next or previous")
        diffs = (self.diff(p - 1, p) for p in candidates)
        return next((d for d in diffs if d.conclusions_moved), None)

    def _evaluate(self, when: int) -> tuple[list[Event], list[Conclusion]]:
        """Conclusions only move when a row arrives, so results are cached per arrival."""
        points = self.log.change_points
        i = bisect_right(points, when)
        if i == 0:
            return [], []
        point = points[i - 1]
        if point not in self._concluded:
            events = collapse(r for r in self.log.visible_at(point) if isinstance(r, Delivery))
            self._concluded[point] = (events, conclude(events, self.settings))
        return self._concluded[point]

    def _known_since(self, when: int, wanted: set[Key]) -> dict[Key, int]:
        """Walk back through arrivals to where each conclusion's current unbroken run began."""
        since: dict[Key, int] = {}
        open_keys = set(wanted)
        for point in reversed(self.log.change_points[: bisect_right(self.log.change_points, when)]):
            if not open_keys:
                break
            present = {c.key for c in self._evaluate(point)[1]}
            open_keys &= present
            for key in open_keys:
                since[key] = point
        return since
