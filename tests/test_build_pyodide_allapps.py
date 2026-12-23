# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check how the All Apps page resolves requirements for Pyodide."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_pyodide_allapps as allapps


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
