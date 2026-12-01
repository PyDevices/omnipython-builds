#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build the all-apps page for Pyodide: Home and every app, on CPython in the browser.

    python3 scripts/build_pyodide_allapps.py --apps-ref main --omnipython-ref main --out site/pyodide

The MicroPython page (scripts/build_wasm_allapps.py) freezes every app into
one MicroPython runtime. This one runs the same apps, from the same refs, on
Pyodide, which is CPython compiled to WebAssembly, the way desktop CPython
runs them: from their sources, with the compiled parts as wheels. It writes a
folder you can serve as it is:

- ``index.html``, the page, which boots Home as the MicroPython page does;
- ``pyodide/``, the Pyodide runtime at the version DEPENDENCIES.lock pins,
  with the packages of Pyodide's own distribution the apps import (numpy,
  Pillow, requests);
- ``wheels/``, LVGL and audiodsp built for Pyodide, from PyPI at the tags
  DEPENDENCIES.lock pins for omnipython-lvgl and audiodsp;
- ``python.zip``, every Python source the apps run: the apps repository's
  ``apps`` and ``lib``, omnipython's ``lib``, ``utils``, packages and desktop
  board config, and the packages omnipython's ``lib-lock.json`` pins from
  other repositories, at their pinned refs;
- ``models/``, Backline's drum kit and FM Synth's bank: the files the
  MicroPython page carries for its apps, copied from it with ``--files``;
- ``pyodide.json``, what went in: the commits, versions and file names.

The page fetches nothing from elsewhere when it runs. ``--apps`` and
``--omnipython`` take local checkouts instead of refs.
docs/guides/build-the-all-apps-page.md has the rest.
"""

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ORG = "https://github.com/PyDevices/"
PAGE = REPO / "variants" / "webassembly" / "pyodide"
PAGE_FILES = ("index.html",)
# The Pyodide release's core: the runtime, the standard library and the lock
# that names every package of its distribution, with each one's SHA-256.
PYODIDE = "pyodide"
PYODIDE_FILES = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
# Where the release serves its distribution's packages.
PYODIDE_CDN = "https://cdn.jsdelivr.net/pyodide/v%s/full/"
# Packages of that distribution the apps import on CPython: numpy for
# audioinstruments, Pillow, whose FreeType draws ttfio's glyphs here, and
# requests, which reaches the web through the browser's fetch on Pyodide.
DISTRIBUTION = ("numpy", "pillow", "requests")
# Compiled packages, as Pyodide wheels from PyPI: (DEPENDENCIES.lock name,
# PyPI project), at the version of the tag the lock pins.
WHEELS = (("omnipython-lvgl", "omnipython-lvgl"), ("audiodsp", "omnipython-audiodsp"))
# Folders no app imports from.
SKIP_DIRS = {"tests", "docs", "examples", "tools", "__pycache__", "build", "scripts"}
SKIP_SUFFIXES = {".pyc", ".pyi", ".md", ".mpy", ".o", ".so", ".c", ".h"}


def say(text):
    print("build_pyodide_allapps:", text, flush=True)


def die(text):
    sys.exit("build_pyodide_allapps: " + text)


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        die("git %s failed:\n%s%s" % (" ".join(args), r.stdout, r.stderr))
    return r.stdout.strip()


def fetch_repo(repo, ref, dest):
    """A shallow checkout of *repo* at *ref* in *dest*, made again each time."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    git("init", "-q", cwd=dest)
    git("fetch", "-q", "--depth", "1", ORG + repo + ".git", ref, cwd=dest)
    git("checkout", "-q", "FETCH_HEAD", cwd=dest)
    return dest


def describe(checkout, ref):
    head = git("rev-parse", "HEAD", cwd=checkout)
    dirty = bool(git("status", "--porcelain", cwd=checkout))
    return {"ref": ref, "commit": head, "dirty": dirty}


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


def fetch_wheels(out, work, lock, info):
    """The WHEELS for this Pyodide's Python and ABI, at the versions the lock's
    tags name, checked against PyPI's SHA-256. Returns {project: file name}."""
    abi = "pyemscripten_%s_%s" % (info["abi_version"], info["arch"])
    cp = "cp" + "".join(info["python"].split(".")[:2])
    dest = out / "wheels"
    dest.mkdir(parents=True)
    got = {}
    for lock_name, project in WHEELS:
        pin = lock[lock_name]
        if not pin.tag:
            die("DEPENDENCIES.lock's %s line names no tag" % lock_name)
        version = pin.tag.lstrip("v")
        with urllib.request.urlopen("https://pypi.org/pypi/%s/%s/json" % (project, version), timeout=60) as r:
            files = json.load(r)["urls"]
        match = [f for f in files if f["filename"].endswith("-%s-%s-%s.whl" % (cp, cp, abi))]
        if not match:
            die("PyPI has no %s %s wheel for %s %s" % (project, version, cp, abi))
        f = match[0]
        (dest / f["filename"]).write_bytes(checked(f["url"], f["digests"]["sha256"], work / "wheels" / f["filename"]))
        got[project] = f["filename"]
    return got


def add_tree(z, src, arc):
    """The files under *src* an app can read, at *arc* in the zip."""
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        if path.is_file() and path.suffix not in SKIP_SUFFIXES:
            z.write(path, "%s/%s" % (arc, rel.as_posix()))


def package_roots(omni):
    """omnipython's packages: the folder each one imports from (its lib/
    where it has one), as a desktop's site-packages has them."""
    roots = []
    for d in sorted((omni / "packages").iterdir()):
        if not d.is_dir():
            continue
        if d.name == "usb":
            roots.extend(sorted(p for p in d.iterdir() if p.is_dir()))
        elif (d / "lib").is_dir():
            roots.append(d / "lib")
        else:
            roots.append(d)
    return roots


def pinned_sources(omni, work):
    """The packages omnipython's lib-lock.json pins from other repositories,
    each at its pinned ref. The apps repository is the one this page is built
    from, so its pin is left out. Returns [(name, checkout, record)]."""
    pinned = json.loads((omni / "lib-lock.json").read_text())["pinned"]
    got = []
    for name, entry in sorted(pinned.items()):
        repo = entry["repository"].split("/", 1)[1]
        if repo == "apps":
            continue
        say("fetching %s at %s" % (repo, entry["ref"]))
        dest = fetch_repo(repo, entry["ref"], work / "pinned" / repo)
        got.append((name, dest, describe(dest, entry["ref"])))
    return got


def write_python(out, apps_dir, omni_dir, pinned):
    """python.zip, which the page unpacks at /app, with path.json in it: the
    folders that go on sys.path, in order. Returns its bytes."""
    path = ["/app", "/app/lib"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        add_tree(z, apps_dir / "apps", "apps")
        add_tree(z, apps_dir / "lib", "lib")
        for name in ("lib", "utils"):
            add_tree(z, omni_dir / name, "omnipython/" + name)
            path.append("/app/omnipython/" + name)
        for root in package_roots(omni_dir):
            arc = "omnipython/" + root.relative_to(omni_dir).as_posix()
            add_tree(z, root, arc)
            path.append("/app/" + arc)
        for name in ("board_config.py", "board_peripherals.py"):
            z.write(omni_dir / "board_configs" / "desktop" / name, "omnipython/board/" + name)
        path.append("/app/omnipython/board")
        for name, checkout, _ in pinned:
            add_tree(z, checkout / "lib", "pinned/" + name)
            path.append("/app/pinned/" + name)
        # omnipython's own version, where importlib.metadata finds it (/app is
        # on the path), as a pip install records it: About reads it there.
        version = (omni_dir / "VERSION").read_text().strip()
        z.writestr("omnipython-%s.dist-info/METADATA" % version,
                   "Metadata-Version: 2.1\nName: omnipython\nVersion: %s\n" % version)
        z.writestr("path.json", json.dumps(path, indent=1) + "\n")
    data = buf.getvalue()
    (out / "python.zip").write_bytes(data)
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    apps = ap.add_mutually_exclusive_group(required=True)
    apps.add_argument("--apps-ref", help="the PyDevices/apps branch, tag or commit")
    apps.add_argument("--apps", type=Path, help="a local apps checkout, as it is")
    omni = ap.add_mutually_exclusive_group(required=True)
    omni.add_argument("--omnipython-ref", help="the PyDevices/omnipython branch, tag or commit")
    omni.add_argument("--omnipython", type=Path, help="a local omnipython checkout, as it is")
    ap.add_argument("--out", type=Path, required=True, help="the folder to write the page into (emptied first)")
    ap.add_argument("--files", type=Path, action="append", default=[], metavar="FILE",
                    help="a file to serve beside the page, as the MicroPython page does (repeatable)")
    ap.add_argument("--work", type=Path, default=REPO / "deps" / "pyodide-allapps",
                    help="where fetched files go (default: deps/pyodide-allapps)")
    args = ap.parse_args()

    work = args.work.resolve()
    lock = read_lock()
    if args.apps:
        apps_dir = args.apps.expanduser().resolve()
        apps_rec = describe(apps_dir, None)
    else:
        say("fetching apps at %s" % args.apps_ref)
        apps_dir = fetch_repo("apps", args.apps_ref, work / "apps")
        apps_rec = describe(apps_dir, args.apps_ref)
    if not (apps_dir / "apps" / "manifest.py").is_file():
        die("%s is not an apps checkout: it has no apps/manifest.py" % apps_dir)
    if args.omnipython:
        omni_dir = args.omnipython.expanduser().resolve()
        omni_rec = describe(omni_dir, None)
    else:
        say("fetching omnipython at %s" % args.omnipython_ref)
        omni_dir = fetch_repo("omnipython", args.omnipython_ref, work / "omnipython")
        omni_rec = describe(omni_dir, args.omnipython_ref)

    out = args.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    version, info, dist = fetch_pyodide(out, work, lock)
    wheels = fetch_wheels(out, work, lock, info)
    pinned = pinned_sources(omni_dir, work)
    python = write_python(out, apps_dir, omni_dir, pinned)
    for f in args.files:
        shutil.copyfile(f, out / f.name)
    for name in PAGE_FILES:
        shutil.copyfile(PAGE / name, out / name)
    # A new build is a new id, which the page asks for its files with, so a
    # browser never mixes one build's python.zip with another's page.
    build_id = hashlib.sha256(python + b"".join((PAGE / n).read_bytes() for n in PAGE_FILES)
                              + json.dumps([version, wheels]).encode()).hexdigest()[:16]
    page = out / "index.html"
    page.write_text(page.read_text().replace("__BUILD__", build_id))
    r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True)
    record = {"apps": apps_rec, "omnipython": omni_rec,
              "omnipython-builds": {"commit": r.stdout.strip() if r.returncode == 0 else None},
              "pyodide": {"version": version, "python": info["python"], "abi": info["abi_version"],
                          "packages": dist},
              "wheels": wheels, "pinned": {name: rec for name, _, rec in pinned},
              "files": sorted(f.name for f in args.files),
              "build": build_id, "bytes": {"python.zip": len(python)}}
    (out / "pyodide.json").write_text(json.dumps(record, indent=1) + "\n")
    say("wrote %s (python.zip %.1f MB)" % (out, len(python) / 1e6))


if __name__ == "__main__":
    main()
