# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test release selection, native asset reporting and audiodsp agreement."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_lock_drift as drift


def release(tag, release_id, *, draft=False, prerelease=True, published="2026-12-21"):
    return dict(tag_name=tag, id=release_id, draft=draft, prerelease=prerelease, published_at=published)


class LockDriftTests(unittest.TestCase):
    def setUp(self):
        for function in (drift.newest_release, drift.tag_commit, drift.assets):
            self.addCleanup(function.cache_clear)

    def test_selects_highest_published_prerelease_by_version(self):
        data = [
            release("v1.2.0rc9", 1, published="2026-12-22"),
            release("v1.2.0rc10", 2),
            release("v1.2.0rc11", 3, draft=True),
            release("v1.2.0rc12", 4, published=None),
            release("v1.2.0", 5, prerelease=False),
            release("v1.2.0rc13", 6, prerelease=False),
            release("package-v2.0.0rc1", 7),
            release("v1.2.0.dev20", 8),
        ]
        with patch.object(drift, "github", return_value=data) as github:
            self.assertEqual(drift.newest_release("org/repo"), ("v1.2.0rc10", 2))
        github.assert_called_once_with("repos/org/repo/releases?per_page=100", paginate=True)

    def test_peels_an_annotated_tag(self):
        data = [{"object": {"type": "tag", "sha": "annotation"}},
                {"object": {"type": "commit", "sha": "commit"}}]
        with patch.object(drift, "github", side_effect=data) as github:
            self.assertEqual(drift.tag_commit("org/repo", "v1.2.0rc10"), "commit")
        self.assertEqual(github.call_args_list[0].args[0], "repos/org/repo/git/ref/tags/v1.2.0rc10")

    def test_current_native_pin_can_have_unpublished_assets(self):
        data = [{"name": "audiovorbis-x64.mpy", "state": "uploaded", "size": 10},
                {"name": "audiovorbis-rv32imc.mpy", "state": "starter", "size": 0},
                {"name": "audiovorbis-rv32imc.mpy.json", "state": "uploaded", "size": 10}]
        manifest = {"native_release": {"asset": "audiovorbis-{arch}.mpy", "archs": ["x64", "rv32imc"]}}
        findings = []
        with (patch.object(drift, "newest_release", return_value=("v1.2.0rc10", 2)),
              patch.object(drift, "tag_commit", return_value="commit"),
              patch.object(drift, "github", return_value=data),
              patch.object(drift, "contents", return_value=manifest)):
            drift.check_pin("pinned.audiovorbis", "org/repo", "v1.2.0rc10", findings,
                            native={"native": "natmod/audiovorbis"})
        self.assertEqual(len(findings), 1)
        self.assertIn("unpublished required assets (audiovorbis-rv32imc.mpy, audiovorbis-x64.mpy.json)", findings[0])

    def test_checks_both_audio_rows_for_tag_and_commit(self):
        builds = drift.pins.Pin("audiodsp", "https://github.com/PyDevices/audiodsp.git", "same", "v1.0.0rc2")
        lib = {
            "audiocomponent": {"repository": "PyDevices/audiodsp", "ref": "v1.0.0rc1"},
            "audiovorbis": {"repository": "PyDevices/audiodsp", "ref": "v1.0.0rc2"},
        }
        findings = []
        with patch.object(drift, "tag_commit", side_effect=["same", "different"]):
            drift.check_audio(builds, lib, "lib-lock.json", findings)
        self.assertEqual(len(findings), 2)
        self.assertIn("pinned.audiocomponent: audiodsp mismatch", findings[0])
        self.assertIn("pinned.audiovorbis: audiodsp mismatch", findings[1])


if __name__ == "__main__":
    unittest.main()
