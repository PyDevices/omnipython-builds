# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Every module that takes pixels numbers its formats as docs/reference/pixel-formats.md says."""

import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MODULES = HERE / "modules"


def table():
    """{name: number} from the page's table."""
    text = (HERE / "docs/reference/pixel-formats.md").read_text()
    rows = re.findall(r"^\| (\d+) \| `(\w+)` \|", text, re.M)
    assert rows, "no rows in pixel-formats.md"
    return {name: int(num) for num, name in rows}


def c_values(path, pattern):
    """{name: number} for every `<prefix>NAME = n` or `#define <prefix>NAME n` in a C file."""
    text = (MODULES / path).read_text()
    found = {}
    for m in re.finditer(r"(?:#define\s+%s(\w+)\s+(\d+)\b)|(?:\b%s(\w+)\s*=\s*(\d+)\s*,)" % (pattern, pattern), text):
        name = m.group(1) or m.group(3)
        num = m.group(2) or m.group(4)
        found[name] = int(num)
    return found


# Where each module keeps its numbers, and the prefix its names carry. Names
# the shared table doesn't have (cameraio's GRAYSCALE, JPEGIO_FORMAT_*) are
# mapped onto the table's.
SOURCES = [
    ("pngio/src/pngio_core.h", "PNGIO_", {}),
    ("jpegio/src/jpegio.h", "JPEGIO_FORMAT_", {}),
    ("pixelops/src/ppa_mod.h", "PPA_MOD_", {}),
    ("cameraio/src/mod_cameraio.c", "CAMERAIO_PF_", {"GRAYSCALE": "GS8"}),
    ("cameraio/src/mod_cameraio.c", "CAMERAIO_PPA_", {}),
    ("cameraio/src/mod_cameraio.c", "CAMERAIO_JPEGIO_", {}),
    ("h264enc/src/mod_h264enc.c", "H264ENC_PPA_", {}),
]


class PixelFormats(unittest.TestCase):
    def test_framebuf_numbers(self):
        """The table's first seven are framebuf's own."""
        want = {"MONO_VLSB": 0, "RGB565": 1, "GS4_HMSB": 2, "MONO_HLSB": 3,
                "MONO_HMSB": 4, "GS2_HMSB": 5, "GS8": 6}
        got = table()
        self.assertEqual({k: got[k] for k in want}, want)

    def test_extensions_leave_room(self):
        """Our formats start at 16, clear of framebuf's."""
        for name, num in table().items():
            self.assertTrue(num <= 6 or num >= 16, name)

    def test_numbers_are_unique(self):
        nums = list(table().values())
        self.assertEqual(len(nums), len(set(nums)))

    def test_each_module_uses_the_table(self):
        shared = table()
        for path, prefix, aliases in SOURCES:
            values = c_values(path, prefix)
            self.assertTrue(values, "%s: no %s values found" % (path, prefix))
            for name, num in values.items():
                key = aliases.get(name, name)
                if key == "NONE":
                    continue
                with self.subTest(path=path, name=prefix + name):
                    self.assertIn(key, shared, "%s%s is not in pixel-formats.md" % (prefix, name))
                    self.assertEqual(num, shared[key])

    def test_no_bare_format_numbers_at_jpegio_calls(self):
        """cameraio hands jpegio_encode a named format, not a bare number."""
        text = (MODULES / "cameraio/src/mod_cameraio.c").read_text()
        for call in re.findall(r"jpegio_encode\(([^;]*)\);", text):
            if "const void *pixels" in call:
                continue
            args = [a.strip() for a in call.split(",")]
            self.assertEqual(args[5], "CAMERAIO_JPEGIO_RGB565", call)


if __name__ == "__main__":
    unittest.main()
