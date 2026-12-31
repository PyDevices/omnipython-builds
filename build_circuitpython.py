# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build CircuitPython firmware with the shared build helpers."""

# ---- CircuitPython: the second interpreter ---------------------------------

CP = DEPS / "circuitpython"
CP_VENV = DEPS / "circuitpython-venv"
# Ours, laid onto that checkout before a build: patches to CircuitPython's
# source, and board definitions CircuitPython doesn't have.
CP_PATCHES = REPO / "patches" / "circuitpython"
CP_BOARDS = REPO / "boards" / "circuitpython"
# ESP-IDF components a module needs on CircuitPython's espressif port that
# ESP-IDF doesn't ship. MicroPython's esp32 build gets them from Espressif's
# component manager; CircuitPython builds with it off, so they are pinned in
# DEPENDENCIES.lock, fetched into deps/, and handed to make as
# USER_ESP_IDF_COMPONENT_DIRS (one of our CircuitPython patches).
CP_ESP_IDF_COMPONENTS = {"cameraio": ("esp_cam_sensor", "esp_sccb_intf", "cmake_utilities"),
                         "h264enc": ("esp_h264",),
                         "usbhost": ("usb",)}
CP_ESP_IDF_COMPONENT_DEPS = {n for names in CP_ESP_IDF_COMPONENTS.values() for n in names}


def ensure_circuitpython():
    """deps/circuitpython at its DEPENDENCIES.lock tag, and a venv with its build tools.

    Always a checkout of our own, never a link to a sibling circuitpython/: a
    sibling is at whatever version its owner needs, and may carry other
    repositories' patches. Only the submodules a target needs are fetched,
    by CircuitPython's own tools/ci_fetch_deps.py, at build time."""
    global CP_VENV
    p = pin("circuitpython")
    url, version = p.url, p.tag
    source = local_source("circuitpython", url)
    if not CP.exists():
        DEPS.mkdir(exist_ok=True)
        clone_at(url, version, CP, commit=p.ref, source=source)
    elif source:
        use_local_submodules(CP, source)
    have = dep_version("circuitpython", CP)
    if have != version:
        die(f"deps/circuitpython is {have or 'not at a tag'}, but {pins.LOCK} wants {version}")
    # The short BUILD= links (below) are symlinks, which CircuitPython's
    # .gitignore (build-*/, directories only) doesn't cover; without this the
    # checkout reads as modified to anything that asks git.
    exclude = CP / ".git" / "info" / "exclude"
    excluded = exclude.read_text() if exclude.exists() else ""
    if (CP / ".git").is_dir() and "ports/*/build-*" not in excluded:
        exclude.parent.mkdir(exist_ok=True)
        with open(exclude, "a") as f:
            f.write("\n# build_mp.py's BUILD= links\nports/*/build-*\n")
    # CircuitPython's make runs python3 from PATH and needs its dev requirements
    # (cascadetoml, jinja2, typer, ...). The venv is redone when they change.
    reqs = CP / "requirements-dev.txt"
    stamp = CP_VENV / "requirements-dev.txt"
    if VENV_CACHE:
        CP_VENV = shared_venv([(reqs, None)])
    elif not (stamp.exists() and stamp.read_text() == reqs.read_text()):
        say(f"setting up {CP_VENV.relative_to(REPO)} with CircuitPython's requirements-dev.txt")
        run([sys.executable, "-m", "venv", "--clear", str(CP_VENV)])
        run([str(CP_VENV / "bin" / "pip"), "install", "-q", "-r", str(reqs)])
        shutil.copy(reqs, stamp)
    return CP


def prepare_circuitpython(cp):
    """Apply patches/circuitpython/ and link boards/circuitpython/<port>/<board>
    into the checkout, once each. The checkout is always our own (see
    ensure_circuitpython), so changing it changes nobody else's tree. Returns
    the patch names, for the build record."""
    series = sorted(CP_PATCHES.glob("*.patch"))
    digest = hashlib.sha256(b"".join(p.name.encode() + b"\0" + p.read_bytes() for p in series)).hexdigest()
    stamp = Path(git_out(cp, "rev-parse", "--path-format=absolute", "--git-path", "pydevices-patches"))
    if not (stamp.is_file() and stamp.read_text().strip() == digest):
        # A patch that a later one changes no longer reverses on its own, so
        # checking one at a time can't tell what a checkout already has. Take
        # the series off from the top, each patch that's on, then put it all
        # back and record which series that was.
        for patch in reversed(series):
            if subprocess.run(["git", "-C", str(cp), "apply", "--reverse", "--check", str(patch)],
                              capture_output=True).returncode == 0:
                run(["git", "-C", str(cp), "apply", "--reverse", str(patch)])
        for patch in series:
            if subprocess.run(["git", "-C", str(cp), "apply", str(patch)]).returncode != 0:
                die(f"{patch.relative_to(REPO)} does not apply to deps/circuitpython")
            say(f"applied {patch.relative_to(REPO)}")
        stamp.write_text(digest + "\n")
    applied = [p.name for p in series]
    for ours in sorted(p for p in CP_BOARDS.glob("*/*") if (p / "mpconfigboard.mk").is_file()):
        dest = cp / "ports" / ours.parent.name / "boards" / ours.name
        if dest.is_symlink():
            if dest.resolve() == ours.resolve():
                continue
            dest.unlink()
        elif dest.exists():
            die(f"CircuitPython already has a board called {ours.name}; rename ours")
        dest.symlink_to(ours, target_is_directory=True)
    return applied


def cp_ports():
    # zephyr-cp builds through west and never reads USER_C_MODULES.
    return sorted(p.name for p in (CP / "ports").iterdir() if (p / "Makefile").exists() and p.name != "zephyr-cp")


def cp_boards(port):
    d = CP / "ports" / port / "boards"
    return sorted(p.parent.name for p in d.glob("*/mpconfigboard.mk")) if d.is_dir() else []


def cp_variants(port):
    d = CP / "ports" / port / "variants"
    return sorted(p.name for p in d.iterdir() if (p / "mpconfigvariant.mk").exists()) if d.is_dir() else []


#: A module that doesn't build on CircuitPython yet has a file of this name in
#: its directory, whose first line says why. A CircuitPython build leaves it out
#: with that line, whether it was named or came with "all"; deleting the file is
#: all it takes for the next build to carry it, and from then on a failure to
#: build is the build's failure.
MP_ONLY_FILE = "MICROPYTHON_ONLY"


def cp_skip_reason(d, port):
    """Why a CircuitPython build for `port` leaves module `d` out, or None when
    it builds it: the module's MICROPYTHON_ONLY file, or the port building in a
    module of that name itself (CIRCUITPY_<NAME> = 1 in its mpconfigport.mk,
    as unix and windows do for ulab)."""
    flag = d.resolve() / MP_ONLY_FILE
    if flag.is_file():
        why = next((line.strip() for line in flag.read_text().splitlines() if line.strip()), "")
        return why or f"{flag} says it is MicroPython only"
    name = module_name(d)
    mk = CP / "ports" / port / "mpconfigport.mk"
    if mk.is_file() and re.search(rf"^\s*CIRCUITPY_{re.escape(name.upper())}\s*\??=\s*1\s*$",
                                  mk.read_text(), re.M):
        return f"CircuitPython's {port} port builds in its own {name}"
    return None


def cp_supported(module_dirs, port):
    """`module_dirs` less those cp_skip_reason() leaves out, with a line for each."""
    keep = []
    for d in module_dirs:
        why = cp_skip_reason(d, port)
        if why:
            say(f"{module_name(d)}: left out of this CircuitPython build: {why}")
        else:
            keep.append(d)
    return keep


def cp_frozen_manifest_dir(d: Path, *, report_skip: bool = False) -> bool:
    """Whether this module has a manifest without the unsupported c_module() directive."""
    manifest = d.resolve() / "manifest.py"
    if not manifest.is_file():
        return False
    tree = ast.parse(manifest.read_bytes(), filename=str(manifest))
    calls_c_module = any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "c_module"
        for node in ast.walk(tree)
    )
    if calls_c_module and report_skip:
        say(f"{manifest}: skipped for CircuitPython freezing because it calls c_module()")
    return not calls_c_module


def cp_board_frozen_dirs(cp, port, board):
    """The directories a CircuitPython board freezes with FROZEN_MPY_DIRS in
    its mpconfigboard.mk. Setting FROZEN_MANIFEST on the make line beats the
    board's own generated manifest, so a build with a manifest of ours freezes
    these itself."""
    mk = cp / "ports" / port / "boards" / board / "mpconfigboard.mk"
    dirs = []
    for line in mk.read_text().splitlines() if mk.is_file() else []:
        m = re.match(r"\s*FROZEN_MPY_DIRS\s*\+?=\s*([^#]*)", line)
        for word in (m.group(1).split() if m else []):
            word = word.replace("$(TOP)", str(cp))
            if "$(" in word:
                die(f"{mk} freezes {word}: build_mp.py reads only $(TOP) paths in FROZEN_MPY_DIRS")
            dirs.append(word)
    return dirs


# CircuitPython's asyncio and the clock it runs on. A build that freezes our
# Python freezes these too, because bledev, applibs and the rest `import asyncio`
# and no CircuitPython board freezes one of its own by default. The pair come
# from CircuitPython's frozen/ submodules, the way a board's FROZEN_MPY_DIRS
# would name them.
CP_FROZEN_LIBRARIES = ("Adafruit_CircuitPython_asyncio", "Adafruit_CircuitPython_Ticks")


def cp_frozen_library_dirs(cp, board_dirs):
    """CP_FROZEN_LIBRARIES' directories, less any the board already freezes."""
    have = {Path(d).name for d in board_dirs}
    return [str(cp / "frozen" / n) for n in CP_FROZEN_LIBRARIES if n not in have]


def ensure_cp_frozen_libraries(cp):
    """Check out CP_FROZEN_LIBRARIES (shallow, with tags: their __version__ is
    made from `git describe`), as ci_fetch_deps.py does for the boards that name them,
    and the semver tool the preprocessing imports, which it fetches only later."""
    if not any((cp / "tools" / "python-semver").glob("semver*")):
        run(["git", "submodule", "update", "--init", "--depth", "1", "tools/python-semver"], cwd=cp,
            stdout=subprocess.DEVNULL)
    for name in CP_FROZEN_LIBRARIES:
        sub = f"frozen/{name}"
        if not any((cp / sub).glob("*.py")) and not (cp / sub / "asyncio").is_dir():
            run(["git", "submodule", "update", "--init", "--depth", "1", sub], cwd=cp, stdout=subprocess.DEVNULL)
        if not git_out(cp / sub, "describe", "--tags", "--exact-match"):
            run(["git", "fetch", "--tags", "--depth", "1"], cwd=cp / sub, stdout=subprocess.DEVNULL)


def cp_frozen_libraries_record(cp, board_dirs):
    """name and version of each library cp_frozen_manifest froze, for the build record."""
    out = []
    for d in cp_frozen_library_dirs(cp, board_dirs):
        version = git_out(d, "describe", "--tags", "--exact-match") or git_out(d, "describe", "--tags", "--always")
        out.append(f"{Path(d).name} {version}")
    return out


def cp_frozen_manifest(cp, port, board, variant, module_dirs, library_packages, build, library):
    """The FROZEN_MANIFEST of a CircuitPython build: the port's own base (the
    unix coverage variant's manifest), the board's FROZEN_MPY_DIRS content, the
    Python of the modules named (palettes, pdwidgets, omnipython-lvgl's
    fs_driver, ...), the library packages named, and firmware_info, which every
    image carries. Returns (manifest path, make arguments)."""
    manifests = [d for d in module_dirs if cp_frozen_manifest_dir(d, report_skip=True)]
    lines = ["# Generated by build_mp.py: what this CircuitPython build freezes."]
    extra = []
    base = cp / "ports" / port / "variants" / (variant or "coverage") / "manifest.py"
    if not board and base.is_file():
        lines.append(f'include("{base.as_posix()}")')
    board_dirs = cp_board_frozen_dirs(cp, port, board) if board else []
    # asyncio and adafruit_ticks come with our Python, which needs them; a build
    # that freezes none of ours freezes only firmware_info besides the board's.
    ours = manifests or library_packages
    frozen_dirs = board_dirs + (cp_frozen_library_dirs(cp, board_dirs) if ours else [])
    if frozen_dirs:
        ensure_cp_frozen_libraries(cp)
        # What circuitpy_mpconfig.mk does with FROZEN_MPY_DIRS when it makes the
        # manifest itself.
        out = build / "frozen_mpy_board"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        run([sys.executable, str(cp / "tools" / "preprocess_frozen_modules.py"), "-o", str(out), *frozen_dirs],
            env=dict(os.environ, PYTHONPATH=str(cp / "tools" / "python-semver")), stdout=subprocess.DEVNULL)
        for f in sorted(out.rglob("*.py")):
            lines.append(f'freeze_as_mpy("{out.as_posix()}", "{f.relative_to(out).as_posix()}")')
    if board_dirs:
        extra.append("FROZEN_MPY_DIRS=")
    if library_packages or any(LIBRARY in (d / "manifest.py").read_text() for d in manifests):
        lines.append(f'include("{(MODULES_DIR / "library.py").as_posix()}")')
    for d in manifests:
        lines.append(f'include("{d.resolve().as_posix()}")')
    for name in library_packages:
        lines.append(f'require("{name}", library="{LIBRARY}", opt=3)')
    # Last, as it reads what everything above froze.
    lines.append(f'include("{(MODULES_DIR / "firmware_info.py").as_posix()}")')
    manifest = build / "frozen-manifest.py"
    manifest.write_text("\n".join(lines) + "\n")
    return manifest, [f"FROZEN_MANIFEST={manifest.as_posix()}", *extra]


def cp_user_c_modules(module_dirs, link_dir):
    """The directory holding each module's micropython.mk, for USER_C_MODULES.

    CircuitPython's py/py.mk carries MicroPython 1.29's USER_C_MODULES block,
    so the micropython.mk our MicroPython builds use is the one it reads.
    A module without C is Python only: cp_frozen_manifest() freezes its
    manifest.py.

    Each is given to make through a link named for the module, in link_dir:
    py.mk puts a module's objects under BUILD/<its directory's name>/, so two
    worktrees both called cp-phase1 would build into one place."""
    found_dirs = []
    for d in module_dirs:
        real = d.resolve()
        found = next((c for c in (real, real / "code") if (c / "micropython.mk").is_file()), None)
        if not found:
            if cp_frozen_manifest_dir(d):
                continue  # Python only: frozen through cp_frozen_manifest()
            die(f"module '{d.name}' has no micropython.mk and no manifest.py that freezes Python for CircuitPython: "
                "it builds through CMake, for MicroPython's esp32 port, and CircuitPython's make ports can't take it yet "
                "(docs/build-plan.md lists which modules build there)")
        found_dirs.append((module_name(d), found))
    names = [n for n, _ in found_dirs]
    if len(set(names)) != len(names):
        die(f"two modules with one name: {', '.join(sorted(n for n in names if names.count(n) > 1))}")
    if link_dir.exists():
        shutil.rmtree(link_dir)
    link_dir.mkdir(parents=True)
    dirs = []
    for name, found in found_dirs:
        (link_dir / name).symlink_to(found, target_is_directory=True)
        dirs.append(link_dir / name)
    return dirs


def cp_espressif_env(port_dir, board):
    """What CircuitPython's espressif port needs before make: its ESP-IDF's
    submodules, compilers and Python packages. Returns the shell prefix that
    puts them on the path, with our venv still first.

    CircuitPython carries its own ESP-IDF (ports/espressif/esp-idf, fetched by
    ci_fetch_deps.py with the board's other submodules). Left alone, ESP-IDF's
    CMake initialises that tree's own submodules with their whole history, and
    esp32-wifi-lib alone is gigabytes; a shallow update first takes under a
    minute. The compilers go where every ESP-IDF puts them (~/.espressif, or
    IDF_TOOLS_PATH), shared with any other ESP-IDF of the same version. ESP-IDF's
    Python packages go into our CircuitPython venv, pinned by the constraints
    file its install.sh fetched, so nothing else's Python environment changes."""
    global CP_VENV
    idf = port_dir / "esp-idf"
    mk = (port_dir / "boards" / board / "mpconfigboard.mk").read_text()
    target = re.search(r"^IDF_TARGET\s*=\s*(\S+)", mk, re.M)
    if not target:
        die(f"{board}'s mpconfigboard.mk names no IDF_TARGET")
    run(["git", "-C", str(idf), "submodule", "update", "--init", "--depth", "1", "--recursive", "-q"])
    idf_install(idf, target.group(1), stdout=subprocess.DEVNULL)
    version = (idf / "tools" / "cmake" / "version.cmake").read_text()
    major, minor = (re.search(rf"IDF_VERSION_{k} (\d+)", version).group(1) for k in ("MAJOR", "MINOR"))
    tools = Path(os.environ.get("IDF_TOOLS_PATH", Path.home() / ".espressif"))
    constraints = tools / f"espidf.constraints.v{major}.{minor}.txt"
    reqs = idf / "tools" / "requirements" / "requirements.core.txt"
    stamp = CP_VENV / f"esp-idf-{major}.{minor}-requirements.core.txt"
    if VENV_CACHE:
        # A venv of its own, CircuitPython's requirements and these: a shared
        # one is never changed under a build that is using it.
        CP_VENV = shared_venv([(CP / "requirements-dev.txt", None),
                               (reqs, constraints if constraints.exists() else None)])
    elif not (stamp.exists() and stamp.read_text() == reqs.read_text()):
        say(f"installing ESP-IDF {major}.{minor}'s Python requirements into {CP_VENV.relative_to(REPO)}")
        run([str(CP_VENV / "bin" / "pip"), "install", "-q", "-r", str(reqs)]
            + (["-c", str(constraints)] if constraints.exists() else []))
        shutil.copy(reqs, stamp)
    return f'. "{idf}/export.sh" >/dev/null && export PATH="{CP_VENV / "bin"}:$PATH" VIRTUAL_ENV="{CP_VENV}" && '


# A unix build that names pdwidgets and palettes freezes them beside omnipython and the C
# modules, and their names together pass the 64 KB a ROM qstr pool's two-byte
# offsets can address. Four-byte offsets (patches/circuitpython/0001 and 0010)
# lift that for about two bytes of flash per qstr: fine on a desktop, so only
# the unix port asks. A board's cell is the same as before.
CP_UNIX_CFLAGS = "-DMICROPY_QSTR_OFFSET_BYTES=4"


def cp_make_args(port, make_extra):
    """make's arguments with what a CircuitPython port needs from us added.
    A CFLAGS_EXTRA of the caller's is kept, with ours appended to it."""
    if port == "espressif":
        # CircuitPython 11 draws displayio through its own copy of LVGL on the
        # P4 and the S31. Our lvgl module brings LVGL too, and our displayio
        # patches are for the classic core, so these builds keep that one.
        out = list(make_extra)
        if not any(a.startswith("CIRCUITPY_DISPLAYIO_LVGL=") for a in out):
            out.append("CIRCUITPY_DISPLAYIO_LVGL=0")
        return out
    if port not in ("unix", "windows"):
        return list(make_extra)
    out, found = [], False
    for a in make_extra:
        if a.startswith("CFLAGS_EXTRA="):
            a, found = f"{a} {CP_UNIX_CFLAGS}", True
        out.append(a)
    if not found:
        out.append(f"CFLAGS_EXTRA={CP_UNIX_CFLAGS}")
    if port == "windows":
        # The windows port (patches/circuitpython/0012) is cross-built with MinGW,
        # and carries the interpreter icon micropython.exe does (patch 0013).
        out.append("CROSS_COMPILE=x86_64-w64-mingw32-")
        if not any(a.startswith("APP_ICON=") for a in make_extra):
            out.append(f"APP_ICON={(VARIANTS_DIR / 'windows' / 'interpreter.ico').resolve().as_posix()}")
    return out


def circuitpython_version(cp, patches):
    """What CircuitPython's own build would print for the commit `cp` is at: its
    `git describe` of the tag, such as 11.0.0-alpha.1, or None without tags.

    Our patch series is laid on the checkout as uncommitted edits, so
    CircuitPython's py/version.py sees them and appends -dirty. The build
    records which patches it carries (circuitpython_patches), so they are not
    what "dirty" means here; edits beyond them still are. That is checked by
    applying the series to a scratch index and asking git whether the files
    match it. The result goes to the build as CP_VERSION, which py/version.py
    takes in place of asking git."""
    described = git_out(cp, "describe", "--tags", "--first-parent", "--match", "[!v]*", "HEAD")
    if not described:
        say("CircuitPython has no tags here; its version will show a commit, not a version")
        return None
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git = ["git", "-C", str(cp)]
        ok = subprocess.run(git + ["read-tree", "HEAD"], env=env, capture_output=True).returncode == 0
        for patch in patches:
            ok = ok and subprocess.run(git + ["apply", "--cached", str(patch)], env=env,
                                       capture_output=True).returncode == 0
        # --ignore-submodules: ci_fetch_deps moves submodules, which no patch of ours touches.
        edited = not ok or subprocess.run(git + ["diff", "--quiet", "--ignore-submodules=all"], env=env,
                                          capture_output=True).returncode != 0
    return described + ("-dirty" if edited else "")


def build_circuitpython(args, make_extra, ws):
    if os.name == "nt":
        die("--interpreter circuitpython builds from Linux or WSL")
    if args.flash:
        die("--flash is for MicroPython's esp32 port")
    # Before anything is fetched.
    refuse_old_lvgl_names([Path(i.strip()).name for i in (args.modules or "").split(",")])
    ensure_modules(ws)
    use_kit(ws)
    cp = ensure_circuitpython()
    lock = lock_beside(cp)  # noqa: F841 -- held until exit
    cp_patches = prepare_circuitpython(cp)
    version = circuitpython_version(cp, sorted(CP_PATCHES.glob("*.patch")))

    port = args.port or choose("CircuitPython port:", cp_ports())
    if port not in cp_ports():
        die(f"no CircuitPython port '{port}' (have: {', '.join(cp_ports())})")
    make_extra = cp_make_args(port, make_extra)
    board, variant = args.board, args.variant
    if cp_boards(port):
        board = board or choose("Board:", cp_boards(port))
        if board not in cp_boards(port):
            die(f"no board '{board}' for CircuitPython's {port}")
        if variant:
            die("CircuitPython boards have no variants; leave out --variant")
    else:
        if board:
            die(f"{port} has no boards; leave out --board")
        if variant is None and not args.port:
            variant = choose("Variant:", cp_variants(port), allow_none=True)
        if variant and variant not in cp_variants(port):
            die(f"no variant '{variant}' (have: {', '.join(cp_variants(port))})")

    spec = args.modules
    if spec is None:
        if not sys.stdin.isatty():
            die("--modules: not given, and there is no terminal to ask on")
        say("Modules: " + ", ".join(module_choices()))
        spec = input('Which (comma list; full paths for others; empty for none)? ').strip()
    library = Library(ws, args.library_siblings, args.library_checkout, args.library_source,
                      args.allow_unpinned_omnipython)
    spec, module_dirs, library_packages = resolve_modules(spec, library, "circuitpython", lambda: lvgl_checkout(ws))
    module_dirs = cp_supported(module_dirs, port)
    if library_packages or any(LIBRARY in (d.resolve() / "manifest.py").read_text()
                               for d in module_dirs if cp_frozen_manifest_dir(d)):
        library.build()

    # The unix and windows ports' own default variant is coverage.
    build = OUT_DIR / "circuitpython" / port / (board or variant or "coverage")
    module_set = sorted([d.name if d.parent == MODULES_DIR else str(d) for d in module_dirs] + library_packages)
    components = []
    if port == "espressif":
        for d in module_dirs:
            for name in CP_ESP_IDF_COMPONENTS.get(module_name(d), ()):
                if name not in components:
                    components.append(name)
    component_dirs = [ensure_dep(name, ws) for name in components]
    # make's own arguments are part of what was built: a CIRCUITPY_X=0 left
    # out of the next build would otherwise keep its generated module table.
    want = {"interpreter": "circuitpython", "port": port, "board": board, "variant": variant,
            "modules": spec, "module_set": module_set, "make_args": make_extra}
    if components:
        want["esp_idf_components"] = [f"{n} {dep_version(n, d)}" for n, d in zip(components, component_dirs)]
    revisions = record(module_dirs, library.source)
    rec_path = build_dir_for(build, want, args.clean, revisions)
    user_c = cp_user_c_modules(module_dirs, build / "usermods")
    frozen, frozen_args = (None, []) if any(a.startswith("FROZEN_MANIFEST=") for a in make_extra) else \
        cp_frozen_manifest(cp, port, board, variant, module_dirs, library_packages, build, library)

    env = {k: v for k, v in os.environ.items()
           if k not in ("USER_C_MODULES", "FROZEN_MANIFEST", "BUILD", "BOARD", "VARIANT", "VARIANT_DIR", "PYTHONPATH",
                        "BINDINGS_DIR", "OMNIPYTHON_LVGL")}
    if library.tree:
        env["OMNIPYTHON_LIBRARY"] = library.tree.as_posix()
    env["OMNIPYTHON_INTERPRETER"] = "circuitpython"
    env["OMNIPYTHON_FIRMWARE_INFO"] = (build / "firmware-info").as_posix()
    # firmware_info's notices cover the C modules, which reach CircuitPython through USER_C_MODULES.
    env["OMNIPYTHON_C_MODULES"] = os.pathsep.join(str(d.resolve()) for d in user_c)
    if version:
        # py/version.py takes this instead of asking git, whose answer carries -dirty for our patches.
        env["CP_VERSION"] = version
    # The unix and windows ports are desktops: omnipython freezes its host-only files there.
    env["OMNIPYTHON_PLATFORM"] = "desktop" if port in ("unix", "windows") else "board"
    env["PATH"] = os.pathsep.join([str(CP_VENV / "bin"), env.get("PATH", "")])
    env["VIRTUAL_ENV"] = str(CP_VENV)
    # Only the submodules this target needs, the way CircuitPython's CI does:
    # a board name fetches its port's, "tests" what the unix port builds with.
    run([str(CP_VENV / "bin" / "python"), "tools/ci_fetch_deps.py", board or "tests"], cwd=cp, env=env,
        stdout=subprocess.DEVNULL)
    # A board that freezes libraries (FROZEN_MPY_DIRS) builds its manifest with
    # micropython-lib's tools, which ci_fetch_deps leaves out of a board's list.
    if board and not (cp / "lib" / "micropython-lib" / "README.md").exists():
        run(["git", "submodule", "update", "--init", "--depth", "1", "lib/micropython-lib"], cwd=cp,
            stdout=subprocess.DEVNULL)
    # mpy-cross first and on its own: a port's sub-make for it would inherit
    # BUILD= from our command line (the same trap as micropython#19667).
    run(["make", "-C", str(cp / "mpy-cross"), "-j", JOBS], env=env, stdout=subprocess.DEVNULL)

    # make is given a short relative BUILD, a link in the port dir to ours: the
    # raspberrypi link rule echoes every object path in one shell argument,
    # and with our absolute build path in front of each that passes Linux's
    # 128 KB limit on a single argument ("Argument list too long").
    #
    # The link's name is also where a coverage binary writes its profile data
    # when it runs, so a build under another OUT_DIR gets a link of its own:
    # two binaries sharing one would each find the other's .gcda files and
    # print "overwriting an existing profile data" on every exit.
    port_dir = cp / "ports" / port
    tag = board or variant or "coverage"
    if OUT_DIR != (REPO / "builds").resolve():
        tag += "-" + hashlib.sha1(str(build).encode()).hexdigest()[:8]
    short = port_dir / f"build-{tag}"
    if short.is_symlink() or short.is_file():
        short.unlink()
    elif short.is_dir():
        shutil.rmtree(short)
    short.symlink_to(build, target_is_directory=True)
    make = ["make", "-C", str(port_dir), "-j", JOBS, f"BUILD={short.name}",
            "USER_C_MODULES=" + " ".join(str(d) for d in user_c)]
    if board:
        make.append(f"BOARD={board}")
    elif variant:
        make.append(f"VARIANT={variant}")
    if component_dirs:
        make.append("USER_ESP_IDF_COMPONENT_DIRS=" + " ".join(str(d) for d in component_dirs))
    if port == "windows" and any(module_name(d) == "displayif" for d in module_dirs):
        # _sdl2 links SDL2 statically into circuitpython.exe, as it does micropython.exe.
        make.append(f"SDL2_DEV={ensure_dep('SDL2', ws).as_posix()}")
    make += frozen_args + make_extra
    say(f"CircuitPython {dep_version('circuitpython', cp)} {port} {board or variant or 'coverage'}; "
        f"USER_C_MODULES: {' '.join(str(d) for d in user_c) or '(none)'}"
        + (f"; frozen: {frozen}" if frozen else ""))
    prefix = cp_espressif_env(port_dir, board) if port == "espressif" else ""
    rc = subprocess.run([BASH, "-c", prefix + shlex.join(make)], env=env).returncode
    if rc != 0:
        die(f"the build failed (make exit {rc})")
    sdk = build / "esp-idf" / "sdkconfig"
    if port == "espressif" and sdk.exists():
        esp32_speed_note(sdk.read_text(), "the board's sdkconfig (CIRCUITPY_ESP_FLASH_FREQ and\n  CIRCUITPY_ESP_PSRAM_FREQ in its mpconfigboard.mk for flash and PSRAM)")
    rec = dict(want, complete=True)
    rec["circuitpython"] = git_out(cp, "describe", "--tags", "--always", "--dirty")
    rec["circuitpython_patches"] = cp_patches
    if version:
        rec["circuitpython_version"] = version
    if frozen:
        rec["frozen_libraries"] = cp_frozen_libraries_record(cp, cp_board_frozen_dirs(cp, port, board) if board else [])
    rec["module_revisions"] = revisions
    rec_path.write_text(json.dumps(rec, indent=1) + "\n")
    say(f"\nBuilt into {build}")
    for name in ("firmware.uf2", "firmware.bin", "firmware.elf", "micropython", "circuitpython.exe"):
        if (build / name).exists():
            say(f"  {build / name}")
