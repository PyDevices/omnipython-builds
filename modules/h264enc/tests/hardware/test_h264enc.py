# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""h264enc on the ESP32-P4 -- the media Phase 3 encode gate, board half.

Encodes N frames from h264_frames.py (no camera, no cast) at 720x720, 30 fps,
3 Mbit/s, GOP 30, writes the Annex B stream to OUT/h264enc.h264, and checks
what the board can: every encode returns bytes, the first frame and every
30th is an IDR, force_idr() makes the next one an IDR, and a second Encoder
while this one is open raises OSError "busy" without disturbing it.
check_h264_ffmpeg.py then has ffmpeg decode the file on the PC.

Then the same frames through a pipelined Encoder: the first encode() returns
b"", every later one the frame before, flush() the last; the access units
match the plain Encoder's byte for byte up to the forced IDR; and the time a
frame keeps its caller (wall_us) is printed beside the plain one's.

On MicroPython, a 1920x1072 Encoder must take at least its reference rows'
138,240 bytes from internal RAM, where it encodes P-frames about 30% faster.

    run on the board with h264_frames.py beside it (mcuctl probe; see the README),
    MicroPython or CircuitPython, with a /jt folder for the stream
"""

import sys
import time

try:
    from hashlib import sha256
except ImportError:
    sha256 = None

import h264enc

try:
    from time import ticks_diff, ticks_ms
except ImportError:  # CircuitPython: monotonic_ns doesn't wrap
    def ticks_ms():
        return time.monotonic_ns() // 1_000_000

    def ticks_diff(a, b):
        return a - b

import h264_frames as frames

N = 60
OUT = "/jt"


def main():
    t0 = ticks_ms()
    bg = frames.base()
    buf = bytearray(len(bg))
    print("background built in %d ms" % ticks_diff(ticks_ms(), t0))
    enc = h264enc.Encoder(frames.W, frames.H, 30, 30, 3_000_000)
    print("Encoder", enc.width, "x", enc.height)

    # a second user while this one is open
    try:
        h264enc.Encoder(frames.W, frames.H)
        raise AssertionError("a second Encoder opened while the first was open")
    except OSError as e:
        assert "busy" in str(e), e
        print("second Encoder: OSError:", e)

    keys = []
    total = 0
    enc_us = 0
    wall_us = 0
    digests = []
    with open(OUT + "/h264enc.h264", "wb") as f:
        for k in range(N):
            frames.frame(bg, k, buf)
            if k == 45:
                enc.force_idr()
            au = enc.encode(buf)
            assert isinstance(au, bytes) and len(au) > 0
            assert au[:4] == b"\x00\x00\x00\x01" or au[:3] == b"\x00\x00\x01", au[:8]
            if enc.keyframe:
                keys.append(k)
            total += len(au)
            enc_us += enc.stats()["enc_us"] + enc.stats()["ppa_us"]
            wall_us += enc.stats()["wall_us"]
            digests.append(sha256(au).digest() if sha256 else len(au))
            f.write(au)
    st = enc.stats()
    print("frames", st["frames"], "keyframes at", keys, "bytes", total,
          "mean encode+ppa %d us" % (enc_us // N))
    assert keys[0] == 0 and 30 in keys and 45 in keys, keys
    assert st["frames"] == N and st["errors"] == 0

    # the first session is untouched by the refused second one, and close()
    # gives the encoder back
    enc.close()
    again = h264enc.Encoder(160, 96)
    again.encode(bytes(160 * 96 * 2))
    again.close()
    try:
        enc.encode(buf)
        raise AssertionError("encode() after close()")
    except ValueError:
        pass
    print("after close(): a new Encoder opens; the closed one refuses encode()")
    if sys.implementation.name == "micropython":
        reference_rows(bg)
    pipelined(bg, buf, digests, wall_us // N)
    print("h264enc board test passed, %d frames, %.1f s" % (N, ticks_diff(ticks_ms(), t0) / 1000))


def internal_free():
    import esp32
    # each entry is (size, free, largest free, least free); PSRAM is the one
    # region of megabytes, internal RAM the rest
    return sum(r[1] for r in esp32.idf_heap_info(esp32.HEAP_DATA) if r[0] < 4 * 1024 * 1024)


def reference_rows(bg):
    # On a freshly booted board an Encoder keeps its reference rows (1,152 bytes
    # per 16 pixels of width: 138,240 at 1920) in internal RAM, where a 1080p
    # P-frame encodes about 30% faster than with them in PSRAM. CircuitPython's
    # esp_h264 isn't patched for this.
    w, h = 1920, 1072
    n = w * h * 2
    big = bytearray(n + 64 * 12)
    for i in range(0, len(big), len(bg)):
        k = min(len(bg), len(big) - i)
        big[i:i + k] = bg[:k]
    mv = memoryview(big)
    before = internal_free()
    enc = h264enc.Encoder(w, h, 25, 25, 6_000_000, out_size=1024 * 1024)
    taken = before - internal_free()
    p_us = []
    for k in range(13):
        enc.encode(mv[64 * k:64 * k + n])
        if not enc.keyframe:
            p_us.append(enc.stats()["enc_us"])
    enc.close()
    del big, mv
    p_us.sort()
    print("1080p Encoder took %d bytes of internal RAM; P-frame encode, median of %d: %.1f ms"
          % (taken, len(p_us), p_us[len(p_us) // 2] / 1000))
    assert taken >= 138_240, "the reference rows are not in internal RAM (%d bytes taken)" % taken


def pipelined(bg, buf, digests, plain_wall_us):
    # The same frames, pipelined, without the forced IDR: up to frame 44 the
    # two streams must be the same bytes.
    enc = h264enc.Encoder(frames.W, frames.H, 30, 30, 3_000_000, pipeline=True)
    assert enc.pipeline
    aus = []
    wall_us = 0
    for k in range(N):
        frames.frame(bg, k, buf)
        au = enc.encode(buf)
        wall_us += enc.stats()["wall_us"]
        if k == 0:
            assert au == b"", "the first pipelined encode() returned %d bytes" % len(au)
        else:
            assert len(au) > 0 and au[:3] in (b"\x00\x00\x00", b"\x00\x00\x01"), au[:8]
            aus.append(au)
    aus.append(enc.flush())
    assert enc.flush() == b"", "a second flush() returned bytes"
    st = enc.stats()
    assert len(aus) == N and st["frames"] == N and st["errors"] == 0, (len(aus), st)
    for k in range(45):
        got = sha256(aus[k]).digest() if sha256 else len(aus[k])
        assert got == digests[k], "pipelined frame %d differs from the plain encode" % k
    assert enc.close() == b""
    print("pipelined: %d frames, the same bytes as the plain Encoder up to frame 44" % N)
    print("mean wall per frame: plain %d us, pipelined %d us" % (plain_wall_us, wall_us // N))


main()
