# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that the _sdl2 C module and omnipython's _sdl2.py offer the same names and values.

_sdl2 comes two ways: this C module, built into desktop MicroPython and
CircuitPython, and a single ``_sdl2.py`` in omnipython's ``utils/`` that runs
on CPython and on a MicroPython without the C module. Code written against one
must run on the other, so every call and constant one offers, the other offers
too, and each constant has the same value on both sides. This reads both
sources, without building or importing either, and fails naming each name that
only one of them has and each constant whose values differ.

When SDL2's headers are found, from ``sdl2-config --cflags`` or
``--sdl-include``, each constant SDL numbers explicitly in them is also checked
against SDL's own value on both sides, since a value both sides get wrong
together still sends SDL the wrong request.

Run it from the repo root with the path to omnipython's ``_sdl2.py``::

    python3 modules/displayif/tools/check_usdl2_sync.py ../omnipython/utils/_sdl2.py

``--list c`` or ``--list py`` prints one side's names, one a line, instead.
"""

import argparse
import ast
import re
import shlex
import subprocess
import sys
from pathlib import Path

USDL2_DIR = Path(__file__).resolve().parent.parent / "src" / "ports" / "desktop" / "usdl2"
#: The module's globals table, and the header whose constants table it includes.
C_SOURCES = (USDL2_DIR / "usdl2_module_globals.inc", USDL2_DIR / "usdl2.h")
#: Names _sdl2.py defines for itself that aren't part of _sdl2: MicroPython's
#: ``const``, which it defines when it runs on CPython.
PY_OWN = {"const"}


def c_names(sources=C_SOURCES) -> set[str]:
    """Every name the C module's globals table gives, constants included."""
    text = "".join(path.read_text() for path in sources)
    names = set(re.findall(r"\{\s*MP_ROM_QSTR\(MP_QSTR_(\w+)\)", text))
    return {name for name in names if not name.startswith("_")}


#: A constant in the C tables: a number, or a string written as a qstr.
_C_CONSTANT = re.compile(
    r"\{\s*MP_ROM_QSTR\(MP_QSTR_(\w+)\)\s*,\s*MP_ROM_(INT|QSTR)\((?:MP_QSTR_)?([^{}]*?)\)\s*\}"
)
_C_NUMBER = re.compile(r"-?(0[xX][0-9A-Fa-f]+|\d+)")


def c_values(sources=C_SOURCES) -> dict[str, int | str]:
    """The value of every constant the C module writes as a number or a string.

    A constant whose value is an SDL macro, such as ``AUDIO_S16SYS``, comes
    from SDL itself and is left out: only SDL's headers know its value.
    """
    text = "".join(path.read_text() for path in sources)
    values: dict[str, int | str] = {}
    for name, kind, value in _C_CONSTANT.findall(text):
        if name.startswith("_"):
            continue
        value = value.strip()
        if kind == "QSTR":
            values[name] = value
        elif _C_NUMBER.fullmatch(value):
            values[name] = int(value, 0)
    return values


def _pixelformat(type_, order, layout, bits, bytes_):
    return (1 << 28) | (type_ << 24) | (order << 20) | (layout << 16) | (bits << 8) | bytes_


#: The calls _sdl2.py makes when it gives a constant its value.
_PY_CALLS = {"const": lambda x: x, "SDL_DEFINE_PIXELFORMAT": _pixelformat}
_PY_NODES = (ast.Expression, ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.UnaryOp,
             ast.Call, ast.operator, ast.unaryop)


def py_values(path: Path) -> dict[str, int | str]:
    """The value of every constant _sdl2.py gives at module level from numbers,
    strings, other constants and ``const()``, following its byte-order branch
    the way it runs on this machine."""
    tree = ast.parse(path.read_text(), filename=str(path))
    values: dict[str, int | str] = {}

    def evaluate(expr):
        node = ast.Expression(expr)
        for part in ast.walk(node):
            if not isinstance(part, _PY_NODES):
                return None
            if isinstance(part, ast.Call) and not (
                isinstance(part.func, ast.Name) and part.func.id in _PY_CALLS and not part.keywords
            ):
                return None
        try:
            return eval(compile(node, str(path), "eval"), {"__builtins__": {}}, {**_PY_CALLS, **values})
        except NameError:
            return None

    def byteorder_branch(node):
        test = node.test
        if (isinstance(test, ast.Compare) and ast.unparse(test.left) == "sys.byteorder"
                and isinstance(test.ops[0], ast.Eq) and isinstance(test.comparators[0], ast.Constant)):
            return node.body if test.comparators[0].value == sys.byteorder else node.orelse
        return None

    def walk(body):
        for node in body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                value = evaluate(node.value)
                if isinstance(value, (int, str)):
                    values[node.targets[0].id] = value
            elif isinstance(node, ast.If):
                branch = byteorder_branch(node)
                if branch is not None:
                    walk(branch)

    walk(tree.body)
    return {name: value for name, value in values.items() if not name.startswith("_")}


def sdl_include_dirs() -> list[Path]:
    """SDL2's include folders, as ``sdl2-config --cflags`` names them."""
    try:
        flags = subprocess.run(["sdl2-config", "--cflags"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [Path(flag[2:]) for flag in shlex.split(flags) if flag.startswith("-I")]


_SDL_NUMBERED = re.compile(
    r"^\s*(?:#\s*define\s+(\w+)\s+\(?|(\w+)\s*=\s*)(-?(?:0[xX][0-9A-Fa-f]+|\d+))[uUlL]*\)?\s*(?:,|/\*|//|$)",
    re.MULTILINE,
)


def sdl_values(include_dirs) -> dict[str, int]:
    """Every name SDL2's headers give an explicit number, by a ``#define`` or
    an ``enum`` entry."""
    values: dict[str, int] = {}
    for folder in include_dirs:
        for header in sorted(Path(folder).glob("SDL*.h")):
            for define, member, number in _SDL_NUMBERED.findall(header.read_text(errors="replace")):
                values.setdefault(define or member, int(number, 0))
    return values


def py_names(path: Path) -> set[str]:
    """Every public name _sdl2.py defines at module level, on any of its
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
    parser.add_argument("usdl2_py", type=Path, help="omnipython's utils/_sdl2.py")
    parser.add_argument("--list", choices=("c", "py"), help="print one side's names instead of comparing")
    parser.add_argument("--sdl-include", type=Path, action="append",
                        help="a folder holding SDL2's headers (default: from sdl2-config)")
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

    c_vals, py_vals = c_values(), py_values(args.usdl2_py)
    differ = sorted(name for name in c_vals.keys() & py_vals.keys() if c_vals[name] != py_vals[name])
    for name in differ:
        print(f"{name}: {c_vals[name]!r} in the C module, {py_vals[name]!r} in {args.usdl2_py}")
    unread = sorted(name for name in (c_vals.keys() & py) - py_vals.keys())
    for name in unread:
        print(f"{name}: its value in {args.usdl2_py} couldn't be read, so it isn't compared")

    include_dirs = args.sdl_include if args.sdl_include else sdl_include_dirs()
    sdl = sdl_values(include_dirs)
    wrong = []
    for side, vals in (("the C module", c_vals), (str(args.usdl2_py), py_vals)):
        for name in sorted(vals.keys() & sdl.keys()):
            if vals[name] != sdl[name]:
                wrong.append(name)
                print(f"{name}: {vals[name]!r} in {side}, but SDL2 gives {sdl[name]!r}")

    if only_c or only_py or differ or unread or wrong:
        print(f"_sdl2 out of sync: {len(only_c)} only in C, {len(only_py)} only in _sdl2.py, "
              f"{len(differ)} values differ, {len(unread)} values unread, {len(wrong)} differ from SDL2")
        return 1
    against = f", {len(c_vals.keys() & sdl.keys())} checked against SDL2's headers" if sdl else (
        ", SDL2's headers not found so not checked against them")
    print(f"_sdl2 in sync: {len(c)} names on each side, {len(c_vals)} constant values equal{against}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
