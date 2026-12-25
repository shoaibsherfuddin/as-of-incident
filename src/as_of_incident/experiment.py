"""Measure how often a replay that uses event time alone misstates what was known.

The reference for each minute is built without the as-of gate: rows that had not arrived are
removed from the input first, and everything left is evaluated. It shares the rules with both
replays, so this checks *which rows were used*, not whether the rules themselves are right.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import groupby

from .generate import SETTINGS, random_case, to_jsonl
from .records import Delivery, collapse, parse_instant, parse_line
from .replay import Case
from .rules import conclude

MINUTE = 60_000
TICKS = 180
LAGS = (0.0, 1.0, 5.0, 15.0)

State = frozenset[tuple[str, tuple[str, ...], str]]


@dataclass(frozen=True)
class Result:
    seed: int
    lag: float
    ticks: int
    wrong_as_of: int
    wrong_event_time: int
    too_much: int
    too_little: int
    takeover_lead: int | None


@dataclass(frozen=True)
class Row:
    lag: float
    cases: int
    ticks: int
    wrong_as_of: int
    wrong_event_time: int
    too_much: int
    too_little: int
    early_takeovers: int
    median_lead: float


def _state(deliveries: Iterable[Delivery]) -> State:
    found = conclude(collapse(deliveries), SETTINGS)
    return frozenset((c.rule, c.events, c.status) for c in found)


def compare(seed: int, lag: float) -> Result:
    """Replay one random case minute by minute, three ways."""
    lines = to_jsonl(random_case(seed, lag)).splitlines()
    case = Case.from_lines(lines, SETTINGS)
    parsed = [parse_line(line, i) for i, line in enumerate(lines)]
    rows = [r for r in parsed if isinstance(r, Delivery)]
    rows.sort(key=lambda r: (r.available_at, r.delivery_id))

    start = parse_instant(SETTINGS.window_start)
    wrong_as_of = wrong_event_time = too_much = too_little = 0
    first: dict[str, int] = {}
    for tick in range(TICKS):
        now = start + tick * MINUTE
        reference = _state(r for r in rows if r.available_at <= now)
        naive = _state(r for r in rows if r.event_time <= now)
        ours = frozenset((c.rule, c.events, c.status) for c in case.snapshot(now).conclusions)
        wrong_as_of += ours != reference
        wrong_event_time += naive != reference
        too_much += bool(naive - reference)
        too_little += bool(reference - naive)
        for name, state in (("naive", naive), ("real", reference)):
            if any(rule == "takeover_likely" for rule, _, _ in state):
                first.setdefault(name, tick)
    lead = first["real"] - first["naive"] if len(first) == 2 else None
    return Result(
        seed, lag, TICKS, wrong_as_of, wrong_event_time, too_much, too_little, lead
    )  # fmt: skip


def _star(job: tuple[int, float]) -> Result:
    return compare(*job)


def run(cases: int, workers: int) -> list[Row]:
    jobs = [(seed, lag) for lag in LAGS for seed in range(cases)]
    with ProcessPoolExecutor(workers) as pool:
        return summarize(list(pool.map(_star, jobs, chunksize=5)))


def summarize(results: Sequence[Result]) -> list[Row]:
    rows = []
    for lag, group in groupby(sorted(results, key=lambda r: r.lag), key=lambda r: r.lag):
        found = list(group)
        leads = [r.takeover_lead for r in found if r.takeover_lead is not None]
        rows.append(
            Row(
                lag,
                len(found),
                sum(r.ticks for r in found),
                sum(r.wrong_as_of for r in found),
                sum(r.wrong_event_time for r in found),
                sum(r.too_much for r in found),
                sum(r.too_little for r in found),
                sum(lead > 0 for lead in leads),
                statistics.median(leads) if leads else 0,
            )
        )
    return rows


def to_markdown(rows: Sequence[Row]) -> str:
    out = [
        "| Median delay | Minutes checked | As-of replay wrong | Event-time replay wrong "
        "| Claims too much | Misses something held | Cases with an early takeover | Median lead |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:

        def share(n: int, total: int = r.ticks) -> str:
            return f"{n} ({100 * n / total:.1f}%)"

        out.append(
            f"| {r.lag:g} min | {r.ticks} | {share(r.wrong_as_of)} | {share(r.wrong_event_time)} "
            f"| {share(r.too_much)} | {share(r.too_little)} "
            f"| {r.early_takeovers} of {r.cases} | {r.median_lead:g} min |"
        )
    return "\n".join(out) + "\n"
