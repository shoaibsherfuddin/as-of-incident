"""The bundled story, checked end to end against what each clock time should show."""

import json
from importlib.resources import files

import pytest
from helpers import at, rules

from as_of_incident.cases import bundled_case
from as_of_incident.generate import demo_rows, to_jsonl
from as_of_incident.replay import Case

MARA, THEO, JONAH = (f"{n}@northpier.example" for n in ("mara.vale", "theo.lind", "jonah.reyes"))


@pytest.fixture(scope="module")
def demo():
    return bundled_case()


def summary(conclusions):
    return sorted((c.rule, c.person, c.status) for c in conclusions)


def test_bundled_file_is_what_the_generator_writes():
    stored = files("as_of_incident").joinpath("example/records.jsonl").read_text(encoding="utf-8")
    assert stored == to_jsonl(demo_rows())


def test_at_0914(demo):
    assert summary(demo.snapshot(at("09:14")).conclusions) == [
        ("lookalike_mail", MARA, "supported"),
        ("unfamiliar_signin", MARA, "supported"),
        ("unfamiliar_signin", THEO, "supported"),
    ]


def test_every_conclusion_change_in_order(demo):
    changes = demo.changes(at("09:14"), at("09:45"))
    got = [
        (demo_clock(d.end), summary(d.added), summary(d.withdrawn), len(d.changed)) for d in changes
    ]
    assert got == [
        ("09:15:00", [("unfamiliar_signin", JONAH, "contested")], [], 0),
        ("09:17:00", [], [("unfamiliar_signin", THEO, "supported")], 0),
        (
            "09:19:00",
            [("credentials_submitted", MARA, "supported"), ("takeover_likely", MARA, "supported")],
            [],
            0,
        ),
        ("09:21:00", [("external_forwarding", MARA, "supported")], [], 0),
    ]


def demo_clock(instant):
    from as_of_incident.cases import clock

    return clock(instant, "America/Chicago")


def test_the_0919_arrival_is_a_single_row_about_0908(demo):
    diff = demo.diff(at("09:18:59"), at("09:19"))
    (event,) = diff.events_added
    assert demo_clock(event.event_time) == "09:08:00"


def test_hindsight_at_0914_shows_the_takeover_early(demo):
    found = rules(demo.hindsight(at("09:14")))
    assert "takeover_likely" in found and "external_forwarding" in found


def test_story_contains_each_kind_of_mess(demo):
    snap = demo.snapshot(at("09:45"))
    assert any(e.clock_suspect for e in snap.events)
    assert any(e.conflicting_fields for e in snap.events)
    assert any(len(e.delivery_ids) > len(e.versions) for e in snap.events)
    assert len(snap.quarantined) == 1


def test_no_future_delivery_id_appears_anywhere_in_the_0914_view(demo):
    text = json.dumps(demo.snapshot(at("09:14")).to_json())
    now = demo.instant(at("09:14"))
    late = [r["delivery_id"] for r in demo_rows() if demo.instant(r["available_at"]) > now]
    assert len(late) > 5 and not [d for d in late if f'"{d}"' in text]


def test_all_hosts_and_addresses_use_reserved_example_names():
    for row in demo_rows():
        for value in row["data"].values():
            if "@" in value or "." in value.split(" ")[0]:
                assert value.endswith(".example") or value.startswith("<img"), value


def test_a_second_account_for_the_same_logon_contests_the_takeover(demo):
    rows = demo_rows()
    first = next(r for r in rows if r["event_id"] == "ep-4001")
    again = first | {"delivery_id": "again", "available_at": "2026-03-10T14:25:00+00:00"}
    again["data"] = first["data"] | {"upn": "m.vale.admin@northpier.example"}
    snap = Case.from_lines(to_jsonl([*rows, again]).splitlines(), demo.settings).snapshot(
        at("09:30")
    )
    assert ("takeover_likely", MARA, "contested") in summary(snap.conclusions)
    assert ("credentials_submitted", MARA, "contested") in summary(snap.conclusions)
