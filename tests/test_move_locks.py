# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test that move_locks rewrites only the stale values in both locks."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_lock_drift as drift
import move_locks
import pins

OLD_COMMIT = "a" * 40
NEW_COMMIT = "b" * 40
LIBRARY = """{
  "repo": {"audiocomponent": {"description": "not a pin"}},
  "pinned": {
    "audiocomponent": {
      "repository": "PyDevices/audiodsp",
      "ref": "v0.6.21rc13",
      "description": "Shared controls"
    },
    "audiovorbis": {
      "repository": "PyDevices/audiodsp",
      "ref": "v0.6.21rc13",
      "description": "Vorbis"
    },
    "audioinstruments": {"repository": "PyDevices/audioinstruments", "ref": "v0.5.6rc8"},
    "audioeffects": {"repository": "PyDevices/audioeffects", "ref": "v0.5.4rc6"},
    "pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.3.1rc6", "deps": ["pngio"]},
    "applibs": {"repository": "PyDevices/apps", "ref": "v0.2.1rc36"}
  }
}
"""
BUILDS = f"""# comment
pyodide           https://example.org/pyodide-core-314.0.8.tar.bz2    314.0.8
audiodsp          https://github.com/PyDevices/audiodsp.git           {OLD_COMMIT}  # tag v0.6.21rc13
pygraphics        https://github.com/PyDevices/pygraphics.git         {OLD_COMMIT}  # tag v0.3.1rc6
omnipython-lvgl   https://github.com/PyDevices/omnipython-lvgl.git    {OLD_COMMIT}  # tag v9.6.4.dev5
omnipython-lib    https://github.com/PyDevices/omnipython.git         {OLD_COMMIT}  # tag v0.10.0rc48
"""
LATEST = {"PyDevices/audiodsp": "v0.6.21rc14", "PyDevices/audioinstruments": "v0.5.6rc8",
          "PyDevices/audioeffects": "v0.5.4rc6", "PyDevices/pygraphics": "v0.3.1rc6",
          "PyDevices/apps": "v0.2.1rc36", "PyDevices/omnipython-lvgl": "v9.6.4.dev5",
          "PyDevices/omnipython": "v0.10.0rc49"}


def fake_newest(repo, pyodide, channel):
    return LATEST[repo], {}


class MoveLocksTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("newest_release", fake_newest), ("tag_commit", lambda repo, tag: NEW_COMMIT)):
            patcher = patch.object(drift, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stale_library_rows_move_and_nothing_else_changes(self):
        text, changes = move_locks.move_library(LIBRARY, "314.0.8")
        self.assertEqual(text, LIBRARY.replace("v0.6.21rc13", "v0.6.21rc14"))
        self.assertEqual([c[0] for c in changes], ["audiocomponent", "audiovorbis"])
        self.assertEqual(json.loads(text)["pinned"]["audiovorbis"]["ref"], "v0.6.21rc14")

    def test_stale_builds_rows_move_with_their_commit(self):
        text, changes = move_locks.move_builds(BUILDS, pins.parse(BUILDS))
        expected = BUILDS.replace(f"{OLD_COMMIT}  # tag v0.6.21rc13", f"{NEW_COMMIT}  # tag v0.6.21rc14")
        expected = expected.replace(f"{OLD_COMMIT}  # tag v0.10.0rc48", f"{NEW_COMMIT}  # tag v0.10.0rc49")
        self.assertEqual(text, expected)
        self.assertEqual([c[0] for c in changes], ["audiodsp", "omnipython-lib"])

    def test_current_files_are_unchanged(self):
        moved, _ = move_locks.move_library(LIBRARY, "314.0.8")
        self.assertEqual(move_locks.move_library(moved, "314.0.8"), (moved, []))
        text, _ = move_locks.move_builds(BUILDS, pins.parse(BUILDS))
        self.assertEqual(move_locks.move_builds(text, pins.parse(text)), (text, []))

    def test_a_row_ahead_of_the_newest_release_stays(self):
        ahead = LIBRARY.replace("v0.6.21rc13", "v0.6.21rc15")
        self.assertEqual(move_locks.move_library(ahead, "314.0.8"), (ahead, []))

    def test_the_two_locks_agree_on_audiodsp_after_both_move(self):
        library, _ = move_locks.move_library(LIBRARY, "314.0.8")
        text, _ = move_locks.move_builds(BUILDS, pins.parse(BUILDS))
        builds = pins.parse(text)["audiodsp"]
        for name in drift.AUDIO_ROWS:
            row = json.loads(library)["pinned"][name]
            self.assertEqual((row["ref"], drift.tag_commit(row["repository"], row["ref"])), (builds.tag, builds.ref))

    def test_dry_run_writes_nothing_and_a_run_writes_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lib-lock.json"
            path.write_bytes(LIBRARY.replace("\n", "\r\n").encode())
            move = lambda text: move_locks.move_library(text, "314.0.8")
            with redirect_stdout(StringIO()) as out:
                move_locks.run(path, move, dry_run=True)
                self.assertIn("audiocomponent: PyDevices/audiodsp v0.6.21rc13 -> v0.6.21rc14", out.getvalue())
                self.assertIn(b"rc13", path.read_bytes())
                move_locks.run(path, move, dry_run=False)
            self.assertEqual(path.read_bytes(), LIBRARY.replace("\n", "\r\n").replace("rc13", "rc14").encode())

    def test_a_builds_row_without_a_tag_is_an_error(self):
        untagged = BUILDS.replace("  # tag v0.10.0rc48", "")
        with self.assertRaises(drift.AuditError):
            move_locks.move_builds(untagged, pins.parse(untagged))


if __name__ == "__main__":
    unittest.main()
