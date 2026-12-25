#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Say what a change can reach in the workflows that build firmware.

A pull request is diffed against its base; a push to main from the commit main
was at before the push. A manual or scheduled run, a base git can't find, and
a file no rule names reach everything.

    ci_scope.py circuitpython --event pull_request --base <sha>
        the jobs of circuitpython.yml: unix, unix_modules, usbhost, p4
    ci_scope.py firmware --event pull_request --base <sha>
        release-firmware.yml: build (anything to build), full (the whole set,
        so the assemble job can check it) and only (the cells to build when it
        is not the whole set: the ones the change reaches and the smoke set)
    ci_scope.py firmware --nightly <sha> --artifacts <firmware.json> --filled <resolved-locks.json>
        the nightly run: the whole set, unless main at <sha> already has one

    ci_scope.py circuitpython --files modules/pngio/src/pngio.c

Prints the answer and, under GitHub Actions, writes it to $GITHUB_OUTPUT.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pins

REPO = Path(__file__).resolve().parent.parent

# A glob over the path from the repo root: `*` stays in one directory, `**`
# crosses them.


def glob(pattern):
    parts = re.split(r"(\*\*|\*)", pattern)
    return re.compile("".join(".*" if p == "**" else "[^/]*" if p == "*" else re.escape(p) for p in parts) + r"\Z")


def matches(path, patterns):
    return any(glob(p).match(path) for p in patterns)


# Files that no workflow here reads: docs, the release page's stager, the
# other kinds of board and every unit test file (the gate job runs those).
INERT = (
    "**.md", "docs/**", "NOTICE", "LICENSE", "lib-overrides/**", "boards/**", "variants/**",
    "provenance.json", "scripts/stage_firmware_page.py", "scripts/pin_lvgl_ref.sh",
    "scripts/update_provenance.py", "scripts/freeze_list.py", "scripts/serve_workbench.sh",
    "scripts/exercise_build.sh", "tests/**", ".gitignore", ".github/dependabot.yml",
)

BUILD_ENTRY_POINTS = ("build.py", "build_mp.py", "build_micropython.py", "build_circuitpython.py")

# What the CircuitPython jobs can read. They build CircuitPython, so
# MicroPython's, TinyUSB's and esp_hosted's patches reach none of them, and no job
# builds a module's examples or docs. DEPENDENCIES.lock is one file, so a move
# of any pin in it, MicroPython's too, reaches every job.
CP_COMMON = BUILD_ENTRY_POINTS + ("DEPENDENCIES.lock", "scripts/pins.py", "patches/circuitpython/**",
             "modules/library.py", "modules/manifest.py", "scripts/ci_scope.py")
CP_NOT_BUILT = ("patches/micropython/**", "patches/micropython-lib/**", "patches/tinyusb/**",
                "patches/esp_hosted/**", "patches/esp-idf/**", "patches/esp-idf6/**", "patches/apply_patches.py", "modules/*/examples/**", "modules/*/docs/**")
# The modules the unix-modules job names. The rest (audioif, picotts, tflite,
# vision, ttfio, audioinstruments, audioeffects, audiocomponents, all) are not in its list.
UNIX_MODULES = ("displayif", "omnipython", "pdwidgets", "palettes", "pngio", "tsmux", "pixelops", "jpegio", "cameraio",
                "mdns", "svgio", "usbhost", "castio", "h264enc")
CP_JOBS = {
    # pygraphics comes from DEPENDENCIES.lock: nothing under modules/ is built with it.
    "unix": CP_COMMON,
    "unix_modules": CP_COMMON + ("modules/module_api*.h", "modules/audioif/src/audiopump_api.h") + tuple("modules/%s/**" % m for m in UNIX_MODULES),
    # The ESP32-P4 board cell with usbhost: its sources, not its tests or tools.
    "usbhost": CP_COMMON + ("modules/usbhost/**",),
    "p4": CP_COMMON + ("modules/**.c", "modules/**.h", "modules/**.mk", "modules/**.cmake"),
}
CP_EXCLUDE = {"usbhost": ("modules/usbhost/tests/**", "modules/usbhost/tools/**"),
              "p4": ("modules/*/tests/**", "modules/*/tools/**")}
CP_WORKFLOW = ".github/workflows/circuitpython.yml"


def cp_reach(path):
    if path == CP_WORKFLOW:
        return set(CP_JOBS)
    if path.startswith("tests/circuitpython/"):
        return {"unix"}
    if path.startswith("tests/module_api/"):
        return {"unix_modules"}     # built into that job's interpreter, unlike the other tests
    if matches(path, INERT) or matches(path, CP_NOT_BUILT) or path.startswith(".github/"):
        return set()      # another workflow runs on its own events
    if path.startswith("modules/") and path.count("/") > 1:
        # A file inside a module's directory reaches the jobs that build that module.
        return {j for j, pats in CP_JOBS.items()
                if matches(path, pats) and not matches(path, CP_EXCLUDE.get(j, ()))}
    jobs = {j for j, pats in CP_JOBS.items() if matches(path, pats)}
    return jobs or set(CP_JOBS)   # a path no rule names


# ---- release firmware ------------------------------------------------------

FIRMWARE = "scripts/release_firmware.py"
FIRMWARE_WORKFLOW = ".github/workflows/release-firmware.yml"
# The pins every build fetches, and their reader: a change to the reader can break any board.
FIRMWARE_LOCK = pins.LOCK
FIRMWARE_PINS_READER = "scripts/pins.py"
# The release cells a move of each pin in DEPENDENCIES.lock builds, beside the
# smoke set; [] is the smoke set alone (a pin only the browser, Windows or a
# smoke cell reads, or CircuitPython's camera components, which
# circuitpython.yml compiles for the P4 on any lock change). A pin that isn't
# here builds the whole set, so add one only when you know what compiles it.
# The nightly whole set catches what these cells miss.
_S31 = ["mp-s31-zero", "mp-s31-box"]
PIN_CELLS = {
    "micropython": ["mp-s3", "mp-p4-devkit", "mp-esp32-pico", "mp-s31-zero", "mp-pico", "mp-pico-plus2-w",
                    "mp-giga-shield"],
    "circuitpython": ["cp-s3-lcd7", "cp-feather-rp2040"],
    "esp-idf": ["mp-s3", "mp-p4-devkit", "mp-esp32-pico", "mp-xiao-c5"],
    "esp-idf6": _S31,
    "micropython-s31": _S31,
    "omnipython-lvgl": ["mp-s3", "mp-s31-zero", "mp-pico", "mp-giga-shield", "cp-s3-lcd7", "cp-feather-rp2040"],
    # Frozen into every cell: the risk is size, so the tightest ones.
    "omnipython-lib": ["mp-pico", "mp-rp2040-plus", "mp-s3-8mb", "mp-s3", "mp-esp32-pico", "cp-feather-rp2040"],
    "pygraphics": ["mp-s3", "mp-pico", "mp-giga-shield", "cp-s3-lcd7", "cp-feather-rp2040"],
    "audiodsp": ["mp-s3", "mp-pico-plus2-w", "mp-giga-shield", "cp-s3-lcd7"],
    "ulab": ["mp-s3", "mp-giga-shield"],
    "espressif__tinyusb": ["mp-s3", "mp-p4-devkit"],
    "espressif__esp_hosted": ["mp-p4-devkit", "mp-p4-panel"],
    "esp_h264": ["mp-p4-devkit"],
    "usb": ["mp-p4-devkit"],
    "esp_cam_sensor": [],
    "esp_sccb_intf": [],
    "cmake_utilities": [],
    "esp-vision": ["mp-p4-devkit", "mp-s3-16mb"],
    "emsdk": [],
    "pyodide": [],
    "onnxruntime-web": [],
    "yolox-nano": [],
    "micro-wake-word-models": [],
    "esp-tflite-micro": [],
    "SDL2": [],
}
# One cheap cell for each port, built beside whatever a change reaches, so a
# change to shared code compiles on every port before it merges.
SMOKE_CELLS = (
    "mp-esp32-pico", "mp-s3", "mp-p4-devkit", "mp-pico", "mp-pico-plus2-w", "mp-giga-shield",
    "cp-s3-lcd7", "cp-feather-rp2040",
)
# Files no release cell is built from.
FIRMWARE_INERT = (
    "**.md", "docs/**", "NOTICE", "LICENSE", "provenance.json", "tests/**", "natmod/**", ".github/**",
    ".devcontainer/**", ".gitignore", ".gitattributes", ".style-exclude", ".readthedocs.yaml",
    "modules/*/tests/**", "modules/*/examples/**", "modules/*/docs/**", "modules/*/tools/**",
    "scripts/ci_scope.py", "scripts/stage_firmware_page.py", "scripts/pin_lvgl_ref.sh",
    "scripts/update_provenance.py", "scripts/freeze_list.py", "scripts/serve_workbench.sh",
    "scripts/exercise_build.sh", "scripts/check_lock_drift.py", "scripts/fill_locks.py",
    "scripts/move_locks.py", "scripts/build_wasm_allapps.py", "scripts/build_pyodide_allapps.py",
    "scripts/wasm_provenance.py",
    # Desktop and browser variants, and the S3 debug build: no release cell.
    "variants/unix/**", "variants/windows/**", "variants/webassembly/**", "variants/desktop-board.py",
    "variants/esp32/ESP32_GENERIC_S3/SPIRAM_OCT_DEBUG/**",
    "boards/micropython/esp32/ESP32_GENERIC_S3_SPIRAM_OCT_DEBUG/**",
)
# Shared by every port: the smoke set answers for them.
FIRMWARE_SHARED = BUILD_ENTRY_POINTS + (
    "micropython.cmake", "micropython.mk", "lib-overrides/**", "scripts/rp2_uf2.py", "scripts/firmware_info.py",
    "patches/apply_patches.py", "patches/micropython-lib/**", "patches/ulab/**",
)
FIRMWARE_BOARD_CELLS = {
    "boards/micropython/esp32/ADAFRUIT_QTPY_ESP32_PICO/": "mp-esp32-pico",
    "boards/micropython/esp32/AI_THINKER_ESP32_AUDIO_KIT/": "mp-esp32-audiokit",
    "boards/micropython/esp32/ESPRESSIF_ESP32_P4X_EYE/": "mp-p4-eye",
    "boards/micropython/esp32/LILYGO_T_EMBED_S3/": "mp-s3-tembed",
    "boards/micropython/esp32/WAVESHARE_ESP32_P4_WIFI6_DEV_KIT/": "mp-p4-devkit",
    "boards/micropython/esp32/WAVESHARE_ESP32_P4_WIFI6_TOUCH_LCD_4B_PRE_REV3/": "mp-p4-panel",
    "boards/micropython/esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_4_3/": "mp-s3-lcd43",
    "boards/micropython/esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_7/": "mp-s3-lcd7",
    "boards/micropython/rp2/PIMORONI_PICO_PLUS2_W/": "mp-pico-plus2-w",
    "boards/micropython/stm32/ARDUINO_GIGA_DISPLAY_SHIELD/": "mp-giga-shield",
}


def cells_of(source):
    """(cells by id, the rest of the module without CELLS) from release_firmware.py."""
    tree = ast.parse(source)
    cells = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "CELLS" for t in node.targets):
            for call in node.value.elts:
                row = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
                cells[row["id"]] = row
    rest = ast.Module([n for n in tree.body if not (isinstance(n, ast.Assign)
                       and any(getattr(t, "id", "") == "CELLS" for t in n.targets))], [])
    return cells, ast.dump(rest)


def patched_files(text):
    """The files a patch's text touches."""
    return set(re.findall(r"^(?:diff --git a/|\+\+\+ b/|--- a/)(\S+)", text, re.M))


def pins_reach(old, new):
    """The cells the pins that moved between two locks reach, or "all": for a
    lock that can't be read, a pin added or removed, and one PIN_CELLS lacks."""
    try:
        old, new = pins.parse(old), pins.parse(new)
    except pins.LockError:
        return "all"
    if not old or set(old) != set(new):
        return "all"
    moved = [name for name in new if old[name] != new[name]]
    if any(name not in PIN_CELLS for name in moved):
        return "all"
    return {cell for name in moved for cell in PIN_CELLS[name]}


def firmware_reach(path, cells, read):
    """What one changed file reaches: None when no cell is built from it, "all",
    or the cells it needs besides the smoke set. `read` gives a changed patch's
    text before and after."""
    def pick(**want):
        return {i for i, c in cells.items()
                if not c.get("optional") and all(c.get(k) == v for k, v in want.items())}

    if matches(path, FIRMWARE_INERT):
        return None
    if matches(path, FIRMWARE_SHARED):
        return set()
    parts = path.split("/")
    in_module = parts[0] == "modules" and path.endswith(".patch")
    if in_module or path.startswith(("patches/micropython/", "patches/circuitpython/")):
        # A patch to a port reaches that port's cells; one to py/, extmod/ and
        # the like is shared code.
        interpreter = "micropython" if in_module else parts[1]
        touched = patched_files(read())
        if not touched:
            return "all"
        ports = {f.split("/")[1] for f in touched if f.startswith("ports/")}
        reach = set()
        for port in ports:
            hit = pick(interpreter=interpreter, port=port)
            if port == "esp32":
                # One cell per chip, a smoke cell where there is one: the
                # port's code builds the same for every board of a chip, and
                # the nightly whole set catches a board that no longer fits.
                first = {}
                for i in sorted(hit, key=lambda i: (i not in SMOKE_CELLS, i)):
                    first.setdefault(cells[i].get("chip"), i)
                hit = set(first.values())
            reach |= hit
        return reach
    if parts[0] == "modules":
        # OpenThread compiles to nothing off the S31.
        return pick(id="mp-s31-zero") if parts[1] == "openthread" else set()
    if path.startswith(("patches/micropython-s31/", "patches/esp-idf6/")):
        return pick(deps="idf6")
    if path.startswith("patches/esp-idf/"):
        return pick(interpreter="micropython", deps="idf")
    if path.startswith("patches/lib-tinyusb/"):
        return pick(interpreter="micropython", port="rp2") | pick(port="stm32")
    if path.startswith("patches/lib-btstack/"):
        return pick(interpreter="micropython", port="rp2")
    if parts[0] == "boards" and len(parts) > 4:
        if parts[1] == "circuitpython":
            return pick(interpreter="circuitpython", port=parts[2], board=parts[3]) or "all"
        cell = FIRMWARE_BOARD_CELLS.get("/".join(parts[:4]) + "/")
        return {cell} if cell else "all"
    if parts[0] == "variants":
        if path == "variants/rp2/board.cmake":
            return pick(interpreter="micropython", port="rp2")
        chip = re.fullmatch(r"variants/esp32/(?:sdkconfig|partitions)\.(esp32\w+?)(?:\.csv)?", path)
        if chip:
            return pick(interpreter="micropython", chip=chip[1]) or "all"
        if len(parts) > 4:
            # WIFI6_DEV_KIT_H2 includes WIFI6_DEV_KIT.
            variant = "WIFI6_DEV_KIT_H2" if parts[3] == "WIFI6_DEV_KIT" else parts[3]
            return pick(interpreter="micropython", port=parts[1], board=parts[2], variant=variant) or "all"
    return "all"


def firmware_scope(files, show_base, show_head):
    """(build, full, only): anything to build, the whole set, or just these cells.

    `show_base` and `show_head` give a path's text on each side ("" if absent).
    The workflow, scripts/pins.py, anything in release_firmware.py besides
    CELLS, a cell added or removed, and a file no rule names build the whole
    set, and so does a DEPENDENCIES.lock change PIN_CELLS can't place. Anything
    else builds the cells it reaches plus SMOKE_CELLS."""
    if FIRMWARE_WORKFLOW in files or FIRMWARE_PINS_READER in files:
        return True, True, []
    cells, rest = cells_of(show_head(FIRMWARE))
    changed, reached = set(), False
    for path in files:
        if path == FIRMWARE:
            old, old_rest = cells_of(show_base(FIRMWARE))
            if old_rest != rest or set(old) != set(cells):
                return True, True, []
            reach = {i for i in cells if old[i] != cells[i] and not cells[i].get("optional")} or None
        elif path == FIRMWARE_LOCK:
            reach = pins_reach(show_base(path), show_head(path))
        else:
            reach = firmware_reach(path, cells, lambda: show_base(path) + show_head(path))
        if reach == "all":
            return True, True, []
        if reach is not None:
            reached, changed = True, changed | reach
    if not reached:
        return False, False, []
    return True, False, sorted(changed | set(SMOKE_CELLS))


def built_already(artifacts, sha, filled=None):
    """Whether main at `sha` has a whole set from its recorded lock: the
    assemble job's `firmware` artifact, which only a set that passed its checks
    gets, from a run that kept no `resolved-locks` artifact (`filled`): a
    Monday or manual run builds from newer pins than main records."""
    skip = {a["workflow_run"]["id"] for a in (filled or {"artifacts": []})["artifacts"]}
    return any(a["workflow_run"]["head_branch"] == "main" and a["workflow_run"]["head_sha"] == sha
               and a["workflow_run"].get("id") not in skip
               for a in artifacts["artifacts"])


# ---- git -------------------------------------------------------------------

def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def changed_files(base, head):
    if not base or re.fullmatch(r"0+", base):
        return None
    try:
        git("cat-file", "-e", base + "^{commit}")
    except subprocess.CalledProcessError:
        try:
            git("fetch", "--no-tags", "--depth=1", "origin", base)
        except subprocess.CalledProcessError:
            return None
    try:
        return git("diff", "--name-only", "--no-renames", base, head).split("\n")[:-1]
    except subprocess.CalledProcessError:
        return None


def show(rev, path):
    """A file's text at `rev` ("HEAD" reads the checkout), "" if it isn't there."""
    if rev == "HEAD":
        return (REPO / path).read_text() if (REPO / path).is_file() else ""
    try:
        return git("show", "%s:%s" % (rev, path))
    except subprocess.CalledProcessError:
        return ""


def emit(values):
    for k, v in values.items():
        print("%s=%s" % (k, v))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            for k, v in values.items():
                f.write("%s=%s\n" % (k, v))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workflow", choices=("circuitpython", "firmware"))
    ap.add_argument("--event", default="")
    ap.add_argument("--base", default="")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--nightly", metavar="SHA")
    ap.add_argument("--artifacts", metavar="JSON")
    ap.add_argument("--filled", metavar="JSON")
    args = ap.parse_args(argv)

    if args.nightly:
        filled = json.loads(Path(args.filled).read_text()) if args.filled else None
        done = built_already(json.loads(Path(args.artifacts).read_text()), args.nightly, filled)
        print("A whole set %s for %s." % ("exists" if done else "is missing", args.nightly))
        emit({"build": str(not done).lower(), "full": str(not done).lower(), "only": ""})
        return 0

    if args.files is not None:
        files = args.files
    elif args.event in ("pull_request", "push"):
        files = changed_files(args.base, args.head)
    else:
        files = None
    if files is None:
        print("Everything runs (event %r, base %r)." % (args.event, args.base))
    else:
        print("Scope: %d changed files." % len(files))

    if args.workflow == "circuitpython":
        jobs = set(CP_JOBS) if files is None else set().union(*(cp_reach(f) for f in files)) if files else set()
        if files:
            for f in files:
                print("  %-60s %s" % (f, ", ".join(sorted(cp_reach(f))) or "-"))
        emit({j: "true" if j in jobs else "false" for j in CP_JOBS})
    else:
        if files is None:
            emit({"build": "true", "full": "true", "only": ""})
        else:
            build, full, only = firmware_scope(
                files, lambda p: show(args.base, p), lambda p: show(args.head, p))
            emit({"build": str(build).lower(), "full": str(full).lower(), "only": ",".join(only)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
