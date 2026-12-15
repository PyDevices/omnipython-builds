# SPDX-FileCopyrightText: 2026 PyDevices
#
# SPDX-License-Identifier: MIT

"""Move the manifest's Python to ROMFS, keeping any named boot files frozen."""

import json
import os
import shutil
from pathlib import Path

from manifestfile import tagged_py_file

options.defaults(keep=(), keep_if_frozen=())

# Record the firmware's packages before removing their manifest entries.
include("firmware_info.py")
_listing = os.environ.get("OMNIPYTHON_PYTHON_TO_ROMFS")
_files = include.__self__.files()
# The C module pass lists no Python files.
if _files:
    _missing = sorted(set(options.keep) - {f.target_path for f in _files})
    if _missing:
        raise ValueError("romfs_manifest.py: keep names files the manifest doesn't freeze: " + ", ".join(_missing))
_keep = set(options.keep) | set(options.keep_if_frozen)
_moved = [f for f in _files if f.target_path not in _keep]
if _listing and _moved:
    if not os.path.isfile(_listing):
        # makemanifest checks file dates, so it can miss a shrinking frozen set.
        Path(_listing).with_name("frozen_content.c").unlink(missing_ok=True)
    _sources = os.path.join(os.path.dirname(_listing), "romfs-sources")
    shutil.rmtree(_sources, ignore_errors=True)
    _entries = []
    for _file in _moved:
        _source = _file.full_path
        if _file.metadata.version and _file.target_path.endswith(".py"):
            # Preserve the version that makemanifest adds when it freezes a module.
            _source = os.path.join(_sources, _file.target_path)
            os.makedirs(os.path.dirname(_source), exist_ok=True)
            with tagged_py_file(_file.full_path, _file.metadata) as _tagged:
                shutil.copyfile(_tagged, _source)
        _entries.append([_source, _file.target_path, _file.opt])
    with open(_listing, "w") as _out:
        json.dump(_entries, _out)
    _files[:] = [f for f in _files if f.target_path in _keep]
