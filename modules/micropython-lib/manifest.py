# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# The packages from micropython-lib that OmniPython's APIs lean on, frozen in so
# an OmniPython firmware never asks anyone to mip.install them first (on stock
# MicroPython you install them from micropython-lib's index, then ours):
#
#   aioble                       bledev's BLE, on boards
#   sdcard, bmi270               the SD cards and IMUs the board configs use
#   usb-device and its classes   usb.device, for the USB packages and midiports
#   __future__                   from __future__ import annotations
#
# They come from the micropython-lib checkout the MicroPython tree carries,
# whose files MicroPython's manifest tool resolves with require(). The device
# classes go in as a set: a frozen usb.device hides any usb/device/ in /lib (a
# package is found once, not merged across sys.path).
# A board with no native USB (the classic ESP32) can leave the usb.device
# packages out with usb_device=False: nothing there can use them, and they
# stay installable with mip or omip.
options.defaults(usb_device=True)
for _pkg in ("aioble", "sdcard", "bmi270", "__future__"):
    require(_pkg)
if options.usb_device:
    for _pkg in (
        "usb-device",
        "usb-device-cdc",
        "usb-device-hid",
        "usb-device-keyboard",
        "usb-device-midi",
        "usb-device-mouse",
    ):
        require(_pkg)

# The frozen usb package also hides every other usb/ in /lib, so our USB
# packages, which install there, can't be added with mip on this firmware.
# They go in with it: the device classes always (they need only usb.device),
# and usb.core with the host classes when the build carries usbhost, whose
# _usbhost they run on. usb-host-endpoints brings endpointkit with it: it is
# what lets an app find a keyboard or speaker on the host port by kind.
import os

include("../library.py")
if options.usb_device:
    for _pkg in ("usb-device-audio", "usb-device-video", "usb-device-msc", "usb-device-net"):
        require(_pkg, library="omnipython-lib")
_names = [n.strip() for n in os.environ.get("OMNIPYTHON_MODULES", "").split(",")]
_usbhost = os.path.realpath("../usbhost")
if any(n in ("all", "usbhost") or os.path.realpath(n) == _usbhost for n in _names if n):
    for _pkg in (
        "usb-core",
        "usb-host-audio",
        "usb-host-video",
        "usb-host-net",
        "usb-host-hid",
        "usb-host-msc",
        "usb-host-cdc",
        "usb-host-mtp",
        "usb-host-dfu",
        "usb-host-endpoints",
    ):
        require(_pkg, library="omnipython-lib")
