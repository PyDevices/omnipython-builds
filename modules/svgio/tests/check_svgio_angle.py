# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Compare svgio's turned renders with resvg's drawing of the same turn.

Reads what test_svgio_angle.py --out wrote. For each case in cases.py's
ANGLE_CASES it asks resvg to draw the SVG at the size open() chose, turned
about its middle inside the box that holds it, as vectors, so the reference is
as sharp as svgio's. The bar is the one check_svgio_references.py uses: the
mean difference and the share of pixels far off, in premultiplied RGB565.

    python check_svgio_angle.py OUT_DIR [--sheet sheet.png]
"""

import argparse
import io
import pathlib
import re
import sys

import numpy as np
import resvg_py
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ANGLE_CASES, angle_key, turned_size  # noqa: E402
from check_svgio_references import FAR_BAR, MEAN_BAR, from_565, score, to_565_8bit  # noqa: E402


def attr(tag, name):
    m = re.search(r'\b%s="([^"]*)"' % name, tag)
    return m.group(1) if m else None


def number(text):
    return float(re.sub(r"[a-z%]+$", "", text))


def reference(name, size, angle):
    """resvg's RGBA drawing of the SVG, sized by `size` and turned `angle` degrees."""
    text = (HERE / "svg" / (name + ".svg")).read_text()
    root = re.search(r"<svg\b[^>]*>", text).group(0)
    sw, sh = number(attr(root, "width")), number(attr(root, "height"))
    viewbox = attr(root, "viewBox") or "0 0 %g %g" % (sw, sh)
    if size[0] == "width":
        uw = size[1]
        uh = round(sh * uw / sw)
    elif size[0] == "height":
        uh = size[1]
        uw = round(sw * uh / sh)
    else:
        uw, uh = round(sw * size[1]), round(sh * size[1])
    w, h = turned_size(uw, uh, angle)
    # The same root, at the size chosen, nested in a group that turns it.
    nested = re.sub(r'\s(width|height|viewBox)="[^"]*"', "", root)[:-1]
    nested += ' x="0" y="0" width="%d" height="%d" viewBox="%s">' % (uw, uh, viewbox)
    body = text[text.index(root) + len(root):]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
        '<g transform="translate(%g %g) rotate(%g) translate(%g %g)">%s</g></svg>'
        % (w, h, w, h, w / 2, h / 2, -angle, -uw / 2, -uh / 2, nested + body)
    )
    png = resvg_py.svg_to_bytes(svg_string=svg)
    return Image.open(io.BytesIO(bytes(png))).convert("RGBA")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--sheet")
    args = ap.parse_args()
    out = pathlib.Path(args.out)
    failed = []
    tiles = []
    for name, size, angle in ANGLE_CASES:
        key = angle_key(name, size, angle)
        ref_img = reference(name, size, angle)
        w, h = ref_img.size
        ref = np.asarray(ref_img).astype(np.float64)
        ref_a = ref[..., 3:4] / 255.0
        ref_pm = np.concatenate([to_565_8bit(ref[..., :3]) * ref_a, ref[..., 3:4]], axis=-1)
        stem = str(out / key)
        raw = pathlib.Path(stem + ".a8").read_bytes()
        if len(raw) != w * h:
            print("FAIL  %-22s size differs: svgio drew %d pixels, the box is %dx%d" % (key, len(raw), w, h))
            failed.append(key)
            continue
        rgb = from_565(pathlib.Path(stem + ".rgb565").read_bytes(), h, w)
        alpha = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 1).astype(np.float64)
        ours_pm = np.concatenate([rgb * alpha / 255.0, alpha], axis=-1)
        mean, far = score(ours_pm, ref_pm)
        ok = mean < MEAN_BAR and far < FAR_BAR
        print(("ok    " if ok else "FAIL  ") + "%-22s %3dx%-3d mean %.2f, far %.2f%%" % (key, w, h, mean, far * 100))
        if not ok:
            failed.append(key)
        tiles.append((ours_pm, ref_pm))
    if args.sheet:
        pad = 4
        sheet_w = max(2 * t[0].shape[1] for t in tiles) + 3 * pad
        sheet_h = sum(t[0].shape[0] + pad for t in tiles) + pad
        sheet = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
        y = pad
        for ours_pm, ref_pm in tiles:
            for k, img in enumerate((ours_pm, ref_pm)):
                over_white = img[..., :3] + 255.0 * (1 - img[..., 3:4] / 255.0)
                tile = Image.fromarray(np.clip(over_white, 0, 255).astype(np.uint8))
                sheet.paste(tile, (pad + k * (tile.width + pad), y))
            y += ours_pm.shape[0] + pad
        sheet.save(args.sheet)
    if failed:
        print("svgio's turns differ from resvg's: " + ", ".join(failed))
        sys.exit(1)
    print("svgio's turns match resvg's: %d renders" % len(ANGLE_CASES))


if __name__ == "__main__":
    main()
