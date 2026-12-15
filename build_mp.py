#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Run the firmware build under its original command name."""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().with_name("build.py")), run_name="__main__")
else:
    import build

    def __getattr__(name):
        # Also expose the implementation to callers that load this file by path.
        return getattr(build, name)

    if __spec__ is not None and __name__ in sys.modules:
        # Share globals with the implementation so patches affect the build.
        sys.modules[__name__] = build
