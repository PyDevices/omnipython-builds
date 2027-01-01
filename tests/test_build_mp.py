# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Unit tests for build_mp.py's decisions that need no build.

    PYTHONPATH=tests python3 -m unittest test_build_mp -v
"""

import contextlib
import ast
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
import build_mp  # noqa: E402
import release_firmware as rf  # noqa: E402

A = "a" * 40
B = "b" * 40


class Vst3EngineArch(unittest.TestCase):
    """The unix engine freezes Viper for the compiler's target architecture."""

    def flags(self, target, *args):
        variant = REPO / "variants/unix/vst3-engine/mpconfigvariant.mk"
        makefile = f"include {variant}\nall:;@printf '%s' '$(MPY_CROSS_FLAGS)'\n"
        result = subprocess.run(["make", "-s", "-f", "-", f"CC=printf {target}", *args],
                                input=makefile, capture_output=True, text=True, check=True, timeout=10)
        return result.stdout

    def test_x64_and_other_targets(self):
        self.assertEqual(self.flags("x86_64-linux-gnu"), "-march=x64")
        self.assertEqual(self.flags("aarch64-linux-gnu"), "")
        self.assertEqual(self.flags("x86_64-linux-gnu", "MPY_CROSS_FLAGS=-march=x86"), "-march=x86")


def row(commit=A, dirty=False, changes=None):
    return {"path": "/x", "revision": commit[:12], "commit": commit, "dirty": dirty, "changes": changes}


class OffPin(unittest.TestCase):
    """A module checkout that isn't at its DEPENDENCIES.lock pin is named, with which way it's off."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.dir.name)
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.commits = []
        for i in range(3):
            subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", str(i)], check=True)
            self.commits.append(subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True,
                                               text=True, check=True).stdout.strip())
        self.lock = build_mp.lock

    def tearDown(self):
        build_mp.lock = self.lock
        self.dir.cleanup()

    def off(self, pin, commit):
        build_mp.lock = lambda: {"audiodsp": build_mp.pins.Pin("audiodsp", "https://example.invalid/audiodsp.git", pin)}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = build_mp.off_pin("audiodsp", self.repo, commit)
        return got, out.getvalue()

    def test_at_pin_says_nothing(self):
        self.assertEqual(self.off(self.commits[1], self.commits[1]), (None, ""))

    def test_behind_pin_is_named_with_how_to_catch_up(self):
        got, said = self.off(self.commits[2], self.commits[1])
        self.assertEqual(got, "behind " + self.commits[2][:12])
        self.assertIn("audiodsp", said)
        self.assertIn("pull", said)

    def test_ahead_of_pin(self):
        self.assertEqual(self.off(self.commits[0], self.commits[2])[0], "ahead of " + self.commits[0][:12])

    def test_pin_not_fetched(self):
        self.assertTrue(self.off(B, self.commits[2])[0].startswith("not at"))

    def test_module_without_a_lock_row(self):
        build_mp.lock = lambda: {}
        self.assertIsNone(build_mp.off_pin("omnipython", self.repo, self.commits[0]))


class Esp32Speed(unittest.TestCase):
    """A build that leaves the CPU below its chip's rating, or flash or PSRAM
    below 80 MHz, says so after it."""

    def note(self, sdk):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_mp.esp32_speed_note(sdk)
        return out.getvalue()

    def test_40mhz_flash_and_psram_are_named(self):
        sdk = "CONFIG_ESPTOOLPY_FLASHFREQ_40M=y\nCONFIG_SPIRAM=y\nCONFIG_SPIRAM_SPEED_40M=y\n"
        self.assertIn("flash at 40 MHz and PSRAM at 40 MHz", self.note(sdk))

    def test_80mhz_is_quiet(self):
        sdk = "CONFIG_ESPTOOLPY_FLASHFREQ_80M=y\nCONFIG_SPIRAM=y\nCONFIG_SPIRAM_SPEED_80M=y\n"
        self.assertEqual(self.note(sdk), "")

    def test_psram_speed_ignored_without_psram(self):
        sdk = "CONFIG_ESPTOOLPY_FLASHFREQ_80M=y\n# CONFIG_SPIRAM is not set\nCONFIG_SPIRAM_SPEED_40M=y\n"
        self.assertEqual(self.note(sdk), "")

    def test_slow_flash_alone(self):
        sdk = "CONFIG_ESPTOOLPY_FLASHFREQ_40M=y\n"
        out = self.note(sdk)
        self.assertIn("flash at 40 MHz.", out)
        self.assertNotIn("PSRAM at 40", out)

    def test_cpu_below_rating_is_named_with_the_lines_to_set(self):
        sdk = 'CONFIG_IDF_TARGET="esp32s3"\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160\nCONFIG_ESPTOOLPY_FLASHFREQ_80M=y\n'
        out = self.note(sdk)
        self.assertIn("the CPU at 160 MHz (rated for 240).", out)
        self.assertIn("CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_240=y", out)
        self.assertIn("CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=240", out)
        self.assertNotIn("FLASHFREQ_80M", out)

    def test_cpu_with_slow_flash_and_psram(self):
        sdk = ('CONFIG_IDF_TARGET="esp32"\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160\n'
               "CONFIG_ESPTOOLPY_FLASHFREQ_40M=y\nCONFIG_SPIRAM=y\nCONFIG_SPIRAM_SPEED_40M=y\n")
        self.assertIn("the CPU at 160 MHz (rated for 240), flash at 40 MHz and PSRAM at 40 MHz.", self.note(sdk))

    def test_cpu_at_rating_is_quiet(self):
        for target, mhz in (("esp32", 240), ("esp32s3", 240), ("esp32c3", 160), ("esp32c6", 160),
                            ("esp32c2", 120), ("esp32h2", 96), ("esp32p4", 400)):
            sdk = f'CONFIG_IDF_TARGET="{target}"\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ={mhz}\nCONFIG_ESPTOOLPY_FLASHFREQ_80M=y\n'
            self.assertEqual(self.note(sdk), "", target)

    def test_p4_before_revision_3_is_rated_360(self):
        sdk = 'CONFIG_IDF_TARGET="esp32p4"\nCONFIG_ESP32P4_SELECTS_REV_LESS_V3=y\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=360\n'
        self.assertEqual(self.note(sdk), "")
        sdk = 'CONFIG_IDF_TARGET="esp32p4"\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=360\n'
        self.assertIn("the CPU at 360 MHz (rated for 400)", self.note(sdk))

    def test_p4_image_for_revision_0_keeps_flash_at_40(self):
        sdk = ('CONFIG_IDF_TARGET="esp32p4"\nCONFIG_ESP32P4_REV_MIN_0=y\nCONFIG_ESP32P4_SELECTS_REV_LESS_V3=y\n'
               "CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=360\nCONFIG_ESPTOOLPY_FLASHFREQ_40M=y\nCONFIG_SPIRAM=y\nCONFIG_SPIRAM_SPEED_200M=y\n")
        self.assertEqual(self.note(sdk), "")

    def test_single_core_esp32_is_rated_160(self):
        sdk = 'CONFIG_IDF_TARGET="esp32"\nCONFIG_FREERTOS_UNICORE=y\nCONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160\n'
        self.assertEqual(self.note(sdk), "")


class ModulesMoved(unittest.TestCase):
    def test_nothing_moved(self):
        now = {"omnipython": row(), "displayif": row(B)}
        self.assertEqual(build_mp.modules_moved(dict(now), now), [])

    def test_commit_moved_names_module_and_both_commits(self):
        moved = build_mp.modules_moved({"omnipython": row(A)}, {"omnipython": row(B)})
        self.assertEqual(moved, [f"omnipython was at {A[:12]}, now {B[:12]}"])

    def test_uncommitted_edits_build_incrementally(self):
        # Only a commit counts: an edit to a module rebuilds incrementally.
        for had, now in ((row(), row(dirty=True, changes="123abc")),
                         (row(dirty=True, changes="123abc"), row(dirty=True, changes="456def")),
                         (row(dirty=True, changes="123abc"), row())):
            self.assertEqual(build_mp.modules_moved({"omnipython": had}, {"omnipython": now}), [])

    def test_commit_moved_with_edits_names_only_the_commits(self):
        moved = build_mp.modules_moved({"omnipython": row(A, dirty=True, changes="123abc")},
                                       {"omnipython": row(B, dirty=True, changes="123abc")})
        self.assertEqual(moved, [f"omnipython was at {A[:12]}, now {B[:12]}"])

    def test_record_without_revisions(self):
        self.assertEqual(len(build_mp.modules_moved(None, {"omnipython": row()})), 1)

    def test_module_missing_from_record(self):
        self.assertEqual(build_mp.modules_moved({}, {"omnipython": row()}), ["omnipython: not in the build record"])

    def test_not_a_git_checkout(self):
        plain = {"path": "/x", "revision": "(not a git checkout)", "commit": None, "dirty": None, "changes": None}
        self.assertEqual(build_mp.modules_moved({"mine": plain}, {"mine": dict(plain)}), [])


class CpFrozenManifest(unittest.TestCase):
    """CircuitPython freezes manifests that use supported directives."""

    def check(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "pkg"
            d.mkdir()
            (d / "manifest.py").write_text(text)
            return build_mp.cp_frozen_manifest_dir(d)

    def test_python_only(self):
        self.assertTrue(self.check('require("x")\n'))

    def test_c_module(self):
        self.assertFalse(self.check('c_module("x")\n'))

    def test_c_module_with_whitespace(self):
        self.assertFalse(self.check('c_module  (\n    "x",\n)\n'))

    def test_c_module_in_comment(self):
        self.assertTrue(self.check('# C registration uses c_module() on MicroPython.\npackage("pkg")\n'))

    def test_c_module_in_string(self):
        self.assertTrue(self.check('note = "c_module()"\npackage("pkg")\n'))

    def test_exec_module_is_not_c_module(self):
        # audioinstruments' and audioeffects' manifests load selection.py this way.
        self.assertTrue(self.check("_spec.loader.exec_module(selection)\n"))

    def test_shipped_audio_manifests(self):
        for name in ("audioinstruments", "audioeffects"):
            self.assertTrue(build_mp.cp_frozen_manifest_dir(build_mp.MODULES_DIR / name), name)

    def test_generated_manifest_and_omission_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            python, mixed, absent = (root / name for name in ("python", "mixed", "absent"))
            modules = [python, mixed, absent]
            for d in modules:
                d.mkdir()
            (python / "manifest.py").write_text('# C registration uses c_module() on MicroPython.\npackage("pkg")\n')
            (mixed / "manifest.py").write_text('c_module(".")\npackage("pkg")\n')

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                for _ in range(2):
                    for d in modules:
                        build_mp.cp_frozen_manifest_dir(d)
                self.assertEqual(output.getvalue(), "")
                with mock.patch.object(build_mp, "cp_frozen_library_dirs", return_value=[]):
                    generated, _ = build_mp.cp_frozen_manifest(
                        root / "cp", "unix", None, None, modules, [], root, None,
                    )

            source = generated.read_text()
            self.assertIn(f'include("{python.as_posix()}")\n', source)
            self.assertNotIn(f'include("{mixed.as_posix()}")', source)
            self.assertNotIn(f'include("{absent.as_posix()}")', source)
            self.assertEqual(
                output.getvalue().splitlines(),
                [f"{mixed / 'manifest.py'}: skipped for CircuitPython freezing because it calls c_module()"],
            )


class CpSupported(unittest.TestCase):
    """A CircuitPython build leaves out a module that declares it is MicroPython
    only, or that the port builds in itself, and keeps every other one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.cp = root / "cp"
        (self.cp / "ports" / "unix").mkdir(parents=True)
        (self.cp / "ports" / "unix" / "mpconfigport.mk").write_text("CIRCUITPY_ULAB = 1\nCIRCUITPY_FOO = 0\n")
        self.mods = root / "modules"
        for name in ("ulab", "foo", "plain", "mponly"):
            (self.mods / name).mkdir(parents=True)
        (self.mods / "mponly" / build_mp.MP_ONLY_FILE).write_text("\nNeeds MicroPython's machine.Foo.\nMore.\n")
        patches = [mock.patch.object(build_mp, "CP", self.cp), mock.patch.object(build_mp, "MODULES_DIR", self.mods)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reasons(self):
        self.assertEqual(build_mp.cp_skip_reason(self.mods / "mponly", "unix"), "Needs MicroPython's machine.Foo.")
        self.assertEqual(build_mp.cp_skip_reason(self.mods / "ulab", "unix"),
                         "CircuitPython's unix port builds in its own ulab")
        self.assertIsNone(build_mp.cp_skip_reason(self.mods / "foo", "unix"))
        self.assertIsNone(build_mp.cp_skip_reason(self.mods / "plain", "unix"))
        # A port without the line keeps ulab.
        self.assertIsNone(build_mp.cp_skip_reason(self.mods / "ulab", "espressif"))

    def test_one_line_each(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            keep = build_mp.cp_supported([self.mods / n for n in ("ulab", "foo", "plain", "mponly")], "unix")
        self.assertEqual([d.name for d in keep], ["foo", "plain"])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("ulab: left out of this CircuitPython build"))
        self.assertTrue(lines[1].startswith("mponly: left out of this CircuitPython build"))

    def test_shipped_declarations(self):
        # micropython-lib is MicroPython's own, and says so itself.
        self.assertIsNotNone(build_mp.cp_skip_reason(REPO / "modules" / "micropython-lib", "unix"))
        # gifio says so too, in its checkout at the DEPENDENCIES.lock pin. CircuitPython's
        # ports turn their own gifio on with lines the port check doesn't read,
        # such as "?= $(CIRCUITPY_DISPLAYIO)".
        for port in ("espressif", "raspberrypi", "unix"):
            self.assertIsNotNone(build_mp.cp_skip_reason(REPO / "modules" / "gifio", port))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            keep = build_mp.cp_supported([REPO / "modules" / n for n in ("gifio", "jpegio")], "espressif")
        self.assertEqual([d.name for d in keep], ["jpegio"])
        self.assertTrue(out.getvalue().startswith("gifio: left out of this CircuitPython build"))
        # qrio too: CircuitPython's own is switched on per board.
        for port in ("espressif", "raspberrypi", "unix"):
            self.assertIsNotNone(build_mp.cp_skip_reason(REPO / "modules" / "qrio", port))


class BuildDirFor(unittest.TestCase):
    want = {"port": "unix", "board": None, "variant": "omnipython", "flash": None, "modules": "omnipython",
            "module_set": ["omnipython"]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.build = Path(self.tmp.name) / "unix" / "omnipython"

    def tearDown(self):
        self.tmp.cleanup()

    def built(self, revisions):
        """A finished build in self.build, made with `revisions`."""
        self.build.mkdir(parents=True, exist_ok=True)
        (self.build / "frozen_content.c").write_text("stale")
        rec = dict(self.want, complete=True, module_revisions=revisions)
        (self.build / "omnipython-build.json").write_text(json.dumps(rec))

    def run_it(self, revisions):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_mp.build_dir_for(self.build, dict(self.want), False, revisions)
        return out.getvalue()

    def test_unchanged_keeps_the_folder(self):
        self.built({"omnipython": row(A)})
        self.assertEqual(self.run_it({"omnipython": row(A)}), "")
        self.assertTrue((self.build / "frozen_content.c").exists())

    def test_moved_commit_wipes_and_says_why(self):
        self.built({"omnipython": row(A)})
        said = self.run_it({"omnipython": row(B)})
        self.assertFalse((self.build / "frozen_content.c").exists())
        self.assertIn("wiped", said)
        self.assertIn(f"omnipython was at {A[:12]}, now {B[:12]}", said)

    def test_record_written_before_the_build_carries_revisions(self):
        self.run_it({"omnipython": row(A)})
        rec = json.loads((self.build / "omnipython-build.json").read_text())
        self.assertFalse(rec["complete"])
        self.assertEqual(rec["module_revisions"], {"omnipython": row(A)})


class Esp32FlashCache(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        mp = root / "micropython"
        port = mp / "ports" / "esp32"
        board = port / "boards" / "ESP32_GENERIC_S3"
        board.mkdir(parents=True)
        (port / "Makefile").touch()
        (board / "board.json").write_text('{"mcu": "esp32s3"}')
        out = root / "builds"
        self.build = out / "esp32" / board.name / "default"
        self.rec_path = self.build / "omnipython-build.json"
        self.obj = self.build / "cached.o"
        self.argv = ["build_mp.py", "--port", "esp32", "--board", board.name, "--modules", ""]
        # Exercise the build through argument parsing and cache setup, stopping at the compiler.
        lock = self.enterContext((root / ".micropython-build.lock").open("w"))
        self.enterContext(mock.patch.object(build_mp, "open", return_value=lock, create=True))
        self.enterContext(mock.patch.object(build_mp.apply_patches, "prepare"))
        self.run_make = mock.Mock(side_effect=SystemExit("reached mpy-cross"))
        self.enterContext(mock.patch.multiple(
            build_mp, MP=mp, OUT_DIR=out, MODULES_DIR=root / "modules", run=self.run_make,
            ensure_micropython=mock.DEFAULT, ensure_modules=mock.DEFAULT, use_kit=mock.DEFAULT,
            micropython_version=mock.Mock(return_value=None),
        ))

    def run_build(self, *flags):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", self.argv + list(flags)), contextlib.redirect_stdout(out):
            with self.assertRaisesRegex(SystemExit, "reached mpy-cross"):
                build_mp.main()
        return out.getvalue()

    def prime_cache(self):
        self.run_build("--flash", "16MB")
        self.obj.touch()

    def assert_flash(self, size):
        self.assertEqual(json.loads(self.rec_path.read_text())["flash"], size)
        self.assertEqual(self.run_make.call_args.kwargs["env"].get("OMNIPYTHON_FLASH"), size)

    def test_omitted_flash_keeps_incremental_build(self):
        self.prime_cache()
        output = self.run_build()
        self.assertTrue(self.obj.exists(), output)
        self.assert_flash("16MB")

    def test_explicit_flash_change_wipes_incremental_build(self):
        self.prime_cache()
        self.run_build("--flash", "8mb")
        self.assertFalse(self.obj.exists())
        self.assert_flash("8MB")

    def test_fresh_build_keeps_board_default(self):
        self.run_build()
        self.assert_flash(None)

    def test_clean_without_flash_resets_to_board_default(self):
        self.prime_cache()
        self.run_build("--clean")
        self.assertFalse(self.obj.exists())
        self.assert_flash(None)


class Record(unittest.TestCase):
    """record() tells one set of uncommitted changes from another."""

    def test_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "mod"
            repo.mkdir()

            def git(*args):
                subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

            git("init", "-q")
            (repo / "m.py").write_text("x = 1\n")
            git("add", "m.py")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
            clean = build_mp.record([repo])["mod"]
            self.assertFalse(clean["dirty"])
            self.assertIsNone(clean["changes"])
            (repo / "m.py").write_text("x = 2\n")
            first = build_mp.record([repo])["mod"]
            self.assertTrue(first["dirty"])
            self.assertEqual(build_mp.record([repo])["mod"]["changes"], first["changes"])
            (repo / "m.py").write_text("x = 3\n")
            self.assertNotEqual(build_mp.record([repo])["mod"]["changes"], first["changes"])


class GitRepo:
    @staticmethod
    def git_repo(path, name="f.py"):
        path.mkdir(parents=True)

        def git(*args):
            subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

        git("init", "-q")
        (path / name).write_text("x = 1\n")
        git("add", name)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
        return path


class ManagedComponents(unittest.TestCase):
    """TinyUSB and esp_hosted are built from our patched copies: one override
    component names both, and a copy at another version than the port's
    manifest asks for is refused."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_override_names_each_copy(self):
        shim = build_mp.component_override(self.root / "shim", {
            build_mp.TINYUSB: self.root / "deps" / "tu", build_mp.ESP_HOSTED: self.root / "deps" / "eh"})
        text = (shim / "idf_component.yml").read_text()
        self.assertIn("  espressif/tinyusb:\n    override_path: \"%s\"" % (self.root / "deps" / "tu").as_posix(), text)
        self.assertIn("  espressif/esp_hosted:\n    override_path: \"%s\"" % (self.root / "deps" / "eh").as_posix(), text)

    def test_copies_are_not_modules(self):
        # A lock line in no group is a module, fetched into modules/ and built
        # into every image: each component copy has to be a toolchain line.
        sys.path.insert(0, str(Path(build_mp.__file__).parent / "scripts"))
        import pins

        for name in build_mp.COMPONENTS:
            lock_name = build_mp.COMPONENT_DOWNLOADS.get(name, name)
            self.assertEqual(pins.read(Path(build_mp.__file__).parent)[lock_name].group, "toolchains", name)

    def test_esp_hosted_only_on_the_p4(self):
        self.assertIsNone(build_mp.component_copy(self.root, "esp32s3", build_mp.ESP_HOSTED))

    def _hosted(self, port_version):
        deps = self.root / "deps"
        copy = GitRepo.git_repo(deps / build_mp.ESP_HOSTED, "idf_component.yml")
        (copy / "idf_component.yml").write_text('version: "2.7.0"\n')
        subprocess.run(["git", "-C", str(copy), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "v"],
                       check=True, capture_output=True)
        head = subprocess.run(["git", "-C", str(copy), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        main = self.root / "mp" / "ports" / "esp32" / "main"
        main.mkdir(parents=True)
        (main / "idf_component.yml").write_text(
            "dependencies:\n  espressif/esp_hosted:\n    rules:\n      - if: \"target == esp32p4\"\n"
            "    version: \"%s\"\n" % port_version)
        lock = build_mp.pins.Pin(build_mp.ESP_HOSTED, "https://example.invalid/h.git", head)
        with mock.patch.object(build_mp, "DEPS", deps), mock.patch.object(build_mp, "pin", lambda name: lock), \
                mock.patch.object(build_mp, "REPO", self.root), contextlib.redirect_stdout(io.StringIO()):
            return build_mp.component_copy(self.root / "mp", "esp32p4", build_mp.ESP_HOSTED)

    def test_same_version_is_used(self):
        self.assertEqual(self._hosted("2.7.0"), self.root / "deps" / build_mp.ESP_HOSTED)

    def test_another_version_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self._hosted("2.8.0")
        self.assertIn("espressif/esp_hosted 2.8.0", str(e.exception))


class IdfComponentPatches(unittest.TestCase):
    """patches/<idf>/<component>/ holds ESP-IDF's own diffs: the build compiles
    a copy of that component with them applied, named after the component so
    it replaces ESP-IDF's, and refuses a series for a component ESP-IDF lacks."""

    PATCH = (
        "diff --git a/components/widget/w.c b/components/widget/w.c\n"
        "--- a/components/widget/w.c\n"
        "+++ b/components/widget/w.c\n"
        "@@ -1 +1 @@\n"
        "-int w = 1;\n"
        "+int w = 2;\n"
    )

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.idf = self.root / "idf"
        (self.idf / "components" / "widget").mkdir(parents=True)
        (self.idf / "components" / "widget" / "w.c").write_text("int w = 1;\n")

    def tearDown(self):
        self.dir.cleanup()

    def _copies(self, component="widget"):
        series = self.root / "patches" / "esp-idf6" / component
        series.mkdir(parents=True, exist_ok=True)
        (series / "0001-w.patch").write_text(self.PATCH.replace("widget", component))
        lock = build_mp.pins.Pin("esp-idf6", "https://example.invalid/idf.git", A)
        with mock.patch.object(build_mp, "DEPS", self.root / "deps"), mock.patch.object(build_mp, "REPO", self.root), \
                mock.patch.object(build_mp, "pin", lambda name: lock), contextlib.redirect_stdout(io.StringIO()):
            return build_mp.idf_component_copies("esp-idf6", self.idf)

    def test_copy_is_patched_and_named_after_the_component(self):
        (copy,) = self._copies()
        self.assertEqual(copy.name, "widget")
        self.assertEqual((copy / "w.c").read_text(), "int w = 2;\n")
        self.assertEqual((self.idf / "components" / "widget" / "w.c").read_text(), "int w = 1;\n")

    def test_a_second_build_keeps_the_copy(self):
        (copy,) = self._copies()
        (copy / "stamp").write_text("")
        subprocess.run(["git", "-C", str(copy), "add", "stamp"], check=True)
        subprocess.run(["git", "-C", str(copy), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--amend", "--no-edit"], check=True)
        (again,) = self._copies()
        self.assertTrue((again / "stamp").exists())

    def test_a_component_idf_lacks_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self._copies("gadget")
        self.assertIn("no such component", str(e.exception))


class CircuitPythonPatches(unittest.TestCase):
    """patches/circuitpython/ goes on a checkout that may already have some or
    all of it, as a cached deps/ does, including a patch a later one changes."""

    ADD = ("diff --git a/new.c b/new.c\nnew file mode 100644\n--- /dev/null\n+++ b/new.c\n"
           "@@ -0,0 +1,2 @@\n+int a = 1;\n+int b = 1;\n")
    CHANGE = ("diff --git a/new.c b/new.c\n--- a/new.c\n+++ b/new.c\n"
              "@@ -1,2 +1,2 @@\n int a = 1;\n-int b = 1;\n+int b = 2;\n")

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.cp = root / "cp"
        GitRepo.git_repo(self.cp, "old.c")
        self.series = root / "patches"
        self.series.mkdir()
        (self.series / "0001-add.patch").write_text(self.ADD)
        (self.series / "0002-change.patch").write_text(self.CHANGE)

    def tearDown(self):
        self.dir.cleanup()

    def _prepare(self):
        with mock.patch.object(build_mp, "CP_PATCHES", self.series), \
                mock.patch.object(build_mp, "CP_BOARDS", self.series / "none"), \
                mock.patch.object(build_mp, "REPO", self.series.parent), \
                contextlib.redirect_stdout(io.StringIO()):
            return build_mp.prepare_circuitpython(self.cp)

    def test_a_clean_checkout_gets_the_series(self):
        self.assertEqual(self._prepare(), ["0001-add.patch", "0002-change.patch"])
        self.assertEqual((self.cp / "new.c").read_text(), "int a = 1;\nint b = 2;\n")

    def test_a_checkout_with_the_series_on_and_no_record_takes_it_again(self):
        for p in sorted(self.series.glob("*.patch")):
            subprocess.run(["git", "-C", str(self.cp), "apply", str(p)], check=True)
        self._prepare()
        self.assertEqual((self.cp / "new.c").read_text(), "int a = 1;\nint b = 2;\n")

    def test_a_checkout_with_part_of_the_series_gets_the_rest(self):
        subprocess.run(["git", "-C", str(self.cp), "apply", str(self.series / "0001-add.patch")], check=True)
        self._prepare()
        self.assertEqual((self.cp / "new.c").read_text(), "int a = 1;\nint b = 2;\n")

    def test_a_recorded_series_is_left_alone(self):
        self._prepare()
        (self.cp / "new.c").write_text("built\n")
        self._prepare()
        self.assertEqual((self.cp / "new.c").read_text(), "built\n")


class Ieee802154Retention(unittest.TestCase):
    """The 802.15.4 MAC may attach to sleep retention only where its retention
    entries are built. ESP-IDF 6.1 attaches under CONFIG_PM_ENABLE alone but
    builds the entries only with tickless idle too, so on a MicroPython build
    (power management on, tickless idle off) esp_ieee802154_enable() fails and
    OpenThread's start never returns. Checked on ESP-IDF's source with our
    patches/esp-idf6/ieee802154/ applied, for each setting of the three
    switches. Needs deps/esp-idf6; the openthread workflow runs it after its build."""

    DRIVER = "driver/esp_ieee802154_dev.c"
    SWITCHES = ("CONFIG_PM_ENABLE", "SOC_PM_MODEM_RETENTION_BY_REGDMA", "CONFIG_FREERTOS_USE_TICKLESS_IDLE")

    @staticmethod
    def reachable(text, needle, values):
        """Whether the line holding needle compiles under values: each enclosing
        #if, with the file's own one-line #defines expanded."""
        defines, stack = {}, []
        for line in text.splitlines():
            d = line.strip()
            if d.startswith("#define ") and len(d.split(None, 2)) == 3 and "(" not in d.split(None, 2)[1]:
                defines[d.split(None, 2)[1]] = d.split(None, 2)[2]
            elif d.startswith("#if "):
                stack.append(d[4:])
            elif d.startswith("#ifdef ") or d.startswith("#ifndef "):
                stack.append("1")   # none of these guard the retention calls
            elif d.startswith("#else"):
                stack[-1] = "!(%s)" % stack[-1]
            elif d.startswith("#endif"):
                stack.pop()
            elif needle in line:
                return all(Ieee802154Retention.evaluate(c, defines, values) for c in stack)
        raise AssertionError("%s is not in %s" % (needle, Ieee802154Retention.DRIVER))

    @staticmethod
    def evaluate(cond, defines, values):
        cond = cond.split("//")[0]
        for _ in range(4):
            for name, body in defines.items():
                cond = cond.replace(name, "(%s)" % body)
        expr = cond.replace("&&", " and ").replace("||", " or ").replace("!", " not ")
        names = {n: values.get(n, 0) for n in set(__import__("re").findall(r"[A-Za-z_]\w*", expr))
                 if n not in ("and", "or", "not")}
        return bool(eval(expr, {}, names))  # noqa: S307 - a preprocessor line of ESP-IDF's

    def test_attach_only_where_entries_are_built(self):
        idf = REPO / "deps" / "esp-idf6"
        if not (idf / "components" / "ieee802154").is_dir():
            self.skipTest("deps/esp-idf6 is not here: a build of an ESP32-S31 fetches it")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(build_mp, "DEPS", Path(tmp)), \
                contextlib.redirect_stdout(io.StringIO()):
            copies = {c.name: c for c in build_mp.idf_component_copies("esp-idf6", idf.resolve())}
            text = (copies.get("ieee802154", idf / "components" / "ieee802154") / self.DRIVER).read_text()
        for bits in range(8):
            values = {name: (bits >> i) & 1 for i, name in enumerate(self.SWITCHES)}
            attach = self.reachable(text, "sleep_retention_module_attach(SLEEP_RETENTION_MODULE_802154_MAC", values)
            entries = self.reachable(text, "sleep_retention_entries_create(", values)
            self.assertFalse(attach and not entries, "attaches with no entries under %s" % values)


class Lvgl(unittest.TestCase):
    """omnipython-lvgl comes from DEPENDENCIES.lock: --modules names it lvgl, a build
    takes the port for its interpreter, and the record names the repository."""

    def checkout(self, tmp):
        root = GitRepo.git_repo(Path(tmp) / "omnipython-lvgl", "lv_conf.h")
        for port in ("micropython", "circuitpython"):
            (root / "ports" / port).mkdir(parents=True)
            (root / "ports" / port / "micropython.mk").write_text("")
        return root

    def modules_dir(self, tmp, *names):
        modules = Path(tmp) / "modules"
        for n in names:
            (modules / n).mkdir(parents=True)
        saved = build_mp.MODULES_DIR
        build_mp.MODULES_DIR = modules
        self.addCleanup(setattr, build_mp, "MODULES_DIR", saved)
        return modules

    def test_lvgl_is_the_port_for_the_interpreter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout(tmp)
            self.modules_dir(tmp, "jpegio")
            for interp in ("micropython", "circuitpython"):
                spec, dirs, _ = build_mp.resolve_modules("jpegio,lvgl", None, interp, lambda: root)
                port = (root / "ports" / interp).resolve()
                self.assertEqual(dirs[1], port)
                self.assertEqual(spec, f"jpegio,{port}")
                self.assertEqual(build_mp.lvgl_in(dirs), root.resolve())

    def test_a_path_to_the_checkout_is_the_port_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout(tmp)
            self.modules_dir(tmp)
            _, dirs, _ = build_mp.resolve_modules(str(root), None, "circuitpython")
            self.assertEqual(dirs, [(root / "ports" / "circuitpython").resolve()])
            with self.assertRaises(SystemExit) as cm:
                build_mp.resolve_modules(str(root / "ports" / "micropython"), None, "circuitpython")
            self.assertIn("another interpreter", str(cm.exception))

    def test_all_takes_lvgl_and_fetches_nothing_otherwise(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout(tmp)
            self.modules_dir(tmp, "all", "a")
            asked = []

            def lvgl():
                asked.append(1)
                return root

            build_mp.resolve_modules("a", None, "micropython", lvgl)
            self.assertEqual(asked, [])
            _, dirs, _ = build_mp.resolve_modules("all", None, "micropython", lvgl)
            self.assertIn((root / "ports" / "micropython").resolve(), dirs)

    def test_the_old_names_are_refused_naming_lvgl(self):
        for old in ("lvgl-micropython", "lvgl-circuitpython", "lvgl-bindings"):
            with self.subTest(old), self.assertRaises(SystemExit) as cm:
                build_mp.resolve_modules(f"jpegio,{old}")
            self.assertIn("--modules ...,lvgl", str(cm.exception))

    @unittest.skipIf(os.name == "nt", "the CircuitPython build is Linux or WSL")
    def test_a_circuitpython_build_refuses_an_old_name_before_fetching_anything(self):
        args = type("A", (), {"flash": False, "modules": "jpegio,/some/where/lvgl-circuitpython"})()
        with self.assertRaises(SystemExit) as cm:
            build_mp.build_circuitpython(args, [], None)
        self.assertIn("lvgl", str(cm.exception))

    def test_record_names_the_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.checkout(tmp)
            mod = GitRepo.git_repo(Path(tmp) / "mod")
            rows = build_mp.record([mod, root / "ports" / "micropython"])
            self.assertEqual(sorted(rows), ["mod", "omnipython-lvgl"])
            self.assertEqual(len(rows["omnipython-lvgl"]["commit"]), 40)
            self.assertFalse(rows["omnipython-lvgl"]["dirty"])
            (root / "lv_conf.h").write_text("x = 2\n")
            self.assertTrue(build_mp.record([root / "ports" / "micropython"])["omnipython-lvgl"]["dirty"])

    def test_a_short_commit_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "modules").mkdir()
            (repo / "DEPENDENCIES.lock").write_text("omnipython-lvgl https://example.invalid/omnipython-lvgl.git 84d1de3\n")
            saved = build_mp.REPO, build_mp.MODULES_DIR
            build_mp.REPO, build_mp.MODULES_DIR = repo, repo / "modules"
            try:
                with self.assertRaises(SystemExit) as cm:
                    build_mp.lvgl_checkout(None)
            finally:
                build_mp.REPO, build_mp.MODULES_DIR = saved
            self.assertIn("full 40-character commit", str(cm.exception))


class KitCheckout(unittest.TestCase):
    """The native-module kit, whose natmod/include holds module_api.h, lands
    in modules/.micropython-natmod at its pin, or links the workspace's own
    checkout, which has to hold the header."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "modules").mkdir(parents=True)
        saved = build_mp.REPO, build_mp.MODULES_DIR
        build_mp.REPO, build_mp.MODULES_DIR = self.repo, self.repo / "modules"
        self.addCleanup(lambda: setattr(build_mp, "REPO", saved[0]) or setattr(build_mp, "MODULES_DIR", saved[1]))
        self.dest = self.repo / "modules" / ".micropython-natmod"

    def kit(self, path):
        (path / "natmod" / "include").mkdir(parents=True)
        (path / "natmod" / "include" / "module_api.h").write_text("// header\n")
        git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
        subprocess.run([*git, "add", "natmod"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-qm", "kit"], check=True, capture_output=True)
        return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def checkout(self, url, commit, ws=None):
        (self.repo / "DEPENDENCIES.lock").write_text(f"micropython-natmod {url} {commit}\n")
        with contextlib.redirect_stdout(io.StringIO()):
            return build_mp.kit_checkout(ws)

    def test_it_is_cloned_at_its_pin(self):
        commit = self.kit(self.tmp / "up")
        dest = self.checkout((self.tmp / "up").as_uri(), commit)
        self.assertEqual(dest, self.dest)
        self.assertTrue((self.dest / "natmod" / "include" / "module_api.h").is_file())
        self.assertEqual(subprocess.run(["git", "-C", str(self.dest), "rev-parse", "HEAD"], text=True,
                                        capture_output=True, check=True).stdout.strip(), commit)

    def test_the_workspace_checkout_is_linked(self):
        ws = self.tmp / "ws"
        commit = self.kit(ws / "micropython-natmod")
        self.checkout("https://example.invalid/kit.git", commit, ws)
        self.assertEqual(self.dest.resolve(), (ws / "micropython-natmod").resolve())

    def test_the_build_is_handed_the_header_folder(self):
        commit = self.kit(self.tmp / "up")
        (self.repo / "DEPENDENCIES.lock").write_text(f"micropython-natmod {(self.tmp / 'up').as_uri()} {commit}\n")
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            build_mp.use_kit(None)
            self.assertEqual(os.environ["MODULE_API_DIR"], (self.dest / "natmod" / "include").resolve().as_posix())

    def test_a_workspace_checkout_without_the_header_is_refused(self):
        ws = self.tmp / "ws"
        GitRepo.git_repo(ws / "micropython-natmod")
        with self.assertRaises(SystemExit) as cm:
            self.checkout("https://example.invalid/kit.git", "0" * 40, ws)
        self.assertIn("natmod/include/module_api.h", str(cm.exception))
        self.assertFalse(self.dest.exists())


class ModulesFollowTheLock(unittest.TestCase):
    """A module build_mp.py cloned itself moves to the commit DEPENDENCIES.lock
    pins on every build, and a checkout it can't move safely stops the build."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.upstream = GitRepo.git_repo(self.tmp / "up")
        self.old = self.commit(self.upstream)
        (self.upstream / "f.py").write_text("x = 2\n")
        self.git(self.upstream, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "two")
        self.new = self.commit(self.upstream)
        (self.tmp / "modules").mkdir()
        saved = build_mp.REPO, build_mp.MODULES_DIR
        build_mp.REPO, build_mp.MODULES_DIR = self.tmp, self.tmp / "modules"
        self.addCleanup(lambda: setattr(build_mp, "REPO", saved[0]) or setattr(build_mp, "MODULES_DIR", saved[1]))
        self.dest = self.tmp / "modules" / "pygraphics"

    @staticmethod
    def git(path, *args):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

    @staticmethod
    def commit(path):
        return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], text=True,
                              capture_output=True, check=True).stdout.strip()

    def pin_at(self, commit):
        (self.tmp / "DEPENDENCIES.lock").write_text(f"pygraphics {self.upstream.as_uri()} {commit}\n")

    def build(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_mp.ensure_modules(None)
        return out.getvalue()

    def test_a_cloned_module_follows_a_moved_pin(self):
        self.pin_at(self.old)
        self.build()
        self.assertEqual(self.commit(self.dest), self.old)
        self.pin_at(self.new)
        said = self.build()
        self.assertEqual(self.commit(self.dest), self.new)
        self.assertEqual((self.dest / "f.py").read_text(), "x = 2\n")
        self.assertIn(f"pygraphics: moved from {self.old[:12]} to {self.new[:12]}", said)

    def test_a_module_at_its_pin_is_left_alone(self):
        self.pin_at(self.old)
        self.build()
        self.assertNotIn("moved", self.build())

    def test_a_module_with_local_changes_stops_the_build(self):
        self.pin_at(self.old)
        self.build()
        (self.dest / "f.py").write_text("mine\n")
        self.pin_at(self.new)
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("local changes", str(cm.exception))
        self.assertEqual((self.dest / "f.py").read_text(), "mine\n")

    def test_a_pin_that_cannot_be_fetched_stops_the_build(self):
        self.pin_at(self.old)
        self.build()
        self.pin_at("0" * 40)
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("could not fetch", str(cm.exception))
        self.assertEqual(self.commit(self.dest), self.old)

    def test_a_folder_of_ignored_leftovers_clones_fresh(self):
        self.git(self.tmp, "init", "-q")
        (self.tmp / ".gitignore").write_text("__pycache__/\nup/\n")
        (self.dest / "__pycache__").mkdir(parents=True)
        (self.dest / "__pycache__" / "f.cpython-312.pyc").write_bytes(b"old")
        self.pin_at(self.new)
        said = self.build()
        self.assertEqual(self.commit(self.dest), self.new)
        self.assertIn("held only ignored files", said)

    def test_a_folder_with_other_files_stops_the_build(self):
        self.git(self.tmp, "init", "-q")
        (self.tmp / ".gitignore").write_text("up/\n")
        self.dest.mkdir()
        (self.dest / "notes.txt").write_text("mine\n")
        self.pin_at(self.new)
        with self.assertRaises(SystemExit) as cm:
            self.build()
        self.assertIn("is not a git checkout", str(cm.exception))
        self.assertEqual((self.dest / "notes.txt").read_text(), "mine\n")

    def test_a_linked_module_wins_over_the_pin(self):
        self.pin_at(self.new)
        (self.dest).symlink_to(self.upstream)
        self.build()
        self.assertTrue(self.dest.is_symlink())


class LibrarySiblings(unittest.TestCase):
    """A workspace build freezes the tags lib-lock.json names unless --library-siblings."""

    def library(self, tmp, siblings):
        ws = Path(tmp)
        source = ws / "omnipython"
        source.mkdir()
        (source / "lib-lock.json").write_text(json.dumps(
            {"pinned": {"audioinstruments": {"repository": "PyDevices/audioinstruments", "tag": "v1"}}}))
        (ws / "audioinstruments" / "lib" / "audioinstruments").mkdir(parents=True)
        lib = build_mp.Library(ws, siblings)
        lib.source = source
        return lib, ws / "audioinstruments"

    def test_the_pinned_tag_wins_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib, _ = self.library(tmp, False)
            self.assertEqual(lib.sibling_sources(), [])

    def test_the_option_brings_the_sibling_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib, sibling = self.library(tmp, True)
            self.assertEqual(lib.sibling_sources(), [("audioinstruments", sibling)])


class LibraryRefs(unittest.TestCase):
    """--library-checkout and --library-source: a library tree from other refs than the pins."""

    def test_the_checkout_and_sources_reach_libbuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "omnipython"
            (checkout / "tools").mkdir(parents=True)
            (checkout / "tools" / "libbuild.py").write_text("")
            apps = Path(tmp) / "apps"
            apps.mkdir()
            seen = []

            def run(cmd, **kwargs):
                seen.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            lib = build_mp.Library(None, False, str(checkout), ["applibs=%s" % apps])
            with mock.patch.object(build_mp.subprocess, "run", run), \
                    mock.patch.object(build_mp, "library_checkout", side_effect=AssertionError("the pin was fetched")):
                lib.build()
            cmd = seen[0]
            self.assertEqual(cmd[1], str(checkout.resolve() / "tools" / "libbuild.py"))
            self.assertEqual(cmd[cmd.index("--root") + 1], str(checkout.resolve()))
            self.assertIn("applibs=%s" % apps.resolve(), cmd)

    def test_a_checkout_without_libbuild_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = build_mp.Library(None, False, tmp)
            with self.assertRaises(SystemExit) as cm:
                lib.build()
            self.assertIn("isn't an omnipython-lib checkout", str(cm.exception))


class LibraryPackages(unittest.TestCase):
    """omnipython-lib: packages a build requires from the library tree, not modules/."""

    class FakeLibrary:
        def __init__(self, names):
            self._names = set(names)
            self.asked = 0

        def names(self):
            self.asked += 1
            return self._names

    def modules_dir(self, tmp, *names):
        modules = Path(tmp) / "modules"
        for n in names:
            (modules / n).mkdir(parents=True)
        saved = build_mp.MODULES_DIR
        build_mp.MODULES_DIR = modules
        self.addCleanup(setattr, build_mp, "MODULES_DIR", saved)
        return modules

    def test_a_module_is_a_module_and_never_asks_the_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            modules = self.modules_dir(tmp, "displayif", "palettes")
            lib = self.FakeLibrary({"palettes", "applibs"})
            spec, dirs, packages = build_mp.resolve_modules("displayif,palettes", lib)
            self.assertEqual((spec, dirs, packages), ("displayif,palettes", [modules / "displayif", modules / "palettes"], []))
            self.assertEqual(lib.asked, 0)

    def test_a_name_that_is_no_module_but_a_library_package_is_required_from_the_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            modules = self.modules_dir(tmp, "displayif")
            lib = self.FakeLibrary({"applibs", "esp32-s3-touch-lcd-7"})
            spec, dirs, packages = build_mp.resolve_modules("displayif,applibs,esp32-s3-touch-lcd-7", lib)
            self.assertEqual(spec, "displayif,applibs,esp32-s3-touch-lcd-7")
            self.assertEqual(dirs, [modules / "displayif"])
            self.assertEqual(packages, ["applibs", "esp32-s3-touch-lcd-7"])

    def test_a_name_in_neither_is_refused_and_lists_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.modules_dir(tmp, "displayif")
            with self.assertRaises(SystemExit) as cm:
                build_mp.resolve_modules("nosuch", self.FakeLibrary({"applibs"}))
            self.assertIn("no module 'nosuch'", str(cm.exception))
            self.assertIn("displayif", str(cm.exception))
            self.assertIn("applibs", str(cm.exception))

    def test_all_stays_every_module_but_the_opt_in_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            modules = self.modules_dir(tmp, "all", "a", "b", "optional")
            (modules / "optional" / "OPT_IN").write_text("why\n")
            _spec, dirs, packages = build_mp.resolve_modules("all", self.FakeLibrary({"applibs"}))
            self.assertEqual(sorted(d.name for d in dirs), ["a", "b"])
            self.assertEqual(packages, [])

    def test_all_on_a_desktop_port_takes_tflite_too(self):
        self.assertEqual(build_mp.desktop_all("all", "unix"), "all,tflite")
        self.assertEqual(build_mp.desktop_all("all, pdwidgets", "windows"), "all,pdwidgets,tflite")
        self.assertEqual(build_mp.desktop_all("all,tflite", "unix"), "all,tflite")
        self.assertEqual(build_mp.desktop_all("all", "esp32"), "all")
        self.assertEqual(build_mp.desktop_all("all", "webassembly"), "all")
        self.assertEqual(build_mp.desktop_all("ulab", "unix"), "ulab")

    def test_vorbis_stays_out_of_an_esp32_build_that_does_not_name_it(self):
        named = [Path("modules/audiodsp"), Path("modules/audiovorbis")]
        self.assertEqual(build_mp.audiodsp_leave_out("esp32", named[:1]), "audiovorbis")
        self.assertEqual(build_mp.audiodsp_leave_out("esp32", named), "")
        for port in ("rp2", "stm32", "unix", "windows", "webassembly"):
            self.assertEqual(build_mp.audiodsp_leave_out(port, named[:1]), "")

    def test_a_manifest_that_names_the_library_needs_it_assembled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain, wants, variant = root / "plain", root / "wants", root / "variant.py"
            plain.mkdir()
            wants.mkdir()
            (plain / "manifest.py").write_text("c_module('.')\n")
            (wants / "manifest.py").write_text('require("palettes", library="omnipython-lib")\n')
            variant.write_text("freeze('.')\n")
            self.assertFalse(build_mp.uses_library([plain], variant))
            self.assertTrue(build_mp.uses_library([plain, wants], variant))
            variant.write_text("# needs omnipython-lib\n")
            self.assertTrue(build_mp.uses_library([plain], variant))

    def test_a_short_commit_is_refused_when_the_library_must_be_cloned(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "modules").mkdir()
            (repo / "DEPENDENCIES.lock").write_text("omnipython-lib https://example.invalid/lib.git 46e1654\n")
            saved = build_mp.REPO, build_mp.MODULES_DIR
            build_mp.REPO, build_mp.MODULES_DIR = repo, repo / "modules"
            try:
                with self.assertRaises(SystemExit) as cm:
                    build_mp.library_checkout(None)
            finally:
                build_mp.REPO, build_mp.MODULES_DIR = saved
            self.assertIn("full 40-character commit", str(cm.exception))

    def library_workspace(self, tmp):
        """A workspace with an omnipython checkout one commit past the pin, and the
        repository whose DEPENDENCIES.lock pins the first commit."""
        ws = Path(tmp) / "ws"
        lib = GitRepo.git_repo(ws / "omnipython", "f.py")
        (lib / "tools").mkdir()
        (lib / "tools" / "libbuild.py").write_text("")
        git = ["git", "-C", str(lib), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "add", "tools"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-qm", "tools"], check=True, capture_output=True)
        pinned = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "ahead"], check=True, capture_output=True)
        head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        repo = Path(tmp) / "repo"
        (repo / "modules").mkdir(parents=True)
        return ws, repo, pinned, head

    def library_checkout(self, repo, ws, commit, **kw):
        (repo / "DEPENDENCIES.lock").write_text(f"omnipython-lib https://example.invalid/lib.git {commit}\n")
        saved = build_mp.REPO, build_mp.MODULES_DIR
        build_mp.REPO, build_mp.MODULES_DIR = repo, repo / "modules"
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                return build_mp.library_checkout(ws, **kw), out.getvalue()
        finally:
            build_mp.REPO, build_mp.MODULES_DIR = saved

    def test_the_workspace_checkout_at_the_pin_is_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, repo, pinned, _head = self.library_workspace(tmp)
            subprocess.run(["git", "-C", str(ws / "omnipython"), "checkout", "-q", pinned], check=True)
            dest, _ = self.library_checkout(repo, ws, pinned)
            self.assertEqual(dest.resolve(), (ws / "omnipython").resolve())

    def test_a_workspace_checkout_past_the_pin_is_refused_naming_both_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, repo, pinned, head = self.library_workspace(tmp)
            with self.assertRaises(SystemExit) as cm:
                self.library_checkout(repo, ws, pinned)
            message = str(cm.exception)
            for want in (head, pinned, str((ws / "omnipython").resolve()), "--allow-unpinned-omnipython"):
                self.assertIn(want, message)
            self.assertFalse((repo / "modules" / ".omnipython-lib").exists())

    def test_a_link_left_to_a_checkout_past_the_pin_is_refused_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, repo, pinned, head = self.library_workspace(tmp)
            (repo / "modules" / ".omnipython-lib").symlink_to(ws / "omnipython")
            with self.assertRaises(SystemExit) as cm:
                self.library_checkout(repo, ws, pinned)
            self.assertIn(head, str(cm.exception))

    def test_the_override_takes_a_workspace_checkout_past_the_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, repo, pinned, _head = self.library_workspace(tmp)
            dest, _ = self.library_checkout(repo, ws, pinned, allow_unpinned=True)
            self.assertEqual(dest.resolve(), (ws / "omnipython").resolve())

    def test_the_command_offers_the_override(self):
        r = subprocess.run([sys.executable, str(Path(build_mp.__file__).with_name("build.py")), "--help"],
                           text=True, capture_output=True)
        self.assertIn("--allow-unpinned-omnipython", r.stdout)

    def test_a_checkout_at_the_pin_with_edits_is_linked_with_a_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, repo, pinned, _head = self.library_workspace(tmp)
            subprocess.run(["git", "-C", str(ws / "omnipython"), "checkout", "-q", pinned], check=True)
            (ws / "omnipython" / "f.py").write_text("x = 2\n")
            dest, out = self.library_checkout(repo, ws, pinned)
            self.assertEqual(dest.resolve(), (ws / "omnipython").resolve())
            self.assertIn("uncommitted changes", out)

    def test_the_build_record_names_the_library_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = GitRepo.git_repo(Path(tmp) / "lib", "libbuild.py")
            rows = build_mp.record([], lib)
            self.assertEqual(list(rows), ["omnipython-lib"])
            self.assertEqual(len(rows["omnipython-lib"]["commit"]), 40)


class MicropythonVersion(unittest.TestCase):
    """sys.version names the upstream commit's release, from tags a CI clone has to fetch."""

    def repo(self, tmp):
        def git(*a):
            subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                           check=True, capture_output=True)
        git("init", "-q")
        (Path(tmp) / "f").write_text("1")
        git("add", "f")
        git("commit", "-qm", "one")
        git("tag", "v1.30.0-preview")
        for n in "23":
            (Path(tmp) / "f").write_text(n)
            git("commit", "-qam", n)
        head = subprocess.run(["git", "-C", tmp, "rev-parse", "HEAD"], text=True, capture_output=True).stdout.strip()
        # The overlay, committed on top, as apply_patches.prepare does.
        (Path(tmp) / "f").write_text("overlay")
        git("commit", "-qam", "overlay")
        return head

    def test_version_of_the_upstream_commit_not_the_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            upstream = self.repo(tmp)
            tag, short = build_mp.micropython_version(tmp, upstream)
            self.assertEqual(tag, f"v1.30.0-preview.2.g{upstream[:10]}")
            self.assertEqual(short, upstream[:10])

    def test_only_edits_beyond_the_overlay_are_dirty(self):
        with tempfile.TemporaryDirectory() as tmp:
            upstream = self.repo(tmp)
            (Path(tmp) / "f").write_text("edited")
            self.assertTrue(build_mp.micropython_version(tmp, upstream)[0].endswith(".dirty"))

    def test_no_tags_means_no_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            upstream = self.repo(tmp)
            subprocess.run(["git", "-C", tmp, "tag", "-d", "v1.30.0-preview"], check=True, capture_output=True)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(build_mp.micropython_version(tmp, upstream))


class CircuitpythonVersion(unittest.TestCase):
    """CircuitPython's version is its git describe, which our patch series must not make -dirty."""

    def git(self, tmp, *a):
        return subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()

    def repo(self, tmp, tagged=True):
        """A checkout at its tag with our patch (a.txt) laid on it uncommitted; returns the patches."""
        t = Path(tmp)
        self.git(tmp, "init", "-q")
        (t / "a.txt").write_text("one\n")
        (t / "b.txt").write_text("one\n")
        self.git(tmp, "add", ".")
        self.git(tmp, "commit", "-qm", "one")
        if tagged:
            self.git(tmp, "tag", "11.0.0-alpha.1")
        (t / "a.txt").write_text("patched\n")
        patch = t.parent / (t.name + "-0001.patch")
        patch.write_text(self.git(tmp, "diff") + "\n")
        self.addCleanup(patch.unlink)
        return [patch]

    def test_the_patch_series_does_not_make_the_version_dirty(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.repo(tmp)
            self.assertTrue(self.git(tmp, "describe", "--tags", "--dirty").endswith("-dirty"))  # git's own answer
            self.assertEqual(build_mp.circuitpython_version(tmp, patches), "11.0.0-alpha.1")

    def test_an_edit_beyond_the_series_is_dirty(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.repo(tmp)
            (Path(tmp) / "b.txt").write_text("edited\n")
            self.assertEqual(build_mp.circuitpython_version(tmp, patches), "11.0.0-alpha.1-dirty")

    def test_an_edit_to_a_file_the_series_patches_is_dirty(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.repo(tmp)
            (Path(tmp) / "a.txt").write_text("patched and then some\n")
            self.assertEqual(build_mp.circuitpython_version(tmp, patches), "11.0.0-alpha.1-dirty")

    def test_commits_after_the_tag_and_micropython_tags_are_named_the_way_circuitpython_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.repo(tmp)
            self.git(tmp, "stash", "-q")
            (Path(tmp) / "b.txt").write_text("two\n")
            self.git(tmp, "commit", "-qam", "two")
            self.git(tmp, "tag", "v1.29.0")  # MicroPython's tags are not CircuitPython's version
            self.git(tmp, "stash", "pop", "-q")
            short = self.git(tmp, "rev-parse", "--short", "HEAD")
            version = build_mp.circuitpython_version(tmp, patches)
            self.assertRegex(version, rf"^11\.0\.0-alpha\.1-1-g{short[:5]}")
            self.assertFalse(version.endswith("-dirty"))

    def test_no_tags_means_no_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            patches = self.repo(tmp, tagged=False)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(build_mp.circuitpython_version(tmp, patches))


class FrozenManifest(unittest.TestCase):
    """A variant of ours, of a port or of a board, may bring its own manifest."""

    def test_variant_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            variants, modules = root / "variants", root / "modules"
            board = variants / "esp32" / "BOARD" / "WITH"
            board.mkdir(parents=True)
            (board / "mpconfigvariant.cmake").write_text("")
            (board / "manifest.py").write_text("")
            plain = variants / "esp32" / "BOARD" / "WITHOUT"
            plain.mkdir(parents=True)
            (plain / "mpconfigvariant.cmake").write_text("")
            port = variants / "unix" / "omnipython"
            port.mkdir(parents=True)
            (port / "manifest.py").write_text("")
            saved = build_mp.VARIANTS_DIR, build_mp.MODULES_DIR
            build_mp.VARIANTS_DIR, build_mp.MODULES_DIR = variants, modules
            try:
                fm = build_mp.frozen_manifest
                self.assertEqual(fm("esp32", "BOARD", "WITH"), board / "manifest.py")
                self.assertEqual(fm("esp32", "BOARD", "WITHOUT"), modules / "manifest.py")
                self.assertEqual(fm("esp32", "BOARD", None), modules / "manifest.py")
                self.assertEqual(fm("esp32", "OTHER", "WITH"), modules / "manifest.py")
                self.assertEqual(fm("unix", None, "omnipython"), port / "manifest.py")
                self.assertEqual(fm("unix", None, None), modules / "manifest.py")
            finally:
                build_mp.VARIANTS_DIR, build_mp.MODULES_DIR = saved


class BoardManifest(unittest.TestCase):
    """A board with a manifest of its own upstream gets it as the base."""

    def test_upstream_board_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            mp = Path(tmp)
            own = mp / "ports" / "stm32" / "boards" / "OWN"
            own.mkdir(parents=True)
            (own / "manifest.py").write_text('include("$(PORT_DIR)/boards/manifest.py")\n')
            (mp / "ports" / "stm32" / "boards" / "BARE").mkdir(parents=True)
            saved = build_mp.MP
            build_mp.MP = mp
            try:
                self.assertEqual(build_mp.board_manifest("stm32", "OWN"), own / "manifest.py")
                self.assertIsNone(build_mp.board_manifest("stm32", "BARE"))
                self.assertIsNone(build_mp.board_manifest("unix", None))
            finally:
                build_mp.MP = saved

    def test_the_manifest_takes_it_in_place_of_the_port(self):
        text = (build_mp.MODULES_DIR / "manifest.py").read_text()
        board = text.index("include(_board_manifest)")
        port = text.index('include("$(PORT_DIR)/boards/manifest.py")')
        self.assertLess(board, port)
        self.assertIn("elif options.base:", text[board:port])


class ModulePatches(unittest.TestCase, GitRepo):
    """patches/<module>/ goes on a cloned module checkout as one local commit on the pin, and a sibling is left alone."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.mod = self.git_repo(self.root / "mod")
        self.pin = subprocess.run(["git", "-C", str(self.mod), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.patches = self.root / "patches"
        (self.patches / "mod").mkdir(parents=True)
        (self.patches / "mod" / "0001-x.patch").write_text(
            "diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n")
        patcher = mock.patch.object(build_mp, "REPO", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def head(self):
        return subprocess.run(["git", "-C", str(self.mod), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def test_the_series_is_one_commit_on_the_pin_and_still_counts_as_the_pin(self):
        with contextlib.redirect_stdout(io.StringIO()):
            build_mp.patch_module("mod", self.mod, self.pin)
        self.assertEqual((self.mod / "f.py").read_text(), "x = 2\n")
        self.assertNotEqual(self.head(), self.pin)
        self.assertTrue(build_mp.patched_on(self.mod, self.pin))
        pin = build_mp.pins.Pin("mod", "https://example.invalid/mod.git", self.pin)
        with mock.patch.object(build_mp, "lock", lambda: {"mod": pin}):
            self.assertIsNone(build_mp.off_pin("mod", self.mod, self.head()))

    def test_applying_it_again_changes_nothing(self):
        with contextlib.redirect_stdout(io.StringIO()):
            build_mp.patch_module("mod", self.mod, self.pin)
            first = self.head()
            build_mp.patch_module("mod", self.mod, self.pin)
        self.assertEqual(self.head(), first)

    def test_a_series_that_is_gone_puts_the_checkout_back_on_the_pin(self):
        with contextlib.redirect_stdout(io.StringIO()):
            build_mp.patch_module("mod", self.mod, self.pin)
            (self.patches / "mod" / "0001-x.patch").unlink()
            build_mp.patch_module("mod", self.mod, self.pin)
        self.assertEqual(self.head(), self.pin)
        self.assertEqual((self.mod / "f.py").read_text(), "x = 1\n")

    def test_a_sibling_checkout_is_not_touched(self):
        link = self.root / "link"
        link.symlink_to(self.mod)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_mp.patch_module("mod", link, self.pin)
        self.assertEqual(self.head(), self.pin)
        self.assertIn("sibling checkout", out.getvalue())


class PluginHeaders(unittest.TestCase):
    """A compiler that ships GCC's plugin headers makes MicroPython build its checks plugin, which needs GMP."""

    def run_check(self, header_dir_exists, g_plus_plus_stderr, g_plus_plus_rc=1):
        calls = []
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "include").mkdir()
        header = root / ("include" if header_dir_exists else "absent") / "gcc-plugin.h"

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if "-print-file-name=plugin/include/gcc-plugin.h" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=str(header) + "\n", stderr="")
            return subprocess.CompletedProcess(cmd, g_plus_plus_rc, stdout="", stderr=g_plus_plus_stderr)

        with mock.patch.object(build_mp.subprocess, "run", fake_run), \
                mock.patch.object(build_mp.shutil, "which", lambda name: "/usr/bin/" + name):
            build_mp.check_plugin_headers("arm-none-eabi-gcc", root)
        return calls

    def test_a_missing_gmp_stops_with_the_package_names(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_check(True, "plugin/include/system.h:700:10: fatal error: gmp.h: No such file or directory")
        self.assertRegex(str(cm.exception), r"gmp\.h.*libgmp-dev libmpfr-dev libmpc-dev")

    def test_a_compiler_without_plugin_headers_is_not_checked(self):
        self.assertEqual(len(self.run_check(False, "gmp.h: No such file")), 1)

    def test_the_headers_present_pass(self):
        self.assertEqual(len(self.run_check(True, "", 0)), 2)

    def test_another_compile_error_is_left_to_the_build(self):
        self.assertEqual(len(self.run_check(True, "micropython_checks.cc:9: error: something else")), 2)


class Rp2BoardDir(unittest.TestCase):
    """Every rp2 build gets a board directory: upstream's, linked through
    unchanged, with what every build of ours adds and a variant's files where
    the port looks for them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.base = root / "mp" / "BOARD"
        self.base.mkdir(parents=True)
        for name, text in (("mpconfigboard.cmake", "set(A 1)"), ("mpconfigboard.h", "#define NAME 1"),
                           ("mpconfigvariant.cmake", "set(P 1)"), ("pins.csv", "GP0,GPIO0"), ("board.json", "{}")):
            (self.base / name).write_text(text)
        self.ours = root / "variants" / "rp2" / "BOARD" / "OURS"
        self.ours.mkdir(parents=True)
        (self.ours / "mpconfigvariant.cmake").write_text("set(Q 2)")
        self.gen = root / "gen"
        self.saved = build_mp.VARIANTS_DIR
        build_mp.VARIANTS_DIR = root / "variants"

    def tearDown(self):
        build_mp.VARIANTS_DIR = self.saved
        self.tmp.cleanup()

    def board_cmake(self):
        return (build_mp.VARIANTS_DIR / "rp2" / "board.cmake").resolve().as_posix()

    def test_every_build_gets_our_board_settings_after_upstreams(self):
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", None)
        text = (self.gen / "mpconfigboard.cmake").read_text()
        self.assertFalse((self.gen / "mpconfigboard.cmake").is_symlink())
        self.assertIn(f"include({self.base.as_posix()}/mpconfigboard.cmake)", text)
        self.assertLess(text.index(self.base.as_posix()), text.index(self.board_cmake()))
        for name in ("mpconfigboard.h", "mpconfigvariant.cmake", "pins.csv", "board.json"):
            self.assertEqual(self.gen.joinpath(name).resolve(), self.base.joinpath(name).resolve(), name)
        self.assertEqual(sorted(p.name for p in self.gen.glob("mpconfigvariant_*")), [])

    def test_an_upstream_variant_is_linked_through(self):
        (self.base / "mpconfigvariant_UP.cmake").write_text("set(U 1)")
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "UP")
        self.assertTrue((self.gen / "mpconfigvariant_UP.cmake").is_symlink())
        self.assertIn(self.board_cmake(), (self.gen / "mpconfigboard.cmake").read_text())

    def test_variant_file_only(self):
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "OURS")
        self.assertIn(self.board_cmake(), (self.gen / "mpconfigboard.cmake").read_text())
        for name in ("mpconfigboard.h", "mpconfigvariant.cmake", "pins.csv", "board.json"):
            self.assertEqual(self.gen.joinpath(name).resolve(), self.base.joinpath(name).resolve(), name)
            self.assertTrue(self.gen.joinpath(name).is_symlink(), name)
        text = (self.gen / "mpconfigvariant_OURS.cmake").read_text()
        self.assertIn(f"include({self.base.as_posix()}/mpconfigvariant.cmake OPTIONAL)", text)
        self.assertLess(text.index("mpconfigvariant.cmake OPTIONAL"), text.index(self.ours.as_posix()))
        self.assertIn(f"include({self.ours.as_posix()}/mpconfigvariant.cmake)", text)

    def test_our_pins_and_header_replace_and_follow_upstreams(self):
        (self.ours / "pins.csv").write_text("GP47,GPIO47")
        (self.ours / "mpconfigboard.h").write_text("#undef NAME")
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "OURS")
        self.assertEqual((self.gen / "pins.csv").resolve(), (self.ours / "pins.csv").resolve())
        header = (self.gen / "mpconfigboard.h").read_text()
        self.assertFalse((self.gen / "mpconfigboard.h").is_symlink())
        self.assertLess(header.index(self.base.as_posix()), header.index(self.ours.as_posix()))
        self.assertEqual((self.base / "pins.csv").read_text(), "GP0,GPIO0")  # upstream untouched

    def test_regenerates_over_an_old_directory(self):
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "OURS")
        (self.ours / "pins.csv").write_text("GP47,GPIO47")
        build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "OURS")
        self.assertEqual((self.gen / "pins.csv").resolve(), (self.ours / "pins.csv").resolve())

    def test_a_variant_that_is_not_ours_is_refused(self):
        with self.assertRaises(SystemExit):
            build_mp.rp2_board_dir(self.gen, self.base, "BOARD", "NOPE")


class PicoPlus2WBoard(unittest.TestCase):
    BOARD = "RPI_PICO2_W"
    VARIANT = "PIMORONI_PICO_PLUS2_W"
    PRODUCT = REPO / "boards" / "micropython" / "rp2" / VARIANT

    def test_legacy_variant_is_listed_with_upstream_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            mp = Path(tmp) / "micropython"
            port = mp / "ports" / "rp2"
            base = port / "boards" / self.BOARD
            base.mkdir(parents=True)
            for path in (port / "Makefile", base / "board.json", base / "mpconfigvariant_RISCV.cmake"):
                path.touch()
            with mock.patch.object(build_mp, "MP", mp):
                self.assertEqual(build_mp.variants("rp2", self.BOARD), [self.VARIANT, "RISCV"])

    def test_external_variant_still_uses_the_upstream_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / self.BOARD
            base.mkdir()
            external = root / "variants"
            variant_dir = external / "rp2" / self.BOARD / self.VARIANT
            variant_dir.mkdir(parents=True)
            hook = variant_dir / "mpconfigvariant.cmake"
            hook.touch()
            gen = root / "product"
            with mock.patch.object(build_mp, "VARIANTS_DIR", external):
                build_mp.rp2_board_dir(gen, base, self.BOARD, self.VARIANT)
            self.assertIn(f"include({base / 'mpconfigboard.cmake'})", (gen / "mpconfigboard.cmake").read_text())
            self.assertIn(f"include({hook})", (gen / f"mpconfigvariant_{self.VARIANT}.cmake").read_text())

    def test_all_gpio_names_and_peripheral_aliases_are_in_the_stock_table(self):
        pins = dict(line.split(",") for line in (self.PRODUCT / "pins.csv").read_text().splitlines()
                    if line and not line.startswith("#"))
        gpios = {f"GP{pin}": f"GPIO{pin}" for pin in range(48)}
        aliases = dict(
            USER_SW="GPIO45", BUTTON="GPIO45", A0="GPIO40", A1="GPIO41", A2="GPIO42", A3="GPIO43",
            VOLTAGE_MONITOR="GPIO43", I2C_SDA="GPIO4", I2C_SCL="GPIO5", WL_REG_ON="GPIO23",
            WL_DATA="GPIO24", WL_CS="GPIO25", WL_CLK="GPIO29", WL_GPIO0="EXT_GPIO0",
            WL_GPIO1="EXT_GPIO1", WL_GPIO2="EXT_GPIO2", LED="EXT_GPIO0", VBUS_SENSE="EXT_GPIO2",
        )
        self.assertEqual(pins, gpios | aliases)

    def test_legacy_release_wraps_product_with_clock_and_romfs(self):
        cell = rf.cell("mp-pico-plus2-w")
        self.assertEqual((cell["board"], cell["variant"]), (self.BOARD, self.VARIANT))
        self.assertEqual(rf.asset_stem(cell), "rpi_pico2_w-pimoroni_pico_plus2_w")
        storage = build_mp.release_romfs_fs("rp2", self.BOARD, self.VARIANT)
        self.assertEqual(16 * rf.MB - storage, 0x4F0000)
        self.assertEqual(build_mp.frozen_manifest("rp2", self.BOARD, self.VARIANT),
                         build_mp.MODULES_DIR / "manifest.py")
        with tempfile.TemporaryDirectory() as tmp:
            gen = Path(tmp) / self.BOARD
            upstream = build_mp.board_dir("rp2", self.BOARD)
            for romfs_bytes in (0x1000, 0x112000):
                build_mp.rp2_board_dir(gen, upstream, self.BOARD, self.VARIANT, romfs_bytes=romfs_bytes)
                cmake = (gen / "mpconfigboard.cmake").read_text()
                self.assertLess(cmake.index(str(self.PRODUCT / "mpconfigboard.cmake")),
                                cmake.index(str(build_mp.VARIANTS_DIR / "rp2" / "board.cmake")))
                self.assertIn(f"set(MICROPY_HW_ROMFS_BYTES {romfs_bytes})", cmake)
                self.assertTrue((gen / f"mpconfigvariant_{self.VARIANT}.cmake").is_file())
                for name in ("mpconfigboard.h", "pins.csv", "manifest.py", "board.json"):
                    self.assertEqual((gen / name).resolve(), self.PRODUCT / name)

    @unittest.skipUnless(shutil.which("cmake"), "CMake is needed to evaluate the board settings")
    def test_stock_cmake_defaults_and_explicit_filesystem_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            check = Path(tmp) / "check.cmake"
            check.write_text(
                'cmake_policy(SET CMP0057 NEW)\n'
                f'include("{(self.PRODUCT / "mpconfigboard.cmake").as_posix()}")\n'
                'if(NOT MICROPY_HW_FLASH_STORAGE_BYTES EQUAL expected)\n'
                '    message(FATAL_ERROR "Unexpected filesystem size: ${MICROPY_HW_FLASH_STORAGE_BYTES}")\n'
                'endif()\n'
                'if(NOT PICO_BOARD STREQUAL "pimoroni_pico_plus2_w_rp2350" OR\n'
                '   NOT PICO_PLATFORM STREQUAL "rp2350" OR NOT PICO_NUM_GPIOS EQUAL 48 OR\n'
                '   NOT MICROPY_HW_ENABLE_PSRAM OR NOT MICROPY_HW_PSRAM_CS_PIN EQUAL 47 OR\n'
                '   NOT MICROPY_PY_NETWORK_CYW43 OR NOT MICROPY_BLUETOOTH_BTSTACK OR\n'
                '   NOT "CYW43_PIO_CLOCK_DIV_INT=2" IN_LIST MICROPY_DEF_BOARD OR\n'
                '   NOT "CYW43_PIO_CLOCK_DIV_FRAC8=0" IN_LIST MICROPY_DEF_BOARD)\n'
                '    message(FATAL_ERROR "Unexpected board hardware settings")\n'
                'endif()\n'
            )
            for storage, args in ((13631488, []), (11599872, ["-DMICROPY_HW_FLASH_STORAGE_BYTES=11599872"])):
                with self.subTest(storage=storage):
                    subprocess.run(["cmake", f"-Dexpected={storage}", *args, "-P", str(check)],
                                   check=True, timeout=10)


class Rp2KeepFs(unittest.TestCase):
    """A Pico's filesystem moves when autosize works its size out again for a
    bigger image; --keep-fs holds it where a board already has it."""

    @staticmethod
    def overflow(image):
        # The linker's memory table for a 2 MB Pico at upstream's 1408 KB filesystem.
        return ("region `FLASH' overflowed by %d bytes\n"
                "Memory region         Used Size  Region Size  %%age Used\n"
                "           FLASH:     %d B       640 KB    100.00%%\n"
                "        FLASH_FS:          0 B      1408 KB      0.00%%\n" % (image - 640 * 1024, image))

    def test_a_bigger_image_moves_the_filesystem(self):
        # Two RPI_PICO images with the same modules, 62 KB apart, autosized from scratch.
        self.assertEqual(build_mp.rp2_autosize(self.overflow(1398144)), 576 * 1024)
        self.assertEqual(build_mp.rp2_autosize(self.overflow(1460560)), 512 * 1024)
        # The bigger one fits beside the smaller one's 576 KB filesystem all the same.
        self.assertLess(1460560, 2048 * 1024 - 576 * 1024)

    def test_sizes(self):
        self.assertEqual(build_mp.fs_size("589824"), 589824)
        self.assertEqual(build_mp.fs_size("576K"), 589824)
        self.assertEqual(build_mp.fs_size("576kb"), 589824)
        self.assertEqual(build_mp.fs_size("1M"), 1 << 20)

    def test_not_sizes(self):
        for text in ("", "0", "576.5K", "1000", "-4K", "big"):
            self.assertIsNone(build_mp.fs_size(text), text)


class Rp2Romfs(unittest.TestCase):
    def test_only_the_pico_plus2_w_ships_python_in_romfs(self):
        from release_firmware import CELLS

        cells = [c["id"] for c in CELLS if c["port"] == "rp2" and c.get("romfs")]
        self.assertEqual(cells, ["mp-pico-plus2-w"])

    def test_romfs_keeps_the_rp2_boot_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = build_mp.top_manifest(Path(tmp), "manifest.py", romfs_port="rp2").read_text()
        include = mock.Mock()
        exec(manifest, {"include": include})
        self.assertEqual(include.call_args.kwargs,
                         {"keep": ("_boot.py",), "keep_if_frozen": ("_omip_left_out.py", "_boot_fat.py")})

    def test_romfs_slot_reserves_headroom_without_crowding_the_app(self):
        self.assertEqual(build_mp.rp2_romfs_size(0x100001, 0x200000, 0x4B0000), 0x111000)
        self.assertEqual(build_mp.rp2_romfs_size(0x100001, 0x38F100, 0x4B0000), 0x110000)
        with self.assertRaisesRegex(SystemExit, "without moving the filesystem"):
            build_mp.rp2_romfs_size(0x100001, 0x3B0000, 0x4B0000)


class Rp2FlashHeadroom(unittest.TestCase):
    def test_reports_only_app_space_and_annotates_below_64_kib(self):
        # 2 MB flash with a 64 KiB ROMFS and 256 KiB writable filesystem.
        capacity = 1728 * 1024
        link_map = (
            "Memory Configuration\n"
            "FLASH            0x10000000         0x001b0000 xr\n"
            "FLASH_ROMFS      0x101b0000         0x00010000 xr\n"
            "FLASH_FS         0x101c0000         0x00040000 xr\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            (build / "firmware.elf.map").write_text(link_map)
            for remaining, actions in ((65535, ""), (65535, "true"), (65536, "true")):
                with self.subTest(remaining=remaining, actions=actions):
                    used = capacity - remaining
                    with (build / "firmware.bin").open("wb") as image:
                        image.truncate(used)
                    with (mock.patch.dict(os.environ, {"GITHUB_ACTIONS": actions}),
                          mock.patch("sys.stdout", new_callable=io.StringIO) as output):
                        build_mp.rp2_flash_headroom(build, "RPI_PICO")
                    log = output.getvalue()
                    self.assertIn(f"{remaining:,} bytes free", log)
                    self.assertIn(f"{used:,} of {capacity:,} bytes used", log)
                    self.assertEqual("WARNING:" in log, remaining < 65536)
                    self.assertEqual("::warning title=Flash headroom::" in log,
                                     bool(actions) and remaining < 65536)

    def test_reports_no_flash_region_for_a_ram_only_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            (build / "firmware.elf.map").write_text("RAM  0x20000000  0x00080000  xrw\n")
            with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                build_mp.rp2_flash_headroom(build, "RPI_PICO2")
            self.assertIn("RPI_PICO2: the link map has no FLASH region to report", output.getvalue())


class Rp2Speed(unittest.TestCase):
    """Every rp2 build runs its CPU at its chip's rated clock, and one that
    runs below it says so after it."""

    RP2040 = "PICO_PLATFORM:STRING=rp2040\n"
    RP2350 = "PICO_PLATFORM:STRING=rp2350-arm-s\n"

    def note(self, cache, flags):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            build_mp.rp2_speed_note(cache, flags)
        return out.getvalue()

    def test_our_board_settings_ask_for_the_fastest_clock(self):
        text = (build_mp.REPO / "variants" / "rp2" / "board.cmake").read_text()
        self.assertRegex(text, r"(?m)^set\(PICO_USE_FASTEST_SUPPORTED_CLOCK 1\)$")

    def test_rp2040_at_the_sdk_default_is_named(self):
        self.assertEqual(build_mp.rp2_cpu(self.RP2040, "C_DEFINES = -DPICO_RP2040=1"), (125, 200))
        self.assertIn("the CPU at 125 MHz; its chip is rated for 200.", self.note(self.RP2040, "C_DEFINES = -DPICO_RP2040=1"))

    def test_rp2040_at_the_fastest_clock_is_quiet(self):
        flags = "C_DEFINES = -DPICO_BOARD=\\\"pico\\\" -DPICO_USE_FASTEST_SUPPORTED_CLOCK=1 -DPICO_XIP_RAM=0"
        self.assertEqual(build_mp.rp2_cpu(self.RP2040, flags), (200, 200))
        self.assertEqual(self.note(self.RP2040, flags), "")

    def test_a_clock_given_outright_wins(self):
        flags = "-DPICO_USE_FASTEST_SUPPORTED_CLOCK=1 -DSYS_CLK_MHZ=133"
        self.assertIn("the CPU at 133 MHz", self.note(self.RP2040, flags))
        self.assertEqual(build_mp.rp2_cpu(self.RP2040, "-DSYS_CLK_HZ=200000000"), (200, 200))
        self.assertEqual(build_mp.rp2_cpu(self.RP2040, "-DSYS_CLK_KHZ=200000"), (200, 200))

    def test_rp2350_at_its_default_is_quiet(self):
        self.assertEqual(build_mp.rp2_cpu(self.RP2350, ""), (150, 150))
        self.assertEqual(self.note(self.RP2350, ""), "")

    def test_a_build_that_does_not_say_is_quiet(self):
        self.assertEqual(build_mp.rp2_cpu("", ""), (None, None))
        self.assertEqual(self.note("", ""), "")


class Esp32Autosize(unittest.TestCase):
    """An esp32 app that outgrows its partition gets a table grown to fit, with
    headroom above it, and always leaves the board a filesystem."""

    TABLE = ("# Name, Type, SubType, Offset, Size, Flags\n"
             "nvs, data, nvs, 0x9000, 0x6000\n"
             "phy_init, data, phy, 0xf000, 0x1000\n"
             "factory, app, factory, 0x10000, 0x1F0000\n")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.build = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def grow(self, image, mb=4, table=None):
        src = self.build / "partitions.csv"
        src.write_text(table or self.TABLE)
        (self.build / "sdkconfig").write_text(
            f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="{src}"\nCONFIG_ESPTOOLPY_FLASHSIZE="{mb}MB"\n')
        log = (f"Error: app partition is too small for binary micropython.bin size {hex(image)}:\n"
               "  - Part 'factory' 0/0 @ 0x10000 size 0x1f0000 (overflow 0x10)\n")
        dest = self.build / "grown.csv"
        build_mp.esp32_autosize(log, self.build, self.build, dest)
        rows = [r.split(", ") for r in dest.read_text().splitlines() if r and not r.startswith("#")]
        return {r[0]: (int(r[3], 0), int(r[4], 0)) for r in rows}

    def test_room_to_spare_keeps_the_headroom(self):
        parts = self.grow(0x2F0000)
        self.assertEqual(parts["factory"], (0x10000, 0x310000))

    def test_the_headroom_shrinks_to_leave_the_filesystem(self):
        # 0x3c1bc0 fits 0x3d0000; the 128 KB headroom would end the app at the
        # end of a 4 MB flash and leave no filesystem at all.
        offset, size = self.grow(0x3C1BC0)["factory"]
        self.assertEqual(size, 0x3D0000)
        self.assertEqual(0x400000 - (offset + size), build_mp.ESP32_MIN_VFS)

    def test_an_image_that_leaves_too_little_filesystem_fails_the_build(self):
        with self.assertRaises(SystemExit) as caught:
            self.grow(0x3D8000)
        self.assertIn("filesystem", str(caught.exception))

    def test_the_last_app_ends_on_a_sector_when_64_kb_would_not_fit(self):
        # A 4 MB table with a ROMFS between app and filesystem, as the Audio
        # Kit's had: rounding 0x3c9460 up to 64 KB leaves 112 KB of filesystem;
        # to a 4 KB sector it leaves the minimum, and the ROMFS keeps its size.
        table = ("nvs, data, nvs, 0x9000, 0x6000\n"
                 "phy_init, data, phy, 0xf000, 0x1000\n"
                 "factory, app, factory, 0x10000, 0x3C6000\n"
                 "romfs, data, 0x8f, 0x3D6000, 0x4000\n"
                 "vfs, data, fat, 0x3DA000, 0x26000\n")
        parts = self.grow(0x3C9460, table=table)
        self.assertEqual(parts["factory"], (0x10000, 0x3CC000))
        self.assertEqual(parts["romfs"], (0x3DC000, 0x4000))
        self.assertEqual(parts["vfs"], (0x3E0000, build_mp.ESP32_MIN_VFS))

    def test_an_app_with_another_after_it_keeps_64_kb_alignment(self):
        table = self.TABLE + "ota_1, app, ota_1, 0x200000, 0x10000\n"
        with self.assertRaises(SystemExit):
            self.grow(0x3C9460, table=table)

    def test_a_named_filesystem_partition_keeps_the_minimum(self):
        table = self.TABLE + "vfs, data, fat, 0x200000, 0x600000\n"
        parts = self.grow(0x7C0000, mb=8, table=table)
        offset, size = parts["vfs"]
        self.assertEqual(offset + size, 0x800000)
        self.assertGreaterEqual(size, build_mp.ESP32_MIN_VFS)
        self.assertEqual(parts["factory"][1], 0x7D0000)


class Esp32KeepFs(unittest.TestCase):
    """--keep-fs on esp32 sizes the app partition so the filesystem is the last
    SIZE of the flash, where a board flashed with the same size has it."""

    TABLE = Esp32Autosize.TABLE

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def keep(self, fs, mb=8, table=None, src=None):
        if src is None:
            src = self.dir / "partitions.csv"
            src.write_text(table or self.TABLE)
        dest = build_mp.esp32_keep_fs(src, mb * 1024 * 1024, fs, self.dir / "kept.csv")
        return {r[0]: (int(r[3], 0), int(r[4], 0)) for r in build_mp.esp32_table_rows(dest)}

    def test_a_table_kept_at_its_own_size_is_unchanged(self):
        for variant, fs, mb in (("ESP32_GENERIC_P4/P4X_EYE", 0x6D0000, 16), ("ESP32_GENERIC/AUDIO_KIT", 0x26000, 4)):
            src = build_mp.VARIANTS_DIR / "esp32" / variant / "partitions.csv"
            before = {r[0]: (int(r[3], 0), int(r[4], 0)) for r in build_mp.esp32_table_rows(src)}
            self.assertEqual(self.keep(fs, mb, src=src), before, variant)

    def test_partitions_after_the_app_follow_it(self):
        parts = self.keep(2688 * 1024, table=self.TABLE + "coredump, data, coredump, 0x200000, 0x10000\n")
        self.assertEqual(parts["factory"], (0x10000, 0x540000))
        self.assertEqual(parts["coredump"], (0x550000, 0x10000))

    def test_a_named_filesystem_is_the_end_of_the_flash(self):
        parts = self.keep(0x200000, table=self.TABLE + "vfs, data, fat, 0x200000, 0x200000\n")
        self.assertEqual(parts["vfs"], (0x600000, 0x200000))
        self.assertEqual(parts["factory"], (0x10000, 0x5F0000))

    def test_an_image_that_outgrows_it_is_told_what_fits(self):
        table = self.dir / "kept.csv"
        self.keep(2688 * 1024, table=self.TABLE + "coredump, data, coredump, 0x200000, 0x10000\n")
        log = "Error: app partition is too small for binary micropython.bin size 0x560000:\n"
        # 0x560000 of app, the coredump after it: 0x800000 - 0x10000 - 0x560000 - 0x10000 is left.
        self.assertEqual(build_mp.esp32_keep_fs_fits(log, table, 0x800000), 0x280000)
        self.assertEqual(build_mp.esp32_keep_fs_fits(log.replace("0x560000", "0x7F0000"), table, 0x800000), 0)
        self.assertIsNone(build_mp.esp32_keep_fs_fits("error: something else", table, 0x800000))

    def test_tables_it_cannot_size_are_refused(self):
        ota = self.TABLE.replace("factory, app, factory", "ota_0, app, ota_0") + "ota_1, app, ota_1, 0x200000, 0x1F0000\n"
        middle = self.TABLE + "vfs, data, fat, 0x200000, 0x100000\ncoredump, data, coredump, 0x300000, 0x10000\n"
        for table in (ota, middle):
            with self.assertRaises(SystemExit):
                self.keep(0x100000, table=table)
        with self.assertRaises(SystemExit):
            self.keep(0x7F0000)   # no room left for the app


class Esp32Lcd7Board(unittest.TestCase):
    """The LCD_7 release and legacy CLI build from the stock board folder."""

    def test_legacy_variant_wraps_the_product_board(self):
        c = rf.cell("mp-s3-lcd7")
        board, variant = c["board"], c["variant"]
        product = build_mp.esp32_product_board(board, variant)
        self.assertEqual(build_mp.esp32_chip(product), "esp32s3")
        self.assertIn(variant, build_mp.variants("esp32", board))
        self.assertIsNone(build_mp.esp32_product_board(board, "SPIRAM_OCT"))
        self.assertEqual(build_mp.frozen_manifest("esp32", board, variant),
                         build_mp.MODULES_DIR / "manifest.py")
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            module = build / "module"
            component = module / "components" / "lcd"
            component.mkdir(parents=True)
            (component / "CMakeLists.txt").touch()
            (module / "sdkconfig").write_text("CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM=40\n")
            table = build_mp.esp32_table(c["chip"], board, variant)
            fragment, sources = build_mp.esp32_fragment(c["chip"], [module], board, variant, c["flash"], table)
            self.assertEqual(sources[-2:], [module / "sdkconfig", product / "sdkconfig.board"])
            self.assertLess(fragment.index("CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM=40"),
                            fragment.index("CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM=24"))
            self.assertIn('CONFIG_ESPTOOLPY_FLASHSIZE="8MB"', fragment)
            self.assertIn(f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="{table}"', fragment)
            sdkconfig = build / "sdkconfig.pydevices"
            sdkconfig.write_text(fragment)
            gen = build / board
            build_mp.esp32_board_dir(gen, product, board, variant, sdkconfig, [module], romfs=True)
            cmake = (gen / "mpconfigboard.cmake").read_text()
            self.assertIn(str(product / "mpconfigboard.cmake"), cmake)
            self.assertIn(f"EXTRA_COMPONENT_DIRS {component}", cmake)
            self.assertIn(str(product / "mpconfigboard.h"), (gen / "mpconfigboard.h").read_text())
            hook = build_mp.board_variant_dir("esp32", board, variant) / "mpconfigvariant.cmake"
            variant_cmake = (gen / f"mpconfigvariant_{variant}.cmake").read_text()
            self.assertIn(f"include({hook})", variant_cmake)
            self.assertIn("MICROPY_VFS_ROM=1", variant_cmake)
            self.assertIn("set(AUDIODSP_GRAPH_IRAM 1)", hook.read_text())
            self.assertIn('MICROPY_HW_BOARD_NAME="Generic ESP32S3 module with Octal-SPIRAM"', hook.read_text())


class Esp32S3ProductBoards(unittest.TestCase):
    """The legacy T-Embed and LCD-4.3 builds wrap their stock board folders."""

    def test_legacy_variants_keep_their_release_settings(self):
        for cell, variant, folder, flash in (
            ("mp-s3-tembed", "T_EMBED", "LILYGO_T_EMBED_S3", "16MB"),
            ("mp-s3-lcd43", "LCD_4_3", "WAVESHARE_ESP32_S3_TOUCH_LCD_4_3", "8MB"),
        ):
            with self.subTest(cell=cell), tempfile.TemporaryDirectory() as tmp:
                c = rf.cell(cell)
                board = "ESP32_GENERIC_S3"
                self.assertEqual((c["board"], c["variant"], c["flash"]), (board, variant, flash))
                self.assertEqual(rf.asset_stem(c), f"esp32_generic_s3-{variant.lower()}")
                self.assertIn(variant, build_mp.variants("esp32", board))
                self.assertIsNone(build_mp.esp32_product_board("ESP32_GENERIC_S31", variant))
                product = build_mp.esp32_product_board(board, variant)
                self.assertEqual(product.name, folder)
                self.assertEqual(build_mp.esp32_chip(product), "esp32s3")
                self.assertEqual(build_mp.frozen_manifest("esp32", board, variant),
                                 build_mp.MODULES_DIR / "manifest.py")
                self.assertIn(f"CONFIG_ESPTOOLPY_FLASHSIZE_{flash}=y",
                              (product / "sdkconfig.flash").read_text())
                root = Path(tmp)
                module = root / "module"
                module.mkdir()
                module_config = module / "sdkconfig"
                module_config.write_text("CONFIG_SPI_FLASH_AUTO_SUSPEND=n\n")
                table = build_mp.esp32_table(c["chip"], board, variant)
                fragment, sources = build_mp.esp32_fragment(c["chip"], [module], board, variant, flash, table)
                self.assertIn(f'CONFIG_ESPTOOLPY_FLASHSIZE="{flash}"', fragment)
                self.assertIn(f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="{table}"', fragment)
                if variant == "T_EMBED":
                    self.assertEqual(sources[-2:], [module_config, product / "sdkconfig.board"])
                    self.assertTrue(fragment.strip().endswith(
                        "CONFIG_SPI_FLASH_AUTO_SUSPEND=y\nCONFIG_SPI_FLASH_AUTO_CHECK_SUSPEND_STATUS=y"))
                else:
                    self.assertEqual(sources[-1], module_config)
                no_flash, _ = build_mp.esp32_fragment(c["chip"], [], board, variant, None, table)
                self.assertNotIn("CONFIG_ESPTOOLPY_FLASHSIZE", no_flash)

                sdkconfig = root / "sdkconfig.pydevices"
                sdkconfig.write_text(fragment)
                gen = root / board
                build_mp.esp32_board_dir(gen, product, board, variant, sdkconfig, [module], romfs=True)
                self.assertIn(f"include({product / 'mpconfigboard.cmake'})",
                              (gen / "mpconfigboard.cmake").read_text())
                self.assertIn(str(product / "mpconfigboard.h"), (gen / "mpconfigboard.h").read_text())
                hook = build_mp.board_variant_dir("esp32", board, variant) / "mpconfigvariant.cmake"
                variant_cmake = (gen / f"mpconfigvariant_{variant}.cmake").read_text()
                self.assertIn(f"include({hook})", variant_cmake)
                self.assertIn("MICROPY_VFS_ROM=1", variant_cmake)
                self.assertIn('MICROPY_HW_BOARD_NAME="Generic ESP32S3 module with Octal-SPIRAM"', hook.read_text())


class Esp32S3DebugBoard(unittest.TestCase):
    BOARD = "ESP32_GENERIC_S3"
    VARIANT = "SPIRAM_OCT_DEBUG"
    PRODUCT = REPO / "boards" / "micropython" / "esp32" / "ESP32_GENERIC_S3_SPIRAM_OCT_DEBUG"

    def test_legacy_variant_wraps_stock_debug_settings_and_keeps_the_s3_table(self):
        board, variant = self.BOARD, self.VARIANT
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(build_mp, "MP", Path(tmp) / "stock"):
            self.assertIn(variant, build_mp.variants("esp32", board))
            self.assertEqual(build_mp.esp32_product_board(board, variant), self.PRODUCT)
            self.assertIsNone(build_mp.esp32_product_board(board, "SPIRAM_OCT"))
            self.assertEqual(build_mp.frozen_manifest("esp32", board, variant),
                             build_mp.MODULES_DIR / "manifest.py")
            table = build_mp.esp32_table("esp32s3", board, variant)
            self.assertEqual(table, build_mp.VARIANTS_DIR / "esp32" / "partitions.esp32s3.csv")
            for coredump in (False, True):
                with self.subTest(coredump=coredump):
                    fragment, _ = build_mp.esp32_fragment("esp32s3", [], board, variant, None, table, coredump)
                    self.assertIn(f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="{table}"', fragment)
                    self.assertNotIn("CONFIG_ESPTOOLPY_FLASHSIZE", fragment)
                    self.assertEqual("CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=y" in fragment, coredump)
                    sdkconfig = Path(tmp) / "sdkconfig.pydevices"
                    sdkconfig.write_text(fragment)
                    gen = Path(tmp) / board
                    build_mp.esp32_board_dir(gen, self.PRODUCT, board, variant, sdkconfig, [])
                    self.assertIn(f"include({self.PRODUCT / 'mpconfigboard.cmake'})",
                                  (gen / "mpconfigboard.cmake").read_text())
                    variant_cmake = (gen / f"mpconfigvariant_{variant}.cmake").read_text()
                    hook = build_mp.board_variant_dir("esp32", board, variant) / "mpconfigvariant.cmake"
                    self.assertLess(variant_cmake.index(f"include({hook})"), variant_cmake.index(str(sdkconfig)))
                    self.assertIn('include(${MICROPY_BOARD_DIR}/mpconfigvariant.cmake)', hook.read_text())
                    self.assertEqual((gen / "mpconfigvariant.cmake").resolve(),
                                     self.PRODUCT / "mpconfigvariant.cmake")

    def test_stock_board_selects_a_partition_for_its_flash_coredump(self):
        product = self.PRODUCT
        self.assertEqual(build_mp.esp32_chip(product), "esp32s3")
        cmake = (product / "mpconfigboard.cmake").read_text()
        self.assertIn("if(NOT MICROPY_BOARD_VARIANT)", cmake)
        self.assertIn("CONFIG_PARTITION_TABLE_CUSTOM_FILENAME", cmake)
        self.assertIn("${CMAKE_CURRENT_LIST_DIR}/partitions.csv", cmake)
        variant = (product / "mpconfigvariant.cmake").read_text()
        for setting in ("sdkconfig.240mhz", "sdkconfig.spiram_oct", "sdkconfig.jtag_coredump",
                        "MICROPY_HW_ENABLE_USBDEV=0"):
            self.assertIn(setting, variant)
        header = (product / "mpconfigboard.h").read_text()
        self.assertIn('"Generic ESP32S3 module with Octal-SPIRAM (JTAG debug)"', header)
        self.assertIn("#define MICROPY_HW_ENABLE_UART_REPL (1)", header)
        for setting in ("ENABLE_TO_FLASH", "DATA_FORMAT_ELF", "CHECKSUM_CRC32"):
            self.assertIn(f"CONFIG_ESP_COREDUMP_{setting}=y", (product / "sdkconfig.jtag_coredump").read_text())
        table = product / "partitions.csv"
        self.assertEqual(build_mp.esp32_table_rows(table), build_mp.esp32_table_rows(
            build_mp.esp32_table("esp32s3", self.BOARD, self.VARIANT)))
        self.assertIn(["coredump", "data", "coredump", "0x200000", "0x10000", ""],
                      build_mp.esp32_table_rows(table))


class Esp32ClassicProductBoards(unittest.TestCase):
    """The classic product folders supply static settings to the legacy builds."""

    def test_legacy_variants_keep_their_release_settings(self):
        board = "ESP32_GENERIC"
        for cell, variant, folder, flash, manifest in (
            ("mp-esp32-audiokit", "AUDIO_KIT", "AI_THINKER_ESP32_AUDIO_KIT", "4MB",
             "variants/esp32/ESP32_GENERIC/AUDIO_KIT/manifest.py"),
            ("mp-esp32-pico", "QTPY_PICO", "ADAFRUIT_QTPY_ESP32_PICO", "8MB", "modules/manifest.py"),
        ):
            with self.subTest(cell=cell), tempfile.TemporaryDirectory() as tmp:
                c = rf.cell(cell)
                self.assertEqual((c["board"], c["variant"], c["flash"], c["offset"]), (board, variant, flash, 0x1000))
                self.assertEqual(rf.asset_stem(c), f"esp32_generic-{variant.lower()}")
                self.assertIn(variant, build_mp.variants("esp32", board))
                self.assertIsNone(build_mp.esp32_product_board("ESP32_GENERIC_S3", variant))
                product = build_mp.esp32_product_board(board, variant)
                self.assertEqual(product.name, folder)
                self.assertEqual(build_mp.esp32_chip(product), "esp32")
                self.assertEqual(build_mp.frozen_manifest("esp32", board, variant), build_mp.REPO / manifest)
                self.assertIn(f"CONFIG_ESPTOOLPY_FLASHSIZE_{flash}=y", (product / "sdkconfig.flash").read_text())
                self.assertIn('include("$(PORT_DIR)/boards/manifest.py")', (product / "manifest.py").read_text())

                root = Path(tmp)
                module = root / "module"
                module.mkdir()
                module_config = module / "sdkconfig"
                module_config.write_text("CONFIG_SPIRAM_SPEED_40M=y\n")
                table = build_mp.esp32_table(c["chip"], board, variant)
                fragment, sources = build_mp.esp32_fragment(c["chip"], [module], board, variant, flash, table)
                stock_config = product / "sdkconfig.board"
                self.assertLess(sources.index(module_config), sources.index(stock_config))
                self.assertIn("CONFIG_SPIRAM_SPEED_40M=n", stock_config.read_text())
                self.assertIn(f'CONFIG_ESPTOOLPY_FLASHSIZE="{flash}"', fragment)
                no_flash, _ = build_mp.esp32_fragment(c["chip"], [], board, variant, None, table)
                self.assertNotIn("CONFIG_ESPTOOLPY_FLASHSIZE", no_flash)

                gen = root / board
                sdkconfig = root / "sdkconfig.pydevices"
                sdkconfig.write_text(fragment)
                build_mp.esp32_board_dir(gen, product, board, variant, sdkconfig, [module], romfs=table is None)
                self.assertIn(f"include({product / 'mpconfigboard.cmake'})",
                              (gen / "mpconfigboard.cmake").read_text())
                legacy = build_mp.board_variant_dir("esp32", board, variant)
                hook = legacy / "mpconfigvariant.cmake"
                variant_cmake = (gen / f"mpconfigvariant_{variant}.cmake").read_text()
                self.assertIn(f"include({hook})", variant_cmake)
                self.assertIn('MICROPY_HW_BOARD_NAME="Generic ESP32 module with SPIRAM"', hook.read_text())
                if variant == "AUDIO_KIT":
                    self.assertEqual(table, legacy / "partitions.csv")
                    self.assertEqual(sources[-2:], [stock_config, legacy / "sdkconfig"])
                    self.assertNotIn("CONFIG_ETH_USE_ESP32_EMAC", stock_config.read_text())
                    self.assertIn("CONFIG_ETH_USE_ESP32_EMAC=n", fragment)
                    self.assertIn("MICROPY_VFS_ROM=1", hook.read_text())
                    self.assertIn("set(JPEGIO_ENCODER OFF)", hook.read_text())
                else:
                    self.assertIsNone(table)
                    self.assertEqual(sources[-1], stock_config)
                    self.assertIn("MICROPY_VFS_ROM=1", variant_cmake)


class Esp32P4ProductBoards(unittest.TestCase):
    """Stock P4 board folders also supply the legacy release builds."""

    def test_release_variants_keep_their_selectors_and_board_defaults(self):
        for cell_id, variant, flash, seed, override in (
            ("mp-p4-devkit", "WIFI6_DEV_KIT_H2", "16MB", "partitions.csv", None),
            ("mp-p4-eye", "P4X_EYE", "16MB", "partitions.csv", "CONFIG_SPIRAM_XIP_FROM_PSRAM=n"),
            ("mp-p4-panel", "PRE_REV3_C6_WIFI", "32MB", "partitions.esp32p4.csv",
             "CONFIG_CACHE_L2_CACHE_256KB=y"),
        ):
            with self.subTest(cell=cell_id), tempfile.TemporaryDirectory() as tmp:
                c = rf.cell(cell_id)
                board = "ESP32_GENERIC_P4"
                self.assertEqual((c["board"], c["variant"], c["flash"]), (board, variant, flash))
                self.assertEqual(rf.asset_stem(c), f"esp32_generic_p4-{variant.lower()}")
                product = build_mp.esp32_product_board(board, variant)
                generic_panel = cell_id == "mp-p4-panel"
                if generic_panel:
                    self.assertIsNone(product)
                    self.assertEqual(rf.product(c), "esp32_generic_p4-pre_rev3_c6_wifi")
                base = product or build_mp.board_dir("esp32", board)
                self.assertEqual(build_mp.esp32_chip(base), "esp32p4")
                self.assertIsNone(build_mp.esp32_product_board(board, "C6_WIFI"))

                root = Path(tmp)
                module_config = root / "sdkconfig"
                module_config.write_text("CONFIG_SPIRAM_XIP_FROM_PSRAM=y\nCONFIG_CACHE_L2_CACHE_256KB=n\n")
                table = build_mp.esp32_table(c["chip"], board, variant)
                self.assertEqual(table.name, seed)
                fragment, sources = build_mp.esp32_fragment(c["chip"], [root], board, variant, flash, table)
                self.assertIn(f'CONFIG_ESPTOOLPY_FLASHSIZE="{flash}"', fragment)
                self.assertIn(f'CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="{table}"', fragment)
                if override:
                    tuning = (build_mp.VARIANTS_DIR / "esp32" / board / variant / "sdkconfig"
                              if generic_panel else product / "sdkconfig.board")
                    self.assertEqual(sources[-2:], [module_config, tuning])
                    self.assertIn(override, fragment[fragment.index(f"# from {tuning}"):])
                else:
                    self.assertEqual(sources[-1], module_config)

                frag = root / "sdkconfig.pydevices"
                frag.write_text(fragment)
                gen = root / board
                build_mp.esp32_board_dir(gen, base, board, variant, frag, [], romfs=True)
                self.assertIn(f"include({base / 'mpconfigboard.cmake'})",
                              (gen / "mpconfigboard.cmake").read_text())
                hook = base / f"mpconfigvariant_{variant}.cmake"
                legacy = build_mp.board_variant_dir("esp32", board, variant)
                if legacy:
                    hook = legacy / "mpconfigvariant.cmake"
                self.assertIn(f"include({hook})\nlist(APPEND SDKCONFIG_DEFAULTS {frag})",
                              (gen / f"mpconfigvariant_{variant}.cmake").read_text())
                if variant == "WIFI6_DEV_KIT_H2":
                    self.assertIn("board_init.c", hook.read_text())
                    self.assertIn(str(legacy / "mpconfigboard.h"), (gen / "mpconfigboard.h").read_text())
                    self.assertEqual(build_mp.frozen_manifest("esp32", board, variant), legacy / "manifest.py")
                else:
                    self.assertEqual(build_mp.frozen_manifest("esp32", board, variant),
                                     build_mp.MODULES_DIR / "manifest.py")

    def test_only_radio_free_p4_variants_disable_wifi_remote_and_hosted(self):
        for variant in (None, "PRE_REV3", "C5_WIFI", "C6_WIFI",
                        "PRE_REV3_C5_WIFI", "PRE_REV3_C6_WIFI", "WIFI6_DEV_KIT_H2", "P4X_EYE"):
            with self.subTest(variant=variant):
                fragment, _ = build_mp.esp32_fragment(
                    "esp32p4", [], "ESP32_GENERIC_P4", variant, None, None)
                no_radio = variant in (None, "PRE_REV3")
                self.assertEqual("CONFIG_ESP_WIFI_REMOTE_ENABLED=n" in fragment, no_radio)
                self.assertEqual("CONFIG_ESP_HOSTED_ENABLED=n" in fragment, no_radio)

    def test_devkit_full_speed_selectors_share_the_stock_board(self):
        board = "ESP32_GENERIC_P4"
        h2 = build_mp.esp32_product_board(board, "WIFI6_DEV_KIT_H2")
        self.assertEqual(build_mp.esp32_product_board(board, "WIFI6_DEV_KIT"), h2)
        self.assertIn("WIFI6_DEV_KIT", build_mp.variants("esp32", board))
        self.assertIn("WIFI6_DEV_KIT_H2", build_mp.variants("esp32", board))
        self.assertNotIn("MICROPY_HW_USB_HS", (h2 / "mpconfigboard.h").read_text())
        self.assertNotIn("MICROPY_BOARD_STARTUP", (h2 / "mpconfigboard.h").read_text())
        self.assertEqual(build_mp.frozen_manifest("esp32", board, "WIFI6_DEV_KIT"),
                         build_mp.MODULES_DIR / "manifest.py")


class Esp32ReleaseRomfs(unittest.TestCase):
    """ESP32 releases share the old app slot with ROMFS and keep the filesystem."""

    FILESYSTEMS = {
        "mp-p4-devkit": (0x9C0000, 6553600),
        "mp-p4-panel": (0x9C0000, 23330816),
        "mp-p4-eye": (0x9C0000, 6553600),
        "mp-s31-box": (0x810000, 8323072),
        "mp-s31-zero": (0x810000, 25100288),
        "mp-s3-lcd7": (0x5C0000, 2359296),
        "mp-s3-lcd43": (0x5C0000, 2359296),
        "mp-s3-octal": (0x8A0000, 7733248),
        "mp-s3-octal-8mb": (0x5C0000, 2359296),
        "mp-s3-16mb": (0x8A0000, 7733248),
        "mp-s3": (0x5C0000, 2359296),
        "mp-s3-tembed": (0x8A0000, 7733248),
        "mp-xiao-c5": (0x5D0000, 2293760),
        "mp-esp32-pico": (0x610000, 2031616),
        "mp-esp32-audiokit": (0x3DA000, 155648),
    }

    def test_the_board_without_psram_keeps_its_python_frozen(self):
        c = rf.cell("mp-s3-8mb")
        self.assertFalse(c.get("romfs"))
        self.assertIsNone(build_mp.release_romfs_fs("esp32", c["board"], c["variant"], c["flash"]))

    def test_each_release_keeps_its_filesystem_and_coredump(self):
        mp = Path(os.environ["MPY_DIR"]) if "MPY_DIR" in os.environ else build_mp.MP
        for cell_id, (fs_start, fs_size) in self.FILESYSTEMS.items():
            with self.subTest(cell=cell_id), tempfile.TemporaryDirectory() as tmp:
                c = rf.cell(cell_id)
                flash = int(c["flash"][:-2]) * rf.MB
                self.assertEqual(rf.size_bytes(c.get("fs")), fs_size)
                self.assertTrue(c.get("romfs"))
                self.assertEqual(build_mp.release_romfs_fs("esp32", c["board"], c["variant"], c["flash"]), fs_size)
                src = build_mp.esp32_table(c["chip"], c["board"], c["variant"])
                if src is None:
                    # The S31 uses the same layout with a bigger factory slot.
                    src = mp / "ports/esp32/partitions-4MiBplus.csv"
                    if not src.is_file():
                        src = Path(tmp) / "upstream.csv"
                        src.write_text(Esp32KeepFs.TABLE)
                kept = build_mp.esp32_keep_fs(src, flash, fs_size, Path(tmp) / "kept.csv")
                dest = Path(tmp) / "romfs.csv"
                a_size, r_size = 0x100001, 0x80001
                at, slot = build_mp.esp32_romfs_layout(kept, dest, a_size, r_size, flash, add=True)
                rows = {row[0]: tuple(map(build_mp.esp32_bytes, row[3:5]))
                        for row in build_mp.esp32_table_rows(dest)}
                app_at, app_slot = rows["factory"]
                self.assertEqual((app_at, app_at + app_slot), (0x10000, at))
                self.assertEqual(rows["romfs"], (at, slot))
                self.assertGreaterEqual(app_slot, a_size)
                self.assertGreaterEqual(slot, r_size)
                end = at + slot
                dump_size = 0x20000 if cell_id == "mp-s31-box" else (0x10000 if c["chip"] == "esp32s3" else 0)
                if dump_size:
                    self.assertEqual(rows["coredump"], (fs_start - dump_size, dump_size))
                    self.assertEqual(end, fs_start - dump_size)
                    end += dump_size
                self.assertEqual(end, fs_start)
                self.assertEqual(rows.get("vfs", (end, flash - end)), (fs_start, fs_size))

    def test_small_flash_and_other_variants_keep_freezing(self):
        self.assertIsNone(build_mp.release_romfs_fs("esp32", "ESP32_GENERIC_S3", None, "4MB"))
        self.assertIsNone(build_mp.release_romfs_fs("esp32", "ESP32_GENERIC", "OTA", "8MB"))


class Stm32M4Slot(unittest.TestCase):
    """An Arduino GIGA firmware that overflows its 1,280 KB region is built
    again over the M4 core's flash, without OpenAMP; and no GIGA image may
    leave a runnable vector table where the M4 starts at reset."""

    LD = ("MEMORY\n{\n"
          "    FLASH_TEXT (rx) : ORIGIN = 0x08040000, LENGTH = 1280K   /* CM7 firmware */\n"
          "    FLASH_CM4 (rx)  : ORIGIN = 0x08180000, LENGTH = 512K    /* CM4 firmware */\n"
          "}\n")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.base = root / "mp" / "ARDUINO_GIGA"
        self.base.mkdir(parents=True)
        (self.base / "stm32h747.ld").write_text(self.LD)
        (self.base / "mpconfigboard.mk").write_text("MICROPY_PY_OPENAMP = 1")
        self.build = root / "build"
        self.gen = self.build / "ARDUINO_GIGA"

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_overflow_is_read_from_the_linkers_message(self):
        log = "arm-none-eabi/bin/ld: region `FLASH_TEXT' overflowed by 172404 bytes\ncollect2: error"
        self.assertEqual(build_mp.stm32_overflow(log), 172404)
        self.assertIsNone(build_mp.stm32_overflow("region `RAM' overflowed by 12 bytes"))

    def test_the_grown_region_covers_the_m4_slot_and_drops_openamp(self):
        build_mp.stm32_plain_board_dir(self.gen, self.base)
        build_mp.stm32_m4_slot(self.build, self.gen, self.base, "ARDUINO_GIGA", None)
        ld = (self.build / "stm32h747_m4_slot.ld").read_text()
        self.assertIn("ORIGIN = 0x08040000, LENGTH = 1792K", ld)
        self.assertNotIn("FLASH_CM4", ld)
        mk = (self.build / build_mp.M4_SLOT_MK).read_text()
        self.assertIn("MICROPY_PY_OPENAMP = 0", mk)
        self.assertIn("MICROPY_PY_OPENAMP_REMOTEPROC = 0", mk)
        self.assertIn("$(patsubst %/stm32h747.ld,", mk)
        self.assertIn(f"include {(self.build / build_mp.M4_SLOT_MK).as_posix()}",
                      (self.gen / "mpconfigvariant.mk").read_text())
        self.assertEqual((self.base / "stm32h747.ld").read_text(), self.LD)  # upstream untouched

    def test_a_linker_script_laid_out_otherwise_is_refused(self):
        (self.base / "stm32h747.ld").write_text("MEMORY { FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 2048K }")
        build_mp.stm32_plain_board_dir(self.gen, self.base)
        with self.assertRaises(SystemExit):
            build_mp.stm32_m4_slot(self.build, self.gen, self.base, "ARDUINO_GIGA", None)

    # The vector table (stack, reset, NMI, HardFault) at 0x08100000 in each
    # GIGA image we had on 11-06, and whether the build must refuse it.
    IMAGES = {
        "lean, ran": ((0xF880B508, 0xF8D021FC, 0x68522214, 0x20004790), False),
        "display+audio release, ran": ((0x1A3FFF9B, 0x4404D0F3, 0x407FF425, 0x0080F020), False),
        "display+audio, earlier": ((0xF0232100, 0xB118BC3F, 0x718CF44F, 0xBF48F009), False),
        "display+audio+USB, ran": ((0xF5044629, 0xF7FC70E5, 0x4633FB7A, 0xE7349A05), False),
        "autosize test, HardFault in SDRAM": ((0x4E2A300D, 0xF043BF18, 0xF8DF0301, 0x603A80B4), True),
        "ulab, hung at the DAC": ((0xD0522E00, 0x92014630, 0xF98AF03D, 0x9A011A20), True),
        "ulab moved 16 bytes, ran": ((0xF8030302, 0xBB4D1C01, 0x1E9C2130, 0x1C02F803), False),
    }

    def test_flash_headroom_uses_the_linked_layout_and_image_size(self):
        self.build.mkdir()
        image = self.build / "firmware0.bin"
        for grown, region in ((False, 1280), (True, 1792)):
            for remaining in (65535, 65536):
                with self.subTest(grown=grown, remaining=remaining):
                    used = region * 1024 - remaining
                    with image.open("wb") as out:
                        out.truncate(used)
                    with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                        build_mp.stm32_flash_headroom(image, "ARDUINO_GIGA", grown)
                    log = output.getvalue()
                    self.assertIn(f"{remaining:,} bytes free", log)
                    self.assertIn(f"{used:,} of {region * 1024:,} bytes used", log)
                    self.assertEqual("WARNING" in log, remaining < 65536)

    def _image(self, words):
        image = self.build / "firmware0.bin"
        self.build.mkdir(parents=True, exist_ok=True)
        off = build_mp.STM32_M4_BOOT_DEFAULT - 0x08040000
        image.write_bytes(bytes(off) + struct.pack("<IIII", *words))
        return image

    def test_the_m4_boot_words(self):
        image = self._image((1, 2, 3, 4))
        self.assertEqual(build_mp.stm32_m4_boot_words(image, 0x08040000), (1, 2, 3, 4))
        image.write_bytes(bytes(build_mp.STM32_M4_BOOT_DEFAULT - 0x08040000))
        self.assertIsNone(build_mp.stm32_m4_boot_words(image, 0x08040000))

    def test_each_image_we_had_is_refused_or_passed(self):
        for name, (words, refused) in self.IMAGES.items():
            with self.subTest(name):
                self.assertEqual(build_mp.m4_reaches_memory(*words), refused)

    def test_a_harmless_reset_with_a_hardfault_handler_in_flash_is_refused(self):
        self.assertTrue(build_mp.m4_reaches_memory(0xF0000000, 0xF0000001, 0, 0x08100101))

    def test_a_stack_in_memory_is_refused_whatever_the_reset_address(self):
        self.assertTrue(build_mp.m4_reaches_memory(0x24080000, 0xF0000001, 0, 0xF0000001))
        self.assertTrue(build_mp.m4_reaches_memory(0xD0522E00, 0xF0000001, 0, 0xF0000001))

    def test_the_m7s_tightly_coupled_memory_is_out_of_the_m4s_reach(self):
        self.assertFalse(build_mp.m4_reaches_memory(0x20010000, 0x00000101, 0, 0x20004791))

    # Where the padding function sits in the fake images below, well before the
    # M4's address, as it does in a real GIGA image.
    PAD_AT = 0x080405ED

    def _code(self, windows):
        """An image whose code before the M4's address is *windows*, 16-byte
        vector tables in order, the last one at the address."""
        off = build_mp.STM32_M4_BOOT_DEFAULT - 0x08040000
        body = b"".join(struct.pack("<IIII", *w) for w in windows)
        image = self.build / "firmware0.bin"
        self.build.mkdir(parents=True, exist_ok=True)
        image.write_bytes(bytes(off + 16 - len(body)) + body + bytes(64))
        return image

    def test_a_refused_image_is_padded_until_one_passes(self):
        ulab = self.IMAGES["ulab, hung at the DAC"][0]
        moved = self.IMAGES["ulab moved 16 bytes, ran"][0]
        # 64 bytes of literal pool full of flash addresses, and code before it.
        pool = (0x081F3C58, 0x081DF094, 0x081DD7B0, 0x081DCF18)
        windows = [moved] + [pool] * 4 + [ulab]
        image = self._code(windows)
        links = []

        def relink(pad):
            links.append(pad)
            # Each 16 bytes of padding brings the window before to the address.
            self._code(windows[:len(windows) - pad // 16])
            return 0

        pad, words, refused = build_mp.stm32_m4_settle(image, 0x08040000, 0, lambda: self.PAD_AT, relink)
        self.assertEqual((pad, words, refused), (80, moved, ulab))
        self.assertEqual(links, [80])  # read off the image: one relink, not five

    def test_a_prediction_the_relink_doesnt_bear_out_is_tried_again(self):
        ulab = self.IMAGES["ulab, hung at the DAC"][0]
        moved = self.IMAGES["ulab moved 16 bytes, ran"][0]
        image = self._code([moved, moved, ulab])
        links = []

        def relink(pad):
            links.append(pad)
            # The first relink moves the code less than the image said it would.
            self._code([moved, ulab] if pad == 16 else [ulab, moved])
            return 0

        pad, words, _refused = build_mp.stm32_m4_settle(image, 0x08040000, 0, lambda: self.PAD_AT, relink)
        self.assertEqual(links, [16, 32])
        self.assertEqual((pad, words), (32, moved))

    def test_an_image_that_passes_is_not_relinked(self):
        image = self._image(self.IMAGES["lean, ran"][0])
        pad, _words, refused = build_mp.stm32_m4_settle(image, 0x08040000, 0, lambda: self.PAD_AT,
                                                        lambda p: self.fail("relinked"))
        self.assertEqual((pad, refused), (0, None))

    def test_a_smaller_padding_is_taken_when_it_passes(self):
        ulab = self.IMAGES["ulab, hung at the DAC"][0]
        lean = self.IMAGES["lean, ran"][0]
        # Linked with 48 bytes; with 32 the window after the address comes back.
        off = build_mp.STM32_M4_BOOT_DEFAULT - 0x08040000
        image = self.build / "firmware0.bin"
        self.build.mkdir(parents=True, exist_ok=True)
        after = [ulab, lean, ulab, ulab, ulab]
        image.write_bytes(bytes(off) + b"".join(struct.pack("<IIII", *w) for w in after) + bytes(64))
        self.assertEqual(build_mp.stm32_m4_pad_candidates(image, 0x08040000, 48, self.PAD_AT)[0], 32)

    def test_no_padding_that_passes_leaves_the_image_refused(self):
        ulab = self.IMAGES["ulab, hung at the DAC"][0]
        image = self._code([ulab] * (build_mp.M4_PAD_MAX // 16 + 1))
        pad, words, _refused = build_mp.stm32_m4_settle(image, 0x08040000, 0, lambda: self.PAD_AT,
                                                        lambda p: self.fail("relinked"))
        self.assertEqual(pad, 0)
        self.assertTrue(build_mp.m4_reaches_memory(*words))

    def test_padding_after_the_m4s_address_cant_move_it(self):
        image = self._code([self.IMAGES["lean, ran"][0], self.IMAGES["ulab, hung at the DAC"][0]])
        self.assertIsNone(build_mp.stm32_m4_pad_candidates(image, 0x08040000, 0, 0x08100101))
        self.assertIsNone(build_mp.stm32_m4_pad_candidates(image, 0x08040000, 0, None))

    def test_the_padding_module(self):
        d = build_mp.stm32_m4_pad_module(self.build, 0)
        mk = (d / "micropython.mk").read_text()
        # Compiled even when empty, so the next build can find where it is.
        self.assertIn("SRC_USERMOD_C += $(USERMOD_DIR)/m4pad.c", mk)
        self.assertIn("-Wl,-u," + build_mp.M4_PAD_SYMBOL, mk)
        self.assertIn(".rept 0", (d / "m4pad.c").read_text())
        self.assertEqual(build_mp.stm32_m4_pad_now(self.build), 0)
        build_mp.stm32_m4_pad_module(self.build, 48)
        self.assertIn(".rept 24", (d / "m4pad.c").read_text())
        self.assertEqual(build_mp.stm32_m4_pad_now(self.build), 48)

    def test_a_symbol_is_read_from_an_elf_file(self):
        names = b"\0" + build_mp.M4_PAD_SYMBOL.encode() + b"\0other\0"
        syms = struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0) + struct.pack("<IIIBBH", 1, self.PAD_AT, 8, 0x12, 0, 1)
        shstr = b"\0"
        head = bytearray(52)
        head[:6] = b"\x7fELF\x01\x01"
        strtab_off = 52
        symtab_off = strtab_off + len(names)
        shoff = symtab_off + len(syms)
        struct.pack_into("<I", head, 0x20, shoff)
        struct.pack_into("<HH", head, 0x2E, 40, 3)
        sh = (bytes(40)
              + struct.pack("<IIIIIIIIII", 0, 3, 0, 0, strtab_off, len(names), 0, 0, 1, 0)
              + struct.pack("<IIIIIIIIII", 0, 2, 0, 0, symtab_off, len(syms), 1, 1, 4, 16))
        elf = self.build / "firmware.elf"
        self.build.mkdir(parents=True, exist_ok=True)
        elf.write_bytes(bytes(head) + names + syms + sh + shstr)
        self.assertEqual(build_mp.elf_symbol(elf, build_mp.M4_PAD_SYMBOL), self.PAD_AT)
        self.assertIsNone(build_mp.elf_symbol(elf, "missing"))
        self.assertIsNone(build_mp.elf_symbol(self.build / "nothing.elf", "x"))


class PythonToRomfs(unittest.TestCase):
    """A GIGA build compiles the Python its manifest left unfrozen, and packs it for the board's ROMFS."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        # A stand-in mpy-cross that records its arguments in the file it writes.
        self.cross = self.root / "mpy-cross"
        self.cross.write_text("#!/bin/sh\nfor a; do case $prev in -o) out=$a;; esac; prev=$a; done\necho \"$@\" > $out\n")
        self.cross.chmod(0o755)
        (self.root / "src").mkdir()
        (self.root / "src" / "core.py").write_text("x = 1\n")
        (self.root / "src" / "data.mpy").write_bytes(b"M\x06")

    def tearDown(self):
        self.dir.cleanup()

    def test_compiles_sources_and_copies_mpy_files_where_they_import(self):
        listing = self.root / "romfs-python.json"
        listing.write_text(json.dumps([[str(self.root / "src" / "core.py"), "asyncio/core.py", None],
                                       [str(self.root / "src" / "core.py"), "fast.py", 3],
                                       [str(self.root / "src" / "data.mpy"), "data.mpy", None]]))
        out = self.root / "romfs"
        with contextlib.redirect_stdout(io.StringIO()):
            listed = build_mp.python_to_romfs(listing, out, self.cross, "armv7emdp")
        self.assertEqual(sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()),
                         ["asyncio/core.mpy", "data.mpy", "fast.mpy"])
        self.assertEqual(listed, ["asyncio/core.mpy", "data.mpy", "fast.mpy"])
        self.assertIn("-march=armv7emdp -s asyncio/core.py", (out / "asyncio" / "core.mpy").read_text())
        self.assertIn("-O3", (out / "fast.mpy").read_text())
        self.assertEqual((out / "data.mpy").read_bytes(), b"M\x06")

    def test_a_build_whose_manifest_wrote_no_list_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            build_mp.python_to_romfs(self.root / "missing.json", self.root / "romfs", self.cross, "armv7emdp")

    def test_the_modules_are_packed_by_the_checkouts_own_romfs_writer(self):
        writer = self.root / "mp" / "tools" / "mpremote" / "mpremote"
        writer.mkdir(parents=True)
        (writer / "romfs.py").write_text(
            "import os\n"
            "def make_romfs(src_dir, *, mpy_cross):\n"
            "    print('a tree nobody needs to see')\n"
            "    return repr((sorted(os.listdir(src_dir)), mpy_cross)).encode()\n")
        out = self.root / "romfs.img"
        with contextlib.redirect_stdout(io.StringIO()) as said:
            build_mp.romfs_image(self.root / "mp", self.root / "src", out)
        self.assertEqual(out.read_bytes(), repr((["core.py", "data.mpy"], False)).encode())
        self.assertNotIn("a tree", said.getvalue())

    def test_esp32_uses_the_configured_targets_native_architecture(self):
        for chip, arch in (("esp32", "xtensawin"), ("esp32s3", "xtensawin"),
                           ("esp32c5", "rv32imc"), ("esp32s31", "rv32imc -march-flags=zcmp"),
                           ("esp32p4", "rv32imc -march-flags=zcmp")):
            with self.subTest(chip=chip):
                sdk = self.root / "sdkconfig"
                family = "XTENSA" if chip in ("esp32", "esp32s3") else "RISCV"
                sdk.write_text(f'CONFIG_IDF_TARGET_ARCH_{family}=y\nCONFIG_IDF_TARGET="{chip}"\n')
                self.assertEqual(build_mp.mpy_cross_arch(self.root, "esp32", "BOARD", sdk), arch)

    def test_esp32_shares_the_old_app_slot_without_moving_the_filesystem(self):
        src, dest = self.root / "seed.csv", self.root / "sized.csv"
        src.write_text("factory, app, factory, 0x10000, 0x3C9000\n"
                       "romfs, data, 0x8f, 0x3D9000, 0x1000\n"
                       "vfs, data, fat, 0x3DA000, 0x26000\n")
        offset, size = build_mp.esp32_romfs_layout(src, dest, 0x300001, 0x80000, 0x400000)
        self.assertEqual((offset, size), (0x331000, 0xA9000))
        self.assertEqual(build_mp.esp32_table_rows(dest)[-1], build_mp.esp32_table_rows(src)[-1])
        with self.assertRaisesRegex(SystemExit, "without moving the filesystem"):
            build_mp.esp32_romfs_layout(src, dest, 0x350001, 0x80000, 0x400000)

    def test_esp32_embeds_romfs_at_its_flash_offset(self):
        (self.root / "sdkconfig").write_text("CONFIG_BOOTLOADER_OFFSET_IN_FLASH=0x1000\n")
        (self.root / "firmware.bin").write_bytes(b"firmware")
        (self.root / "romfs.img").write_bytes(b"\xd2\xcd\x31romfs")
        build_mp.esp32_embed_romfs(self.root, 0x2000, 0x1000)
        image = (self.root / "firmware.bin").read_bytes()
        self.assertEqual(image, b"firmware".ljust(0x1000, b"\xff") + b"\xd2\xcd\x31romfs")

    def test_the_giga_compiles_for_its_h7(self):
        mp = self.root / "mp"
        board = mp / "ports" / "stm32" / "boards" / "ARDUINO_GIGA"
        board.mkdir(parents=True)
        (board / "mpconfigboard.mk").write_text("USE_MBOOT = 0\nMCU_SERIES = h7\n")
        self.assertEqual(build_mp.mpy_cross_arch(mp, "stm32", "ARDUINO_GIGA"), "armv7emdp")


class Stm32BoardDir(unittest.TestCase):
    """A variant of ours on stm32 gets a board directory: upstream's, linked
    through unchanged, a variant file that includes ours, our headers after
    the board's, and our other files beside the board's."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.base = root / "mp" / "BOARD"
        self.base.mkdir(parents=True)
        for name, text in (("mpconfigboard.mk", "A = 1"), ("mpconfigboard.h", "#define NAME 1"),
                           ("stm32h7xx_hal_conf.h", "// hal"), ("board.ld", "/* ld */"), ("manifest.py", "")):
            (self.base / name).write_text(text)
        self.ours = root / "variants" / "stm32" / "BOARD" / "OURS"
        self.ours.mkdir(parents=True)
        (self.ours / "mpconfigvariant.mk").write_text("B = 2")
        self.gen = root / "gen"
        self.saved = build_mp.VARIANTS_DIR
        build_mp.VARIANTS_DIR = root / "variants"

    def tearDown(self):
        build_mp.VARIANTS_DIR = self.saved
        self.tmp.cleanup()

    def test_variant_file_only(self):
        build_mp.stm32_board_dir(self.gen, self.base, "BOARD", "OURS")
        for name in ("mpconfigboard.mk", "mpconfigboard.h", "stm32h7xx_hal_conf.h", "board.ld"):
            self.assertEqual(self.gen.joinpath(name).resolve(), self.base.joinpath(name).resolve(), name)
            self.assertTrue(self.gen.joinpath(name).is_symlink(), name)
        text = (self.gen / "mpconfigvariant_OURS.mk").read_text()
        self.assertIn(f"include {self.ours.as_posix()}/mpconfigvariant.mk", text)

    def test_our_headers_follow_the_boards_and_other_files_sit_beside_them(self):
        (self.ours / "stm32h7xx_hal_conf.h").write_text("#define MORE 1")
        (self.ours / "extra.ld").write_text("/* ours */")
        (self.ours / "manifest.py").write_text("")
        build_mp.stm32_board_dir(self.gen, self.base, "BOARD", "OURS")
        header = (self.gen / "stm32h7xx_hal_conf.h").read_text()
        self.assertFalse((self.gen / "stm32h7xx_hal_conf.h").is_symlink())
        self.assertLess(header.index(self.base.as_posix()), header.index(self.ours.as_posix()))
        self.assertEqual((self.gen / "extra.ld").resolve(), (self.ours / "extra.ld").resolve())
        # The variant's manifest is the build's FROZEN_MANIFEST, not a board file.
        self.assertEqual((self.gen / "manifest.py").resolve(), (self.base / "manifest.py").resolve())
        self.assertEqual((self.base / "stm32h7xx_hal_conf.h").read_text(), "// hal")  # upstream untouched

    def test_a_file_of_ours_may_not_replace_one_of_the_boards(self):
        (self.ours / "board.ld").write_text("/* ours */")
        with self.assertRaises(SystemExit):
            build_mp.stm32_board_dir(self.gen, self.base, "BOARD", "OURS")

    def test_a_variant_that_is_not_ours_is_refused(self):
        with self.assertRaises(SystemExit):
            build_mp.stm32_board_dir(self.gen, self.base, "BOARD", "NOPE")


class Stm32GigaShieldBoard(unittest.TestCase):
    """The legacy GIGA build uses the stock board with its own manifest and options."""

    def setUp(self):
        c = rf.cell("mp-giga-shield")
        self.board, self.variant = c["board"], c["variant"]
        self.product = build_mp.stm32_product_board(self.board, self.variant)

    def test_legacy_variant_uses_the_product_but_keeps_its_manifest(self):
        self.assertEqual((self.board, self.variant), ("ARDUINO_GIGA", "DISPLAY_SHIELD"))
        self.assertEqual(self.product.name, "ARDUINO_GIGA_DISPLAY_SHIELD")
        self.assertIsNone(build_mp.stm32_product_board(self.board, None))
        with mock.patch.object(build_mp, "VARIANTS_DIR", REPO / "custom-variants"):
            self.assertIsNone(build_mp.stm32_product_board(self.board, self.variant))
        self.assertIn(self.variant, build_mp.variants("stm32", self.board))
        variant = build_mp.board_variant_dir("stm32", self.board, self.variant)
        manifest = build_mp.frozen_manifest("stm32", self.board, self.variant)
        self.assertEqual(manifest, variant / "manifest.py")
        self.assertIn('include("../../../../modules/romfs_manifest.py")', manifest.read_text())
        self.assertIn('require("msgpackrpc", library="arduino-lib")',
                      (self.product / "manifest.py").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            gen = Path(tmp) / self.board
            build_mp.stm32_board_dir(gen, self.product, self.board, self.variant)
            for name in ("pins.csv", "board_init.c", "bdev.c", "usb_a_power.c", "wifi_nvram_1dx.h",
                         "mpconfigboard.mk", "stm32h7xx_hal_conf.h", "manifest.py", "ulab_config.h"):
                source = variant if name == "ulab_config.h" else self.product
                self.assertEqual((gen / name).resolve(), source / name)
            self.assertIn(str(self.product / "mpconfigboard.h"), (gen / "mpconfigboard.h").read_text())
            self.assertIn(str(variant / "mpconfigboard.h"), (gen / "mpconfigboard.h").read_text())

    @unittest.skipUnless(shutil.which("make"), "needs GNU Make to evaluate board settings")
    def test_stock_linker_layout_and_driver_m4_slot(self):
        # Evaluate the board makefiles in the port's include order without building.
        makefile = """
include $(BOARD_DIR)/mpconfigboard.mk
ifneq ($(BOARD_VARIANT),)
include $(BOARD_DIR)/mpconfigvariant_$(BOARD_VARIANT).mk
endif
$(info $(LD_FILES))
$(info $(TEXT0_ADDR) $(TEXT1_ADDR))
$(info $(MICROPY_PY_OPENAMP) $(MICROPY_PY_OPENAMP_REMOTEPROC))
$(info $(FROZEN_MANIFEST))
.PHONY: settings
settings:
"""

        def settings(directory, *args):
            return subprocess.run(
                ["make", "-s", "-f", "-", f"BOARD_DIR={directory.as_posix()}", *args, "settings"],
                input=makefile, text=True, capture_output=True, check=True, timeout=10,
            ).stdout.splitlines()

        stock = settings(self.product)
        self.assertEqual(stock, [
            f"{self.product.as_posix()}/cyw43_qspi.ld {self.product.as_posix()}/stm32h747.ld",
            "0x08040000 0x90F00000", "1 1", (self.product / "manifest.py").as_posix(),
        ])
        self.assertIn("LENGTH = 1280K", (self.product / "stm32h747.ld").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp).resolve()
            gen = build / self.board
            build_mp.stm32_board_dir(gen, self.product, self.board, self.variant)
            manifest = build_mp.frozen_manifest("stm32", self.board, self.variant)
            args = (f"BOARD_VARIANT={self.variant}", f"FROZEN_MANIFEST={manifest.as_posix()}")
            self.assertEqual(settings(gen, *args), [
                f"{gen.as_posix()}/cyw43_qspi.ld {gen.as_posix()}/stm32h747.ld",
                "0x08040000 0x90F00000", "1 1", manifest.as_posix(),
            ])
            build_mp.stm32_m4_slot(build, gen, self.product, self.board, self.variant)
            grown = build / "stm32h747_m4_slot.ld"
            self.assertEqual(settings(gen, *args), [
                f"{gen.as_posix()}/cyw43_qspi.ld {grown.as_posix()}",
                "0x08040000 0x90F00000", "0 0", manifest.as_posix(),
            ])
            self.assertIn("LENGTH = 1792K", grown.read_text())
            self.assertNotIn("FLASH_CM4", grown.read_text())


class CircuitPythonFrozenLibraries(unittest.TestCase):
    """A CircuitPython build that freezes our Python freezes asyncio and
    adafruit_ticks too, unless the board already does."""

    def test_both_when_the_board_freezes_neither(self):
        dirs = build_mp.cp_frozen_library_dirs(Path("/cp"), [])
        self.assertEqual([Path(d).name for d in dirs],
                         ["Adafruit_CircuitPython_asyncio", "Adafruit_CircuitPython_Ticks"])

    def test_not_again_what_the_board_has(self):
        dirs = build_mp.cp_frozen_library_dirs(Path("/cp"), ["/cp/frozen/Adafruit_CircuitPython_asyncio"])
        self.assertEqual([Path(d).name for d in dirs], ["Adafruit_CircuitPython_Ticks"])

    def test_nothing_when_the_board_has_both(self):
        both = [f"/cp/frozen/{n}" for n in build_mp.CP_FROZEN_LIBRARIES]
        self.assertEqual(build_mp.cp_frozen_library_dirs(Path("/cp"), both), [])


class ForeignSources(unittest.TestCase):
    """foreign_sources() names an object compiled from outside its module, and only that."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.build = self.root / "build"
        self.module = self.root / "repo" / "modules" / "displayif"
        (self.module / "src").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def dep(self, obj, src):
        p = self.build / obj
        p.parent.mkdir(parents=True, exist_ok=True)
        # What mkrules.mk leaves: gcc's rule, then a "header :" line per header.
        p.write_text(f"{self.build}/{obj[:-2]}.o: \\\n {src} \\\n /usr/include/stdio.h\n/usr/include/stdio.h :\n")

    def test_own_module_core_and_absolute_objects_pass(self):
        self.dep("displayif/src/a.P", self.module / "src" / "a.c")
        self.dep("py/gc.P", "../../py/gc.c")
        self.dep("main.P", "main.c")
        # A source outside every module keeps its whole path under BUILD.
        self.dep(f"{str(self.root).lstrip('/')}/bindings/lv.P", self.root / "bindings" / "lv.c")
        self.assertEqual(build_mp.foreign_sources(self.build, [self.module]), [])

    def test_a_stray_copy_beside_another_module_is_named(self):
        stray = self.root / "displayif" / "src" / "a.c"
        self.dep("displayif/src/a.P", stray)
        self.dep("displayif/src/b.P", self.module / "src" / "b.c")
        found = build_mp.foreign_sources(self.build, [self.module, self.root / "audiodsp"])
        self.assertEqual(found, [(self.build / "displayif/src/a.P", str(stray))])

    def test_a_source_the_build_generated_in_its_own_directory_passes(self):
        # stm32's OpenAMP copies libmetal's sources into BUILD/openamp/metal/.
        self.dep("openamp/metal/device.P", self.build / "openamp" / "metal" / "device.c")
        self.assertEqual(build_mp.foreign_sources(self.build, [self.module]), [])

    def test_a_module_reached_through_a_link_is_its_own(self):
        link = self.root / "repo" / "modules" / "linked"
        link.symlink_to(self.module, target_is_directory=True)
        self.dep("displayif/src/a.P", self.module / "src" / "a.c")
        self.assertEqual(build_mp.foreign_sources(self.build, [link]), [])


class VpathSearchesEachModuleFirst(unittest.TestCase):
    """make finds a user C module's sources in its own directory, not in a
    directory of the same name beside another module's parent (an older
    checkout of it). Upstream's search list holds every module's parent,
    sorted, so a parent that sorts first wins; patches/micropython/0040 puts
    each module's own directory first.

    Needs micropython/ prepared with the overlay (any build does it); skipped
    without one, unless OMNIPYTHON_REQUIRE_MICROPYTHON is set, as CI does."""

    def mp(self):
        mp = Path(build_mp.__file__).resolve().parent / "micropython"
        why = None
        if os.name == "nt":
            why = "the unix port's Makefile on native Windows"
        elif not (mp / "py" / "py.mk").is_file():
            why = "no micropython/ checkout"
        elif "The PyDevices overlay applied" not in build_mp.git_out(mp, "log", "-1", "--format=%s"):
            why = "micropython/ is not prepared with the overlay (run a build, or patches/apply_patches.py)"
        if why:
            if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON"):
                self.fail(why)
            self.skipTest(why)
        return mp

    def resolve(self, mp, layout):
        """Where make finds mod/x.c, in the unix port, for a build of `sib` and `repo/modules/mod`."""
        probe = layout / "probe.mk"
        probe.write_text('include Makefile\nvpath-probe: mod/x.c\n\t@echo "PROBE $<"\n')
        mods = f"{layout / 'sib'} {layout / 'repo' / 'modules' / 'mod'}"
        out = subprocess.run(["make", "-s", "-C", str(mp / "ports" / "unix"), "-f", str(probe),
                              f"BUILD={layout / 'build'}", "FROZEN_MANIFEST=", f"USER_C_MODULES={mods}",
                              "vpath-probe"], capture_output=True, text=True, timeout=60)
        got = [l[6:] for l in out.stdout.splitlines() if l.startswith("PROBE ")]
        self.assertEqual(len(got), 1, out.stdout + out.stderr)
        return Path(got[0])

    def test_the_module_own_copy_wins(self):
        mp = self.mp()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "sib").mkdir()
            (t / "sib" / "micropython.mk").write_text("# puts its parent on the search list\n")
            ours = t / "repo" / "modules" / "mod"
            ours.mkdir(parents=True)
            (ours / "micropython.mk").write_text("SRC_USERMOD_C += $(USERMOD_DIR)/x.c\n")
            (ours / "x.c").write_text("int ours;\n")
            self.assertEqual(self.resolve(mp, t), ours / "x.c")  # control: nothing stray
            (t / "mod").mkdir()
            (t / "mod" / "x.c").write_text("#error stray copy\n")  # beside sib, sorted first
            self.assertEqual(self.resolve(mp, t), ours / "x.c")


class MicropythonLibPatches(unittest.TestCase):
    """patches/micropython-lib/ goes onto the submodule once, and a second pass leaves it be."""

    def test_applies_once(self):
        import apply_patches

        patches = apply_patches.lib_series()
        self.assertTrue(patches)
        files = apply_patches.lib_files(patches)
        self.assertIn("micropython/net/webrepl/webrepl.py", files)
        mp = Path(build_mp.__file__).resolve().parent / "micropython"
        # The submodule's commit at the locked MicroPython pin, so the test follows a pin move.
        tree = subprocess.run(["git", "-C", str(mp), "ls-tree", build_mp.pin(build_mp.pins.MICROPYTHON).ref,
                               "lib/micropython-lib"], capture_output=True, text=True).stdout.split()
        if len(tree) < 3:
            self.skipTest("no MicroPython checkout at the pin")
        pin = tree[2]
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)

            def git(*args, repo=lib):
                return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout

            git("init", "-q")
            for f in files:
                (lib / f).parent.mkdir(parents=True, exist_ok=True)
                try:
                    (lib / f).write_bytes(git("show", f"{pin}:{f}", repo=mp / "lib" / "micropython-lib"))
                except subprocess.CalledProcessError:
                    self.skipTest("no micropython-lib checkout at the pin")
            git("add", "-A")
            git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pin")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                apply_patches.apply_lib(lib, patches)
            self.assertEqual(out.getvalue().count("applied "), len(patches))
            webrepl = (lib / "micropython/net/webrepl/webrepl.py").read_text()
            self.assertIn("def _keepalive(cl):", webrepl)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                apply_patches.apply_lib(lib, patches)
            self.assertEqual(out.getvalue().count("already in micropython-lib"), len(patches))
            self.assertEqual((lib / "micropython/net/webrepl/webrepl.py").read_text(), webrepl)
            # A run that stopped with some files restored and others patched is put right.
            git("checkout", "--", "micropython/usb/usb-device/usb/device/core.py")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                apply_patches.apply_lib(lib, patches)
            self.assertEqual(apply_patches.lib_applied(lib, patches), set(patches))
            self.assertIn('version="0.2.3"', (lib / "micropython/usb/usb-device/manifest.py").read_text())


class SubmoduleRestore(unittest.TestCase):
    """Taking our patches off a make port's submodule puts its whole tree back
    to its commit, so the edit of a patch since dropped from the series doesn't
    stay behind, and a failed `make submodules` stops the build."""

    def setUp(self):
        import apply_patches

        self.apply_patches = apply_patches
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.mp = Path(self.dir.name) / "micropython"
        self.sub = GitRepo.git_repo(self.mp / "lib" / "tinyusb", "ncm_device.c")
        (self.sub / ".gitignore").write_text("build/\n")
        subprocess.run(["git", "-C", str(self.sub), "add", ".gitignore"], check=True)
        subprocess.run(["git", "-C", str(self.sub), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "-m", "ignore"], check=True)
        # Today's series for the submodule is empty: its one patch went upstream.
        overlay = Path(self.dir.name) / "lib-tinyusb"
        overlay.mkdir()
        p = mock.patch.object(apply_patches, "SUBMODULE_OVERLAYS", ((overlay, Path("lib") / "tinyusb"),))
        p.start()
        self.addCleanup(p.stop)

    def test_a_dropped_patch_leaves_nothing(self):
        (self.sub / "ncm_device.c").write_text("x = 2  # the dropped patch's edit\n")
        (self.sub / "added.c").write_text("a file the dropped patch added\n")
        (self.sub / "build").mkdir()
        (self.sub / "build" / "out.o").write_text("ignored build output\n")
        self.apply_patches.unprepare_submodules(self.mp)
        self.assertEqual((self.sub / "ncm_device.c").read_text(), "x = 1\n")
        self.assertFalse((self.sub / "added.c").exists())
        self.assertTrue((self.sub / "build" / "out.o").is_file())

    def test_a_submodule_not_fetched_yet_is_left_alone(self):
        shutil.rmtree(self.sub)
        self.apply_patches.unprepare_submodules(self.mp)
        self.assertFalse(self.sub.exists())

    def test_make_submodules_stops_on_failure(self):
        with mock.patch.object(self.apply_patches, "prepare_submodules") as prepare, \
                self.assertRaises(SystemExit) as e:
            build_mp.make_submodules(lambda cmd: 2, ["make"], self.mp)
        self.assertIn("`make submodules` failed (exit 2)", str(e.exception))
        prepare.assert_not_called()
        with mock.patch.object(self.apply_patches, "prepare_submodules") as prepare:
            build_mp.make_submodules(lambda cmd: 0, ["make"], self.mp)
        prepare.assert_called_once_with(self.mp)


class FetchPin(unittest.TestCase):
    """A MicroPython checkout made at an older pin can move to a new one: the
    pinned commit is fetched, by its tag when the lock line has one."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        self.upstream = GitRepo.git_repo(root / "sources" / "micropython")
        self.url = self.upstream.as_uri()
        self.old = self.git(self.upstream, "rev-parse", "HEAD")
        self.git(self.upstream, "tag", "v1.0")
        config = self.upstream / "py" / "mpconfig.h"
        config.parent.mkdir()
        config.write_text(
            "#define MICROPY_VERSION_MAJOR 2\n"
            "#define MICROPY_VERSION_MINOR 0\n"
            "#define MICROPY_VERSION_MICRO 0\n"
            "#define MICROPY_VERSION_PRERELEASE 0\n"
        )
        self.git(self.upstream, "add", "py/mpconfig.h")
        self.new = self.commit("release")
        self.git(self.upstream, "tag", "v2.0.0")
        self.later = self.commit("after the release")
        self.mp = root / "micropython"
        self.git(root, "clone", "-q", "--depth", "1", "--branch", "v1.0", self.url, str(self.mp))

    def git(self, path, *args):
        return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git(self.upstream, "commit", "-q", "--allow-empty", "-m", message)
        return self.git(self.upstream, "rev-parse", "HEAD")

    def fetch(self, ref, tag=""):
        with contextlib.redirect_stdout(io.StringIO()):
            build_mp.fetch_pin(self.mp, build_mp.pins.Pin("micropython", self.url, ref, tag))

    def test_a_release_pin_is_fetched_by_its_tag(self):
        self.fetch(self.new, "v2.0.0")
        self.assertEqual(self.git(self.mp, "rev-parse", "refs/tags/v2.0.0^{commit}"), self.new)
        self.assertEqual(self.git(self.mp, "rev-parse", "--is-shallow-repository"), "true")
        self.git(self.mp, "checkout", "-q", self.new)

    def test_a_commit_pin_is_fetched_by_its_commit(self):
        self.fetch(self.later)
        self.git(self.mp, "checkout", "-q", self.later)

    def test_a_pin_already_present_asks_nothing(self):
        self.url = "file:///absent/upstream"
        self.fetch(self.old, "v1.0")

    def test_a_tag_at_another_commit_is_refused(self):
        with self.assertRaises(SystemExit) as e:
            self.fetch(self.later, "v2.0.0")
        self.assertIn(f"is {self.new} after fetching it", str(e.exception))

    def test_ensure_micropython_fetches_into_an_existing_checkout(self):
        pin = build_mp.pins.Pin("micropython", self.url, self.new, "v2.0.0")
        with mock.patch.object(build_mp, "MP", self.mp), mock.patch.object(build_mp, "LOCAL_SOURCES", []), \
                mock.patch.object(build_mp, "pin", lambda name: pin), contextlib.redirect_stdout(io.StringIO()):
            build_mp.ensure_micropython(None)
        self.git(self.mp, "checkout", "-q", self.new)

    def ensure_commit_pin(self, sources=()):
        root = self.mp.parent
        (root / "DEPENDENCIES.lock").write_text(f"micropython {self.url} {self.later}\n")
        with mock.patch.multiple(build_mp, MP=self.mp, REPO=root, LOCAL_SOURCES=sources):
            build_mp.ensure_micropython(None)

    def move_to_commit_pin(self, sources=()):
        self.ensure_commit_pin(sources)
        self.assertEqual(self.git(self.mp, "rev-parse", "HEAD"), self.old)
        self.git(self.mp, "checkout", "-q", self.later)

    def assert_commit_pin_version(self):
        self.assertEqual(build_mp.micropython_version(self.mp, self.later),
                         (f"v2.0.0-1.g{self.later[:10]}", self.later[:10]))

    def test_a_shallow_checkout_gets_the_release_history_for_a_commit_pin(self):
        self.move_to_commit_pin()
        self.assert_commit_pin_version()

    def test_a_reused_checkout_can_move_to_a_local_pin_offline(self):
        self.url = (self.mp.parent / "absent" / "upstream").as_uri()
        self.git(self.mp, "remote", "set-url", "origin", self.url)
        self.move_to_commit_pin([self.upstream.parent])
        self.assertEqual(self.git(self.mp, "rev-parse", "HEAD"), self.later)
        self.assert_commit_pin_version()
        self.assertEqual(self.git(self.mp, "remote", "get-url", "origin"), self.url)

    def test_a_fresh_checkout_gets_the_release_history_for_a_commit_pin(self):
        shutil.rmtree(self.mp)
        self.ensure_commit_pin()
        self.assertEqual(self.git(self.mp, "rev-parse", "HEAD"), self.later)
        self.assert_commit_pin_version()


class Coredump(unittest.TestCase):
    """A standard esp32 build has no flash core dump; --coredump adds one, with
    the partition it writes to. Reads the generated sdkconfig and the table
    build_mp.py would pick, so nothing is built."""

    ON = "CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=y"
    cells = [c for c in rf.CELLS if c["interpreter"] == "micropython" and c["port"] == "esp32"]

    class CellLibrary:
        """Stands in for the library checkout, which a unit test doesn't fetch:
        it has whatever a cell names that isn't in modules/ (pygraphics)."""

        def __init__(self, spec):
            self._names = {n for n in spec.split(",") if n not in ("all", build_mp.LVGL_MODULE)
                           and not (build_mp.MODULES_DIR / n).is_dir()}

        def names(self):
            return self._names

    def fragment(self, c, coredump):
        # LVGL needs its checkout, which a unit test doesn't fetch, and sets no sdkconfig.
        spec = ",".join(n for n in c["modules"].split(",") if n != build_mp.LVGL_MODULE)
        _, module_dirs, _ = build_mp.resolve_modules(spec, self.CellLibrary(spec))
        text, _ = build_mp.esp32_fragment(c["chip"], module_dirs, c["board"], c["variant"], c["flash"], None, coredump)
        return text

    def test_the_release_cells_cover_every_chip(self):
        self.assertEqual({c["chip"] for c in self.cells}, {"esp32", "esp32s3", "esp32p4", "esp32c5", "esp32s31"})

    def test_standard_builds_have_no_coredump(self):
        for c in self.cells:
            with self.subTest(c["id"]):
                self.assertNotIn("COREDUMP", self.fragment(c, False))

    def test_the_opt_in_turns_it_on_last(self):
        for c in self.cells:
            with self.subTest(c["id"]):
                text = self.fragment(c, True)
                self.assertIn(self.ON, text)
                # kconfgen takes the last assignment: nothing may follow our lines
                self.assertEqual(text.rstrip().splitlines()[-1], "CONFIG_ESP_COREDUMP_CHECKSUM_CRC32=y")

    def test_only_sdkconfig_coredump_names_it(self):
        here = Path(build_mp.__file__).resolve().parent
        for f in list((here / "variants").rglob("sdkconfig*")) + list((here / "modules").rglob("sdkconfig*")):
            if f.name != "sdkconfig.coredump":
                with self.subTest(str(f.relative_to(here))):
                    self.assertNotIn("COREDUMP", f.read_text())

    def test_only_the_s3_and_s31_box_tables_have_the_slot(self):
        # Standard and troubleshooting images share their board's partition
        # table so that switching between them preserves the filesystem.
        for c in self.cells:
            table = build_mp.esp32_table(c["chip"], c["board"], c["variant"])
            with self.subTest(c["id"]):
                if c["chip"] == "esp32s3" or c["id"] == "mp-s31-box":
                    self.assertTrue(build_mp.has_coredump_partition(table))
                else:
                    self.assertFalse(table and build_mp.has_coredump_partition(table))

    def test_a_table_without_the_partition_is_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp) / "p.csv"
            t.write_text("nvs, data, nvs, 0x9000, 0x6000,\nfactory, app, factory, 0x10000, 0x1F0000,\n"
                         "# coredump, data, coredump, 0x200000, 0x10000,\n")
            self.assertFalse(build_mp.has_coredump_partition(t))
            t.write_text(t.read_text() + "coredump, data, coredump, 0x200000, 0x10000,\n")
            self.assertTrue(build_mp.has_coredump_partition(t))


class CircuitPythonMakeArgs(unittest.TestCase):
    """Only CircuitPython's unix port asks for four-byte qstr offsets."""

    def test_unix_asks_and_boards_do_not(self):
        self.assertEqual(build_mp.cp_make_args("unix", ["CIRCUITPY_X=0"]),
                         ["CIRCUITPY_X=0", "CFLAGS_EXTRA=-DMICROPY_QSTR_OFFSET_BYTES=4"])
        for port in ("raspberrypi", "nordic"):
            self.assertEqual(build_mp.cp_make_args(port, ["CIRCUITPY_X=0"]), ["CIRCUITPY_X=0"])

    def test_espressif_keeps_the_classic_displayio_core(self):
        self.assertEqual(build_mp.cp_make_args("espressif", ["CIRCUITPY_X=0"]),
                         ["CIRCUITPY_X=0", "CIRCUITPY_DISPLAYIO_LVGL=0"])
        self.assertEqual(build_mp.cp_make_args("espressif", ["CIRCUITPY_DISPLAYIO_LVGL=1"]),
                         ["CIRCUITPY_DISPLAYIO_LVGL=1"])

    def test_a_callers_cflags_extra_keeps_its_flags(self):
        self.assertEqual(build_mp.cp_make_args("unix", ["CFLAGS_EXTRA=-DFOO"]),
                         ["CFLAGS_EXTRA=-DFOO -DMICROPY_QSTR_OFFSET_BYTES=4"])

    def test_windows_carries_the_interpreter_icon(self):
        args = build_mp.cp_make_args("windows", [])
        icon = [a for a in args if a.startswith("APP_ICON=")]
        self.assertEqual(len(icon), 1)
        self.assertTrue(Path(icon[0].split("=", 1)[1]).is_file())
        self.assertIn("CROSS_COMPILE=x86_64-w64-mingw32-", args)

    def test_a_callers_app_icon_wins(self):
        args = build_mp.cp_make_args("windows", ["APP_ICON=/elsewhere/mine.ico"])
        self.assertEqual([a for a in args if a.startswith("APP_ICON=")], ["APP_ICON=/elsewhere/mine.ico"])


class BuildPyShim(unittest.TestCase):
    """build.py is the name to run; it behaves exactly as build_mp.py does."""

    def run_script(self, name, *args, cwd=None):
        return subprocess.run([sys.executable, str(REPO / name), *args], capture_output=True,
                              text=True, cwd=cwd)

    def test_help_is_the_same(self):
        old, new = self.run_script("build_mp.py", "--help"), self.run_script("build.py", "--help")
        self.assertEqual((old.returncode, new.returncode), (0, 0))
        self.assertEqual(new.stdout, old.stdout)
        source = (REPO / "build.py").read_text(encoding="utf-8")
        description = ast.get_docstring(ast.parse(source)).splitlines()[0]
        self.assertIn(f"\n{description}\n", new.stdout)

    def test_a_bad_argument_exits_non_zero_from_both(self):
        for name in ("build_mp.py", "build.py"):
            got = self.run_script(name, "--interpreter", "nosuch")
            self.assertEqual(got.returncode, 2, name)
            self.assertIn("invalid choice", got.stderr, name)

    def test_it_runs_from_any_directory_as_a_program(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            got = subprocess.run([str(REPO / "build.py"), "--help"], capture_output=True, text=True, cwd=elsewhere)
        self.assertEqual(got.returncode, 0)
        self.assertIn("--interpreter", got.stdout)


class LocalSources(unittest.TestCase):
    """--sources: a build clones from checkouts on disk and asks the network
    only for what they lack; toolchains are linked, at the locked version only."""

    URL = "https://example.invalid/upstream.git"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        patches = [mock.patch.object(build_mp, "REPO", self.root), mock.patch.object(build_mp, "DEPS", self.root / "deps"),
                   mock.patch.dict(os.environ), mock.patch.object(build_mp, "LOCAL_SOURCES", [self.root / "src"])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for k in [k for k in os.environ if k.startswith("GIT_CONFIG_")]:
            del os.environ[k]
        self.addCleanup(self.dir.cleanup)

    def git(self, path, *args):
        return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "protocol.file.allow=always", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def repo(self, path, commits=1):
        GitRepo.git_repo(path)
        for i in range(commits - 1):
            self.git(path, "commit", "-q", "--allow-empty", "-m", str(i))
        return self.git(path, "rev-parse", "HEAD")

    def quiet(self, fn, *args, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return fn(*args, **kw), out.getvalue()

    def _workspace(self, linked=True, sources=True):
        ws = self.root / "siblings"
        main = ws / "build"
        self.repo(main)
        tree = main
        if linked:
            tree = self.root / "linked"
            self.git(main, "worktree", "add", "-q", "--detach", str(tree))
        build_mp.REPO = tree
        if not sources:
            build_mp.LOCAL_SOURCES.clear()
        for key, path in (("MP", tree / "micropython"), ("MODULES_DIR", tree / "modules")):
            patch = mock.patch.object(build_mp, key, path)
            patch.start()
            self.addCleanup(patch.stop)
        lines = []
        for name in ("micropython", "mod", "omnipython-lib"):
            sibling = ws / name
            head = self.repo(sibling)
            self.git(sibling, "tag", "v1.0")
            if sources:
                self.git(ws, "clone", "-q", str(sibling), str(self.root / "src" / name))
            self.git(sibling, "commit", "-q", "--allow-empty", "-m", "ahead")
            lines.append(f"{name} {self.root.as_uri()}/absent/{name} {head}\n")
        (ws / "omnipython-lib/tools").mkdir()
        (ws / "omnipython-lib/tools/libbuild.py").touch()
        (tree / "DEPENDENCIES.lock").write_text("".join(lines))
        return ws

    def _check_build(self, siblings, linked_names):
        ws = build_mp.workspace()
        self.quiet(build_mp.ensure_micropython, ws)
        self.quiet(build_mp.ensure_modules, ws)
        lib, _ = self.quiet(build_mp.library_checkout, ws, True)
        for name, dest in (("micropython", build_mp.MP), ("mod", build_mp.MODULES_DIR / "mod"),
                           ("omnipython-lib", lib)):
            with self.subTest(name=name):
                if name in linked_names:
                    self.assertEqual(dest.resolve(), siblings / name)
                else:
                    self.assertFalse(dest.is_symlink())
                    self.assertEqual(self.git(dest, "rev-parse", "HEAD"), build_mp.pin(name).ref)

    def test_main_keeps_sibling_links_with_sources(self):
        self._check_build(self._workspace(linked=False), {"micropython", "mod", "omnipython-lib"})

    def test_main_keeps_sibling_links_without_sources(self):
        self._check_build(self._workspace(linked=False, sources=False), {"micropython", "mod", "omnipython-lib"})

    def test_worktree_clones_only_micropython_without_sources(self):
        self._check_build(self._workspace(sources=False), {"mod", "omnipython-lib"})

    def test_worktree_clones_every_pin_with_sources(self):
        self._check_build(self._workspace(), set())

    def test_worktree_with_sources_keeps_library_siblings(self):
        ws = self._workspace()
        (ws / "instruments/lib/audioinstruments").mkdir(parents=True)
        for siblings, want in ((True, [("audioinstruments", ws / "instruments")]), (False, [])):
            library = build_mp.Library(build_mp.workspace(), siblings)
            library.source = self.root
            (self.root / "lib-lock.json").write_text(
                '{"pinned": {"audioinstruments": {"repository": "PyDevices/instruments"}}}')
            self.assertEqual(library.sibling_sources(), want)

    def test_worktree_with_sources_links_a_toolchain(self):
        ws = self._workspace()
        deps = mock.patch.object(build_mp, "DEPS", build_mp.REPO / "deps")
        version = mock.patch.object(build_mp, "dep_version", return_value="5.0")
        with deps, version, (build_mp.REPO / "DEPENDENCIES.lock").open("a") as lock:
            lock.write(f"emsdk {self.root.as_uri()}/absent/emsdk {A}  # tag 5.0\n")
            lock.flush()
            (ws / "emsdk").mkdir()
            found, _ = self.quiet(build_mp.ensure_dep, "emsdk", build_mp.workspace())
            self.assertEqual(found, ws / "emsdk")
            # One in --sources is what the caller asked for.
            (build_mp.DEPS / "emsdk").unlink()
            (self.root / "src/emsdk").mkdir()
            found, _ = self.quiet(build_mp.ensure_dep, "emsdk", build_mp.workspace())
            self.assertEqual(found, self.root / "src/emsdk")

    def test_worktree_keeps_explicit_links(self):
        ws = self._workspace()
        build_mp.MP.symlink_to(ws / "micropython")
        build_mp.MODULES_DIR.mkdir()
        (build_mp.MODULES_DIR / "mod").symlink_to(ws / "mod")
        edited = self.root / "edited"
        GitRepo.git_repo(edited, "lv_conf.h")
        (build_mp.MODULES_DIR / ".omnipython-lvgl").symlink_to(edited)
        with (build_mp.REPO / "DEPENDENCIES.lock").open("a") as lock:
            lock.write(f"omnipython-lvgl {self.root.as_uri()}/absent/lvgl {A}\n")
        self.assertEqual(build_mp.lvgl_checkout(build_mp.workspace()), edited)
        self._check_build(ws, {"micropython", "mod"})

    def test_worktree_seeds_lvgl_and_its_shallow_submodule(self):
        ws = self._workspace()
        sub = self.root / "lvgl"
        GitRepo.git_repo(sub, "lvgl.h")
        top = ws / "omnipython-lvgl"
        GitRepo.git_repo(top, "lv_conf.h")
        self.git(top, "submodule", "add", "-q", sub.as_uri(), "lvgl")
        self.git(top, "commit", "-qm", "lvgl")
        sha = self.git(top, "rev-parse", "HEAD")
        src = self.root / "src" / top.name
        self.git(ws, "clone", "-q", "--recurse-submodules", "--shallow-submodules", str(top), str(src))
        sub.rename(self.root / "offline")
        with (build_mp.REPO / "DEPENDENCIES.lock").open("a") as lock:
            lock.write(f"{top.name} {self.root.as_uri()}/absent/{top.name} {sha}\n")
        dest, _ = self.quiet(build_mp.lvgl_checkout, build_mp.workspace())
        self.assertEqual(dest, build_mp.MODULES_DIR / ".omnipython-lvgl")
        self.assertEqual(self.git(dest, "rev-parse", "HEAD"), sha)
        self.assertTrue((dest / "lvgl/lvgl.h").is_file())

    def test_shallow_source_populates_a_private_submodule(self):
        sub = self.root / "sub"
        sha = self.repo(sub, commits=2)
        top = self.root / "top"
        self.repo(top)
        self.git(top, "submodule", "add", "-q", sub.as_uri(), "lib/sub")
        self.git(top, "commit", "-qm", "sub")
        src = self.root / "src" / "top"
        self.git(self.root, "clone", "-q", "--depth=1", "--recurse-submodules", "--shallow-submodules",
                 top.as_uri(), str(src))
        self.assertEqual(self.git(src / "lib/sub", "rev-parse", "--is-shallow-repository"), "true")
        sub.rename(self.root / "offline")
        private = self.root / "private"
        self.quiet(build_mp.clone_at, top.as_uri(), self.git(top, "rev-parse", "HEAD"), private, source=src)
        self.git(private, "submodule", "update", "--init")
        self.assertEqual(self.git(private / "lib/sub", "rev-parse", "HEAD"), sha)

    def test_a_commit_the_source_has_needs_no_network(self):
        head = self.repo(self.root / "src" / "micropython")
        dest = self.root / "micropython"
        self.quiet(build_mp.clone_at, self.URL, head, dest, source=build_mp.local_source("micropython"))
        self.assertEqual(self.git(dest, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(dest, "remote", "get-url", "origin"), self.URL)
        self.assertEqual(self.git(dest, "for-each-ref", "refs/heads", "refs/remotes"), "")
        self.assertFalse((dest / ".git" / "objects" / "info" / "alternates").exists())

    def test_a_tag_the_source_lacks_comes_from_upstream(self):
        upstream = self.root / "upstream"
        first = self.repo(upstream)
        self.git(self.root, "clone", "-q", str(upstream), str(self.root / "src" / "circuitpython"))
        self.git(upstream, "commit", "-q", "--allow-empty", "-m", "two")
        self.git(upstream, "tag", "-a", "-m", "v2", "v2")
        second = self.git(upstream, "rev-parse", "HEAD")
        self.assertNotEqual(first, second)
        dest = self.root / "deps" / "circuitpython"
        _, said = self.quiet(build_mp.clone_at, str(upstream), "v2", dest, commit=second,
                             source=build_mp.local_source("circuitpython"))
        self.assertIn("has no v2; fetching it from", said)
        self.assertEqual(self.git(dest, "describe", "--tags", "--exact-match"), "v2")

    def _with_submodule(self, source_has_it=True):
        sub = self.root / "sub"
        self.repo(sub)
        sub_url = "https://example.invalid/sub.git"
        top = self.root / "top"
        self.repo(top)
        self.git(top, "submodule", "add", "-q", str(sub), "lib/sub")
        self.git(top, "commit", "-qm", "sub")
        src = self.root / "src" / "top"
        self.git(self.root, "clone", "-q", "--recurse-submodules", str(top), str(src))
        self.git(src / "lib" / "sub", "remote", "set-url", "origin", sub_url)
        # From here the submodule's only URL is one no test can reach.
        self.git(top, "config", "--file", ".gitmodules", "submodule.lib/sub.url", sub_url)
        self.git(top, "commit", "-qam", "upstream URL")
        if not source_has_it:
            # The superproject moves the submodule on to a commit the source's copy never fetched.
            self.git(sub, "commit", "-q", "--allow-empty", "-m", "new")
            self.git(top / "lib" / "sub", "pull", "-q", "origin", "HEAD")
            self.git(top, "commit", "-qam", "sub moved")
        private = self.root / "private"
        self.git(self.root, "clone", "-q", str(top), str(private))
        return private, src

    def test_a_submodule_comes_from_the_source_copy(self):
        private, src = self._with_submodule()
        _, said = self.quiet(build_mp.use_local_submodules, private, src)
        self.assertIn("1 submodules at their pinned commits", said)
        # The URL is unreachable: only the rewrite lets this succeed.
        subprocess.run(["git", "-C", str(private), "submodule", "update", "--init", "--depth", "1", "-q"],
                       check=True, capture_output=True)
        # The stored URL: get-url would show it rewritten.
        self.assertEqual(self.git(private / "lib" / "sub", "config", "remote.origin.url"),
                         "https://example.invalid/sub.git")

    def test_a_submodule_commit_the_source_lacks_is_left_to_upstream(self):
        private, src = self._with_submodule(source_has_it=False)
        self.quiet(build_mp.use_local_submodules, private, src)
        self.assertNotIn("GIT_CONFIG_COUNT", os.environ)

    def _emsdk(self, have):
        f = self.root / "src" / "emsdk" / "upstream" / "emscripten" / "emscripten-version.txt"
        f.parent.mkdir(parents=True)
        f.write_text('"%s"\n' % have)
        p = build_mp.pins.Pin("emsdk", "https://example.invalid/emsdk.git", A, "6.0.1")
        with mock.patch.object(build_mp, "pin", lambda name: p):
            return self.quiet(build_mp.ensure_dep, "emsdk", None)[0]

    def test_a_toolchain_at_the_locked_version_is_linked(self):
        self.assertEqual(self._emsdk("6.0.1"), (self.root / "src" / "emsdk").resolve())
        self.assertTrue((self.root / "deps" / "emsdk").is_symlink())

    def test_a_toolchain_at_another_version_stops_the_build(self):
        with self.assertRaises(SystemExit) as e:
            self._emsdk("7.0.0")
        self.assertIn("is 7.0.0, but", str(e.exception))
        self.assertFalse((self.root / "deps" / "emsdk").is_symlink())


class SharedVenv(unittest.TestCase):
    """--venv-cache: one venv per set of requirements, built once."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.addCleanup(self.dir.cleanup)
        self.made = []

        def run(cmd, **kw):
            if "venv" in cmd:
                Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
                self.made.append(cmd[-1])
        for p in (mock.patch.object(build_mp, "VENV_CACHE", self.root / "cache"), mock.patch.object(build_mp, "run", run)):
            p.start()
            self.addCleanup(p.stop)

    def venv(self, text):
        reqs = self.root / "requirements-dev.txt"
        reqs.write_text(text)
        with contextlib.redirect_stdout(io.StringIO()):
            return build_mp.shared_venv([(reqs, None)])

    def test_same_requirements_share_one_venv(self):
        first = self.venv("jinja2\n")
        self.assertTrue((first / ".complete").exists())
        self.assertEqual(self.venv("jinja2\n"), first)
        self.assertEqual(len(self.made), 1)

    def test_other_requirements_get_their_own(self):
        self.assertNotEqual(self.venv("jinja2\n"), self.venv("jinja2\ntyper\n"))
        self.assertEqual(len(self.made), 2)


class IdfInstallRetries(unittest.TestCase):
    """install.sh fetches from Espressif's mirror, and a failed download gets
    another try after a pause instead of failing the build."""

    def setUp(self):
        self.idf = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.idf)
        # Fails until it has run `fails` times, and records each run's mirror.
        (self.idf / "install.sh").write_text(
            '#!/bin/bash\n'
            'echo "$1 $IDF_GITHUB_ASSETS" >> runs\n'
            'test "$(wc -l < runs)" -gt "$(cat fails)"\n')
        (self.idf / "install.sh").chmod(0o755)
        self.slept = []
        for p in (mock.patch.object(build_mp.time, "sleep", self.slept.append),
                  mock.patch.dict(os.environ), mock.patch.object(build_mp, "say")):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("IDF_GITHUB_ASSETS", None)

    def install(self, fails):
        (self.idf / "fails").write_text(str(fails))
        build_mp.idf_install(self.idf, "esp32s3")
        return (self.idf / "runs").read_text().splitlines()

    def test_a_download_that_fails_once_is_tried_again(self):
        runs = self.install(fails=1)
        self.assertEqual(runs, ["esp32s3 dl.espressif.com/github_assets"] * 2)
        self.assertEqual(self.slept, [30])

    def test_three_failures_stop_the_build(self):
        with self.assertRaises(SystemExit) as e:
            self.install(fails=3)
        self.assertIn("failed 3 times", str(e.exception))
        self.assertEqual(self.slept, [30, 120])

    def test_a_mirror_the_caller_names_is_kept(self):
        os.environ["IDF_GITHUB_ASSETS"] = "mirror.example"
        self.assertEqual(self.install(fails=0), ["esp32s3 mirror.example"])


if __name__ == "__main__":
    unittest.main()
