"""Time the first and second view of growing cases. Run it with nothing else busy.

"separate" gives each account about 20 rows of its own. "linked" is the worst case: every row
shares one username, so nothing can be evaluated separately.
"""

import random
import time
from datetime import timedelta

from as_of_incident.generate import DAY, SETTINGS, demo_rows, to_jsonl
from as_of_incident.replay import Case

AT = "2026-03-10T09:30:00-05:00"
SIZES = (
    ("separate", 500),
    ("separate", 2000),
    ("separate", 8000),
    ("linked", 500),
    ("linked", 1000),
)


def rows(shape: str, count: int) -> list[dict]:
    rng = random.Random(count)
    out = demo_rows()
    while len(out) < count:
        i = len(out)
        person = rng.randrange(max(1, count // 20))
        upn = f"user{person}@northpier.example"
        username = "NP\\shared" if shape == "linked" else f"NP\\user{person}"
        event = DAY + timedelta(hours=8, minutes=30, seconds=rng.randrange(3000))
        logon = i % 2 == 0
        out.append(
            {
                "delivery_id": f"b-{i:06d}",
                "source": "endpoint" if logon else "signin",
                "event_id": f"b-{i}",
                "kind": "logon" if logon else "signin",
                "event_time": event.isoformat(),
                "available_at": (event + timedelta(seconds=rng.randrange(5, 900))).isoformat(),
                "data": {"username": username, "upn": upn}
                if logon
                else {"account": upn, "country": "US", "result": "success"},
            }
        )
    return out


print("| Accounts | Rows | Load | First view | Same view again |\n| --- | --- | --- | --- | --- |")
for shape, count in SIZES:
    lines = to_jsonl(rows(shape, count)).splitlines()
    t0 = time.perf_counter()
    case = Case.from_lines(lines, SETTINGS)
    t1 = time.perf_counter()
    case.snapshot(AT)
    t2 = time.perf_counter()
    case.snapshot(AT)
    t3 = time.perf_counter()
    print(
        f"| {shape} | {count} | {t1 - t0:.2f} s | {t2 - t1:.2f} s | {(t3 - t2) * 1000:.1f} ms |",
        flush=True,
    )
