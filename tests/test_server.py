import http.client
import json
from urllib.parse import quote, urlsplit

import pytest
from helpers import at, case, logon

from as_of_incident.cases import bundled_case
from as_of_incident.generate import demo_rows, to_jsonl
from as_of_incident.replay import Case


def get(url, path, host=None, method="GET"):
    parts = urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    connection.request(method, path, headers={"Host": host} if host else {})
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), body


def view(url, when, path="/api/view"):
    status, _, body = get(url, f"{path}?at={quote(when)}")
    assert status == 200, body
    return json.loads(body)


def test_view_over_http_is_identical_without_the_future_rows(served, demo_url):
    demo = bundled_case()
    now = demo.instant(at("09:14"))
    arrived = [r for r in demo_rows() if demo.instant(r["available_at"]) <= now]
    trimmed = served(Case.from_lines(to_jsonl(arrived).splitlines(), demo.settings))
    path = f"/api/view?at={quote(at('09:14'))}"
    assert get(demo_url, path)[2] == get(trimmed, path)[2]


def test_case_metadata_says_nothing_about_the_records(demo_url):
    body = json.loads(get(demo_url, "/api/case")[2])
    assert set(body) == {"title", "timezone", "window_start", "window_end"}


def test_last_change_describes_the_most_recent_move(demo_url):
    change = view(demo_url, at("09:20"))["last_change"]
    assert change["to"] == "2026-03-10T14:19:00Z" and len(change["added"]) == 2
    assert view(demo_url, at("08:30"))["last_change"] is None


def test_step_finds_neighbouring_changes(demo_url):
    def step(when, direction):
        path = f"/api/step?at={quote(at(when))}&direction={direction}"
        return json.loads(get(demo_url, path)[2])["at"]

    assert step("09:17", "next") == "2026-03-10T14:19:00Z"
    assert step("09:19", "previous") == "2026-03-10T14:17:00Z"
    assert step("09:40", "next") is None


def test_compare_returns_both_views(demo_url):
    both = view(demo_url, at("09:14"), "/api/compare")
    known = {c["rule"] for c in both["as_of"]["conclusions"]}
    later = {c["rule"] for c in both["hindsight"]["conclusions"]}
    assert "takeover_likely" in later - known


def test_handoff_downloads_with_a_clock_time_in_the_name(demo_url):
    status, headers, body = get(demo_url, f"/api/handoff?at={quote(at('09:14'))}&format=md")
    assert status == 200 and body.startswith(b"# Northpier")
    assert 'filename="handoff-09-14-00.md"' in headers["Content-Disposition"]


@pytest.mark.parametrize(
    "path,status",
    [
        ("/api/view", 400),
        ("/api/view?at=09%3A14", 400),
        ("/api/view?at=2026-03-10T09:14:00", 400),
        ("/api/step?at=2026-03-10T14:14:00Z&direction=sideways", 400),
        ("/api/handoff?at=2026-03-10T14:14:00Z&format=exe", 400),
        ("/api/nothing", 404),
        ("/../pyproject.toml", 404),
        ("/%2e%2e/cli.py", 404),
    ],
)
def test_errors_are_json_with_a_reason(demo_url, path, status):
    got, headers, body = get(demo_url, path)
    assert got == status and headers["Content-Type"].startswith("application/json")
    assert json.loads(body)["error"]


def test_only_local_host_names_are_answered(demo_url):
    """Blocks a web page from reading the case through a DNS name that points at 127.0.0.1."""
    assert get(demo_url, "/api/case", host="evil.example")[0] == 403
    assert get(demo_url, "/api/case", host="localhost:9")[0] == 200


def test_server_is_local_and_read_only(demo_url):
    assert demo_url.startswith("http://127.0.0.1:")
    assert get(demo_url, "/api/case", method="POST")[0] == 501


def test_page_forbids_inline_and_remote_script(demo_url):
    _, headers, body = get(demo_url, "/")
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert b"http://" not in body.replace(b"http://www.w3.org", b"") and b"https://" not in body


def test_empty_case_is_served(served):
    url = served(case())
    assert view(url, at("09:14"))["events"] == []
    assert view(served(case(logon("e", "09:00", "09:00"))), at("08:59"))["events"] == []
