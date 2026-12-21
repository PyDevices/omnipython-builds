# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Write the QR codes test_qrio.py decodes into the test, between its markers.

    python3 make_fixtures.py

Needs segno (``pip install segno``). Each code is stored as its modules, one
hex string a row, so the test draws it at any scale, turned, mirrored or
noisy, in every pixel format, with nothing to copy to a board but the test.
The expected payloads sit beside them: the test never asks quirc what it
should have found.
"""

import re
from pathlib import Path

import segno

TEST = Path(__file__).with_name("test_qrio.py")
BEGIN = "# --- fixtures begin (make_fixtures.py writes this) ---\n"
END = "# --- fixtures end ---\n"

LONG = bytes((i * 7 + 3) % 26 + 65 for i in range(420))
# The two largest codes the tests prove, at error level L (the README's tested
# range): version 24 with a short payload, and version 17 with a longer one.
SPARSE = bytes((i * 11 + 5) % 26 + 65 for i in range(100))
DENSE = bytes((i * 11 + 5) % 26 + 65 for i in range(600))
CASES = [
    # name, payload, segno options, the encoding data_type should name
    ("numeric", b"0123456789012345", dict(mode="numeric"), None),
    ("alphanumeric", b"HELLO WORLD 123 $%*+-./:", dict(mode="alphanumeric"), None),
    ("url", b"https://example.com/a?b=c&d=e", dict(mode="byte", eci=False), None),
    ("wifi", b"WIFI:T:WPA;S:Bench Net;P:pa55w0rd!;;", dict(mode="byte", eci=False), None),
    ("utf8", "héllo ✓ 日本".encode("utf-8"), dict(mode="byte", encoding="utf-8", eci=True), "utf-8"),
    ("iso8859_2", "Zażółć gęślą jaźń".encode("iso-8859-2"), dict(mode="byte", encoding="iso-8859-2", eci=True), "iso_8859-2"),
    ("binary", bytes(range(0, 48)) + bytes(range(200, 256)), dict(mode="byte", encoding="iso-8859-1", eci=False), None),
    ("limit_v24", SPARSE, dict(mode="byte", version=24, error="l", eci=False), None),
    ("limit_v17", DENSE, dict(mode="byte", version=17, error="l", eci=False), None),
    ("long", LONG, dict(mode="byte", error="l", eci=False), None),
]


def rows_of(code):
    out = []
    for row in code.matrix:
        bits = "".join("1" if b else "0" for b in row)
        out.append("%0*x" % ((len(bits) + 3) // 4, int(bits, 2)))
    return out


def main():
    lines = [BEGIN, "FIXTURES = [\n"]
    for name, payload, opts, eci in CASES:
        opts = dict(opts)
        data = payload
        if opts.get("eci"):
            data = payload.decode(opts["encoding"])
        elif opts.get("mode") in ("numeric", "alphanumeric"):
            data = payload.decode("ascii")
        code = segno.make(data, micro=False, boost_error=False, **opts)
        rows = rows_of(code)
        lines.append("    (%r, %r, %r, %d, [\n" % (name, payload, eci, len(code.matrix)))
        for r in rows:
            lines.append("        %r,\n" % r)
        lines.append("    ]),\n")
    lines.append("]\n")
    lines.append(END)
    text = TEST.read_text()
    new = re.sub(re.escape(BEGIN) + ".*?" + re.escape(END), lambda m: "".join(lines), text, flags=re.S)
    TEST.write_text(new)
    print("wrote %d codes" % len(CASES))


main()
