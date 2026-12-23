# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test release selection, native asset reporting and audiodsp agreement."""

import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_lock_drift as drift


def release(tag, release_id, *, draft=False, prerelease=True, published="2026-12-21"):
    return dict(tag_name=tag, id=release_id, draft=draft, prerelease=prerelease, published_at=published)


class LockDriftTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.clear_caches)

    def clear_caches(self):
        for function in (drift.published_prereleases, drift.newest_release, drift.tag_commit,
                         drift.assets, drift.missing_assets):
            function.cache_clear()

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
            self.assertEqual(drift.newest_release("org/repo"), ("v1.2.0rc10", {}))
        github.assert_called_once_with("repos/org/repo/releases?per_page=100", paginate=True)

    def test_peels_an_annotated_tag(self):
        data = [{"object": {"type": "tag", "sha": "annotation"}},
                {"object": {"type": "commit", "sha": "commit"}}]
        with patch.object(drift, "github", side_effect=data) as github:
            self.assertEqual(drift.tag_commit("org/repo", "v1.2.0rc10"), "commit")
        self.assertEqual(github.call_args_list[0].args[0], "repos/org/repo/git/ref/tags/v1.2.0rc10")

    def test_explicit_incomplete_pin_fails_with_an_older_eligible_release(self):
        data = [{"name": "pygraphics-x64.mpy", "state": "uploaded", "size": 10},
                {"name": "pygraphics-rv32imc.mpy", "state": "starter", "size": 0},
                {"name": "pygraphics-rv32imc.mpy.json", "state": "uploaded", "size": 10}]
        complete = [
            {"name": name, "state": "uploaded", "size": 10}
            for name in ("pygraphics-x64.mpy", "pygraphics-x64.mpy.json",
                         "pygraphics-rv32imc.mpy", "pygraphics-rv32imc.mpy.json")
        ]
        manifest = {"native_release": {"asset": "pygraphics-{arch}.mpy", "archs": ["x64", "rv32imc"]}}
        findings = []
        notices = set()
        releases = {"v1.2.0rc10": 2, "v1.2.0rc9": 1}
        with (patch.object(drift, "published_prereleases", return_value=releases),
              patch.object(drift, "tag_commit", return_value="commit"),
              patch.object(drift, "github", side_effect=[data, complete]),
              patch.object(drift, "contents", return_value=manifest)):
            drift.check_pin("pinned.pygraphics", "PyDevices/pygraphics", "v1.2.0rc10", findings, notices)
        self.assertEqual(len(findings), 1)
        self.assertIn("unpublished required assets (pygraphics-rv32imc.mpy, pygraphics-x64.mpy.json)", findings[0])
        self.assertFalse(notices)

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

    def test_older_pins_only_drift_after_the_native_upload_finishes(self):
        old, new = "v1.2.0rc9", "v1.2.0rc10"
        audio = "PyDevices/audiodsp"
        graphics = "PyDevices/pygraphics"
        library = {
            name: {"repository": repo, "ref": old} for name, repo in (
                ("audiocomponent", audio), ("audiovorbis", audio),
                ("pygraphics", graphics), ("audioinstruments", "PyDevices/audioinstruments"),
                ("audioeffects", "PyDevices/audioeffects"), ("applibs", "PyDevices/apps"),
            )
        }
        library["audiovorbis"].update(native="natmod/audiovorbis", native_siblings=True)
        builds = {
            name: drift.pins.Pin(name, f"https://github.com/{repo}", old, old)
            for name, repo in (
                ("audiodsp", audio), ("pygraphics", graphics),
                ("omnipython-lvgl", "PyDevices/omnipython-lvgl"), ("omnipython-lib", drift.LIBRARY),
            )
        }
        manifests = {
            audio: {"natmod/audiovorbis/package.json": "audiovorbis", "natmod/audiocore/package.json": "audiocore"},
            graphics: {"package.json": "pygraphics"},
        }
        paths = {f"repos/{drift.LIBRARY}/contents/lib-lock.json": {"pinned": library},
                 f"repos/{drift.LIBRARY}/contents/lib-lock.json?ref={old}": {"pinned": library}}
        for repo in {row["repository"] for row in library.values()} | {
            drift.build_repo(pin) for pin in builds.values()
        }:
            base = f"repos/{repo}"
            paths[f"{base}/releases?per_page=100"] = [release(old, 1), release("package-v2.0.0rc1", 3)]
            paths[f"{base}/git/ref/tags/{old}"] = {"object": {"type": "commit", "sha": old}}
        for repo, specs in manifests.items():
            base = f"repos/{repo}"
            paths[f"{base}/releases?per_page=100"].append(release(new, 2))
            paths[f"{base}/git/ref/tags/{new}"] = {"object": {"type": "commit", "sha": new}}
            for tag in (old, new):
                paths[f"{base}/git/trees/{tag}?recursive=1"] = {
                    "truncated": False, "tree": [{"path": path, "type": "blob"} for path in specs],
                }
                for path, module in specs.items():
                    paths[f"{base}/contents/{path}?ref={tag}"] = {
                        "native_release": {"asset": f"{module}-{{arch}}.mpy", "archs": ["x64"]},
                    }

        def asset(name, state="uploaded", size=10):
            return {"name": name, "state": state, "size": size}

        def upload(repo, release_id, *entries):
            paths[f"repos/{repo}/releases/{release_id}/assets?per_page=100"] = entries

        def run():
            self.clear_caches()
            stdout, stderr = StringIO(), StringIO()
            with (patch.object(drift, "github", side_effect=lambda path, **kwargs: paths[path]),
                  patch.object(drift.pins, "parse", return_value=builds),
                  patch.object(sys, "argv", ["check_lock_drift.py"]),
                  redirect_stdout(stdout), redirect_stderr(stderr)):
                status = drift.main()
            return status, stdout.getvalue() + stderr.getvalue()

        vorbis = [asset("audiovorbis-x64.mpy"), asset("audiovorbis-x64.mpy.json")]
        core = [asset("audiocore-x64.mpy"), asset("audiocore-x64.mpy.json")]
        gfx = [asset("pygraphics-x64.mpy"), asset("pygraphics-x64.mpy.json")]
        upload(drift.LIBRARY, 1, asset("omnipython-1.2.0rc9-py3-none-any.whl"))
        upload(audio, 1, *vorbis, *core)
        upload(graphics, 1, *gfx)
        upload(audio, 2, *vorbis, asset("audiocore-x64.mpy", state="starter"), core[1])
        upload(graphics, 2, gfx[0], asset("pygraphics-x64.mpy.json", size=0))

        status, output = run()
        self.assertEqual(status, 0, output)
        self.assertIn("audiocore-x64.mpy", output)
        self.assertIn("pygraphics-x64.mpy.json", output)
        self.assertNotIn("stale pin", output)

        upload(audio, 2, *vorbis, *core)
        upload(graphics, 2, *gfx)
        status, output = run()
        self.assertEqual(status, 1, output)
        for where in ("DEPENDENCIES.lock audiodsp", "DEPENDENCIES.lock pygraphics",
                      "pinned.audiocomponent", "pinned.audiovorbis", "pinned.pygraphics"):
            self.assertIn(f"{where}: stale pin", output)


if __name__ == "__main__":
    unittest.main()
