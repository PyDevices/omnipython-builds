# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check portable I2S keywords and microphone playback on Unix."""

import audiobusio
import audioi2sin


def check_keywords(driver, options):
    for name, value in options.items():
        try:
            device = driver(12, 10, 9, **{name: value})
        except TypeError:
            continue
        device.deinit()
        raise AssertionError("%s accepted %s" % (driver, name))


check_keywords(audiobusio.I2SOut, {
    "port": 0, "sample_rate": 16000, "main_clock_fs": 256,
    "sink": None, "data_in": 11,
})
check_keywords(audioi2sin.I2SIn, {
    "port": 0, "main_clock_fs": 256, "source": None, "take": 0,
})
print("Portable constructors refused all driver options")

# Keep the portable playback path covered when file sinks use audioutility.
with audioi2sin.I2SIn(12, 10, 9, sample_rate=16000) as mic:
    with audiobusio.I2SOut(1, 0, 2, main_clock=None) as out:
        out.play(mic)
        assert out.playing
        out.pause()
        assert out.paused
        out.resume()
        assert not out.paused
        out.stop()
        assert not out.playing
print("Portable microphone playback passed")
