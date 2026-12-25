"""Capture the README images from the running page. Usage: python scripts/screenshots.py docs"""

import sys
import threading

from playwright.sync_api import sync_playwright

from as_of_incident.cases import bundled_case
from as_of_incident.server import make_server

out = sys.argv[1]
server = make_server(bundled_case(), port=0)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_address[1]}"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1200, "height": 850}, device_scale_factor=1.5)
    page.goto(f"{url}/#09:14:00")
    page.wait_for_selector("#conclusions li")
    page.get_by_label("Compare with hindsight").check()
    page.wait_for_selector("#not-yet")
    page.screenshot(path=f"{out}/hindsight-0914.png")
    page.get_by_label("Compare with hindsight").uncheck()
    page.wait_for_selector("#not-yet", state="detached")
    for _ in range(3):
        page.get_by_role("button", name="Next change").click()
        page.wait_for_selector("main[aria-busy=false]")
    page.locator(".conclusion", has_text="then signed in from").click()
    page.screenshot(path=f"{out}/arrival-0919.png")
    browser.close()
server.shutdown()
