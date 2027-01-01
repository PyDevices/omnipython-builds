# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# OmniPython's own Python, from omnipython-lib: `omnipython` and its families,
# `bledev` and `endpointkit`. A desktop build also freezes the
# host-only parts of audiodev, bledev, displaydev and multimer that mip ships
# in `omnipython-desktop`; a board's build leaves them out (the end of this
# file).
#
# Frozen at opt=3, as before. A frozen OmniPython comes before /lib on
# sys.path, so it shadows a copy installed with mip.
import ast
import os
import re
from pathlib import Path

include("../library.py")

# A board with very little flash can leave some of the library's modules out,
# as the Audio Kit's variant does:
#   include(".../modules/manifest.py", module_options={"omnipython": {"leave_out": ("hmilink",)}})
# Each name is a library family or an import, such as "hmilink",
# "avmp4mux" or "endpointkit.providers.lora". The rest is frozen with
# the files the package's own manifest names, and a frozen _omip_left_out
# module names the top-level packages left partial, for omip.
options.defaults(leave_out=())
_gone = set(options.leave_out)
_tree = os.environ["OMNIPYTHON_LIBRARY"]


def _board_has_can(target, variables):
    port, _, board = target.partition("/")
    board_dir = variables.get("BOARD_DIR")
    if port == "esp32":
        # ESP32-C2 has no TWAI controller. The other supported chips do.
        cmake = Path(board_dir or "") / "mpconfigboard.cmake"
        return not (board == "ESP32_GENERIC_C2" or (cmake.is_file() and "esp32c2" in cmake.read_text()))
    if port == "stm32":
        # STM32 exposes machine.CAN only when the board defines CAN pins.
        port_dir = variables.get("PORT_DIR")
        if not board_dir or not port_dir:
            return False
        pending = [Path(board_dir) / "mpconfigboard.h"]
        seen = set()
        while pending:
            header = pending.pop()
            if header in seen or not header.is_file():
                continue
            seen.add(header)
            text = header.read_text()
            # Board headers sometimes retain disabled pin assignments under #if 0.
            text = re.sub(r"(?ms)^\s*#\s*if\s+0\b.*?^\s*#\s*endif\b[^\n]*", "", text)
            if re.search(r"^\s*#\s*define\s+MICROPY_HW_CAN[123]_TX\b", text, re.MULTILINE):
                return True
            for name in re.findall(r'^\s*#\s*include\s+"(boards/[^" ]+/mpconfigboard\.h)"', text, re.MULTILINE):
                pending.append(Path(port_dir) / name)
        return False
    if port == "mimxrt":
        # This is the list in the port Makefile that enables its CAN backend.
        mk = Path(board_dir or "") / "mpconfigboard.mk"
        if not mk.is_file():
            return False
        match = re.search(r"^\s*MCU_SERIES\s*[:?+]?=\s*(\w+)", mk.read_text(), re.MULTILINE)
        return bool(match and match.group(1) in {"MIMXRT1021", "MIMXRT1052", "MIMXRT1062", "MIMXRT1064", "MIMXRT1176"})
    if port == "alif":
        return True
    return False


_target = os.environ.get("OMNIPYTHON_TARGET", "")
_variables = module.__self__._path_vars
_can_board = (os.environ.get("OMNIPYTHON_PLATFORM") == "board"
              and os.environ.get("OMNIPYTHON_INTERPRETER") != "circuitpython" and bool(_target))
_has_can = _can_board and _board_has_can(_target, _variables)
if _can_board and not _has_can and os.path.isfile(os.path.join(_tree, "canio", "manifest.py")):
    _gone.add("canio")
# A MicroPython board also leaves two of bledev's modules out: cpble, the
# backend for CircuitPython's _bleio, which MicroPython never picks, and fake,
# the stand-in radio that tests choose by name. That's about 22 KB of every
# image. CircuitPython and the desktop builds keep them.
if os.environ.get("OMNIPYTHON_PLATFORM") == "board" and os.environ.get("OMNIPYTHON_INTERPRETER") != "circuitpython":
    _gone |= {"bledev.cpble", "bledev.fake"}
_split_library = os.path.isfile(os.path.join(_tree, "omnipython-core", "manifest.py"))
# These backends import bluetooth or btclassic when loaded. On an RP2
# build without their C support, the rest of bledev and audiodev still work.
if _split_library and _variables.get("RP2_NO_BLUETOOTH") == "1":
    _gone |= {"bledev.mpble", "audiodev.bt_audio"}
# wifi.py creates its network.WLAN radio at import time. Keep wifi_manager,
# which can still manage settings and accept an injected radio.
if _split_library and _variables.get("RP2_NO_WLAN") == "1":
    _gone.add("wifi")

_libraries = {}  # library package -> the names left out of it
if _gone and not _split_library:
    for _name in _gone:
        _parts = _name.split(".")
        for _library in ("omnipython", _parts[0]):
            _path = os.path.join(_tree, _library, *_parts)
            if _library in ("omnipython", "endpointkit", "bledev") and (os.path.isdir(_path) or os.path.isfile(_path + ".py")):
                _libraries.setdefault(_library, set()).add(_name)
                break
        else:
            raise ValueError("omnipython has no member %s" % _name)

    class _Options:
        opt = 3

        def defaults(self, **kwargs):
            pass

    def _freeze(name, gone=()):
        # Runs the library package's own manifest, skipping the members in
        # gone. Its require("omnipython") is skipped too: the package is
        # frozen here already, without those members, and requiring it would
        # freeze all of it a second time.
        base = os.path.join(_tree, name)

        def _within(module_name, left):
            return module_name == left or module_name.startswith(left + ".")

        def _package(member, files=None, opt=None):
            if member in gone:
                return
            inside = [g for g in gone if g.startswith(member + ".")]
            if inside:
                # A package with something inside it left out: its files,
                # less those.
                if files is None:
                    top = os.path.join(base, member)
                    files = [
                        os.path.relpath(os.path.join(folder, f), top).replace(os.sep, "/")
                        for folder, _, names in os.walk(top)
                        for f in names
                        if f.endswith(".py")
                    ]
                files = [
                    f for f in files
                    if not any(_within(member + "." + f[:-3].replace("/", "."), g) for g in inside)
                ]
            package(member, files=files, base_path=base, opt=3)

        def _module(member, opt=None):
            if member.split(".")[0] not in gone:
                module(member, base_path=base, opt=3)

        def _require(member, **kwargs):
            if member != "omnipython":
                require(member, **kwargs)

        # The package gets its own metadata, as require() gives it, so its
        # files carry its version and firmware_info lists it.
        _build = module.__self__
        _build._metadata.append(type(_build._metadata[-1])(is_require=True))
        try:
            with open(os.path.join(base, "manifest.py")) as f:
                exec(
                    f.read(),
                    {
                        "package": _package,
                        "module": _module,
                        "require": _require,
                        "metadata": _build.metadata,
                        "options": _Options(),
                    },
                )
        finally:
            _build._metadata.pop()

    _freeze("omnipython", _libraries.get("omnipython", ()))
    _freeze("bledev", _libraries.get("bledev", ()))
    # omip skips a package the firmware has frozen in, and installs only the
    # modules a partly frozen one lacks: _omip_left_out names the ones left
    # out here on purpose, so omip doesn't fill the filesystem with them.
    include("../left_out.py")
    module.__self__.omip_left_out(sorted({g.split(".")[0] for g in _gone}))
else:
    require("omnipython", library="omnipython-lib", opt=3)
    require("bledev", library="omnipython-lib", opt=3)
# endpointkit and its providers, which audiodev's Bluetooth and USB providers
# and displaydev's endpoints import: without it a board that doesn't build
# usbhost (whose packages bring it) can't list a Bluetooth speaker under audio out.
if "endpointkit" in _libraries:
    _freeze("endpointkit", _libraries["endpointkit"])
else:
    require("endpointkit", library="omnipython-lib", opt=3)
# canbus opens a canio bus from GPIO numbers. canio is frozen for every board
# with machine.CAN (above), and canbus goes with it.
if _has_can and os.path.isfile(os.path.join(_tree, "canbus", "manifest.py")):
    require("canbus", library="omnipython-lib", opt=3)
# MIDI ports for a program or app: UART, USB device and host, Bluetooth LE.
# Frozen where the image has room for them, a flash of 8 MB or more as
# --flash gives it; a smaller board installs midiports with omip.
_flash = os.environ.get("OMNIPYTHON_FLASH", "")
if _flash.endswith("MB") and int(_flash[:-2]) >= 8:
    require("midiports", library="omnipython-lib", opt=3)

# omnipython-desktop also holds mip.py, micropython.py, pngio.py and mdns.py,
# which would stand in front of the firmware's own mip and of the C modules
# of the same names, and the three desktop helpers (_sdl2, uwin32,
# frame_recorder) that only the desktop board config freezes. So only its
# packages' files are taken, from the library tree.
#
# A board's build leaves them out (build_mp.py sets OMNIPYTHON_PLATFORM to
# "board" for every port but unix, windows and webassembly, and the same for
# CircuitPython, whose only desktop port is unix): they are 26 files of desktop-only code, and on a
# CircuitPython board their names are more than a frozen-string pool of 64 KB
# can spare. With it unset, as when freeze_list.py lists a desktop manifest,
# they are frozen.
if os.environ.get("OMNIPYTHON_PLATFORM") != "board":
    _host = os.path.join(os.environ["OMNIPYTHON_LIBRARY"], "omnipython-desktop")
    for _pkg in sorted(os.listdir(_host)):
        if os.path.isdir(os.path.join(_host, _pkg)):
            _files = sorted(f for f in os.listdir(os.path.join(_host, _pkg)) if f.endswith(".py"))
            package(_pkg, files=_files, base_path=_host, opt=3)


def _leave_out_families(tree, gone, outputs):
    # Follow the library's require() calls to find all owners of a dotted
    # import. Several families can ship files under the same import package.
    pending = ["omnipython", "bledev", "endpointkit"]
    reached = set()
    while pending:
        name = pending.pop()
        manifest = tree / name / "manifest.py"
        if name in reached or not manifest.is_file():
            continue
        reached.add(name)
        for call in ast.walk(ast.parse(manifest.read_text(encoding="utf-8"))):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "require"
                    and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)):
                library = next((k.value for k in call.keywords if k.arg == "library"), None)
                if library is None or (isinstance(library, ast.Constant) and library.value in (None, "omnipython-lib")):
                    pending.append(call.args[0].value)

    whole, imports, marker = set(), set(), set()
    for name in sorted(gone):
        if name != "omnipython" and name in reached:
            whole.add(name)
            continue
        parts = name.split(".")
        if not all(part.isidentifier() for part in parts):
            raise ValueError("omnipython has no member %s" % name)
        path = Path(*parts)
        if not any((tree / owner / path).is_dir() or (tree / owner / path.with_suffix(".py")).is_file()
                   for owner in reached):
            raise ValueError("omnipython has no member %s" % name)
        imports.add(path.parts)
        marker.add(path.parts[0])

    # require() has already visited each manifest once with its own metadata.
    # Trim the file list before compilation, including files taken by an
    # earlier require(). A later require() sees the same visited manifests.
    kept = []
    for output in outputs:
        source = Path(output.full_path)
        owner = source.relative_to(tree).parts[0] if source.is_relative_to(tree) else None
        target = Path(output.target_path).with_suffix("").parts
        if owner in whole or (owner == "omnipython-desktop" and target[0] in whole):
            marker.add(target[0])
            continue
        if (owner in reached or owner == "omnipython-desktop") and any(target[:len(parts)] == parts for parts in imports):
            continue
        kept.append(output)
    outputs[:] = kept
    return marker


if _gone and _split_library:
    _build = module.__self__
    _marker = _leave_out_families(Path(os.path.abspath(_tree)), _gone, _build.files())
    if _marker:
        include("../left_out.py")
        _build.omip_left_out(_marker)
