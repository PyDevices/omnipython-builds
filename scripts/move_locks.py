#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Move managed lock rows to the newest release in the selected channel.

    python3 scripts/move_locks.py --library-lock ../omnipython/lib-lock.json
    python3 scripts/move_locks.py                  # this repository's DEPENDENCIES.lock

Each run rewrites only the values that change. A library row's `ref` becomes
the newest tag whose uploads and PyPI files are all there; a Builds row gets
that tag and the commit the tag names. A row already at the newest release, or
ahead of it, is left alone. Nothing is written with --dry-run.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import check_lock_drift as drift
import pins


def newest(repo, pinned, pyodide, channel):
    """The release a row should move to, or None when it already has it or is ahead."""
    if not pinned:
        raise drift.AuditError(f"{repo}: missing release tag")
    old = drift.version(pinned)
    if old is None:
        return None
    latest, _ = drift.newest_release(repo, pyodide, channel)
    if latest is None:
        raise drift.AuditError(f"{repo} has no eligible published release in the {channel} channel")
    return latest if old < drift.version(latest) else None


def move_library(text, pyodide, names=drift.LIBRARY_ROWS, *, channel="all"):
    """Return (new text, [(row, repo, old, new)]) for a lib-lock.json, moving only the rows in `names`."""
    rows = json.loads(text)["pinned"]
    changes = []
    for name in names:
        repo, old = rows[name]["repository"], rows[name]["ref"]
        new = newest(repo, old, pyodide, channel)
        if new is None:
            continue
        row = re.compile(rf'("{re.escape(name)}"\s*:\s*\{{[^{{}}]*?"ref"\s*:\s*"){re.escape(old)}(")')
        text, count = row.subn(lambda m: m.group(1) + new + m.group(2), text)
        if count != 1:
            raise drift.AuditError(f"lib-lock.json: found {count} places to move {name} from {old}, expected 1")
        changes.append((name, repo, old, new))
    return text, changes


def move_builds(text, builds, names=drift.BUILDS_ROWS, *, channel="all"):
    """Return (new text, [(row, repo, old, new)]) for DEPENDENCIES.lock, moving each commit with its tag."""
    changes = []
    pyodide = builds[drift.PYODIDE].ref
    for name in names:
        pin = builds[name]
        repo = drift.build_repo(pin)
        new = newest(repo, pin.tag, pyodide, channel)
        if new is None:
            continue
        commit = drift.tag_commit(repo, new)
        line = re.compile(rf"^({re.escape(name)}\s+\S+\s+){pin.ref}(\s*#\s*tag\s+){re.escape(pin.tag)}(\s*)$", re.M)
        text, count = line.subn(lambda m: m.group(1) + commit + m.group(2) + new + m.group(3), text)
        if count != 1:
            raise drift.AuditError(f"{pins.LOCK}: found {count} lines to move {name}, expected 1")
        changes.append((name, repo, pin.tag, new))
    return text, changes


def run(path, move, dry_run):
    raw = path.read_bytes().decode("utf-8")
    text, changes = move(raw)
    for name, repo, old, new in changes:
        print(f"{path.name} {name}: {repo} {old} -> {new}")
    if not changes:
        print(f"{path.name}: no managed rows need updating")
    elif not dry_run:
        path.write_bytes(text.encode("utf-8"))
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--builds-lock", type=Path, help="DEPENDENCIES.lock to move (default: this repository's)")
    parser.add_argument("--library-lock", type=Path, help="OmniPython's lib-lock.json to move")
    parser.add_argument("--dry-run", action="store_true", help="print the changes and write nothing")
    parser.add_argument("--channel", choices=drift.CHANNELS, default="all")
    args = parser.parse_args()
    # Naming only the library lock moves only it; the Builds lock still says which Pyodide to check wheels for.
    builds_path = args.builds_lock or pins.REPO / pins.LOCK
    try:
        builds = pins.parse(builds_path.read_text(encoding="utf-8"), builds_path)
        if args.library_lock:
            run(args.library_lock, lambda text: move_library(text, builds[drift.PYODIDE].ref, channel=args.channel), args.dry_run)
        if args.builds_lock or not args.library_lock:
            run(builds_path, lambda text: move_builds(text, builds, channel=args.channel), args.dry_run)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"Lock move could not complete: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
