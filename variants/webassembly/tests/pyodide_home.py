# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check the Pyodide page in Chrome: it installs from PyPI, Home starts, and an app opens from ?app=.

    python3 variants/webassembly/tests/pyodide_home.py builds/allapps-page

It serves the page folder (the MicroPython page with the Pyodide page in its
pyodide/ folder) on a local port, opens pyodide/ and pyodide/?app=clock in
headless Chrome through Playwright, and fails if either stops, logs a Python
traceback, or ends with a step of its progress screen unfinished. It also
fails if the page installs any package from a wheel served beside it rather
than from PyPI, unless you add ``--allow-wheels``. Needs ``pip install
playwright`` and Chrome, which GitHub's Ubuntu runners have; ``--chromium``
uses Playwright's own Chromium instead.
"""

import argparse
import functools
import http.server
import json
import sys
import threading
import time
from pathlib import Path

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
    state = page.evaluate("({phase: __allapps.phase, error: __allapps.error, log: __allapps.log,"
                          " steps: __allapps.steps, timing: __allapps.timing,"
                          " progress: !document.getElementById('progress').hidden})")
    page.close()
    return booted, state, errors


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", help="the page folder, with the Pyodide page in pyodide/")
    ap.add_argument("--allow-wheels", action="store_true", help="pass with packages from wheels beside the page")
    ap.add_argument("--chromium", action="store_true", help="Playwright's Chromium, not Chrome")
    args = ap.parse_args()
    failed = False
    served = [p for p in json.loads(Path(args.folder, "pyodide", "pyodide.json").read_text())["install"] if "url" in p]
    for p in served:
        print("pyodide/: %s %s comes from %s, not PyPI" % (p["project"], p["version"], p["url"]))
    if served and not args.allow_wheels:
        failed = True
    server = serve(args.folder)
    base = "http://127.0.0.1:%d/pyodide/" % server.server_address[1]
    with sync_playwright() as p:
        browser = p.chromium.launch() if args.chromium else p.chromium.launch(channel="chrome")
        for query in ("", "?app=clock"):
            booted, state, errors = open_page(browser, base + query)
            log = "\n".join(state["log"])
            print("pyodide/%s: %s after %.1f s %s" % (query, state["phase"], booted, state["timing"]))
            for s in state["steps"]:
                print("  %-8s %s (%s to %s s)" % (s["status"], s["what"], s.get("start"), s.get("end")))
            print(log)
            unfinished = [s["what"] for s in state["steps"] if s["status"] != "done"]
            if (state["phase"] != "running" or state["error"] or errors or "Traceback" in log
                    or unfinished or state["progress"]):
                print(state["error"] or "", *errors, sep="\n")
                failed = True
        browser.close()
    server.shutdown()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
