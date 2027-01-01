# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test that fill_locks resolves both locks and writes patches that record them."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_lock_drift as drift
import fill_locks
import pins
import test_move_locks
from test_move_locks import BUILDS, LATEST, NEW_COMMIT, OLD_COMMIT, fake_newest

# The apps row trails in the library lock the omnipython release carries.
LIBRARY = test_move_locks.LIBRARY.replace("v0.2.1rc36", "v0.2.1rc35")


class FillLocksTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.pick_release = drift.newest_release
        for name, value in (("newest_release", fake_newest), ("tag_commit", lambda repo, tag: NEW_COMMIT)):
            patcher = patch.object(drift, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.builds = self.root / "DEPENDENCIES.lock"
        self.builds.write_text(BUILDS, encoding="utf-8")
        self.asked = []

    def fetch(self, ref):
        self.asked.append(ref)
        return LIBRARY

    def fill(self):
        return fill_locks.fill(self.builds, self.root / "out", self.fetch)

    def test_the_library_lock_comes_from_the_release_the_filled_builds_lock_names(self):
        moves = self.fill()
        self.assertEqual(self.asked, [LATEST["PyDevices/omnipython"], None])
        self.assertEqual({lock for lock, *_ in moves}, {"DEPENDENCIES.lock", "lib-lock.json"})

    def test_resolved_files_hold_the_newest_releases_and_the_checkout_is_untouched(self):
        self.fill()
        out = self.root / "out"
        self.assertIn("# tag v0.10.0rc49", (out / "DEPENDENCIES.lock").read_text())
        self.assertIn("v0.2.1rc35", (out / "lib-lock.json").read_text())
        self.assertIn("+    \"applibs\": {\"repository\": \"PyDevices/apps\", \"ref\": \"v0.2.1rc36\"}", (out / "library-lock.patch").read_text())
        self.assertEqual(self.builds.read_text(), BUILDS)

    def test_audiodsp_follows_the_newest_release_on_omnipython_main_and_the_release_in_the_build(self):
        # audiodsp rc14 is published, but the release's lib-lock carries rc13: this build and its Builds lock stay
        # on rc13, and OmniPython's main moves to rc14 so the next release carries it.
        self.fill()
        out = self.root / "out"
        resolved = pins.parse((out / "DEPENDENCIES.lock").read_text())
        self.assertEqual(resolved["audiodsp"].tag, "v0.6.21rc13")
        self.assertIn("v0.6.21rc13", (out / "lib-lock.json").read_text())
        self.assertNotIn("v0.6.21rc14", (out / "lib-lock.json").read_text())
        patch_text = (out / "library-lock.patch").read_text()
        self.assertIn('+      "ref": "v0.6.21rc14"', patch_text)
        self.assertEqual(patch_text.count("v0.6.21rc14"), 2)
        behind = BUILDS.replace("v0.6.21rc13", "v0.6.21rc12")
        self.builds.write_text(behind)
        moves = self.fill()
        self.assertIn(("DEPENDENCIES.lock", "audiodsp", "PyDevices/audiodsp", "v0.6.21rc12", "v0.6.21rc13"), moves)
        advanced = pins.parse((out / "DEPENDENCIES.lock").read_text())["audiodsp"]
        self.assertEqual((advanced.tag, advanced.ref), ("v0.6.21rc13", NEW_COMMIT))
        self.assertEqual(fill_locks.carried_audiodsp((out / "lib-lock.json").read_text()), advanced.tag)

    def test_canary_moves_standalone_modules_and_audiodsp_without_recording(self):
        builds = BUILDS + (
            f"gifio https://github.com/PyDevices/gifio.git {OLD_COMMIT}  # tag v0.2.0\n"
            f"ulab https://github.com/v923z/micropython-ulab.git {OLD_COMMIT}\n"
            f"esp-idf https://github.com/espressif/esp-idf.git {OLD_COMMIT}  # tag v5.5.6\n"
        )
        self.builds.write_text(builds, encoding="utf-8")
        out = self.root / "canary"
        with patch.dict(LATEST, {"PyDevices/gifio": "v0.2.1"}):
            moves = fill_locks.fill(self.builds, out, self.fetch, canary=True)
        resolved = pins.parse((out / "DEPENDENCIES.lock").read_text())
        self.assertEqual((resolved["gifio"].tag, resolved["gifio"].ref), ("v0.2.1", NEW_COMMIT))
        self.assertEqual(resolved["audiodsp"].tag, LATEST["PyDevices/audiodsp"])
        self.assertEqual(fill_locks.carried_audiodsp((out / "lib-lock.json").read_text()), resolved["audiodsp"].tag)
        self.assertIn(("DEPENDENCIES.lock", "gifio", "PyDevices/gifio", "v0.2.0", "v0.2.1"), moves)
        self.assertEqual(resolved["ulab"], pins.parse(builds)["ulab"])
        self.assertEqual(resolved["esp-idf"], pins.parse(builds)["esp-idf"])
        self.assertEqual(self.asked, [LATEST["PyDevices/omnipython"]])
        self.assertEqual(set(p.name for p in out.iterdir()), {"DEPENDENCIES.lock", "lib-lock.json"})
        self.assertEqual(self.builds.read_text(), builds)

    def test_an_eligible_final_cannot_downgrade_carried_audiodsp(self):
        original = BUILDS.replace("v0.6.21rc13", "v0.6.21rc14")
        self.builds.write_text(original, encoding="utf-8")
        releases = {repo: {tag: 1} for repo, tag in LATEST.items()}
        releases[drift.LIBRARY] = {"v0.10.0": 2, "v0.10.0rc48": 1}
        self.pick_release.cache_clear()
        self.addCleanup(self.pick_release.cache_clear)

        def fetch(ref):
            self.asked.append(ref)
            return LIBRARY.replace("v0.6.21rc13", "v0.6.21rc12") if ref == "v0.10.0" else LIBRARY

        out = self.root / "out"
        with (patch.object(drift, "newest_release", self.pick_release),
              patch.object(drift, "published_releases", side_effect=releases.__getitem__),
              patch.object(drift, "missing_assets", return_value=())):
            with self.assertRaisesRegex(drift.AuditError, r"v0\.10\.0 carries audiodsp v0\.6\.21rc12.*v0\.6\.21rc14"):
                fill_locks.fill(self.builds, out, fetch, channel="all")
        self.assertEqual(self.asked, ["v0.10.0"])
        self.assertEqual(self.builds.read_text(encoding="utf-8"), original)
        self.assertFalse(out.exists())

    def test_differing_audiodsp_tags_must_be_comparable(self):
        for recorded, carried in (("audio-custom", "v0.6.21rc14"), ("v0.6.21rc13", "audio-custom")):
            with self.subTest(recorded=recorded, carried=carried):
                self.builds.write_text(BUILDS.replace("v0.6.21rc13", recorded), encoding="utf-8")
                library = LIBRARY.replace("v0.6.21rc13", carried)
                out = self.root / recorded
                with self.assertRaisesRegex(drift.AuditError, "cannot compare"):
                    fill_locks.fill(self.builds, out, lambda ref: library)
                self.assertFalse(out.exists())

    def test_the_patches_apply_to_the_old_files_and_give_the_resolved_ones(self):
        self.fill()
        out = self.root / "out"
        repo = self.root / "repo"
        repo.mkdir()
        (repo / "DEPENDENCIES.lock").write_text(BUILDS)
        (repo / "lib-lock.json").write_text(LIBRARY)
        for name in ("builds-lock.patch", "library-lock.patch"):
            subprocess.run(["git", "apply", str(out / name)], cwd=repo, check=True)
        self.assertEqual((repo / "DEPENDENCIES.lock").read_text(), (out / "DEPENDENCIES.lock").read_text())
        # The library patch records the moved rows on OmniPython's main; the build's own copy stays the release's.
        self.assertEqual((repo / "lib-lock.json").read_text(), LIBRARY.replace("rc35", "rc36").replace("v0.6.21rc13", "v0.6.21rc14"))

    def test_nothing_to_move_gives_empty_patches(self):
        self.fill()
        self.builds.write_text((self.root / "out" / "DEPENDENCIES.lock").read_text())
        moves = fill_locks.fill(self.builds, self.root / "again", lambda ref: test_move_locks.LIBRARY)
        # Only audiodsp is left, and only in OmniPython's main: the release still carries the older tag.
        self.assertEqual({(lock, name) for lock, name, *_ in moves},
                         {("lib-lock.json", "audiocomponent"), ("lib-lock.json", "audiovorbis")})
        self.assertEqual((self.root / "again" / "builds-lock.patch").read_text(), "")
        self.assertIn("No managed lock rows need updating", fill_locks.summary([]))

    def test_channel_reaches_both_automatic_selections(self):
        with patch.object(drift, "newest_release", side_effect=fake_newest) as newest:
            fill_locks.fill(self.builds, self.root / "out", self.fetch, channel="final")
        self.assertTrue(all(call.args[2] == "final" for call in newest.call_args_list))
        self.assertIn("PyDevices/omnipython", {call.args[0] for call in newest.call_args_list})
        self.assertIn("PyDevices/apps", {call.args[0] for call in newest.call_args_list})

    def test_a_channel_with_no_eligible_release_fails_loudly(self):
        def none(repo, pyodide, channel):
            return None, {}

        with patch.object(drift, "newest_release", none), self.assertRaises(drift.AuditError):
            self.fill()


if __name__ == "__main__":
    unittest.main()
