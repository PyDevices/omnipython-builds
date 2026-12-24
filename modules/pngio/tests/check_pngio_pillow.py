# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""pngio against Pillow, on the PC, both ways.

    python check_pngio_pillow.py MICROPYTHON DIR

1. Pillow decodes every PNG test_pngio.py wrote into DIR (run it with
   --out DIR first) to exactly the pixels it was given.
2. pngio, in MICROPYTHON, decodes PNGs Pillow made in every layout pngio
   reads (palette and grey at 1, 2, 4 and 8 bits, grey with alpha, RGB,
   RGBA; Pillow's own filters and dynamic Huffman blocks) to Pillow's own
   pixels truncated to RGB565, and refuses an interlaced one.
3. pngio decodes with an alpha buffer, at (x, y) in a wider stride: every
   colour type and depth, with and without tRNS, every filter type. Colour and
   opacity are compared with the samples the file was written from.

A planted fault, the comparison made one pixel off, must fail.
"""

import os
import struct
import subprocess
import sys
import zlib

import numpy as np
from PIL import Image

mp, out = sys.argv[1], sys.argv[2]
fails = 0


def to565(rgb):
    rgb = rgb.astype(np.uint16)
    return ((rgb[..., 0] & 0xF8) << 8) | ((rgb[..., 1] & 0xFC) << 3) | (rgb[..., 2] >> 3)


def say(ok, line):
    global fails
    print(("ok   " if ok else "FAIL ") + line)
    fails += 0 if ok else 1


# 1. ours, read by Pillow
for name in sorted(os.listdir(out)):
    if not name.startswith("rt_") or not name.endswith(".png"):
        continue
    raw = np.fromfile(os.path.join(out, name[:-4] + ".raw"), dtype="<u2")
    im = Image.open(os.path.join(out, name))
    im.load()
    got = to565(np.asarray(im.convert("RGB"))).ravel()
    say(im.format == "PNG" and (got == raw).all(), "Pillow reads %s (%s %s)" % (name, im.mode, im.size))
    if name == "rt_grad_64x48.png":
        say(not (np.roll(got, 1) == raw).all(), "planted fault: one pixel off must differ")

# 2. Pillow's, read by pngio
rng = np.random.default_rng(5)
w, h = 33, 21
rgb = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
rgb[5:15, 5:25] = (200, 40, 90)                         # flat part, so filters vary
cases = {
    "rgb.png": Image.fromarray(rgb, "RGB"),
    "rgba.png": Image.fromarray(np.dstack([rgb, rng.integers(0, 256, (h, w), dtype=np.uint8)]), "RGBA"),
    "gray.png": Image.fromarray(rgb[..., 1], "L"),
    "gray_alpha.png": Image.fromarray(rgb[..., 1], "L").convert("LA"),
    "palette8.png": Image.fromarray(rgb, "RGB").quantize(200),
}
paths = {}
for name, im in cases.items():
    for level in (0, 6, 9):
        p = os.path.join(out, "pil%d_%s" % (level, name))
        im.save(p, "PNG", compress_level=level)
        paths[p] = im
for bits in (1, 2, 4):
    q = Image.fromarray(rgb, "RGB").quantize(1 << bits)
    p = os.path.join(out, "pil_palette%d.png" % bits)
    q.save(p, "PNG", bits=bits)
    paths[p] = q
    g = Image.fromarray((rgb[..., 0] >> (8 - bits) << (8 - bits)).astype(np.uint8), "L")
    p = os.path.join(out, "pil_gray%d.png" % bits)
    g.save(p, "PNG", bits=bits)
    # Pillow 13 writes grey at 1, 2 and 4 bits (12 wrote 8), and a decoder
    # scales those samples to full range: compare with Pillow's read of the file.
    paths[p] = Image.open(p)
# Pillow can't write Adam7 (its interlace option is ignored), so set the IHDR's
# interlace byte on one of its files and re-sign the chunk: pngio must refuse it
inter = os.path.join(out, "pil_interlaced.png")
png = bytearray(open(os.path.join(out, "pil6_rgb.png"), "rb").read())
png[28] = 1                                     # IHDR data starts at 16; interlace is its 13th byte
png[29:33] = zlib.crc32(bytes(png[12:29])).to_bytes(4, "big")
open(inter, "wb").write(png)

script = os.path.join(out, "decode_all.py")
with open(script, "w") as f:
    f.write("""import pngio, sys
d = pngio.PngDecoder()
for p in sys.argv[1:]:
    try:
        w, h = d.open(open(p, "rb").read())
        buf = bytearray(w * h * 2)
        d.decode(buf)
        open(p + ".565", "wb").write(buf)
        print("decoded", p)
    except ValueError as e:
        print("refused", p, e)
""")
run = subprocess.run([mp, script] + list(paths) + [inter], capture_output=True, text=True)
lines = run.stdout.splitlines()
for p, im in paths.items():
    want = to565(np.asarray(im.convert("RGB"))).ravel()
    try:
        got = np.fromfile(p + ".565", dtype="<u2")
    except FileNotFoundError:
        got = None
    ok = got is not None and got.shape == want.shape and (got == want).all()
    say(ok, "pngio reads %s (%s)" % (os.path.basename(p), im.mode))
say(any(l.startswith("refused") and "interlaced" in l for l in lines), "pngio refuses an interlaced PNG")


# 3. the alpha buffer. Pillow picks its own filters and writes few tRNS shapes,
# so these files are written here: row y takes filter type y % 5.
def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def paeth(a, b, c):
    p = a + b - c
    return min((a, b, c), key=lambda v: abs(p - v))     # ties: a, then b


def write_png(samples, depth, ctype, palette=None, trns=None):
    """samples: (h, w, channels) of raw sample values."""
    hh, ww, ch = samples.shape
    bpp = ch if depth == 8 else 1
    if depth == 8:
        rows = [bytes(r.astype(np.uint8).tobytes()) for r in samples]
    else:
        rows = []
        for r in samples[..., 0]:
            bits = "".join(format(int(v), "0%db" % depth) for v in r)
            bits += "0" * (-len(bits) % 8)
            rows.append(bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)))
    data, prev = bytearray(), bytes(len(rows[0]))
    for y, row in enumerate(rows):
        t = y % 5
        data.append(t)
        for i, v in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            data.append((v - (0, a, b, (a + b) // 2, paeth(a, b, c))[t]) & 255)
        prev = row
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", ww, hh, depth, ctype, 0, 0, 0))
    if palette is not None:
        out += chunk(b"PLTE", palette.tobytes())
    if trns is not None:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(bytes(data))) + chunk(b"IEND", b"")


def expected(s, depth, ctype, palette, trns):
    """(rgb, alpha) of the samples, as the PNG specification reads them."""
    opaque = np.full(s.shape[:2], 255, dtype=np.uint8)
    if ctype == 3:
        table = np.full(len(palette), 255, dtype=np.uint8)
        if trns is not None:
            table[:len(trns)] = list(trns)
        return palette[s[..., 0]], table[s[..., 0]]
    grey = ctype in (0, 4)
    colour = s[..., :1 if grey else 3]
    rgb = colour * (255 // ((1 << depth) - 1))
    rgb = (np.repeat(rgb, 3, axis=2) if grey else rgb).astype(np.uint8)
    if ctype in (4, 6):
        return rgb, s[..., -1].astype(np.uint8)
    if trns is not None:
        key = struct.unpack(">%dH" % (len(trns) // 2), trns)
        opaque[(colour == key).all(axis=2)] = 0
    return rgb, opaque


alpha_cases = {}


def alpha_case(name, depth, ctype, w, h, key=False):
    top = 1 << depth
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    s = rng.integers(0, top, (h, w, channels)).astype(np.int64)
    s[3:6, 4:12] = s[0, 0]      # a run of the first pixel, so a key hits many
    palette = trns = None
    if ctype == 3:
        palette = rng.integers(0, 256, (top, 3), dtype=np.uint8)
        if key:     # shorter than the palette: the rest are opaque
            trns = bytes([0] + list(rng.integers(0, 256, max(top * 3 // 4 - 1, 0), dtype=np.uint8)))
    elif key:
        trns = struct.pack(">%dH" % channels, *[int(v) for v in s[0, 0]])
    p = os.path.join(out, "alpha_%s.png" % name)
    with open(p, "wb") as f:
        f.write(write_png(s, depth, ctype, palette, trns))
    alpha_cases[p] = expected(s, depth, ctype, palette, trns)


for key in (False, True):
    tag = "_trns" if key else ""
    for bits in (1, 2, 4, 8):
        alpha_case("gray%d%s" % (bits, tag), bits, 0, 19, 11, key)
        alpha_case("palette%d%s" % (bits, tag), bits, 3, 19, 11, key)
    alpha_case("rgb%s" % tag, 8, 2, 19, 11, key)
alpha_case("gray_alpha", 8, 4, 19, 11)
alpha_case("rgba", 8, 6, 19, 11)
# Pillow reads these files the same way (but for the grey keys below 8 bits)
for p, (rgb_want, a_want) in alpha_cases.items():
    if "gray1_trns" in p or "gray2_trns" in p or "gray4_trns" in p:
        continue
    got = np.asarray(Image.open(p).convert("RGBA"))
    say((got[..., :3] == rgb_want).all() and (got[..., 3] == a_want).all(),
        "Pillow agrees on %s" % os.path.basename(p))
# and Pillow's own files, with its filters and dynamic Huffman blocks
for p, im in paths.items():
    im = Image.open(p)
    alpha_cases[p] = (np.asarray(im.convert("RGB")), np.asarray(im.convert("RGBA"))[..., 3])

X, Y, PAD, SPARE = 3, 2, 7, 4
script = os.path.join(out, "alpha_all.py")
with open(script, "w") as f:
    f.write("""import pngio, sys
d = pngio.PngDecoder()
for p in sys.argv[1:]:
    data = open(p, "rb").read()
    w, h = d.open(data)
    stride, rows = w + %d, h + %d
    pix = bytearray(b"\\x55" * (stride * rows * 2))
    alpha = bytearray(b"\\x5a" * (stride * rows))
    d.decode(pix, %d, %d, stride=stride, alpha=alpha)
    open(p + ".at565", "wb").write(pix)
    open(p + ".alpha", "wb").write(alpha)
    # exactly long enough is taken; one byte short is refused before any write
    need = (%d + h - 1) * stride + %d + w
    d.open(data)
    short = bytearray(b"\\x5a" * (need - 1))
    before = bytes(pix)
    pix[:] = b"\\x55" * len(pix)
    try:
        d.decode(pix, %d, %d, stride=stride, alpha=short)
        print("short alpha accepted", p)
    except ValueError as e:
        if "alpha has" in str(e) and short == b"\\x5a" * len(short) and pix == b"\\x55" * len(pix):
            print("refused short", p)
    exact = bytearray(need)
    d.decode(pix, %d, %d, stride=stride, alpha=exact)
    if pix == before and exact[-w:] == alpha[need - w:need]:
        print("took exact", p)
""" % (PAD, SPARE, X, Y, Y, X, X, Y, X, Y))
run = subprocess.run([mp, script] + list(alpha_cases), capture_output=True, text=True)
if run.returncode:
    print(run.stdout + run.stderr)
lines = run.stdout.splitlines()
for p, (rgb_want, a_want) in alpha_cases.items():
    hh, ww = a_want.shape
    stride, rows = ww + PAD, hh + SPARE
    pix_want = np.full((rows, stride), 0x5555, dtype=np.uint16)
    pix_want[Y:Y + hh, X:X + ww] = to565(rgb_want)
    alpha_want = np.full((rows, stride), 0x5A, dtype=np.uint8)
    alpha_want[Y:Y + hh, X:X + ww] = a_want
    try:
        pix = np.fromfile(p + ".at565", dtype="<u2")
        alpha = np.fromfile(p + ".alpha", dtype=np.uint8)
    except FileNotFoundError:
        say(False, "pngio writes alpha for %s" % os.path.basename(p))
        continue
    ok = (np.array_equal(pix, pix_want.ravel()) and np.array_equal(alpha, alpha_want.ravel())
          and "refused short " + p in lines and "took exact " + p in lines)
    say(ok, "pngio writes colour and alpha for %s" % os.path.basename(p))
    if p.endswith("alpha_rgba.png"):
        say(not np.array_equal(np.roll(alpha, 1), alpha_want.ravel()), "planted fault: alpha one pixel off must differ")
print("FAILED %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
