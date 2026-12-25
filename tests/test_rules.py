import itertools
import random

from helpers import LOOKALIKE, at, case, logon, one, rec, rules, signin, submit


def mail(event_id, event, arrived, host=LOOKALIKE, recipient="mara@northpier.example", **kw):
    return rec(
        "email", event_id, "delivered", event, arrived,
        recipient=recipient, sender="billing@supplier.example", subject="Invoice",
        url_host=host, **kw,
    )  # fmt: skip


def forward(event_id, event, arrived, to="drop@mailbox.example", mailbox="mara@northpier.example"):
    return rec(
        "email", event_id, "inbox_rule_created", event, arrived, mailbox=mailbox, forward_to=to
    )


# --- lookalike hosts -------------------------------------------------------------------------


def test_lookalike_mail_is_reported_and_trusted_or_unrelated_hosts_are_not():
    c = case(
        mail("m-1", "08:52", "08:53"),
        mail("m-2", "08:52", "08:53", host="login.northpier.example"),
        mail("m-3", "08:52", "08:53", host="weather.example"),
        mail("m-4", "08:52", "08:53", host="hr.northpier.example"),
        mail("m-5", "08:52", "08:53", host="northpier.example.evil.example"),
    )
    got = {c.events[0] for c in c.snapshot(at("09:00")).conclusions}
    assert got == {"email/m-1", "email/m-5"}


# --- identity --------------------------------------------------------------------------------


def test_username_and_account_are_joined_only_once_the_link_has_arrived():
    c = case(
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:11", "09:12", country="NL"),
        submit("ep-2", "09:08", "09:09"),
        logon("ep-1", "08:31", "09:16"),
    )
    assert "takeover_likely" not in rules(c.snapshot(at("09:14")))
    assert "takeover_likely" in rules(c.snapshot(at("09:16")))


def test_a_shared_username_is_ambiguous_and_never_merges_two_people():
    c = case(
        logon("ep-1", "08:31", "08:31", username="NP\\kiosk"),
        logon("ep-2", "08:40", "08:41", username="NP\\kiosk", upn="theo@northpier.example"),
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:11", "09:12", country="NL"),
        submit("ep-3", "09:08", "09:09", username="NP\\kiosk"),
    )
    snap = c.snapshot(at("09:14"))
    assert "takeover_likely" not in rules(snap)
    assert one(snap, "credentials_submitted").person == "NP\\kiosk (ambiguous)"


def test_a_link_that_becomes_ambiguous_withdraws_the_conclusion_built_on_it():
    c = case(
        logon("ep-1", "08:31", "08:31"),
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:11", "09:12", country="NL"),
        submit("ep-2", "09:08", "09:09"),
        logon("ep-3", "08:32", "09:20", upn="theo@northpier.example"),
    )
    assert "takeover_likely" in rules(c.snapshot(at("09:14")))
    diff = c.diff(at("09:14"), at("09:20"))
    assert [x.rule for x in diff.withdrawn] == ["takeover_likely"]


# --- unfamiliar sign-in ----------------------------------------------------------------------


def test_no_history_means_no_claim():
    assert rules(case(signin("si-1", "09:11", "09:12", country="NL")).snapshot(at("09:14"))) == []


def test_late_history_withdraws_an_unfamiliar_signin():
    c = case(
        signin("si-0", "2026-03-08T09:00:00-05:00", "08:36"),
        signin("si-1", "09:05", "09:06", country="PT"),
        signin("si-h", "2026-03-09T22:10:00-05:00", "09:17", country="PT"),
    )
    assert rules(c.snapshot(at("09:14"))) == ["unfamiliar_signin"]
    diff = c.diff(at("09:14"), at("09:17"))
    assert [x.rule for x in diff.withdrawn] == ["unfamiliar_signin"] and diff.added == []


def test_late_history_can_also_cast_doubt_on_an_older_signin():
    c = case(
        signin("si-0", "08:35", "08:36", country="US"),
        signin("si-h", "2026-03-09T22:10:00-05:00", "09:17", country="PT"),
    )
    assert rules(c.snapshot(at("09:16"))) == []
    assert one(c.snapshot(at("09:17")), "unfamiliar_signin").events == ("signin/si-0",)


def test_failed_signin_is_not_unfamiliar_access():
    c = case(
        signin("si-0", "08:35", "08:36"), signin("si-1", "09:05", "09:06", "PT", result="failure")
    )
    assert rules(c.snapshot(at("09:14"))) == []


# --- windows and forwarding ------------------------------------------------------------------


def test_takeover_window_includes_60_minutes_and_excludes_more_or_reversed_order():
    def run(submit_at, signin_at):
        c = case(
            logon("ep-1", "08:00", "08:00"),
            signin("si-0", "08:01", "08:01"),
            submit("ep-2", submit_at, "09:40"),
            signin("si-1", signin_at, "09:40", country="NL"),
        )
        return "takeover_likely" in rules(c.snapshot(at("09:40")))

    assert run("08:10:00", "09:10:00")
    assert not run("08:10:00", "09:10:01")
    assert run("09:00", "09:00")
    assert not run("09:01", "09:00")


def test_external_forwarding_after_unfamiliar_signin_only():
    base = [signin("si-0", "08:35", "08:36"), signin("si-1", "09:11", "09:12", country="NL")]
    late = case(*base, forward("m-1", "09:13", "09:21"))
    assert "external_forwarding" not in rules(late.snapshot(at("09:20")))
    assert "external_forwarding" in rules(late.snapshot(at("09:21")))
    inside = case(*base, forward("m-1", "09:13", "09:21", to="team@northpier.example"))
    assert "external_forwarding" not in rules(inside.snapshot(at("09:30")))
    unrelated = case(*base, forward("m-1", "09:10", "09:21"))
    assert "external_forwarding" not in rules(unrelated.snapshot(at("09:30")))


# --- contradictions --------------------------------------------------------------------------


def test_contradicting_versions_make_the_conclusion_contested_and_cite_both():
    c = case(
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:02", "09:03", country="BR", result="failure", delivery="v1"),
        signin("si-1", "09:02", "09:15", country="BR", result="success", delivery="v2"),
    )
    assert rules(c.snapshot(at("09:14"))) == []
    snap = c.snapshot(at("09:15"))
    got = one(snap, "unfamiliar_signin")
    assert got.status == "contested" and {"v1", "v2"} <= set(got.support)
    (event,) = [e for e in snap.events if e.event_id == "si-1"]
    assert event.conflicting_fields == ("data.result",)


def test_a_signin_redelivered_with_another_account_is_contested():
    """It was unfamiliar for whichever of the two it was, but nobody knows who that is."""
    theo = "theo@northpier.example"
    c = case(
        signin("si-0", "08:35", "08:36", delivery="h1"),
        signin("si-t", "08:40", "08:41", account=theo, delivery="h2"),
        signin("si-1", "09:02", "09:03", country="BR", delivery="v1"),
        signin("si-1", "09:02", "09:15", country="BR", account=theo, delivery="v2"),
    )
    assert one(c.snapshot(at("09:14")), "unfamiliar_signin").status == "supported"
    got = one(c.snapshot(at("09:15")), "unfamiliar_signin")
    assert got.status == "contested" and {"v1", "v2", "h1", "h2"} <= set(got.support)


def test_conflict_that_does_not_touch_the_rule_leaves_it_supported():
    c = case(
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:02", "09:03", country="BR", note="a"),
        signin("si-1", "09:02", "09:04", country="BR", note="b"),
    )
    assert one(c.snapshot(at("09:14")), "unfamiliar_signin").status == "supported"


def _oracle_unfamiliar(target_versions, history):
    """Enumerate every choice of one version per event and apply the plain definition."""
    seen = set()
    for world in itertools.product(target_versions, *history):
        (t_time, t_country, t_result), prior = world[0], world[1:]
        earlier = [c for (when, c, r) in prior if r == "success" and when < t_time]
        seen.add(t_result == "success" and bool(earlier) and t_country not in earlier)
    return None if seen == {False} else "supported" if seen == {True} else "contested"


def test_contested_status_matches_brute_force_over_every_combination_of_versions():
    rng = random.Random(914)
    outcomes = set()
    for _ in range(1500):

        def version():
            return (f"09:{rng.randint(0, 9):02d}", rng.choice(["US", "NL"]),
                    rng.choice(["success", "success", "failure"]))  # fmt: skip

        events = [[version() for _ in range(rng.choice([1, 1, 2, 3]))]
                  for _ in range(rng.randint(1, 4))]  # fmt: skip
        records = [
            signin(f"si-{i}", when, "09:20", country=country, result=result)
            for i, versions in enumerate(events)
            for when, country, result in versions
        ]
        snap = case(*records).snapshot(at("09:20"))
        got = {c.events[0]: c.status for c in snap.conclusions if c.rule == "unfamiliar_signin"}
        for i, versions in enumerate(events):
            expected = _oracle_unfamiliar(versions, events[:i] + events[i + 1 :])
            assert got.get(f"signin/si-{i}") == expected, events
            outcomes.add(expected)
    assert outcomes == {None, "supported", "contested"}


# --- contradictions about who somebody is ----------------------------------------------------


def _one_logon_two_accounts(second_upn_arrives):
    return case(
        logon("ep-1", "08:31", "08:31"),
        logon("ep-1", "08:31", second_upn_arrives, upn="mara.admin@northpier.example"),
        signin("si-0", "08:35", "08:36"),
        signin("si-1", "09:11", "09:12", country="NL"),
        submit("ep-2", "09:08", "09:09"),
    )


def test_a_logon_redelivered_with_another_account_contests_what_depends_on_it():
    c = _one_logon_two_accounts("09:25")
    assert one(c.snapshot(at("09:14")), "takeover_likely").status == "supported"
    snap = c.snapshot(at("09:25"))
    for rule in ("takeover_likely", "credentials_submitted"):
        got = one(snap, rule)
        assert (got.person, got.status) == ("mara@northpier.example", "contested")
        assert set(next(e for e in snap.events if e.key == "endpoint/ep-1").delivery_ids) < set(
            got.support
        )
    assert one(snap, "unfamiliar_signin").status == "supported"
    assert c.diff(at("09:24"), at("09:25")).withdrawn == []


def _who(name, world):
    """The plain definition of an identity in one world, where every event has one version."""
    accounts = set()
    for version in world:
        if version["kind"] == "logon" and version["data"]["username"] == name:
            accounts.add(version["data"]["upn"])
        if version["kind"] == "delivered" and version["data"]["recipient"] == name:
            accounts.add(version["data"].get("mailbox"))
    accounts.discard(None)
    if len(accounts) > 1:
        return f"{name} (ambiguous)"
    return next(iter(accounts), name)


def _oracle_identity(events):
    """Every claim, with its status and who it can be about, from every combination of versions."""
    seen = {}
    worlds = list(itertools.product(*events.values()))
    for number, world in enumerate(worlds):
        for key, v in zip(events, world, strict=True):
            data = v["data"]
            if LOOKALIKE not in (data.get("host"), data.get("url_host")):
                continue
            submitted = v["kind"] == "web_form_submit"
            who = _who(data["username" if submitted else "recipient"], world)
            rule = "credentials_submitted" if submitted else "lookalike_mail"
            seen.setdefault((rule, (key,)), {})[number] = who
            abroad = {
                other: t["event_time"]
                for other, t in zip(events, world, strict=True)
                if submitted and t["data"].get("country") == "NL" and t["data"]["account"] == who
            }
            for other, when in abroad.items():
                # Only a first sign-in from there is unfamiliar. All times are within one hour.
                if v["event_time"] <= when == min(abroad.values()):
                    seen.setdefault(("takeover_likely", (key, other)), {})[number] = who
    return {
        claim: ("supported" if len(people) == len(worlds) and len(set(people.values())) == 1
                else "contested", set(people.values()))
        for claim, people in seen.items()
    }  # fmt: skip


def test_identity_conflicts_match_brute_force_over_every_combination_of_versions():
    rng = random.Random(4001)
    names, accounts = ["ann", "bob"], ["ann", "mara@northpier.example", "theo@northpier.example"]
    outcomes = set()
    for _ in range(1500):

        def clock():
            return f"09:{rng.randint(0, 9):02d}"

        def linking(event_id):
            return logon(event_id, clock(), "09:20", rng.choice(names), rng.choice(accounts))

        def submitting(event_id):
            host = rng.choice([LOOKALIKE, LOOKALIKE, "weather.example"])
            return submit(event_id, clock(), "09:20", rng.choice(names), host)

        def mailing(event_id):
            box = {"mailbox": rng.choice(accounts)} if rng.random() < 0.6 else {}
            host = rng.choice([LOOKALIKE, LOOKALIKE, "weather.example"])
            return mail(event_id, clock(), "09:20", host, rng.choice(names), **box)

        def abroad(event_id):
            return signin(event_id, clock(), "09:20", "NL", rng.choice(accounts[1:]))

        records = [signin(f"si-{a}", "08:35", "08:36", account=a) for a in accounts[1:]]
        for i in range(rng.randint(1, 5)):
            makers = rng.choice(
                [[linking], [linking], [submitting], [linking, submitting], [mailing], [abroad]]
            )
            for _ in range(rng.choice([1, 1, 2, 3])):
                records.append(rng.choice(makers)(f"x-{i}"))
        events = {}
        for r in records:
            events.setdefault(f"{r['source']}/{r['event_id']}", []).append(r)
        snap = case(*records).snapshot(at("09:20"))
        got = {(c.rule, c.events): c for c in snap.conclusions if c.rule != "unfamiliar_signin"}
        expected = _oracle_identity(events)
        assert got.keys() == expected.keys(), records
        for claim, (status, people) in expected.items():
            assert got[claim].status == status and got[claim].person in people, records
            outcomes.add((claim[0], status))
    assert len(outcomes) == 6
