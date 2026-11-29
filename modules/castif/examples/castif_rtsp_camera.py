# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Stream the board's camera and microphone over RTSP, as a network camera does.

The PPA puts each camera frame straight into the server's own buffer, in the
encoder's YUV420, so the CPU copies nothing and converts nothing. The server
encodes H.264 and sends it from a task on core 0. The microphone goes beside
it as G.711, the sound every RTSP viewer plays. Open the address it prints in
VLC, ffplay, a phone's VLC app, or a recorder that takes an RTSP address.

Needs: an ESP32-P4 board with a MIPI-CSI camera, set up in board_config, on
Wi-Fi, and firmware built with castif, h264enc and ppa. The sound needs a
microphone in board_config too; set SOUND = False for video alone.

Run it:

    mpremote run castif_rtsp_camera.py
    ffplay -rtsp_transport tcp rtsp://BOARD-IP:8554/

Tested on: ESP32-P4-EYE (OV2710 at 1920x1080, PDM microphone at 16 kHz),
1280x720 at 25 fps over Wi-Fi to VLC, ffplay, Frigate and VLC on Android;
the sound to VLC, ffplay and Frigate.
"""

import select
import time

import board_config
import castif
import network

# Change these to match your setup.
WIDTH = 1280  # the stream's size: multiples of 16
HEIGHT = 720
FPS = 25
BITRATE = 2_000_000  # bits per second, shared by every viewer
SOUND = True  # send the microphone too

camera = board_config.camera

# The middle of a larger picture, at the stream's size: the PPA copies it
# 1:1 rather than scaling, which keeps up with 25 fps. None scales the whole
# picture instead, to the nearest sixteenth, so it may not fill the frame.
if camera.width >= WIDTH and camera.height >= HEIGHT:
    crop = ((camera.width - WIDTH) // 2, (camera.height - HEIGHT) // 2, WIDTH, HEIGHT)
else:
    crop = None

# The microphone, at its own rate. Polling its machine.I2S once makes each
# read return only the sound already there, so the camera never waits on it.
if SOUND:
    mic = board_config.pcm_in().open()
    poller = select.poll()
    poller.register(mic.i2s, select.POLLIN)
    poller.poll(0)
    rate = mic.format.rate
    chunk = bytearray(rate // 25 * 2)  # up to 40 ms of 16-bit mono a read
    sound = memoryview(chunk)
else:
    rate = 0

rtsp = castif.Rtsp(WIDTH, HEIGHT, fps=FPS, bitrate=BITRATE, yuv420=True, audio_rate=rate)
rtsp.start()
print("rtsp://%s:8554/" % network.WLAN(network.STA_IF).ifconfig()[0])

try:
    last = time.ticks_ms()
    while True:
        # Send the sound that has come in since the last pass, all of it.
        while SOUND:
            n = mic.readinto(chunk)
            if n:
                rtsp.offer_audio(sound[:n])
            if n < len(chunk):
                break

        # Fill the frame the server encodes next, when it's ready for one.
        # It asks for frames only while someone watches.
        buf = rtsp.buffer()
        if buf is None:
            time.sleep_ms(5)
        elif camera.capture_scaled(buf, WIDTH, HEIGHT, yuv420=True, src_rect=crop):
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
    if SOUND:
        mic.close()
