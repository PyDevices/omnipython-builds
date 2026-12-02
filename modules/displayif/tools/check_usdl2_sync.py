# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that the usdl2 C module and omnipython's usdl2.py offer the same names.

usdl2 comes two ways: this C module, built into desktop MicroPython and
CircuitPython, and a single ``usdl2.py`` in omnipython's ``utils/`` that runs
on CPython and on a MicroPython without the C module. Code written against one
must run on the other, so every call and constant one offers, the other offers
too. This reads both sources, without building or importing either, and fails
naming each name that only one of them has.

Run it from the repo root with the path to omnipython's ``usdl2.py``::

    python3 modules/displayif/tools/check_usdl2_sync.py ../omnipython/utils/usdl2.py

``--list c`` or ``--list py`` prints one side's names, one a line, instead.
"""

import argparse
import ast
import re
import sys
from pathlib import Path

USDL2_DIR = Path(__file__).resolve().parent.parent / "src" / "ports" / "desktop" / "usdl2"
#: The module's globals table, and the header whose constants table it includes.
C_SOURCES = (USDL2_DIR / "usdl2_module_globals.inc", USDL2_DIR / "usdl2.h")
#: Names usdl2.py defines for itself that aren't part of usdl2: MicroPython's
#: ``const``, which it defines when it runs on CPython.
PY_OWN = {"const"}


def c_names(sources=C_SOURCES) -> set[str]:
    """Every name the C module's globals table gives, constants included."""
    text = "".join(path.read_text() for path in sources)
    names = set(re.findall(r"\{\s*MP_ROM_QSTR\(MP_QSTR_(\w+)\)", text))
    return {name for name in names if not name.startswith("_")}


def py_names(path: Path) -> set[str]:
    """Every public name usdl2.py defines at module level, on any of its
    branches, including the calls it binds by name from its tables of SDL
    functions (``_FFI_FUNCS``, ``_CTYPES_FUNCS``)."""
    tree = ast.parse(path.read_text(), filename=str(path))
    names: set[str] = set()

    def walk(body):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        names.add(target.id)
                        if target.id.endswith("_FUNCS") and node.value is not None:
                            for entry in ast.walk(node.value):
                                if (isinstance(entry, ast.Tuple) and entry.elts
                                        and isinstance(entry.elts[0], ast.Constant)
                                        and isinstance(entry.elts[0].value, str)):
                                    names.add(entry.elts[0].value)
            elif isinstance(node, ast.If):
                walk(node.body)
                walk(node.orelse)
            elif isinstance(node, ast.Try):
                walk(node.body)
                walk(node.orelse)
                walk(node.finalbody)
                for handler in node.handlers:
                    walk(handler.body)

    walk(tree.body)
    return {name for name in names if not name.startswith("_")} - PY_OWN


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("usdl2_py", type=Path, help="omnipython's utils/usdl2.py")
    parser.add_argument("--list", choices=("c", "py"), help="print one side's names instead of comparing")
    args = parser.parse_args(argv)

    c, py = c_names(), py_names(args.usdl2_py)
    if args.list:
        print("\n".join(sorted(c if args.list == "c" else py)))
        return 0
    only_c, only_py = sorted(c - py), sorted(py - c)
    for name in only_c:
        print(f"{name}: in the C module, missing from {args.usdl2_py}")
    for name in only_py:
        print(f"{name}: in {args.usdl2_py}, missing from the C module")
    if only_c or only_py:
        print(f"usdl2 out of sync: {len(only_c)} only in C, {len(only_py)} only in usdl2.py")
        return 1
    print(f"usdl2 in sync: {len(c)} names on each side")
    return 0


if __name__ == "__main__":
    sys.exit(main())
