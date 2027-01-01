# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test release selection, required assets and audiodsp agreement."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_lock_drift as drift


def release(tag, release_id, *, draft=False, prerelease=True, published="2026-12-21"):
    return dict(tag_name=tag, id=release_id, draft=draft, prerelease=prerelease, published_at=published)


class LockDriftTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.clear_caches)

    def clear_caches(self):
        for function in (drift.published_releases, drift.newest_release, drift.tag_commit,
                         drift.assets, drift.missing_assets, drift.page_wheel_target):
            function.cache_clear()

    def test_selects_highest_published_release_by_version(self):
        data = [
            release("v1.2.0rc9", 1, published="2026-12-22"),
            release("v1.2.0rc10", 2),
            release("v1.2.0rc11", 3, draft=True),
            release("v1.2.0rc12", 4, published=None),
            release("v1.2.0", 5, prerelease=False),
            release("v1.2.0rc13", 6, prerelease=False),
            release("package-v2.0.0rc1", 7),
            release("v1.2.0.dev20", 8),
            release("v2.0.0", 9),
            release("v2.0.0rc100", 10, draft=True),
            release("v3.0.0", 11, prerelease=False, published=None),
        ]
        with (patch.object(drift, "github", return_value=data) as github,
              patch.object(drift, "tag_commit", return_value="commit")):
            self.assertEqual(drift.newest_release("org/repo", "314.0.8"), ("v1.2.0", {}))
            self.assertEqual(drift.newest_release("org/repo", "314.0.8", "final"), ("v1.2.0", {}))
            self.assertEqual(drift.newest_release("org/repo", "314.0.8", "prerelease"), ("v1.2.0rc10", {}))
        github.assert_called_once_with("repos/org/repo/releases?per_page=100", paginate=True)

    def test_newer_dev_outranks_an_older_final_only_when_the_channel_allows_it(self):
        data = [release("v1.2.0", 1, prerelease=False), release("v1.3.0.dev1", 2)]
        with (patch.object(drift, "github", return_value=data),
              patch.object(drift, "tag_commit", return_value="commit")):
            self.assertEqual(drift.newest_release("org/repo", "314.0.8"), ("v1.3.0.dev1", {}))
            self.assertEqual(drift.newest_release("org/repo", "314.0.8", "final"), ("v1.2.0", {}))

    def test_nonstandard_tag_stays_exact(self):
        findings, behind, notices = [], [], set()
        stdout = StringIO()
        with (redirect_stdout(stdout),
              patch.object(drift, "tag_commit", return_value="exact") as resolve,
              patch.object(drift, "published_releases") as releases):
            drift.check_pin("pinned.module", "org/repo", "module-v2.0", findings, behind, notices,
                            pyodide="314.0.8", channel="final", commit="exact")
        resolve.assert_called_once_with("org/repo", "module-v2.0")
        releases.assert_not_called()
        self.assertEqual((findings, behind, notices), ([], [], set()))
        self.assertIn("Notice: Skipping 1 org/repo tag(s) in version comparison without a standard v-prefixed version: module-v2.0", stdout.getvalue())

    def test_peels_an_annotated_tag(self):
        data = [{"object": {"type": "tag", "sha": "annotation"}},
                {"object": {"type": "commit", "sha": "commit"}}]
        with patch.object(drift, "github", side_effect=data) as github:
            self.assertEqual(drift.tag_commit("org/repo", "v1.2.0rc10"), "commit")
        self.assertEqual(github.call_args_list[0].args[0], "repos/org/repo/git/ref/tags/v1.2.0rc10")

    def test_missing_tag_is_distinct_from_an_unavailable_audit(self):
        for status, expected in ((404, drift.InvalidTag), (503, drift.AuditError)):
            result = CompletedProcess([], 1, "", f"gh: request failed (HTTP {status})")
            with self.subTest(status=status), patch.object(drift.subprocess, "run", return_value=result):
                with self.assertRaises(expected) as raised:
                    drift.tag_commit("org/repo", "v1.2.0")
                self.assertIs(type(raised.exception), expected)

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
        behind, notices = [], set()
        releases = {"v1.2.0rc10": 2, "v1.2.0rc9": 1}
        with (patch.object(drift, "published_releases", return_value=releases),
              patch.object(drift, "tag_commit", return_value="commit"),
              patch.object(drift, "github", side_effect=[data, complete]),
              patch.object(drift, "contents", return_value=manifest),
              patch.object(drift, "missing_pypi_assets", return_value=())):
            drift.check_pin("pinned.pygraphics", "PyDevices/pygraphics", "v1.2.0rc10", findings, behind, notices,
                            pyodide="314.0.8", channel="prerelease")
            self.assertEqual(drift.newest_release("PyDevices/pygraphics", "314.0.8", "prerelease")[0], "v1.2.0rc9")
        self.assertEqual(len(findings), 1)
        self.assertIn("unpublished required assets (pygraphics-rv32imc.mpy, pygraphics-x64.mpy.json)", findings[0])
        self.assertFalse(behind or notices)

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

    def test_the_default_branch_lock_may_lead_on_audiodsp_but_the_release_lock_may_not(self):
        build = drift.pins.Pin("audiodsp", "https://github.com/PyDevices/audiodsp.git", "old", "v1.0.0rc1")
        builds = {"audiodsp": build, drift.PYODIDE: drift.pins.Pin(drift.PYODIDE, "u", "314.0.8", "t"), "omnipython-lib": drift.pins.Pin("omnipython-lib", "https://github.com/PyDevices/omnipython.git", "x", "v9")}
        rows = {name: {"repository": "PyDevices/audiodsp", "ref": "v1.0.0rc1"} for name in drift.AUDIO_ROWS}
        ahead = {name: {"repository": "PyDevices/audiodsp", "ref": "v1.0.0rc2"} for name in drift.AUDIO_ROWS}
        commits = {"v1.0.0rc1": "old", "v1.0.0rc2": "new"}
        with patch.object(drift, "tag_commit", lambda repo, tag: commits.get(tag, "x")), \
                patch.object(drift, "contents", lambda *a, **k: {"pinned": rows}):
            leads, *_ = drift.audit(builds, ahead, "main", agreement_only=True, library_leads=True)
            strict, *_ = drift.audit(builds, ahead, "main", agreement_only=True)
        self.assertEqual(leads, [])
        self.assertEqual(len(strict), 2)

    def test_canary_audits_the_resolved_audio_pins(self):
        repository = "PyDevices/audiodsp"
        builds = {
            "audiodsp": drift.pins.Pin("audiodsp", f"https://github.com/{repository}", "new", "v1.1.0"),
            drift.PYODIDE: drift.pins.Pin(drift.PYODIDE, "url", "314.0.8"),
            "omnipython-lib": drift.pins.Pin("omnipython-lib", "url", "lib", "v2.0.0"),
        }
        released = {name: {"repository": repository, "ref": "v1.0.0"} for name in drift.AUDIO_ROWS}
        resolved = {name: {"repository": repository, "ref": "v1.1.0"} for name in drift.AUDIO_ROWS}

        def commit(repo, tag):
            return {"v1.0.0": "old", "v1.1.0": "new", "v2.0.0": "lib"}[tag]

        with (patch.object(drift, "tag_commit", side_effect=commit),
              patch.object(drift, "contents", return_value={"pinned": released}) as contents):
            canary, *_ = drift.audit(builds, resolved, "resolved", agreement_only=True, canary=True)
            mismatch, *_ = drift.audit(builds, released, "resolved", agreement_only=True, canary=True)
            contents.assert_not_called()
            strict, *_ = drift.audit(builds, resolved, "resolved", agreement_only=True)
        self.assertEqual(canary, [])
        self.assertEqual(len(mismatch), 2)
        self.assertEqual(len(strict), 2)

    def test_older_pins_only_drift_after_native_and_pypi_uploads_finish(self):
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
        builds["pyodide"] = drift.pins.Pin(
            "pyodide", "https://github.com/pyodide/pyodide/releases/download/314.0.8/pyodide-core-314.0.8.tar.bz2",
            "314.0.8",
        )
        manifests = {
            audio: {"natmod/audiovorbis/package.json": "audiovorbis", "natmod/audiocore/package.json": "audiocore"},
            graphics: {"package.json": "pygraphics"},
        }
        paths = {f"repos/{drift.LIBRARY}/contents/lib-lock.json": {"pinned": library},
                 f"repos/{drift.LIBRARY}/contents/lib-lock.json?ref={old}": {"pinned": library}}
        for repo in {row["repository"] for row in library.values()} | {
            drift.build_repo(builds[name]) for name in drift.BUILDS_ROWS
        }:
            base = f"repos/{repo}"
            paths[f"{base}/releases?per_page=100"] = [release(old, 1), release("package-v2.0.0rc1", 3)]
            paths[f"{base}/git/ref/tags/{old}"] = {"object": {"type": "commit", "sha": old}}
        paths[f"repos/{graphics}/releases?per_page=100"].append(release("vnightly", 4))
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

        pypi = {}

        def publish(project, tag, wheel="py3-none-any"):
            pypi[project, tag[1:]] = {"urls": [{"filename": f"{project}-{tag[1:]}-{wheel}.whl"}]}

        for project in ("omnipython", "omnipython-desktop", "omnipython-lvgl", "omnipython-audiodsp",
                        "omnipython-pygraphics", "omnipython-audioinstruments", "omnipython-audioeffects",
                        "omnipython-applibs", "omnipython-apps"):
            publish(project, old)

        def urlopen(url, *, timeout):
            if url == "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide-lock.json":
                data = {"info": {"abi_version": "2026_0", "arch": "wasm32", "python": "3.14.2"}}
            else:
                base, project, version, suffix = url.rsplit("/", 3)
                self.assertEqual((base, suffix), ("https://pypi.org/pypi", "json"))
                data = pypi.get((project, version))
                if data is None:
                    raise HTTPError(url, 404, "Not Found", None, None)
                if isinstance(data, int):
                    raise HTTPError(url, data, "Service Unavailable", None, None)
            return BytesIO(json.dumps(data).encode())

        def run(*flags):
            self.clear_caches()
            stdout, stderr = StringIO(), StringIO()
            with (patch.object(drift, "github", side_effect=lambda path, **kwargs: paths[path]),
                  patch.object(drift.pins, "parse", return_value=builds),
                  patch("urllib.request.urlopen", side_effect=urlopen),
                  patch.object(sys, "argv", ["check_lock_drift.py", *flags]),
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
        self.assertNotIn("newer eligible release", output)

        upload(audio, 2, *vorbis, *core)
        upload(graphics, 2, *gfx)
        status, output = run()
        self.assertEqual(status, 0, output)
        self.assertIn("PyPI omnipython-pygraphics==1.2.0rc10", output)
        self.assertNotIn("newer eligible release", output)

        old_graphics = builds["pygraphics"]
        builds["pygraphics"] = drift.pins.Pin("pygraphics", old_graphics.url, new, new)
        status, output = run()
        self.assertEqual(status, 1, output)
        self.assertIn("pinned PyDevices/pygraphics@v1.2.0rc10 has unpublished required assets", output)
        builds["pygraphics"] = old_graphics

        publish("omnipython-pygraphics", new, "cp313-cp313-pyemscripten_2025_0_wasm32")
        status, output = run()
        self.assertEqual(status, 0, output)
        self.assertIn("cp314-cp314-pyemscripten_2026_0_wasm32", output)

        publish("omnipython-pygraphics", new, "cp314-cp314-pyemscripten_2026_0_wasm32")
        publish("omnipython-audiodsp", new, "cp314-cp314-pyemscripten_2026_0_wasm32")
        status, output = run()
        self.assertEqual(status, 0, output)
        for where in ("DEPENDENCIES.lock audiodsp", "DEPENDENCIES.lock pygraphics",
                      "pinned.audiocomponent", "pinned.audiovorbis", "pinned.pygraphics"):
            self.assertIn(f"{where}: newer eligible release", output)

        # The channel filters advisories without disqualifying an exact pin.
        status, output = run("--channel", "final")
        self.assertEqual(status, 0, output)
        self.assertNotIn("newer eligible release", output)

        # Equal normalized versions must never substitute for the exact tag.
        alias = old.replace("rc9", ".0rc9")
        ref_path = f"repos/{graphics}/git/ref/tags/{alias}"
        paths[ref_path] = {"object": {"type": "commit", "sha": old}}
        builds["pygraphics"] = drift.pins.Pin("pygraphics", old_graphics.url, old, alias)
        status, output = run()
        self.assertEqual(status, 1, output)
        self.assertIn(f"@{alias} has no published release", output)
        builds["pygraphics"] = old_graphics

        # CI lists newer releases in the summary and annotates the job.
        summary = Path(self.enterContext(tempfile.TemporaryDirectory())) / "summary.md"
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
            status, output = run()
        self.assertEqual(status, 0, output)
        self.assertIn("Advisory: DEPENDENCIES.lock audiodsp: newer eligible release", output)
        self.assertIn("pinned.pygraphics: newer eligible release", summary.read_text())
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            status, output = run()
        self.assertIn("::warning::DEPENDENCIES.lock audiodsp: newer eligible release", output)
        line = f"Skipping 2 {graphics} tag(s) in release selection"
        self.assertEqual(output.count(f"Notice: {line}"), 1)
        self.assertEqual(output.count(f"::notice::{line}"), 1)
        self.assertIn("package-v2.0.0rc1", output)
        self.assertIn("vnightly", output)
        # A build of an OmniPython ref reads that ref's lock.
        status, output = run("--library-ref", old)
        self.assertEqual(status, 0, output)
        self.assertIn(f"{drift.LIBRARY}@{old} lib-lock.json pinned.pygraphics: newer eligible release", output)
        # A pull request only asks that the locks agree.
        status, output = run("--agreement-only")
        self.assertEqual(status, 0, output)
        self.assertNotIn("newer eligible release", output)
        # Disagreement fails either way.
        audio_row = library["audiovorbis"]["ref"]
        library["audiovorbis"]["ref"] = new
        for flags in ((), ("--agreement-only",)):
            status, output = run(*flags)
            self.assertEqual(status, 1, output)
            self.assertIn("pinned.audiovorbis: audiodsp mismatch", output)
        library["audiovorbis"]["ref"] = audio_row

        builds["pygraphics"] = drift.pins.Pin("pygraphics", old_graphics.url, "wrong", old)
        status, output = run()
        self.assertEqual(status, 1, output)
        self.assertIn(f"@{old} resolves to {old}, lock pins wrong", output)
        builds["pygraphics"] = old_graphics

        releases = paths[f"repos/{graphics}/releases?per_page=100"]
        for field, value in (("draft", True), ("published_at", None), ("prerelease", False)):
            with self.subTest(field=field), patch.dict(releases[0], {field: value}):
                status, output = run()
                self.assertEqual(status, 1, output)
                self.assertIn(f"@{old} has no published release with matching version metadata", output)

        pypi["omnipython-pygraphics", new[1:]] = 503
        status, output = run()
        self.assertEqual(status, 1, output)
        self.assertIn("Lock audit could not complete", output)
        self.assertIn("HTTP 503", output)
        self.assertIn("/omnipython-pygraphics/1.2.0rc10/json", output)


if __name__ == "__main__":
    unittest.main()
