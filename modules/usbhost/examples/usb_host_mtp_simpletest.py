# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List a phone's photos and save the first one.

List the camera folder and copy one photo to the host. Unlock the
phone, select File transfer and allow access before running.

Needs: an Android phone and MicroPython with usbhost and usbdev-host-mtp,
or CPython with omnipython-desktop, PyUSB and libusb.
Tap Allow on the phone and run again if it said no storage was shared.

Run it:

    mcuctl run --follow examples/usb_host_mtp_simpletest.py
    mcuctl get /photo.jpg photo.jpg
    python examples/usb_host_mtp_simpletest.py

Success is a list of photos and a copy of the first one in photo.jpg.

Tested on: CPython 3.12.3 and unix MicroPython v1.30.0-preview.395,
both without a matching device.
"""

import time

import usb.core
from usbdev.host.mtp import MTP

# Change these to match your setup.
FILENAME = "/photo.jpg"

# A board needs time to enumerate devices. PyUSB uses the running host.
board = hasattr(usb.core, "start")
if board:
    usb.core.start()
try:
    if board:
        time.sleep(3)
    device = usb.core.find(custom_match=MTP.match)
    if device is None:
        print("No MTP device found")
    else:
        phone = MTP(device)
        print("Phone:", phone.device_info()[:2])

        # List the camera folder's pictures, and copy the first to a file.
        photos = phone.photos()
        for handle in photos:
            info = phone.info(handle)
            print(info.name, info.size, "bytes")
        if photos:
            # A computer may not allow writes to its root directory.
            filename = FILENAME if board else FILENAME.lstrip("/")
            size = phone.get(photos[0], filename)
            print("Saved", size, "bytes to", filename)
        phone.close()
finally:
    if board:
        usb.core.stop()
