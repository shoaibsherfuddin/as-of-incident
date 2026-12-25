"""Write fictional telemetry. Every person, host and event here is invented."""

from __future__ import annotations

import json
import random
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from .settings import CaseSettings

Row = dict[str, Any]

LOCAL = timezone(timedelta(hours=-5))
INDIA = timezone(timedelta(hours=5, minutes=30))
DAY = datetime(2026, 3, 10, tzinfo=LOCAL)
ORG = "northpier.example"
LOOKALIKE = "n0rthpier-payroll.example"

SETTINGS = CaseSettings(
    title="Northpier payroll lure",
    timezone="America/Chicago",
    window_start="2026-03-10T08:30:00-05:00",
    window_end="2026-03-10T09:45:00-05:00",
    org_label="northpier",
    trusted_hosts=("payroll-portal.example",),
    internal_domains=(ORG,),
)


def to_jsonl(rows: Iterable[Row]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _upn(person: str) -> str:
    return f"{person}@{ORG}"


def _user(person: str) -> str:
    first, last = person.split(".")
    return f"NP\\{first[0]}{last}"


def _row(source: str, event_id: str, kind: str, event: datetime, arrived: datetime,
         zone: timezone = LOCAL, **data: str) -> Row:  # fmt: skip
    return {
        "source": source,
        "event_id": event_id,
        "kind": kind,
        "event_time": event.astimezone(zone).isoformat(),
        "available_at": arrived.astimezone(UTC).isoformat(),
        "data": data,
    }


def _signin(event_id: str, person: str, country: str, event: datetime, arrived: datetime,
            result: str = "success", zone: timezone = UTC) -> Row:  # fmt: skip
    return _row("signin", event_id, "signin", event, arrived, zone,
                account=_upn(person), country=country, result=result)  # fmt: skip


def _logon(event_id: str, person: str, device: str, event: datetime, arrived: datetime) -> Row:
    return _row("endpoint", event_id, "logon", event, arrived,
                username=_user(person), upn=_upn(person), device=device)  # fmt: skip


def _mail(event_id: str, person: str, sender: str, subject: str, host: str, event: datetime,
          arrived: datetime) -> Row:  # fmt: skip
    return _row("email", event_id, "delivered", event, arrived, UTC, recipient=_upn(person),
                sender=sender, subject=subject, url_host=host)  # fmt: skip


def demo_rows(seed: int = 914) -> list[Row]:
    """The scripted incident plus seeded routine activity, shuffled and numbered."""
    rng = random.Random(seed)

    def t(clock: str, day: int = 0) -> datetime:
        h, m, *s = (int(x) for x in clock.split(":"))
        return DAY + timedelta(days=day, hours=h, minutes=m, seconds=s[0] if s else 0)

    mara, theo, jonah = "mara.vale", "theo.lind", "jonah.reyes"
    rows = [
        # Yesterday's sign-ins give each person a history.
        _signin("si-2101", mara, "US", t("08:42", -1), t("08:43", -1)),
        _signin("si-2102", jonah, "US", t("08:50", -1), t("08:51", -1)),
        _signin("si-2090", theo, "US", t("17:20", -4), t("17:21", -4)),
        # Mara: lure, form submission, foreign sign-in, forwarding rule.
        _logon("ep-4001", mara, "NP-LT-204", t("08:31"), t("08:31:20")),
        _mail("em-7001", mara, "payroll@n0rthpier-payroll.example",
              "Action needed: confirm your direct deposit", LOOKALIKE, t("08:52"), t("08:53")),
        _row("endpoint", "ep-4017", "web_form_submit", t("09:08"), t("09:19"),
             username=_user(mara), host=LOOKALIKE, device="NP-LT-204"),
        _signin("si-3107", mara, "NL", t("09:11"), t("09:12")),
        _row("email", "em-7031", "inbox_rule_created", t("09:13"), t("09:21"), UTC,
             mailbox=_upn(mara), forward_to="mv-archive@outside-mail.example"),
        # The same sign-in delivered again, written in another zone.
        _signin("si-3107", mara, "NL", t("09:11"), t("09:13:30"), zone=INDIA),
        # Theo: looks foreign until a delayed batch shows Portugal is routine.
        _signin("si-3099", theo, "PT", t("09:05"), t("09:06")),
        _signin("si-2140", theo, "PT", t("22:10", -1), t("09:17")),
        # Jonah: two deliveries disagree on whether the sign-in worked.
        _signin("si-3095", jonah, "BR", t("09:02"), t("09:03"), result="failure"),
        _signin("si-3095", jonah, "BR", t("09:02"), t("09:15"), result="success"),
        # A laptop with a fast clock reports an event from its own future.
        _logon("ep-4022", "sam.oduya", "NP-LT-077", t("09:31"), t("09:15:30")),
        # A row whose event time has no offset, so it cannot be placed on a timeline.
        _logon("ep-4019", "priya.sand", "NP-LT-118", t("09:09"), t("09:10"))
        | {"event_time": "2026-03-10T09:09:00"},
        # Text from outside must be displayed, never interpreted.
        _mail("em-7012", jonah, "news@weather.example", "<img src=x onerror=alert(1)> Storm watch",
              "weather.example", t("08:58"), t("08:58:40")),
    ]  # fmt: skip
    rows += _routine(rng, ["ines.okoro", "priya.sand", "sam.oduya", "lena.fisk"])
    rng.shuffle(rows)
    return [{"delivery_id": f"d-{i:04d}", **r} for i, r in enumerate(rows, start=1)]


def _routine(rng: random.Random, people: list[str]) -> list[Row]:
    rows = []
    subjects = ["Standup notes", "Lunch order", "Q1 travel form", "Printer on 3 is back"]
    hosts = [f"wiki.{ORG}", "payroll-portal.example", "calendar.example", f"files.{ORG}"]
    for n, person in enumerate(people):
        rows.append(_signin(f"si-22{n:02d}", person, "US", DAY - timedelta(hours=15 + n),
                            DAY - timedelta(hours=15 + n, minutes=-1)))  # fmt: skip
        for k in range(6):
            event = DAY + timedelta(hours=8, minutes=30, seconds=rng.randrange(0, 65 * 60))
            arrived = event + timedelta(seconds=rng.randrange(10, 90))
            tag = f"{n}{k}"
            rows.append(
                [
                    _signin(f"si-32{tag}", person, "US", event, arrived),
                    _logon(f"ep-41{tag}", person, f"NP-LT-3{n:02d}", event, arrived),
                    _mail(f"em-71{tag}", person, f"team@{ORG}", rng.choice(subjects),
                          rng.choice(hosts), event, arrived),
                ][k % 3]
            )  # fmt: skip
    return rows


def random_case(seed: int, median_lag_minutes: float) -> list[Row]:
    """A randomized incident for the experiment: one takeover, one traveller, background noise.

    Lags are log-normal around the requested median, so most rows arrive near it and a few arrive
    much later. A median of zero delivers every row the instant it happens.
    """
    rng = random.Random(f"{seed}/{median_lag_minutes}")

    def arrive(event: datetime) -> datetime:
        if median_lag_minutes == 0:
            return event
        lag = median_lag_minutes * rng.lognormvariate(0, 0.8)
        return event + timedelta(seconds=round(lag * 60))

    victim, traveller, *others = rng.sample(
        ["mara.vale", "theo.lind", "jonah.reyes", "ines.okoro", "priya.sand", "sam.oduya"], 6
    )
    start = DAY + timedelta(hours=8, minutes=35 + rng.randrange(20))

    def after(low: int, high: int) -> datetime:
        nonlocal start
        start += timedelta(seconds=rng.randrange(low * 60, high * 60))
        return start

    rows = []
    for n, person in enumerate([victim, traveller, *others]):
        long_ago = DAY - timedelta(days=2, hours=n)
        rows.append(_signin(f"h-{n}", person, "US", long_ago, long_ago + timedelta(minutes=1)))
        login = DAY + timedelta(hours=8, minutes=30, seconds=rng.randrange(300))
        rows.append(_logon(f"l-{n}", person, f"NP-LT-{n}", login, login + timedelta(seconds=20)))

    mail = after(0, 5)
    rows.append(_mail("m-lure", victim, "pay@n0rthpier.example", "Payroll", LOOKALIKE, mail,
                      arrive(mail)))  # fmt: skip
    submit = after(2, 15)
    rows.append(_row("endpoint", "e-form", "web_form_submit", submit, arrive(submit),
                     username=_user(victim), host=LOOKALIKE))  # fmt: skip
    foreign = after(1, 10)
    rows.append(_signin("s-foreign", victim, "NL", foreign, arrive(foreign)))
    rule = after(1, 8)
    rows.append(_row("email", "m-rule", "inbox_rule_created", rule, arrive(rule),
                     mailbox=_upn(victim), forward_to="x@outside.example"))  # fmt: skip

    trip = DAY + timedelta(hours=8, minutes=40 + rng.randrange(30))
    rows.append(_signin("s-trip", traveller, "PT", trip, arrive(trip)))
    # Last night's record is part of the same delayed feed, so it lands this morning.
    explained = DAY - timedelta(hours=2)
    rows.append(_signin("s-before", traveller, "PT", explained, arrive(trip)))
    rows += _routine(rng, others)
    rng.shuffle(rows)
    return [{"delivery_id": f"r-{i:04d}", **r} for i, r in enumerate(rows, start=1)]
