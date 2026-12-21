# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""gifio on MicroPython: round trips, errors, memory and times. Runs on unix and on boards.

    micropython test_gifio.py [--out DIR]

Bars fixed before the first run:

- a frame GifWriter wrote comes back from OnDiskGif as the writer's palette
  entry for each pixel, truncated to RGB565, in every colorspace;
- next_frame() returns each frame's delay and starts over after the last;
- bitmap is one bytearray of width * height * 2 bytes for the object's life;
- a path, an open binary file and a BytesIO each work, for both classes;
- a file cut short anywhere but after a whole frame raises ValueError, and a
  file with any one byte changed raises ValueError or plays: none crashes;
- bad arguments raise, and a deinited object raises ValueError;
- a canvas of more than 1,073,741,823 pixels raises ValueError before any
  memory is taken, from both classes: its bitmap's size would not fit a
  32-bit count of bytes;
- duration stops at 2,147,483.647 s for a file whose delays add up to more;
- an OnDiskGif takes under 26 KB plus its bitmap;
- a file with transparent frames and each way of removing a frame, held in
  this test as bytes, plays to the pixels worked out by hand beside it.

With --out, the written files and their source pixels go there for
check_gifio_pillow.py, which reads them with Pillow on the PC.
"""

import gc
import io
import json
import os
import sys
import time

import gifio

OUT = None
_argv = getattr(sys, "argv", [])
if "--out" in _argv:
    OUT = _argv[_argv.index("--out") + 1]
    try:
        os.mkdir(OUT)
    except OSError:
        pass    # it is there already
SCRATCH = OUT if OUT else "."

SPACES = {"RGB565": gifio.RGB565, "RGB565_SWAPPED": gifio.RGB565_SWAPPED, "BGR565": gifio.BGR565,
          "BGR565_SWAPPED": gifio.BGR565_SWAPPED, "GS8": gifio.GS8}


def expect_raises(kind, call, text=""):
    try:
        call()
    except kind as e:
        assert text in str(e), "%r lacks %r" % (str(e), text)
        return
    raise AssertionError("no %s" % kind.__name__)


def picture(w, h, space, seed):
    """Pixels in `space`: a gradient with some noise on it."""
    s = seed * 7919 + 1
    if space == "GS8":
        buf = bytearray(w * h)
        for i in range(w * h):
            s = (s * 1103515245 + 12345) & 0x7FFFFFFF
            buf[i] = ((i % w) * 255 // max(w - 1, 1) + (s >> 16) % 9) & 0xFF
        return buf
    buf = bytearray(w * h * 2)
    for y in range(h):
        for x in range(w):
            s = (s * 1103515245 + 12345) & 0x7FFFFFFF
            v = ((x * 31 // max(w - 1, 1)) << 11) | ((y * 63 // max(h - 1, 1)) << 5) | ((s >> 16) & 31)
            i = (y * w + x) * 2
            if space.endswith("_SWAPPED"):
                buf[i], buf[i + 1] = v >> 8, v & 0xFF
            else:
                buf[i], buf[i + 1] = v & 0xFF, v >> 8
    return buf


def quantised(buf, w, h, space):
    """What OnDiskGif shows for a frame GifWriter wrote without dithering."""
    out = bytearray(w * h * 2)
    for i in range(w * h):
        if space == "GS8":
            level = ((buf[i] >> 1) * 510 + 127) // 254
            r = g = b = level
        else:
            v = buf[2 * i] | (buf[2 * i + 1] << 8)
            if space.endswith("_SWAPPED"):
                v = ((v & 0xFF) << 8) | (v >> 8)
            r = ((v >> 14) & 3) * 85
            g = (((v >> 8) & 7) * 510 + 7) // 14
            b = ((v >> 3) & 3) * 85
            if space.startswith("BGR"):
                r, b = b, r
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[2 * i], out[2 * i + 1] = v & 0xFF, v >> 8
    return out


def write_case(cases, name, w, h, space, delays, loop=True, dither=False, stream=False):
    """Write a GIF of len(delays) frames; return its path and the frames."""
    path = SCRATCH + "/" + name + ".gif"
    frames = [picture(w, h, space, 1 + i) for i in range(len(delays))]
    target = open(path, "wb") if stream else path
    with gifio.GifWriter(target, w, h, SPACES[space], loop=loop, dither=dither) as writer:
        for frame, delay in zip(frames, delays):
            writer.add_frame(frame, delay)
    if stream:
        target.close()
    if OUT:
        for i, frame in enumerate(frames):
            with open("%s/%s.f%d.raw" % (OUT, name, i), "wb") as f:
                f.write(frame)
    cases.append({"name": name, "width": w, "height": h, "colorspace": space, "delays": delays,
                  "loop": loop, "dither": dither})
    return path, frames


# A 4x4 file from make_corpus.py: red, green, blue and a transparent colour,
# with blue as the background colour. Frame 0 covers the top three rows and is
# removed to the background. Frame 1 has transparent pixels and is removed to
# the background. Frame 2 has them and is put back to what was there. Frame 3
# has no graphic control extension.
TRANSPARENT_GIF = (
    b"GIF89a\x04\x00\x04\x00\xf1\x02\x00\xff\x00\x00\x00\xff\x00\x00\x00\xff\xff\xff\xff"
    b"!\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    b"!\xf9\x04\x08\x05\x00\x00\x00,\x00\x00\x00\x00\x04\x00\x03\x00\x00\x02\x05\x04\x12\x86\xc2R\x00"
    b"!\xf9\x04\t\x00\x00\x03\x00,\x01\x00\x01\x00\x02\x00\x02\x00\x00\x02\x03\xcc\x06\x05\x00"
    b"!\xf9\x04\r\x07\x00\x03\x00,\x02\x00\x00\x00\x02\x00\x02\x00\x00\x02\x03\x04\x06\x05\x00"
    b",\x00\x00\x03\x00\x04\x00\x01\x00\x00\x02\x02\x8cS\x00;")
# What bitmap holds after each next_frame(), and the delay it returns in
# hundredths. R, G and B are the colours and "." is an empty pixel, 0.
TRANSPARENT_PLAYS = (
    (("RRGG", "RRGG", "BBBB", "...."), 5),     # the canvas starts empty
    (("BBBB", "BGBB", "BBRB", "...."), 10),    # frame 0 gone to blue; a delay of 0 plays as 0.1 s
    (("BBRR", "B..R", "B..B", "...."), 7),     # frame 1 gone to empty: it had transparent pixels
    (("BBBB", "B..B", "B..B", "GGGG"), 0),     # frame 2 put back; no extension, no delay
    (("RRGG", "RRGG", "BBBB", "...."), 5),     # round again, on an empty canvas
)


def big_canvas(width, height):
    """A 36-byte GIF with one 1x1 frame at (0, 1) on a canvas of that size."""
    return (b"GIF89a" + width.to_bytes(2, "little") + height.to_bytes(2, "little") + b"\x80\x00\x00"
            + b"\x00\x00\x00\xff\xff\xff" + b",\x00\x00\x01\x00\x01\x00\x01\x00\x00"
            + b"\x02\x02\x4c\x01\x00" + b";")


def small_gif():
    """A two-frame 8x8 GIF, as bytes."""
    f = io.BytesIO()
    with gifio.GifWriter(f, 8, 8, gifio.RGB565) as writer:
        writer.add_frame(picture(8, 8, "RGB565", 1), 0.1)
        writer.add_frame(picture(8, 8, "RGB565", 2), 0.2)
    return f.getvalue()


def play(data):
    """Play every frame of a GIF held in bytes, twice round."""
    with gifio.OnDiskGif(io.BytesIO(data)) as gif:
        for _ in range(gif.frame_count * 2):
            gif.next_frame()


def main():
    t0 = time.ticks_ms()
    cases = []

    print("== 1. the constants are the shared pixel-format numbers")
    assert gifio.RGB565 == 1 and gifio.GS8 == 6 and gifio.L8 == gifio.GS8
    assert len(set(SPACES.values())) == 5
    assert isinstance(gifio.__revision__, str) and gifio.__revision__
    print("RGB565 1, GS8 and L8 6, revision", gifio.__revision__)

    print("== 2. GifWriter to OnDiskGif, every colorspace")
    for space in sorted(SPACES):
        path, frames = write_case(cases, "rt_" + space.lower(), 37, 21, space, [0.1, 0.25, 0.07])
        with gifio.OnDiskGif(path) as gif:
            assert (gif.width, gif.height, gif.frame_count) == (37, 21, 3)
            assert gif.palette is None
            bitmap = gif.bitmap
            assert isinstance(bitmap, bytearray) and len(bitmap) == 37 * 21 * 2
            assert bitmap == bytes(len(bitmap)), "the canvas starts empty"
            got = []
            for i in range(5):
                got.append(round(gif.next_frame() * 100))
                assert gif.bitmap is bitmap, "one bitmap for the object's life"
                assert bitmap == quantised(frames[i % 3], 37, 21, space), "%s frame %d" % (space, i)
            assert got == [10, 25, 7, 10, 25], got
            assert abs(gif.duration - 0.42) < 1e-6 and abs(gif.min_delay - 0.07) < 1e-6
            assert abs(gif.max_delay - 0.25) < 1e-6
            assert bytes(memoryview(gif.bitmap)[:4]) == bytes(bitmap[:4])
        print(space, "three frames back as written, and round again")

    print("== 3. the writer's options")
    write_case(cases, "w_dither", 64, 48, "RGB565", [0.1, 0.1], dither=True)
    write_case(cases, "w_dither_bgr_swapped", 31, 17, "BGR565_SWAPPED", [0.05], dither=True)
    write_case(cases, "w_noloop", 16, 16, "RGB565", [0.5, 0.5], loop=False)
    write_case(cases, "w_stream", 20, 10, "GS8", [0.02, 0.03], stream=True)
    write_case(cases, "w_long_delay", 4, 4, "RGB565", [655, 0.29])
    # A frame that ends on a sub-block's last pixel, one short of it and one past.
    for w, h in ((1, 1), (126, 1), (125, 1), (127, 1), (126, 8), (9, 113), (1, 300)):
        write_case(cases, "w_%dx%d" % (w, h), w, h, "RGB565", [0.1])
    path, frames = write_case(cases, "w_nodelay", 5, 5, "RGB565", [0, 0])
    with gifio.OnDiskGif(path) as gif:
        assert gif.next_frame() == 0 and gif.duration == 0, "a frame written with no delay has none"
    if OUT:
        with open(OUT + "/written.json", "w") as f:
            json.dump(cases, f)
    print("%d files written" % len(cases))

    print("== 4. files and streams")
    good = small_gif()
    assert good[:6] == b"GIF89a" and good[-1:] == b";"
    path = SCRATCH + "/gifio_small.gif"
    with open(path, "wb") as f:
        f.write(good)
    with open(path, "rb") as f:
        gif = gifio.OnDiskGif(f)
        gif.next_frame()
        first = bytes(gif.bitmap)
        gif.deinit()
        f.seek(0)
        assert f.read(3) == b"GIF", "a stream you opened stays open"
    stream = io.BytesIO(good)
    with gifio.OnDiskGif(stream) as gif:
        gif.next_frame()
        assert bytes(gif.bitmap) == first
    expect_raises(TypeError, lambda: gifio.OnDiskGif(open(path, "r")), "byte mode")
    expect_raises(OSError, lambda: gifio.OnDiskGif(SCRATCH + "/gifio_no_such_file.gif"))
    expect_raises(TypeError, lambda: gifio.GifWriter(io.StringIO(), 8, 8, gifio.RGB565), "byte mode")
    target = io.BytesIO()
    writer = gifio.GifWriter(target, 8, 8, gifio.RGB565)
    writer.add_frame(bytes(128))
    writer.deinit()
    writer.deinit()
    assert target.getvalue()[-1:] == b";", "deinit() ends the file and leaves a stream open"
    print("a path, a file and a BytesIO each work")

    print("== 5. deinit and the context manager")
    gif = gifio.OnDiskGif(path)
    kept = gif.bitmap
    gif.next_frame()
    with gif as inside:
        assert inside is gif
    for name in ("width", "height", "bitmap", "palette", "duration", "frame_count", "min_delay", "max_delay"):
        expect_raises(ValueError, lambda: getattr(gif, name), "deinitialized")
    expect_raises(ValueError, gif.next_frame, "deinitialized")
    gif.deinit()
    assert bytes(kept) == first, "a bitmap you kept still holds the last frame"
    expect_raises(AttributeError, lambda: setattr(gif, "width", 3))
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128)), "deinitialized")
    gif = gifio.OnDiskGif(path)
    gif.bitmap.append(0)
    expect_raises(ValueError, gif.next_frame, "resized")
    gif.deinit()
    print("each raises ValueError once deinited")

    print("== 6. bad arguments")
    expect_raises(TypeError, lambda: gifio.GifWriter(io.BytesIO(), 8, 8, 3), "colorspace")
    expect_raises(ValueError, lambda: gifio.GifWriter(io.BytesIO(), 0, 8, gifio.RGB565), "width")
    expect_raises(ValueError, lambda: gifio.GifWriter(io.BytesIO(), 8, 70000, gifio.RGB565), "height")
    writer = gifio.GifWriter(io.BytesIO(), 8, 8, gifio.RGB565)
    expect_raises(IndexError, lambda: writer.add_frame(bytes(127)), "smaller")
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128), -1), "delay")
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128), 656), "delay")
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128), float("nan")), "delay")
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128), float("inf")), "delay")
    expect_raises(ValueError, lambda: writer.add_frame(bytes(128), float("-inf")), "delay")
    # 32768 x 32768 is one pixel too many, and 46341 x 46341 is the smallest
    # square whose bitmap's size wraps to a small number in 32 bits.
    for w, h in ((32768, 32768), (46341, 46341), (65535, 65535), (65535, 16385)):
        expect_raises(ValueError, lambda: gifio.GifWriter(io.BytesIO(), w, h, gifio.RGB565), "too large")
        expect_raises(ValueError, lambda: gifio.GifWriter(io.BytesIO(), h, w, gifio.GS8), "too large")
    expect_raises(TypeError, lambda: gifio.OnDiskGif())
    expect_raises(OSError, lambda: gifio.OnDiskGif(5))      # not a path, not a stream
    print("each raises, naming the problem")

    print("== 7. files that are not GIFs, cut short, or damaged")
    expect_raises(ValueError, lambda: play(b""), "not a GIF")
    expect_raises(ValueError, lambda: play(b"GIF89a"), "not a GIF")
    expect_raises(ValueError, lambda: play(b"\x89PNG\r\n\x1a\n" + bytes(64)), "not a GIF")
    expect_raises(ValueError, lambda: play(good[:13 + 384 + 19] + b";"), "no frames")
    outside = bytearray(good)
    at = 13 + 384 + 19 + 8      # the first image descriptor
    assert outside[at] == 0x2C
    outside[at + 1] = 1         # x = 1, so the frame's right edge is off the canvas
    expect_raises(ValueError, lambda: play(bytes(outside)), "outside the canvas")
    code = bytearray(good)
    code[at + 10] = 12          # the LZW code size
    expect_raises(ValueError, lambda: play(bytes(code)), "code size")
    for w, h in ((32768, 32768), (46341, 46341), (65535, 65535), (16385, 65535)):
        expect_raises(ValueError, lambda: gifio.OnDiskGif(io.BytesIO(big_canvas(w, h))), "too large")
    # The largest canvas allowed is refused only for want of memory, if at all.
    try:
        gifio.OnDiskGif(io.BytesIO(big_canvas(32767, 32768))).deinit()
    except MemoryError:
        pass
    # 3,300 frames of 655.35 s add up to more milliseconds than 31 bits hold.
    long_path = SCRATCH + "/gifio_long.gif"
    with open(long_path, "wb") as f:
        f.write(big_canvas(1, 2)[:19])
        one = b"!\xf9\x04\x00\xff\xff\x00\x00" + big_canvas(1, 2)[19:-1]
        for _ in range(33):
            f.write(one * 100)
        f.write(b";")
    with gifio.OnDiskGif(long_path) as gif:
        assert gif.frame_count == 3300
        assert abs(gif.duration - 2147483.647) < 1, gif.duration
        assert abs(gif.max_delay - 655.35) < 0.01 and abs(gif.min_delay - 655.35) < 0.01
        assert abs(gif.next_frame() - 655.35) < 0.01
    os.remove(long_path)
    print("a canvas too large is refused; 3,300 long frames: duration stops at 2,147,483.647 s")
    # 509 graphic control extensions before a frame with a 256-colour palette
    # of its own: the palette is read whole, into its own place.
    colours = bytes((i * 7 + c * 85) & 255 for i in range(256) for c in range(3))
    many = (b"GIF89a\x01\x00\x01\x00\x70\x00\x00" + b"!\xf9\x04\x00\x07\x00\x00\x00" * 509
            + b",\x00\x00\x00\x00\x01\x00\x01\x00\x87" + colours
            + b"\x08\x04\x00\x91\x05\x04" + b"\x00;")
    with gifio.OnDiskGif(io.BytesIO(many)) as gif:
        for _ in range(3):
            assert abs(gif.next_frame() - 0.07) < 0.001
            r, g, b = colours[600:603]
            pixel = gif.bitmap[0] | gif.bitmap[1] << 8
            assert pixel == (r >> 3) << 11 | (g >> 2) << 5 | b >> 3, pixel
    print("509 extensions before a 256-colour palette: plays, colour 200")
    # A file that changes after it was opened is refused, not played into a
    # bitmap sized for the old one.
    at = 13 + 384 + 19 + 8      # the first image descriptor
    for change in ("wider", "taller", "frame", "zeros", "longer"):
        stream = io.BytesIO(good)
        gif = gifio.OnDiskGif(stream)
        for _ in range(gif.frame_count):
            gif.next_frame()
        changed = bytearray(good)
        if change == "wider":
            changed[6:8] = (2000).to_bytes(2, "little")
            changed[at + 5:at + 7] = (2000).to_bytes(2, "little")
        elif change == "taller":
            changed[8:10] = (2000).to_bytes(2, "little")
            changed[at + 7:at + 9] = (2000).to_bytes(2, "little")
        elif change == "frame":
            changed[at + 5:at + 7] = (2000).to_bytes(2, "little")
        elif change == "zeros":
            changed[at + 12:] = bytes(len(good) - at - 12)
        else:
            changed = changed[:-1] + changed[13 + 384 + 19:]
        stream.seek(0)
        stream.write(changed)
        if change == "longer":
            for _ in range(gif.frame_count * 2):    # the frames it counted, again
                gif.next_frame()
        elif change in ("wider", "taller"):
            expect_raises(ValueError, gif.next_frame, "changed")
        elif change == "frame":
            expect_raises(ValueError, gif.next_frame, "corrupt")
        else:
            try:
                for _ in range(gif.frame_count * 2):
                    gif.next_frame()
            except ValueError:
                pass
        gif.deinit()
    print("a stream changed after it was opened: a new canvas or a larger frame is refused")
    played = refused = 0
    for cut in range(len(good)):
        try:
            play(good[:cut])
            played += 1
        except ValueError:
            refused += 1
    # A file may stop after a whole frame: after the first, or missing only its trailer.
    assert played == 2 and refused == len(good) - 2, (played, refused)
    print("cut at each of %d bytes: %d refused, %d played (the two that end on a whole frame)"
          % (len(good), refused, played))
    s = 99
    played = refused = 0
    for trial in range(3000):
        s = (s * 1103515245 + 12345) & 0x7FFFFFFF
        where = (s >> 8) % len(good)
        if 13 <= where < 13 + 384 and trial % 8:
            where = 13 + 384 + where % (len(good) - 13 - 384)    # mostly past the palette
        damaged = bytearray(good)
        damaged[where] ^= 1 + (s >> 3) % 255
        try:
            play(bytes(damaged))
            played += 1
        except ValueError:
            refused += 1
    print("one byte changed, 3000 ways: %d refused, %d played, none crashed" % (refused, played))
    assert refused > 100 and played > 100

    print("== 8. memory")
    gif = writer = target = stream = kept = first = None
    gc.collect()
    before = gc.mem_alloc()
    gif = gifio.OnDiskGif(path)
    gc.collect()
    held = gc.mem_alloc() - before
    bitmap_bytes = gif.width * gif.height * 2
    gif.deinit()
    gc.collect()
    after = gc.mem_alloc() - before
    print("an 8x8 OnDiskGif holds %d bytes, %d without its bitmap; %d after deinit()"
          % (held, held - bitmap_bytes, after))
    assert held - bitmap_bytes < 26000, held
    assert after < 1000, after
    gif = None
    target = io.BytesIO()
    gc.collect()
    before = gc.mem_alloc()
    writer = gifio.GifWriter(target, 320, 240, gifio.RGB565)
    gc.collect()
    held = gc.mem_alloc() - before
    print("a 320x240 GifWriter holds %d bytes" % held)
    assert held < 2500, held
    writer.deinit()

    print("== 9. transparency and each way of removing a frame")
    letters = {0xF800: "R", 0x07E0: "G", 0x001F: "B", 0: "."}
    with gifio.OnDiskGif(io.BytesIO(TRANSPARENT_GIF)) as gif:
        assert (gif.width, gif.height, gif.frame_count) == (4, 4, 4)
        assert round(gif.duration * 100) == 22 and gif.min_delay == 0
        assert round(gif.max_delay * 100) == 10
        for n, (rows, delay) in enumerate(TRANSPARENT_PLAYS):
            assert round(gif.next_frame() * 100) == delay, "play %d's delay" % n
            bitmap = gif.bitmap
            got = tuple("".join(letters.get(bitmap[i] | (bitmap[i + 1] << 8), "?")
                                for i in range(y * 8, y * 8 + 8, 2)) for y in range(4))
            assert got == rows, "play %d: %s, not %s" % (n, got, rows)
    print("four frames and the first again, as worked out by hand")

    print("== 10. time")
    w, h = 320, 240
    frame = picture(w, h, "RGB565", 3)
    path = SCRATCH + "/gifio_time.gif"
    t = time.ticks_ms()
    with gifio.GifWriter(path, w, h, gifio.RGB565) as writer:
        for _ in range(4):
            writer.add_frame(frame)
    wrote = time.ticks_diff(time.ticks_ms(), t)
    t = time.ticks_ms()
    with gifio.OnDiskGif(path) as gif:
        opened = time.ticks_diff(time.ticks_ms(), t)
        t = time.ticks_ms()
        for _ in range(8):
            gif.next_frame()
        played = time.ticks_diff(time.ticks_ms(), t)
    print("%dx%d: add_frame %.1f ms, open %d ms, next_frame %.1f ms" % (w, h, wrote / 4, opened, played / 8))
    if not OUT:
        os.remove(path)
        os.remove(SCRATCH + "/gifio_small.gif")
        for case in cases:
            os.remove(SCRATCH + "/" + case["name"] + ".gif")
    print("gifio tests passed, %d ms" % time.ticks_diff(time.ticks_ms(), t0))


main()
