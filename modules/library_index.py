# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Read the frozen paths and metadata declared by library manifests."""

import os
from pathlib import Path


class _Options:
    def __init__(self, opt):
        self.opt = opt
        self._defaults = {}

    def defaults(self, **kwargs):
        self._defaults = kwargs

    def __getattr__(self, name):
        return self._defaults.get(name)


class Package:
    def __init__(self, folder, opt=None):
        self.files = {}  # frozen path -> base_path
        self.metadata = {}
        self.requires = set()

        def metadata(**kwargs):
            self.metadata.update(kwargs)

        def require(name, **kwargs):
            self.requires.add(name)

        def package(path, files=None, base_path=".", opt=None):
            base = Path(base_path).resolve()
            if files is None:
                files = (
                    os.path.relpath(Path(directory) / name, base / path)
                    for directory, _, names in os.walk(base / path, followlinks=True)
                    for name in names
                    if name.lower().endswith(".py")
                )
            for file in files:
                self.files[(Path(path) / file).as_posix()] = base

        def module(path, base_path=".", opt=None):
            self.files[Path(path).as_posix()] = Path(base_path).resolve()

        manifest = Path(folder).resolve() / "manifest.py"
        cwd = os.getcwd()
        os.chdir(manifest.parent)
        try:
            exec(compile(manifest.read_bytes(), str(manifest), "exec"), {
                "metadata": metadata,
                "package": package,
                "module": module,
                "require": require,
                "include": lambda *args, **kwargs: None,
                "options": _Options(opt),
            })
        finally:
            os.chdir(cwd)


def library_packages(tree, opt=None):
    return {p.parent.name: Package(p.parent, opt) for p in sorted(Path(tree).glob("*/manifest.py"))}


def import_paths(packages):
    """Map each dotted import to the packages and frozen paths that provide it."""
    found = {}
    for name, package in packages.items():
        for path in package.files:
            parts = Path(path).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            found.setdefault(".".join(parts), {})[name] = path
    return found


def import_owner(name, paths):
    """Return a library name and frozen path for an import, if it is shipped."""
    owners = paths.get(name)
    if not owners:
        return None
    if len(owners) == 1:
        return next(iter(owners.items()))
    # Board and desktop packages can ship the same import. Prefer the
    # library package named for it when one exists.
    for owner in sorted(owners, key=len, reverse=True):
        if name == owner or name.startswith(owner + "."):
            return owner, owners[owner]
    raise ValueError("multiple library packages ship %s: %s" % (name, ", ".join(owners)))
