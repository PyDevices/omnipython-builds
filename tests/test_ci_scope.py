# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""scripts/ci_scope.py: which jobs of the firmware workflows a change can reach."""

import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "scripts"))
import ci_scope  # noqa: E402

SOURCE = (HERE / ci_scope.FIRMWARE).read_text()


def with_cell(source, cell_id, old, new):
    """The script's text with one cell's field changed."""
    start = source.index('id="%s"' % cell_id)
    end = source.index("dict(id=", start) if "dict(id=" in source[start:] else len(source)
    block = source[start:end]
    assert old in block, (cell_id, old)
    return source[:start] + block.replace(old, new, 1) + source[end:]


class CircuitPythonJobs(unittest.TestCase):
    def reach(self, *files):
        return set().union(*(ci_scope.cp_reach(f) for f in files))

    def test_c_sources_and_headers_reach_the_p4_release_build(self):
        for path in ("modules/tsmux/src/tsmux_core.c", "modules/tsmux/src/tsmux_core.h",
                     "modules/castio/src/mod_castio.c", "modules/module_api.h",
                     "modules/audioif/src/audiopump_api.h", "modules/tsmux/micropython.mk"):
            with self.subTest(path=path):
                self.assertIn("p4", self.reach(path))
        for path in ("modules/tsmux/tests/test_tsmux.py", "modules/tsmux/README.md",
                     "modules/tsmux/examples/demo.py", "modules/tsmux/tests/helper.c"):
            with self.subTest(path=path):
                self.assertNotIn("p4", self.reach(path))

    def test_p4_scope_is_connected_to_the_workflow(self):
        workflow = (HERE / ci_scope.CP_WORKFLOW).read_text()
        self.assertEqual(workflow.count("- 'modules/**'"), 2)
        self.assertIn("p4: ${{ steps.scope.outputs.p4 }}", workflow)
        self.assertIn("if: needs.scope.outputs.p4 == 'true'", workflow)
        self.assertIn("python3 scripts/release_firmware.py build cp-p4-devkit out", workflow)
        gate = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        self.assertIn("test_ci_scope", gate)

    def test_a_module_reaches_the_jobs_that_build_it(self):
        self.assertEqual(self.reach("modules/pngio/src/pngio.c"), {"unix_modules", "p4"})
        self.assertEqual(self.reach("modules/usbhost/src/host.c"), {"unix_modules", "usbhost", "p4"})

    def test_the_function_table_headers_and_their_test_reach_the_module_build(self):
        for path in ("modules/module_api.h", "modules/module_api_head.h",
                     "modules/audioif/src/audiopump_api.h", "tests/module_api/test_lookup.py"):
            self.assertEqual(self.reach(path), {"unix_modules"} if path.startswith("tests/") else {"unix_modules", "p4"}, path)

    def test_circuitpython_probe_reaches_unix(self):
        self.assertEqual(self.reach("tests/circuitpython/audiocore_into_probe.py"), {"unix"})

    def test_other_module_c_sources_reach_the_p4_build(self):
        self.assertEqual(self.reach("modules/audioif/src/audioif.c", "modules/tflite/src/a.c"), {"p4"})

    def test_docs_examples_and_the_other_interpreters_patches_reach_none(self):
        self.assertEqual(self.reach("modules/pngio/README.md", "modules/mdns/examples/a.py",
                                    "modules/displayif/docs/x.md", "patches/micropython/0001-x.patch",
                                    "patches/tinyusb/0001-x.patch", "variants/LCD_7/x.cmake",
                                    "docs/a.md", "tests/test_release_firmware.py"), set())

    def test_usbhost_tests_do_not_build_the_p4_image(self):
        self.assertEqual(self.reach("modules/usbhost/tests/test_a.py"), {"unix_modules"})

    def test_the_pins_the_builder_and_circuitpythons_patches_reach_all(self):
        everything = set(ci_scope.CP_JOBS)
        for path in ("build.py", "build_mp.py", "build_micropython.py", "build_circuitpython.py"):
            self.assertIn(path, ci_scope.CP_COMMON)
            self.assertEqual(self.reach(path), everything, path)
        for path in ("DEPENDENCIES.lock", "scripts/pins.py", "patches/circuitpython/0001-x.patch",
                     "modules/library.py", "modules/manifest.py", "a_path_no_rule_names.txt"):
            self.assertEqual(self.reach(path), everything, path)

    def test_the_workflow_reaches_all_and_another_workflow_none(self):
        self.assertEqual(self.reach(".github/workflows/circuitpython.yml"), set(ci_scope.CP_JOBS))
        self.assertEqual(self.reach(".github/workflows/jpegio.yml"), set())


class FirmwareCells(unittest.TestCase):
    def scope(self, files, head=SOURCE, base=SOURCE):
        return ci_scope.firmware_scope(files, lambda: base, lambda: head)

    def test_the_cells_parse(self):
        cells, rest = ci_scope.cells_of(SOURCE)
        self.assertEqual(len(cells), 31)
        self.assertIn("cp-twatch", cells)
        self.assertTrue(rest)

    def test_the_stager_and_the_tests_build_nothing(self):
        self.assertEqual(self.scope(["scripts/stage_firmware_page.py", "tests/test_stage_firmware_page.py",
                                     "tests/test_release_firmware.py"]), (False, False, []))

    def test_the_workflow_builds_the_whole_set(self):
        self.assertEqual(self.scope([ci_scope.FIRMWARE_WORKFLOW]), (True, True, []))

    def test_a_pin_builds_the_whole_set(self):
        self.assertEqual(self.scope(["DEPENDENCIES.lock"]), (True, True, []))
        self.assertEqual(self.scope(["scripts/pins.py"]), (True, True, []))

    def test_either_build_entry_point_builds_the_giga_and_pico_plus_2_w(self):
        self.assertEqual(self.scope(["scripts/rp2_uf2.py"]), (True, False, ["mp-pico-plus2-w"]))
        head = with_cell(SOURCE, "mp-s3-lcd43", 'flash="8MB"', 'flash="16MB"')
        for path in ("build.py", "build_mp.py", "build_micropython.py", "build_circuitpython.py"):
            self.assertEqual(self.scope([path]), (True, False, ["mp-giga-shield", "mp-pico-plus2-w"]), path)
            self.assertEqual(self.scope([path, ci_scope.FIRMWARE], head),
                             (True, False, ["mp-giga-shield", "mp-pico-plus2-w", "mp-s3-lcd43"]), path)

    def test_one_cells_row_builds_that_cell(self):
        head = with_cell(SOURCE, "mp-s3-lcd43", 'flash="8MB"', 'flash="16MB"')
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (True, False, ["mp-s3-lcd43"]))

    def test_product_board_files_build_their_release_cells(self):
        root = "boards/micropython/"
        workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        paths = []
        for folder, cell in (
            ("esp32/ADAFRUIT_QTPY_ESP32_PICO", "mp-esp32-pico"),
            ("esp32/AI_THINKER_ESP32_AUDIO_KIT", "mp-esp32-audiokit"),
            ("esp32/ESPRESSIF_ESP32_P4X_EYE", "mp-p4-eye"),
            ("esp32/LILYGO_T_EMBED_S3", "mp-s3-tembed"),
            ("esp32/WAVESHARE_ESP32_P4_WIFI6_DEV_KIT", "mp-p4-devkit"),
            ("esp32/WAVESHARE_ESP32_P4_WIFI6_TOUCH_LCD_4B_PRE_REV3", "mp-p4-panel"),
            ("esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_4_3", "mp-s3-lcd43"),
            ("esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_7", "mp-s3-lcd7"),
            ("rp2/PIMORONI_PICO_PLUS2_W", "mp-pico-plus2-w"),
        ):
            path = f"{root}{folder}/mpconfigboard.cmake"
            with self.subTest(cell=cell):
                self.assertIn(f"'{root}{folder}/**'", workflow)
                self.assertEqual(self.scope([path]), (True, False, [cell]))
            paths.append(path)
        self.assertEqual(self.scope(paths), (True, False, [
            "mp-esp32-audiokit", "mp-esp32-pico", "mp-p4-devkit", "mp-p4-eye",
            "mp-p4-panel", "mp-pico-plus2-w", "mp-s3-lcd43", "mp-s3-lcd7", "mp-s3-tembed",
        ]))
        self.assertEqual(self.scope([f"{root}esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_4_3C/mpconfigboard.cmake"]),
                         (False, False, []))

    def test_two_rows_build_two_cells(self):
        head = with_cell(SOURCE, "mp-s3-lcd43", 'flash="8MB"', 'flash="16MB"')
        head = with_cell(head, "cp-twatch", 'flash="16MB"', 'flash="8MB"')
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (True, False, ["cp-twatch", "mp-s3-lcd43"]))

    def test_giga_board_folder_builds_the_shield_cell(self):
        root = "boards/micropython/stm32/ARDUINO_GIGA_DISPLAY_SHIELD/"
        workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        self.assertIn(f"'{root}**'", workflow)
        self.assertEqual(self.scope([f"{root}pins.csv", f"{root}stm32h747.ld"]),
                         (True, False, ["mp-giga-shield"]))

    def test_code_outside_cells_builds_the_whole_set(self):
        head = SOURCE.replace("class Failed(Exception):", "MORE = 1\n\n\nclass Failed(Exception):", 1)
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (True, True, []))

    def test_a_cell_added_or_removed_builds_the_whole_set(self):
        head = re.sub(r'    dict\(id="cp-twatch".*?kind="espressif", deps="cp-esp"\),\n', "", SOURCE, flags=re.S)
        self.assertNotEqual(head, SOURCE)
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (True, True, []))

    def test_an_off_by_default_cell_builds_nothing(self):
        head = with_cell(SOURCE, "mp-pico2", 'flash="4MB"', 'flash="8MB"')
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (False, False, []))


if __name__ == "__main__":
    unittest.main()
