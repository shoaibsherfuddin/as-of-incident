# Experiment: replaying by event time alone

**Question.** If you rebuild "what was known at T" by filtering on event time, how often is the answer wrong?

**Reproduce.** `uv run as-of-incident experiment --cases 100 --workers 4` (about 20 s). Seeds are 0 to 99 for each delay, so the output is the same every time.

## Method

Each random case has one account takeover (lure, form submission, foreign sign-in, forwarding rule), one traveller whose foreign sign-in is explained by a delayed older record, and routine activity from four other people. Delays for the incident and traveller rows are log-normal with the stated median and sigma 0.8, so most are near the median and a few are much longer. Routine rows arrive within 90 seconds in every setting.

For 180 consecutive minutes from 08:30, three sets of conclusions are compared, including whether each is supported or contested:

- **As-of replay**: the tool's normal view.
- **Event-time replay**: every row with an event time up to T, whenever it arrived.
- **Reference**: rows that had not arrived are removed first, and all remaining rows are evaluated at once.

A minute is wrong if the set differs from the reference in any way.

## Results

| Median delay | Minutes checked | As-of replay wrong | Event-time replay wrong | Claims too much | Misses something held | Cases with an early takeover | Median lead |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 min | 18000 | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 of 100 | 0 min |
| 1 min | 18000 | 0 (0.0%) | 598 (3.3%) | 548 (3.0%) | 56 (0.3%) | 84 of 100 | 1 min |
| 5 min | 18000 | 0 (0.0%) | 2182 (12.1%) | 2048 (11.4%) | 292 (1.6%) | 100 of 100 | 5 min |
| 15 min | 18000 | 0 (0.0%) | 5447 (30.3%) | 4973 (27.6%) | 979 (5.4%) | 100 of 100 | 20 min |

The zero-delay row is a control: with no delay the two clocks agree, so both replays must be perfect.

"Misses something held" is the less obvious error. Event-time replay already includes the traveller's older sign-in, so it hides a suspicion the analyst really did have at the time.

## What this does not show

- The reference uses the same rules as the replays. It checks which rows were used, not whether the rules are good.
- The share of wrong minutes depends on the 180-minute span. A longer quiet tail would lower it.
- Delays are invented. Nothing here estimates delays in a real log pipeline.

## Scaling

`uv run python scripts/scale.py`, one run on an Apple M3 with 16 GB, macOS 26.6.2, Python 3.12.14:

| Accounts | Rows | Load | First view | Same view again |
| --- | --- | --- | --- | --- |
| separate | 500 | 0.00 s | 0.06 s | 2.8 ms |
| separate | 2000 | 0.02 s | 0.29 s | 11.7 ms |
| separate | 8000 | 0.08 s | 1.20 s | 48.8 ms |
| linked | 500 | 0.01 s | 1.20 s | 2.7 ms |
| linked | 1000 | 0.01 s | 5.04 s | 5.5 ms |

"Separate" gives each account about 20 rows. "Linked" makes every account share one username, so nothing can be evaluated separately. The first view is slow because finding when each conclusion was first known means replaying every earlier arrival.
