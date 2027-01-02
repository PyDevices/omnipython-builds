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
        for path in ("modules/castio/src/castio_hls.c", "modules/castio/src/castio_ext.h",
                     "modules/castio/src/mod_castio.c", "modules/audioif/src/audiopump_api.h", "modules/castio/micropython.mk"):
            with self.subTest(path=path):
                self.assertIn("p4", self.reach(path))
        for path in ("modules/castio/tests/check_castio_hls.py", "modules/castio/README.md",
                     "modules/castio/examples/demo.py", "modules/castio/tests/helper.c"):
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
        self.assertEqual(self.reach("modules/castio/src/mod_castio.c"), {"unix_modules", "p4"})
        self.assertEqual(self.reach("modules/usbhost/src/host.c"), {"unix_modules", "usbhost", "p4"})

    def test_the_function_table_headers_and_their_test_reach_the_module_build(self):
        for path in ("modules/audioif/src/audiopump_api.h", "tests/module_api/test_lookup.py"):
            self.assertEqual(self.reach(path), {"unix_modules"} if path.startswith("tests/") else {"unix_modules", "p4"}, path)
        # module_api.h itself comes from the kit's pin.
        self.assertLessEqual({"unix_modules", "p4"}, self.reach("DEPENDENCIES.lock"))

    def test_circuitpython_probe_reaches_unix(self):
        self.assertEqual(self.reach("tests/circuitpython/audiocore_into_probe.py"), {"unix"})

    def test_other_module_c_sources_reach_the_p4_build(self):
        self.assertEqual(self.reach("modules/audioif/src/audioif.c", "modules/tflite/src/a.c"), {"p4"})

    def test_docs_examples_and_the_other_interpreters_patches_reach_none(self):
        self.assertEqual(self.reach("modules/castio/README.md", "modules/mdns/examples/a.py",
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
        self.assertEqual(self.reach(".github/workflows/castio.yml"), set())


class FirmwareCells(unittest.TestCase):
    def scope(self, files, head=SOURCE, base=SOURCE, patches=None):
        def show(source):
            return lambda path: source if path == ci_scope.FIRMWARE else (patches or {}).get(path, "")
        return ci_scope.firmware_scope(files, show(base), show(head))

    def assert_cells(self, files, *cells, **kw):
        """The change builds these cells and the smoke set."""
        self.assertEqual(self.scope(files, **kw), (True, False, sorted(set(cells) | set(ci_scope.SMOKE_CELLS))), files)

    def assert_exact(self, files, *cells, **kw):
        """The change builds these cells and nothing else."""
        self.assertEqual(self.scope(files, **kw), (True, False, sorted(set(cells))), files)

    def whole(self, files, **kw):
        self.assertEqual(self.scope(files, **kw), (True, True, []), files)

    def test_the_cells_parse(self):
        cells, rest = ci_scope.cells_of(SOURCE)
        self.assertEqual(len(cells), 34)
        self.assertIn("cp-twatch", cells)
        self.assertTrue(rest)
        self.assertEqual(set(ci_scope.SMOKE_CELLS) - set(cells), set())

    def test_the_smoke_set_has_every_port(self):
        cells = ci_scope.cells_of(SOURCE)[0]
        smoke = {(cells[i]["interpreter"], cells[i]["port"]) for i in ci_scope.SMOKE_CELLS}
        self.assertEqual(smoke, {(c["interpreter"], c["port"]) for c in cells.values()})

    def test_docs_tests_and_other_builds_build_nothing(self):
        self.assertEqual(self.scope(["scripts/stage_firmware_page.py", "tests/test_release_firmware.py",
                                     "README.md", "modules/castio/tests/test_a.py", "natmod/natmod.mk",
                                     "variants/unix/omnipython/manifest.py", ".github/workflows/castio.yml",
                                     "boards/micropython/esp32/WAVESHARE_ESP32_S3_TOUCH_LCD_7/README.md"]), (False, False, []))

    def test_the_workflow_and_the_pin_reader_build_the_whole_set(self):
        for path in (ci_scope.FIRMWARE_WORKFLOW, "scripts/pins.py"):
            self.whole([path])
            self.whole([path, "DEPENDENCIES.lock"])

    def test_a_path_no_rule_names_builds_the_whole_set(self):
        for path in ("a_new_file.txt", "scripts/new_tool.py", "patches/new-component/0001-x.patch",
                     "boards/micropython/esp32/A_NEW_BOARD/pins.csv",
                     "boards/circuitpython/espressif/a_new_board/pins.c",
                     "variants/esp32/sdkconfig.coredump"):
            self.whole([path])

    def test_shared_code_builds_the_smoke_set(self):
        for path in ("build.py", "build_mp.py", "micropython.cmake",
                     "modules/manifest.py", "lib-overrides/mip/__init__.py", "scripts/rp2_uf2.py"):
            self.assert_cells([path])

    def test_a_module_builds_the_cells_that_include_it(self):
        cells = ci_scope.cells_of(SOURCE)[0]
        # mdns: one cell per chip family that includes it, using an rp2040 cell
        # that actually builds mdns (not mp-pico) and leaving out stm32.
        self.assert_exact(
            ["modules/mdns/src/mdns_lwip.c"],
            "mp-esp32-spiram-8mb", "mp-feather-rp2040", "mp-p4-devkit", "mp-pico-plus2-w",
            "mp-s3", "mp-s31-box", "mp-xiao-c5",
        )
        self.assert_exact(["modules/openthread/a.c"], "mp-s31-box")
        self.assert_exact(["modules/tflite/src/a.c"], "mp-p4-devkit", "mp-s3-16mb", "mp-s31-box")
        self.assert_exact(["modules/vision/src/vision_revision.c"], "mp-p4-devkit", "mp-s3-16mb")
        self.assert_exact(["modules/vision/esp-vision-patches/0001-x.patch"], "mp-p4-devkit", "mp-s3-16mb")
        # h264enc and its esp_h264 component patches reach only the P4 cells.
        h264_pr = [
            "modules/h264enc/README.md",
            "modules/h264enc/src/mod_h264enc.c",
            "modules/h264enc/tests/hardware/test_h264enc.py",
            "patches/esp_h264/0001-esp-h264-reference-rows-in-psram.patch",
            "patches/esp_h264/0001-esp-h264-reference-rows-internal-first.patch",
        ]
        self.assert_exact(h264_pr, "cp-p4-devkit", "mp-p4-devkit")
        # Every chip returned for a module compiles it.
        _, _, got = self.scope(["modules/mdns/src/mdns_lwip.c"])
        rp2_chips = {cells[i]["chip"] for i in got if cells[i]["port"] == "rp2"}
        self.assertEqual(rp2_chips, {"rp2040", "rp2350"})
        self.assertNotIn("mp-pico", got)
        self.assertNotIn("mp-giga-shield", got)

    def test_rp2_only_module_builds_the_rp2_chips_that_compile_it(self):
        # audiovorbis is opt-in and listed on no cell by default: place it on
        # rp2 cells only and check both rp2040 and rp2350 are covered cleanly.
        both = with_cell(SOURCE, "mp-feather-rp2040", 'modules="all"', 'modules="all,audiovorbis"')
        both = with_cell(both, "mp-qtpy-rp2040", 'modules="all"', 'modules="all,audiovorbis"')
        both = with_cell(both, "mp-pico-plus2-w", 'modules="all,btclassic,picotts,pdwidgets"',
                         'modules="all,btclassic,picotts,pdwidgets,audiovorbis"')
        self.assert_exact(["modules/audiovorbis/src/a.c"], "mp-feather-rp2040", "mp-pico-plus2-w", head=both)
        # Listed on an rp2350 cell alone, it builds that cell alone: no rp2040
        # cell compiles it.
        rp2350_only = with_cell(SOURCE, "mp-pico-plus2-w", 'modules="all,btclassic,picotts,pdwidgets"',
                                'modules="all,btclassic,picotts,pdwidgets,audiovorbis"')
        self.assert_exact(["modules/audiovorbis/src/a.c"], "mp-pico-plus2-w", head=rp2350_only)

    def test_a_patch_reaches_the_ports_it_touches(self):
        mp_smoke = ("mp-esp32-spiram-8mb", "mp-giga-shield", "mp-p4-devkit", "mp-pico", "mp-pico-plus2-w", "mp-s3")
        cp_smoke = ("cp-feather-rp2040", "cp-s3-lcd7")
        esp32 = ("mp-esp32-spiram-8mb", "mp-p4-devkit", "mp-s3", "mp-s31-box", "mp-xiao-c5")
        rp2 = ("mp-pico", "mp-pico-plus2-w")
        for path, text, cells in (
            ("patches/micropython/0900-x.patch", "diff --git a/ports/rp2/main.c b/ports/rp2/main.c\n", rp2),
            ("patches/micropython/0900-x.patch", "+++ b/ports/stm32/main.c\n+++ b/py/gc.c\n", mp_smoke),
            ("patches/micropython/0900-x.patch", "+++ b/py/gc.c\n+++ b/extmod/vfs.c\n", mp_smoke),
            ("modules/cameraio/patches/0001-x.patch", "+++ b/ports/rp2/main.c\n", rp2),
            ("patches/circuitpython/0900-x.patch", "+++ b/ports/raspberrypi/a.c\n", ("cp-feather-rp2040",)),
            ("patches/circuitpython/0900-x.patch", "+++ b/ports/espressif/a.c\n", ("cp-p4-devkit", "cp-s3-lcd7")),
            ("patches/circuitpython/0900-x.patch", "+++ b/py/gc.c\n", cp_smoke),
            # esp32: one cell per chip and no other port.
            ("patches/micropython/0900-x.patch", "+++ b/ports/esp32/main.c\n", esp32),
        ):
            with self.subTest(path=path, text=text):
                self.assert_exact([path], *cells, patches={path: text})
        # A patch touching only a desktop port builds no release cell.
        self.assertEqual(
            self.scope(["patches/micropython/0900-x.patch"],
                       patches={"patches/micropython/0900-x.patch": "+++ b/ports/unix/main.c\n"}),
            (False, False, []),
        )
        # A patch whose text can't be read is not guessed at.
        self.whole(["patches/micropython/0900-x.patch"])

    def test_shared_py_patch_covers_every_port_and_both_rp2_chips(self):
        patch = "patches/micropython/0119-micropython-py-map-a-reader-on-another-core-never-misses-a-key-while-a-map-rehashes.patch"
        files = ["docs/how-it-works/micropython-patches.md", patch, "provenance.json"]
        build, full, only = self.scope(files, patches={patch: (HERE / patch).read_text()})
        self.assertEqual((build, full), (True, False))
        cells = ci_scope.cells_of(SOURCE)[0]
        self.assertEqual({cells[i]["port"] for i in only}, {"esp32", "rp2", "stm32"})
        self.assertEqual({cells[i]["chip"] for i in only if cells[i]["port"] == "rp2"}, {"rp2040", "rp2350"})
        self.assertTrue(all(cells[i]["interpreter"] == "micropython" for i in only))

    def test_component_patches_build_their_cells(self):
        for path, cells in (
            ("patches/audiodsp/0001-x.patch", ("cp-p4-devkit", "cp-s3-lcd7", "mp-esp32-spiram-8mb",
                                                "mp-feather-rp2040", "mp-giga-shield", "mp-p4-devkit",
                                                "mp-pico-plus2-w", "mp-s3", "mp-s31-box", "mp-xiao-c5")),
            ("patches/esp_h264/0001-x.patch", ("mp-p4-devkit",)),
            ("patches/esp_hosted/0001-x.patch", ("mp-p4-devkit",)),
            ("patches/tinyusb/0001-x.patch", ("mp-p4-devkit", "mp-s3")),
            ("patches/usb/0001-x.patch", ("mp-p4-devkit", "mp-s31-box")),
            ("patches/lib-btstack/0001-x.patch", ("mp-pico", "mp-pico-plus2-w")),
            ("patches/lib-tinyusb/0001-x.patch", ("mp-giga-shield", "mp-pico", "mp-pico-plus2-w")),
        ):
            with self.subTest(path=path):
                self.assert_exact([path], *cells)

    def test_every_patch_here_is_understood(self):
        cells = ci_scope.cells_of(SOURCE)[0]
        for patch in sorted((HERE / "patches").rglob("*.patch")):
            path = patch.relative_to(HERE).as_posix()
            with self.subTest(patch=path):
                self.assertNotEqual(ci_scope.firmware_reach(path, cells, patch.read_text), "all")

    def test_idf_patches_reach_their_idf(self):
        cells = ci_scope.cells_of(SOURCE)[0]
        s31 = ("mp-s31-box", "mp-s31-zero")
        for path in ("patches/esp-idf6/heap/0001-x.patch", "patches/micropython-s31/0001-x.patch",
                     "variants/esp32/sdkconfig.esp32s31", "variants/esp32/ESP32_GENERIC_S31/ZERO/sdkconfig"):
            expected = ("mp-s31-zero",) if "ZERO" in path else s31
            self.assert_cells([path], *expected)
        reach = ci_scope.firmware_reach("patches/esp-idf/bt/0001-x.patch", cells, str)
        self.assertIn("mp-s3-octal", reach)
        self.assertFalse(reach & set(s31))

    def test_board_and_variant_files_build_their_cells(self):
        for path, cell in (
            ("boards/micropython/stm32/ARDUINO_GIGA_DISPLAY_SHIELD/pins.csv", "mp-giga-shield"),
            ("boards/circuitpython/espressif/waveshare_esp32s3_touch_lcd_43/sdkconfig", "cp-s3-lcd43"),
            ("boards/circuitpython/raspberrypi/feather_rp2040_lvgl/pins.c", "cp-feather-rp2040"),
            ("variants/esp32/ESP32_GENERIC/SPIRAM_8MB/sdkconfig", "mp-esp32-spiram-8mb"),
            ("variants/esp32/ESP32_GENERIC_P4/PRE_REV3_C6_WIFI/sdkconfig", "mp-p4-panel"),
            ("variants/esp32/ESP32_GENERIC_P4/WIFI6_DEV_KIT/mpconfigvariant.cmake", "mp-p4-devkit"),
            ("variants/esp32/ESP32_GENERIC_S3/LCD_7/mpconfigvariant.cmake", "mp-s3-lcd7"),
            ("variants/stm32/ARDUINO_GIGA/DISPLAY_SHIELD/manifest.py", "mp-giga-shield"),
        ):
            with self.subTest(path=path):
                self.assert_cells([path], cell)
        for directory, cell in ci_scope.FIRMWARE_BOARD_CELLS.items():
            self.assert_cells([directory + "mpconfigboard.cmake"], cell)

    def test_one_cells_row_builds_that_cell(self):
        head = with_cell(SOURCE, "mp-s3-octal-8mb", 'flash="8MB"', 'flash="16MB"')
        self.assert_cells([ci_scope.FIRMWARE], "mp-s3-octal-8mb", head=head)
        head = with_cell(head, "cp-twatch", 'flash="16MB"', 'flash="8MB"')
        self.assert_cells([ci_scope.FIRMWARE, "build.py"], "cp-twatch", "mp-s3-octal-8mb", head=head)

    def test_code_outside_cells_builds_the_whole_set(self):
        self.whole([ci_scope.FIRMWARE],
                   head=SOURCE.replace("class Failed(Exception):", "MORE = 1\n\n\nclass Failed(Exception):", 1))

    def test_a_cell_added_or_removed_builds_the_whole_set(self):
        head = re.sub(r'    dict\(id="cp-twatch".*?kind="espressif", deps="cp-esp"\),\n', "", SOURCE, flags=re.S)
        self.assertNotEqual(head, SOURCE)
        self.whole([ci_scope.FIRMWARE], head=head)

    def test_an_off_by_default_cell_builds_nothing(self):
        head = with_cell(SOURCE, "mp-pico2", 'flash="4MB"', 'flash="8MB"')
        self.assertEqual(self.scope([ci_scope.FIRMWARE], head), (False, False, []))


class PinMoves(unittest.TestCase):
    LOCK = (HERE / "DEPENDENCIES.lock").read_text()

    def moved(self, *names, lock=LOCK):
        """The lock with these pins at another ref."""
        for name in names:
            ref = ci_scope.pins.parse(lock)[name].ref
            new = "0" * 40 if len(ref) == 40 else ref + ".1"
            line = re.search(r"^%s\s.*$" % re.escape(name), lock, re.M)[0]
            lock = lock.replace(line, line.replace(" " + ref, " " + new))
        return lock

    def scope(self, head, base=LOCK, files=("DEPENDENCIES.lock",), script=SOURCE):
        def show(lock, source):
            return lambda path: {"DEPENDENCIES.lock": lock, ci_scope.FIRMWARE: source}.get(path, "")
        return ci_scope.firmware_scope(list(files), show(base, SOURCE), show(head, script))

    def cells(self, *names):
        return (True, False, sorted(set(ci_scope.SMOKE_CELLS).union(*(ci_scope.PIN_CELLS[n] for n in names))))

    def test_one_pin_builds_its_cells_and_the_smoke_set(self):
        result = self.scope(self.moved("espressif__esp_hosted"))
        self.assertEqual(result, self.cells("espressif__esp_hosted"))
        self.assertIn("mp-p4-panel", result[2])
        self.assertNotIn("mp-s31-box", result[2])

    def test_two_pins_build_the_union(self):
        result = self.scope(self.moved("esp-idf6", "esp-vision"))
        self.assertEqual(result, self.cells("esp-idf6", "esp-vision"))
        self.assertLessEqual({"mp-s31-box", "mp-s3-16mb"}, set(result[2]))

    def test_a_browser_only_pin_builds_the_smoke_set(self):
        self.assertEqual(self.scope(self.moved("pyodide", "emsdk")), self.cells())

    def test_an_unknown_pin_builds_the_whole_set(self):
        planted = self.LOCK + "new-thing https://example.com/new-thing.git %s\n" % ("1" * 40)
        whole = (True, True, [])
        self.assertEqual(self.scope(planted), whole)                    # added
        self.assertEqual(self.scope(self.LOCK, base=planted), whole)    # removed
        self.assertEqual(self.scope(self.moved("new-thing", lock=planted), base=planted), whole)

    def test_a_lock_that_cannot_be_read_builds_the_whole_set(self):
        self.assertEqual(self.scope(self.LOCK + "a line of another format at all\n"), (True, True, []))
        self.assertEqual(self.scope(self.LOCK, base=""), (True, True, []))

    def test_a_cells_row_in_the_same_change_is_built_too(self):
        script = with_cell(SOURCE, "mp-s3-octal-8mb", 'flash="8MB"', 'flash="16MB"')
        result = self.scope(self.moved("ulab"), files=["DEPENDENCIES.lock", ci_scope.FIRMWARE], script=script)
        self.assertEqual(result[:2], (True, False))
        self.assertEqual(set(result[2]), set(self.cells("ulab")[2]) | {"mp-s3-octal-8mb"})

    def test_the_table_names_real_pins_and_cells(self):
        self.assertEqual(set(ci_scope.PIN_CELLS) - set(ci_scope.pins.parse(self.LOCK)), set())
        cells = ci_scope.cells_of(SOURCE)[0]
        for name, listed in ci_scope.PIN_CELLS.items():
            self.assertEqual(set(listed) - set(cells), set(), name)


class Nightly(unittest.TestCase):
    def test_only_the_nightly_run_on_main_publishes_the_pre_release(self):
        workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        job = workflow.split("\n  nightly:\n")[1].split("\n  record:\n")[0]
        cron = re.findall(r"- cron: '([^']+)'", workflow)[1]
        self.assertIn("if: ${{ !cancelled() && github.event.schedule == '%s' && github.ref == 'refs/heads/main' "
                      "&& needs.assemble.result == 'success' }}" % cron, job)
        self.assertIn("mv firmware/firmware.json firmware/nightly-firmware.json", job)
        self.assertIn("--prerelease --latest=false", job)
        self.assertNotIn("--cleanup-tag", job)
        self.assertEqual(workflow.count("contents: write"), 4)    # this job, draft, name and promote
        name = workflow.split("\n  name:\n")[1].split("\n  gate:\n")[0]
        self.assertIn("if: ${{ github.event_name != 'pull_request' && ", name)

    def test_promote_skips_builds_and_hands_firmware_artifact_to_draft(self):
        workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        for name in ("from_run:", "from_draft:"):
            self.assertIn(name, workflow)
        drift = workflow.split("\n  drift:\n")[1].split("\n  name:\n")[0]
        self.assertIn("inputs.from_run == '' && inputs.from_draft == ''", drift)
        promote = workflow.split("\n  promote:\n")[1].split("\n  draft:\n")[0]
        self.assertIn("needs: name", promote)
        self.assertIn("github.event_name == 'workflow_dispatch' && (inputs.from_run != '' || inputs.from_draft != '')", promote)
        self.assertIn("gh run download", promote)
        # A from_run promotion brings the locks the set was built from.
        self.assertIn('-n resolved-locks -D in', promote)
        self.assertIn("contents/DEPENDENCIES.lock?ref=$sha", promote)
        self.assertIn("gh release download", promote)
        self.assertIn("release_firmware.py rename", promote)
        self.assertIn("name: firmware", promote)
        draft = workflow.split("\n  draft:\n")[1].split("\n  nightly:\n")[0]
        self.assertIn("needs: [drift, assemble, promote]", draft)
        self.assertIn("needs.promote.result == 'success'", draft)

    def artifacts(self, branch, sha, run=1):
        return {"artifacts": [{"workflow_run": {"id": run, "head_branch": branch, "head_sha": sha}}]}

    def test_a_set_built_from_filled_locks_does_not_count(self):
        filled = {"artifacts": [{"workflow_run": {"id": 7}}]}
        self.assertFalse(ci_scope.built_already(self.artifacts("main", "abc", 7), "abc", filled))
        self.assertTrue(ci_scope.built_already(self.artifacts("main", "abc", 8), "abc", filled))

    def test_only_a_whole_set_of_this_commit_of_main_skips_the_run(self):
        self.assertTrue(ci_scope.built_already(self.artifacts("main", "abc"), "abc"))
        self.assertFalse(ci_scope.built_already(self.artifacts("main", "old"), "abc"))
        self.assertFalse(ci_scope.built_already(self.artifacts("a-branch", "abc"), "abc"))
        self.assertFalse(ci_scope.built_already({"artifacts": []}, "abc"))

    def test_the_workflow_asks_and_the_nightly_never_fills_the_locks(self):
        workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        self.assertIn('--nightly "$GITHUB_SHA"', workflow)
        self.assertIn("--paginate \"repos/$GITHUB_REPOSITORY/actions/artifacts?name=resolved-locks", workflow)
        monday, nightly, canary = re.findall(r"- cron: '([^']+)'", workflow)
        fill = re.search(r"fill_locks: \$\{\{(.*)\}\}", workflow)[1]
        self.assertIn(f"github.event.schedule == '{monday}'", fill)
        self.assertIn(f"github.event.schedule == '{canary}'", fill)
        self.assertIn("github.event_name == 'repository_dispatch'", fill)
        self.assertNotIn(nightly, fill)


class Canary(unittest.TestCase):
    """A module-release canary builds five cells from filled locks and never
    names, drafts, publishes or records anything."""

    def setUp(self):
        self.workflow = (HERE / ci_scope.FIRMWARE_WORKFLOW).read_text()
        self.cron = re.findall(r"- cron: '([^']+)'", self.workflow)[2]
        self.canary = ("github.event_name == 'repository_dispatch'", f"github.event.schedule == '{self.cron}'")

    def job(self, name, following):
        return self.workflow.split(f"\n  {name}:\n")[1].split(f"\n  {following}:\n")[0]

    def test_it_is_triggered_by_a_module_release(self):
        self.assertIn("repository_dispatch:\n    types: [module-release]", self.workflow)

    def test_it_builds_only_its_five_cells(self):
        gate = self.job("gate", "build")
        self.assertIn("'cp-p4-panel,cp-s3-lcd7,mp-giga-shield,mp-pico,mp-s3-16mb' || inputs.cells", gate)
        for term in self.canary:
            self.assertIn(term, gate)

    def test_it_names_and_records_nothing(self):
        name = self.job("name", "gate").splitlines()[0]
        record = self.workflow.split("\n  record:\n")[1]    # the last job
        record_if = next(line for line in record.splitlines() if line.strip().startswith("if:"))
        self.assertIn("github.event_name != 'repository_dispatch'", name)
        self.assertIn(f"github.event.schedule != '{self.cron}'", name)
        self.assertIn("github.event_name != 'repository_dispatch'", record_if)
        self.assertIn(f"github.event.schedule != '{self.cron}'", record_if)

    def test_it_never_drafts_promotes_or_publishes_a_nightly(self):
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.draft_release", self.job("draft", "nightly"))
        self.assertIn("github.event_name == 'workflow_dispatch' && (inputs.from_run", self.job("promote", "draft"))
        self.assertIn("github.event.schedule == '17 8 * * 0,2-6'", self.job("nightly", "record"))


if __name__ == "__main__":
    unittest.main()
