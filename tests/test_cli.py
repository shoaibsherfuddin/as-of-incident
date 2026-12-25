import json

import pytest

from as_of_incident.cases import bundled_case, parse_when
from as_of_incident.cli import main


def run(capsys, *args):
    code = main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_at_prints_only_what_was_known(capsys):
    code, out, _ = run(capsys, "at", "09:14")
    assert code == 0 and "absent from their earlier" in out and "lookalike host, then" not in out


def test_diff_shows_the_late_event_with_both_clocks(capsys):
    code, out, _ = run(capsys, "diff", "09:18:59", "09:19")
    assert code == 0
    assert "happened 09:08:00" in out and "arrived 09:19:00" in out and "+ " in out


def test_changes_lists_a_withdrawal(capsys):
    code, out, _ = run(capsys, "changes")
    assert code == 0 and "09:17:00" in out and "- withdrawn" in out


def test_json_output_is_machine_readable(capsys):
    code, out, _ = run(capsys, "at", "09:14", "--json")
    assert code == 0 and json.loads(out)["mode"] == "as_of"


def test_handoff_writes_a_file(capsys, tmp_path):
    target = tmp_path / "handoff.md"
    code, _, _ = run(capsys, "handoff", "09:14", "-o", str(target))
    assert code == 0 and target.read_text(encoding="utf-8").startswith("# ")


def test_generate_then_read_back(capsys, tmp_path):
    assert run(capsys, "generate", str(tmp_path / "c"))[0] == 0
    code, out, _ = run(capsys, "at", "09:19", "--case", str(tmp_path / "c"))
    assert code == 0 and "lookalike host, then" in out


@pytest.mark.parametrize(
    "args",
    [
        ("at", "9 o'clock"),
        ("at", "25:00"),
        ("diff", "09:19", "09:14"),
        ("at", "09:14", "--case", "/nonexistent"),
    ],
)
def test_bad_input_exits_2_with_one_line_and_no_traceback(capsys, args):
    code, out, err = run(capsys, *args)
    assert code == 2 and out == "" and err.startswith("error: ") and err.count("\n") == 1


def test_bare_clock_times_use_the_case_zone_and_day():
    s = bundled_case().settings
    assert parse_when("09:14", s) == parse_when("2026-03-10T14:14:00Z", s)


@pytest.mark.parametrize("clock,day", [("01:30", "2026-11-01"), ("02:30", "2026-03-08")])
def test_clock_times_that_occur_twice_or_never_are_refused(clock, day):
    from dataclasses import replace

    s = replace(bundled_case().settings, window_start=f"{day}T06:30:00Z")
    with pytest.raises(ValueError, match="offset"):
        parse_when(clock, s)
