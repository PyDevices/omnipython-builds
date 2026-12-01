# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Names packages a build froze only part of, on purpose, in a frozen
# _omip_left_out module. omip (and mcuctl's omip) count a module those
# packages lack as there, so installing an app doesn't fill a small
# filesystem with copies that the frozen package would never import.
#
#   include(".../modules/left_out.py")
#   module.__self__.omip_left_out(("hmilink",))
#
# A manifest is run once per build however often it's included, so this one
# only gives the build an omip_left_out() that each manifest leaving something
# out calls. The build gets one marker naming all of them: the file is
# rewritten on each call, and only read when the build compiles, after every
# manifest has run.
import os

_build = module.__self__  # the build's ManifestFile, the same for every manifest it runs
_freeze = module


def _omip_left_out(names):
    first = not hasattr(_build, "_omip_left_out_names")
    gathered = sorted(set(getattr(_build, "_omip_left_out_names", ())) | set(names))
    _build._omip_left_out_names = gathered
    marker = os.path.join(os.path.dirname(os.environ["OMNIPYTHON_LIBRARY"]), "left-out")
    os.makedirs(marker, exist_ok=True)
    with open(os.path.join(marker, "_omip_left_out.py"), "w") as f:
        f.write("MODULES = %r\n" % (tuple(gathered),))
    if first:
        _freeze("_omip_left_out.py", base_path=marker, opt=3)


_build.omip_left_out = _omip_left_out
