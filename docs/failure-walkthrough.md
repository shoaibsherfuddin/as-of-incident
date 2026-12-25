# A failure worth walking through

This is the mistake the project exists to prevent, reproduced in two commands.

**1. Ask the wrong question.** Filter by when things happened:

```console
$ uv run as-of-incident at 09:14 --hindsight
What had happened by 2026-03-10 09:14:00 -0500: 30 events

[supported] mara.vale@northpier.example submitted a form to a lookalike host, then signed in from an unfamiliar country 3 min later
    known since 09:19:00; rows d-0009, d-0014, d-0018, d-0023
...
```

Read quickly, this says the takeover was visible at 09:14 and nobody acted.

**2. Ask the right one.**

```console
$ uv run as-of-incident at 09:14
Known at 2026-03-10 09:14:00 -0500: 27 events

[supported] theo.lind@northpier.example signed in from PT, a country absent from their earlier sign-ins
    known since 09:06:00; rows d-0038, d-0041
[supported] mara.vale@northpier.example signed in from NL, a country absent from their earlier sign-ins
    known since 09:12:00; rows d-0014, d-0018
[supported] mara.vale@northpier.example was sent a link to the lookalike host n0rthpier-payroll.example
    known since 08:53:00; rows d-0044
```

At 09:14 there were two foreign sign-ins that looked equally odd, and one of them was a traveller. The row that separates them, `d-0009`, was sitting on a laptop that had not reported in. It arrived at 09:19.

**3. Break the tool the same way.** In `src/as_of_incident/replay.py`, make the gate return everything:

```python
def visible_at(self, at: int) -> Sequence[Delivery | Quarantined]:
    return self._rows
```

`uv run pytest tests/test_acceptance.py` now fails on `test_event_at_0908_arriving_0919_is_absent_at_0914`. Undo the edit afterwards.

## Leaks that are easier to miss

Hiding late rows is not enough. While building this, these also had to be closed or avoided:

- **Line numbers.** Reporting a bad row as "line 12" reveals how many rows come before it in the file, including future ones. As-of views identify bad rows by delivery ID.
- **Slider range.** The time range comes from the case settings, not from the last record.
- **Slow replies.** If you scrub from 09:21 back to 09:14 and the 09:21 reply lands last, the page would show later facts under an earlier clock. Each request cancels the one before it, and a browser test holds a reply back to prove it.

**Next change** does reveal that something is coming. It is a navigation aid for a reviewer, and is the one deliberate exception.
