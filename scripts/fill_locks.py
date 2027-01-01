#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Fill both locks from the newest published releases, ahead of a build.

    python3 scripts/fill_locks.py --out resolved-locks

Resolve the Builds lock, then copy the library lock from the OmniPython
release it selects. Write those locks to the output folder for the build,
along with patches that record the updated pins on each default branch.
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


def fill(builds_path, out, fetch=library_text, *, channel="all", canary=False):
    """Write the resolved locks and their patches into `out`; return the moves as (lock, row, repo, old, new).

    The Builds lock follows the newest published releases in the selected channel. An OmniPython
    release builds its library from the tags its own lib-lock names, and the
    drift check insists the Builds lock names the same audiodsp, so for this
    build audiodsp takes the tag that release carries and the build reads that
    lib-lock unmoved. A downgrade or a change between incomparable tags stops
    the fill before it writes output. The default branch's lib-lock moves
    every row, audiodsp included (as a patch to record), so the next OmniPython
    release carries the newer tags and the Builds lock's audiodsp follows it then.
    A canary also follows standalone native module releases and builds the
    frozen audiodsp packages from the same new tag as the C modules. It writes
    only the two locks used by the build.
    """
    old_builds = builds_path.read_text(encoding="utf-8")
    builds = pins.parse(old_builds, builds_path)
    if canary:
        names = list(drift.BUILDS_ROWS)
        names += [pin.name for pin in builds.values()
                  if pin.group == "modules" and pin.tag and pin.name not in names
                  and pin.url.startswith("https://github.com/PyDevices/")]
    else:
        names = [name for name in drift.BUILDS_ROWS if name != "audiodsp"]
    new_builds, moves = move_locks.move_builds(old_builds, builds, names, channel=channel)
    moves = [(pins.LOCK, *move) for move in moves]
    resolved = pins.parse(new_builds, builds_path)
    pyodide = resolved[drift.PYODIDE].ref
    release_tag = resolved["omnipython-lib"].tag
    released = fetch(release_tag)
    if canary:
        library = json.loads(released)
        audiodsp = resolved["audiodsp"]
        for name in drift.AUDIO_ROWS:
            row = library["pinned"][name]
            if row["ref"] != audiodsp.tag:
                moves.append((drift.LIB_LOCK, name, row["repository"], row["ref"], audiodsp.tag))
                row["ref"] = audiodsp.tag
        out.mkdir(parents=True, exist_ok=True)
        (out / pins.LOCK).write_text(new_builds, encoding="utf-8")
        (out / drift.LIB_LOCK).write_text(json.dumps(library, indent=2) + "\n", encoding="utf-8")
        return moves

    carried = carried_audiodsp(released)
    audiodsp = resolved["audiodsp"]
    if audiodsp.tag != carried:
        recorded_version = drift.version(audiodsp.tag or "")
        carried_version = drift.version(carried)
        context = f"OmniPython {release_tag} carries audiodsp {carried}"
        if recorded_version is None or carried_version is None:
            raise drift.AuditError(f"{context}; cannot compare it with the Builds pin {audiodsp.tag}")
        if carried_version < recorded_version:
            raise drift.AuditError(f"{context}, older than the Builds pin {audiodsp.tag}")
        new_builds = set_audiodsp(new_builds, audiodsp, carried)
        moves.append((pins.LOCK, "audiodsp", drift.build_repo(audiodsp), audiodsp.tag, carried))
    # The library lock to build from is the release's own, unmoved: its libbuild refuses an apps or audiodsp
    # tag other than the ones that lock names. The default branch's lock is the one that moves, so the next
    # OmniPython release carries the newer tags.
    old_main = fetch(None)
    new_main, library_moves = move_locks.move_library(old_main, pyodide, channel=channel)
    moves += [(drift.LIB_LOCK, *move) for move in library_moves]
    for text in (released, new_main):
        json.loads(text)
    out.mkdir(parents=True, exist_ok=True)
    (out / pins.LOCK).write_text(new_builds, encoding="utf-8")
    (out / drift.LIB_LOCK).write_text(released, encoding="utf-8")
    (out / "builds-lock.patch").write_text(patch(pins.LOCK, old_builds, new_builds), encoding="utf-8")
    (out / "library-lock.patch").write_text(patch(drift.LIB_LOCK, old_main, new_main), encoding="utf-8")
    return moves


def summary(moves):
    if not moves:
        return "No managed lock rows need updating."
    rows = "\n".join(f"| {lock} | {name} | {old} | {new} |" for lock, name, _repo, old, new in moves)
    return f"| Lock | Row | Was | Filled to |\n|---|---|---|---|\n{rows}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True, help="folder for the resolved locks and their patches")
    parser.add_argument("--builds-lock", type=Path, default=pins.REPO / pins.LOCK)
    parser.add_argument("--channel", choices=drift.CHANNELS, default="all")
    parser.add_argument("--canary", action="store_true", help="fill a module canary without patches to record")
    args = parser.parse_args()
    try:
        moves = fill(args.builds_lock, args.out, channel=args.channel, canary=args.canary)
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
