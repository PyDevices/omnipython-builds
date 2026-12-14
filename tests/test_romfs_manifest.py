# SPDX-FileCopyrightText: 2026 PyDevices
#
# SPDX-License-Identifier: MIT

"""Unit tests for modules/romfs_manifest.py, which moves a manifest's Python to
ROMFS and keeps the named boot files frozen. They run it with MicroPython's own
tools/manifestfile.py.

    PYTHONPATH=tests python3 -m unittest test_romfs_manifest -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
MICROPYTHON = next(
    (p for p in (REPO / "micropython", REPO.parent / "micropython", Path(os.environ.get("MPY_DIR", "/nonexistent")))
     if (p / "tools" / "manifestfile.py").is_file()),
    None,
)


@unittest.skipUnless(MICROPYTHON, "needs a MicroPython checkout")
class RomfsManifest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # romfs_manifest.py includes firmware_info.py, which has its own tests.
        modules = self.root / "modules"
        modules.mkdir()
        (modules / "firmware_info.py").write_text("")
        (modules / "romfs_manifest.py").write_text((REPO / "modules" / "romfs_manifest.py").read_text())
        for name in ("_boot.py", "app.py", "versioned.py"):
            (self.root / name).write_text("NAME = %r\n" % name)
        self.listing = self.root / "build" / "python-to-romfs.json"
        self.listing.parent.mkdir()
        path = patch.object(sys, "path", [str(MICROPYTHON / "tools"), *sys.path])
        path.start()
        self.addCleanup(path.stop)

    def run_manifest(self, keep, listing=True, mode="MODE_FREEZE", keep_if_frozen=()):
        """Evaluate a manifest that ends with romfs_manifest.py. Returns its files."""
        import manifestfile

        (self.root / "versioned_manifest.py").write_text('metadata(version="1.2.3")\nmodule("versioned.py")\n')
        manifest = self.root / "manifest.py"
        marker = 'module("_omip_left_out.py")\n' if (self.root / "_omip_left_out.py").is_file() else ""
        manifest.write_text(
            'module("_boot.py")\nmodule("app.py")\ninclude("versioned_manifest.py")\n'
            + marker + 'include("modules/romfs_manifest.py", keep=%r, keep_if_frozen=%r)\n' % (keep, keep_if_frozen)
        )
        env = {"OMNIPYTHON_PYTHON_TO_ROMFS": str(self.listing)} if listing else {}
        with patch.dict(os.environ, env):
            if not listing:
                os.environ.pop("OMNIPYTHON_PYTHON_TO_ROMFS", None)
            m = manifestfile.ManifestFile(getattr(manifestfile, mode), {"MPY_DIR": str(MICROPYTHON)})
            m.execute(str(manifest))
        return [f.target_path for f in m.files()]

    def test_keep_stays_frozen_and_the_rest_are_listed(self):
        self.assertEqual(self.run_manifest(("_boot.py",)), ["_boot.py"])
        entries = {target: source for source, target, _ in json.loads(self.listing.read_text())}
        self.assertEqual(sorted(entries), ["app.py", "versioned.py"])
        self.assertTrue(Path(entries["app.py"]).read_text().startswith("NAME = 'app.py'\n"))

    def test_a_versioned_package_gets_its_version(self):
        self.run_manifest(("_boot.py",))
        entries = {target: source for source, target, _ in json.loads(self.listing.read_text())}
        namespace = {}
        exec(Path(entries["versioned.py"]).read_text(), namespace)
        self.assertEqual(namespace["__version__"], "1.2.3")
        self.assertNotIn("__version__", (self.root / "versioned.py").read_text())

    def test_without_a_listing_everything_stays_frozen(self):
        self.assertEqual(self.run_manifest(("_boot.py",), listing=False), ["_boot.py", "app.py", "versioned.py"])
        self.assertFalse(self.listing.exists())

    def test_a_kept_file_the_manifest_lacks_stops_the_build(self):
        for listing in (True, False):
            with self.subTest(listing=listing), self.assertRaisesRegex(Exception, "inisetup.py"):
                self.run_manifest(("_boot.py", "inisetup.py"), listing=listing)
        self.assertFalse(self.listing.exists())

    def test_a_partial_package_marker_stays_frozen_only_if_the_build_has_it(self):
        self.assertEqual(self.run_manifest(("_boot.py",), keep_if_frozen=("_omip_left_out.py",)), ["_boot.py"])
        (self.root / "_omip_left_out.py").write_text("MODULES = ()\n")
        self.assertEqual(self.run_manifest(("_boot.py",), keep_if_frozen=("_omip_left_out.py",)),
                         ["_boot.py", "_omip_left_out.py"])

    def test_the_c_module_pass_has_no_files_to_check(self):
        self.assertEqual(self.run_manifest(("_boot.py",), mode="MODE_LIST_C_MODULES"), [])
        self.assertFalse(self.listing.exists())


if __name__ == "__main__":
    unittest.main()
