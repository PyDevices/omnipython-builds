# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""gifio against Pillow, on the PC, both ways.

    python check_gifio_pillow.py MICROPYTHON DIR

1. gifio, in MICROPYTHON, plays every GIF make_corpus.py writes into
   DIR/corpus, and three from Pillow's own encoder. Each frame must equal
   Pillow's composited frame, laid over black and truncated to RGB565, pixel
   for pixel. Two frames past the last must be the first two again. Each
   delay must be the file's, and frame_count, duration, min_delay and
   max_delay must agree with them.
2. Pillow opens every GIF test_gifio.py wrote into DIR (run it with --out
   DIR first): the size, the frame count, the delays and the loop flag are
   what GifWriter was given, and every pixel is the palette entry the
   writer's quantiser picks for it.

How close a written pixel is to its source is fixed by the writer's 128
colours: two bits of red, three of green, two of blue. A pixel keeps the top
bits of each field and loses the rest, so red and blue land within 58 of the
source's 8-bit value (the 3 lost bits of 5, 7/31 of 255) and green within 29
(the 3 lost bits of 6, 7/63 of 255). Grey keeps seven bits and lands within
1. Dithering takes up to 63 (red, blue) or 31 (green) off a channel before it
is cut, so the furthest pixel is the brightest one still cut to nothing: 15
of 31 in red or blue, which is 123, and 15 of 63 in green, which is 61. Each
bound is asserted.

The corpus stays clear of four places where Pillow composes differently on
purpose. When the first frame names no transparent colour Pillow keeps no
alpha channel, so an area a later frame clears to transparent shows that
frame's transparent palette entry (gifio leaves it empty). Pillow shows
palette entry 0 around a first frame smaller than the canvas (gifio leaves
the canvas empty), keeps the last disposal method for a frame that names
none, and leaves a first frame in place when it asks to be restored to what
was there before.

A planted fault, the comparison made one frame late, must fail.
"""

import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_corpus  # noqa: E402

mp, out = sys.argv[1], sys.argv[2]
fails = 0


def to565(rgb):
    rgb = rgb.astype(np.uint16)
    return ((rgb[..., 0] & 0xF8) << 8) | ((rgb[..., 1] & 0xFC) << 3) | (rgb[..., 2] >> 3)


def say(ok, line):
    global fails
    print(("ok   " if ok else "FAIL ") + line)
    fails += 0 if ok else 1


# --- 1. the corpus, played by gifio ---------------------------------------------

corpus = os.path.join(out, "corpus")
make_corpus.main(corpus)
with open(os.path.join(corpus, "corpus.json")) as f:
    index = json.load(f)


def pillow_writes(name, w, h, n, noise, **options):
    """A file from Pillow's encoder: real LZW strings, which the corpus's own
    encoder and GifWriter make less of."""
    rng = np.random.default_rng(len(name))
    y, x = np.mgrid[0:h, 0:w]
    frames = []
    for i in range(n):
        rgb = np.stack([(x * 255 // w + i * 20) % 256, y * 255 // h, ((x + y + i * 9) % 64) * 4], -1)
        if noise:
            rgb = rgb + rng.integers(-noise, noise, rgb.shape)
        frames.append(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)))
    delays = [4 + i for i in range(n)]
    frames[0].save(os.path.join(corpus, name + ".gif"), save_all=True, append_images=frames[1:],
                   duration=[d * 10 for d in delays], loop=0, **options)
    index[name] = {"width": w, "height": h, "delays": delays}


pillow_writes("pillow_photo", 320, 240, 6, 12)
pillow_writes("pillow_flat", 480, 320, 5, 0)
pillow_writes("pillow_optimized", 200, 150, 8, 0, optimize=True, disposal=1)

script = os.path.join(out, "play_all.py")
with open(script, "w") as f:
    f.write("""import gifio, json, sys, time
for path in sys.argv[1:]:
    info = {}
    try:
        with gifio.OnDiskGif(path) as gif, open(path + ".565", "wb") as raw:
            info = {"width": gif.width, "height": gif.height, "frame_count": gif.frame_count,
                    "duration": gif.duration, "min_delay": gif.min_delay,
                    "max_delay": gif.max_delay, "delays": [], "us": []}
            for i in range(gif.frame_count + 2):
                t = time.ticks_us()
                delay = gif.next_frame()
                info["us"].append(time.ticks_diff(time.ticks_us(), t))
                info["delays"].append(delay)
                raw.write(gif.bitmap)
    except Exception as e:
        info["error"] = repr(e)
    with open(path + ".json", "w") as f:
        json.dump(info, f)
""")
paths = [os.path.join(corpus, name + ".gif") for name in sorted(index)]
run = subprocess.run([mp, "-X", "heapsize=8M", script] + paths, capture_output=True, text=True, timeout=300)
say(run.returncode == 0, "MicroPython played the corpus (%d files)%s" % (len(paths), run.stderr[-300:]))

frames_checked = 0
total_us = 0
slowest = (0, "")
for name in sorted(index):
    path = os.path.join(corpus, name + ".gif")
    want_delays = [0.0 if d is None else (0.1 if d == 0 else d / 100) for d in index[name]["delays"]]
    try:
        with open(path + ".json") as f:
            info = json.load(f)
    except FileNotFoundError:
        info = {"error": "nothing written"}
    if "error" in info:
        say(False, "%s: gifio raised %s" % (name, info["error"]))
        continue
    im = Image.open(path)
    n = im.n_frames
    w, h = im.size
    want = []
    pillow_delays = []
    for i in range(n):
        im.seek(i)
        pillow_delays.append(im.info.get("duration"))
        rgba = np.asarray(im.convert("RGBA"))
        want.append(to565(rgba[..., :3] * (rgba[..., 3:] > 0)))
    want = np.array(want + want[:2] if n > 1 else want * 3)
    # The corpus says what it wrote; Pillow reads the same delays back.
    say(pillow_delays == [None if d is None else d * 10 for d in index[name]["delays"]],
        "%s: Pillow reads the delays the corpus wrote" % name)
    got = np.fromfile(path + ".565", dtype="<u2")
    sized = (info["width"], info["height"], info["frame_count"]) == (w, h, n) and got.size == (n + 2) * w * h
    say(sized, "%s: %dx%d, %d frames" % (name, w, h, n))
    if not sized:
        continue
    got = got.reshape(n + 2, h, w)
    same = [(got[i] == want[i]).all() for i in range(n + 2)]
    detail = ""
    if not all(same):
        i = same.index(False)
        detail = ": frame %d differs in %d pixels" % (i, (got[i] != want[i]).sum())
    say(all(same), "%s: every frame is Pillow's, and it wraps%s" % (name, detail))
    if name == "transparent":
        say(not (got[1:n] == want[:n - 1]).all(), "planted fault: one frame late must differ")
    close = lambda a, b: abs(a - b) < 1e-6  # noqa: E731
    wrapped = want_delays + (want_delays[:2] if n > 1 else want_delays * 2)
    say(all(close(a, b) for a, b in zip(info["delays"], wrapped)) and len(info["delays"]) == n + 2,
        "%s: next_frame() returns each delay" % name)
    say(close(info["duration"], sum(want_delays)) and close(info["min_delay"], min(want_delays))
        and close(info["max_delay"], max(want_delays)),
        "%s: duration %.2f, min_delay %.2f, max_delay %.2f" % (name, info["duration"], info["min_delay"], info["max_delay"]))
    frames_checked += n + 2
    total_us += sum(info["us"])
    per = max(info["us"])
    if per > slowest[0]:
        slowest = (per, "%s %dx%d" % (name, w, h))
print("played %d frames, %.2f ms a frame on average, slowest %.2f ms (%s)"
      % (frames_checked, total_us / 1000 / max(frames_checked, 1), slowest[0] / 1000, slowest[1]))

# --- 2. GifWriter's files, read by Pillow ---------------------------------------

RB_BAYER = np.array([[0, 33, 8, 42], [50, 16, 58, 25], [12, 46, 4, 37], [63, 29, 54, 21]])
G_BAYER = np.array([[0, 16, 4, 20], [24, 8, 28, 12], [6, 22, 2, 18], [31, 14, 26, 10]])


def expected(raw, case):
    """(what the writer's quantiser makes of the source, the source in RGB888)."""
    w, h, cs = case["width"], case["height"], case["colorspace"]
    if cs == "GS8":
        grey = raw.astype(np.int32)
        level = ((grey >> 1) * 510 + 127) // 254
        return np.stack([level] * 3, -1).reshape(h, w, 3), np.stack([grey] * 3, -1).reshape(h, w, 3)
    pixel = raw.view("<u2").astype(np.int32)
    if cs.endswith("_SWAPPED"):
        pixel = ((pixel & 0xFF) << 8) | (pixel >> 8)
    top, mid, low = pixel >> 11, (pixel >> 5) & 0x3F, pixel & 0x1F
    true = [(top * 255 + 15) // 31, (mid * 255 + 31) // 63, (low * 255 + 15) // 31]
    if case["dither"]:
        y, x = np.divmod(np.arange(w * h), w)
        a = np.maximum(0, ((pixel >> 8) & 0xF8) - RB_BAYER[x % 4, y % 4])
        g = np.maximum(0, ((pixel >> 3) & 0xFC) - G_BAYER[x % 4, (y + 2) % 4])
        b = np.maximum(0, ((pixel << 3) & 0xF8) - RB_BAYER[(x + 2) % 4, y % 4])
        a, g, b = a >> 6, g >> 5, b >> 6
    else:
        a, g, b = (pixel >> 14) & 3, (pixel >> 8) & 7, (pixel >> 3) & 3
    made = [a * 85, (g * 510 + 7) // 14, b * 85]
    if cs.startswith("BGR"):
        made.reverse()
        true.reverse()
    return np.stack(made, -1).reshape(h, w, 3), np.stack(true, -1).reshape(h, w, 3)


with open(os.path.join(out, "written.json")) as f:
    written = json.load(f)
for case in written:
    name = case["name"]
    im = Image.open(os.path.join(out, name + ".gif"))
    delays = case["delays"]
    say(im.format == "GIF" and im.size == (case["width"], case["height"]) and im.n_frames == len(delays),
        "Pillow reads %s: %dx%d, %d frames" % (name, im.size[0], im.size[1], im.n_frames))
    say(("loop" in im.info and im.info["loop"] == 0) if case["loop"] else "loop" not in im.info,
        "%s: loop is %s" % (name, case["loop"]))
    grey = case["colorspace"] == "GS8"
    bound = np.array([1, 1, 1] if grey else ([123, 61, 123] if case["dither"] else [58, 29, 58]))
    exact = True
    worst = np.zeros(3, dtype=np.int64)
    got_delays = []
    for i in range(im.n_frames):
        im.seek(i)
        got_delays.append(im.info.get("duration", 0))
        raw = np.fromfile(os.path.join(out, "%s.f%d.raw" % (name, i)), dtype=np.uint8)
        made, true = expected(raw, case)
        got = np.asarray(im.convert("RGB")).astype(np.int64)
        exact = exact and got.shape == made.shape and (got == made).all()
        if got.shape == true.shape:
            worst = np.maximum(worst, np.abs(got - true).reshape(-1, 3).max(0))
    say(got_delays == [round(d * 100) * 10 for d in delays], "%s: delays %s" % (name, got_delays))
    say(exact, "%s: every pixel is the quantiser's palette entry" % name)
    say((worst <= bound).all(), "%s: within %s of the source (worst %s)" % (name, bound.tolist(), worst.tolist()))

print("FAILED %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
