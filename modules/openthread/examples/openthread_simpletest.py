# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Form a Thread network on the board and lead it.

Starts OpenThread on the chip's own 802.15.4 radio, makes a new network,
and brings the board up on it. With no other node of the network in range
the board forms it and becomes its leader. It prints the network's name,
channel and IDs, the board's IPv6 addresses, and the dataset another board
needs to join, then sends a hello to every node.

Needs: an ESP32-S31 board with firmware built with openthread
(``--modules all,openthread``).

Run it:

    mpremote run openthread_simpletest.py

Tested on: Waveshare ESP32-S31-Touch-LCD-4.3C on OmniPython firmware
v1.30.0-preview.322 built with openthread: leader on channel 25.
"""

import time

import openthread

# Change these to match your setup.
NAME = "example"  # the network's name
CHANNEL = 25  # 11 to 26; 25 and 26 stay clear of Wi-Fi channels 1, 6, 11
PORT = 4242  # the UDP port nodes talk on

# Start the stack, give it a new network, and come up on it.
openthread.start()
openthread.dataset(openthread.dataset_new(NAME, channel=CHANNEL))
openthread.up(True)

# Wait for the board to lead the network; it starts out detached.
for _ in range(30):
    if openthread.role() in ("leader", "router", "child"):
        break
    time.sleep(1)
print("Role:", openthread.role())
print("Network:", openthread.info())
print("Addresses:", openthread.addresses())
print("Dataset for other boards:", openthread.dataset().hex())

# Send a hello to every node on the network.
openthread.udp_open(PORT)
openthread.udp_send("ff03::1", PORT, b"hello")
print("Sent a hello to ff03::1")
