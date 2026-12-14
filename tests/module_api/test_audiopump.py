# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check audiopump._api, its tap and capture slots, and version refusal on Unix.

Build with --modules audiodsp,audioif,btclassic,$PWD/tests/module_api (btclassic
optional) and run builds/unix/standard/micropython tests/module_api/test_audiopump.py.
"""

import struct
import sys

import audiocore
import audiopump
from module_api_test import (
    audiopump_found, audiopump_probe, fake_pump_api, lookup, mic_pull_count)


def refused(fn, *args):
    try:
        fn(*args)
    except ImportError as error:
        print("refused:", error)
    else:
        raise AssertionError((fn, args))


data = audiopump._api
assert isinstance(data, bytes)
magic, version, size = struct.unpack("<IHH", data[:8])
assert magic == 0x4950414D and version == 1
assert size == len(data) == 8 + 4 * struct.calcsize("P")
print("audiopump", hex(magic), version, size)
assert lookup("audiopump", version, size, False)
assert lookup("audiopump", version, size, True)
for required in (False, True):
    refused(lookup, "audiopump", 2, size, required)
    refused(lookup, "audiopump", 1, size + 1, required)

ring = audiopump.Ring(sample_rate=48000, channel_count=2, frames=16, capacity=4)
expected = bytes((i * 37 + 5) & 0xFF for i in range(64))
assert ring.write(expected) == len(expected)
tap = audiopump.Tap(frames=32, channel_count=2)
audiopump.tap(tap)
audiopump.pull(ring, 1, bytearray(audiopump.STATUS_BYTES))
audiopump.tap(None)

frame_bytes, got, cursor, pos, rx = audiopump_probe(tap)
assert frame_bytes == 4
assert got == expected
assert cursor == pos == len(expected)
assert rx == 0


class BadPump:
    pass


class BarePump:
    """audiodsp's audiopump in a firmware without audioif: no table."""


class FakePump:
    """An audiopump whose microphone always has sound."""

    _api = fake_pump_api


class Format:
    rate = 16000
    channels = 1
    bits = 16


class Mic:
    format = Format()


try:
    import btclassic
except ImportError:
    btclassic = None

if btclassic is not None:
    bt = btclassic.Bluetooth()
    hf = btclassic.HandsFree(bt, channels=1)
    hf.uplink(Mic())
    hf.uplink(None)

    # A second HandsFree takes the running one over, microphone included.
    sys.modules["audiopump"] = FakePump
    hf.uplink(Mic())
    second = btclassic.HandsFree(bt, channels=1)
    before = mic_pull_count()
    audiocore.get_buffer(second)
    assert mic_pull_count() > before, "the second HandsFree doesn't read the microphone"
    second.uplink(None)
    before = mic_pull_count()
    audiocore.get_buffer(second)
    assert mic_pull_count() == before, "uplink(None) still reads the microphone"
    second.deinit()
    sys.modules["audiopump"] = audiopump

sys.modules["audiopump"] = BarePump
assert not audiopump_found()
sys.modules["audiopump"] = audiopump
assert audiopump_found()

bad = bytearray(data)
struct.pack_into("<H", bad, 4, 2)
BadPump._api = bad
sys.modules["audiopump"] = BadPump
try:
    refused(audiopump_probe, tap)
    if btclassic is not None:
        hf_bad = btclassic.HandsFree(btclassic.Bluetooth(), channels=1)
        try:
            refused(hf_bad.uplink, Mic())
        finally:
            hf_bad.deinit()
finally:
    sys.modules["audiopump"] = audiopump

print("audiopump API checks passed")
