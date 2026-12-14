# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Write firmware_info, the frozen module that says what a firmware carries.

A program on the board imports it to learn two things the image can't
otherwise tell it:

- ``PACKAGES``, ``{name: version}`` for every package the build froze in,
  ``omnipython`` among them. omip's ``versions()`` reads it.
- ``notices()``, the third-party notices of what the build compiled in, as
  ``[(title, text)]``: this repository's NOTICE and LICENSE, the
  interpreter's licence, ESP-IDF's on esp32, and the NOTICE and licence files
  of each C module and frozen package that has its own.

The notices are deflated into one bytes constant, so they cost flash only
once compressed and RAM only while a program holds what ``notices()``
returned.

modules/firmware_info.py runs this from inside a build's manifest, last, when
it can see every file and C module the build takes.
"""

from __future__ import annotations

import ast
import hashlib
import os
import re
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

#: File names a folder carries its notices or licence under.
NOTICE_NAMES = ("NOTICE", "NOTICE.txt", "NOTICE.md")
LICENSE_NAMES = ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENCE", "LICENCE.txt", "COPYING", "COPYING.txt")

#: deflate's window as a power of two: 4 KB, which the board allocates while it inflates.
WBITS = 12

_VERSION = re.compile(r"""^\s*version\s*=\s*(["'])([^"']+)\1""", re.MULTILINE)

MODULE = '''# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""What this firmware carries: the packages frozen into it and the notices of its parts.

Generated when the firmware was built. Do not edit.

    import firmware_info
    firmware_info.PACKAGES["omnipython"]
    for title, text in firmware_info.notices():
        print(title)
"""

#: ``{name: version}`` for each package frozen into this firmware.
PACKAGES = %(packages)r

_NOTICES = %(data)r
# (title, start, end) of each notice in the inflated text.
_PARTS = %(parts)r


def notices():
    """The third-party notices of what this firmware was built from.

    Returns:
        list: ``[(title, text)]``, this firmware's own first.
    """
    try:
        import deflate
        import io

        data = deflate.DeflateIO(io.BytesIO(_NOTICES), deflate.ZLIB).read()
    except ImportError:
        import zlib

        data = zlib.decompress(_NOTICES)
    return [(title, str(data[start:end], "utf-8")) for title, start, end in _PARTS]
'''


def package_dir(path: str, stop: tuple[str, ...] = ()) -> Path | None:
    """The folder of the package a frozen file came from: the nearest one above it with a manifest.py.

    The search ends at a repository's root or at a folder in stop, and finds
    nothing for a port's own modules, which belong to no package.
    """
    folder = Path(path).resolve().parent
    stops = {Path(s).resolve() for s in stop}
    while folder != folder.parent and folder not in stops:
        if (folder / "manifest.py").is_file():
            return folder
        if (folder / ".git").exists():
            return None
        folder = folder.parent
    return None


def manifest_version(folder: Path) -> str | None:
    """The version a package's manifest.py gives in its metadata(), when it's written there as a string."""
    found = _VERSION.search((folder / "manifest.py").read_text(encoding="utf-8"))
    return found.group(2) if found else None


def _bundle_version(manifest: Path) -> str | None:
    """Read the version of a library manifest that only requires other packages."""
    version = None
    for statement in ast.parse(manifest.read_text(encoding="utf-8")).body:
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
            continue  # docstring
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
            return None
        call = statement.value
        if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
            if call.func.value.id == "options" and call.func.attr == "defaults":
                continue
        if not isinstance(call.func, ast.Name) or call.func.id not in ("metadata", "require"):
            return None
        if call.func.id == "metadata":
            for keyword in call.keywords:
                if keyword.arg == "version" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, str):
                    version = keyword.value.value
    return version


def packages(outputs, stop=(), *, library=None, manifests=()) -> dict[str, str]:
    """``{name: version}`` for frozen files and the library bundles the build required.

    Args:
        outputs: ``(full_path, version)`` for each frozen file, version being
            what the manifest's metadata gave, or None.
        stop: Folders the search for a package's manifest doesn't go above.
        library: Root of the assembled OmniPython library.
        manifests: Manifest paths visited by the build.
    """
    found: dict[str, str] = {}
    for full_path, version in outputs:
        folder = package_dir(full_path, stop)
        if folder is None or folder.name in found:
            continue
        version = version or manifest_version(folder)
        if version:
            found[folder.name] = version
    if library:
        root = Path(library).resolve()
        for path in manifests:
            manifest = Path(path).resolve()
            folder = manifest.parent
            if folder.parent == root and folder.name not in found and manifest.name == "manifest.py" and manifest.is_file():
                version = _bundle_version(manifest)
                if version:
                    found[folder.name] = version
    return dict(sorted(found.items()))


def _first(folder: Path, names) -> Path | None:
    for name in names:
        if (folder / name).is_file():
            return folder / name
    return None


def _root_of(folder: Path, stop: tuple[Path, ...]) -> Path:
    """The folder whose notices cover folder: the nearest one up with a NOTICE, else its repository's root."""
    here = folder
    while here != here.parent and here not in stop:
        if _first(here, NOTICE_NAMES) or (here / ".git").exists():
            return here
        here = here.parent
    return folder


#: How a vendored project's name is written, where its folder name isn't.
_PROJECT_NAMES = {"lvgl": "LVGL"}


def module_notices(folder: Path, own_license: str, stop=()) -> list[tuple[str, Path]]:
    """The notice files that cover a C module or package folder, as ``(title, path)``.

    Its NOTICE, else its licence when that isn't this repository's own, and the
    licence and notice of each project it vendors: each folder in third_party/,
    and each submodule beside the notice, as omnipython-lvgl's LVGL is.

    Args:
        folder: The module's or package's folder.
        own_license: This repository's licence, as `_terms` gives it.
        stop: Folders the search for its notice doesn't go above.
    """
    stops = tuple(Path(s).resolve() for s in stop)
    root = _root_of(Path(folder).resolve(), stops)
    # A checkout kept in a hidden folder (.omnipython-lvgl) is named without its dot.
    name = root.name.lstrip(".") or root.name
    out = []
    notice = _first(root, NOTICE_NAMES)
    licence = _first(root, LICENSE_NAMES)
    if notice:
        out.append((name, notice))
    # This repository's own licence, which the first section gives, isn't repeated for a module of ours.
    if licence and not _ours(licence.read_text(encoding="utf-8", errors="replace"), own_license):
        out.append((name if not notice else "%s (%s)" % (name, licence.name), licence))
    vendored = sorted(p for p in (root / "third_party").glob("*") if p.is_dir()) if (root / "third_party").is_dir() else []
    # A project kept as a submodule, as omnipython-lvgl keeps LVGL.
    vendored += sorted(p for p in root.glob("*") if p.is_dir() and (p / ".git").exists())
    for sub in vendored:
        for path in (_first(sub, LICENSE_NAMES), _first(sub, NOTICE_NAMES)):
            if not path:
                continue
            if sub.parent == root:
                # A submodule is its own project: named as people write it, with the file's name.
                out.append(("%s (%s)" % (_PROJECT_NAMES.get(sub.name, sub.name), path.name), path))
            else:
                out.append(("%s (%s)" % (name, path.relative_to(root).as_posix()), path))
    return out


def _normal(text: str) -> str:
    return " ".join(text.split())


#: Who holds the copyright of this repository and the projects it builds from.
OWNERS = ("PyDevices", "Brad Barnett")


def _terms(text: str) -> str:
    """A licence's words without its copyright lines: two MIT licences with different holders read the same."""
    return _normal("\n".join(line for line in text.splitlines() if not line.strip().lower().startswith("copyright")))


def _ours(text: str, own_terms: str) -> bool:
    """Whether a licence is this repository's own: the same terms, held by us."""
    holders = [line for line in text.splitlines() if line.strip().lower().startswith("copyright")]
    return _terms(text) == own_terms and bool(holders) and all(any(o in h for o in OWNERS) for h in holders)


def sections(parts: list[tuple[str, Path | str]]) -> list[tuple[str, str]]:
    """``(title, text)`` for each part, read from its file, each text only once.

    A part whose text was already given, as the Apache License often is, says
    which section has it instead.
    """
    seen: dict[str, str] = {}
    done: set[Path] = set()
    out = []
    for title, source in parts:
        if isinstance(source, Path):
            real = source.resolve()
            if real in done:
                continue
            done.add(real)
            text = source.read_text(encoding="utf-8", errors="replace").strip()
        else:
            text = source.strip()
        key = hashlib.sha256(_normal(text).encode()).hexdigest()
        if key in seen:
            text = "The same text as the %s section." % seen[key]
        else:
            seen[key] = title
        out.append((title, text))
    return out


def notice_parts(c_modules, package_dirs, interpreter: str, interpreter_dir, mpy_lib_dir=None,
                 idf_path=None, frozen_from_lib=False, stop=()) -> list[tuple[str, Path | str]]:
    """What goes in the notices, in order, as ``(title, path)``.

    Args:
        c_modules: The folders of the C modules the build compiles.
        package_dirs: The folders of the frozen packages.
        interpreter: "MicroPython" or "CircuitPython".
        interpreter_dir: Its checkout, whose LICENSE covers the interpreter and its lib/.
        mpy_lib_dir: micropython-lib's checkout, when the build froze any of it.
        idf_path: ESP-IDF's checkout, for an esp32 build.
        frozen_from_lib: Whether anything frozen came from micropython-lib.
        stop: Folders the search for a module's notices doesn't go above, such
            as the library tree the build's packages came from.
    """
    own = REPO / "LICENSE"
    own_text = _terms(own.read_text(encoding="utf-8"))
    parts: list[tuple[str, Path | str]] = [("OmniPython firmware", REPO / "NOTICE"), ("OmniPython firmware (LICENSE)", own)]
    licence = _first(Path(interpreter_dir), LICENSE_NAMES)
    if licence:
        parts.append((interpreter, licence))
    if idf_path:
        licence = _first(Path(idf_path), LICENSE_NAMES)
        if licence:
            parts.append(("ESP-IDF", licence))
    if frozen_from_lib and mpy_lib_dir:
        licence = _first(Path(mpy_lib_dir), LICENSE_NAMES)
        if licence:
            parts.append(("micropython-lib", licence))
    stop = (REPO / "modules", REPO, Path(interpreter_dir), *(Path(s) for s in stop))
    for folder in list(c_modules) + list(package_dirs):
        parts += module_notices(Path(folder), own_text, stop)
    return parts


def render(packages_found: dict[str, str], notices: list[tuple[str, str]]) -> tuple[str, int, int]:
    """The firmware_info module's source, and the notices' size raw and deflated."""
    raw = bytearray()
    parts = []
    for title, text in notices:
        data = text.encode("utf-8")
        parts.append((title, len(raw), len(raw) + len(data)))
        raw += data
    z = zlib.compressobj(9, zlib.DEFLATED, WBITS, 9)
    data = z.compress(bytes(raw)) + z.flush()
    source = MODULE % {"packages": packages_found, "data": data, "parts": tuple(parts)}
    return source, len(raw), len(data)


def write(out_dir, packages_found, notices) -> tuple[Path, int, int]:
    """Write firmware_info.py into out_dir. Returns its path and the notices' size raw and deflated."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    source, raw, deflated = render(packages_found, notices)
    path = out / "firmware_info.py"
    # Unchanged, it keeps its time, and make doesn't freeze everything again.
    if not path.exists() or path.read_text(encoding="utf-8") != source:
        path.write_text(source, encoding="utf-8")
    return path, raw, deflated
