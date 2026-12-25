"""Properties that must hold for any input, not only the scripted story."""

import json
import random
from dataclasses import replace

from helpers import SETTINGS, lines
from hypothesis import given, settings
from hypothesis import strategies as st

from as_of_incident.records import collapse, parse_line
from as_of_incident.replay import Case
from as_of_incident.rules import conclude

BASE = 1_773_147_600_000  # 2026-03-10T08:00:00-05:00
PEOPLE = ["mara", "theo"]


def iso(minute):
    from datetime import UTC, datetime

    return datetime.fromtimestamp((BASE + minute * 60_000) / 1000, UTC).isoformat()


@st.composite
def record(draw):
    who = draw(st.sampled_from(PEOPLE))
    upn, user = f"{who}@northpier.example", f"NP\\{who}"
    source, kind, data = draw(
        st.sampled_from(
            [
                ("endpoint", "logon", {"username": user, "upn": upn}),
                ("endpoint", "logon", {"username": "NP\\kiosk", "upn": upn}),
                (
                    "endpoint",
                    "web_form_submit",
                    {"username": "NP\\kiosk", "host": "n0rthpier.example"},
                ),
                ("endpoint", "web_form_submit", {"username": user, "host": "n0rthpier.example"}),
                ("signin", "signin", {"account": upn, "country": "US", "result": "success"}),
                ("signin", "signin", {"account": upn, "country": "NL", "result": "success"}),
                ("signin", "signin", {"account": upn, "country": "NL", "result": "failure"}),
                ("email", "inbox_rule_created", {"mailbox": upn, "forward_to": "x@out.example"}),
            ]
        )
    )
    event = draw(st.integers(0, 60))
    return {
        "source": source,
        "event_id": f"{kind}-{draw(st.integers(0, 6))}",
        "kind": kind,
        "event_time": iso(event),
        "available_at": iso(max(0, event + draw(st.integers(-3, 40)))),
        "data": data,
    }


@st.composite
def log(draw):
    rows = draw(st.lists(record(), max_size=18))
    return [r | {"delivery_id": f"d-{i:03d}"} for i, r in enumerate(rows)]


def view(records, when):
    return json.dumps(Case.from_lines(lines(records), SETTINGS).snapshot(when).to_json())


@settings(max_examples=300, deadline=None)
@given(log(), st.integers(0, 100))
def test_view_is_identical_when_future_records_are_physically_deleted(rows, minute):
    when = iso(minute)
    cutoff = Case.instant(when)
    arrived = [r for r in rows if Case.instant(r["available_at"]) <= cutoff]
    assert view(rows, when) == view(arrived, when)


@settings(max_examples=150, deadline=None)
@given(log(), st.integers(0, 100), st.integers())
def test_input_order_does_not_matter(rows, minute, seed):
    shuffled = rows[:]
    random.Random(seed).shuffle(shuffled)
    assert view(rows, iso(minute)) == view(shuffled, iso(minute))


@settings(max_examples=200, deadline=None)
@given(log(), st.integers(0, 100))
def test_cited_rows_alone_reproduce_each_conclusion(rows, minute):
    when = iso(minute)
    snap = Case.from_lines(lines(rows), SETTINGS).snapshot(when)
    for c in snap.conclusions:
        cited = [r for r in rows if r["delivery_id"] in c.support]
        again = Case.from_lines(lines(cited), SETTINGS).snapshot(when)
        match = [x for x in again.conclusions if (x.rule, x.events) == (c.rule, c.events)]
        assert match and match[0].status == c.status, (c, again.conclusions)


@settings(max_examples=300, deadline=None)
@given(log(), st.integers(0, 100))
def test_evaluating_people_separately_equals_evaluating_everything_at_once(rows, minute):
    when = Case.instant(iso(minute))
    parsed = [parse_line(line, 0) for line in lines(rows)]
    arrived = [r for r in parsed if r.available_at <= when]
    together = conclude(collapse(arrived), SETTINGS)
    separate = Case.from_lines(lines(rows), SETTINGS).snapshot(when).conclusions
    assert [replace(c, known_since=None) for c in separate] == together


@settings(max_examples=100, deadline=None)
@given(log())
def test_known_since_is_the_start_of_the_current_unbroken_run(rows):
    c = Case.from_lines(lines(rows), SETTINGS)
    end = c.snapshot(iso(100))
    for x in end.conclusions:
        key = (x.rule, x.events)
        assert key in {(y.rule, y.events) for y in c.snapshot(x.known_since).conclusions}
        before = {(y.rule, y.events) for y in c.snapshot(x.known_since - 1).conclusions}
        assert key not in before


@settings(max_examples=100, deadline=None)
@given(log(), st.integers(0, 50), st.integers(0, 50))
def test_diff_applied_to_the_earlier_view_gives_the_later_one(rows, start, span):
    c = Case.from_lines(lines(rows), SETTINGS)
    a, b = iso(start), iso(start + span)
    diff = c.diff(a, b)
    keys = {(x.rule, x.events) for x in c.snapshot(a).conclusions}
    keys -= {(x.rule, x.events) for x in diff.withdrawn}
    keys |= {(x.rule, x.events) for x in diff.added}
    assert keys == {(x.rule, x.events) for x in c.snapshot(b).conclusions}
