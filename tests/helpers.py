"""Small builders so each test states only the fields it is about."""

import json

from as_of_incident.replay import Case
from as_of_incident.settings import CaseSettings

DAY = "2026-03-10"
SETTINGS = CaseSettings(
    title="Test case",
    timezone="America/Chicago",
    window_start=f"{DAY}T08:30:00-05:00",
    window_end=f"{DAY}T09:45:00-05:00",
    org_label="northpier",
    trusted_hosts=("login.northpier.example",),
    internal_domains=("northpier.example",),
)
LOOKALIKE = "n0rthpier-login.example"


def at(clock: str) -> str:
    """'09:14' or '09:14:30' on the case day, in case-local time."""
    if clock.count(":") == 1:
        clock += ":00"
    return f"{DAY}T{clock}-05:00"


_counter = 0


def rec(source, event_id, kind, event, arrived, delivery=None, **data):
    global _counter
    _counter += 1
    return {
        "delivery_id": delivery or f"t-{_counter:05d}",
        "source": source,
        "event_id": event_id,
        "kind": kind,
        "event_time": at(event) if len(event) <= 8 else event,
        "available_at": at(arrived) if len(arrived) <= 8 else arrived,
        "data": data,
    }


def logon(event_id, event, arrived, username="NP\\mvale", upn="mara@northpier.example", **kw):
    return rec("endpoint", event_id, "logon", event, arrived, username=username, upn=upn, **kw)


def submit(event_id, event, arrived, username="NP\\mvale", host=LOOKALIKE, **kw):
    return rec(
        "endpoint", event_id, "web_form_submit", event, arrived, username=username, host=host, **kw
    )


def signin(
    event_id, event, arrived, country="US", account="mara@northpier.example", result="success", **kw
):
    return rec(
        "signin", event_id, "signin", event, arrived,
        account=account, country=country, result=result, **kw,
    )  # fmt: skip


def lines(records):
    return [r if isinstance(r, str) else json.dumps(r) for r in records]


def case(*records) -> Case:
    return Case.from_lines(lines(records), SETTINGS)


def rules(snapshot):
    return sorted(c.rule for c in snapshot.conclusions)


def one(snapshot, rule):
    found = [c for c in snapshot.conclusions if c.rule == rule]
    assert len(found) == 1, f"expected one {rule}, got {found}"
    return found[0]
