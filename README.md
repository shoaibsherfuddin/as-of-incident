# as-of-incident

**What could the analyst actually have known at 09:14?**

After an incident, timelines get sorted by when things happened. That makes the people on shift look slow, because it shows them holding evidence that had not reached them. This tool keeps two clocks for every record, when it happened and when it arrived, and replays a case using only what had arrived.

![Timeline at 09:14 with hindsight switched on. Two dashed orange lines cross the cursor: records that had happened but had not arrived.](docs/hindsight-0914.png)

Each line runs from when something happened (ring) to when it arrived (dot). The two dashed lines crossing the 09:14 cursor had already happened, and nobody had them. One is a form submitted to a lookalike payroll site at **09:08** that arrived at **09:19**.

## Run it

You need [uv](https://docs.astral.sh/uv/) (or Python 3.11+ and `pip install .`). There are no runtime dependencies on macOS or Linux.

```console
$ git clone https://github.com/shoaibsherfuddin/as-of-incident && cd as-of-incident
$ uv run as-of-incident serve
```

A browser opens on a bundled fictional case. Drag the slider or press **Next change**. The server listens on 127.0.0.1 only.

The same answers are available in the terminal. This is everything that changed at 09:19:

```console
$ uv run as-of-incident diff 09:18:59 09:19
09:18:59 -> 09:19:00
  row   endpoint/ep-4017 web_form_submit: happened 09:08:00, arrived 09:19:00
  + supported: mara.vale@northpier.example submitted a form to a lookalike host, then signed in from an unfamiliar country 3 min later
  + supported: mara.vale@northpier.example submitted a form to the lookalike host n0rthpier-payroll.example
```

Other commands: `at 09:14`, `at 09:14 --hindsight`, `changes`, `handoff 09:14 -o handoff.md`, `experiment`. Add `--case FOLDER` to read your own `records.jsonl` and `case.json`; `generate FOLDER` writes an example of both. Bad input exits with status 2.

## How wrong is sorting by event time?

I replayed 100 random fictional incidents per delay setting, minute by minute, and compared each view with a reference made by deleting the rows that had not arrived.

| Median delay | Event-time replay wrong | Cases showing the takeover early | Median head start |
| --- | --- | --- | --- |
| none | 0.0% of minutes | 0 of 100 | 0 min |
| 1 min | 3.3% | 84 of 100 | 1 min |
| 5 min | 12.1% | 100 of 100 | 5 min |
| 15 min | 30.3% | 100 of 100 | 20 min |

The as-of replay matched the reference in all 72,000 minutes checked. That is what it is built to do, so read it as a test of the gate, not as a score. The data and delays are synthetic: the table shows how the error grows with delay, not how large it is in a real environment. [Method, full table and scaling numbers](docs/experiment.md).

## What it handles

- **Suspicion that later dissolves.** Theo's sign-in from Portugal looks foreign from 09:06. At 09:17 a delayed batch shows Portugal is routine, and the conclusion is withdrawn. The handoff lists it as withdrawn instead of dropping it silently.
- **Records that contradict each other.** One delivery says Jonah's sign-in failed, a later one says it succeeded. Both are kept, and anything that depends on the answer is marked *contested*.
- **Identities that are only linked later.** A Windows username and a mail account count as one person only once a record connecting them has arrived. A username used by two accounts is ambiguous and joins neither. If two deliveries of the *same* logon name different accounts, each is tried, and what depends on it is contested.
- **Bad clocks and zones.** Every time needs a UTC offset; rows without one are set aside, not guessed. A row stamped later than it arrived is shown and flagged, and the page says so on every conclusion that rests on it.
- **Duplicates.** The same event delivered twice, even written in another time zone, is one event that counts from its first arrival.

Selecting a conclusion highlights the rows it rests on:

![At 09:19, the takeover conclusion is selected and its four supporting rows are highlighted.](docs/arrival-0919.png)

## How it works

```mermaid
flowchart LR
    F[records.jsonl] --> P[parse and validate]
    P -->|bad row| Q[quarantine]
    P --> L[(log in arrival order)]
    Q --> L
    L -->|"visible_at(T): the only gate"| G[group by linked people]
    G --> R[rules]
    R --> S[view at T]
    S --> UI[timeline]
    S --> H[handoff]
    L -.->|hindsight only| R
```

The rules never receive the full log or the current time. They get a list of events that has already been cut at T, so a new rule cannot peek ahead by mistake. The strongest test in the suite states this directly: for random logs, the view at T must be identical after every later row is physically deleted from the input.

Two more properties are checked on random input. The rows cited by a conclusion must reproduce it on their own, and input order must not matter. "Contested" is checked against a brute-force run through every combination of conflicting versions, both for sign-ins and for who a username belongs to.

**Main tradeoff:** views are recomputed from the visible rows instead of being updated incrementally. Incremental updates would be faster, but withdrawing a conclusion correctly is where that approach tends to go wrong. Recomputing only the people touched by each arrival opens a 2,000-row case in 0.29 s.

## Limits

- Arrival time is trusted. If the collector's clock is wrong, so is the answer.
- "Available" means the row had arrived, not that anyone looked at it.
- The five rules are small and exist to exercise the replay. They are not production detections. "Unfamiliar country" compares only with earlier sign-ins in the case.
- If many accounts are linked through one shared username, they have to be evaluated together and time grows with the square of the rows: 5 s for 1,000 rows.
- Everything loads into memory, and there is no sign-in. It is a single-user local tool.

## Tests

```console
$ uv run playwright install --only-shell chromium   # once, for the browser tests
$ uv run pytest
```

[A failure worth walking through](docs/failure-walkthrough.md) · [60-second demo script](docs/demo-script.md) · All people, hosts and records are invented and use reserved `.example` names. MIT license.
