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

options.defaults(listing=None, opt=3)

if not options.listing or not os.path.isabs(options.listing):
    raise ValueError("library_modules: listing=%r must be an absolute path" % (options.listing,))

_tree = os.environ["OMNIPYTHON_LIBRARY"]


def _unit(name):
    # The library package that holds module *name*: the longest dotted prefix
    # with a folder of its own. That's the first part for most packages, and
    # the member, such as applibs.ui, for a namespace bundle's modules.
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        unit = ".".join(parts[:i])
        if os.path.isfile(os.path.join(_tree, unit, "manifest.py")):
            return unit
    raise ValueError("library_modules: %s names %s, which omnipython-lib doesn't hold" % (options.listing, name))


def _source(unit, name):
    # (file under the package's library folder, whether it's a package), None
    # for a namespace parent above the package, or a ValueError.
    base = os.path.join(_tree, unit, *name.split("."))
    if os.path.isfile(base + ".py"):
        return base + ".py", False
    if os.path.isfile(os.path.join(base, "__init__.py")):
        return os.path.join(base, "__init__.py"), True
    if len(name) < len(unit) and os.path.isdir(base):
        return None
    raise ValueError("library_modules: %s names %s, which omnipython-lib doesn't hold" % (options.listing, name))


def _metadata(package):
    # The metadata() of a package's own library manifest, with everything else in it skipped.
    found = {}

    class _Options:
        opt = None

        def defaults(self, **kwargs):
            pass

    def _skip(*args, **kwargs):
        pass

    with open(os.path.join(_tree, package, "manifest.py")) as f:
        exec(
            f.read(),
            {
                "metadata": lambda **kwargs: found.update(kwargs),
                "package": _skip,
                "module": _skip,
                "require": _skip,
                "include": _skip,
                "options": _Options(),
            },
        )
    return found


_wanted = {}
with open(options.listing) as f:
    for _line in f:
        _name = _line.split("#")[0].strip()
        if _name:
            _wanted.setdefault(_unit(_name), set()).add(_name)

_partial = []
_out = os.path.join(os.path.dirname(_tree), "library-modules")
os.makedirs(_out, exist_ok=True)
for _package, _names in sorted(_wanted.items()):
    _root = os.path.join(_tree, _package)
    _path = _package.replace(".", "/")  # applibs/ui for the namespace member applibs.ui
    _top = os.path.join(_root, _path)
    _files = set()
    for _name in _names:
        _parts = _name.split(".")
        for _i in range(1, len(_parts) + 1):
            _found = _source(_package, ".".join(_parts[:_i]))
            if _found:
                _files.add(os.path.relpath(_found[0], _top))
    _all = set()
    for _dir, _dirs, _names_here in os.walk(_top):
        _all |= {os.path.relpath(os.path.join(_dir, n), _top) for n in _names_here if n.endswith(".py")}
    if _files != _all:
        _partial.append(_package)
    # One manifest per package, so each carries its own metadata and version.
    _meta = _metadata(_package)
    # Named for the package, as the library's own manifest is, since the
    # folder a manifest is in names its package in firmware_info.
    os.makedirs(os.path.join(_out, _package), exist_ok=True)
    _manifest = os.path.join(_out, _package, "manifest.py")
    with open(_manifest, "w") as f:
        f.write("metadata(**%r)\n" % ({k: v for k, v in _meta.items() if k in ("description", "version", "license")},))
        f.write("package(%r, files=%r, base_path=%r, opt=%r)\n" % (_path, sorted(_files), _root, options.opt))
    include(_manifest, is_require=True)  # its own metadata, as a require() has

if _partial:
    include("left_out.py")
    module.__self__.omip_left_out(_partial)
