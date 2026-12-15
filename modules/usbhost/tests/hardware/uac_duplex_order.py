# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check both opening orders on a USB sound card behind a high-speed hub.

Connect one full-speed headset or sound card to a high-speed hub on an
ESP32-P4 or ESP32-S31. Leave both interfaces idle. The test sends silence
and discards the microphone samples. No loopback cable is needed.

    mcuctl run --follow -d COM4 tests/hardware/uac_duplex_order.py

A 48 kHz stereo speaker sends 192 bytes per millisecond. The hub takes
those bytes in two parts. A microphone opened second used to start in
the same microframe as the last four bytes and lose most of its packets.
"""

import time

import usb.core
import usb.util
from usbdev.host.audio import Microphone, Speaker


def exchange(out, mic, ms):
    quiet = bytes(8192)
    buf = bytearray(8192)
    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < ms:
        out.write(quiet)
        mic.read(buf)
        time.sleep_ms(4)
    return time.ticks_diff(time.ticks_ms(), start)


def check(dev, speaker_first):
    out = Speaker(dev, rate=48000, channels=2, bits=16, ring_ms=250)
    mic = Microphone(dev, rate=48000, channels=1, bits=16, ring_ms=250)
    print("Speaker first" if speaker_first else "Microphone first",
          out.stream.max_packet, mic.stream.max_packet)
    first, second = (out, mic) if speaker_first else (mic, out)
    first.start()
    try:
        second.start()
        try:
            exchange(out, mic, 500)
            before = out.stats(), mic.stats()
            ms = exchange(out, mic, 5000)
            after = out.stats(), mic.stats()
        finally:
            second.stop()
    finally:
        first.stop()
    ok = True
    for label, a, b in zip(("out", "in"), before, after):
        delta = [end - start for start, end in zip(a, b)]
        print(label, ms, "ms, packets, bytes, dropped, starved, errors, empty", delta)
        if abs(delta[0] - ms) > ms // 100 or not delta[1] or any(delta[2:]):
            ok = False
    return ok


def main():
    if not usb.core.running():
        usb.core.start(classes=("uac",))
    if usb.core.stats()["full_speed"]:
        raise RuntimeError("Start the host at high speed to exercise split transactions")
    for _ in range(60):
        dev = usb.core.find(custom_match=lambda d: Speaker.match(d) and Microphone.match(d))
        if dev is not None:
            break
        time.sleep_ms(250)
    else:
        raise RuntimeError("Connect a USB sound card with a speaker and microphone")
    if dev.speed != usb.util.SPEED_FULL:
        raise RuntimeError("Use a full-speed sound card")
    speaker_first = check(dev, True)
    mic_first = check(dev, False)
    if not (speaker_first and mic_first):
        raise AssertionError("USB audio lost packets")
    print("Both opening orders passed")


main()
