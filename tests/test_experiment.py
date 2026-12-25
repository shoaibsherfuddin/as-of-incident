from as_of_incident.experiment import compare, summarize, to_markdown


def test_with_no_delay_both_replays_agree_with_the_reference():
    """Negative control: event time and arrival time are equal, so the baseline must be perfect."""
    for seed in range(3):
        result = compare(seed, 0)
        assert result.wrong_event_time == 0 and result.wrong_as_of == 0


def test_with_delay_only_the_event_time_replay_is_wrong():
    results = [compare(seed, 5) for seed in range(4)]
    assert all(r.wrong_event_time > 0 for r in results)
    assert all(r.wrong_as_of == 0 for r in results)


def test_same_seed_gives_the_same_result():
    assert compare(7, 5) == compare(7, 5)


def test_takeover_lead_is_never_negative_and_summary_counts_cases():
    results = [compare(seed, 5) for seed in range(4)]
    assert all(r.takeover_lead is None or r.takeover_lead >= 0 for r in results)
    (row,) = summarize(results)
    assert row.cases == 4 and row.lag == 5
    assert "| 5 min |" in to_markdown([row])
