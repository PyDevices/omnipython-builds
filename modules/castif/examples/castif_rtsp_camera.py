# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Stream the board's camera over RTSP, as a network camera does.

The PPA scales each camera frame straight into the server's own buffer, in
the encoder's YUV420, so the CPU copies nothing and converts nothing. The
server encodes H.264 and sends it from a task on core 0. Open the address it prints in VLC, ffplay, a phone's VLC app, or a
recorder that takes an RTSP address.

Needs: an ESP32-P4 board with a MIPI-CSI camera, set up in board_config, on
Wi-Fi, and firmware built with castif, h264enc and ppa.

Run it:

    mpremote run castif_rtsp_camera.py
    ffplay -rtsp_transport tcp rtsp://BOARD-IP:8554/

Tested on: (filled in once it has run on a board)
"""

import time

import board_config
import castif
import network

# Change these to match your setup.
WIDTH = 1280  # the stream's size: multiples of 16
HEIGHT = 720
FPS = 25
BITRATE = 2_000_000  # bits per second, shared by every viewer

camera = board_config.camera
rtsp = castif.Rtsp(WIDTH, HEIGHT, fps=FPS, bitrate=BITRATE, yuv420=True)
rtsp.start()
print("rtsp://%s:8554/" % network.WLAN(network.STA_IF).ifconfig()[0])

try:
    last = time.ticks_ms()
    while True:
        # Fill the frame the server encodes next, when it's ready for one.
        # It asks for frames only while someone watches.
        buf = rtsp.buffer()
        if buf is None:
            time.sleep_ms(5)
        elif camera.capture_scaled(buf, WIDTH, HEIGHT, yuv420=True):
            rtsp.offer()

        # Every ten seconds, say how many are watching and how it's going.
        if time.ticks_diff(time.ticks_ms(), last) > 10_000:
            last = time.ticks_ms()
            stats = rtsp.stats()
            print("%d watching, %d frames, %d lost to slow viewers" % (stats["viewers"], stats["frames"], stats["drops"]))
finally:
    # Give the encoder and the camera back for the next program.
    rtsp.close()
    camera.deinit()
