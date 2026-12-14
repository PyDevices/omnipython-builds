# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Unit tests for scripts/firmware_info.py and modules/firmware_info.py: the
frozen module that says which packages a firmware froze in, at which version,
and carries the notices of what it was built from.

    PYTHONPATH=tests python3 -m unittest test_firmware_info -v
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("firmware_info_writer", REPO / "scripts" / "firmware_info.py")
writer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(writer)
_spec = importlib.util.spec_from_file_location("build_mp", REPO / "build_mp.py")
build_mp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_mp)

MIT = """MIT License

Copyright (c) 2026 Someone Else

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software.
"""
OWN = MIT.replace("Someone Else", "PyDevices")
APACHE = "Apache License\nVersion 2.0, January 2004\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class Packages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.tree = self.root / "library"
        write(self.tree / "omnipython" / "manifest.py", 'metadata(\n    version="0.8.2",\n)\n')
        self.boarddev = write(self.tree / "omnipython" / "boarddev.py", "")
        self.hmilink = write(self.tree / "omnipython" / "hmilink" / "__init__.py", "")
        write(self.tree / "bledev" / "manifest.py", "metadata(version=VERSION)\n")
        self.bledev = write(self.tree / "bledev" / "bledev" / "__init__.py", "")
        # A port's own module: no package above it before the repository's root.
        (self.root / "port" / ".git").mkdir(parents=True)
        self.boot = write(self.root / "port" / "modules" / "_boot.py", "")

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_package_once_with_its_version(self):
        found = writer.packages([(str(self.boarddev), None), (str(self.hmilink), None), (str(self.bledev), "0.1.0")])
        self.assertEqual(found, {"bledev": "0.1.0", "omnipython": "0.8.2"})

    def test_the_manifest_gives_the_version_when_the_metadata_didnt(self):
        # A manifest frozen without its metadata, as a partial omnipython is.
        self.assertEqual(writer.packages([(str(self.boarddev), None)]), {"omnipython": "0.8.2"})

    def test_a_package_with_no_version_anywhere_is_left_out(self):
        self.assertEqual(writer.packages([(str(self.bledev), None)]), {})

    def test_a_ports_own_module_belongs_to_no_package(self):
        self.assertEqual(writer.packages([(str(self.boot), "1.0")]), {})

    def test_the_search_stops_at_a_stop_folder(self):
        loose = write(self.tree / "loose.py", "")
        write(self.root / "manifest.py", 'version = "9"\n')
        self.assertEqual(writer.packages([(str(loose), None)], [str(self.tree)]), {})


class Notices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.own = writer._terms(OWN)

    def tearDown(self):
        self.tmp.cleanup()

    def titles(self, folder, stop=()):
        return [(t, p.relative_to(self.root).as_posix()) for t, p in writer.module_notices(folder, self.own, stop)]

    def test_a_modules_notice_and_each_vendored_licence(self):
        mod = self.root / "modules" / "jpegio"
        write(mod / "NOTICE", "jpegio notice")
        write(mod / "LICENSE", OWN)
        write(mod / "third_party" / "tjpgd" / "LICENSE", "ChaN")
        write(mod / "third_party" / "jpegenc" / "LICENSE", MIT)
        (mod / "src").mkdir()
        self.assertEqual(
            self.titles(mod / "src", [self.root / "modules"]),
            [
                ("jpegio", "modules/jpegio/NOTICE"),
                ("jpegio (third_party/jpegenc/LICENSE)", "modules/jpegio/third_party/jpegenc/LICENSE"),
                ("jpegio (third_party/tjpgd/LICENSE)", "modules/jpegio/third_party/tjpgd/LICENSE"),
            ],
        )

    def test_a_module_of_ours_without_a_notice_adds_nothing(self):
        mod = self.root / "modules" / "castio"
        write(mod / "micropython.mk", "")
        write(mod / "LICENSE", OWN.replace("PyDevices", "Brad Barnett"))
        self.assertEqual(self.titles(mod, [self.root / "modules"]), [])

    def test_the_same_licence_held_by_someone_else_is_kept(self):
        repo = self.root / "ulab"
        (repo / ".git").mkdir(parents=True)
        write(repo / "LICENSE", MIT)
        (repo / "code").mkdir()
        self.assertEqual(self.titles(repo / "code"), [("ulab", "ulab/LICENSE")])

    def test_another_projects_licence_and_its_submodules(self):
        repo = self.root / "omnipython-lvgl"
        (repo / ".git").mkdir(parents=True)
        write(repo / "LICENSE", MIT)
        (repo / "lvgl" / ".git").parent.mkdir(parents=True)
        write(repo / "lvgl" / ".git", "gitdir: ../.git/modules/lvgl")
        write(repo / "lvgl" / "LICENCE.txt", "LVGL licence")
        (repo / "docs").mkdir()
        write(repo / "docs" / "LICENSE", "not compiled in")
        (repo / "ports" / "micropython").mkdir(parents=True)
        self.assertEqual(
            self.titles(repo / "ports" / "micropython"),
            [("omnipython-lvgl", "omnipython-lvgl/LICENSE"), ("LVGL (LICENCE.txt)", "omnipython-lvgl/lvgl/LICENCE.txt")],
        )

    def test_a_hidden_checkout_folder_is_named_without_its_dot(self):
        repo = self.root / ".omnipython-lvgl"
        (repo / ".git").mkdir(parents=True)
        write(repo / "LICENSE", MIT)
        write(repo / "lvgl" / ".git", "gitdir: ../.git/modules/lvgl")
        write(repo / "lvgl" / "LICENCE.txt", "LVGL licence")
        (repo / "ports" / "micropython").mkdir(parents=True)
        self.assertEqual(
            self.titles(repo / "ports" / "micropython"),
            [("omnipython-lvgl", ".omnipython-lvgl/LICENSE"), ("LVGL (LICENCE.txt)", ".omnipython-lvgl/lvgl/LICENCE.txt")],
        )

    def test_the_same_text_twice_points_at_the_first(self):
        a = write(self.root / "a" / "LICENSE", APACHE)
        b = write(self.root / "b" / "LICENSE", "  " + APACHE.replace("\n", "\n\n"))
        out = writer.sections([("a", a), ("b", b), ("a again", a), ("text", "Plain text")])
        self.assertEqual(out, [("a", APACHE.strip()), ("b", "The same text as the a section."), ("text", "Plain text")])

    def test_the_parts_start_with_ours_then_the_interpreter(self):
        mp = self.root / "micropython"
        write(mp / "LICENSE", "MicroPython licence")
        idf = self.root / "esp-idf"
        write(idf / "LICENSE", APACHE)
        lib = self.root / "micropython-lib"
        write(lib / "LICENSE", "micropython-lib licence")
        titles = [t for t, _ in writer.notice_parts([], [], "MicroPython", mp, lib, idf, True)]
        self.assertEqual(
            titles, ["OmniPython firmware", "OmniPython firmware (LICENSE)", "MicroPython", "ESP-IDF", "micropython-lib"]
        )
        titles = [t for t, _ in writer.notice_parts([], [], "CircuitPython", mp, lib, None, False)]
        self.assertEqual(titles, ["OmniPython firmware", "OmniPython firmware (LICENSE)", "CircuitPython"])


class Module(unittest.TestCase):
    NOTICES = [("OmniPython firmware", "Ours: é and ü"), ("svox", APACHE * 50)]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.path, self.raw, self.deflated = writer.write(self.out, {"omnipython": "0.8.2"}, self.NOTICES)

    def tearDown(self):
        self.tmp.cleanup()
        sys.modules.pop("firmware_info", None)

    def test_it_gives_back_the_packages_and_every_notice(self):
        spec = importlib.util.spec_from_file_location("firmware_info", self.path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.PACKAGES, {"omnipython": "0.8.2"})
        self.assertEqual(module.notices(), self.NOTICES)
        self.assertLess(self.deflated, self.raw // 10)

    def test_an_unchanged_module_keeps_its_time(self):
        os.utime(self.path, (1, 1))
        writer.write(self.out, {"omnipython": "0.8.2"}, self.NOTICES)
        self.assertEqual(self.path.stat().st_mtime, 1)
        writer.write(self.out, {"omnipython": "0.8.3"}, self.NOTICES)
        self.assertNotEqual(self.path.stat().st_mtime, 1)

    def test_micropython_inflates_it(self):
        interpreter = os.environ.get("OMNIPYTHON_MICROPYTHON") or shutil.which("micropython")
        if not interpreter:
            self.skipTest("no micropython binary: this check did NOT run on MicroPython")
        script = (
            "import sys\nsys.path.insert(0, %r)\nimport firmware_info\n"
            "print(firmware_info.PACKAGES)\n"
            "print([(t, len(x)) for t, x in firmware_info.notices()])\n" % str(self.out)
        )
        out = subprocess.run([interpreter, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertIn("{'omnipython': '0.8.2'}", out.stdout, out.stdout + out.stderr)
        self.assertIn("[('OmniPython firmware', 13), ('svox', %d)]" % len(APACHE * 50), out.stdout, out.stdout + out.stderr)


class TopManifest(unittest.TestCase):
    def test_the_builds_manifest_then_firmware_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = build_mp.top_manifest(Path(tmp) / "build", Path("/repo/variants/x/manifest.py"))
            lines = path.read_text().splitlines()
            self.assertEqual(lines[1], 'include("/repo/variants/x/manifest.py")')
            self.assertEqual(lines[2], 'include("%s")' % (REPO / "modules" / "firmware_info.py").as_posix())

    def test_a_fresh_start_keeps_it(self):
        # The GIGA's autosize empties its build folder and runs make again with the same FROZEN_MANIFEST.
        with tempfile.TemporaryDirectory() as tmp:
            path = build_mp.top_manifest(Path(tmp) / "build", Path("/repo/manifest.py"))
            self.assertIn(path.name, build_mp.KEEP_ON_WIPE)


MICROPYTHON = next(
    (p for p in (REPO / "micropython", REPO.parent / "micropython", REPO.parent.parent / "pydevices" / "micropython")
     if (p / "tools" / "manifestfile.py").is_file()),
    None,
)


@unittest.skipUnless(MICROPYTHON, "needs a MicroPython checkout")
class InAManifest(unittest.TestCase):
    """modules/firmware_info.py run by MicroPython's own manifest code, as a build runs it."""

    def test_a_required_bundle_has_a_version_even_without_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "library"
            for name in ("omnipython", "unrequired"):
                write(lib / name / "manifest.py", 'metadata(\n    version="2.0",\n)\nrequire("omnipython-core")\n')
            write(lib / "omnipython-core" / "manifest.py", 'metadata(version="2.1")\npackage("omnipython")\n')
            write(lib / "omnipython-core" / "omnipython" / "__init__.py", "x = 1\n")
            top = write(
                root / "top.py",
                'add_library("omnipython-lib", %r)\nrequire("omnipython")\ninclude(%r)\n'
                % (str(lib), str(REPO / "modules" / "firmware_info.py")),
            )
            sys.path.insert(0, str(MICROPYTHON / "tools"))
            try:
                import manifestfile
            finally:
                sys.path.pop(0)
            out = root / "out"
            with patch.dict(os.environ, OMNIPYTHON_LIBRARY=str(lib), OMNIPYTHON_FIRMWARE_INFO=str(out)):
                m = manifestfile.ManifestFile(manifestfile.MODE_FREEZE, {"MPY_DIR": str(MICROPYTHON), "PORT_DIR": str(root)})
                m.execute(str(top))
            spec = importlib.util.spec_from_file_location("firmware_info", out / "firmware_info.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.PACKAGES, {"omnipython": "2.0", "omnipython-core": "2.1"})

    def test_it_freezes_firmware_info_for_what_came_before_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "lib"
            write(lib / "pkg" / "manifest.py", 'metadata(version="1.2.3")\npackage("pkg")\n')
            write(lib / "pkg" / "pkg" / "__init__.py", "x = 1\n")
            mod = root / "cmod"
            write(mod / "micropython.mk", "")
            write(mod / "NOTICE", "cmod's notice")
            out = root / "out"
            top = write(
                root / "top.py",
                'add_library("L", "%s")\nrequire("pkg", library="L")\nc_module("%s")\ninclude("%s")\n'
                % (lib.as_posix(), mod.as_posix(), (REPO / "modules" / "firmware_info.py").as_posix()),
            )
            sys.path.insert(0, str(MICROPYTHON / "tools"))
            try:
                import manifestfile
            finally:
                sys.path.remove(str(MICROPYTHON / "tools"))
            os.environ["OMNIPYTHON_FIRMWARE_INFO"] = str(out)
            try:
                m = manifestfile.ManifestFile(manifestfile.MODE_FREEZE, {"MPY_DIR": str(MICROPYTHON), "PORT_DIR": str(root)})
                m.execute(str(top))
            finally:
                del os.environ["OMNIPYTHON_FIRMWARE_INFO"]
            self.assertIn("firmware_info.py", [f.target_path for f in m.files()])
            spec = importlib.util.spec_from_file_location("firmware_info", out / "firmware_info.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.PACKAGES, {"pkg": "1.2.3"})
            titles = [t for t, _ in module.notices()]
            self.assertEqual(titles[:3], ["OmniPython firmware", "OmniPython firmware (LICENSE)", "MicroPython"])
            self.assertIn(("cmod", "cmod's notice"), module.notices())

    def test_on_circuitpython_it_takes_the_user_c_modules_and_espressifs_esp_idf(self):
        # CircuitPython's builds give C modules to make as USER_C_MODULES, not c_module(),
        # and its espressif port builds with the ESP-IDF in its own tree.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod = root / "cmod"
            write(mod / "micropython.mk", "")
            write(mod / "NOTICE", "cmod's notice")
            port = root / "ports" / "espressif"
            write(port / "esp-idf" / "LICENSE", "ESP-IDF's licence")
            out = root / "out"
            top = write(root / "top.py", 'include("%s")\n' % (REPO / "modules" / "firmware_info.py").as_posix())
            sys.path.insert(0, str(MICROPYTHON / "tools"))
            try:
                import manifestfile
            finally:
                sys.path.remove(str(MICROPYTHON / "tools"))
            env = {"OMNIPYTHON_FIRMWARE_INFO": str(out), "OMNIPYTHON_C_MODULES": str(mod),
                   "OMNIPYTHON_INTERPRETER": "circuitpython"}
            os.environ.update(env)
            try:
                m = manifestfile.ManifestFile(manifestfile.MODE_FREEZE, {"MPY_DIR": str(MICROPYTHON), "PORT_DIR": str(port)})
                m.execute(str(top))
            finally:
                for k in env:
                    del os.environ[k]
            spec = importlib.util.spec_from_file_location("firmware_info", out / "firmware_info.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            notices = module.notices()
            self.assertEqual([t for t, _ in notices][2:4], ["CircuitPython", "ESP-IDF"])
            self.assertIn(("ESP-IDF", "ESP-IDF's licence"), notices)
            self.assertIn(("cmod", "cmod's notice"), notices)


if __name__ == "__main__":
    unittest.main()
