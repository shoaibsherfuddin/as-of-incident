"""Serve the timeline on this machine only."""

from __future__ import annotations

import json
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .cases import clock
from .handoff import to_json, to_markdown
from .records import iso
from .replay import Case

PAGES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/timeline.js": ("timeline.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
LOCAL_NAMES = {"127.0.0.1", "localhost"}
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

Query = dict[str, str]


class NotFound(ValueError):
    pass


def _required(query: Query, name: str) -> str:
    if name not in query:
        raise ValueError(f"missing parameter: {name}")
    return query[name]


def _case(case: Case, query: Query) -> Any:
    """Only settings. Anything derived from the rows would hint at what is still to come."""
    s = case.settings
    return {
        "title": s.title,
        "timezone": s.timezone,
        "window_start": s.window_start,
        "window_end": s.window_end,
    }


def _view(case: Case, query: Query) -> Any:
    snap = case.snapshot(_required(query, "at"))
    change = case.neighbour_change(snap.at + 1, "previous")
    return {**snap.to_json(), "last_change": change.to_json() if change else None}


def _compare(case: Case, query: Query) -> Any:
    """`final` lists what was held when the window closed, so a page can tell what was withdrawn."""
    final = case.snapshot(case.settings.window_end)
    return {
        "as_of": _view(case, query),
        "hindsight": case.hindsight(_required(query, "at")).to_json(),
        "final": [c.to_json()["id"] for c in final.conclusions],
    }


def _step(case: Case, query: Query) -> Any:
    change = case.neighbour_change(_required(query, "at"), _required(query, "direction"))
    return {"at": iso(change.end) if change else None}


API: dict[str, Callable[[Case, Query], Any]] = {
    "/api/case": _case,
    "/api/view": _view,
    "/api/compare": _compare,
    "/api/step": _step,
}


def make_server(case: Case, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "as-of-incident"
        sys_version = ""

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in LOCAL_NAMES:
                self._json(403, {"error": "this server only answers on localhost"})
                return
            try:
                self._route(url.path, query)
            except NotFound as error:
                self._json(404, {"error": str(error)})
            except ValueError as error:
                self._json(400, {"error": str(error)})

        def _route(self, path: str, query: Query) -> None:
            if path in API:
                self._json(200, API[path](case, query))
            elif path == "/api/handoff":
                self._handoff(query)
            elif path in PAGES:
                name, kind = PAGES[path]
                body = files("as_of_incident").joinpath("web", name).read_bytes()
                self._send(200, kind, body)
            else:
                raise NotFound("no such page")

        def _handoff(self, query: Query) -> None:
            when = case.instant(_required(query, "at"))
            style = query.get("format", "md")
            if style not in ("md", "json"):
                raise ValueError("format must be md or json")
            text = to_markdown(case, when) if style == "md" else json.dumps(to_json(case, when))
            kind = "text/markdown" if style == "md" else "application/json"
            name = clock(when, case.settings.timezone).replace(":", "-")
            disposition = f'attachment; filename="handoff-{name}.{style}"'
            self._send(200, kind, text.encode(), {"Content-Disposition": disposition})

        def _json(self, status: int, body: Any) -> None:
            self._send(status, "application/json", json.dumps(body).encode())

        def _send(
            self, status: int, kind: str, body: bytes, extra: dict[str, str] | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", POLICY)
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            """Stay quiet: request lines would repeat case times into the terminal."""

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
