# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check managed release pins and the audiodsp pins shared by both locks."""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from functools import cache
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

from packaging.version import InvalidVersion, Version

import pins
from build_pyodide_allapps import PYODIDE, PYODIDE_CDN, PYPI, wheel_for, wheel_target


LIBRARY = "PyDevices/omnipython"
LIB_LOCK = "lib-lock.json"
# Patch bases, toolchains and fixed artifacts in Builds follow their compatibility pins.
BUILDS_ROWS = ("audiodsp", "omnipython-lvgl", "pygraphics", "omnipython-lib")
# The other library pins are module-specific releases tied to native compatibility.
LIBRARY_ROWS = ("audiocomponent", "audiovorbis", "audioinstruments", "audioeffects", "pygraphics", "applibs")
AUDIO_ROWS = ("audiocomponent", "audiovorbis")
NATIVE_MANIFESTS = {
    "pydevices/audiodsp": "natmod/audiovorbis/package.json",
    "pydevices/pygraphics": "package.json",
}
# These distributions carry the tracked releases that the All Apps page
# installs from PyPI. Board-only packages use their GitHub release assets.
PYPI_PROJECTS = {
    "pydevices/audiodsp": ("omnipython-audiodsp",),
    "pydevices/omnipython-lvgl": ("omnipython-lvgl",),
    "pydevices/pygraphics": ("omnipython-pygraphics",),
    "pydevices/omnipython": ("omnipython", "omnipython-desktop"),
    "pydevices/audioinstruments": ("omnipython-audioinstruments",),
    "pydevices/audioeffects": ("omnipython-audioeffects",),
    "pydevices/apps": ("omnipython-applibs", "omnipython-apps"),
}
CHANNELS = ("all", "final", "prerelease")
GITHUB_REPO = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


class AuditError(ValueError):
    pass


class InvalidTag(AuditError):
    pass


def github(path, *, paginate=False, raw=False):
    command = ["gh", "api", "--method", "GET", path]
    if paginate:
        command += ["--paginate", "--slurp"]
    if raw:
        command += ["-H", "Accept: application/vnd.github.raw+json"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=90)
    if result.returncode:
        if "/git/ref/tags/" in path and "(HTTP 404)" in result.stderr:
            raise InvalidTag(f"Missing GitHub tag at {path}")
        raise AuditError(f"GitHub {path}: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    return [item for page in data for item in page] if paginate else data


def version(tag):
    # The managed products publish v-prefixed versions. Package-specific
    # tags in the same repository belong to other release streams.
    if tag.startswith("v"):
        try:
            return Version(tag)
        except InvalidVersion:
            pass
    return None


def _report_skipped_tags(repo, tags, context):
    if not tags:
        return
    message = (f"Skipping {len(tags)} {repo} tag(s) in {context} without a standard v-prefixed "
               f"version: {', '.join(tags)}")
    print(f"Notice: {message}")
    if os.environ.get("GITHUB_ACTIONS"):
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice::{escaped}")


@cache
def published_releases(repo):
    releases = github(f"repos/{repo}/releases?per_page=100", paginate=True)
    eligible = []
    skipped = []
    for release in releases:
        tag = release["tag_name"]
        parsed = version(tag)
        if parsed is None:
            skipped.append(tag)
            continue
        if release["draft"] or not release["published_at"]:
            continue
        if release["prerelease"] == parsed.is_prerelease:
            eligible.append((parsed, release["published_at"], tag, release["id"]))
    _report_skipped_tags(repo, skipped, "release selection")
    return {tag: release_id for _, _, tag, release_id in sorted(eligible, reverse=True)}


@cache
def newest_release(repo, pyodide, channel="all", *, newer_than=None):
    incomplete = {}
    for tag, release_id in published_releases(repo).items():
        parsed = version(tag)
        if newer_than is not None and parsed <= newer_than:
            break
        if channel != "all" and parsed.is_prerelease != (channel == "prerelease"):
            continue
        missing = missing_assets(repo, tag, release_id, pyodide)
        if not missing:
            tag_commit(repo, tag)
            return tag, incomplete
        incomplete[tag] = missing
    return None, incomplete


@cache
def tag_commit(repo, tag):
    if not tag:
        raise InvalidTag(f"Missing release tag for {repo}")
    obj = github(f"repos/{repo}/git/ref/tags/{quote(tag, safe='')}")["object"]
    while obj["type"] == "tag":
        obj = github(f"repos/{repo}/git/tags/{obj['sha']}")["object"]
    if obj["type"] != "commit":
        raise InvalidTag(f"{repo}@{tag} resolves to a {obj['type']}, expected a commit")
    return obj["sha"]


@cache
def assets(repo, release_id):
    path = f"repos/{repo}/releases/{release_id}/assets?per_page=100"
    return {asset["name"] for asset in github(path, paginate=True)
            if asset["state"] == "uploaded" and asset["size"] > 0}


def contents(repo, path, commit=None):
    ref = f"?ref={commit}" if commit else ""
    return github(f"repos/{repo}/contents/{quote(path)}{ref}", raw=True)


def native_assets(repo, commit, primary):
    paths = [primary]
    if repo.casefold() == "pydevices/audiodsp":
        # The release workflow builds every native module under natmod/.
        parent = primary.rsplit("/", 2)[0]
        tree = github(f"repos/{repo}/git/trees/{commit}?recursive=1")
        if tree["truncated"]:
            raise AuditError(f"{repo}@{commit}: incomplete tree while finding native manifests")
        sibling = re.compile(rf"{re.escape(parent)}/[^/]+/package\.json")
        paths += [entry["path"] for entry in tree["tree"]
                  if sibling.fullmatch(entry["path"]) and entry["path"] != primary]
    required = set()
    for path in paths:
        spec = contents(repo, path, commit).get("native_release")
        if not spec:
            if path == primary and primary != "package.json":
                raise AuditError(f"{repo}@{commit} {path} has no native_release")
            continue
        for arch in spec["archs"]:
            asset = spec["asset"].replace("{arch}", arch)
            required.update((asset, f"{asset}.json"))
    return required


def public_metadata(url, *, allow_missing=False):
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            metadata = json.load(response)
    except HTTPError as error:
        if allow_missing and error.code == 404:
            return None
        raise AuditError(f"{url}: HTTP {error.code} {error.reason}") from error
    except (OSError, ValueError) as error:
        raise AuditError(f"{url}: {error}") from error
    if not isinstance(metadata, dict):
        raise AuditError(f"{url}: expected a JSON object")
    return metadata


@cache
def page_wheel_target(pyodide):
    url = PYODIDE_CDN % pyodide + "pyodide-lock.json"
    metadata = public_metadata(url)
    try:
        _, cp, abi = wheel_target(metadata["info"])
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise AuditError(f"{url}: could not read the wheel target ({error})") from error
    return cp, abi


def missing_pypi_assets(repo, tag, pyodide):
    missing = []
    release_version = str(version(tag))
    for project in PYPI_PROJECTS.get(repo.casefold(), ()):
        url = PYPI % (project, release_version)
        metadata = public_metadata(url, allow_missing=True)
        package = f"PyPI {project}=={release_version}"
        if metadata is None:
            missing.append(package)
            continue
        cp, abi = page_wheel_target(pyodide)
        try:
            wheel = wheel_for(metadata["urls"], cp, abi)
        except (AttributeError, KeyError, TypeError) as error:
            raise AuditError(f"{url}: could not read the release files ({error})") from error
        if wheel is None:
            missing.append(f"{package} wheel for {cp}-{cp}-{abi} or py3-none-any")
    return tuple(missing)


@cache
def missing_assets(repo, tag, release_id, pyodide):
    primary = NATIVE_MANIFESTS.get(repo.casefold())
    wheel = repo.casefold() == LIBRARY.casefold()
    if primary is not None or wheel:
        uploaded = assets(repo, release_id)
        required = native_assets(repo, tag_commit(repo, tag), primary) if primary else set()
        missing = sorted(required - uploaded)
        if wheel and not any(name.startswith("omnipython-") and name.endswith(".whl") for name in uploaded):
            missing.append("an omnipython wheel")
        if missing:
            return tuple(missing)
    return missing_pypi_assets(repo, tag, pyodide)


def build_repo(pin):
    repo = pin.url.removeprefix("https://github.com/").removesuffix(".git")
    if not pin.url.startswith("https://github.com/") or not GITHUB_REPO.fullmatch(repo):
        raise AuditError(f"{pins.LOCK} {pin.name}: expected a GitHub repository URL")
    return repo


def check_pin(where, repo, pinned, findings, behind, notices, *, pyodide, channel, commit=None):
    actual = tag_commit(repo, pinned)
    if commit is not None and commit != actual:
        findings.append(f"{where}: {repo}@{pinned} resolves to {actual}, lock pins {commit}. "
                        "Use the commit that the release tag names.")

    old = version(pinned)
    if old is None:
        _report_skipped_tags(repo, [pinned], "version comparison")
        return
    pinned_release = published_releases(repo).get(pinned)
    if pinned_release is None:
        findings.append(f"{where}: pinned {repo}@{pinned} has no published release with matching version metadata.")
        return
    missing = missing_assets(repo, pinned, pinned_release, pyodide)
    if missing:
        findings.append(f"{where}: pinned {repo}@{pinned} has unpublished required assets "
                        f"({', '.join(missing)}). Wait for the release uploads or use an eligible release.")
        return

    latest, incomplete = newest_release(repo, pyodide, channel, newer_than=old)
    for tag, missing in incomplete.items():
        notices.add(f"{repo}@{tag} is waiting for required uploads ({', '.join(missing)}).")
    if latest is not None:
        behind.append(f"{where}: newer eligible release {repo}@{latest} (pinned to {pinned}).")


def check_audio(build, library, where, findings):
    repo = build_repo(build)
    for name in AUDIO_ROWS:
        row = library[name]
        source, tag = row["repository"], row["ref"]
        actual = tag_commit(source, tag)
        if (source.casefold(), tag, actual) != (repo.casefold(), build.tag, build.ref):
            findings.append(f"{where} pinned.{name}: audiodsp mismatch. "
                            f"{source}@{tag} resolves to {actual}, while {pins.LOCK} "
                            f"audiodsp pins {repo}@{build.tag} at {build.ref}. Align the tag and commit.")


def audit(builds, library, library_where, *, agreement_only=False, library_leads=False, channel="all", canary=False):
    """Return (findings, behind, notices): what fails, what trails the newest release, what waits.

    `library_leads` is for OmniPython's default-branch lock: it carries the newest audiodsp for the next
    release, so only the lock at the pinned omnipython-lib release has to agree with the Builds lock.
    A canary freezes the packages from the pinned audiodsp checkout, so its
    Builds lock has to agree with the derived library lock.
    """
    findings = []
    behind = []
    notices = set()
    pyodide = builds[PYODIDE].ref
    if not agreement_only:
        for name in BUILDS_ROWS:
            pin = builds[name]
            check_pin(f"{pins.LOCK} {name}", build_repo(pin), pin.tag, findings, behind, notices,
                      pyodide=pyodide, channel=channel, commit=pin.ref)
        for name in LIBRARY_ROWS:
            row = library[name]
            check_pin(f"{library_where} pinned.{name}", row["repository"], row["ref"], findings, behind, notices,
                      pyodide=pyodide, channel=channel)
    if not library_leads:
        check_audio(builds["audiodsp"], library, library_where, findings)

    if not canary:
        lib_pin = builds["omnipython-lib"]
        released = contents(LIBRARY, LIB_LOCK, tag_commit(LIBRARY, lib_pin.tag))["pinned"]
        check_audio(builds["audiodsp"], released, f"{LIBRARY}@{lib_pin.tag} {LIB_LOCK}", findings)
    return findings, behind, notices


def write_summary(behind):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as summary:
            summary.write("### Newer eligible releases\n\n" + "".join(f"- {line}\n" for line in behind))
    if os.environ.get("GITHUB_ACTIONS"):
        for line in behind:
            print(f"::warning::{line}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--builds-lock", type=Path, default=pins.REPO / pins.LOCK)
    parser.add_argument("--library-lock", type=Path, help="Use a local copy of the default-branch library lock")
    parser.add_argument("--library-ref", help="Read the library lock at this OmniPython branch, tag or commit")
    parser.add_argument("--channel", choices=CHANNELS, default="all", help="Release channel for newer versions")
    parser.add_argument("--agreement-only", action="store_true",
                        help="Only check that the two locks agree on audiodsp, not whether pins trail new releases")
    parser.add_argument("--canary", action="store_true", help="check the firmware canary's derived library lock")
    args = parser.parse_args()
    if args.canary and not args.library_lock:
        parser.error("--canary requires --library-lock")
    try:
        builds = pins.parse(args.builds_lock.read_text(encoding="utf-8"), args.builds_lock)
        library = (json.loads(args.library_lock.read_text(encoding="utf-8")) if args.library_lock
                   else contents(LIBRARY, LIB_LOCK, args.library_ref))
        library_where = (str(args.library_lock) if args.library_lock
                         else f"{LIBRARY}@{args.library_ref} {LIB_LOCK}" if args.library_ref
                         else f"{LIBRARY} default branch {LIB_LOCK}")
        findings, behind, notices = audit(builds, library["pinned"], library_where,
                                          agreement_only=args.agreement_only,
                                          library_leads=not (args.library_lock or args.library_ref),
                                          channel=args.channel, canary=args.canary)
    except InvalidTag as error:
        print(f"Lock inconsistency: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"Lock audit could not complete: {error}", file=sys.stderr)
        return 1
    for notice in sorted(notices):
        print(notice)
    if behind:
        for line in behind:
            print(f"Advisory: {line}")
        write_summary(behind)
    for finding in findings:
        print(finding, file=sys.stderr)
    if findings:
        return 1
    source = "the canary's resolved library lock" if args.canary else "the pinned OmniPython release"
    agreement = f"Both audiodsp rows agree with Builds at {source}."
    if args.agreement_only:
        print(agreement)
        return 0
    print(f"Checked {len(BUILDS_ROWS)} Builds pins and {len(LIBRARY_ROWS)} OmniPython pins. {agreement}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
