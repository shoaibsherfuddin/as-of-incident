"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from .cases import RECORDS, SETTINGS, bundled_case, clock, load_case, parse_when, short, stamp
from .experiment import run as run_experiment
from .experiment import to_markdown as to_table
from .generate import SETTINGS as DEMO_SETTINGS
from .generate import demo_rows, to_jsonl
from .handoff import to_json, to_markdown
from .records import Event
from .replay import Case, Diff
from .rules import Conclusion
from .server import make_server


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="as-of-incident", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str, case: bool = True) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=text, description=text)
        if case:
            sub.add_argument("--case", type=Path, help="case folder (default: the bundled story)")
        return sub

    at = command("at", "Show what was known at a time")
    at.add_argument("time", help="09:14, 09:14:30, or a full timestamp with an offset")
    at.add_argument("--hindsight", action="store_true", help="ignore arrival times")
    at.add_argument("--json", action="store_true")
    diff = command("diff", "Show what changed between two times")
    diff.add_argument("start")
    diff.add_argument("end")
    diff.add_argument("--json", action="store_true")
    command("changes", "List every arrival that moved a conclusion")
    handoff = command("handoff", "Export a handoff for a time")
    handoff.add_argument("time")
    handoff.add_argument("--format", choices=("md", "json"), default="md")
    handoff.add_argument("-o", "--output", type=Path)
    serve = command("serve", "Open the interactive timeline on localhost")
    serve.add_argument("--port", type=int, default=8914)
    serve.add_argument("--no-browser", action="store_true")
    experiment = command("experiment", "Compare with an event-time-only replay", case=False)
    experiment.add_argument("--cases", type=int, default=100, help="random cases per delay")
    experiment.add_argument("--workers", type=int, default=4)
    generate = command("generate", "Write the fictional case to a folder", case=False)
    generate.add_argument("folder", type=Path)
    generate.add_argument("--seed", type=int, default=914)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"error: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    if args.command == "generate":
        args.folder.mkdir(parents=True, exist_ok=True)
        (args.folder / RECORDS).write_text(to_jsonl(demo_rows(args.seed)), encoding="utf-8")
        DEMO_SETTINGS.save(args.folder / SETTINGS)
        print(f"wrote {args.folder / RECORDS}")
        return 0

    if args.command == "experiment":
        print(to_table(run_experiment(args.cases, args.workers)), end="")
        return 0

    case = load_case(args.case) if args.case else bundled_case()
    if case.unplaceable:
        print(f"note: {len(case.unplaceable)} rows have no usable arrival time and are excluded",
              file=sys.stderr)  # fmt: skip
    if args.command == "at":
        when = parse_when(args.time, case.settings)
        snap = case.hindsight(when) if args.hindsight else case.snapshot(when)
        if args.json:
            print(json.dumps(snap.to_json(), indent=2))
            return 0
        label = "What had happened by" if args.hindsight else "Known at"
        zone = case.settings.timezone
        print(f"{label} {stamp(when, zone)}: {len(snap.events)} events\n")
        for c in snap.conclusions:
            print(_line(c, case))
        if not snap.conclusions:
            print("no conclusions")
    elif args.command == "diff":
        diff = case.diff(parse_when(args.start, case.settings), parse_when(args.end, case.settings))
        print(json.dumps(diff.to_json(), indent=2) if args.json else _describe(diff, case))
    elif args.command == "changes":
        window = case.settings
        for diff in case.changes(window.window_start, window.window_end):
            print(_describe(diff, case), end="\n\n")
    elif args.command == "handoff":
        when = parse_when(args.time, case.settings)
        text = (
            to_markdown(case, when)
            if args.format == "md"
            else json.dumps(to_json(case, when), indent=2) + "\n"
        )
        if args.output:
            args.output.write_text(text, encoding="utf-8")
            print(f"wrote {args.output}")
        else:
            print(text, end="")
    elif args.command == "serve":
        _serve(case, args.port, not args.no_browser)
    return 0


def _serve(case: Case, port: int, open_browser: bool) -> None:
    with make_server(case, port) as server:
        start = clock(case.instant(case.settings.window_start), case.settings.timezone)
        url = f"http://127.0.0.1:{server.server_address[1]}/#{start}"
        print(f"{case.settings.title}: {url}\nPress Ctrl+C to stop.", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print()


def _line(c: Conclusion, case: Case) -> str:
    since = "never in the as-of view" if c.known_since is None else clock(
        c.known_since, case.settings.timezone)  # fmt: skip
    return f"[{c.status}] {c.statement}\n    known since {since}; rows {', '.join(c.support)}"


def _describe(diff: Diff, case: Case) -> str:
    zone = case.settings.timezone

    def event(e: Event) -> str:
        newest = max(d.available_at for v in e.versions for d in v.deliveries)
        return (f"{e.key} {e.versions[0].kind}: happened {short(e.event_time, case.settings)}, "
                f"arrived {short(newest, case.settings)}")  # fmt: skip

    out = [f"{clock(diff.start, zone)} -> {clock(diff.end, zone)}"]
    out += [f"  row   {event(e)}" for e in diff.events_added]
    out += [f"  row   {event(e)} (another delivery)" for e in diff.events_updated]
    out += [f"  + {c.status}: {c.statement}" for c in diff.added]
    out += [f"  - withdrawn: {c.statement}" for c in diff.withdrawn]
    out += [f"  ~ now {b.status}: {b.statement}" for _, b in diff.changed]
    if len(out) == 1:
        out.append("  nothing changed")
    return "\n".join(out)


if __name__ == "__main__":
    raise SystemExit(main())
