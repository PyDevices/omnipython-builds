# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Unit tests for scripts/freeze_list.py's comparison and, with a prepared
MicroPython checkout, its reading of a manifest.

    PYTHONPATH=tests python3 -m unittest test_freeze_list -v
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("freeze_list", HERE / "scripts" / "freeze_list.py")
freeze_list = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(freeze_list)


def entry(source="s", frozen="f", opt=3, package=None, version=None):
    return {"source_sha256": source, "frozen_sha256": frozen, "opt": opt, "package": package, "version": version}


def write(path, files, packages=None):
    path.write_text(json.dumps({"files": files, "packages": packages or {}, "c_modules": []}))
    return str(path)


class Compare(unittest.TestCase):
    def compare(self, before, after, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            a = write(Path(tmp) / "a.json", before)
            b = write(Path(tmp) / "b.json", after)
            args = type("A", (), {"before": a, "after": b, "version_lines": bool(flags)})()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = freeze_list.cmd_compare(args)
            return code, out.getvalue()

    def test_the_same_files_are_no_difference(self):
        code, out = self.compare({"a.py": entry()}, {"a.py": entry()})
        self.assertEqual(code, 0)
        self.assertIn("identical frozen content:                        1", out)

    def test_an_appended_version_line_is_told_apart_and_does_not_fail(self):
        code, out = self.compare({"a.py": entry(frozen="x")}, {"a.py": entry(frozen="y")})
        self.assertEqual(code, 0)
        self.assertIn("different appended __version__: 1", out)

    def test_different_source_fails_and_is_named(self):
        code, out = self.compare({"a.py": entry(source="1", frozen="1")}, {"a.py": entry(source="2", frozen="2")})
        self.assertEqual(code, 1)
        self.assertIn("DIFFERENT: a.py", out)

    def test_a_file_in_only_one_list_fails(self):
        code, out = self.compare({"a.py": entry()}, {"b.py": entry()})
        self.assertEqual(code, 1)
        self.assertIn("ONLY BEFORE: a.py", out)
        self.assertIn("ONLY AFTER: b.py", out)

    def test_a_different_optimisation_level_fails(self):
        code, out = self.compare({"a.py": entry(opt=3)}, {"a.py": entry(opt=None)})
        self.assertEqual(code, 1)
        self.assertIn("OPT: a.py", out)


MICROPYTHON = Path(os.environ.get("MPY_DIR", HERE / "micropython")).resolve()


@unittest.skipUnless((MICROPYTHON / "tools" / "manifestfile.py").is_file(), "needs a MicroPython checkout")
class Evaluate(unittest.TestCase):
    def test_it_lists_a_required_packages_files_with_the_version_it_tags_them_with(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lib" / "pkg").mkdir(parents=True)
            (root / "lib" / "pkg" / "manifest.py").write_text('metadata(version="1.2.3")\npackage("pkg", opt=options.opt)\n')
            (root / "lib" / "pkg" / "pkg").mkdir()
            (root / "lib" / "pkg" / "pkg" / "__init__.py").write_text("x = 1\n")
            (root / "top.py").write_text("x = 2\n")
            manifest = root / "manifest.py"
            manifest.write_text(
                'add_library("L", os.environ["TEST_LIB"])\n'
                'require("pkg", library="L", opt=3)\n'
                'module("top.py", base_path=os.path.dirname(os.environ["TEST_LIB"]))\n'
            )
            manifest.write_text("import os\n" + manifest.read_text())
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, {"TEST_LIB": str(root / "lib")}, str(manifest))
            self.assertEqual(doc["packages"], {"pkg": "1.2.3"})
            tagged = doc["files"]["pkg/__init__.py"]
            self.assertEqual((tagged["opt"], tagged["version"]), (3, "1.2.3"))
            self.assertNotEqual(tagged["source_sha256"], tagged["frozen_sha256"])
            self.assertEqual(doc["files"]["top.py"]["source_sha256"], doc["files"]["top.py"]["frozen_sha256"])


    def test_leaving_omnipython_members_out_freezes_a_marker_for_omip(self):
        # modules/omnipython with leave_out: the rest of the package, bledev once
        # (its require("omnipython") would freeze the whole package again), and
        # _omip_left_out naming what was left out.
        # A board also leaves bledev's cpble and fake out, so bledev is partial.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "omnipython-lib" / "library"
            for name, manifest, files in (
                ("omnipython", 'package("kept", opt=options.opt)\nmodule("gone.py", opt=options.opt)\n',
                 {"kept/__init__.py": "x = 1\n", "gone.py": "x = 2\n"}),
                ("bledev", 'require("omnipython", library="omnipython-lib", opt=options.opt)\n'
                 'package("bledev", opt=options.opt)\n', {"bledev/__init__.py": "x = 3\n", "bledev/cpble.py": "x = 11\n", "bledev/fake.py": "x = 12\n"}),
                ("endpointkit", 'package("endpointkit")\n', {"endpointkit/__init__.py": "x = 4\n"}),
            ):
                (lib / name).mkdir(parents=True)
                (lib / name / "manifest.py").write_text('options.defaults(opt=None)\n' + manifest)
                for path, text in files.items():
                    (lib / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (lib / name / path).write_text(text)
            manifest = root / "manifest.py"
            manifest.write_text(
                'include(%r, leave_out=("gone",))\n' % str(HERE / "modules" / "omnipython" / "manifest.py")
            )
            env = {"OMNIPYTHON_LIBRARY": str(lib), "OMNIPYTHON_PLATFORM": "board"}
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertEqual(
                sorted(doc["files"]), ["_omip_left_out.py", "bledev/__init__.py", "endpointkit/__init__.py", "kept/__init__.py"]
            )
            marker = (root / "omnipython-lib" / "left-out" / "_omip_left_out.py").read_text()
            self.assertEqual(marker, "MODULES = ('bledev', 'gone')\n")


    def test_leaving_out_a_module_inside_a_package_freezes_the_rest_of_it(self):
        # leave_out names a module as it's imported: one inside the omnipython
        # package, one inside endpointkit. Each package keeps its other files,
        # and _omip_left_out names the top-level packages left partial.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "omnipython-lib" / "library"
            for name, manifest, files in (
                ("omnipython", 'package("omnipython", opt=options.opt)\n',
                 {"omnipython/__init__.py": "x = 1\n", "omnipython/events.py": "x = 2\n",
                  "omnipython/mp4mux/__init__.py": "x = 3\n", "omnipython/mp4mux/box.py": "x = 4\n"}),
                ("bledev", 'package("bledev", opt=options.opt)\n', {"bledev/__init__.py": "x = 5\n", "bledev/cpble.py": "x = 11\n", "bledev/fake.py": "x = 12\n"}),
                ("endpointkit", 'package("endpointkit", files=("__init__.py",))\n'
                 'package("endpointkit", files=("providers/__init__.py", "providers/wifi.py", "providers/lora.py"))\n',
                 {"endpointkit/__init__.py": "x = 6\n", "endpointkit/providers/__init__.py": "x = 7\n",
                  "endpointkit/providers/wifi.py": "x = 8\n", "endpointkit/providers/lora.py": "x = 9\n"}),
            ):
                (lib / name).mkdir(parents=True)
                (lib / name / "manifest.py").write_text('options.defaults(opt=None)\n' + manifest)
                for path, text in files.items():
                    (lib / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (lib / name / path).write_text(text)
            manifest = root / "manifest.py"
            manifest.write_text(
                'include(%r, leave_out=("omnipython.mp4mux", "endpointkit.providers.lora"))\n'
                % str(HERE / "modules" / "omnipython" / "manifest.py")
            )
            env = {"OMNIPYTHON_LIBRARY": str(lib), "OMNIPYTHON_PLATFORM": "board"}
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertEqual(
                sorted(doc["files"]),
                ["_omip_left_out.py", "bledev/__init__.py", "endpointkit/__init__.py",
                 "endpointkit/providers/__init__.py", "endpointkit/providers/wifi.py",
                 "omnipython/__init__.py", "omnipython/events.py"],
            )
            marker = (root / "omnipython-lib" / "left-out" / "_omip_left_out.py").read_text()
            self.assertEqual(marker, "MODULES = ('bledev', 'endpointkit', 'omnipython')\n")

    def test_a_listing_freezes_only_its_modules_and_names_the_partial_packages(self):
        # modules/library_modules.py: the listed modules and their parents'
        # __init__.py, each package at its own version, and _omip_left_out
        # naming the package left partial beside omnipython's members.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "omnipython-lib" / "library"
            for name, manifest, files in (
                ("omnipython", 'package("kept", opt=options.opt)\nmodule("gone.py", opt=options.opt)\n',
                 {"kept/__init__.py": "x = 1\n", "gone.py": "x = 2\n"}),
                ("bledev", 'package("bledev", opt=options.opt)\n', {"bledev/__init__.py": "x = 3\n", "bledev/cpble.py": "x = 11\n", "bledev/fake.py": "x = 12\n"}),
                ("endpointkit", 'package("endpointkit")\n', {"endpointkit/__init__.py": "x = 4\n"}),
                ("kit", 'metadata(version="0.4.0")\nrequire("bledev")\npackage("kit", opt=options.opt)\n',
                 {"kit/__init__.py": "x = 5\n", "kit/used.py": "x = 6\n", "kit/unused.py": "x = 7\n",
                  "kit/sub/__init__.py": "x = 8\n", "kit/sub/deep.py": "x = 9\n"}),
                ("whole", 'metadata(version="1.0")\npackage("whole", opt=options.opt)\n', {"whole/__init__.py": "x = 10\n"}),
            ):
                (lib / name).mkdir(parents=True)
                (lib / name / "manifest.py").write_text('options.defaults(opt=None)\n' + manifest)
                for path, text in files.items():
                    (lib / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (lib / name / path).write_text(text)
            listing = root / "list.txt"
            listing.write_text("# what the app imports\nkit.used\nkit.sub.deep  # a submodule\nwhole\n")
            manifest = root / "manifest.py"
            manifest.write_text(
                'include(%r, leave_out=("gone",))\n' % str(HERE / "modules" / "omnipython" / "manifest.py")
                + 'include(%r, listing=%r)\n' % (str(HERE / "modules" / "library_modules.py"), str(listing))
            )
            env = {"OMNIPYTHON_LIBRARY": str(lib), "OMNIPYTHON_PLATFORM": "board"}
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            kit = sorted(f for f in doc["files"] if f.startswith("kit/"))
            self.assertEqual(kit, ["kit/__init__.py", "kit/sub/__init__.py", "kit/sub/deep.py", "kit/used.py"])
            self.assertIn("whole/__init__.py", doc["files"])
            self.assertEqual((doc["packages"]["kit"], doc["packages"]["whole"]), ("0.4.0", "1.0"))
            self.assertEqual(doc["files"]["kit/used.py"]["opt"], 3)
            marker = (root / "omnipython-lib" / "left-out" / "_omip_left_out.py").read_text()
            self.assertEqual(marker, "MODULES = ('bledev', 'gone', 'kit')\n")

    def test_a_listing_freezes_a_namespace_members_modules_as_that_member(self):
        # A bundle's members sit at library/<member>/<its path>, as libbuild
        # lays applibs out: applibs.ui at library/applibs.ui/applibs/ui.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "omnipython-lib" / "library"
            (lib / "applibs").mkdir(parents=True)
            (lib / "applibs" / "manifest.py").write_text('require("applibs.ui")\nrequire("applibs.app")\n')
            for name, files in (
                ("applibs.ui", {"applibs/ui/__init__.py": "x = 1\n", "applibs/ui/look.py": "x = 2\n",
                                "applibs/ui/controls/__init__.py": "x = 3\n", "applibs/ui/controls/meter.py": "x = 4\n"}),
                ("applibs.app", {"applibs/app/__init__.py": "x = 5\n"}),
            ):
                (lib / name).mkdir(parents=True)
                path = name.replace(".", "/")
                (lib / name / "manifest.py").write_text(
                    f'options.defaults(opt=None)\nmetadata(version="0.2.1")\npackage({path!r}, opt=options.opt)\n'
                )
                for path, text in files.items():
                    (lib / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (lib / name / path).write_text(text)
            listing = root / "list.txt"
            listing.write_text("applibs.ui.controls.meter\napplibs.app\n")
            manifest = root / "manifest.py"
            manifest.write_text(f"include({str(HERE / 'modules' / 'library_modules.py')!r}, listing={str(listing)!r})\n")
            env = {"OMNIPYTHON_LIBRARY": str(lib), "OMNIPYTHON_PLATFORM": "board"}
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertEqual(
                sorted(doc["files"]),
                ["_omip_left_out.py", "applibs/app/__init__.py", "applibs/ui/__init__.py",
                 "applibs/ui/controls/__init__.py", "applibs/ui/controls/meter.py"],
            )
            self.assertEqual(doc["packages"]["applibs.ui"], "0.2.1")
            marker = (root / "omnipython-lib" / "left-out" / "_omip_left_out.py").read_text()
            self.assertEqual(marker, "MODULES = ('applibs.ui',)\n")

    def test_a_listing_uses_manifest_paths_and_freezes_parents_from_their_own_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "library"
            manifests = {
                "omnipython": ('metadata(version="1.0")\npackage("omnipython", files=("__init__.py",))\n'
                               'include("httpserver.py.manifest", opt=options.opt)',
                               ("omnipython/__init__.py", "httpserver.py")),
                "omnipython-web": ('metadata(version="2.0")\n'
                                   'include("../omnipython/httpserver.py.manifest", opt=options.opt)\n'
                                   'package("omnipython", files=("ssdp.py",))', ("omnipython/ssdp.py",)),
                "omnipython-mp4mux": ('metadata(version="3.0")\npackage("omnipython", files=("mp4mux/__init__.py",))',
                                      ("omnipython/mp4mux/__init__.py", "omnipython/mp4mux/unshipped.py")),
                "palettes": ('with open("VERSION") as f:\n    metadata(version=f.read().strip())\n'
                             'package("palettes", base_path="lib")',
                             ("lib/palettes/__init__.py", "lib/palettes/wheel.py", "lib/palettes/unused.py")),
            }
            for name, (body, files) in manifests.items():
                folder = lib / name
                folder.mkdir(parents=True)
                (folder / "manifest.py").write_text(body + "\n")
                for file in files:
                    source = folder / file
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_text("x = 1\n")
            (lib / "omnipython" / "httpserver.py.manifest").write_text(
                'options.defaults(opt=None)\nmodule("httpserver.py", opt=options.opt)\n'
            )
            (lib / "palettes" / "VERSION").write_text("4.0\n")
            listing = root / "list.txt"
            listing.write_text("httpserver\nomnipython.mp4mux\npalettes.wheel\nhttpserver\n")
            manifest = root / "manifest.py"
            manifest.write_text(f"include({str(HERE / 'modules' / 'library_modules.py')!r}, listing={str(listing)!r})\n")
            env = {"OMNIPYTHON_LIBRARY": str(lib)}
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(doc["packages"], {"omnipython": "1.0", "omnipython-mp4mux": "3.0", "palettes": "4.0"})
            self.assertEqual(sorted(doc["files"]), [
                "_omip_left_out.py", "httpserver.py", "omnipython/__init__.py",
                "omnipython/mp4mux/__init__.py", "palettes/__init__.py", "palettes/wheel.py",
            ])
            self.assertEqual(doc["files"]["httpserver.py"]["package"], "omnipython")
            self.assertEqual(doc["files"]["httpserver.py"]["from"], str(lib / "omnipython" / "httpserver.py"))
            self.assertEqual((root / "left-out" / "_omip_left_out.py").read_text(), "MODULES = ('palettes',)\n")

            listing.write_text("omnipython.ssdp\n")
            doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertNotIn("httpserver.py", doc["files"])
            self.assertEqual((root / "left-out" / "_omip_left_out.py").read_text(),
                             "MODULES = ('omnipython', 'omnipython-web')\n")

            listing.write_text("httpserver\nomnipython.ssdp\n")
            with contextlib.redirect_stderr(stderr):
                doc = freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))
            self.assertEqual(stderr.getvalue(), "")
            self.assertEqual(doc["files"]["httpserver.py"]["package"], "omnipython")
            self.assertEqual(doc["files"]["omnipython/ssdp.py"]["package"], "omnipython-web")
            self.assertNotIn("_omip_left_out.py", doc["files"])

            listing.write_text("omnipython.webserver\n")
            with self.assertRaisesRegex(SystemExit, "names omnipython.webserver, which omnipython-lib doesn't hold"):
                freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, env, str(manifest))

    def test_a_listing_naming_a_module_the_library_lacks_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "omnipython-lib" / "library"
            (lib / "kit" / "kit").mkdir(parents=True)
            (lib / "kit" / "manifest.py").write_text('package("kit")\n')
            (lib / "kit" / "kit" / "__init__.py").write_text("x = 1\n")
            listing = root / "list.txt"
            listing.write_text("kit.missing\n")
            manifest = root / "manifest.py"
            manifest.write_text('include(%r, listing=%r)\n' % (str(HERE / "modules" / "library_modules.py"), str(listing)))
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                freeze_list.evaluate(str(MICROPYTHON), str(root), None, None, {"OMNIPYTHON_LIBRARY": str(lib)}, str(manifest))


@unittest.skipUnless((MICROPYTHON / "tools" / "manifestfile.py").is_file(), "needs a MicroPython checkout")
class EvaluateFamilies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = self.root / "library"
        for name, version, needs, payload, files in (
            ("omnipython", "2.0", ("omnipython-core", "omnipython-mp4mux", "omnipython-web", "hmilink", "endpointkit"),
             'include("httpserver.py.manifest", opt=options.opt)', ("httpserver.py",)),
            ("omnipython-core", "2.1", ("endpointkit",), 'package("omnipython")',
             ("omnipython/__init__.py", "omnipython/events.py")),
            ("omnipython-mp4mux", "2.2", ("omnipython-core",), 'package("omnipython/mp4mux")',
             ("omnipython/mp4mux/__init__.py", "omnipython/mp4mux/box.py")),
            ("omnipython-web", "2.6", ("omnipython-core",),
             'include("../omnipython/httpserver.py.manifest", opt=options.opt)\nmodule("omnipython/ssdp.py")',
             ("omnipython/ssdp.py",)),
            ("hmilink", "2.3", ("omnipython-core",), 'package("hmilink")', ("hmilink/__init__.py",)),
            ("bledev", "2.4", ("omnipython-core", "hmilink"), 'package("bledev")',
             ("bledev/__init__.py", "bledev/cpble.py", "bledev/fake.py")),
            ("endpointkit", "2.5", (), 'package("endpointkit")',
             ("endpointkit/__init__.py", "endpointkit/providers/lora.py", "endpointkit/providers/wifi.py")),
        ):
            folder = self.lib / name
            folder.mkdir(parents=True)
            requires = "".join(f'require({dep!r}, library="omnipython-lib", opt=options.opt)\n' for dep in needs)
            (folder / "manifest.py").write_text(f'options.defaults(opt=None)\nmetadata(version={version!r})\n{requires}{payload}\n')
            for file in files:
                path = folder / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x = 1\n")
        (self.lib / "omnipython" / "httpserver.py.manifest").write_text(
            'options.defaults(opt=None)\nmodule("httpserver.py", opt=options.opt)\n'
        )

    def evaluate(self, *leave_out, before="", after="", target="", board_dir=None):
        manifest = self.root / "manifest.py"
        manifest.write_text(
            f'include({str(HERE / "modules" / "library.py")!r})\n'
            + before
            + f'include({str(HERE / "modules" / "omnipython" / "manifest.py")!r}, leave_out={leave_out!r})\n'
            + after
        )
        env = {"OMNIPYTHON_LIBRARY": str(self.lib), "OMNIPYTHON_PLATFORM": "board", "OMNIPYTHON_INTERPRETER": "micropython", "OMNIPYTHON_TARGET": target}
        port = target.split("/", 1)[0]
        port_dir = MICROPYTHON / "ports" / port if port else self.root
        return freeze_list.evaluate(str(MICROPYTHON), str(port_dir), str(board_dir) if board_dir else None, None, env, str(manifest))

    def test_canio_is_frozen_only_for_boards_with_can(self):
        canio = self.lib / "canio"
        canio.mkdir()
        (canio / "manifest.py").write_text('module("canio.py")\n')
        (canio / "canio.py").write_text("x = 1\n")
        core = self.lib / "omnipython-core" / "manifest.py"
        core.write_text(core.read_text() + 'require("canio", library="omnipython-lib")\n')
        for target, expected in (
            ("rp2/RPI_PICO2", False),
            ("esp32/ESP32_GENERIC_C2", False),
            ("esp32/ESP32_GENERIC_S3", True),
            ("stm32/ARDUINO_GIGA", False),
            ("stm32/NUCLEO_U5A5ZJ_Q", False),
            ("stm32/ARDUINO_PORTENTA_H7", True),
            ("stm32/NUCLEO_H753ZI", True),
            ("mimxrt/MIMXRT1010_EVK", False),
            ("mimxrt/MIMXRT1060_EVK", True),
            ("alif/ALIF_ENSEMBLE", True),
        ):
            port, board = target.split("/")
            board_dir = MICROPYTHON / "ports" / port / "boards" / board
            with self.subTest(target=target):
                doc = self.evaluate(target=target, board_dir=board_dir)
                self.assertEqual("canio.py" in doc["files"], expected)

    def test_canbus_is_frozen_with_canio_on_boards_with_can(self):
        for name in ("canio", "canbus"):
            folder = self.lib / name
            folder.mkdir()
            (folder / "manifest.py").write_text(f'module("{name}.py")\n')
            (folder / f"{name}.py").write_text("x = 1\n")
        core = self.lib / "omnipython-core" / "manifest.py"
        core.write_text(core.read_text() + 'require("canio", library="omnipython-lib")\n')
        for target, expected in (
            ("rp2/RPI_PICO2", False),
            ("esp32/ESP32_GENERIC_C2", False),
            ("esp32/ESP32_GENERIC_S3", True),
            ("stm32/ARDUINO_GIGA", False),
            ("stm32/NUCLEO_H753ZI", True),
        ):
            port, board = target.split("/")
            board_dir = MICROPYTHON / "ports" / port / "boards" / board
            with self.subTest(target=target):
                doc = self.evaluate(target=target, board_dir=board_dir)
                self.assertEqual("canbus.py" in doc["files"], expected)
                self.assertEqual("canio.py" in doc["files"], expected)

    def test_rp2_without_bluetooth_omits_its_radio_backends(self):
        (self.lib / "bledev" / "bledev" / "mpble.py").write_text("x = 1\n")
        audio = self.lib / "audiodev"
        (audio / "audiodev").mkdir(parents=True)
        (audio / "manifest.py").write_text('package("audiodev")\n')
        for name in ("__init__.py", "bt_audio.py"):
            (audio / "audiodev" / name).write_text("x = 1\n")
        umbrella = self.lib / "omnipython" / "manifest.py"
        with umbrella.open("a") as manifest:
            manifest.write('require("audiodev", library="omnipython-lib")\n')

        for target, before, has_backends in (
            ("rp2/RPI_PICO", 'module.__self__._path_vars["RP2_NO_BLUETOOTH"] = "1"\n', False),
            ("rp2/RPI_PICO2_W", "", True),
        ):
            with self.subTest(target=target):
                files = self.evaluate(target=target, before=before)["files"]
                self.assertEqual("bledev/mpble.py" in files, has_backends)
                self.assertEqual("audiodev/bt_audio.py" in files, has_backends)
                self.assertIn("bledev/__init__.py", files)
                self.assertIn("audiodev/__init__.py", files)

    def test_rp2_without_wlan_omits_the_wifi_wrapper(self):
        core = self.lib / "omnipython-core"
        with (core / "manifest.py").open("a") as manifest:
            manifest.write('module("wifi.py")\nmodule("wifi_manager.py")\n')
        for name in ("wifi.py", "wifi_manager.py"):
            (core / name).write_text("x = 1\n")

        for target, before, has_wlan in (
            ("rp2/RPI_PICO", 'module.__self__._path_vars["RP2_NO_WLAN"] = "1"\n', False),
            ("rp2/RPI_PICO2_W", "", True),
        ):
            with self.subTest(target=target):
                files = self.evaluate(target=target, before=before)["files"]
                self.assertEqual("wifi.py" in files, has_wlan)
                self.assertIn("wifi_manager.py", files)
                self.assertIn("endpointkit/providers/wifi.py", files)

    def test_leaving_out_a_family_stays_in_effect_through_other_requires(self):
        doc = self.evaluate("hmilink", after='require("hmilink", library="omnipython-lib")\n')
        self.assertNotIn("hmilink/__init__.py", doc["files"])
        self.assertNotIn("hmilink", doc["packages"])
        self.assertIn("omnipython/mp4mux/box.py", doc["files"])
        marker = self.root / "left-out" / "_omip_left_out.py"
        self.assertEqual(marker.read_text(), "MODULES = ('bledev', 'hmilink')\n")
        doc = self.evaluate("omnipython-mp4mux")
        self.assertNotIn("omnipython-mp4mux", doc["packages"])
        self.assertEqual(marker.read_text(), "MODULES = ('bledev', 'omnipython')\n")

    def test_leaving_out_a_dotted_member_keeps_the_other_families_and_versions(self):
        doc = self.evaluate("omnipython.mp4mux", "bledev.cpble")
        self.assertNotIn("omnipython/mp4mux/box.py", doc["files"])
        self.assertNotIn("bledev/cpble.py", doc["files"])
        self.assertEqual(doc["files"]["omnipython/events.py"]["version"], "2.1")
        self.assertEqual(doc["files"]["hmilink/__init__.py"]["version"], "2.3")
        marker = self.root / "left-out" / "_omip_left_out.py"
        self.assertEqual(marker.read_text(), "MODULES = ('bledev', 'omnipython')\n")
        doc = self.evaluate("omnipython.mp4mux.box")
        self.assertNotIn("omnipython/mp4mux/box.py", doc["files"])
        self.assertEqual(doc["files"]["omnipython/mp4mux/__init__.py"]["version"], "2.2")
        with self.assertRaisesRegex(SystemExit, "omnipython has no member omnipython.missing"):
            self.evaluate("omnipython.missing")

    def test_a_family_required_twice_is_frozen_once_with_its_omissions(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            doc = self.evaluate("endpointkit.providers.lora", before='require("endpointkit", library="omnipython-lib")\n')
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("endpointkit/providers/lora.py", doc["files"])
        self.assertEqual(doc["files"]["endpointkit/providers/wifi.py"]["version"], "2.5")

    def test_the_shared_httpserver_source_survives_excluding_the_ssdp_family(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            doc = self.evaluate(after='require("omnipython-web", library="omnipython-lib")\n')
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(doc["files"]["httpserver.py"]["from"], str(self.lib / "omnipython" / "httpserver.py"))
        self.assertEqual(doc["files"]["httpserver.py"]["package"], "omnipython-web")
        self.assertEqual(doc["files"]["omnipython/ssdp.py"]["package"], "omnipython-web")
        self.assertNotIn("omnipython/webserver.py", doc["files"])

        doc = self.evaluate("omnipython-web")
        self.assertIn("httpserver.py", doc["files"])
        self.assertNotIn("omnipython/ssdp.py", doc["files"])
        marker = self.root / "left-out" / "_omip_left_out.py"
        self.assertEqual(marker.read_text(), "MODULES = ('bledev', 'omnipython')\n")

        doc = self.evaluate("httpserver")
        self.assertNotIn("httpserver.py", doc["files"])
        self.assertIn("omnipython/ssdp.py", doc["files"])


@unittest.skipUnless((MICROPYTHON / "tools" / "manifestfile.py").is_file(), "needs a MicroPython checkout")
class EvaluateTopLevelOmniPython(unittest.TestCase):
    modules = (
        "avmp4mux", "backends", "boardssdp", "httpserver", "inputevents",
        "keycodes", "netsockets", "orientation",
    )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = self.root / "library"
        aliases = {
            "omnipython-core": ("backends", "inputevents", "keycodes", "netsockets", "orientation"),
            "omnipython-mp4mux": ("avmp4mux",),
            "omnipython-web": ("boardssdp", "httpserver"),
        }
        for name, members in aliases.items():
            self.write(f"{name}/manifest.py", "".join(
                f'include("../omnipython/{member}.py.manifest")\n' for member in members
            ))
        self.write("omnipython/manifest.py", 'metadata(version="3.0")\n'
                   + "".join(f'require("{alias}", library="omnipython-lib")\n' for alias in aliases)
                   + 'package("omnipython")\n'
                   + "".join(f'include("{name}.py.manifest")\n' for name in self.modules))
        self.write("omnipython/omnipython/__init__.py", "")
        for name in self.modules:
            self.write(f"omnipython/{name}.py", "x = 1\n")
            self.write(f"omnipython/{name}.py.manifest", f'module("{name}.py")\n')
        for package, members in (("bledev", ("__init__", "cpble", "fake")), ("endpointkit", ("__init__",))):
            self.write(f"{package}/manifest.py", f'package("{package}")\n')
            for member in members:
                self.write(f"{package}/{package}/{member}.py", "")

    def write(self, name, text):
        path = self.lib / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def evaluate(self, include):
        manifest = self.root / "manifest.py"
        manifest.write_text(include)
        env = {"OMNIPYTHON_LIBRARY": str(self.lib), "OMNIPYTHON_PLATFORM": "board",
               "OMNIPYTHON_INTERPRETER": "micropython", "OMNIPYTHON_TARGET": ""}
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            doc = freeze_list.evaluate(str(MICROPYTHON), str(self.root), None, None, env, str(manifest))
        self.assertEqual(stderr.getvalue(), "")
        return doc

    def test_a_selective_listing_freezes_each_top_level_module_from_omnipython(self):
        listing = self.root / "library-modules.txt"
        listing.write_text("\n".join(("omnipython", *self.modules, "httpserver")) + "\n")
        include = 'include(%r, listing=%r)\n' % (str(HERE / "modules/library_modules.py"), str(listing))
        doc = self.evaluate(include)
        wanted = {"omnipython/__init__.py", *(f"{name}.py" for name in self.modules)}
        self.assertEqual(doc["files"].keys(), wanted)
        self.assertEqual(doc["packages"], {"omnipython": "3.0"})

        listing.write_text("\n".join(("omnipython", *self.modules[1:])) + "\n")
        doc = self.evaluate(include)
        self.assertEqual(doc["files"].keys(), (wanted - {"avmp4mux.py"}) | {"_omip_left_out.py"})
        marker = self.root / "left-out" / "_omip_left_out.py"
        self.assertEqual(marker.read_text(), "MODULES = ('omnipython',)\n")

    def test_leaving_out_the_top_level_mux_keeps_the_other_shared_files(self):
        include = 'include(%r, leave_out=("avmp4mux",))\n' % str(HERE / "modules/omnipython/manifest.py")
        doc = self.evaluate(include)
        wanted = {"omnipython/__init__.py", *(f"{name}.py" for name in self.modules[1:])}
        self.assertEqual(doc["files"].keys(), wanted | {"_omip_left_out.py", "bledev/__init__.py", "endpointkit/__init__.py"})
        marker = self.root / "left-out" / "_omip_left_out.py"
        self.assertEqual(marker.read_text(), "MODULES = ('avmp4mux', 'bledev')\n")


if __name__ == "__main__":
    unittest.main()
