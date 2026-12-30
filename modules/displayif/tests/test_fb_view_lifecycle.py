# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Verify framebuffer backends invalidate borrowed views before freeing buffers.

A native framebuffer that hands out ``mp_obj_new_bytearray_by_ref`` views from
``framebuffers()`` (e.g. ``mipidsi.Display``, ``dotclockframebuffer``) shares
raw panel memory with direct painters such as LVGL DIRECT. When the display is
deinited or replaced by a new constructor, its ``*_deinit_internal`` must
detach every borrowed view before freeing the panel or backing buffer so no
retained Python reference (or LVGL guard) keeps seeing a live non-empty buffer.
"""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
DISPLAYIF = TESTS.parent
PORTS = DISPLAYIF / "src" / "ports"


def _extract_function(source: str, name: str) -> str:
    match = re.search(rf"static\s+void\s+{re.escape(name)}\s*\([^)]*\)\s*\{{", source)
    if not match:
        raise AssertionError(f"function {name} not found")
    start = match.end() - 1
    depth = 0
    for idx in range(start, len(source)):
        ch = source[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[match.start() : idx + 1]
    raise AssertionError(f"unterminated function {name}")


class TestFramebufferViewLifecycle(unittest.TestCase):
    def test_c_helper_detaches_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test_fb_view_invalidation"
            cmd = [
                "cc",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                str(DISPLAYIF / "src" / "include"),
                "-o",
                str(exe),
                str(TESTS / "test_fb_view_invalidation.c"),
            ]
            build = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            self.assertEqual(
                build.returncode,
                0,
                f"compile failed:\n{build.stdout}{build.stderr}",
            )
            run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
            self.assertEqual(
                run.returncode,
                0,
                f"helper test failed:\n{run.stdout}{run.stderr}",
            )

    def test_every_framebuffers_backend_invalidates_views_before_freeing(self):
        backends = [
            (
                PORTS / "esp32" / "mod_mipidsi.c",
                "mipidsi_display_deinit_internal",
                ("esp_lcd_panel_del", "heap_caps_free"),
            ),
            (
                PORTS / "esp32" / "mod_dotclockframebuffer.c",
                "dotclockframebuffer_deinit_internal",
                ("esp_lcd_panel_del", "heap_caps_free"),
            ),
            (
                PORTS / "mimxrt" / "mod_dotclockframebuffer_elcdif.c",
                "dotclockframebuffer_deinit_internal",
                ("m_free",),
            ),
        ]
        # Catch any new port backend that adds framebuffers() with bytearray_by_ref.
        discovered = {
            path
            for path in PORTS.rglob("*.c")
            if "mp_obj_new_bytearray_by_ref" in path.read_text(encoding="utf-8")
            and "MP_QSTR_framebuffers" in path.read_text(encoding="utf-8")
        }
        self.assertEqual(discovered, {path for path, _, _ in backends})

        for path, fn_name, free_calls in backends:
            source = path.read_text(encoding="utf-8")
            body = _extract_function(source, fn_name)
            inv_pos = body.find("displayif_invalidate_fb_views(")
            self.assertNotEqual(
                inv_pos,
                -1,
                f"{path.name}:{fn_name} must call displayif_invalidate_fb_views()",
            )
            for free_call in free_calls:
                free_pos = body.find(free_call)
                self.assertNotEqual(free_pos, -1, f"{free_call} missing in {path.name}:{fn_name}")
                self.assertLess(
                    inv_pos,
                    free_pos,
                    f"{path.name}:{fn_name} must invalidate views before {free_call}",
                )


if __name__ == "__main__":
    unittest.main()
