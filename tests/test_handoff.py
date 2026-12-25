import json
import re

import pytest
from helpers import at, case, rec

from as_of_incident.cases import bundled_case
from as_of_incident.generate import demo_rows
from as_of_incident.handoff import to_json, to_markdown


def test_handoff_at_0914_names_nothing_that_arrived_later():
    demo = bundled_case()
    now = demo.instant(at("09:14"))
    late = [r["delivery_id"] for r in demo_rows() if demo.instant(r["available_at"]) > now]
    for text in (to_markdown(demo, at("09:14")), json.dumps(to_json(demo, at("09:14")))):
        assert "takeover" not in text and "forwarding" not in text
        assert not [d for d in late if d in text]


def test_every_cited_row_is_listed_in_the_evidence_table():
    demo = bundled_case()
    text = to_markdown(demo, at("09:21"))
    evidence = text.split("## Evidence")[1]
    for c in demo.snapshot(at("09:21")).conclusions:
        for row in c.support:
            assert row in evidence


def test_contested_and_withdrawn_conclusions_are_reported_as_such():
    text = to_markdown(bundled_case(), at("09:21"))
    assert "**Contested**" in text
    assert "Withdrawn" in text and "theo.lind" in text.split("## Withdrawn")[1]


def test_digest_depends_only_on_rows_that_had_arrived():
    demo = bundled_case()
    now = demo.instant(at("09:14"))
    arrived = [r for r in demo_rows() if demo.instant(r["available_at"]) <= now]
    from as_of_incident.generate import to_jsonl
    from as_of_incident.replay import Case

    trimmed = Case.from_lines(to_jsonl(arrived).splitlines(), demo.settings)
    digest = to_json(demo, at("09:14"))["evidence_sha256"]
    assert digest == to_json(trimmed, at("09:14"))["evidence_sha256"]
    assert digest != to_json(demo, at("09:19"))["evidence_sha256"]


@pytest.mark.parametrize(
    "subject", ["<script>x</script>", "a | b", "[x](http://e.example)", "a\nb"]
)
def test_hostile_text_cannot_change_the_markdown_structure(subject):
    c = case(
        rec("email", "m", "delivered", "09:00", "09:01", recipient="mara@northpier.example",
            sender="a@b.example", subject=subject, url_host="n0rthpier.example")
    )  # fmt: skip
    row = next(
        x for x in to_markdown(c, at("09:14")).splitlines() if x.startswith("| ") and "m |" in x
    )
    assert "<script" not in row and "http://" not in row
    assert not re.search(r"(?<!\\)\]\(", row)
    assert row.replace("\\|", "").count("|") == 7
