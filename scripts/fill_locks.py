#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Fill both locks from the newest published releases, ahead of a build.

    python3 scripts/fill_locks.py --out resolved-locks

Moves DEPENDENCIES.lock in this checkout (move_locks.py's rules), then reads
OmniPython's lib-lock.json at the `omnipython-lib` release it now names and
moves that too. The output folder gets both resolved files and one patch for
each, which a later step applies to the repository's main to record what the
build used. The build then runs from the resolved files, so the drift check
afterwards agrees by construction.
"""

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import check_lock_drift as drift
import move_locks
import pins


def library_text(ref=None):
    """OmniPython's lib-lock.json as written at `ref` (its default branch when empty)."""
    path = f"repos/{drift.LIBRARY}/contents/{quote(drift.LIB_LOCK)}" + (f"?ref={quote(ref)}" if ref else "")
    result = subprocess.run(["gh", "api", "--method", "GET", "-H", "Accept: application/vnd.github.raw+json", path],
                            capture_output=True, text=True, timeout=90)
    if result.returncode:
        raise drift.AuditError(f"GitHub {path}: {result.stderr.strip()}")
    return result.stdout


def patch(name, old, new):
    """A patch that `git apply` takes at the root of the repository that holds `name`; empty if nothing changed."""
    if old == new:
        return ""
    lines = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                 f"a/{name}", f"b/{name}")
    return f"diff --git a/{name} b/{name}\n" + "".join(lines)


def carried_audiodsp(library_text_at_release):
    """The audiodsp tag an OmniPython release's lib-lock carries, which its frozen library was built with."""
    rows = json.loads(library_text_at_release)["pinned"]
    tags = {rows[name]["ref"] for name in drift.AUDIO_ROWS}
    if len(tags) != 1:
        raise drift.AuditError(f"{drift.LIB_LOCK}: audiocomponent and audiovorbis pin different audiodsp tags {sorted(tags)}")
    return tags.pop()


def set_audiodsp(text, pin, tag):
    """Put audiodsp's row on `tag` and the commit that tag names."""
    commit = drift.tag_commit(drift.build_repo(pin), tag)
    line = re.compile(rf"^(audiodsp\s+\S+\s+){pin.ref}(\s*#\s*tag\s+){re.escape(pin.tag)}(\s*)$", re.M)
    text, count = line.subn(lambda m: m.group(1) + commit + m.group(2) + tag + m.group(3), text)
    if count != 1:
        raise drift.AuditError(f"{pins.LOCK}: found {count} lines to move audiodsp, expected 1")
    return text


def fill(builds_path, out, fetch=library_text):
    """Write the resolved locks and their patches into `out`; return the moves as (lock, row, repo, old, new).

    The Builds lock follows the newest published releases, except audiodsp. An
    OmniPython release builds its library from the tags its own lib-lock names,
    and the drift check insists the Builds lock names the same audiodsp, so
    audiodsp takes the tag that release carries, and the build reads that
    lib-lock unmoved. The default branch's lib-lock is the one that moves (as a
    patch to record), so the next OmniPython release carries the newer tags.
    """
    out.mkdir(parents=True, exist_ok=True)
    old_builds = builds_path.read_text(encoding="utf-8")
    builds = pins.parse(old_builds, builds_path)
    new_builds, moves = move_locks.move_builds(old_builds, builds, names=[n for n in drift.BUILDS_ROWS if n != "audiodsp"])
    moves = [(pins.LOCK, *move) for move in moves]
    resolved = pins.parse(new_builds, builds_path)
    pyodide = resolved[drift.PYODIDE].ref
    free = [name for name in drift.LIBRARY_ROWS if name not in drift.AUDIO_ROWS]
    released = fetch(resolved["omnipython-lib"].tag)
    carried = carried_audiodsp(released)
    audiodsp = resolved["audiodsp"]
    if audiodsp.tag != carried:
        new_builds = set_audiodsp(new_builds, audiodsp, carried)
        moves.append((pins.LOCK, "audiodsp", drift.build_repo(audiodsp), audiodsp.tag, carried))
    # The library lock to build from is the release's own, unmoved: its libbuild refuses an apps or audiodsp
    # tag other than the ones that lock names. The default branch's lock is the one that moves, so the next
    # OmniPython release carries the newer tags.
    old_main = fetch(None)
    new_main, library_moves = move_locks.move_library(old_main, pyodide, free)
    moves += [(drift.LIB_LOCK, *move) for move in library_moves]
    json.loads(released), json.loads(new_main)
    (out / pins.LOCK).write_text(new_builds, encoding="utf-8")
    (out / drift.LIB_LOCK).write_text(released, encoding="utf-8")
    (out / "builds-lock.patch").write_text(patch(pins.LOCK, old_builds, new_builds), encoding="utf-8")
    (out / "library-lock.patch").write_text(patch(drift.LIB_LOCK, old_main, new_main), encoding="utf-8")
    return moves


def summary(moves):
    if not moves:
        return "Every lock row was already at the newest published release."
    rows = "\n".join(f"| {lock} | {name} | {old} | {new} |" for lock, name, _repo, old, new in moves)
    return f"| Lock | Row | Was | Filled to |\n|---|---|---|---|\n{rows}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True, help="folder for the resolved locks and their patches")
    parser.add_argument("--builds-lock", type=Path, default=pins.REPO / pins.LOCK)
    args = parser.parse_args()
    try:
        moves = fill(args.builds_lock, args.out)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired, drift.AuditError) as error:
        print(f"Lock fill could not complete: {error}", file=sys.stderr)
        return 1
    text = summary(moves)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(f"### Locks filled from the newest published releases\n\n{text}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
