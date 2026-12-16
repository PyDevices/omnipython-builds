# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Pull a file from a Bluetooth FTP server.

List a shared folder, then download a file to the board. The test prints
the file size and SHA-256 so you can compare them with the original.

Needs: Pico W or Pico 2 W with btclassic, and a paired computer or phone
with an OBEX File Transfer server sharing the file.

Run it:

    mcuctl run btclassic_ftp_simpletest.py --follow

Tested on: Pimoroni Pico Plus 2 W with MicroPython
v1.30.0-preview.395.gced2dfa37c and Raspberry Pi 3 Model B+ with BlueZ 5.82.
"""

import hashlib

import btclassic

# Change these to match your setup.
ADDRESS = None  # the server's six-byte address, or None for the last peer
FOLDER = "Download"  # one folder name under the server's root
NAME = "example.bin"
DESTINATION = "received.bin"

# Open the FTP service and show the files it shares.
with btclassic.FileTransfer(btclassic.Bluetooth()) as ftp:
    ftp.connect(ADDRESS)
    ftp.chdir(FOLDER)
    print(ftp.list())

    # Pull the file without holding it all in memory.
    with open(DESTINATION, "wb") as output:
        count = ftp.get(NAME, into=output)

# Hash the saved file a block at a time, just as it was received.
digest = hashlib.sha256()
with open(DESTINATION, "rb") as saved:
    while True:
        chunk = saved.read(1024)
        if not chunk:
            break
        digest.update(chunk)
print("%s: %d bytes, SHA-256 %s" % (DESTINATION, count, digest.digest().hex()))
