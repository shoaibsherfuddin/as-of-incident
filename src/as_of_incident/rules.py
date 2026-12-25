"""Draw conclusions from a set of events.

Nothing here knows about "now". Every function takes the events it may use and nothing else, so a
rule cannot reach a record that the caller has not already decided is visible.

When deliveries disagree about an event, a conclusion is *supported* if it holds whichever version
is true, and *contested* if it holds for some choice of versions but not for all of them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from .records import Delivery, Event, Version, iso, parse_instant
from .settings import CaseSettings

WINDOW_MS = 60 * 60 * 1000

# Most serious first. This is the order conclusions are listed in.
RULES = (
    "takeover_likely",
    "external_forwarding",
    "credentials_submitted",
    "unfamiliar_signin",
    "lookalike_mail",
)


@dataclass(frozen=True)
class Conclusion:
    rule: str
    events: tuple[str, ...]
    person: str
    statement: str
    status: str
    support: tuple[str, ...]
    known_since: int | None = None

    @property
    def key(self) -> tuple[str, tuple[str, ...]]:
        return (self.rule, self.events)

    @property
    def meaning(self) -> tuple[str, str, str]:
        """What a reader is told. More evidence for the same claim is not a change."""
        return (self.status, self.person, self.statement)

    def to_json(self) -> dict[str, Any]:
        return {
            "id": "|".join((self.rule, *self.events)),
            "rule": self.rule,
            "events": list(self.events),
            "person": self.person,
            "statement": self.statement,
            "status": self.status,
            "support": list(self.support),
            "known_since": None if self.known_since is None else iso(self.known_since),
        }


def listing_order(c: Conclusion) -> tuple[int, tuple[str, ...]]:
    return (RULES.index(c.rule), c.events)


class Truth(NamedTuple):
    """Whether something holds for every / for at least one choice of event versions."""

    always: bool
    ever: bool

    @staticmethod
    def over(cases: Iterable[Truth]) -> Truth:
        found = list(cases)
        return Truth(all(c.always for c in found), any(c.ever for c in found))

    def and_also(self, other: Truth) -> Truth:
        """Both at once, if the two depend on versions of different events."""
        return Truth(self.always and other.always, self.ever and other.ever)


ALWAYS, NEVER = Truth(True, True), Truth(False, False)

_LOOKALIKE_CHARS = str.maketrans({"0": "o", "1": "l", "3": "e", "5": "s", "-": None, "_": None})


def _skeleton(text: str) -> str:
    return text.lower().translate(_LOOKALIKE_CHARS).replace("rn", "m")


def is_lookalike(host: str, settings: CaseSettings) -> bool:
    host = host.lower().rstrip(".")
    if host in settings.trusted_hosts:
        return False
    if any(host == d or host.endswith("." + d) for d in settings.internal_domains):
        return False
    return _skeleton(settings.org_label) in _skeleton(host)


class Identities:
    """Map usernames and mail aliases to accounts, using only links stated in the given events.

    A name with links from different events to different accounts is ambiguous. Versions of one
    event are not both true, so they are tried one by one instead.

    Every question is about a name in a version `v` of an event. While asking, `v` is taken to be
    true, so other versions of that event do not count as links.
    """

    def __init__(self, events: Sequence[Event]) -> None:
        self._links: dict[str, list[Event]] = {}
        for event in sorted(events, key=lambda e: (e.first_available, e.delivery_ids)):
            for name in {link[0] for v in event.versions if (link := _stated_link(v))}:
                self._links.setdefault(name, []).append(event)

    def _answers(self, name: str, v: Version) -> list[tuple[str | None, ...]]:
        """The accounts each linking event allows. None: that version does not link the name."""
        links = [e.versions for e in self._links.get(name, ())]
        possible = [(v,) if any(x is v for x in versions) else versions for versions in links]
        return [tuple(_account(name, x) for x in versions) for versions in possible]

    def is_account(self, name: str, account: str, v: Version) -> Truth:
        """Whether the name belongs to that account and no other. Unlinked, it is its own."""
        links = self._answers(name, v)
        allowed = (account, None)
        own = name == account
        return Truth(
            always=all(a in allowed for link in links for a in link)
            and (own or any(None not in link for link in links)),
            ever=all(any(a in allowed for a in link) for link in links)
            and (own or any(account in link for link in links)),
        )

    def label(self, name: str, v: Version) -> tuple[str, bool]:
        """Who to show for a name, and whether that holds whichever versions are true."""
        accounts = [a for link in self._answers(name, v) for a in link if a is not None]
        for account in dict.fromkeys(accounts):
            truth = self.is_account(name, account, v)
            if truth.ever:
                return account, truth.always
        return (f"{name} (ambiguous)" if accounts else name), True

    def rows(self, name: str, event: Event) -> set[str]:
        """The first event for each different answer. More of the same would change nothing."""
        first: dict[tuple[str | None, ...], Event] = {}
        for e in self._links.get(name, ()):
            if e is not event:
                first.setdefault(tuple(_account(name, v) for v in e.versions), e)
        return _rows(*first.values())


def _account(name: str, v: Version) -> str | None:
    link = _stated_link(v)
    return link[1] if link and link[0] == name else None


def _stated_link(v: Version) -> tuple[str, str] | None:
    if v.kind == "logon":
        return v.data["username"], v.data["upn"]
    if v.kind == "delivered" and isinstance(v.data.get("mailbox"), str):
        return v.data["recipient"], v.data["mailbox"]
    return None


# Every field a rule uses to connect one row to another. A new rule that joins on anything else must
# add it here, or `related` will separate rows that belong together.
_JOINS = ("username", "upn", "account", "recipient", "mailbox")


def related(deliveries: Iterable[Delivery]) -> list[list[Delivery]]:
    """Split rows into groups that share no person and no event, keeping their order.

    No rule can combine rows from two groups, so each group can be evaluated on its own.
    """
    parent: dict[tuple[str, ...], tuple[str, ...]] = {}

    def root(name: tuple[str, ...]) -> tuple[str, ...]:
        parent.setdefault(name, name)
        while parent[name] != name:
            parent[name] = parent[parent[name]]
            name = parent[name]
        return name

    rows = list(deliveries)
    for d in rows:
        event = ("event", d.source, d.event_id)
        for field in _JOINS:
            if isinstance(d.data.get(field), str):
                parent[root(("person", d.data[field]))] = root(event)
    groups: dict[tuple[str, ...], list[Delivery]] = {}
    for d in rows:
        groups.setdefault(root(("event", d.source, d.event_id)), []).append(d)
    return list(groups.values())


def _rows(*events: Event) -> set[str]:
    """The first delivery of every version: enough to rebuild each event with its conflicts."""
    return {v.first.delivery_id for e in events for v in e.versions}


def _is_success(v: Version) -> bool:
    return v.kind == "signin" and v.data["result"] == "success"


class _SignIns:
    """Judge whether a sign-in came from a country absent from that account's earlier sign-ins."""

    def __init__(self, events: Sequence[Event], window_start: int) -> None:
        self._window_start = window_start
        self._by_account: dict[str, dict[str, Event]] = {}
        self.candidates: list[Event] = []
        for event in events:
            good = [v for v in event.versions if _is_success(v)]
            if any(v.event_time >= window_start for v in good):
                self.candidates.append(event)
            for v in good:
                self._by_account.setdefault(v.data["account"], {})[event.key] = event

    def _history(self, target: Event, v: Version) -> list[Event]:
        return [
            e
            for e in self._by_account.get(v.data["account"], {}).values()
            if e.key != target.key and any(self._earlier(h, v) for h in e.versions)
        ]

    @staticmethod
    def _earlier(h: Version, v: Version) -> bool:
        same = _is_success(h) and h.data["account"] == v.data["account"]
        return same and h.event_time < v.event_time

    def unfamiliar(self, target: Event, v: Version) -> Truth:
        """No history means no claim: at least one earlier sign-in is required.

        Sign-ins from before the case window are history only. Without that limit, the first use
        of any country would be reported however long ago it was.

        Versions of different events vary independently, so the answer over every combination can
        be read off one event at a time instead of enumerating the combinations.
        """
        if not _is_success(v) or v.event_time < self._window_start:
            return NEVER
        some_history = certain_history = excluded = possibly_excluded = False
        for e in self._history(target, v):
            earlier = [self._earlier(h, v) for h in e.versions]
            same = [
                was and h.data["country"] == v.data["country"]
                for was, h in zip(earlier, e.versions, strict=True)
            ]
            other = [was and not s for was, s in zip(earlier, same, strict=True)]
            certain_history |= all(other)
            some_history |= any(other)
            possibly_excluded |= any(same)
            excluded |= all(same)
        return Truth(
            always=certain_history and not possibly_excluded, ever=some_history and not excluded
        )

    def rows(self, target: Event) -> set[str]:
        used = [target]
        for v in target.versions:
            if _is_success(v):
                used += self._history(target, v)
        return _rows(*used)


def conclude(events: Sequence[Event], settings: CaseSettings) -> list[Conclusion]:
    people = Identities(events)
    signins = _SignIns(events, parse_instant(settings.window_start))
    found: list[Conclusion] = []

    def add(rule: str, used: Sequence[Event], truth: Truth, person: str, text: str,
            support: set[str]) -> None:  # fmt: skip
        if truth.ever:
            status = "supported" if truth.always else "contested"
            keys = tuple(e.key for e in used)
            found.append(Conclusion(rule, keys, person, text, status, tuple(sorted(support))))

    def lookalike(v: Version, kind: str, field: str) -> bool:
        return v.kind == kind and is_lookalike(v.data[field], settings)

    submissions: list[tuple[Event, set[str]]] = []
    for e in events:
        for rule, kind, field, who, verb in (
            ("lookalike_mail", "delivered", "url_host", "recipient", "was sent a link to"),
            ("credentials_submitted", "web_form_submit", "host", "username", "submitted a form to"),
        ):
            hits = [v for v in e.versions if lookalike(v, kind, field)]
            if not hits:
                continue
            support = _rows(e).union(*(people.rows(v.data[who], e) for v in hits))
            if kind == "web_form_submit":
                submissions.append((e, support))
            named = [people.label(v.data[who], v) for v in hits]
            person = named[0][0]
            always = len(hits) == len(e.versions) and set(named) == {(person, True)}
            add(rule, [e], Truth(always, True), person,
                f"{person} {verb} the lookalike host {hits[0].data[field]}", support)  # fmt: skip

    unfamiliar: list[tuple[Event, dict[int, Truth]]] = []
    for t in signins.candidates:
        per_version = {i: signins.unfamiliar(t, v) for i, v in enumerate(t.versions)}
        truth = Truth.over(per_version.values())
        if not truth.ever:
            continue
        unfamiliar.append((t, per_version))
        hits = [t.versions[i] for i, x in per_version.items() if x.ever]
        v = hits[0]
        if any(x.data["account"] != v.data["account"] for x in hits):
            truth = Truth(False, True)  # Somebody's sign-in was unfamiliar, but not surely theirs.
        add("unfamiliar_signin", [t], truth, v.data["account"],
            f"{v.data['account']} signed in from {v.data['country']}, "
            "a country absent from their earlier sign-ins", signins.rows(t))  # fmt: skip

    for t, per_version in unfamiliar:
        for s, support in submissions:
            truth, hit = _pair(s, t, per_version, lambda sv, tv: (
                people.is_account(sv.data["username"], tv.data["account"], sv)
                if lookalike(sv, "web_form_submit", "host")
                and 0 <= tv.event_time - sv.event_time <= WINDOW_MS
                else NEVER
            ))  # fmt: skip
            if hit:
                sv, tv = hit
                minutes = (tv.event_time - sv.event_time) // 60_000
                add("takeover_likely", [s, t], truth, tv.data["account"],
                    f"{tv.data['account']} submitted a form to a lookalike host, then signed in "
                    f"from an unfamiliar country {minutes} min later",
                    support | signins.rows(t))  # fmt: skip
        for f in events:
            if not any(v.kind == "inbox_rule_created" for v in f.versions):
                continue
            truth, hit = _pair(f, t, per_version, lambda fv, tv: ALWAYS if (
                fv.kind == "inbox_rule_created"
                and _is_external(fv.data["forward_to"], settings)
                and fv.data["mailbox"] == tv.data["account"]
                and 0 <= fv.event_time - tv.event_time <= WINDOW_MS
            ) else NEVER)  # fmt: skip
            if hit:
                fv, tv = hit
                add("external_forwarding", [t, f], truth, tv.data["account"],
                    f"{tv.data['account']} had mail forwarding to {fv.data['forward_to']} set up "
                    "after an unfamiliar sign-in", _rows(f) | signins.rows(t))  # fmt: skip

    return sorted(found, key=listing_order)


def _is_external(address: str, settings: CaseSettings) -> bool:
    return address.rpartition("@")[2].lower() not in settings.internal_domains


def _pair(
    a: Event, t: Event, per_version: dict[int, Truth], holds: Callable[[Version, Version], Truth]
) -> tuple[Truth, tuple[Version, Version] | None]:
    """Combine a condition on two events with how certain the unfamiliar sign-in is."""
    hit = None
    cases = []
    for av in a.versions:
        for i, tv in enumerate(t.versions):
            unfamiliar = per_version[i]
            truth = unfamiliar.and_also(holds(av, tv)) if unfamiliar.ever else NEVER
            cases.append(truth)
            if truth.ever and hit is None:
                hit = (av, tv)
    return Truth.over(cases), hit
