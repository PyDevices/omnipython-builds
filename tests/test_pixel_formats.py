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
    """{name: number} for every `<prefix>NAME = n` or `#define <prefix>NAME n` in a C file.

    pngio, gifio and qrio are checkouts at their DEPENDENCIES.lock pins: a build
    puts them in modules/, and CI checks them out there before this test.
    """
    source = MODULES / path
    if not source.is_file():
        raise FileNotFoundError("%s is missing: check out %s at its DEPENDENCIES.lock commit in modules/, "
                                "or run a build that fetches it" % (source, path.split("/")[0]))
    text = source.read_text()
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
    ("gifio/src/gifio_core.h", "GIFIO_CS_", {}),
    ("qrio/src/qrio_core.h", "QRIO_", {"EVERY_BYTE": "GS8", "EVEN_BYTES": "YUY2", "ODD_BYTES": "UYVY", "MAX_SIDE": "NONE"}),
    ("pixelops/src/ppa_mod.h", "PPA_MOD_", {}),
    ("cameraio/src/mod_cameraio.c", "CAMERAIO_PF_", {"GRAYSCALE": "GS8"}),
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

    def test_callers_name_the_providers_formats(self):
        """cameraio and h264enc pass jpegio's and pixelops' own names, never a number."""
        camera = (MODULES / "cameraio/src/mod_cameraio.c").read_text()
        calls = re.findall(r"jpeg->encode\(([^;]*)\);", camera)
        self.assertTrue(calls, "cameraio makes no jpeg->encode() call")
        for call in calls:
            args = [a.strip() for a in call.split(",")]
            self.assertEqual(args[5], "JPEGIO_FORMAT_RGB565", call)
        for path in ("cameraio/src/mod_cameraio.c", "h264enc/src/mod_h264enc.c"):
            text = (MODULES / path).read_text()
            formats = re.findall(r"\.(?:src|dst)_fmt = ([^;\n]*?),(?:\s|$)", text)
            self.assertTrue(formats, "%s sets no pixelops format" % path)
            for value in formats:
                with self.subTest(path=path, value=value):
                    self.assertIn("PPA_MOD_", value)
                    self.assertNotRegex(value, r"\b\d")


if __name__ == "__main__":
    unittest.main()
