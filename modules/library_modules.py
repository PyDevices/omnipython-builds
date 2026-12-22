# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Freezes named modules of omnipython-lib packages, and only those, for a
# board whose flash can't hold the whole packages. The list is a text file,
# one dotted module per line ("#" starts a comment):
#
#   include(".../modules/library_modules.py", listing=os.path.abspath("library-modules.txt"))
#
# A module brings its parent packages' __init__.py and nothing else: the
# list is the whole closure, so write it from what the board's apps import
# when they run, and check it on the board. A package's own requires are not
# followed. Each package keeps its version, from its own manifest, so
# firmware_info and omip see the release it came from.
#
# A namespace bundle's member is a package of its own: applibs.ui.look
# freezes from the applibs.ui package, under applibs/ui, and the namespace
# applibs above it has no __init__.py to bring.
#
# Every package the list freezes only part of is named in _omip_left_out
# (modules/left_out.py), so omip doesn't install the rest to a filesystem
# where the frozen package would never import it. Installing an app that
# needs one of those modules then means building the firmware with it.
#
# listing= must be an absolute path: this file runs from its own folder.
import os
import runpy

options.defaults(listing=None, opt=3)

if not options.listing or not os.path.isabs(options.listing):
    raise ValueError("library_modules: listing=%r must be an absolute path" % (options.listing,))

_tree = os.path.abspath(os.environ["OMNIPYTHON_LIBRARY"])
_index = runpy.run_path("library_index.py")
_packages = _index["library_packages"](_tree, options.opt)
_paths = _index["import_paths"](_packages)
_wanted = {}


def _select(name):
    found = _index["import_owner"](name, _paths)
    if not found:
        raise ValueError("library_modules: %s names %s, which omnipython-lib doesn't hold" % (options.listing, name))
    owner, path = found
    _wanted.setdefault(owner, set()).add(path)
    parts = name.split(".")
    for i in range(1, len(parts)):
        parent = ".".join(parts[:i])
        found = _index["import_owner"](parent, _paths)
        if found and found[1].endswith("/__init__.py"):
            owner, path = found
            _wanted.setdefault(owner, set()).add(path)


with open(options.listing) as f:
    for _line in f:
        _name = _line.split("#")[0].strip()
        if _name:
            _select(_name)

_partial = []
_selected = {
    (_path, _packages[_name].files[_path])
    for _name, _files in _wanted.items()
    for _path in _files
}
_out = os.path.join(os.path.dirname(_tree), "library-modules")
for _name, _files in sorted(_wanted.items()):
    _package = _packages[_name]
    if not _package.files.items() <= _selected:
        _partial.append(_name)
    # The manifest's folder names the package in firmware_info.
    _folder = os.path.join(_out, _name)
    os.makedirs(_folder, exist_ok=True)
    _manifest = os.path.join(_folder, "manifest.py")
    with open(_manifest, "w") as f:
        f.write("metadata(**%r)\n" % ({k: v for k, v in _package.metadata.items() if k in ("description", "version", "license")},))
        for _path in sorted(_files):
            f.write("module(%r, base_path=%r, opt=%r)\n" % (_path, str(_package.files[_path]), options.opt))
    include(_manifest, is_require=True)

if _partial:
    include("left_out.py")
    module.__self__.omip_left_out(_partial)
