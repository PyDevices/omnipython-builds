# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check managed pre-release pins and the audiodsp pins shared by both locks."""

import argparse
import json
import re
import subprocess
import sys
from functools import cache
from pathlib import Path
from urllib.parse import quote

from packaging.version import InvalidVersion, Version

import pins


LIBRARY = "PyDevices/omnipython"
LIB_LOCK = "lib-lock.json"
# Patch bases, toolchains and fixed artifacts in Builds follow their compatibility pins.
BUILDS_ROWS = ("audiodsp", "omnipython-lvgl", "pygraphics", "omnipython-lib")
# The other library pins are module-specific releases tied to native compatibility.
LIBRARY_ROWS = ("audiocomponent", "audiovorbis", "audioinstruments", "audioeffects", "pygraphics", "applibs")
AUDIO_ROWS = ("audiocomponent", "audiovorbis")
GITHUB_REPO = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


class AuditError(ValueError):
    pass


def github(path, *, paginate=False, raw=False):
    command = ["gh", "api", "--method", "GET", path]
    if paginate:
        command += ["--paginate", "--slurp"]
    if raw:
        command += ["-H", "Accept: application/vnd.github.raw+json"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=90)
    if result.returncode:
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


@cache
def newest_release(repo):
    releases = github(f"repos/{repo}/releases?per_page=100", paginate=True)
    eligible = []
    for release in releases:
        tag = release["tag_name"]
        parsed = version(tag)
        if release["prerelease"] and not release["draft"] and release["published_at"] and parsed and parsed.is_prerelease:
            eligible.append((parsed, release["published_at"], tag, release["id"]))
    if not eligible:
        raise AuditError(f"{repo} has no published pre-release with a version tag")
    return max(eligible)[2:]


@cache
def tag_commit(repo, tag):
    obj = github(f"repos/{repo}/git/ref/tags/{quote(tag, safe='')}")["object"]
    while obj["type"] == "tag":
        obj = github(f"repos/{repo}/git/tags/{obj['sha']}")["object"]
    if obj["type"] != "commit":
        raise AuditError(f"{repo}@{tag} resolves to a {obj['type']}, expected a commit")
    return obj["sha"]


@cache
def assets(repo, release_id):
    path = f"repos/{repo}/releases/{release_id}/assets?per_page=100"
    return {asset["name"] for asset in github(path, paginate=True)
            if asset["state"] == "uploaded" and asset["size"] > 0}


def contents(repo, path, commit=None):
    ref = f"?ref={commit}" if commit else ""
    return github(f"repos/{repo}/contents/{quote(path)}{ref}", raw=True)


def native_assets(repo, commit, row):
    native = row.get("native")
    primary = f"{native}/package.json" if native else "package.json"
    paths = [primary]
    if row.get("native_siblings"):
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
            if native and path == primary:
                raise AuditError(f"{repo}@{commit} {path} has no native_release")
            continue
        for arch in spec["archs"]:
            asset = spec["asset"].replace("{arch}", arch)
            required.update((asset, f"{asset}.json"))
    return required


def build_repo(pin):
    repo = pin.url.removeprefix("https://github.com/").removesuffix(".git")
    if not pin.url.startswith("https://github.com/") or not GITHUB_REPO.fullmatch(repo):
        raise AuditError(f"{pins.LOCK} {pin.name}: expected a GitHub repository URL")
    return repo


def check_pin(where, repo, pinned, findings, *, commit=None, native=None, wheel=False):
    latest, release_id = newest_release(repo)
    if pinned != latest:
        old = version(pinned)
        if old is None or old < version(latest):
            status = "stale pin"
        else:
            status = "pin differs from the latest published pre-release"
        findings.append(f"{where}: {status}. Pinned {repo}@{pinned}, latest published is {latest}. "
                        "Review the pin in the next coordinated update.")
    if commit is not None:
        actual = tag_commit(repo, pinned)
        if commit != actual:
            findings.append(f"{where}: {repo}@{pinned} resolves to {actual}, lock pins {commit}. "
                            "Use the commit that the release tag names.")
    if native is not None or wheel:
        uploaded = assets(repo, release_id)
        required = native_assets(repo, tag_commit(repo, latest), native) if native is not None else set()
        missing = sorted(required - uploaded)
        if wheel and not any(name.startswith("omnipython-") and name.endswith(".whl") for name in uploaded):
            missing.append("an omnipython wheel")
        if missing:
            findings.append(f"{where}: {repo}@{latest} has unpublished required assets "
                            f"({', '.join(missing)}). Wait for the release uploads before moving this pin.")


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


def audit(builds, library, library_where):
    findings = []
    for name in BUILDS_ROWS:
        pin = builds[name]
        check_pin(f"{pins.LOCK} {name}", build_repo(pin), pin.tag, findings, commit=pin.ref,
                  wheel=name == "omnipython-lib")

    for name in LIBRARY_ROWS:
        row = library[name]
        native = row if name in ("audiovorbis", "pygraphics") else None
        check_pin(f"{library_where} pinned.{name}", row["repository"], row["ref"], findings, native=native)
    check_audio(builds["audiodsp"], library, library_where, findings)

    lib_pin = builds["omnipython-lib"]
    released = contents(LIBRARY, LIB_LOCK, tag_commit(LIBRARY, lib_pin.tag))["pinned"]
    check_audio(builds["audiodsp"], released, f"{LIBRARY}@{lib_pin.tag} {LIB_LOCK}", findings)
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--builds-lock", type=Path, default=pins.REPO / pins.LOCK)
    parser.add_argument("--library-lock", type=Path, help="Use a local copy of the default-branch library lock")
    args = parser.parse_args()
    try:
        builds = pins.parse(args.builds_lock.read_text(encoding="utf-8"), args.builds_lock)
        library = (json.loads(args.library_lock.read_text(encoding="utf-8")) if args.library_lock
                   else contents(LIBRARY, LIB_LOCK))
        library_where = str(args.library_lock) if args.library_lock else f"{LIBRARY} default branch {LIB_LOCK}"
        findings = audit(builds, library["pinned"], library_where)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"Lock audit could not complete: {error}", file=sys.stderr)
        return 1
    for finding in findings:
        print(finding, file=sys.stderr)
    if findings:
        return 1
    print(f"Checked {len(BUILDS_ROWS)} Builds pins and {len(LIBRARY_ROWS)} OmniPython pins. "
          f"Both audiodsp rows agree with Builds in {library_where} and at the pinned OmniPython release.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
