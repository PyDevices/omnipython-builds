#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build the all-apps page for Pyodide: Home and every app, on CPython in the browser.

    python3 scripts/build_pyodide_allapps.py --apps-version v0.1.4.dev8 --omnipython-version v0.8.2.dev10 --out site/pyodide

The MicroPython page (scripts/build_wasm_allapps.py) freezes every app into
one MicroPython runtime. This one runs the same apps on Pyodide, which is
CPython compiled to WebAssembly, the way desktop CPython runs them: installed
from PyPI. The page installs them itself when it opens, with micropip, so the
folder this writes holds no Python of the apps' own:

- ``index.html``, the page, which shows each package as it installs and then
  boots Home as the MicroPython page does;
- ``pyodide/``, the Pyodide runtime at the version DEPENDENCIES.lock pins,
  with the packages of Pyodide's own distribution the page needs (micropip,
  and numpy, Pillow and requests for the apps);
- ``pyodide.json``, what the page installs from PyPI, each at one exact
  version: omnipython-apps and omnipython-applibs at the apps release,
  omnipython and omnipython-desktop at the omnipython release, LVGL and
  audiodsp at the tags DEPENDENCIES.lock pins, and the packages that
  omnipython release's ``lib-lock.json`` pins. It also records what went in.

Every package is checked on PyPI here first: that the version exists, has a
wheel this Pyodide can install, and needs nothing the page neither installs
nor leaves out on purpose (`LEFT_OUT`). ``--files`` adds a file beside the
page. ``--wheel`` serves a wheel you
built in place of its PyPI release, to try a package before it's published.
docs/guides/build-the-all-apps-page.md has the rest.
"""

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "variants" / "webassembly" / "pyodide"
PAGE_FILES = ("index.html",)
# The Pyodide release's core: the runtime, the standard library and the lock
# that names every package of its distribution, with each one's SHA-256.
PYODIDE = "pyodide"
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
# Where the release serves its distribution's packages.
PYODIDE_CDN = "https://cdn.jsdelivr.net/pyodide/v%s/full/"
# Packages of that distribution the page loads from its own folder: micropip,
# which installs the rest, numpy for audioinstruments, Pillow, whose FreeType
# draws ttfio's glyphs here, and requests, which reaches the web through the
# browser's fetch on Pyodide.
DISTRIBUTION = ("micropip", "numpy", "pillow", "requests")
# Where omnipython's files are read at a release tag.
OMNIPYTHON_RAW = "https://raw.githubusercontent.com/PyDevices/omnipython/%s/%s"
PYPI = "https://pypi.org/pypi/%s/%s/json"
# Compiled packages: (DEPENDENCIES.lock name, PyPI project), at the version of
# the tag the lock pins.
LOCKED = (("omnipython-lvgl", "omnipython-lvgl"), ("audiodsp", "omnipython-audiodsp"))
# Packages of omnipython's packages/ folder the apps import that
# omnipython-desktop doesn't carry: each is published as omnipython-<name>
# at its own VERSION.
OMNIPYTHON_PACKAGES = ("palettes",)
# What a package asks for that the page doesn't install, and why. The apps
# that use them say what's missing, as on a computer without them.
LEFT_OUT = {
    "scipy": "only Wake word's CPython filter uses it, and it is one of Pyodide's largest packages",
}


def say(text):
    print("build_pyodide_allapps:", text, flush=True)


def die(text):
    sys.exit("build_pyodide_allapps: " + text)


def normal(name):
    """A project name as PyPI compares them."""
    return re.sub(r"[-_.]+", "-", name).lower()


def version_of(ref, what):
    """The version a release tag such as v0.1.4.dev8 names."""
    version = ref[1:] if ref.startswith("v") else ref
    if not re.fullmatch(r"\d+(\.\d+)*((a|b|rc)\d+)?(\.post\d+)?(\.dev\d+)?", version):
        die("%s is not a release of %s: the page installs it from PyPI, so name a release tag" % (ref, what))
    return version


def download(url, cache):
    """*url*'s bytes, kept in *cache*."""
    if not cache.is_file():
        say("fetching %s" % url)
        cache.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=300) as r:
            cache.write_bytes(r.read())
    return cache.read_bytes()


def checked(url, sha256, cache):
    """*url*'s bytes, kept in *cache*, if their SHA-256 is *sha256*."""
    data = download(url, cache)
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        cache.unlink()
        die("%s is not the file this build expects (sha256 %s, not %s)" % (url, got, sha256))
    return data


def fetch_text(url):
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        die("%s: %s" % (url, e))


def read_lock():
    sys.path.insert(0, str(REPO / "scripts"))
    import pins

    return pins.read(REPO)


def fetch_pyodide(out, work, lock):
    """The pinned Pyodide release's core in *out*/pyodide, and DISTRIBUTION
    with what it depends on, checked against the release's lock.
    Returns (version, the lock's info, the packages)."""
    pin = lock[PYODIDE]
    data = download(pin.url, work / Path(pin.url).name)
    dest = out / "pyodide"
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as t:
        for name in PYODIDE_FILES:
            dest.joinpath(name).write_bytes(t.extractfile("pyodide/" + name).read())
        version = json.load(t.extractfile("pyodide/package.json"))["version"]
    if version != pin.ref:
        die("%s says it is Pyodide %s, not %s" % (pin.url, version, pin.ref))
    meta = json.loads((dest / "pyodide-lock.json").read_text())
    packages = meta["packages"]
    wanted, todo = [], list(DISTRIBUTION)
    while todo:
        name = todo.pop()
        if name in wanted:
            continue
        if name not in packages:
            die("Pyodide %s has no package %s" % (pin.ref, name))
        wanted.append(name)
        todo.extend(packages[name].get("depends", ()))
    for name in sorted(wanted):
        entry = packages[name]
        url = PYODIDE_CDN % pin.ref + entry["file_name"]
        (dest / entry["file_name"]).write_bytes(checked(url, entry["sha256"], work / "dist" / entry["file_name"]))
    return version, meta["info"], sorted(wanted)


def wanted_versions(lock, apps, omnipython):
    """[(PyPI project, version)]: everything the page installs, in the order
    its progress screen lists them."""
    got = [("omnipython", omnipython), ("omnipython-desktop", omnipython)]
    locked_tags = {}
    for lock_name, project in LOCKED:
        pin = lock[lock_name]
        if not pin.tag:
            die("DEPENDENCIES.lock's %s line names no tag" % lock_name)
        got.append((project, version_of(pin.tag, lock_name)))
        locked_tags[pin.url.removeprefix("https://github.com/").removesuffix(".git")] = pin.tag
    tag = "v" + omnipython
    pinned = json.loads(fetch_text(OMNIPYTHON_RAW % (tag, "lib-lock.json")))["pinned"]
    for name, entry in sorted(pinned.items()):
        # The apps' libraries come from the same release as the apps.
        if entry["repository"] == "PyDevices/apps":
            continue
        # A native module (pngio) is a board's .mpy, not a PyPI project: on
        # a computer or a page its Python stand-in comes with omnipython-desktop.
        if entry.get("native"):
            continue
        # A locked wheel can carry several packages from its repository.
        repository = entry["repository"]
        if repository in locked_tags:
            if entry["ref"] != locked_tags[repository]:
                die("lib-lock.json pins %s from %s at %s, but DEPENDENCIES.lock pins %s"
                    % (name, repository, entry["ref"], locked_tags[repository]))
            continue
        got.append(("omnipython-" + name, version_of(entry["ref"], repository)))
    for name in OMNIPYTHON_PACKAGES:
        version = fetch_text(OMNIPYTHON_RAW % (tag, "packages/%s/VERSION" % name)).strip()
        got.append(("omnipython-" + name, version))
    got += [("omnipython-applibs", apps), ("omnipython-apps", apps)]
    return got


def marker_holds(marker):
    """Whether a requirement's environment marker holds in the page: the
    markers our packages use, and nothing else."""
    marker = marker.strip()
    if "(" not in marker and " or " not in marker and " and " in marker:
        return all(marker_holds(part) for part in marker.split(" and "))
    if re.fullmatch(r"""extra\s*==\s*["'][^"']+["']""", marker):
        return False
    # The page's Python: Pyodide reports sys_platform emscripten, machine wasm32.
    m = re.fullmatch(r"""(sys_platform|platform_machine)\s*(==|!=)\s*["']([^"']+)["']""", marker)
    if m:
        page = {"sys_platform": "emscripten", "platform_machine": "wasm32"}[m.group(1)]
        return (m.group(3) == page) == (m.group(2) == "==")
    die("a requirement's marker %r is one this build can't judge: teach marker_holds() about it" % marker)


def wheel_for(files, cp, abi):
    """The wheel among PyPI's *files* that this Pyodide installs, or None."""
    for f in files:
        if f["filename"].endswith("-%s-%s-%s.whl" % (cp, cp, abi)):
            return f
    for f in files:
        if f["filename"].endswith("-py3-none-any.whl"):
            return f
    return None


def local_wheel(path):
    """(project, version, requirements) from a wheel file's METADATA."""
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))
        meta = z.read(name).decode()
    fields = [line.split(": ", 1) for line in meta.split("\n\n", 1)[0].splitlines() if ": " in line]
    one = {k: v for k, v in fields}
    return one["Name"], one["Version"], [v for k, v in fields if k == "Requires-Dist"]


def resolve(wanted, info, dist, wheels, out):
    """The page's install list: each project in *wanted* checked on PyPI, or
    served from *wheels* ({project: local wheel}) when one is given for it.
    Fails if a project needs something the page has no answer for."""
    abi = "pyemscripten_%s_%s" % (info["abi_version"], info["arch"])
    cp = "cp" + "".join(info["python"].split(".")[:2])
    have = {normal(p) for p, _ in wanted} | {normal(p) for p in dist}
    install = []
    for project, version in wanted:
        local = wheels.pop(normal(project), None)
        if local:
            _, got_version, requires = local_wheel(local)
            dest = out / "wheels" / local.name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(local, dest)
            entry = {"project": project, "version": got_version, "file": local.name,
                     "size": dest.stat().st_size, "url": "wheels/" + local.name}
            say("%s %s from %s, not PyPI" % (project, got_version, local))
        else:
            try:
                with urllib.request.urlopen(PYPI % (project, version), timeout=60) as r:
                    release = json.load(r)
            except urllib.error.HTTPError as e:
                die("PyPI has no %s %s (%s)" % (project, version, e.code))
            f = wheel_for(release["urls"], cp, abi)
            if not f:
                die("PyPI's %s %s has no wheel for %s %s" % (project, version, cp, abi))
            requires = release["info"].get("requires_dist") or []
            entry = {"project": project, "version": version, "file": f["filename"],
                     "size": f["size"], "sha256": f["digests"]["sha256"]}
        for req in requires:
            spec, _, marker = req.partition(";")
            if marker and not marker_holds(marker):
                continue
            needed = normal(re.match(r"[A-Za-z0-9._-]+", spec.strip()).group(0))
            if needed not in have and needed not in LEFT_OUT:
                die("%s needs %s, which the page neither installs nor leaves out in LEFT_OUT" % (project, needed))
        install.append(entry)
    if wheels:
        die("--wheel gave %s, which the page doesn't install" % ", ".join(sorted(wheels)))
    return install


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apps-version", required=True,
                    help="the apps release: omnipython-apps and omnipython-applibs at this version")
    ap.add_argument("--omnipython-version", required=True,
                    help="the omnipython release: omnipython, omnipython-desktop and its lib-lock.json pins")
    ap.add_argument("--out", type=Path, required=True, help="the folder to write the page into (emptied first)")
    ap.add_argument("--files", type=Path, action="append", default=[], metavar="FILE",
                    help="a file to serve beside the page, as the MicroPython page does (repeatable)")
    ap.add_argument("--wheel", type=Path, action="append", default=[], metavar="WHEEL",
                    help="a wheel to serve and install in place of its project's PyPI release (repeatable)")
    ap.add_argument("--work", type=Path, default=REPO / "deps" / "pyodide-allapps",
                    help="where fetched files go (default: deps/pyodide-allapps)")
    args = ap.parse_args()

    apps = version_of(args.apps_version, "apps")
    omnipython = version_of(args.omnipython_version, "omnipython")
    wheels = {normal(local_wheel(path)[0]): path.resolve() for path in args.wheel}
    work = args.work.resolve()
    lock = read_lock()
    out = args.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    version, info, dist = fetch_pyodide(out, work, lock)
    install = resolve(wanted_versions(lock, apps, omnipython), info, dist, wheels, out)
    for f in args.files:
        shutil.copyfile(f, out / f.name)
    for name in PAGE_FILES:
        shutil.copyfile(PAGE / name, out / name)
    # A new build is a new id, which the page asks for pyodide.json with, so a
    # browser never mixes one build's list with another's page.
    build_id = hashlib.sha256(b"".join((PAGE / n).read_bytes() for n in PAGE_FILES)
                              + json.dumps([version, install]).encode()).hexdigest()[:16]
    page = out / "index.html"
    page.write_text(page.read_text().replace("__BUILD__", build_id))
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True)
    record = {"apps": {"version": apps}, "omnipython": {"version": omnipython},
              "omnipython-builds": {"commit": r.stdout.strip() if r.returncode == 0 else None},
              "pyodide": {"version": version, "python": info["python"], "abi": info["abi_version"],
                          "packages": dist},
              "install": install, "left_out": LEFT_OUT,
              "files": sorted(f.name for f in args.files), "build": build_id}
    (out / "pyodide.json").write_text(json.dumps(record, indent=1) + "\n")
    for entry in install:
        say("installs %s %s (%s)" % (entry["project"], entry["version"], entry.get("url", "PyPI")))
    say("wrote %s" % out)


if __name__ == "__main__":
    main()
