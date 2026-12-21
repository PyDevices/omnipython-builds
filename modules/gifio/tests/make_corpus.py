# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Write the GIFs check_gifio_pillow.py plays, with CPython.

    python make_corpus.py DIR

Every file comes from the small encoder here, so each feature of the format
is under the test's control: transparency, the four disposal methods, local
palettes, interlacing, frames smaller than the canvas, odd sizes, comment and
application blocks, and LZW streams that fill the code table. DIR also gets
corpus.json: for each file its canvas and each frame's delay, in hundredths
of a second, or null where the frame has no graphic control extension.

The files keep clear of three places where Pillow and gifio compose a frame
differently on purpose (see check_gifio_pillow.py).
"""

import json
import os
import random
import sys


def lzw(indices, min_code, clear_when_full=True):
    """GIF's LZW over palette indices: the packed code stream."""
    clear = 1 << min_code
    end = clear + 1
    out = bytearray()
    acc = 0
    nbits = 0
    size = min_code + 1
    table = {}
    next_code = end + 1

    def emit(code):
        nonlocal acc, nbits
        acc |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    emit(clear)
    prefix = None
    for k in indices:
        if prefix is None:
            prefix = k
            continue
        key = (prefix, k)
        if key in table:
            prefix = table[key]
            continue
        emit(prefix)
        if next_code < 4096:
            table[key] = next_code
            if next_code == (1 << size) and size < 12:
                size += 1
            next_code += 1
        elif clear_when_full:
            emit(clear)
            table = {}
            size = min_code + 1
            next_code = end + 1
        prefix = k
    emit(prefix)
    emit(end)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def sub_blocks(data, size=255):
    out = bytearray()
    for i in range(0, len(data), size):
        chunk = data[i:i + size]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


def interlaced(rows):
    order = list(range(0, len(rows), 8)) + list(range(4, len(rows), 8))
    order += list(range(2, len(rows), 4)) + list(range(1, len(rows), 2))
    return [rows[y] for y in order]


def table_bits(palette):
    """The size field for a colour table: 2 ** (bits + 1) entries hold it."""
    bits = 0
    while (2 << bits) < len(palette):
        bits += 1
    return bits


def padded(palette):
    flat = bytearray()
    for r, g, b in palette:
        flat += bytes((r, g, b))
    flat += bytes(3 * (2 << table_bits(palette)) - len(flat))
    return bytes(flat)


def frame(rows, x=0, y=0, delay=None, disposal=0, transparent=None, palette=None,
          interlace=False, min_code=None, clear_when_full=True, before=b"", block=255):
    """One frame. `rows` is a list of equal-length sequences of palette indices."""
    return dict(rows=rows, x=x, y=y, delay=delay, disposal=disposal, transparent=transparent,
                palette=palette, interlace=interlace, min_code=min_code,
                clear_when_full=clear_when_full, before=before, block=block)


def comment(text):
    return b"!\xfe" + sub_blocks(text)


def application(name, data):
    return b"!\xff\x0b" + name + sub_blocks(data)


def gif(width, height, frames, palette=None, background=0, loop=None, after=b"", trailer=True):
    out = bytearray(b"GIF89a")
    out += width.to_bytes(2, "little") + height.to_bytes(2, "little")
    if palette is not None:
        out += bytes((0x80 | 0x70 | table_bits(palette), background, 0))
        out += padded(palette)
    else:
        out += bytes((0x70, background, 0))
    if loop is not None:
        out += application(b"NETSCAPE2.0", b"\x01" + loop.to_bytes(2, "little"))
    for f in frames:
        out += f["before"]
        rows = f["rows"]
        w, h = len(rows[0]), len(rows)
        if f["delay"] is not None or f["disposal"] or f["transparent"] is not None:
            flags = (f["disposal"] << 2) | (0 if f["transparent"] is None else 1)
            out += b"!\xf9\x04" + bytes((flags,)) + (f["delay"] or 0).to_bytes(2, "little")
            out += bytes((f["transparent"] or 0, 0))
        local = f["palette"]
        flags = (0x40 if f["interlace"] else 0)
        if local is not None:
            flags |= 0x80 | table_bits(local)
        out += b"," + f["x"].to_bytes(2, "little") + f["y"].to_bytes(2, "little")
        out += w.to_bytes(2, "little") + h.to_bytes(2, "little") + bytes((flags,))
        if local is not None:
            out += padded(local)
        colours = len(local if local is not None else palette)
        min_code = f["min_code"] or max(2, (colours - 1).bit_length())
        ordered = interlaced(rows) if f["interlace"] else rows
        indices = [i for row in ordered for i in row]
        out += bytes((min_code,))
        out += sub_blocks(lzw(indices, min_code, f["clear_when_full"]), f["block"])
    out += after
    if trailer:
        out += b";"
    return bytes(out)


RNG = random.Random(20260101)

BLACK = (0, 0, 0)
# Sixteen colours whose RGB565 values are all different.
BASIC = [BLACK, (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255),
         (255, 0, 255), (255, 255, 255), (128, 128, 128), (200, 100, 50), (50, 100, 200),
         (17, 34, 51), (90, 180, 30), (250, 128, 114), (64, 224, 208), (123, 45, 67)]


def random_palette(n):
    return [(RNG.randrange(256), RNG.randrange(256), RNG.randrange(256)) for _ in range(n)]


def noise(w, h, colours):
    return [[RNG.randrange(colours) for _ in range(w)] for _ in range(h)]


def solid(w, h, c):
    return [[c] * w for _ in range(h)]


def stripes(w, h, colours, phase=0):
    return [[(x // 3 + y // 2 + phase) % colours for x in range(w)] for y in range(h)]


def blob(w, h, colour, clear):
    """A filled circle of `colour` on `clear`."""
    cx, cy, r2 = (w - 1) / 2, (h - 1) / 2, (min(w, h) / 2) ** 2
    return [[colour if (x - cx) ** 2 + (y - cy) ** 2 <= r2 else clear for x in range(w)]
            for y in range(h)]


def corpus():
    """{name: (bytes, width, height, [delay or None for each frame])}."""
    files = {}

    def add(name, width, height, frames, **kw):
        files[name] = (gif(width, height, frames, **kw), width, height,
                       [f["delay"] if (f["delay"] is not None or f["disposal"]
                                       or f["transparent"] is not None) else None
                        for f in frames])

    # One frame, no graphic control extension.
    add("single", 16, 16, [frame(stripes(16, 16, 16))], palette=BASIC)

    # Plain animation: four whole frames, delays of 0.05, 0.1, 0.2 and 0.
    add("animated", 24, 18,
        [frame(stripes(24, 18, 16, p), delay=d) for p, d in ((0, 5), (3, 10), (6, 20), (9, 0))],
        palette=BASIC, loop=0)

    # Transparent pixels show the frame underneath.
    add("transparent", 32, 32,
        [frame(stripes(32, 32, 8), delay=10, disposal=1)]
        + [frame(blob(12, 12, 1 + i, 15), x=4 + 5 * i, y=3 + 5 * i, delay=10, disposal=1,
                 transparent=15) for i in range(4)],
        palette=BASIC, loop=0)

    # A first frame that is all transparency and smaller than the canvas.
    add("transparent_first", 20, 14,
        [frame(blob(10, 10, 3, 7), x=5, y=2, delay=7, disposal=1, transparent=7),
         frame(blob(6, 6, 5, 7), x=1, y=1, delay=7, disposal=1, transparent=7)],
        palette=BASIC)

    # Each disposal method through a whole file. The first frame names a
    # transparent colour it never uses, which is what makes Pillow keep an
    # alpha channel to compare a later frame's cleared area against.
    for method in (0, 1, 2, 3):
        add("disposal%d" % method, 30, 22,
            [frame(stripes(30, 22, 6), delay=4, disposal=method if method != 3 else 1,
                   transparent=15)]
            + [frame(blob(9 + i, 8, 9 + i, 14), x=2 + 4 * i, y=1 + 3 * i, delay=4,
                     disposal=method, transparent=14) for i in range(4)],
            palette=BASIC, background=4)

    # Disposal to background behind frames with no transparent colour: the
    # background colour is what is left.
    add("disposal2_opaque", 30, 22,
        [frame(stripes(30, 22, 6), delay=4, disposal=1)]
        + [frame(solid(8, 7, 9 + i), x=3 + 5 * i, y=2 + 3 * i, delay=4, disposal=2)
           for i in range(4)],
        palette=BASIC, background=4)

    # Every method in one file, with a frame restored under another's hole.
    add("disposal_mixed", 40, 30,
        [frame(noise(40, 30, 16), delay=3, disposal=1),
         frame(blob(20, 20, 2, 0), x=10, y=5, delay=3, disposal=3, transparent=0),
         frame(blob(14, 14, 3, 0), x=0, y=0, delay=3, disposal=2, transparent=0),
         frame(solid(11, 9, 6), x=25, y=20, delay=3, disposal=2),
         frame(blob(16, 12, 7, 1), x=12, y=9, delay=3, disposal=3, transparent=1),
         frame(stripes(40, 30, 16, 5), delay=3, disposal=1),
         frame(blob(30, 30, 9, 4), x=5, y=0, delay=3, disposal=1, transparent=4)],
        palette=BASIC, background=8, loop=3)

    # Local palettes: every frame brings its own, over a global one.
    add("local_palettes", 20, 20,
        [frame(noise(20, 20, 16), delay=5, disposal=1)]
        + [frame(noise(10, 10, n), x=i * 2, y=i * 2, delay=5, disposal=1,
                 palette=random_palette(n), transparent=1)
           for i, n in enumerate((2, 4, 16, 64, 256))],
        palette=BASIC)

    # No global palette at all.
    first = [BLACK] + random_palette(31)
    add("local_only", 12, 9,
        [frame(noise(12, 9, 32), delay=2, disposal=1, palette=first),
         frame(noise(5, 4, 8), x=3, y=3, delay=2, disposal=1, palette=random_palette(8))])

    # Interlaced frames of every awkward height.
    for h in (1, 2, 3, 4, 5, 6, 7, 8, 9, 15, 16, 17, 33, 64):
        add("interlaced_h%d" % h, 11, h, [frame(noise(11, h, 16), interlace=True)], palette=BASIC)
    add("interlaced_animated", 21, 37,
        [frame(noise(21, 37, 16), delay=6, disposal=1, interlace=True),
         frame(noise(9, 13, 16), x=7, y=11, delay=6, disposal=1, interlace=True, transparent=3)],
        palette=BASIC)

    # Odd sizes.
    for w, h in ((1, 1), (3, 5), (257, 3), (13, 300), (2, 2)):
        add("size_%dx%d" % (w, h), w, h,
            [frame(noise(w, h, 16), delay=1), frame(noise(w, h, 16), delay=1)], palette=BASIC)

    # A first frame smaller than the canvas, with nothing transparent. What it
    # leaves uncovered is the empty canvas.
    add("small_first", 26, 20,
        [frame(noise(13, 9, 16), x=6, y=5, delay=9, disposal=1),
         frame(noise(8, 8, 16), x=18, y=12, delay=9, disposal=1)],
        palette=BASIC)

    # Every palette size, at its natural code size.
    for n in (2, 4, 8, 32, 128, 256):
        add("colours_%d" % n, 40, 25, [frame(noise(40, 25, n))], palette=random_palette(n))

    # Wide pictures that don't compress: the decoder refills its LZW buffer
    # many times inside a line.
    add("wide_noise", 400, 40, [frame(noise(400, 40, 256), delay=2),
                                frame(noise(400, 40, 256), delay=2)],
        palette=random_palette(256))
    add("very_wide_noise", 1024, 6, [frame(noise(1024, 6, 256))], palette=random_palette(256))

    # Flat pictures: long strings, so the code table fills. Once with a clear
    # code when it does, once carrying on with a full table.
    flat = [[(x // 50 + y // 40) % 4 for x in range(300)] for y in range(200)]
    add("table_full_clear", 300, 200, [frame(flat)], palette=BASIC)
    add("table_full_deferred", 300, 200, [frame(flat, clear_when_full=False)], palette=BASIC)
    busy = noise(120, 120, 256)
    add("table_full_noise_deferred", 120, 120, [frame(busy, clear_when_full=False)],
        palette=random_palette(256))

    # Small data sub-blocks, and a code size larger than the palette needs.
    add("small_blocks", 50, 30, [frame(noise(50, 30, 16), block=7, delay=3),
                                 frame(noise(50, 30, 16), block=1, delay=3)], palette=BASIC)
    add("wide_code", 17, 9, [frame(noise(17, 9, 4), min_code=8)], palette=BASIC)

    # Comment and application blocks around the frames, a frame with no
    # graphic control extension between two that have one, and a comment
    # after the last frame.
    add("extensions", 15, 15,
        [frame(noise(15, 15, 16), delay=5, before=comment(b"first")),
         frame(noise(15, 15, 16), before=application(b"EXAMPLE 1.0", bytes(range(200))) + comment(bytes(700))),
         frame(noise(15, 15, 16), delay=8, before=comment(b"x" * 300) + comment(b""))],
        palette=BASIC, loop=0, after=comment(b"the end"))

    # Sixty small frames, each after a comment one byte longer than the last,
    # so a frame's header lands at every offset in the decoder's read buffer.
    add("alignment", 9, 7,
        [frame(noise(9, 7, 16) if i % 3 else noise(9, 7, 4), delay=1 + i % 4, disposal=1,
               palette=random_palette(4) if i % 3 == 0 else None,
               before=comment(bytes(i * 5 % 269)))
         for i in range(60)],
        palette=BASIC)

    # 509 graphic control extensions, then a frame with a 256-colour palette
    # of its own and no global one: more small blocks than the decoder's read
    # buffer holds at once, with the largest palette there is after them.
    add("many_extensions", 1, 1,
        [frame([[200]], delay=7, palette=random_palette(256),
               before=b"!\xf9\x04\x00\x07\x00\x00\x00" * 508)])

    # A frame with a 2-colour local table disposed to a background index of 5,
    # after a frame whose 8-colour local table defines entry 5 as blue. Pass 2
    # must leave black (0) for the missing index, not the blue left in
    # pLocalPalette by pass 1.
    add("stale_local_palette", 2, 1,
        [frame([[1]], x=0, y=0, delay=5, disposal=2,
               palette=[(0, 0, 0), (255, 0, 0)]),
         frame([[0]], x=1, y=0, delay=5, disposal=1,
               palette=[(0, 0, 255) if i == 5 else (255, 255, 255) for i in range(8)])],
        palette=[(i * 30, i * 30, i * 30) for i in range(8)], background=5)

    # No trailer byte after the last frame.
    add("no_trailer", 10, 10, [frame(noise(10, 10, 16), delay=4),
                               frame(noise(10, 10, 16), delay=4)],
        palette=BASIC, trailer=False)

    return files


def main(out):
    os.makedirs(out, exist_ok=True)
    index = {}
    for name, (data, width, height, delays) in corpus().items():
        with open(os.path.join(out, name + ".gif"), "wb") as f:
            f.write(data)
        index[name] = {"width": width, "height": height, "delays": delays}
    with open(os.path.join(out, "corpus.json"), "w") as f:
        json.dump(index, f, indent=1, sort_keys=True)
    print("wrote %d GIFs to %s" % (len(index), out))


if __name__ == "__main__":
    main(sys.argv[1])
