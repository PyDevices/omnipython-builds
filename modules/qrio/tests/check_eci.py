# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check that data_type names an encoding the way CircuitPython spells it.

    python3 check_eci.py
    micropython check_eci.py
    circuitpython check_eci.py

Runs on CPython, MicroPython and OmniPython's CircuitPython build. It draws
the UTF-8 and ISO 8859-2 fixtures from test_qrio.py.
"""

import sys

import qrio

BEGIN = "# --- fixtures begin"
END = "# --- fixtures end ---"
WANT = {"utf8": "utf-8", "iso8859_2": "iso_8859-2"}
SCALE = 4
QUIET = 4

here = sys.argv[0].rpartition("/")[0] or "."
with open(here + "/test_qrio.py") as f:
    text = f.read()
block = text[text.index(BEGIN):text.index(END)]
block = block[block.index("\n") + 1:]
names = {}
exec(block, names)

found = 0
for name, payload, eci, size, rows in names["FIXTURES"]:
    if name not in WANT:
        continue
    side = (size + 2 * QUIET) * SCALE
    grey = bytearray(b"\xe6" * (side * side))
    for y, row in enumerate(rows):
        value = int(row, 16)
        for x in range(size):
            if (value >> (size - 1 - x)) & 1:
                for dy in range(SCALE):
                    start = ((QUIET + y) * SCALE + dy) * side + (QUIET + x) * SCALE
                    grey[start:start + SCALE] = bytes([25]) * SCALE
    codes = qrio.QRDecoder(side, side).decode(bytes(grey))
    assert len(codes) == 1, "%s: found %r" % (name, codes)
    assert codes[0].payload == payload, "%s: payload %r" % (name, codes[0].payload)
    assert codes[0].data_type == WANT[name], "%s: data_type %r, not %r" % (name, codes[0].data_type, WANT[name])
    print(name, "->", codes[0].data_type)
    found += 1
assert found == len(WANT), "fixtures missing"
