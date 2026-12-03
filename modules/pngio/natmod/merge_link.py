#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run mpy_ld on one merged object instead of several.

Usage: merge_link.py LD MPY_LD_SCRIPT [mpy_ld arguments ...]

On xtensawin, mpy_ld names a literal that points into a section by the
section's name and offset alone, such as ``.rodata+0x0``, and keeps one GOT
entry per name across every object file. Two files that each refer to the
start of their own ``.rodata`` then share one entry, and one of them reads the
other's data or calls the other's function. Merging the objects first with
``ld -r`` gives every section a single copy, so each name means one place.
"""

import os
import subprocess
import sys


def main(argv):
    ld, mpy_ld, args = argv[0], argv[1], list(argv[2:])
    objects = [a for a in args if a.endswith(".o")]
    if not objects:
        # the qstr scan of the sources, before anything is linked
        return subprocess.run([sys.executable, mpy_ld, *args]).returncode
    out = args[args.index("-o") + 1]
    merged = os.path.join(os.path.dirname(out), "merged.o")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "merge_link.ld")
    subprocess.run([ld, "-r", "--no-relax", "-T", script, "-o", merged, *objects], check=True)
    first = args.index(objects[0])
    rest = [a for a in args if a not in objects]
    rest.insert(first, merged)
    return subprocess.run([sys.executable, mpy_ld, *rest]).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
