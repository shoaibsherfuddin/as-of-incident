"""The question this tool exists to answer: what could the analyst have known at 09:14?"""

import json

from helpers import at, case, logon, one, rules, signin, submit


def takeover_case():
    return case(
        logon("ep-1", "08:31", "08:31"),
        signin("si-0", "08:35", "08:36", country="US"),
        signin("si-1", "09:11", "09:12", country="NL"),
        submit("ep-2", "09:08", "09:19", delivery="late-one"),
    )


def test_event_at_0908_arriving_0919_is_absent_at_0914():
    snap = takeover_case().snapshot(at("09:14"))
    assert "ep-2" not in {e.event_id for e in snap.events}
    assert rules(snap) == ["unfamiliar_signin"]
    assert "late-one" not in json.dumps(snap.to_json())


def test_absent_one_second_before_arrival_and_present_on_arrival():
    c = takeover_case()
    assert "ep-2" not in {e.event_id for e in c.snapshot(at("09:18:59")).events}
    assert "ep-2" in {e.event_id for e in c.snapshot(at("09:19:00")).events}


def test_change_at_0919_is_exactly_one_event_and_the_conclusions_it_supports():
    diff = takeover_case().diff(at("09:18:59"), at("09:19"))
    assert [e.event_id for e in diff.events_added] == ["ep-2"]
    assert sorted(c.rule for c in diff.added) == ["credentials_submitted", "takeover_likely"]
    assert diff.withdrawn == [] and diff.changed == []


def test_takeover_cites_the_rows_it_rests_on():
    c = takeover_case()
    takeover = one(c.snapshot(at("09:19")), "takeover_likely")
    events = {e.event_id: e for e in c.snapshot(at("09:19")).events}
    cited = {eid for eid, e in events.items() if set(e.delivery_ids) & set(takeover.support)}
    assert cited == {"ep-1", "si-0", "si-1", "ep-2"}
    assert takeover.known_since == c.instant(at("09:19"))


def test_hindsight_at_0914_contains_what_as_of_must_not():
    c = takeover_case()
    assert "takeover_likely" in rules(c.hindsight(at("09:14")))
    assert "takeover_likely" not in rules(c.snapshot(at("09:14")))
