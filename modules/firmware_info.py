# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Freezes firmware_info: the packages this build froze in, with their
# versions, and the third-party notices of what it compiled in, so a program
# on the board can say which OmniPython it runs (omip.versions()) and show the
# licences of the software inside it (an About screen).
#
# build_mp.py includes this last, from the manifest it writes around the
# build's own, so it sees every file and C module the build takes. A variant
# that moves its Python somewhere else at its end (the GIGA's DISPLAY_SHIELD,
# to the ROMFS) includes it itself first, and the second include does
# nothing. scripts/firmware_info.py does the work.
import importlib.util
import os
import sys
import tempfile

_manifest = include.__self__
_mode = sys.modules[type(_manifest).__module__].MODE_FREEZE
# Only the pass that freezes: the one that lists C modules has no files to look at.
if _manifest._mode == _mode:
    _repo = os.path.dirname(os.getcwd())  # include() runs a manifest from its own directory
    _spec = importlib.util.spec_from_file_location("firmware_info_writer", os.path.join(_repo, "scripts", "firmware_info.py"))
    _writer = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_writer)

    _vars = _manifest._path_vars
    _lib = _vars.get("MPY_LIB_DIR")
    _library = os.environ.get("OMNIPYTHON_LIBRARY")
    _outputs = [(o.full_path, o.metadata.version) for o in _manifest.files()]
    _stop = [p for p in (_lib, _library) if p]
    _found = _writer.packages(_outputs, _stop, library=_library, manifests=_manifest._visited)
    _dirs = sorted({str(d) for d in (_writer.package_dir(p, _stop) for p, _ in _outputs) if d})
    _from_lib = bool(_lib) and any(os.path.realpath(p).startswith(os.path.realpath(_lib) + os.sep) for p, _ in _outputs)
    _interpreter = "CircuitPython" if os.environ.get("OMNIPYTHON_INTERPRETER") == "circuitpython" else "MicroPython"
    # CircuitPython takes C modules through USER_C_MODULES, not c_module(), so build_mp.py names them here.
    _c_modules = [_manifest._resolve_path(c) for c in _manifest.c_modules()]
    _c_modules += [p for p in os.environ.get("OMNIPYTHON_C_MODULES", "").split(os.pathsep) if p]
    # MicroPython's esp32 port builds with the ESP-IDF it was given; CircuitPython's espressif port carries its own.
    _port = _vars.get("PORT_DIR", "").replace(os.sep, "/")
    _idf = None
    if "/ports/esp32" in _port:
        _idf = os.environ.get("IDF_PATH")
    elif "/ports/espressif" in _port:
        _idf = os.path.join(_vars["PORT_DIR"], "esp-idf")
    _parts = _writer.notice_parts(_c_modules, _dirs, _interpreter, _vars["MPY_DIR"], _lib, _idf, _from_lib, _stop)
    # build_mp.py names a folder in the build; run by hand, the manifest uses one beside the library tree.
    _out = os.environ.get("OMNIPYTHON_FIRMWARE_INFO") or os.path.join(
        os.path.dirname(_library) if _library else tempfile.gettempdir(), "firmware-info"
    )
    _path, _raw, _deflated = _writer.write(_out, _found, _writer.sections(_parts))
    # On stderr: the build reads stdout for C module paths.
    print(
        "firmware_info: %d packages, %d notices, %d bytes deflated to %d" % (len(_found), len(_parts), _raw, _deflated),
        file=sys.stderr,
    )
    module("firmware_info.py", base_path=_out, opt=3)
