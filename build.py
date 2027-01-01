#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build OmniPython MicroPython firmware with one command.

    ./build_mp.py --port esp32 --board ESP32_GENERIC_P4 --variant C6_WIFI \\
        --flash 16MB --modules audiodsp,displayif,/home/you/earful

Leave out --port and it walks you through port, board and variant; leave out
--board on a port that has boards and it asks for that; --variant is always
optional. Leave out --modules and it lists modules/ and asks. Our modules go
by short name, anything else by full path; "all" is every module. Arguments
it doesn't recognise go straight to make.

    ./build_mp.py --interpreter circuitpython --port raspberrypi \\
        --board adafruit_feather_rp2040 --modules pygraphics

    ./build_mp.py --port esp32 --board ESP32_GENERIC_S31 --variant LCD_4_3C \\
        --flash 16MB --modules all

The ESP32-S31 builds on ESP-IDF 6.1 from a tree of its own, micropython-s31/:
the micropython pin with every patch the other builds get, then
patches/micropython-s31/ (upstream's support for the chip, still in an open
pull request). Name its board with --board: the walk-through doesn't offer it.

--interpreter circuitpython builds CircuitPython-compatible firmware instead:
CircuitPython at its DEPENDENCIES.lock pin, our C modules compiled in through its
USER_C_MODULES. Ports and boards are then CircuitPython's own.

This script names no version and no setting. Pins live in DEPENDENCIES.lock,
read by scripts/pins.py; esp32 settings live in sdkconfig fragments found by
convention. See docs/build-plan.md.

Environment: OUT_DIR (default builds/), VARIANTS_DIR (default variants/),
MODULES_DIR (default modules/), JOBS (default: every core), SOURCES_DIR and
VENV_CACHE_DIR (--sources and --venv-cache), and on Windows MSYS2_ROOT
(default C:\\msys64), the MSYS2 whose make and MinGW gcc build the windows
port.

Building in a fresh tree often? --sources DIR takes MicroPython, CircuitPython
and the toolchains from checkouts you already have, and --venv-cache DIR keeps
one CircuitPython venv for every tree:

    ./build_mp.py --sources ~/src --venv-cache ~/.cache/omnipython-builds \\
        --port unix --variant omnipython --modules all
"""

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: msvcrt's byte-range lock stands in for flock
    fcntl = None
    import msvcrt

REPO = Path(__file__).resolve().parent
OUT_DIR = Path(os.environ.get("OUT_DIR", REPO / "builds")).resolve()
VARIANTS_DIR = Path(os.environ.get("VARIANTS_DIR", REPO / "variants")).resolve()
MODULES_DIR = Path(os.environ.get("MODULES_DIR", REPO / "modules")).absolute()
MP = REPO / "micropython"
# The ESP32-S31's tree and toolchain: see the S31 lines of DEPENDENCIES.lock.
# Only a build for one of these boards switches to them.
S31_BOARDS = ("ESP32_GENERIC_S31",)
MP_S31 = REPO / "micropython-s31"
DEPS = REPO / "deps"
JOBS = os.environ.get("JOBS", str(os.cpu_count() or 4))

# The name a build without --variant gets for its last directory level: what
# upstream's own make calls it.
DEFAULT_VARIANT = {"unix": "standard", "windows": "standard", "webassembly": "standard"}

sys.path.insert(0, str(REPO / "patches"))
sys.path.insert(0, str(REPO / "scripts"))
import apply_patches  # noqa: E402
import pins  # noqa: E402
import rp2_uf2  # noqa: E402


def say(msg=""):
    print(msg, flush=True)


def die(msg):
    sys.exit(f"build_mp.py: {msg}")


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


# ESP-IDF's install.sh fetches its compilers from GitHub release assets, and
# those downloads fail now and then with "HTTP Error 618: jwt:expired", all of
# install.sh's own tries within the same moment. Espressif mirrors the same
# files; a caller's IDF_GITHUB_ASSETS still wins.
IDF_GITHUB_ASSETS = "dl.espressif.com/github_assets"
IDF_INSTALL_WAITS = (30, 120)


def idf_install(idf, targets, **kw):
    """Run an ESP-IDF's install.sh for targets, from Espressif's mirror, and
    again after a pause while a download still fails. Tools already fetched
    stay, so a second try fetches only what's missing."""
    env = {**os.environ, "IDF_GITHUB_ASSETS": os.environ.get("IDF_GITHUB_ASSETS", IDF_GITHUB_ASSETS)}
    cmd = [BASH, "-c", f'cd "{idf}" && ./install.sh {targets}']
    for wait in (*IDF_INSTALL_WAITS, None):
        try:
            return run(cmd, env=env, **kw)
        except subprocess.CalledProcessError as e:
            if wait is None:
                die(f"{idf}/install.sh {targets} failed {len(IDF_INSTALL_WAITS) + 1} times (exit {e.returncode})")
            say(f"{idf}/install.sh {targets} failed (exit {e.returncode}); trying again in {wait} s")
            time.sleep(wait)


def git_out(path, *args):
    r = subprocess.run(["git", "-C", str(path), *args], text=True, capture_output=True)
    return r.stdout.strip() if r.returncode == 0 else ""


# ---- native Windows: MSYS2's make, gcc and bash ---------------------------

# The shell make's recipes run under. On Windows it is resolved by
# windows_toolchain(), never left to PATH: from PowerShell or cmd, a bare
# "bash" is WSL's launcher in WindowsApps, which would run the build inside
# Linux against Windows paths.
BASH = "bash"

MSYS2_STEPS = """install MSYS2 and its MinGW toolchain, from PowerShell:
    winget install --id MSYS2.MSYS2 -e
    C:\\msys64\\usr\\bin\\bash.exe -lc "pacman -Syu --noconfirm"
    C:\\msys64\\usr\\bin\\bash.exe -lc "pacman -S --needed --noconfirm make mingw-w64-x86_64-gcc autoconf automake libtool"
then run this again. MSYS2 somewhere other than C:\\msys64? Set MSYS2_ROOT."""


def windows_toolchain():
    """On native Windows, put MSYS2's MinGW and tools first on PATH (for this
    process and every child) and pick its bash, so a plain PowerShell needs no
    setup. Returns the MSYS2 root, or None if there isn't one."""
    global BASH
    root = Path(os.environ.get("MSYS2_ROOT", r"C:\msys64"))
    if (root / "usr" / "bin" / "bash.exe").is_file():
        os.environ["PATH"] = os.pathsep.join([str(root / "mingw64" / "bin"), str(root / "usr" / "bin"), os.environ.get("PATH", "")])
        BASH = str(root / "usr" / "bin" / "bash.exe")
    else:
        root = None
        found = shutil.which("bash")
        # WindowsApps' and System32's bash.exe are WSL's.
        if found and not any(part.lower() in ("windowsapps", "system32") for part in Path(found).parts):
            BASH = found
        else:
            BASH = None
    # libffi's configure guesses its host from uname, which says MSYS (POSIX
    # emulation) unless MSYSTEM names the MinGW environment.
    os.environ.setdefault("MSYSTEM", "MINGW64")
    return root


def check_plugin_headers(cc, mp):
    """MicroPython's format-checking plugin is built with the host's C++
    compiler whenever `cc` ships GCC's plugin headers, and those headers
    include GMP's. Without them the build fails in the plugin, before any
    firmware is compiled, with an error that names only the header: stop here
    and name the packages instead. The plugin's own source is what gets
    compiled, so only a header it really needs can stop the build."""
    found = subprocess.run([cc, "-print-file-name=plugin/include/gcc-plugin.h"], capture_output=True, text=True)
    plugin_include = Path(found.stdout.strip()).parent
    if found.returncode or not plugin_include.is_dir():
        return
    host = shutil.which("g++") or shutil.which("c++")
    if not host:
        die(f"{cc} ships GCC plugin headers, and building MicroPython's checks plugin needs a host g++ "
            "(apt: g++)")
    got = subprocess.run([host, "-fsyntax-only", "-std=gnu++14", "-fPIC", f"-I{plugin_include}",
                          str(Path(mp) / "tools" / "micropython_checks.cc")], capture_output=True, text=True)
    missing = re.search(r"fatal error: (\S+\.h): No such file", got.stderr)
    if got.returncode and missing:
        die(f"{cc} ships GCC plugin headers, so MicroPython builds its format-checking plugin, and that needs "
            f"{missing.group(1)}, which this machine lacks. On Debian or Ubuntu: "
            "sudo apt-get install libgmp-dev libmpfr-dev libmpc-dev")


def check_windows_tools():
    missing = [t for t in ("make", "gcc") if not shutil.which(t)] + ([] if BASH else ["bash (not WSL's)"])
    if missing:
        die(f"no {', '.join(missing)} for the windows port; {MSYS2_STEPS}")


# ---- the workspace and what fills micropython/, modules/ and deps/ ---------

def linked_worktree():
    return (REPO / ".git").is_file() and git_out(REPO, "rev-parse", "--absolute-git-dir") != str(git_dir(REPO))


def workspace():
    """The directory our sibling checkouts live in, or None outside one.

    From a worktree (.worktrees/NAME) the siblings hang off the main checkout,
    not the worktree's parent."""
    common = git_out(REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = Path(common).parent if common else REPO
    ws = main.parent
    return ws if (ws / "micropython" / ".git").exists() else None


def sibling_trees(ws):
    """The workspace, where its checkouts are to be built as they stand; None in
    a linked worktree given --sources, which builds its own clones at the pins.
    Toolchains and --library-siblings take the workspace itself."""
    return None if LOCAL_SOURCES and linked_worktree() else ws


def lock():
    """DEPENDENCIES.lock as {name: Pin}, read by scripts/pins.py."""
    try:
        return pins.read(REPO)
    except (pins.LockError, OSError) as e:
        die(str(e))


def pin(name):
    p = lock().get(name)
    if p is None:
        die(f"{pins.LOCK} has no {name} line")
    return p


def link(dest, target):
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(os.path.relpath(target, dest.parent), dest)
    say(f"linked {dest.relative_to(REPO)} -> {target}")


def clone_at(url, ref, dest, recursive=False, commit=None, source=None):
    """A depth-1 checkout of a tag or a full commit. With commit, a tag that
    is now another commit is refused, and the checkout removed.

    With source, a local checkout of the same repository (see --sources), the
    clone takes that checkout's objects first and asks url only for a tag or
    commit the source lacks, which then costs only what changed since. The
    clone is still a private copy with url as its origin: nothing done to it
    reaches the source."""
    tag = not re.fullmatch(r"[0-9a-f]{40}", ref)
    # A tag is fetched as a tag, so the checkout can still say which one it is.
    spec = f"refs/tags/{ref}:refs/tags/{ref}" if tag else ref
    if source:
        say(f"cloning {url} at {ref} into {dest.relative_to(REPO)}, from the objects in {source}")
        seed_from(source, dest, url)
        have = git_out(dest, "rev-parse", "-q", "--verify", (f"refs/tags/{ref}" if tag else ref) + "^{commit}")
        if not have or (commit and have != commit) or not complete_at(dest / ".git", have):
            say(f"{source} has no {ref}; fetching it from {url}")
            # + replaces a tag of that name the source had at another commit.
            run(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin", "+" + spec])
    else:
        say(f"cloning {url} at {ref} into {dest.relative_to(REPO)}")
        run(["git", "init", "-q", str(dest)])
        # Git for Windows defaults core.autocrlf=true: patches checked out CRLF don't apply.
        run(["git", "-C", str(dest), "config", "core.autocrlf", "false"])
        run(["git", "-C", str(dest), "remote", "add", "origin", url])
        run(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin", spec])
    run(["git", "-C", str(dest), "-c", "advice.detachedHead=false", "checkout", "-q", ref])
    head = git_out(dest, "rev-parse", "HEAD")
    if commit and head != commit:
        shutil.rmtree(dest)
        die(f"{url} {ref} is {head}, but {pins.LOCK} pins {commit}")
    if source:
        use_local_submodules(dest, source)
    if recursive:
        run(["git", "-C", str(dest), "submodule", "update", "--init", "--recursive", "--depth", "1", "-q"])


# ---- local sources: --sources ----------------------------------------------
#
# Directories holding checkouts of the repositories DEPENDENCIES.lock pins,
# under their lock names (micropython/, emsdk/, esp-idf/...), from --sources
# and SOURCES_DIR. A source lends a build its objects and its toolchains, never
# its working tree: MicroPython and CircuitPython are still private clones at
# their pins, which a build can patch freely.
LOCAL_SOURCES = []
# Where CircuitPython's build venvs are kept for every tree to share
# (--venv-cache, VENV_CACHE_DIR); None keeps one in each tree's deps/.
VENV_CACHE = None


def local_source(name, url=None, git=True):
    """The first source directory's checkout of name, or of the repository
    url names (omnipython for omnipython-lib), or None. With git=False any
    directory will do, for a toolchain that isn't a git checkout."""
    names = [name] + ([url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")] if url else [])
    for d in LOCAL_SOURCES:
        for n in names:
            p = d / n
            if (p / ".git").exists() if git else p.is_dir():
                return p
    return None


def git_dir(checkout):
    """The directory holding a checkout's objects and modules/: .git, or the
    main checkout's for a worktree."""
    return Path(git_out(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir"))


def complete_at(gd, commit):
    """Whether git dir gd holds commit and every file in it. A partial clone
    (--filter=blob:none, as CircuitPython's ci_fetch_deps.py makes them) can
    hold a commit without its files; turning its promisor off keeps the check
    from fetching them."""
    r = subprocess.run(["git", f"--git-dir={gd}", "-c", "remote.origin.promisor=false", "rev-list", "--objects",
                        "--no-walk", "--missing=print", commit], text=True, capture_output=True)
    return r.returncode == 0 and not any(line.startswith("?") for line in r.stdout.splitlines())


def seed_from(source, dest, url):
    """dest: a clone of source's objects (hard links where git can), with url as
    its origin and none of source's branches."""
    run(["git", "clone", "-q", "--no-checkout", str(source), str(dest)])
    run(["git", "-C", str(dest), "config", "core.autocrlf", "false"])
    run(["git", "-C", str(dest), "remote", "set-url", "origin", url])
    refs = git_out(dest, "for-each-ref", "--format=delete %(refname)", "refs/remotes", "refs/heads")
    if refs:
        run(["git", "-C", str(dest), "update-ref", "--no-deref", "--stdin"], input=refs + "\n", text=True)


def same_repo(url):
    return url.strip().rstrip("/").removesuffix(".git").lower()


def use_local_submodules(checkout, source):
    """Make every git command this build runs (make submodules, ci_fetch_deps.py)
    take each submodule from source's own copy of it, where that copy holds the
    pinned commit and all its files, and from upstream as before where not.

    It is a URL rewrite in the environment (url.<source's copy>.insteadOf), so
    the tools that fetch submodules need no change, and a submodule's origin is
    still its upstream."""
    copies = {}

    def gather(modules):
        for d in sorted(p for p in modules.iterdir() if p.is_dir()) if modules.is_dir() else ():
            if (d / "HEAD").is_file() and (d / "objects").is_dir():
                url = subprocess.run(["git", "config", "--file", str(d / "config"), "remote.origin.url"],
                                     text=True, capture_output=True).stdout
                if url.strip():
                    copies.setdefault(same_repo(url), d)
                gather(d / "modules")
            else:
                gather(d)  # a submodule path's directories: lib/ of lib/tinyusb
    gather(git_dir(source) / "modules")

    rewrites, urls = {}, set()

    def visit(gd, commit):
        def git(*a):
            return subprocess.run(["git", f"--git-dir={gd}", *a], text=True, capture_output=True).stdout
        entries = {}
        for line in git("config", "--blob", f"{commit}:.gitmodules", "--get-regexp", r"^submodule\..*\.(path|url)$").splitlines():
            key, _, value = line.partition(" ")
            name, _, field = key[len("submodule."):].rpartition(".")
            entries.setdefault(name, {})[field] = value
        links = {}
        for line in git("ls-tree", "-r", commit).splitlines():
            meta, _, path = line.partition("\t")
            if meta.startswith("160000 commit "):
                links[path] = meta.split()[2]
        for e in entries.values():
            url, sha = e.get("url", ""), links.get(e.get("path"))
            if not sha or "://" not in url:
                continue  # not in the tree at this commit, or a relative URL
            urls.add(url)
            copy = copies.get(same_repo(url))
            if copy and complete_at(copy, sha):
                rewrites[url] = copy
                visit(copy, sha)
    visit(git_dir(checkout), "HEAD")
    # insteadOf matches a prefix: a rewrite of one URL would also catch a longer
    # one that starts with it and has no copy of its own.
    rewrites = {u: c for u, c in rewrites.items() if not any(o != u and o.startswith(u) and o not in rewrites for o in urls)}
    if not rewrites:
        return
    n = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    # Git refuses a local path for a submodule unless told to (CVE-2022-39253):
    # these are the build's own trusted sources.
    pairs = [("protocol.file.allow", "always")] + [(f"url.{c}.insteadOf", u) for u, c in sorted(rewrites.items())]
    for key, value in pairs:
        os.environ[f"GIT_CONFIG_KEY_{n}"], os.environ[f"GIT_CONFIG_VALUE_{n}"] = key, value
        n += 1
    os.environ["GIT_CONFIG_COUNT"] = str(n)
    say(f"{len(rewrites)} submodules at their pinned commits in {source}; any other the build needs comes from upstream")


def ensure_micropython(ws):
    source = local_source("micropython")
    # Preparing a linked worktree must never patch the main checkout's sibling.
    if ws and linked_worktree():
        source = source or ws / "micropython"
        ws = None
    if MP.exists():
        if source and MP.is_dir() and not MP.is_symlink():
            use_local_submodules(MP, source)
        fetch_pin(MP, pin(pins.MICROPYTHON), source=source)
    elif ws and MP != MP_S31:
        link(MP, ws / "micropython")
    else:
        mp = pin(pins.MICROPYTHON)
        # A release pin is fetched by its tag, so `git describe` names it.
        clone_at(mp.url, mp.tag or mp.ref, MP, commit=mp.ref, source=source)
        fetch_history(MP)
    say(f"MicroPython checkout: {MP.resolve()}")


def fetch_pin(mp, p, source=None):
    """Fetch the pin into an existing checkout, using a complete local copy
    if available. Give a shallow checkout enough history to name the release."""
    want = (f"refs/tags/{p.tag}" if p.tag else p.ref) + "^{commit}"
    have = git_out(mp, "rev-parse", "-q", "--verify", want)
    shallow = git_out(mp, "rev-parse", "--is-shallow-repository") == "true"
    needs_history = shallow and not p.tag and not git_out(mp, "describe", "--tags", "--match", "v[1-9].*", p.ref)
    if have == p.ref and not needs_history:
        return
    url = p.url
    if (source and git_out(source, "rev-parse", "-q", "--verify", want) == p.ref
            and complete_at(git_dir(source), p.ref)):
        url = str(source)
    if have != p.ref:
        # + moves a tag of that name the checkout has at another commit.
        spec = f"+refs/tags/{p.tag}:refs/tags/{p.tag}" if p.tag else p.ref
        depth = ["--depth", "1"] if shallow else []
        say(f"fetching MicroPython {p.tag or p.ref} from {url}, the commit {pins.LOCK} pins")
        if subprocess.run(["git", "-C", str(mp), "fetch", "-q", *depth, url, spec]).returncode != 0:
            die(f"could not fetch {p.tag or p.ref} from {url} into {mp}")
        have = git_out(mp, "rev-parse", "-q", "--verify", want)
        if have != p.ref:
            die(f"{url} {p.tag or p.ref} is {have or 'missing'} after fetching it, but {pins.LOCK} pins {p.ref}")
    if needs_history:
        # Preparing the overlay will check out the pin after the fetch.
        fetch_history(mp, ref=p.ref, remote=url)


def fetch_history(mp, *, ref="HEAD", remote="origin"):
    """The commits since the release tag the checkout follows, and that tag, onto
    a depth-1 clone, so `git describe` can say which release the pinned commit
    follows. Without them the build's sys.version is a bare commit hash, and the
    image shows no version. A few seconds: it is the cycle's commits (a couple of
    hundred), not the history. (A `--unshallow --filter` fetch of everything
    hung on GitHub's runners.)

    The tag is the one mpconfig.h names: upstream tags the commit that sets the
    version, vX.Y.Z at a release and vX.Y.Z-preview at the start of a cycle."""
    if git_out(mp, "describe", "--tags", "--exact-match", ref):
        return  # the pin is a tag
    if git_out(mp, "rev-parse", "--is-shallow-repository") == "false" and \
            git_out(mp, "describe", "--tags", "--match", "v[1-9].*", ref):
        return  # cloned from a local source with its history (--sources)
    text = (mp / "py" / "mpconfig.h").read_text() if ref == "HEAD" else git_out(mp, "show", f"{ref}:py/mpconfig.h")
    n = [re.search(rf"define MICROPY_VERSION_{k} (\d+)", text) for k in ("MAJOR", "MINOR", "MICRO", "PRERELEASE")]
    if not all(n):
        say("py/mpconfig.h has no version; sys.version will show a commit")
        return
    tag = "v" + ".".join(m.group(1) for m in n[:3]) + ("-preview" if int(n[3].group(1)) else "")
    head = git_out(mp, "rev-parse", ref)
    say(f"fetching MicroPython's commits since {tag}, for its version")
    # --shallow-exclude stops at the tag's child; one more level reaches the tag's commit.
    # No auto maintenance: newer git runs it detached after a fetch, and it rewrote
    # the shallow file under the next fetch ("shallow file has changed since we
    # read it") on GitHub's runners. A failed fetch gets one more try for the same reason.
    git = ["git", "-C", str(mp), "-c", "maintenance.auto=false", "-c", "gc.auto=0", "fetch", "-q", remote]
    for cmd in (["--shallow-exclude=" + tag, head], ["--deepen=1", head], [f"refs/tags/{tag}:refs/tags/{tag}"]):
        if subprocess.run(git + cmd).returncode != 0 and subprocess.run(git + cmd).returncode != 0:
            say(f"could not fetch {tag}; sys.version will show a commit")
            return


def micropython_version(mp, upstream):
    """(MICROPY_GIT_TAG, MICROPY_GIT_HASH) for a build of the overlay on `upstream`:
    what upstream's own build would print at that commit, v1.30.0-preview.160.gb70ae1aca6.

    The version names the upstream commit, not the local overlay commit on top
    of it, which no one else has and git cannot find. The overlay is part of
    what this repository is, and omnipython-build.json records which patches a
    build carries, so it does not make the build "dirty"; only edits beyond it
    do (a submodule carrying our recorded patches doesn't count either)."""
    described = git_out(mp, "describe", "--tags", "--match", "v[1-9].*", "--abbrev=10", upstream)
    if not described:
        say("MicroPython has no tags here; sys.version will show a commit, not a version")
        return None
    parts = described.split("-", 1)
    tag = parts[0] + ("-" + parts[1].replace("-", ".") if len(parts) > 1 else "")
    if git_out(mp, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=all"):
        tag += ".dirty" if "-" in tag else "-dirty"
    return tag, git_out(mp, "rev-parse", "--short=10", upstream)


# omnipython-lvgl is pinned in DEPENDENCIES.lock beside the modules, but it is not
# one module directory: it is LVGL, its generated bindings and one port per
# interpreter (ports/micropython, ports/circuitpython), which read generated/,
# lv_conf.h and lvgl/ from the repository's root. The checkout lands in
# modules/.omnipython-lvgl (the dot keeps it out of the module list): in the
# workspace a link to the sibling checkout, which wins like every other module,
# anywhere else a sparse fetch at the pinned commit. --modules names it `lvgl`,
# and "all" takes it too; a build gets the port for its interpreter.
LVGL_REPO = "omnipython-lvgl"
LVGL_MODULE = "lvgl"
# The names it went by before the four LVGL repositories became one.
LVGL_OLD_NAMES = ("lvgl-micropython", "lvgl-circuitpython", "lvgl-bindings")


def module_patches(name):
    return sorted((REPO / "patches" / name).glob("*.patch"))


def patch_series(patches):
    digest = hashlib.sha256()
    for patch in patches:
        digest.update(patch.read_bytes())
    return "Patch-Series: " + digest.hexdigest()[:16]


def patched_on(dest, commit):
    """Whether the checkout's HEAD is our local patch commit on top of `commit`."""
    head = git_out(dest, "log", "-1", "--format=%s")
    return head.startswith("PyDevices patches applied to ") and git_out(dest, "rev-parse", "HEAD^") == commit


def patch_module(name, dest, commit):
    """patches/<name>/ applied to a module checkout we cloned, as one local commit
    on `commit` (the commit the lock pins). A module that is not ours and a fix
    of ours that the pinned release doesn't carry yet go this way: the checkout
    is then at the pin plus a recorded series, never at an edited tree. A
    sibling checkout in the workspace wins as it is, and isn't touched."""
    patches = module_patches(name)
    if dest.is_symlink():
        if patches:
            say(f"{name}: {dest.resolve()} is a sibling checkout, so patches/{name}/ isn't applied to it; "
                "it needs those fixes itself")
        return
    sid = patch_series(patches)
    if patched_on(dest, commit):
        if patches and sid in git_out(dest, "log", "-1", "--format=%b").splitlines():
            return
        run(["git", "-C", str(dest), "-c", "advice.detachedHead=false", "checkout", "-q", "--force", commit])
    if not patches or git_out(dest, "rev-parse", "HEAD") != commit:
        return
    if git_out(dest, "status", "--porcelain", "--untracked-files=no"):
        die(f"{dest} has local changes, so patches/{name}/ can't be applied to it: commit or discard them "
            f"(git -C {dest} status), or delete {dest} to clone it again")
    for patch in patches:
        if subprocess.run(["git", "-C", str(dest), "apply", str(patch)]).returncode != 0:
            die(f"{patch.relative_to(REPO)} does not apply to {name} {commit[:12]}")
        say(f"{name}: applied {patch.relative_to(REPO)}")
    run(["git", "-C", str(dest), "add", "-A"])
    when = "2026-01-01T00:00:00+00:00"  # a fixed date, so the same series makes the same commit
    run(["git", "-C", str(dest), "-c", "user.name=pydevices", "-c", "user.email=pydevices@local",
         "commit", "-q", "-m", f"PyDevices patches applied to {name} {commit[:12]} (a local record, never pushed)", "-m", sid],
        env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})


def move_to_pin(name, url, commit, dest):
    """Check out `commit` in a module checkout that build_mp.py cloned, when it
    is somewhere else. Local changes or a pin that can't be fetched stop the
    build: building the old code under the new commit's name is what this
    prevents."""
    have = git_out(dest, "rev-parse", "HEAD")
    if not have or have == commit or patched_on(dest, commit):
        return
    if git_out(dest, "status", "--porcelain", "--untracked-files=no"):
        die(f"{dest} is at {have[:12]}, not at {pins.LOCK}'s {commit[:12]}, and has local changes that "
            f"moving it would lose: commit or discard them (git -C {dest} status), or delete {dest} to clone it again")
    for verb, cmd in (("fetch", ["fetch", "-q", "--depth", "1", "origin", commit]),
                      ("checkout", ["-c", "advice.detachedHead=false", "checkout", "-q", "--detach", commit])):
        r = subprocess.run(["git", "-C", str(dest), *cmd], text=True, capture_output=True, check=False)
        if r.returncode:
            die(f"could not fetch {url} at {commit} into {dest} (git {verb}: "
                f"{r.stderr.strip() or r.returncode}); is {pins.LOCK}'s {name} commit on GitHub?")
    say(f"{name}: moved from {have[:12]} to {commit[:12]} to match {pins.LOCK}")


def own_checkout(dest):
    """True when `dest` is the top of a git checkout of its own. A folder inside
    this repository answers git with this repository's HEAD instead."""
    top = git_out(dest, "rev-parse", "--show-toplevel")
    return bool(top) and Path(top).resolve() == Path(dest).resolve()


def clear_leftover(name, dest):
    """Delete a modules/<name> folder that isn't a checkout when all it holds is
    files git ignores (bytecode, build output), so the module clones fresh. Any
    other file in it stops the build rather than being lost."""
    rel = os.path.relpath(dest, REPO)
    kept = git_out(REPO, "ls-files", "--cached", "--others", "--exclude-standard", "--", rel)
    if kept or not git_out(REPO, "rev-parse", "--show-toplevel"):
        die(f"{dest} is not a git checkout of {name} but holds files: "
            f"move what you want to keep and delete {dest}, and the build clones {name} again")
    shutil.rmtree(dest)
    say(f"{name}: removed {rel}, which held only ignored files, to clone it at its pin")


def ensure_modules(ws):
    ws = sibling_trees(ws)
    for name, url, commit, _ in (p for p in lock().values() if p.group == "modules"):
        dest = MODULES_DIR / name
        if dest.is_symlink():
            patch_module(name, dest, commit)
            continue
        if dest.exists() and not own_checkout(dest):
            clear_leftover(name, dest)
        if dest.exists():
            move_to_pin(name, url, commit, dest)
        elif ws and (ws / name).is_dir():
            link(dest, ws / name)
        else:
            clone_at(url, commit, dest, source=local_source(name, url))
        patch_module(name, dest, commit)


# micropython-natmod is the kit for C modules built as native .mpy files, and
# the home of module_api.h, the header through which one C module finds
# another's function table. It is not a module: it is pinned with the sources
# and lands in modules/.micropython-natmod (the dot keeps it out of "all").
# Every module that includes the header puts MODULE_API_DIR on its include
# path, and use_kit() sets that to the kit's natmod/include.
KIT = "micropython-natmod"
KIT_HEADER = Path("natmod", "include", "module_api.h")


def kit_checkout(ws):
    """modules/.micropython-natmod: the kit at its DEPENDENCIES.lock commit,
    or the workspace's own checkout of it, which wins like a module's."""
    url, commit = pin(KIT)[1:3]
    dest = MODULES_DIR / f".{KIT}"
    if dest.is_symlink():
        if (dest / KIT_HEADER).is_file():
            return dest
        dest.unlink()
    elif dest.is_dir():
        if git_out(dest, "rev-parse", "HEAD") == commit:
            return dest
        say(f"{dest} is not at {pins.LOCK}'s {commit[:12]}; fetching it again")
        shutil.rmtree(dest)
    ws = sibling_trees(ws)
    sibling = ws / KIT if ws else None
    if sibling and sibling.is_dir():
        if not (sibling / KIT_HEADER).is_file():
            die(f"{sibling} has no {KIT_HEADER.as_posix()}: bring it to {pins.LOCK}'s {commit[:12]}"
                f" or later (git -C {sibling} pull), or move it aside to build from the pin")
        link(dest, sibling)
        return dest
    clone_at(url, commit, dest, source=local_source(KIT, url))
    return dest


def use_kit(ws):
    """Fetch the kit and hand every module's build its natmod/include as
    MODULE_API_DIR, which make and CMake read from the environment. It is
    written with forward slashes: MSYS make on Windows drops backslashes."""
    os.environ["MODULE_API_DIR"] = (kit_checkout(ws) / KIT_HEADER.parent).resolve().as_posix()


def refuse_old_lvgl_names(names):
    """lvgl-micropython, lvgl-circuitpython and lvgl-bindings are one repository
    now, omnipython-lvgl, named `lvgl` here whatever the interpreter."""
    old = [n for n in names if n in LVGL_OLD_NAMES]
    if old:
        die(f"{', '.join(old)}: LVGL is one module now, {LVGL_MODULE} (the {LVGL_REPO} repository), "
            f"for MicroPython and CircuitPython alike: --modules ...,{LVGL_MODULE}")


def lvgl_root_of(d):
    """The omnipython-lvgl checkout `d` is, or is a port directory of, else None."""
    real = Path(d).resolve()
    if (real / "lv_conf.h").is_file() and (real / "ports" / "micropython").is_dir():
        return real
    root = real.parent.parent
    if real.parent.name == "ports" and (root / "lv_conf.h").is_file():
        return root
    return None


def lvgl_port(root, interpreter):
    return (Path(root) / "ports" / interpreter).resolve()


def lvgl_checkout(ws):
    """modules/.omnipython-lvgl: LVGL, its bindings and its ports, at their
    DEPENDENCIES.lock commit (or the workspace's own checkout).

    Fetched shallow, sparse and blobless: the ports, generated/, python/ and
    the root's files (lv_conf.h), and LVGL's src/ at the commit the repository
    records (and its include/, from LVGL 9.6), so it downloads tens of MB
    rather than LVGL's whole history."""
    url, commit = pin(LVGL_REPO)[1:3]
    dest = MODULES_DIR / f".{LVGL_REPO}"
    if dest.is_symlink():
        if (dest / "lv_conf.h").is_file():
            return dest.resolve()
        dest.unlink()
    elif dest.is_dir():
        if (git_out(dest, "rev-parse", "HEAD") == commit or patched_on(dest, commit)) \
                and (dest / "lvgl" / "lvgl.h").is_file():
            patch_module(LVGL_REPO, dest, commit)
            return dest.resolve()
        say(f"{dest} is not at {pins.LOCK}'s {commit[:12]}; fetching it again")
        shutil.rmtree(dest)
    ws = sibling_trees(ws)
    sibling = ws / LVGL_REPO if ws else None
    if sibling and (sibling / "lv_conf.h").is_file():
        if not (sibling / "lvgl" / "lvgl.h").is_file():
            die(f"{sibling} has no LVGL: git -C {sibling} submodule update --init --depth 1 lvgl")
        link(dest, sibling)
        return dest.resolve()
    say(f"fetching {url} at {commit[:12]} into {dest} (the ports, generated/, lv_conf.h and LVGL's src/)")
    part = dest.with_name(dest.name + ".partial")
    shutil.rmtree(part, ignore_errors=True)

    source = local_source(LVGL_REPO, url) if linked_worktree() else None

    def sparse(repo, origin, sha, paths, local):
        remote = "origin"
        if local and (local / ".git").exists() and complete_at(git_dir(local), sha):
            remote = str(local)
        repo.mkdir(parents=True)
        for cmd in (["init", "-q"], ["config", "core.autocrlf", "false"], ["remote", "add", "origin", origin],
                    # init --cone, not set's default: git before 2.37 defaults to
                    # patterns that leave out the root's files (.gitmodules, lv_conf.h).
                    ["config", "extensions.partialClone", "origin"], ["sparse-checkout", "init", "--cone"],
                    ["sparse-checkout", "set", *paths],
                    ["fetch", "-q", "--depth", "1", "--filter=blob:none", remote, sha],
                    ["-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"]):
            r = subprocess.run(["git", "-C", str(repo), *cmd], text=True, capture_output=True, check=False)
            if r.returncode:
                shutil.rmtree(part, ignore_errors=True)
                die(f"could not fetch {origin} at {sha} (git {cmd[0]}: {r.stderr.strip() or r.returncode});"
                    f" is {pins.LOCK}'s {LVGL_REPO} commit on GitHub?")

    sparse(part, url, commit, ["generated", "lvgl", "ports", "python"], source)
    lvgl_sha = git_out(part, "ls-tree", "HEAD", "lvgl").split()[2:3]
    lvgl_url = git_out(part, "config", "-f", ".gitmodules", "submodule.lvgl.url")
    if not lvgl_sha or not lvgl_url:
        shutil.rmtree(part, ignore_errors=True)
        die(f"{LVGL_REPO} {commit[:12]} records no lvgl submodule")
    shutil.rmtree(part / "lvgl")
    # LVGL 9.6 keeps its public headers in include/, beside src/.
    sparse(part / "lvgl", lvgl_url, lvgl_sha[0], ["include", "src"], source / "lvgl" if source else None)
    part.rename(dest)
    patch_module(LVGL_REPO, dest, commit)
    return dest.resolve()


# omnipython-lib is the repository of our Python-only packages: omnipython,
# palettes, pdwidgets (opt-in), applibs, audioinstruments, audioeffects, and every board
# config and driver. It is pinned in DEPENDENCIES.lock beside the modules but is not
# one: a build asks its tools/libbuild.py for the library tree, one directory
# per package with a manifest.py beside its sources, and registers that tree
# with add_library(). A manifest then require()s a package from it. Packages
# with C stay modules.
#
# The checkout lands in modules/.omnipython-lib (the dot keeps it out of
# "all"): in the workspace a link to the sibling checkout, which wins like
# every other module, anywhere else a clone at the pinned commit. The tree is
# assembled into deps/omnipython-lib on every build that needs it; the outside
# packages the library pins by tag (pygraphics, audioinstruments, audioeffects) are
# cloned once into deps/omnipython-lib-sources, at the tag lib-lock.json names,
# so a build reproduces what DEPENDENCIES.lock describes. To develop one of
# them across repositories, pass --library-siblings: in the workspace those
# packages then come from the sibling checkouts instead, whatever commit they
# are on.
LIBRARY = "omnipython-lib"


def require_pinned_library(checkout, commit):
    """Refuse a linked omnipython checkout that isn't at the commit DEPENDENCIES.lock
    pins: its packages would be frozen into the firmware without a word."""
    head = git_out(checkout, "rev-parse", "HEAD")
    if head != commit:
        die(f"the omnipython checkout {checkout.resolve()} is at {head or '(no git commit)'}, but "
            f"{pins.LOCK} pins {LIBRARY} at {commit}. Check out the pinned commit there, or pass "
            f"--allow-unpinned-omnipython to freeze this checkout's packages anyway.")
    if git_out(checkout, "status", "--porcelain", "--untracked-files=no"):
        say(f"warning: the omnipython checkout {checkout.resolve()} has uncommitted changes; "
            f"they are frozen into the firmware")


def library_checkout(ws, allow_unpinned=False):
    """modules/.omnipython-lib: the library repository, at its DEPENDENCIES.lock commit
    (or the workspace's own checkout of it, when that is at the same commit or
    allow_unpinned says to take it whatever commit it is on)."""
    url, commit = pin(LIBRARY)[1:3]
    dest = MODULES_DIR / f".{LIBRARY}"
    if dest.is_symlink():
        if (dest / "tools" / "libbuild.py").is_file():
            if not allow_unpinned:
                require_pinned_library(dest, commit)
            return dest
        dest.unlink()
    elif dest.is_dir():
        if git_out(dest, "rev-parse", "HEAD") == commit:
            return dest
        say(f"{dest} is not at {pins.LOCK}'s {commit[:12]}; fetching it again")
        shutil.rmtree(dest)
    # A checkout folder may carry the library's name or the repository's.
    ws = sibling_trees(ws)
    for sibling in ((ws / LIBRARY, ws / "omnipython", ws / "pydevices") if ws else ()):
        if (sibling / "tools" / "libbuild.py").is_file():
            if not allow_unpinned:
                require_pinned_library(sibling, commit)
            link(dest, sibling)
            return dest
    clone_at(url, commit, dest, source=local_source(LIBRARY, url))
    return dest


class Library:
    """The library tree, assembled the first time a build asks for it."""

    def __init__(self, ws, siblings=False, checkout=None, sources=(), allow_unpinned=False):
        self.ws = ws
        self.allow_unpinned = allow_unpinned
        self.siblings = siblings
        # --library-checkout and --library-source: a build of other refs than
        # the pins, such as the all-apps browser build of an apps commit.
        self.checkout = checkout
        self.sources = list(sources)
        self.source = None
        self.tree = None

    def build(self):
        if self.tree is None:
            if self.checkout:
                self.source = Path(self.checkout).expanduser().resolve()
                if not (self.source / "tools" / "libbuild.py").is_file():
                    die(f"--library-checkout: {self.source} has no tools/libbuild.py; it isn't an {LIBRARY} checkout")
            else:
                self.source = library_checkout(self.ws, self.allow_unpinned)
            out = DEPS / LIBRARY
            DEPS.mkdir(exist_ok=True)
            say(f"assembling the {LIBRARY} tree from {self.source.resolve()}")
            sources = []
            for name, sibling in self.sibling_sources():
                say(f"  {name} from the sibling checkout {sibling}, not its pinned tag")
                sources += ["--source", f"{name}={sibling}"]
            for item in self.sources:
                name, _, path = item.partition("=")
                if not name or not path:
                    die(f"--library-source takes NAME=PATH, not {item!r}")
                say(f"  {name} from {path}, not its pinned tag")
                sources += ["--source", f"{name}={Path(path).expanduser().resolve()}"]
            r = subprocess.run(
                [sys.executable, str(self.source / "tools" / "libbuild.py"), "build", "--tree-only",
                 "--root", str(self.source), "--out", str(out), "--cache", str(DEPS / f"{LIBRARY}-sources"),
                 "--library-name", LIBRARY, *sources], text=True, capture_output=True)
            if r.returncode != 0:
                die(f"{self.source / 'tools' / 'libbuild.py'} failed:\n{r.stdout}{r.stderr}")
            self.tree = out / "library"
        return self.tree

    def sibling_sources(self):
        """[(package, checkout)] for each package the library's lib-lock.json pins
        from another repository that the workspace has a checkout of; empty unless
        --library-siblings asked for them, so the pinned tags are what freezes."""
        if not self.ws or not self.siblings:
            return []
        try:
            pinned = json.loads((self.source / "lib-lock.json").read_text())["pinned"]
        except (OSError, ValueError, KeyError):
            return []
        out = []
        for name, row in sorted(pinned.items()):
            sibling = self.ws / row["repository"].rsplit("/", 1)[-1]
            if (sibling / "lib" / name).is_dir():
                out.append((name, sibling))
        return out

    def names(self):
        """Every package in the tree."""
        return {p.name for p in self.build().iterdir() if (p / "manifest.py").is_file()}


def uses_library(module_dirs, manifest):
    """Whether this build's manifests ask for the library: a module's, a path
    module's, or the variant's own. They say so by naming it."""
    files = [d / "manifest.py" for d in module_dirs] + [manifest]
    return any(f.is_file() and LIBRARY in f.read_text() for f in files)


# ESP-IDF, and the 6.1 the ESP32-S31 builds on.
ESP_IDFS = ("esp-idf", "esp-idf6")


def dep_version(name, path):
    """The version a toolchain checkout actually is, read the way it records it."""
    if name in ESP_IDFS:
        # ESP-IDF's own record of its version, which needs no git tags.
        f = path / "tools" / "cmake" / "version.cmake"
        nums = dict(re.findall(r"set\(IDF_VERSION_(MAJOR|MINOR|PATCH) (\d+)\)", f.read_text())) if f.exists() else {}
        if len(nums) == 3:
            return "v{MAJOR}.{MINOR}.{PATCH}".format(**nums)
        return git_out(path, "describe", "--tags", "--exact-match")
    if name == "emsdk":
        f = path / "upstream" / "emscripten" / "emscripten-version.txt"
        return f.read_text().strip().strip('"') if f.exists() else ""
    if name == "circuitpython":
        # The tag the checkout is exactly at; CircuitPython's own build reads
        # its version the same way, from git describe.
        return git_out(path, "describe", "--tags", "--exact-match")
    if name in CP_ESP_IDF_COMPONENT_DEPS:
        # An ESP-IDF component's own manifest says its version.
        f = path / "idf_component.yml"
        m = re.search(r"^version:\s*['\"]?([^'\"\s]+)", f.read_text(), re.M) if f.exists() else None
        return m.group(1) if m else ""
    if name == "SDL2":
        h = path / "x86_64-w64-mingw32" / "include" / "SDL2" / "SDL_version.h"
        if not h.exists():
            return ""
        nums = dict(re.findall(r"#define SDL_(MAJOR_VERSION|MINOR_VERSION|PATCHLEVEL)\s+(\d+)", h.read_text()))
        return "{MAJOR_VERSION}.{MINOR_VERSION}.{PATCHLEVEL}".format(**nums)
    return ""


def ensure_dep(name, ws):
    """Fetch (or link) one toolchain and refuse if it isn't the locked version:
    the tag a checkout is pinned by, or a download's version."""
    p = pin(name)
    url, version = p.url, p.tag or p.ref
    dest = DEPS / name
    linked = None
    if not (dest.exists() or dest.is_symlink()):
        given = local_source(name, git=False)
        if ws and (ws / name).is_dir() and not (given and linked_worktree()):
            link(dest, ws / name)
        elif given:
            linked = given
            link(dest, linked)
        elif name in ESP_IDFS:
            clone_at(url, version, dest, recursive=True, commit=p.ref)
            idf_install(dest, "all")
        elif name == "emsdk":
            clone_at(url, version, dest, commit=p.ref)
            run([BASH, "-c", f"cd {dest} && ./emsdk install {version} && ./emsdk activate {version}"])
        elif name == "SDL2":
            DEPS.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory() as tmp:
                archive = Path(tmp) / "sdl2.tar.gz"
                say(f"downloading {url}")
                urllib.request.urlretrieve(url, archive)
                with tarfile.open(archive) as t:
                    # Python 3.12 and 3.13 warn, on every build, that 3.14 will
                    # filter archives by default; ask for that filter where it exists.
                    t.extractall(tmp, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
                top = next(p for p in Path(tmp).iterdir() if p.is_dir())
                shutil.move(str(top), str(dest))
        elif url.endswith(".zip"):
            # An ESP-IDF component from Espressif's registry: its files sit at
            # the archive's top level.
            DEPS.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=DEPS) as tmp:
                archive = Path(tmp) / "component.zip"
                say(f"downloading {url}")
                urllib.request.urlretrieve(url, archive)
                with zipfile.ZipFile(archive) as z:
                    z.extractall(Path(tmp) / name)
                shutil.move(str(Path(tmp) / name), str(dest))
    if name in ESP_IDFS and not p.tag:
        have = git_out(dest.resolve(), "rev-parse", "HEAD")
    else:
        have = dep_version(name, dest.resolve())
    # ESP-IDF tags its first release of a minor version v6.1, and records it as 6.1.0.
    if have != version and not (name in ESP_IDFS and have == version + ".0"):
        if linked:
            # Left in place, the link would fail every later build the same way.
            dest.unlink()
            die(f"{linked} is {have or 'unreadable'}, but {pins.LOCK} wants {version}: bring it to {version}, "
                f"or build with a --sources that holds {name} at {version}")
        die(f"deps/{name} is {have or 'unreadable'}, but {pins.LOCK} wants {version}")
    return dest.resolve()


# ---- what you asked for ----------------------------------------------------

def choose(prompt, options, default=None, allow_none=False):
    if not sys.stdin.isatty():
        die(f"{prompt}: not given, and there is no terminal to ask on")
    say(prompt)
    shown = (["(none)"] if allow_none else []) + options
    for i, opt in enumerate(shown, 1):
        mark = "  (default)" if opt == default or (default is None and allow_none and i == 1) else ""
        say(f"  {i:2}. {opt}{mark}")
    answer = input("> ").strip()
    if not answer:
        pick = default if default is not None else ("(none)" if allow_none else None)
    elif answer.isdigit() and 1 <= int(answer) <= len(shown):
        pick = shown[int(answer) - 1]
    elif answer in shown:
        pick = answer
    else:
        die(f"not one of the choices: {answer}")
    if pick is None:
        die("nothing chosen")
    return None if pick == "(none)" else pick


def ports():
    return sorted(p.name for p in (MP / "ports").iterdir() if (p / "Makefile").exists())


def is_board_port(port):
    return (MP / "ports" / port / "boards").is_dir()


def boards(port):
    return sorted(p.name for p in (MP / "ports" / port / "boards").iterdir() if (p / "board.json").exists())


def board_dir(port, board):
    """Return the upstream directory for a board ID."""
    return MP / "ports" / port / "boards" / board


def board_variant_dir(port, board, variant):
    """Ours, variants/<port>/<BOARD>/<VARIANT>/, when it holds a variant file
    (mpconfigvariant.cmake on a CMake port, mpconfigvariant.mk on stm32)."""
    d = VARIANTS_DIR / port / board / variant if board and variant else None
    found = d and any((d / f).exists() for f in ("mpconfigvariant.cmake", "mpconfigvariant.mk"))
    return d if found else None


def variants(port, board):
    if board:
        found = set()
        for f in board_dir(port, board).glob("mpconfigvariant_*.*"):
            found.add(f.stem[len("mpconfigvariant_"):])
        found |= {d.name for d in (VARIANTS_DIR / port / board).glob("*") if board_variant_dir(port, board, d.name)}
        return sorted(found)
    found = {p.name for p in (MP / "ports" / port / "variants").iterdir() if p.is_dir()}
    found |= {p.name for p in (VARIANTS_DIR / port).glob("*") if p.is_dir()}
    return sorted(found)


def our_variant_dir(port, variant):
    if not variant:
        return None
    d = VARIANTS_DIR / port / variant
    return d if d.is_dir() else None


def frozen_manifest(port, board, variant):
    """The manifest a build freezes. A variant of ours, of a port or of a
    board, may carry a manifest.py that includes modules/manifest.py and adds
    what only that variant freezes; every other build freezes
    modules/manifest.py itself."""
    mine = board_variant_dir(port, board, variant) if board else our_variant_dir(port, variant)
    if mine and (mine / "manifest.py").exists():
        return mine / "manifest.py"
    return MODULES_DIR / "manifest.py"


#: What emptying a build folder for a fresh start keeps: its record, and the
#: manifest make was already given.
KEEP_ON_WIPE = ("omnipython-build.json", "frozen-manifest-top.py")


def top_manifest(build, manifest, *, romfs_port=None):
    """See every file and C module from the build's own manifest before recording the firmware."""
    path = build / "frozen-manifest-top.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f'# Generated by build_mp.py.\ninclude("{Path(manifest).as_posix()}")\n'
    if romfs_port:
        keep, optional = {
            "esp32": (("_boot.py", "flashbdev.py", "inisetup.py"), ("_omip_left_out.py",)),
            "rp2": (("_boot.py",), ("_omip_left_out.py", "_boot_fat.py")),
        }[romfs_port]
        text += (f'include("{(MODULES_DIR / "romfs_manifest.py").as_posix()}", '
                 f'keep={keep!r}, keep_if_frozen={optional!r})\n')
    else:
        text += f'include("{(MODULES_DIR / "firmware_info.py").as_posix()}")\n'
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
    return path


def board_manifest(port, board):
    """Upstream's own manifest for the board, if it has one: what the board
    freezes beyond its port (the GIGA's networking bundle, for one).
    modules/manifest.py includes it in place of the port-wide manifest it
    starts from."""
    own = board_dir(port, board) / "manifest.py" if board else None
    return own if own is not None and own.exists() else None


def module_choices():
    return sorted(p.name for p in MODULES_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))


def resolve_modules(spec, library=None, interpreter="micropython", lvgl=None):
    """The comma list as modules/manifest.py will read it (paths made
    absolute), the module directories it amounts to ("all" expanded), which
    the esp32 conventions and the build record need, and the library packages
    it names. A name that is no module of ours but a package of the library is
    required from it; `library` is the Library to ask, built only then.

    `lvgl`, and "all", take omnipython-lvgl's port for `interpreter`, as does a
    path to an omnipython-lvgl checkout; `lvgl` is called for the checkout
    only then, so a build without LVGL fetches none. Without `lvgl`, "all"
    leaves LVGL out and the name `lvgl` is refused."""
    names, dirs, packages = [], [], []
    refuse_old_lvgl_names([Path(s.strip()).name for s in spec.split(",")])

    def lvgl_dir(root=None):
        if root is None:
            if lvgl is None:
                die(f"{LVGL_MODULE}: no {LVGL_REPO} checkout to build it from")
            root = lvgl()
        return lvgl_port(root, interpreter)

    for item in (s.strip() for s in spec.split(",")):
        if not item:
            continue
        if "/" in item or os.sep in item:
            path = Path(item).expanduser().resolve()
            if not path.is_dir():
                die(f"module path does not exist: {item}")
            root = lvgl_root_of(path)
            if root and path != lvgl_dir(root):
                if path != root:
                    die(f"{item} is {LVGL_REPO}'s port for another interpreter; this build takes "
                        f"{lvgl_dir(root)} (or name it {LVGL_MODULE})")
                path = lvgl_dir(root)
            names.append(str(path))
            dirs.append(path)
        elif item == "all":
            names.append("all")
            # modules/all/manifest.py's rule: every module but the opt-in ones.
            dirs += [MODULES_DIR / n for n in module_choices() if n != "all" and not (MODULES_DIR / n / "OPT_IN").is_file()]
            # and LVGL, which modules/all/manifest.py finds through $OMNIPYTHON_LVGL.
            if lvgl is not None:
                dirs.append(lvgl_dir())
        elif item == LVGL_MODULE and not (MODULES_DIR / item).is_dir():
            path = lvgl_dir()
            names.append(str(path))
            dirs.append(path)
        elif (MODULES_DIR / item).is_dir():
            names.append(item)
            dirs.append(MODULES_DIR / item)
        elif library and item in library.names():
            names.append(item)
            packages.append(item)
        else:
            have = module_choices() + [LVGL_MODULE] + (sorted(library.names()) if library else [])
            die(f"no module '{item}' in {MODULES_DIR} (have: {', '.join(sorted(have))})")
    unique = []
    for d in dirs:
        if d.resolve() not in [u.resolve() for u in unique]:
            unique.append(d)
    return ",".join(names), unique, sorted(set(packages))


# Opt-in modules that "all" takes on a desktop port anyway: the flash they cost
# a board is no concern on a computer. tflite is Wake word's.
DESKTOP_ALL = ("tflite",)
DESKTOP_PORTS = ("unix", "windows")


def desktop_all(spec, port):
    """`spec` with DESKTOP_ALL added when it names "all" for a desktop port."""
    items = [s.strip() for s in spec.split(",")]
    if port not in DESKTOP_PORTS or "all" not in items:
        return spec
    return ",".join(items + [m for m in DESKTOP_ALL if m not in items])


def audiodsp_leave_out(port, module_dirs):
    """The audiodsp modules a build leaves out: the Ogg Vorbis decoder on ESP32,
    which has a native file to install instead, unless the build names it."""
    if port == "esp32" and "audiovorbis" not in [d.name for d in module_dirs]:
        return "audiovorbis"
    return ""


def lvgl_in(module_dirs):
    """The omnipython-lvgl checkout a build compiles, or None when it has no LVGL."""
    return next((r for r in (lvgl_root_of(d) for d in module_dirs) if r), None)


def record(dirs, library=None):
    """A row per module (omnipython-lvgl's under its repository's name) and one
    for the omnipython-lib the build's library packages came from: which commit
    went in, and whether it had uncommitted changes."""
    rows = {}
    named = [(module_name(d), d) for d in dirs] + ([(LIBRARY, library)] if library else [])
    for name, d in named:
        real = d.resolve()
        rev = git_out(real, "describe", "--always", "--dirty", "--abbrev=12") or "(not a git checkout)"
        # The commit and whether anything was uncommitted: what a consumer
        # needs to tell later whether the code that went in has moved.
        commit = git_out(real, "rev-parse", "HEAD") or None
        dirty = bool(git_out(real, "status", "--porcelain", "--untracked-files=no")) if commit else None
        # Which uncommitted changes, so the next build can tell an edit from
        # the same edit built again.
        changes = None
        if dirty:
            diff = subprocess.run(["git", "-C", str(real), "diff", "HEAD", "--binary"], capture_output=True).stdout
            changes = hashlib.sha1(diff).hexdigest()[:12]
        rows[name] = {"path": str(real), "revision": rev, "commit": commit, "dirty": dirty,
                                "changes": changes}
        off = off_pin(name, real, commit)
        if off:
            rows[name]["lock"] = off
    return rows


def off_pin(name, real, commit):
    """How a module checkout stands against its DEPENDENCIES.lock pin when it isn't
    at it (and a line saying so), else None. In the workspace a sibling
    checkout wins over the pin, so one left behind builds old code into an
    image named for the current commit; this line is how you find out."""
    p = lock().get(name)
    want = p.ref if p and not p.download else None
    if not want or not commit or commit == want or patched_on(real, want):
        return None

    def git_ok(*a):
        return subprocess.run(["git", "-C", str(real), *a], capture_output=True).returncode == 0

    if not git_ok("cat-file", "-e", want + "^{commit}"):
        where = "not at (the pin isn't fetched here)"
    elif git_ok("merge-base", "--is-ancestor", want, commit):
        where = "ahead of"
    elif git_ok("merge-base", "--is-ancestor", commit, want):
        where = "behind"
    else:
        where = "beside"
    say(f"{name}: building {real} at {commit[:12]}, {where} {pins.LOCK}'s {want[:12]}"
        + ("; git -C " + str(real) + " pull to catch up" if where == "behind" else ""))
    return f"{where} {want[:12]}"


def modules_moved(had, now):
    """What has moved in the modules since a build dir was built: a line per
    module whose commit differs between the build record's module_revisions
    (`had`) and record()'s rows for this build (`now`), or [] when nothing has.

    Only the commit counts. Uncommitted edits to a module rebuild incrementally,
    the way make and ninja already handle them: wiping on each edit would make
    every change to a sibling module a full esp32 rebuild.

    make alone doesn't catch a moved module. Its C side can change the qstr
    pool, and the frozen content and qstr headers generated against the old
    pool are reused (frozen_content.c redeclares MP_QSTR_port, ...); a .py
    file it no longer has stays frozen. A record from before module_revisions were kept can't say, so it counts
    as moved."""
    if had is None:
        return ["the build record doesn't name its modules' commits"]

    def at(row):
        return row["commit"][:12] if row.get("commit") else "(not a git checkout)"

    moved = []
    for name, row in now.items():
        old = had.get(name)
        if old is None:
            moved.append(f"{name}: not in the build record")
        elif old.get("commit") != row.get("commit"):
            moved.append(f"{name} was at {at(old)}, now {at(row)}")
    return moved


def foreign_sources(build, roots):
    """Objects a make build compiled from outside the module they belong to:
    (dependency file, source) for each, or [] when every one came from its
    own module.

    make ports name a module's sources <module>/<file>.c and find them through
    vpath, in the parent directories of the build's modules. When modules come
    from different places, a directory of the module's name beside another
    module's parent (an older checkout of it, say) can be searched first, and
    its copy is compiled, silently. Our py.mk patch searches each module's own
    directory first; this reads what the compiler was actually handed, from
    each object's dependency file (BUILD/<module>/<file>.P, whose first rule
    names the source first), so it catches the next way it goes wrong too.

    `roots` are the build's module directories (and anything else the build
    is meant to compile from, such as omnipython-lvgl's root): a source counts as its
    module's when the directory it was found under is inside one of them. A
    source inside the build directory was generated there and always counts.
    CMake ports name sources by absolute path and write no .P files."""
    roots = [Path(os.path.realpath(r)) for r in roots]
    here = Path(os.path.realpath(build))
    found = []
    for dep in sorted(Path(build).rglob("*.P")):
        rel = dep.relative_to(build).with_suffix("").as_posix()
        if "/" not in rel:
            continue  # the port's own files, built at the top of BUILD
        rule = []
        try:
            with open(dep, errors="replace") as f:
                for line in f:
                    rule.append(line.rstrip("\r\n").rstrip("\\"))
                    if not line.rstrip("\r\n").endswith("\\"):
                        break
        except OSError:
            continue
        _, colon, deps = " ".join(rule).partition(": ")
        if not colon or not deps.split():
            continue
        src = deps.split()[0].replace("\\", "/")
        stem = src.rpartition(".")[0]
        # Found through vpath as <module>/<file>, the source ends with the
        # object's path under BUILD. One relative to the port (../../py/gc.c)
        # or absolute all the way (BUILD/home/...) was never searched for.
        absolute = src.startswith("/") or re.match(r"[A-Za-z]:/", src)
        if not absolute or not stem.endswith("/" + rel) or stem == "/" + rel:
            continue
        # A source the build generated in its own directory belongs to it:
        # stm32's OpenAMP copies libmetal's sources into BUILD/openamp/.
        if here in Path(os.path.realpath(src)).parents:
            continue
        module = rel.split("/", 1)[0]
        found_in = Path(os.path.realpath(stem[: -len(rel)] + module))
        if not any(found_in == r or r in found_in.parents for r in roots):
            found.append((dep, src))
    return found


# ---- esp32: the generated board directory, the fragments, autosize --------

def lock_beside(path):
    """One build at a time in a checkout: held until this process exits."""
    lock = open(path.parent / f".{path.name}-build.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        say(f"waiting for another build to release {lock.name}")
        fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def shared_venv(installs):
    """A venv in --cache-dir with these (requirements, constraints or None)
    installed, shared by every tree whose builds ask for the same ones.

    Its name is a hash of the Python and the files, so different requirements
    get a venv of their own, and one is never changed once it is complete. It
    is built where it stays, under a lock, with the stamp written last: a venv
    can't be moved after it is made (its scripts name its path), so a
    concurrent build waits for the lock instead of seeing half of one."""
    key = hashlib.sha256(sys.version.encode())
    for reqs, constraints in installs:
        key.update(reqs.read_bytes() + b"\0" + (constraints.read_bytes() if constraints else b"") + b"\0")
    venv = VENV_CACHE / f"circuitpython-venv-{key.hexdigest()[:16]}"
    done = venv / ".complete"
    if done.exists():
        return venv
    VENV_CACHE.mkdir(parents=True, exist_ok=True)
    with lock_beside(venv):
        if not done.exists():
            say(f"setting up {venv} with {', '.join(str(r.name) for r, _ in installs)}, for every build that needs them")
            run([sys.executable, "-m", "venv", "--clear", str(venv)])
            for reqs, constraints in installs:
                run([str(venv / "bin" / "python"), "-m", "pip", "install", "-q", "-r", str(reqs)]
                    + (["-c", str(constraints)] if constraints else []))
            done.write_text("".join(f"{r}\n" for r, _ in installs))
    return venv


def module_name(d):
    """A module's own name: its modules/ entry, or for a path the repository
    it is a checkout of. A worktree's directory is named for its branch, so
    two modules from worktrees called alike would otherwise share a name."""
    real = d.resolve()
    if d.parent == MODULES_DIR:
        return d.name
    if lvgl_root_of(real):
        return LVGL_REPO
    top = git_out(real, "rev-parse", "--show-toplevel")
    common = git_out(real, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if top and Path(top).resolve() == real and Path(common).name == ".git":
        return Path(common).parent.name
    return real.name


def build_dir_for(build, want, clean, revisions):
    """The build dir for a target, emptied first if it was built with
    something other than `want` (another module set, flash size, ...) or
    with its modules at other commits than `revisions`, record()'s rows."""
    rec_path = build / "omnipython-build.json"
    if clean and build.exists():
        shutil.rmtree(build)
        say(f"--clean: removed {build}")
    if rec_path.exists():
        had = json.loads(rec_path.read_text())
        if {k: had.get(k) for k in want} != want:
            shutil.rmtree(build)
            flash = f" (flash {had.get('flash')})" if "flash" in want else ""
            args = ("" if "make_args" not in want else " (make arguments not recorded)" if "make_args" not in had
                    else f" (make {' '.join(had['make_args']) or 'with no arguments'})")
            say(f"{build} was built with {had.get('modules')!r} {had.get('module_set') or ''}{flash}{args}; "
                f"wiped, building {want['modules']!r} {want['module_set']}"
                + (f" (make {' '.join(want['make_args']) or 'with no arguments'})" if args else ""))
        elif moved := modules_moved(had.get("module_revisions"), revisions):
            shutil.rmtree(build)
            say(f"{build} was built from modules that have moved since; wiped:\n" + "\n".join("  " + m for m in moved))
    elif build.exists() and any(build.iterdir()):
        # Something built here without a record: nobody can say with what.
        shutil.rmtree(build)
        say(f"{build} has no build record; wiped")
    build.mkdir(parents=True, exist_ok=True)
    # Written before the build, so a build that fails still says what it was
    # built with, and the next one with a different set wipes it.
    rec_path.write_text(json.dumps(dict(want, complete=False, module_revisions=revisions), indent=1) + "\n")
    return rec_path


# ---- the build -------------------------------------------------------------

def failure_hint(port, log_text):
    """One line naming the fix for a build failure we recognise, or None."""
    if port == "windows" and os.name != "nt" and "LT_SYS_SYMBOL_USCORE" in log_text:
        # libffi's autoreconf, without libltdl's m4 macros.
        return "libffi's autoreconf can't find libltdl's macros: install libltdl-dev (Debian, Ubuntu), then build again"
    return None


EXAMPLES = """examples:
  ./build_mp.py                       asks for port, board, variant and modules
  ./build_mp.py --port unix --variant omnipython --modules all
  ./build_mp.py --port windows --variant omnipython --modules all
  ./build_mp.py --port esp32 --board ESP32_GENERIC_S3 --variant SPIRAM_OCT \\
      --flash 8MB --modules all
  ./build_mp.py --port rp2 --board RPI_PICO2 --modules displayif,pygraphics

Output lands in builds/<port>/[<board>/]<variant>/. Arguments it doesn't
recognise go to make (-j4, V=1). The guide: docs/newcomers.md."""


# omnipython-lib's tools/libbuild.py reads TOML with tomllib (Python 3.11), and
# the sparse fetches use `git sparse-checkout init --cone` (git 2.25).
MIN_PYTHON = (3, 11)
MIN_GIT = (2, 25)


def check_host_tools():
    if sys.version_info < MIN_PYTHON:
        die(f"needs Python {'.'.join(map(str, MIN_PYTHON))} or newer; this is {sys.version.split()[0]}"
            f" ({sys.executable})")
    try:
        out = subprocess.run(["git", "--version"], text=True, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        die(f"needs git {'.'.join(map(str, MIN_GIT))} or newer on PATH: {e}")
    m = re.search(r"(\d+)\.(\d+)", out)
    if not m:
        die(f"could not read git's version from {out.strip()!r}")
    if tuple(map(int, m.groups())) < MIN_GIT:
        die(f"needs git {'.'.join(map(str, MIN_GIT))} or newer; this is {out.strip()}")


def main():
    global MP, LOCAL_SOURCES, VENV_CACHE
    ap = argparse.ArgumentParser(prog="build_mp.py", description=__doc__.split("\n\n")[0], allow_abbrev=False,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EXAMPLES)
    ap.add_argument("--interpreter", choices=("micropython", "circuitpython"), default="micropython",
                    help="circuitpython: CircuitPython-compatible firmware, from CircuitPython's own ports and boards")
    ap.add_argument("--port")
    ap.add_argument("--board")
    ap.add_argument("--variant")
    ap.add_argument("--modules", help='comma list: short names, full paths, or "all"')
    ap.add_argument("--flash", help="esp32 flash size, e.g. 16MB")
    ap.add_argument("--no-autosize", action="store_true", help="refuse instead of growing the firmware's flash: esp32's app partition, rp2's firmware over its "
                    "filesystem, the Arduino GIGA's over its M4 core's flash")
    ap.add_argument("--keep-fs", metavar="SIZE", help="rp2 and esp32: build beside the filesystem a board already has, its size in bytes or KB "
                    "(576K), and refuse instead of moving it when the firmware doesn't fit")
    ap.add_argument("--rp2-romfs", action="store_true",
                    help="rp2: run Python libraries from ROMFS, with the filesystem fixed by --keep-fs")
    ap.add_argument("--coredump", action="store_true",
                    help="esp32: a troubleshooting build that writes a core dump to flash on a crash (standard builds don't)")
    ap.add_argument("--clean", action="store_true", help="delete this target's build dir first")
    ap.add_argument("--library-siblings", action="store_true",
                    help="in a workspace, freeze the omnipython-lib packages that come from other repositories "
                    "(audioinstruments, audioeffects, pygraphics...) from their sibling checkouts, whatever commit "
                    "those are on, instead of the tags lib-lock.json pins")
    ap.add_argument("--library-checkout", metavar="PATH",
                    help="build the omnipython-lib tree from this checkout of the omnipython repository, "
                    "whatever commit it is on, instead of the one DEPENDENCIES.lock pins")
    ap.add_argument("--allow-unpinned-omnipython", action="store_true",
                    help="in a workspace, freeze the omnipython checkout beside this one even when it is not at the "
                    "commit DEPENDENCIES.lock pins; without it the build stops and names both commits")
    ap.add_argument("--library-source", action="append", default=[], metavar="NAME=PATH",
                    help="freeze a package the library pins from another repository (applibs, audioinstruments...) "
                    "from this checkout instead of its lib-lock.json tag; repeat for more")
    ap.add_argument("--sources", action="append", default=[], metavar="DIR",
                    help="a directory of checkouts named as DEPENDENCIES.lock names them (micropython, emsdk, esp-idf...): "
                    "seed pinned clones from local objects and fetch missing objects upstream. A linked Git worktree "
                    "always clones MicroPython and with this option also clones modules, LVGL and the library. "
                    "The main checkout keeps using siblings. Existing links take precedence. "
                    "Toolchains at the locked version are linked. Repeat for more "
                    "(default: SOURCES_DIR, a list like PATH)")
    ap.add_argument("--venv-cache", metavar="DIR",
                    help="keep CircuitPython's build venvs here, shared by every tree that needs the same requirements, "
                    "instead of one in each tree's deps/ (default: VENV_CACHE_DIR)")
    args, make_extra = ap.parse_known_args()
    check_host_tools()
    for d in args.sources or [d for d in os.environ.get("SOURCES_DIR", "").split(os.pathsep) if d]:
        path = Path(d).expanduser().resolve()
        if not path.is_dir():
            die(f"--sources: {d} is not a directory")
        LOCAL_SOURCES.append(path)
    cache = args.venv_cache or os.environ.get("VENV_CACHE_DIR")
    VENV_CACHE = Path(cache).expanduser().resolve() if cache else None
    if args.rp2_romfs and args.interpreter != "micropython":
        die("--rp2-romfs is for MicroPython on rp2")
    if args.coredump and args.interpreter != "micropython":
        die("--coredump is for MicroPython on esp32")

    msys2 = windows_toolchain() if os.name == "nt" else None
    if msys2:
        say(f"using MSYS2 at {msys2}")
    ws = workspace()
    if args.interpreter == "circuitpython":
        return build_circuitpython(args, make_extra, ws)
    return build_micropython(args, make_extra, ws, msys2)


# Interpreter steps share these globals with the public build module. Existing
# callers patch them through build_mp, and both entry points must see the same state.
_build_doc = __doc__
for _interpreter_file in ("build_micropython.py", "build_circuitpython.py"):
    _path = REPO / _interpreter_file
    exec(compile(_path.read_bytes(), str(_path), "exec"), globals())
__doc__ = _build_doc
del _build_doc


if __name__ == "__main__":
    main()
