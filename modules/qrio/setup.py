# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build qrio for CPython from the C sources in this folder.

    python3 -m pip install ./modules/qrio

The extension is the same engine the firmware has: src/qrio_core.c over
third_party/quirc, with the CPython binding in cpython/. A C compiler and the
Python headers are all it needs, and nothing is downloaded.
"""

import subprocess
import sys
from pathlib import Path

from setuptools import Extension, setup

HERE = Path(__file__).resolve().parent


def revision():
    """`git describe` of the checkout this was built from, or "unknown" for an sdist."""
    try:
        out = subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=HERE,
                             capture_output=True, text=True, timeout=10, check=True)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


setup(
    ext_modules=[
        Extension(
            "qrio",
            sources=["cpython/qrio_cpython.c", "src/qrio_core.c", "src/qrio_quirc.c"],
            include_dirs=["src", "third_party/quirc"],
            libraries=[] if sys.platform == "win32" else ["m"],
            define_macros=[("QRIO_REVISION", '"%s"' % revision())],
        )
    ],
)
