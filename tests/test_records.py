import json

import pytest
from helpers import at, case, logon, signin, submit

from as_of_incident.records import collapse, parse_instant, parse_line


def test_same_instant_in_three_zones_parses_equal():
    a = parse_instant("2026-03-10T09:08:00-05:00")
    assert a == parse_instant("2026-03-10T14:08:00Z") == parse_instant("2026-03-10T19:38:00+05:30")


def test_dst_change_uses_the_stated_offset_not_a_guess():
    before = parse_instant("2026-03-08T01:59:59-06:00")
    after = parse_instant("2026-03-08T03:00:00-05:00")
    assert after - before == 1000


@pytest.mark.parametrize("bad", ["2026-03-10T09:08:00", "yesterday", "", None, 12, "2026-03-10"])
def test_times_without_an_offset_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_instant(bad)


def test_redelivery_in_another_zone_is_one_event_with_first_arrival():
    c = case(
        signin("si-1", "2026-03-10T14:11:00Z", "09:13", country="NL"),
        signin("si-1", "09:11", "09:12", country="NL"),
    )
    (event,) = c.snapshot(at("09:14")).events
    assert len(event.versions) == 1
    assert len(event.delivery_ids) == 2
    assert event.first_available == c.instant(at("09:12"))


def test_a_later_duplicate_does_not_advertise_itself_early():
    c = case(signin("si-1", "09:11", "09:12"), signin("si-1", "09:11", "09:30", delivery="second"))
    (event,) = c.snapshot(at("09:14")).events
    assert "second" not in event.delivery_ids


def test_collapse_puts_the_first_arrival_first_whatever_order_it_is_given():
    late, early = (
        parse_line(json.dumps(signin("si-1", "09:00", when)), 0) for when in ("09:09", "09:01")
    )
    (event,) = collapse([late, early])
    assert event.delivery_ids == (early.delivery_id, late.delivery_id)


def test_same_event_id_from_two_sources_is_two_events():
    c = case(logon("x-1", "09:00", "09:00"), signin("x-1", "09:00", "09:00"))
    assert len(c.snapshot(at("09:14")).events) == 2


def test_exact_duplicate_delivery_id_with_other_content_is_quarantined():
    c = case(
        signin("si-1", "09:00", "09:01", delivery="d"),
        signin("si-2", "09:00", "09:02", delivery="d"),
    )
    snap = c.snapshot(at("09:14"))
    assert [e.event_id for e in snap.events] == ["si-1"]
    assert "delivery_id" in snap.quarantined[0].reason


def test_malformed_row_with_known_arrival_is_quarantined_only_after_it_arrives():
    bad = logon("ep-9", "09:00", "09:10") | {"event_time": "2026-03-10T09:00:00"}
    c = case(bad)
    assert c.snapshot(at("09:09")).quarantined == []
    (q,) = c.snapshot(at("09:10")).quarantined
    assert "offset" in q.reason and c.snapshot(at("09:10")).events == []


@pytest.mark.parametrize(
    "row",
    ["{not json", "[]", '{"delivery_id": "d"}', "null"],
)
def test_rows_with_no_usable_arrival_never_enter_an_as_of_view(row):
    c = case(row, logon("ep-1", "09:00", "09:00"))
    assert c.snapshot(at("09:45")).quarantined == []
    assert len(c.unplaceable) == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r | {"source": "firewall"},
        lambda r: r | {"kind": "teleport"},
        lambda r: r | {"data": {"username": "NP\\mvale"}},
        lambda r: r | {"data": {"username": "NP\\mvale", "host": 7}},
        lambda r: {k: v for k, v in r.items() if k != "event_id"},
    ],
)
def test_schema_problems_are_quarantined_not_guessed(mutate):
    c = case(mutate(submit("ep-1", "09:00", "09:05")))
    snap = c.snapshot(at("09:14"))
    assert snap.events == [] and len(snap.quarantined) == 1


def test_event_stamped_after_its_own_arrival_is_visible_and_flagged():
    c = case(logon("ep-1", "09:31", "09:15"))
    (event,) = c.snapshot(at("09:15")).events
    assert event.clock_suspect


def test_unknown_extra_fields_are_kept_and_make_a_distinct_version():
    c = case(signin("s", "09:00", "09:01"), signin("s", "09:00", "09:02", note="x"))
    (event,) = c.snapshot(at("09:14")).events
    assert len(event.versions) == 2 and event.conflicting_fields == ("data.note",)


def test_bad_rows_look_the_same_whether_or_not_later_rows_exist():
    bad = logon("ep-9", "09:00", "09:10", delivery="bad") | {"event_time": "09:00"}
    later = [signin("si-1", "09:00", "09:30", delivery="bad"), "{broken"]
    views = [case(*rows).snapshot(at("09:14")).to_json() for rows in ([bad], [*later, bad])]
    assert views[0] == views[1]


def test_identical_row_replayed_verbatim_is_ignored():
    row = signin("si-1", "09:00", "09:01")
    snap = case(row, row).snapshot(at("09:14"))
    assert len(snap.events[0].delivery_ids) == 1 and snap.quarantined == []


def test_empty_case_has_an_empty_view():
    snap = case().snapshot(at("09:14"))
    assert (snap.events, snap.conclusions, snap.quarantined) == ([], [], [])
