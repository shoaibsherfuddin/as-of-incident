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
from .rules import Conclusion, conclude, listing_order, related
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


@dataclass(frozen=True)
class History:
    """The conclusions held at one moment, and every arrival that led there by moving one."""

    conclusions: tuple[Conclusion, ...]
    moves: tuple[int, ...]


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
        self._histories: dict[int, History] = {}
        self._concluded: dict[tuple[str, ...], list[Conclusion]] = {}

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
        rows = self.log.visible_at(when)
        return Snapshot(
            when,
            "as_of",
            collapse(r for r in rows if isinstance(r, Delivery)),
            list(self._history(when).conclusions),
            [r for r in rows if isinstance(r, Quarantined)],
        )

    def hindsight(self, at: str | int) -> Snapshot:
        """What had happened by `at` according to every row that ever arrived.

        This is also exactly what a replay that filters on event time alone would show at `at`.
        """
        when = self.instant(at)
        rows = self.log.everything()
        events = collapse(r for r in rows if isinstance(r, Delivery) and r.event_time <= when)
        conclusions = conclude(events, self.settings)
        since = {c.key: c.known_since for c in self._history(self._last_arrival).conclusions}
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
            [(x, y) for x, y in shared if x.meaning != y.meaning],
        )

    def changes(self, start: str | int, end: str | int) -> list[Diff]:
        """Each arrival in (start, end] that added, withdrew or altered a conclusion."""
        first, last = self.instant(start), self.instant(end)
        return [self.diff(p - 1, p) for p in self._history(last).moves if first < p]

    def neighbour_change(self, at: str | int, direction: str) -> Diff | None:
        """The closest conclusion change strictly before or after `at`, within the case window."""
        when = self.instant(at)
        first = self.instant(self.settings.window_start)
        last = self.instant(self.settings.window_end)
        if direction == "next":
            points = [p for p in self._history(last).moves if p > max(when, first)][:1]
        elif direction == "previous":
            points = [p for p in self._history(min(when - 1, last)).moves if p > first][-1:]
        else:
            raise ValueError("direction must be next or previous")
        return self.diff(points[0] - 1, points[0]) if points else None

    @property
    def _last_arrival(self) -> int:
        return self.log.change_points[-1] if self.log.change_points else 0

    def _history(self, when: int) -> History:
        """Replay every arrival up to `when`, using only rows visible at `when`.

        An arrival can only affect the people and events it is connected to, so each connected
        group is replayed separately instead of evaluating the whole case at every arrival.
        """
        i = bisect_right(self.log.change_points, when)
        if i == 0:
            return History((), ())
        point = self.log.change_points[i - 1]
        if point not in self._histories:
            held: list[Conclusion] = []
            moves: set[int] = set()
            visible = self.log.visible_at(point)
            for group in related(r for r in visible if isinstance(r, Delivery)):
                now: dict[Key, Conclusion] = {}
                for arrival, count in _arrivals(group):
                    before = now
                    now = {
                        c.key: replace(
                            c, known_since=before[c.key].known_since if c.key in before else arrival
                        )
                        for c in self._conclude(group[:count])
                    }
                    if {k: c.meaning for k, c in now.items()} != {
                        k: c.meaning for k, c in before.items()
                    }:
                        moves.add(arrival)
                held += now.values()
            self._histories[point] = History(
                tuple(sorted(held, key=listing_order)), tuple(sorted(moves))
            )
        return self._histories[point]

    def _conclude(self, rows: Sequence[Delivery]) -> list[Conclusion]:
        """Evaluate one group. Results are reused as the viewer moves between nearby times."""
        key = tuple(r.delivery_id for r in rows)
        if key not in self._concluded:
            self._concluded[key] = conclude(collapse(rows), self.settings)
        return self._concluded[key]


def _arrivals(rows: Sequence[Delivery]) -> list[tuple[int, int]]:
    """Each distinct arrival time with the number of rows that had arrived by then."""
    return list({r.available_at: n for n, r in enumerate(rows, start=1)}.items())
