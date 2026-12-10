# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# OmniPython's own Python, from omnipython-lib: what lib/ holds, which is
# `omnipython` and `bledev` as the library splits them (`omnipython` carries
# hmilink, medialink, mp4mux and usb_hid; usb_hid runs over the usb-device-hid
# that modules/micropython-lib freezes). A desktop build also freezes the
# host-only parts of audiodev, bledev, displaydev and multimer that mip ships
# in `omnipython-desktop`; a board's build leaves them out (the end of this
# file).
#
# Frozen at opt=3, as before. A frozen OmniPython comes before /lib on
# sys.path, so it shadows a copy installed with mip.
import os

include("../library.py")

# A board with very little flash can leave some of the omnipython package's
# members out, as the Audio Kit's variant does:
#   include(".../modules/manifest.py", module_options={"omnipython": {"leave_out": ("hmilink",)}})
# Each name is a package or module at the top of omnipython. The rest is
# frozen with the files the package's own manifest names, and a frozen
# _omip_left_out module names what was left out, for omip.
options.defaults(leave_out=())
_tree = os.environ["OMNIPYTHON_LIBRARY"]
_gone = set(options.leave_out)
if _gone:
    _known = {n.split(".")[0] for n in os.listdir(os.path.join(_tree, "omnipython"))}
    if not _gone <= _known:
        raise ValueError("omnipython has no member %s" % ", ".join(sorted(_gone - _known)))

# A MicroPython board leaves two of bledev's files out: cpble, the backend
# for CircuitPython's _bleio, which MicroPython never picks, and fake, the
# stand-in radio that tests choose by name. That's about 22 KB of every
# image. CircuitPython and the desktop builds keep them.
if os.environ.get("OMNIPYTHON_PLATFORM") == "board" and os.environ.get("OMNIPYTHON_INTERPRETER") != "circuitpython":
    _bledev_gone = {"cpble.py", "fake.py"}
else:
    _bledev_gone = set()


class _Options:
    opt = 3

    def defaults(self, **kwargs):
        pass


def _freeze(name, gone=(), gone_files=()):
    # Runs the library package's own manifest, skipping the members in gone
    # and the files in gone_files. Its require("omnipython") is skipped too:
    # the package is frozen here already, perhaps without some members, and
    # requiring it would freeze all of it a second time.
    base = os.path.join(_tree, name)

    def _package(member, files=None, opt=None):
        if member in gone:
            return
        if files is not None:
            files = [f for f in files if f not in gone_files]
        package(member, files=files, base_path=base, opt=3)

    def _module(member, opt=None):
        if member.split(".")[0] not in gone:
            module(member, base_path=base, opt=3)

    def _require(member, **kwargs):
        if member != "omnipython":
            require(member, **kwargs)

    # The package gets its own metadata, as require() gives it, so its files
    # carry its version and firmware_info lists it.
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


if _gone:
    _freeze("omnipython", _gone)
else:
    require("omnipython", library="omnipython-lib", opt=3)
if _bledev_gone:
    _freeze("bledev", gone_files=_bledev_gone)
else:
    require("bledev", library="omnipython-lib", opt=3)
# omip skips a package the firmware has frozen in, and installs only the
# modules a partly frozen one lacks: _omip_left_out names the ones left out
# here on purpose, so omip doesn't fill the filesystem with them.
_left_out = sorted(_gone) + (["bledev"] if _bledev_gone else [])
if _left_out:
    include("../left_out.py")
    module.__self__.omip_left_out(_left_out)
# endpointkit, which audiodev's Bluetooth and USB providers and displaydev's
# endpoints import: without it a board that doesn't build usbhost (whose
# packages bring it) can't list a Bluetooth speaker under audio out.
require("endpointkit", library="omnipython-lib", opt=3)
# MIDI ports for a program or app: UART, USB device and host, Bluetooth LE.
# Frozen where the image has room for them, a flash of 8 MB or more as
# --flash gives it; a smaller board installs midiports with omip.
_flash = os.environ.get("OMNIPYTHON_FLASH", "")
if _flash.endswith("MB") and int(_flash[:-2]) >= 8:
    require("midiports", library="omnipython-lib", opt=3)

# omnipython-desktop also holds mip.py, micropython.py, pngio.py and mdns.py,
# which would stand in front of the firmware's own mip and of the C modules
# of the same names, and the three desktop helpers (usdl2, uwin32,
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
