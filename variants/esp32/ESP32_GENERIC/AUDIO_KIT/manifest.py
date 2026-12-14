# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The Audio Kit carries the port's modules and the app libraries that Home and
# Bluetooth Receiver import. The app and the board config install with omip.
# The icons font is stored deflated and inflated into PSRAM at import.
# The kit leaves out the radio providers it cannot use and the libraries the
# receiver does not need.
import os

_named = {n.strip() for n in os.environ.get("OMNIPYTHON_MODULES", "").split(",")}
_missing = [n for n in ("ttfio", "icons") if n not in _named and "all" not in _named]
if _missing:
    raise ValueError(
        "AUDIO_KIT includes applibs.app, which draws with icons: add %s to --modules" % ",".join(_missing)
    )

include(
    "../../../../modules/manifest.py",
    module_options={
        "icons": {"deflate": True},
        "omnipython": {
            "leave_out": (
                "hmilink", "medialink", "omnipython.mp4mux", "usb_hid",
                "endpointkit.providers.bthid", "endpointkit.providers.lora", "endpointkit.providers.thread",
            )
        },
    },
)
include("../../../../modules/library.py")

include("../../../../modules/library_modules.py", listing=os.path.abspath("library-modules.txt"))

# Keep the writable filesystem's boot and first-format code available for
# serial recovery even when the ROMFS cannot mount. The installer looks for
# _omip_left_out only in frozen modules when restoring or updating an app.
include(
    "../../../../modules/romfs_manifest.py",
    keep=("_boot.py", "flashbdev.py", "inisetup.py", "_omip_left_out.py"),
)
