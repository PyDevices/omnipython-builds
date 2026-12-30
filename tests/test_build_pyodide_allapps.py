# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check how the All Apps page selects releases and resolves requirements."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

BUILDER = Path(__file__).resolve().parents[1] / "scripts" / "build_pyodide_allapps.py"
sys.path.insert(0, str(BUILDER.parent))
import build_pyodide_allapps as allapps
import fill_locks
import pins
from test_move_locks import BUILDS, LATEST, LIBRARY, NEW_COMMIT, fake_newest


class AppsPin(unittest.TestCase):
    def build(self, applibs, apps_flag=None, lock_text=None, tag="v0.10.0rc35"):
        lock_url = allapps.OMNIPYTHON_RAW % (tag, "lib-lock.json")
        if lock_text is None:
            lock_text = json.dumps({"pinned": {"applibs": applibs}})
        files = {
            lock_url: lock_text,
            allapps.OMNIPYTHON_RAW % (tag, "packages/palettes/VERSION"): "1.0\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            args = [str(BUILDER), "--omnipython-version", tag, "--out", tmp]
            if apps_flag is not None:
                args += ["--apps-version", apps_flag]
            with patch.object(sys, "argv", args), \
                 patch.object(allapps, "fetch_text", side_effect=files.__getitem__) as fetch_text, \
                 patch.object(allapps, "fetch_pyodide", return_value=(
                     "1.0", {"python": "3.12.9", "abi_version": "2026_0"}, [])), \
                 patch.object(allapps, "resolve", return_value=[]) as resolve:
                allapps.main()
            self.assertEqual(sum(call.args == (lock_url,) for call in fetch_text.call_args_list), 1)
            return dict(resolve.call_args.args[0])

    def test_omitting_flag_uses_lock_ref_for_both_packages(self):
        wanted = self.build({"repository": "PyDevices/apps", "ref": "v0.2.1rc29"})
        self.assertEqual(wanted["omnipython-apps"], "0.2.1rc29")
        self.assertEqual(wanted["omnipython-applibs"], "0.2.1rc29")

    def test_explicit_final_release_reads_apps_from_its_tag(self):
        wanted = self.build({"repository": "PyDevices/apps", "ref": "v0.3.1"}, "v0.3.1", tag="v0.11.1")
        self.assertEqual(wanted["omnipython"], "0.11.1")
        self.assertEqual(wanted["omnipython-desktop"], "0.11.1")
        self.assertEqual(wanted["omnipython-apps"], "0.3.1")
        self.assertEqual(wanted["omnipython-applibs"], "0.3.1")

    def test_agreeing_flag_accepts_tag_and_package_version(self):
        for flag in ("v0.2.1rc29", "0.2.1rc29"):
            with self.subTest(flag=flag):
                wanted = self.build({"repository": "PyDevices/apps", "ref": "v0.2.1rc29"}, flag)
                self.assertEqual(wanted["omnipython-apps"], "0.2.1rc29")

    def test_disagreeing_flag_names_both_versions(self):
        with self.assertRaisesRegex(SystemExit, r"v0\.2\.1rc30.*v0\.2\.1rc29"):
            self.build({"repository": "PyDevices/apps", "ref": "v0.2.1rc29"}, "v0.2.1rc30")

    def test_missing_or_empty_ref_fails_even_with_flag(self):
        for applibs in ({"repository": "PyDevices/apps"}, {"repository": "PyDevices/apps", "ref": ""}):
            with self.subTest(applibs=applibs):
                with self.assertRaisesRegex(SystemExit, r"lib-lock\.json.*applibs\.ref"):
                    self.build(applibs, "v0.2.1rc29")

    def test_wrong_repository_fails(self):
        with self.assertRaisesRegex(SystemExit, r"lib-lock\.json.*applibs\.repository.*PyDevices/apps"):
            self.build({"repository": "PyDevices/other", "ref": "v0.2.1rc29"})

    def test_unreadable_lock_fails(self):
        with self.assertRaisesRegex(SystemExit, r"could not read .*lib-lock\.json"):
            self.build({}, lock_text="{")

    def test_release_with_filled_lock_uses_the_same_apps_as_micropython(self):
        release_tag = "v0.11.1rc1"
        apps_tag = "v0.3.1rc1"
        releases = {**LATEST, "PyDevices/omnipython": release_tag, "PyDevices/apps": apps_tag}
        initial_library = LIBRARY.replace(LATEST["PyDevices/apps"], "v0.3.0")
        release_library = initial_library.replace("v0.3.0", apps_tag)
        library_at = {"v0.11.0": initial_library, release_tag: release_library, None: release_library}

        def newest(repo, pyodide):
            if repo in ("PyDevices/omnipython", "PyDevices/apps"):
                return releases[repo], {}
            return fake_newest(repo, pyodide)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            builds_lock = root / "DEPENDENCIES.lock"
            builds_lock.write_text(BUILDS, encoding="utf-8")
            out = root / "resolved-locks"
            with patch.object(fill_locks.drift, "newest_release", newest), \
                 patch.object(fill_locks.drift, "tag_commit", return_value=NEW_COMMIT):
                fill_locks.fill(builds_lock, out, library_at.__getitem__)
            lock = out / "lib-lock.json"
            # The MicroPython workflow reads the Apps ref from this file.
            native_apps_ref = json.loads(lock.read_text(encoding="utf-8"))["pinned"]["applibs"]["ref"]
            resolved = pins.read(out)
            native_omni_ref = resolved["omnipython-lib"].tag
            self.assertEqual((native_omni_ref, native_apps_ref), (release_tag, apps_tag))
            palettes = allapps.OMNIPYTHON_RAW % (native_omni_ref, "packages/palettes/VERSION")
            args = [str(BUILDER), "--omnipython-version", native_omni_ref, "--apps-version", native_apps_ref,
                    "--resolved-library-lock", str(lock), "--out", str(Path(tmp) / "page")]
            with patch.object(sys, "argv", args), \
                 patch.object(allapps, "read_lock", return_value=resolved), \
                 patch.object(allapps, "fetch_text", side_effect={palettes: "1.0\n"}.__getitem__), \
                 patch.object(allapps, "fetch_pyodide", return_value=(
                     "1.0", {"python": "3.12.9", "abi_version": "2026_0"}, [])), \
                 patch.object(allapps, "resolve", return_value=[]) as resolve:
                allapps.main()
            wanted = dict(resolve.call_args.args[0])
            self.assertEqual(wanted["omnipython-apps"], "0.3.1rc1")
            self.assertEqual(wanted["omnipython-applibs"], "0.3.1rc1")
            self.assertEqual(resolve.call_args.args[3], {})

    def test_candidate_uses_its_source_lock_and_local_wheel_versions(self):
        ref = "a" * 40
        lock_url = allapps.OMNIPYTHON_RAW % (ref, "lib-lock.json")
        files = {
            lock_url: json.dumps({"pinned": {"applibs": {"repository": "PyDevices/apps", "ref": "v0.2.1"}}}),
            allapps.OMNIPYTHON_RAW % (ref, "packages/palettes/VERSION"): "1.0\n",
        }
        versions = {"omnipython": "0.11.0", "omnipython-desktop": "0.11.0",
                    "omnipython-apps": "0.3.0", "omnipython-applibs": "0.3.0"}
        with tempfile.TemporaryDirectory() as tmp:
            args = [str(BUILDER), "--omnipython-version", "0.11.0", "--apps-version", "0.3.0",
                    "--omnipython-source-ref", ref, "--out", str(Path(tmp) / "page")]
            for project, version in versions.items():
                wheel = Path(tmp) / f"{project}-{version}.whl"
                with zipfile.ZipFile(wheel, "w") as archive:
                    archive.writestr(f"{project}-{version}.dist-info/METADATA",
                                     f"Name: {project}\nVersion: {version}\n")
                args += ["--wheel", str(wheel)]
            with patch.object(sys, "argv", args), \
                 patch.object(allapps, "fetch_text", side_effect=files.__getitem__), \
                 patch.object(allapps, "fetch_pyodide", return_value=(
                     "1.0", {"python": "3.12.9", "abi_version": "2026_0"}, [])), \
                 patch.object(allapps, "resolve", return_value=[]) as resolve:
                allapps.main()
                wanted = dict(resolve.call_args.args[0])
                self.assertEqual({project: wanted[project] for project in versions}, versions)
                self.assertEqual(set(resolve.call_args.args[3]), set(versions))
            with patch.object(sys, "argv", args[:-2]), \
                 patch.object(allapps, "fetch_text", side_effect=files.__getitem__):
                with self.assertRaisesRegex(SystemExit, r"candidate needs a local omnipython-applibs 0\.3\.0 wheel"):
                    allapps.main()


class ResolveMarkers(unittest.TestCase):
    def resolve(self, requirement, python):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            wheel = out / "desktop-1.0-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as archive:
                archive.writestr("desktop-1.0.dist-info/METADATA",
                                 f"Name: desktop\nVersion: 1.0\nRequires-Dist: {requirement}\n\n")
            info = {"arch": "wasm32", "abi_version": "2026_0", "python": python}
            return allapps.resolve([("desktop", "1.0")], info, [], {"desktop": wheel}, out)

    def test_desktop_dependencies_follow_pyodides_python_version(self):
        requirements = {
            "omnipython-pygraphics": (
                "omnipython-pygraphics>=0.3.1rc4; python_version >= '3.11' "
                "and sys_platform != 'darwin' and (sys_platform != 'emscripten' or python_version >= '3.13')"
            ),
            "omnipython-audiodsp": (
                "omnipython-audiodsp>=0.6.20; python_version >= '3.11' "
                "and (sys_platform != 'emscripten' or python_version >= '3.13')"
            ),
        }
        for project, requirement in requirements.items():
            with self.subTest(project=project, python="3.13"):
                with self.assertRaisesRegex(SystemExit, f"desktop needs {project}"):
                    self.resolve(requirement, "3.13.2")
            with self.subTest(project=project, python="3.12"):
                self.assertEqual(len(self.resolve(requirement, "3.12.9")), 1)

    def test_flat_and_uses_the_page_platform_and_machine(self):
        with self.assertRaisesRegex(SystemExit, "desktop needs dependency"):
            self.resolve("dependency; sys_platform == 'emscripten' and platform_machine == 'wasm32'", "3.13.2")
        self.assertEqual(len(self.resolve(
            "dependency; sys_platform == 'emscripten' and platform_machine == 'x86_64'", "3.13.2")), 1)

    def test_windows_requirement_is_skipped(self):
        self.assertEqual(len(self.resolve("dependency; sys_platform == 'win32'", "3.13.2")), 1)

    def test_extra_requirement_is_skipped(self):
        self.assertEqual(len(self.resolve("dependency; extra == 'audio'", "3.13.2")), 1)

    def test_unrecognized_marker_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, "build can't judge"):
            self.resolve("dependency; unknown_marker == 'x'", "3.13.2")

    def test_host_value_cannot_fill_in_missing_page_value(self):
        with self.assertRaisesRegex(SystemExit, "build can't judge"):
            self.resolve("dependency; sys_platform == 'win32' and os_name == 'posix'", "3.13.2")
