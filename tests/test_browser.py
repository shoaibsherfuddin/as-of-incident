"""Drive the real page. Needs `playwright install chromium`."""

import contextlib
import re

import pytest
from helpers import case, logon, signin, submit

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, demo_url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.goto(f"{demo_url}/#09:14:00")
    expect(page.locator("#clock")).to_have_text("09:14:00")
    expect(page.locator("main")).to_have_attribute("aria-busy", "false")
    yield page
    page.close()
    assert problems == []


def scrub(page, clock):
    h, m = clock.split(":")
    page.locator("#scrubber").evaluate(
        "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }",
        str((int(h) * 60 + int(m) - (8 * 60 + 30)) * 60),
    )
    expect(page.locator("#clock")).to_have_text(f"{clock}:00")
    expect(page.locator("main")).to_have_attribute("aria-busy", "false")


def test_0914_page_never_mentions_the_late_event_and_0919_does(page):
    expect(page.locator("#conclusions li")).to_have_count(3)
    assert "ep-4017" not in page.content()
    scrub(page, "09:19")
    expect(page.locator("#conclusions")).to_contain_text("then signed in from an unfamiliar")
    assert "ep-4017" in page.content()
    scrub(page, "09:14")
    assert "ep-4017" not in page.content()


def test_next_change_steps_to_0919_and_explains_it(page):
    for clock in ("09:15:00", "09:17:00", "09:19:00"):
        page.get_by_role("button", name="Next change").click()
        expect(page.locator("#clock")).to_have_text(clock)
    expect(page.locator("#change")).to_contain_text("09:08:00")
    expect(page.locator("#change li")).to_have_count(3)


def test_selecting_a_conclusion_marks_exactly_its_rows(page):
    scrub(page, "09:19")
    page.get_by_role("button", name=re.compile("then signed in from an unfamiliar")).click()
    marked = page.locator("#records tr.cited")
    expect(marked).to_have_count(4)
    expect(page.locator("#records tr.cited", has_text="ep-4017")).to_have_count(1)
    expect(page.locator("#records tbody tr").first).to_have_class("cited")


def test_hindsight_groups_what_was_missing_and_what_did_not_last(page):
    page.get_by_label("Compare with hindsight").check()
    expect(page.locator("#not-yet")).to_contain_text("then signed in from an unfamiliar")
    expect(page.locator("#not-lasting")).to_contain_text("theo.lind")
    expect(page.locator("#timeline .pending")).not_to_have_count(0)
    page.get_by_label("Compare with hindsight").uncheck()
    expect(page.locator("#not-yet")).to_have_count(0)
    assert "ep-4017" not in page.content()


def test_a_conclusion_from_a_fast_clock_is_not_called_withdrawn(browser, served):
    page = browser.new_page()
    page.goto(served(case(
        logon("ep-1", "08:31", "08:31"),
        signin("si-0", "08:32", "08:33", account="theo@northpier.example"),
        signin("si-1", "08:35", "08:36", country="PT", account="theo@northpier.example"),
        signin("si-2", "08:30", "09:30", country="PT", account="theo@northpier.example"),
        submit("ep-2", "09:40", "09:10"),
    )) + "/#09:20:00")  # fmt: skip
    page.get_by_label("Compare with hindsight").check()
    expect(page.locator("#not-lasting li")).to_have_count(1)
    expect(page.locator("#not-lasting")).to_contain_text("theo@northpier.example")
    expect(page.locator("#known li")).to_have_count(1)
    expect(page.locator("#known")).to_contain_text("mara@northpier.example submitted a form")
    expect(page.locator("#known")).to_contain_text("stamped after it arrived")
    page.close()


def test_hindsight_shows_a_later_version_of_an_event_already_known(page):
    page.get_by_label("Compare with hindsight").check()
    page.locator("#not-yet .conclusion", has_text="jonah.reyes").click()
    rows = page.locator("#records tr.cited", has_text="si-3095")
    expect(rows).to_have_count(2)
    expect(page.locator("#records tr.cited.pending", has_text="result: success")).to_have_count(1)


def test_arrow_keys_move_one_minute(page):
    page.locator("#scrubber").focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#clock")).to_have_text("09:15:00")
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#clock")).to_have_text("09:14:00")


def test_a_slow_old_reply_cannot_overwrite_a_newer_view(page):
    held = []
    page.route(re.compile(r"/api/view\?at=.*14%3A21"), lambda route: held.append(route))
    page.locator("#scrubber").evaluate(
        "el => { el.value = 51 * 60; el.dispatchEvent(new Event('input', {bubbles: true})); }"
    )
    page.wait_for_timeout(100)
    scrub(page, "09:14")
    for route in held:
        with contextlib.suppress(sync_api.Error):  # The page may have cancelled it already.
            route.continue_()
    page.wait_for_timeout(200)
    expect(page.locator("#clock")).to_have_text("09:14:00")
    assert held and "ep-4017" not in page.content()


def test_hostile_subject_is_shown_as_text(page):
    expect(page.locator("#records")).to_contain_text("<img src=x onerror=alert(1)>")
    assert page.locator("#records img").count() == 0


def test_export_downloads_the_handoff_for_the_shown_time(page):
    with page.expect_download() as download:
        page.get_by_role("link", name="Export handoff").click()
    assert download.value.suggested_filename == "handoff-09-14-00.md"


def test_phone_width_has_no_sideways_scroll(browser, demo_url):
    page = browser.new_page(viewport={"width": 360, "height": 740})
    page.goto(f"{demo_url}/#09:19:00")
    expect(page.locator("#conclusions li")).not_to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    page.close()


def test_empty_case_and_lost_server_are_explained(browser, served):
    page = browser.new_page()
    page.goto(served(case()))
    expect(page.locator("#conclusions")).to_contain_text("No conclusion")
    expect(page.locator("#records")).to_contain_text("No records had arrived")
    page.route("**/api/**", lambda route: route.abort())
    page.locator("#scrubber").focus()
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("alert")).to_contain_text("did not answer")
    page.unroute("**/api/**")
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("alert")).to_be_hidden()
    page.close()
