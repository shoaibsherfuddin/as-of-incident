"""Parse deliveries and collapse them into events.

A *delivery* is one row handed to the analyst's tooling. It carries two clocks: `event_time`, set
by the system that saw the event, and `available_at`, set by the collector when the row arrived.
Several deliveries can describe the same event. If they agree, they are duplicates. If they
disagree, every distinct *version* is kept.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

SOURCES = ("endpoint", "signin", "email")

# Fields each kind must carry, as non-empty strings. Extra fields are allowed and preserved.
REQUIRED: dict[str, tuple[str, tuple[str, ...]]] = {
    "logon": ("endpoint", ("username", "upn")),
    "web_form_submit": ("endpoint", ("username", "host")),
    "signin": ("signin", ("account", "country", "result")),
    "delivered": ("email", ("recipient", "sender", "subject", "url_host")),
    "inbox_rule_created": ("email", ("mailbox", "forward_to")),
}


def parse_instant(value: object) -> int:
    """Return milliseconds since the epoch. A time without a UTC offset is an error, not a guess."""
    if not isinstance(value, str) or "T" not in value:
        raise ValueError(f"not a timestamp: {value!r}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"not a timestamp: {value!r}") from None
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp has no UTC offset: {value!r}")
    return round(parsed.timestamp() * 1000)


def iso(instant: int) -> str:
    text = datetime.fromtimestamp(instant / 1000, UTC).isoformat(
        timespec="milliseconds" if instant % 1000 else "seconds"
    )
    return text.replace("+00:00", "Z")


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    source: str
    event_id: str
    kind: str
    event_time: int
    available_at: int
    data: dict[str, Any]

    @property
    def content(self) -> str:
        return canonical([self.kind, self.event_time, self.data])


@dataclass(frozen=True)
class Quarantined:
    """A row that arrived at a known time but cannot be trusted as evidence."""

    available_at: int
    delivery_id: str
    reason: str

    def to_json(self) -> dict[str, Any]:
        return {
            "delivery_id": self.delivery_id,
            "available_at": iso(self.available_at),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Unplaceable:
    """A row with no usable arrival time. It cannot appear in any as-of view."""

    line: int
    reason: str


def parse_line(line: str, number: int) -> Delivery | Quarantined | Unplaceable:
    try:
        raw = json.loads(line)
    except json.JSONDecodeError as error:
        return Unplaceable(number, f"not JSON: {error.msg}")
    if not isinstance(raw, dict):
        return Unplaceable(number, "not a JSON object")
    try:
        available_at = parse_instant(raw.get("available_at"))
    except ValueError as error:
        return Unplaceable(number, f"available_at: {error}")

    name = raw.get("delivery_id")
    delivery_id = name if isinstance(name, str) and name else "(no delivery_id)"
    try:
        return _parse_body(raw, available_at)
    except ValueError as error:
        return Quarantined(available_at, delivery_id, str(error))


def _parse_body(raw: dict[str, Any], available_at: int) -> Delivery:
    for field in ("delivery_id", "source", "event_id", "kind"):
        if not isinstance(raw.get(field), str) or not raw[field]:
            raise ValueError(f"{field}: missing or not text")
    if raw["source"] not in SOURCES:
        raise ValueError(f"source: unknown source {raw['source']!r}")
    if raw["kind"] not in REQUIRED:
        raise ValueError(f"kind: unknown kind {raw['kind']!r}")
    source, fields = REQUIRED[raw["kind"]]
    if raw["source"] != source:
        raise ValueError(f"kind: {raw['kind']!r} does not belong to source {raw['source']!r}")
    data = raw.get("data")
    if not isinstance(data, dict):
        raise ValueError("data: missing or not an object")
    for field in fields:
        if not isinstance(data.get(field), str) or not data[field]:
            raise ValueError(f"data.{field}: missing or not text")
    try:
        event_time = parse_instant(raw.get("event_time"))
    except ValueError as error:
        raise ValueError(f"event_time: {error}") from None
    return Delivery(
        raw["delivery_id"], source, raw["event_id"], raw["kind"], event_time, available_at, data
    )


@dataclass(frozen=True)
class Version:
    """One distinct account of an event, with every delivery that repeated it."""

    kind: str
    event_time: int
    data: dict[str, Any]
    deliveries: tuple[Delivery, ...]

    @property
    def first(self) -> Delivery:
        return self.deliveries[0]

    def to_json(self) -> dict[str, Any]:
        return {
            "event_time": iso(self.event_time),
            "first_available": iso(self.first.available_at),
            "data": self.data,
            "delivery_ids": [d.delivery_id for d in self.deliveries],
        }


@dataclass(frozen=True)
class Event:
    source: str
    event_id: str
    versions: tuple[Version, ...]

    @property
    def key(self) -> str:
        return f"{self.source}/{self.event_id}"

    @property
    def event_time(self) -> int:
        return self.versions[0].event_time

    @property
    def first_available(self) -> int:
        return self.versions[0].first.available_at

    @property
    def delivery_ids(self) -> tuple[str, ...]:
        return tuple(d.delivery_id for v in self.versions for d in v.deliveries)

    @property
    def clock_suspect(self) -> bool:
        """The source says this happened after we already had the row, so a clock is wrong."""
        return any(v.event_time > v.first.available_at for v in self.versions)

    @property
    def conflicting_fields(self) -> tuple[str, ...]:
        if len(self.versions) == 1:
            return ()
        found = set()
        if len({v.kind for v in self.versions}) > 1:
            found.add("kind")
        if len({v.event_time for v in self.versions}) > 1:
            found.add("event_time")
        for name in {k for v in self.versions for k in v.data}:
            if len({canonical(v.data.get(name)) for v in self.versions}) > 1:
                found.add(f"data.{name}")
        return tuple(sorted(found))

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "source": self.source,
            "event_id": self.event_id,
            "kind": self.versions[0].kind,
            "event_time": iso(self.event_time),
            "first_available": iso(self.first_available),
            "clock_suspect": self.clock_suspect,
            "conflicting_fields": list(self.conflicting_fields),
            "versions": [v.to_json() for v in self.versions],
        }


def collapse(deliveries: Iterable[Delivery]) -> list[Event]:
    """Group deliveries into events ordered by event time. The first to arrive comes first."""
    grouped: dict[tuple[str, str], dict[str, list[Delivery]]] = {}
    for d in sorted(deliveries, key=lambda d: (d.available_at, d.delivery_id)):
        grouped.setdefault((d.source, d.event_id), {}).setdefault(d.content, []).append(d)
    events = [
        Event(source, event_id, tuple(_version(same) for same in versions.values()))
        for (source, event_id), versions in grouped.items()
    ]
    return sorted(events, key=lambda e: (e.event_time, e.key))


def _version(same: Sequence[Delivery]) -> Version:
    first = same[0]
    return Version(first.kind, first.event_time, first.data, tuple(same))
