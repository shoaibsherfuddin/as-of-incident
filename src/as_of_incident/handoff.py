"""Write a shift handoff that states only what was known at one moment."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from .cases import short, stamp
from .records import Delivery, Event, canonical
from .replay import Case
from .rules import Conclusion


def _digest(case: Case, when: int) -> str:
    """Fingerprint of the rows behind the handoff, so a reader can confirm they hold the same."""
    rows = [
        [r.delivery_id, r.source, r.event_id, r.kind, r.event_time, r.available_at, r.data]
        if isinstance(r, Delivery)
        else [r.delivery_id, r.available_at, r.reason]
        for r in case.log.visible_at(when)
    ]
    return hashlib.sha256(canonical(rows).encode()).hexdigest()


def withdrawn_by(case: Case, when: int) -> list[tuple[int, Conclusion]]:
    """Conclusions that were held earlier in the window and are no longer held at `when`."""
    current = {c.key for c in case.snapshot(when).conclusions}
    last: dict[tuple[str, tuple[str, ...]], tuple[int, Conclusion]] = {}
    start = case.instant(case.settings.window_start)
    for diff in case.changes(min(start, when), when):
        for c in diff.withdrawn:
            last[c.key] = (diff.end, c)
    return [entry for key, entry in sorted(last.items()) if key not in current]


def to_json(case: Case, at: str | int) -> dict[str, Any]:
    snap = case.snapshot(at)
    return {
        "title": case.settings.title,
        "evidence_sha256": _digest(case, snap.at),
        **snap.to_json(),
        "withdrawn": [
            {"withdrawn_at": stamp(t, case.settings.timezone), **c.to_json()}
            for t, c in withdrawn_by(case, snap.at)
        ],
    }


def _safe(text: object) -> str:
    """Neutralize Markdown, HTML and live links in text that came from telemetry."""
    flat = re.sub(r"\s+", " ", str(text))
    flat = re.sub(r"http(s?)://", r"hxxp\1://", flat, flags=re.IGNORECASE)
    flat = flat.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", flat)


def to_markdown(case: Case, at: str | int) -> str:
    snap = case.snapshot(at)
    zone = case.settings.timezone

    def local(instant: int) -> str:
        return short(instant, case.settings)

    out = [
        f"# {_safe(case.settings.title)}: handoff as of {local(snap.at)}",
        "",
        f"State of knowledge at {stamp(snap.at, zone)} ({zone}). "
        "Records that arrived later are not reflected here.",
        "",
        f"Evidence fingerprint (SHA-256): `{_digest(case, snap.at)}`",
        "",
        "## Conclusions",
        "",
    ]
    for c in snap.conclusions:
        flag = "" if c.status == "supported" else " **Contested**: the source sent two versions."
        assert c.known_since is not None
        out.append(f"- {_safe(c.statement)}.{flag}")
        out.append(f"  Known since {local(c.known_since)}. Rows: {', '.join(c.support)}")
    if not snap.conclusions:
        out.append("None of the rules had enough evidence.")

    gone = withdrawn_by(case, snap.at)
    if gone:
        out += ["", "## Withdrawn", ""]
        out += [f"- {_safe(c.statement)}. Withdrawn at {local(t)}." for t, c in gone]

    out += [
        "",
        "## Evidence",
        "",
        "| Happened | Arrived | Source | Event | Rows | Details |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for e in snap.events:
        for v in e.versions:
            details = "; ".join(f"{k}={v.data[k]}" for k in sorted(v.data))
            cells = [
                local(v.event_time),
                local(v.first.available_at),
                e.source,
                _safe(e.event_id),
                _safe(", ".join(d.delivery_id for d in v.deliveries)),
                _safe(details + _notes(e)),
            ]
            out.append("| " + " | ".join(cells) + " |")
    if snap.quarantined:
        out += ["", "## Set aside as unreadable", ""]
        out += [
            f"- {_safe(q.delivery_id)}, arrived {local(q.available_at)}: {_safe(q.reason)}"
            for q in snap.quarantined
        ]
    return "\n".join(out) + "\n"


def _notes(e: Event) -> str:
    notes = ""
    if e.conflicting_fields:
        notes += f" (versions disagree on {', '.join(e.conflicting_fields)})"
    if e.clock_suspect:
        notes += " (stamped later than it arrived; source clock suspect)"
    return notes
