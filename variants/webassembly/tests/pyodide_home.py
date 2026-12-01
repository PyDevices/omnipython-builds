# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check the Pyodide page in Chrome: Home starts, and an app opens from ?app=.

    python3 variants/webassembly/tests/pyodide_home.py builds/allapps-page

It serves the page folder (the MicroPython page with the Pyodide page in its
pyodide/ folder) on a local port, opens pyodide/ and pyodide/?app=clock in
headless Chrome through Playwright, and fails if either stops or logs a
Python traceback. Needs ``pip install playwright`` and Chrome, which GitHub's
Ubuntu runners have.
"""

import functools
import http.server
import sys
import threading
import time

from playwright.sync_api import sync_playwright

BOOT_S = 120
SETTLE_S = 5


def serve(folder):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def open_page(browser, url):
    """The page's state once it has run SETTLE_S seconds, or stopped."""
    page = browser.new_page(viewport={"width": 800, "height": 480})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    t0 = time.time()
    while time.time() - t0 < BOOT_S:
        phase = page.evaluate("window.__allapps && window.__allapps.phase")
        if phase in ("running", "failed"):
            break
        time.sleep(0.5)
    booted = time.time() - t0
    time.sleep(SETTLE_S)
    state = page.evaluate("({phase: __allapps.phase, error: __allapps.error, log: __allapps.log})")
    page.close()
    return booted, state, errors


def main():
    server = serve(sys.argv[1])
    base = "http://127.0.0.1:%d/pyodide/" % server.server_address[1]
    failed = False
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for query in ("", "?app=clock"):
            booted, state, errors = open_page(browser, base + query)
            log = "\n".join(state["log"])
            print("pyodide/%s: %s after %.1f s" % (query, state["phase"], booted))
            print(log)
            if state["phase"] != "running" or state["error"] or errors or "Traceback" in log:
                print(state["error"] or "", *errors, sep="\n")
                failed = True
        browser.close()
    server.shutdown()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
