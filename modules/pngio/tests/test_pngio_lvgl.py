# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""pngio -- its LVGL image decoder, on unix MicroPython built beside lvgl (omnipython-lvgl).

Self-contained checks for pngio as LVGL's PNG decoder:

  1. lv.init() alone registers pngio's decoder (no `import pngio` needed) and
     decodes PNGs through lv.image from memory and from a file (when
     fs_driver.py is frozen in);
  2. registration: LODEPNG is not in LVGL's decoder list, "pngio" sits at the
     head once, and calling pngio.register_lvgl_decoder() again adds no second
     decoder;
  3. pixel-by-pixel checks against known RGB565 values over a coloured screen
     background for RGB, RGBA (transparent, opaque and partial alpha), grey
     (1, 2, 4 and 8-bit, plus grey+tRNS), grey+alpha, palette (1, 2, 4 and
     8-bit), palette+tRNS, RGB+tRNS, and Adam7 interlaced PNGs, both from
     memory and from a file;
  4. decoder_info reports the PNG stream's true width and height (ignoring a
     wrong header size in lv.image_dsc_t), and leaves non-PNG bytes and pixel
     buffers to LVGL's built-in decoder;
  5. corrupt and truncated PNGs (bad signature, bad IHDR, bad chunk CRC,
     unknown critical chunk, palette without PLTE, 16-bit depth, truncated
     before or inside IDAT, flipped deflate/Adler-32 byte, bad filter byte)
     are refused without a crash and draw only the background;
  6. 200 open/decode/close refreshes (memory and file sources) do not grow heap
     usage;
  7. lv.deinit() clears the decoder list, and lv.init() alone restores "pngio"
     and draws PNGs again.

Skips (exit 0, prints SKIP) when `import lvgl` fails: before skipping it checks
that pngio.register_lvgl_decoder() raises RuntimeError naming the missing build
and pngio.lvgl_decoders() returns ().

    builds/unix/standard/micropython modules/pngio/tests/test_pngio_lvgl.py
"""
import sys

try:
    import lvgl as lv
except ImportError:
    import pngio

    try:
        pngio.register_lvgl_decoder()
    except RuntimeError as e:
        assert "built without its LVGL decoder" in str(e), e
        print("no LVGL decoder compiled in: register_lvgl_decoder() -> RuntimeError: %s" % e)
    else:
        raise AssertionError("register_lvgl_decoder() returned without the decoder compiled in")
    assert pngio.lvgl_decoders() == (), pngio.lvgl_decoders()
    print("no LVGL decoder compiled in: lvgl_decoders() == ()")

    print("SKIP: no `lvgl` module in this interpreter (build with the lvgl usermod)")
    sys.exit(0)

import binascii
import gc
import hashlib
import os
import struct

W, H = 32, 24
DECODER = "pngio"
# Screen background RGB888: chosen with distinct non-zero channels so alpha
# blending and transparent pixels are distinct from black, white and each test
# colour.
BG_HEX = 0x2060A0
BG_RGB = (0x20, 0x60, 0xA0)


def sha256_hex(buf):
    return binascii.hexlify(hashlib.sha256(buf).digest()).decode()


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def unpack565(v):
    r5 = (v >> 11) & 0x1F
    g6 = (v >> 5) & 0x3F
    b5 = v & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g6 << 2) | (g6 >> 4), (b5 << 3) | (b5 >> 2))


def lvgl_blend_565(fg_r, fg_g, fg_b, opa, bg_565):
    """Exact match for LVGL's software ARGB8888-over-RGB565 blend."""
    if opa >= 254:
        return rgb565(fg_r, fg_g, fg_b)
    if opa <= 1:
        return bg_565
    fg_565 = rgb565(fg_r, fg_g, fg_b)
    # lv_color_16_16_mix: ratio is opa >> 3 (0..31), 5-bit alpha mix on R/G/B fields
    a = (opa + 4) >> 3
    if a >= 31:
        return fg_565
    if a <= 0:
        return bg_565
    bg_g = (bg_565 & 0x07E0) << 16
    bg_rb = bg_565 & 0xF81F
    bg_all = bg_rb | bg_g
    fg_g = (fg_565 & 0x07E0) << 16
    fg_rb = fg_565 & 0xF81F
    fg_all = fg_rb | fg_g
    res = ((((fg_all - bg_all) * a) >> 5) + bg_all) & 0x07E0F81F
    return ((res >> 16) | res) & 0xFFFF


def pixel565(buf, stride, x, y):
    i = 2 * (y * stride + x)
    return buf[i] | (buf[i + 1] << 8)


def zlib_stored(raw):
    """Wrap raw bytes in a valid RFC 1950 zlib stream using stored deflate blocks."""
    out = bytearray(b"\x78\x01")
    n = len(raw)
    pos = 0
    while True:
        chunk_len = min(65535, n - pos)
        final = 1 if (pos + chunk_len >= n) else 0
        out.append(final)
        out.extend(struct.pack("<HH", chunk_len, chunk_len ^ 0xFFFF))
        out.extend(raw[pos:pos + chunk_len])
        pos += chunk_len
        if final:
            break
    a = 1
    b = 0
    for byte in raw:
        a = (a + byte) % 65521
        b = (b + a) % 65521
    out.extend(struct.pack(">I", (b << 16) | a))
    return bytes(out)


def png_chunk(tag, payload):
    crc = binascii.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def build_png(w, h, depth, ctype, raw_scanlines, plte=None, trns=None, interlace=0, split_idat=False, text=0):
    ihdr = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, interlace)
    out = [b"\x89PNG\r\n\x1a\n", png_chunk(b"IHDR", ihdr)]
    if plte is not None:
        out.append(png_chunk(b"PLTE", plte))
    if text:
        out.append(png_chunk(b"tEXt", b"Comment\x00" + b"x" * text))
    if trns is not None:
        out.append(png_chunk(b"tRNS", trns))
    z = zlib_stored(raw_scanlines)
    if split_idat and len(z) > 5:
        mid = len(z) // 2
        out.append(png_chunk(b"IDAT", z[:mid]))
        out.append(png_chunk(b"IDAT", b""))
        out.append(png_chunk(b"IDAT", z[mid:]))
    else:
        out.append(png_chunk(b"IDAT", z))
    out.append(png_chunk(b"IEND", b""))
    return b"".join(out)


def pack_low_bits(values, depth):
    per = 8 // depth
    out = bytearray((len(values) + per - 1) // per)
    for i, v in enumerate(values):
        shift = 8 - depth - (i % per) * depth
        out[i // per] |= (v & ((1 << depth) - 1)) << shift
    return bytes(out)


def filter_sub(row_bytes, bpp):
    out = bytearray(1 + len(row_bytes))
    out[0] = 1
    for i, b in enumerate(row_bytes):
        prev = row_bytes[i - bpp] if i >= bpp else 0
        out[1 + i] = (b - prev) & 0xFF
    return bytes(out)


def filter_up(row_bytes, prev_bytes):
    out = bytearray(1 + len(row_bytes))
    out[0] = 2
    for i, b in enumerate(row_bytes):
        out[1 + i] = (b - prev_bytes[i]) & 0xFF
    return bytes(out)


def filter_avg(row_bytes, prev_bytes, bpp):
    out = bytearray(1 + len(row_bytes))
    out[0] = 3
    for i, b in enumerate(row_bytes):
        a = row_bytes[i - bpp] if i >= bpp else 0
        out[1 + i] = (b - ((a + prev_bytes[i]) >> 1)) & 0xFF
    return bytes(out)


def paeth_pred(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def filter_paeth(row_bytes, prev_bytes, bpp):
    out = bytearray(1 + len(row_bytes))
    out[0] = 4
    for i, b in enumerate(row_bytes):
        a = row_bytes[i - bpp] if i >= bpp else 0
        c = prev_bytes[i - bpp] if i >= bpp else 0
        out[1 + i] = (b - paeth_pred(a, prev_bytes[i], c)) & 0xFF
    return bytes(out)


def filter_rows_all_types(rows, bpp):
    """Cycle through PNG filter types 0..4 across rows so every filter path runs."""
    out = []
    prev = bytes(len(rows[0]))
    for y, r in enumerate(rows):
        ft = y % 5
        if ft == 0:
            out.append(b"\x00" + r)
        elif ft == 1:
            out.append(filter_sub(r, bpp))
        elif ft == 2:
            out.append(filter_up(r, prev))
        elif ft == 3:
            out.append(filter_avg(r, prev, bpp))
        else:
            out.append(filter_paeth(r, prev, bpp))
        prev = r
    return b"".join(out)


def make_corpus():
    """Build a self-contained corpus covering every PNG colour type, bit depth, tRNS and Adam7."""
    cases = {}

    # 1. RGB 8-bit (6x5), all 5 PNG filters, split IDAT
    w, h = 6, 5
    rows = []
    rgba_grid = []
    for y in range(h):
        row = bytearray()
        rline = []
        for x in range(w):
            r = (x * 45 + y * 15) & 255
            g = (255 - x * 35) & 255
            b = (y * 55 + x * 10) & 255
            row.extend((r, g, b))
            rline.append((r, g, b, 255))
        rows.append(bytes(row))
        rgba_grid.append(rline)
    cases["rgb8"] = (w, h, build_png(w, h, 8, 2, filter_rows_all_types(rows, 3), split_idat=True), rgba_grid)

    # 2. RGBA 8-bit (5x5): alpha=0, alpha=255, and partial alphas (64, 128, 192)
    w, h = 5, 5
    alphas = (0, 64, 128, 192, 255)
    rows = []
    rgba_grid = []
    for y in range(h):
        row = bytearray()
        rline = []
        for x in range(w):
            r, g, b = (240, 40, 20) if (x + y) & 1 else (20, 220, 60)
            a = alphas[(x + y) % 5]
            row.extend((r, g, b, a))
            rline.append((r, g, b, a))
        rows.append(bytes(row))
        rgba_grid.append(rline)
    cases["rgba8"] = (w, h, build_png(w, h, 8, 6, filter_rows_all_types(rows, 4)), rgba_grid)

    # 3. Grey 8-bit (6x5)
    w, h = 6, 5
    rows = []
    rgba_grid = []
    for y in range(h):
        row = bytearray()
        rline = []
        for x in range(w):
            v = (x * 50 + y * 25) & 255
            row.append(v)
            rline.append((v, v, v, 255))
        rows.append(bytes(row))
        rgba_grid.append(rline)
    cases["gray8"] = (w, h, build_png(w, h, 8, 0, filter_rows_all_types(rows, 1)), rgba_grid)

    # 4. Grey 1, 2 and 4-bit (9x5 so rows have trailing padding bits)
    for depth, scale in ((1, 255), (2, 85), (4, 17)):
        w, h = 9, 5
        mask = (1 << depth) - 1
        rows = []
        rgba_grid = []
        for y in range(h):
            vals = [((x + y * 2) & mask) for x in range(w)]
            rows.append(pack_low_bits(vals, depth))
            rgba_grid.append([(v * scale, v * scale, v * scale, 255) for v in vals])
        cases["gray%d" % depth] = (w, h, build_png(w, h, depth, 0, filter_rows_all_types(rows, 1)), rgba_grid)

    # 5. Grey 4-bit + tRNS colour key (sample value 2 is transparent)
    w, h = 5, 4
    rows = []
    rgba_grid = []
    for y in range(h):
        vals = [(x + y) & 0x0F for x in range(w)]
        rows.append(pack_low_bits(vals, 4))
        rgba_grid.append([(v * 17, v * 17, v * 17, 0 if v == 2 else 255) for v in vals])
    cases["gray4_trns"] = (w, h, build_png(w, h, 4, 0, filter_rows_all_types(rows, 1), trns=struct.pack(">H", 2)), rgba_grid)

    # 6. Grey + alpha 8-bit (5x5): alpha 0, partial, 255
    w, h = 5, 5
    rows = []
    rgba_grid = []
    for y in range(h):
        row = bytearray()
        rline = []
        for x in range(w):
            v = (40 + x * 45) & 255
            a = alphas[(x * 2 + y) % 5]
            row.extend((v, a))
            rline.append((v, v, v, a))
        rows.append(bytes(row))
        rgba_grid.append(rline)
    cases["gray_alpha8"] = (w, h, build_png(w, h, 8, 4, filter_rows_all_types(rows, 2)), rgba_grid)

    # 7. Palette 1, 2, 4 and 8-bit (opaque)
    pal_colors = [
        (230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200),
        (245, 130, 48), (145, 30, 180), (70, 240, 240), (240, 50, 230),
        (210, 245, 60), (250, 190, 212), (0, 128, 128), (220, 190, 255),
        (170, 110, 40), (255, 250, 200), (128, 0, 0), (170, 255, 195),
    ]
    for depth in (1, 2, 4, 8):
        nentries = min(1 << depth, len(pal_colors))
        plte = b"".join(bytes(c) for c in pal_colors[:nentries])
        w, h = 9, 5
        rows = []
        rgba_grid = []
        for y in range(h):
            idxs = [(x + y * 3) % nentries for x in range(w)]
            if depth == 8:
                rows.append(bytes(idxs))
            else:
                rows.append(pack_low_bits(idxs, depth))
            rgba_grid.append([(pal_colors[i][0], pal_colors[i][1], pal_colors[i][2], 255) for i in idxs])
        cases["palette%d" % depth] = (w, h, build_png(w, h, depth, 3, filter_rows_all_types(rows, 1), plte=plte), rgba_grid)

    # 8. Palette 8-bit + short tRNS (4 entries: alpha=0, 80, 176; entry 3 omitted -> 255)
    plte = bytes([
        255, 0, 0,
        0, 255, 0,
        255, 255, 0,
        255, 255, 255,
    ])
    trns = bytes([0, 80, 176])
    pal_rgba = [
        (255, 0, 0, 0),
        (0, 255, 0, 80),
        (255, 255, 0, 176),
        (255, 255, 255, 255),
    ]
    w, h = 6, 5
    rows = []
    rgba_grid = []
    for y in range(h):
        idxs = [(x + y) % 4 for x in range(w)]
        rows.append(bytes(idxs))
        rgba_grid.append([pal_rgba[i] for i in idxs])
    cases["palette_trns"] = (w, h, build_png(w, h, 8, 3, filter_rows_all_types(rows, 1), plte=plte, trns=trns), rgba_grid)

    # 9. RGB 8-bit + tRNS colour key ((255, 0, 255) is transparent)
    w, h = 4, 4
    rows = []
    rgba_grid = []
    for y in range(h):
        row = bytearray()
        rline = []
        for x in range(w):
            if (x + y) % 2 == 0:
                r, g, b, a = 255, 0, 255, 0
            else:
                r, g, b, a = 20, 200, 240, 255
            row.extend((r, g, b))
            rline.append((r, g, b, a))
        rows.append(bytes(row))
        rgba_grid.append(rline)
    trns_rgb = struct.pack(">HHH", 255, 0, 255)
    cases["rgb_trns"] = (w, h, build_png(w, h, 8, 2, filter_rows_all_types(rows, 3), trns=trns_rgb), rgba_grid)

    # tRNS after 5 KB of text: a file's transparency isn't in its first block.
    cases["late_trns"] = (w, h, build_png(w, h, 8, 2, filter_rows_all_types(rows, 3), trns=trns_rgb, text=5000), rgba_grid)

    # 10. Adam7 interlaced RGBA (9x7 so all 7 passes are non-empty and odd-sized)
    w, h = 9, 7
    rgba_grid = [
        [((x * 28) & 255, (y * 36) & 255, ((x + y) * 16) & 255, 0 if (x == 0 and y == 0) else (128 if (x + y) % 3 == 0 else 255))
         for x in range(w)]
        for y in range(h)
    ]
    adam7_passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    pass_chunks = []
    for x0, y0, dx, dy in adam7_passes:
        pw = (w - x0 + dx - 1) // dx if w > x0 else 0
        ph = (h - y0 + dy - 1) // dy if h > y0 else 0
        if pw == 0 or ph == 0:
            continue
        prows = []
        for py in range(ph):
            prow = bytearray()
            for px in range(pw):
                prow.extend(rgba_grid[y0 + py * dy][x0 + px * dx])
            prows.append(bytes(prow))
        pass_chunks.append(filter_rows_all_types(prows, 4))
    cases["adam7_rgba"] = (w, h, build_png(w, h, 8, 6, b"".join(pass_chunks), interlace=1), rgba_grid)

    return cases


def expect_raises(exc, fn, *needles):
    try:
        fn()
    except exc as e:
        msg = str(e)
        for needle in needles:
            assert needle in msg, "expected %r in %s: %s" % (needle, type(e).__name__, msg)
        return e
    except Exception as e:
        raise AssertionError("expected %s, got %s: %s" % (exc.__name__, type(e).__name__, e))
    raise AssertionError("expected %s, nothing raised" % exc.__name__)


class Frame:
    """The display's flush target: a W x H native RGB565 buffer."""

    def __init__(self):
        self.buf = bytearray(W * H * 2)
        self.flushes = 0

    def zero(self):
        for i in range(len(self.buf)):
            self.buf[i] = 0
        self.flushes = 0

    def flush_cb(self, disp, area, color_p):
        aw = area.x2 - area.x1 + 1
        ah = area.y2 - area.y1 + 1
        data = color_p.__dereference__(aw * ah * 2)
        for row in range(ah):
            o = ((area.y1 + row) * W + area.x1) * 2
            self.buf[o:o + aw * 2] = data[row * aw * 2:(row + 1) * aw * 2]
        self.flushes += 1
        disp.flush_ready()


def setup_display(frame):
    disp = lv.display_create(W, H)
    disp.set_color_format(lv.COLOR_FORMAT.RGB565)
    buf = lv.draw_buf_create(W, H, lv.COLOR_FORMAT.RGB565, 0)
    disp.set_draw_buffers(buf, None)
    disp.set_render_mode(lv.DISPLAY_RENDER_MODE.PARTIAL)
    disp.set_flush_cb(frame.flush_cb)
    return disp, buf


def paint_bg(scr):
    scr.set_style_bg_color(lv.color_hex(BG_HEX), 0)
    scr.set_style_bg_opa(lv.OPA.COVER, 0)


def image_dsc(data, w=W, h=H, cf=None):
    if cf is None:
        cf = lv.COLOR_FORMAT.RAW
    return lv.image_dsc_t({"header": {"w": w, "h": h, "cf": cf}, "data_size": len(data), "data": data})


def show(disp, frame, src):
    scr = lv.screen_active()
    scr.clean()
    paint_bg(scr)
    img = lv.image(scr)
    img.set_src(src)
    img.set_pos(0, 0)
    frame.zero()
    scr.invalidate()
    lv.refr_now(disp)
    return img


def background_digest(disp, frame):
    scr = lv.screen_active()
    scr.clean()
    paint_bg(scr)
    frame.zero()
    scr.invalidate()
    lv.refr_now(disp)
    assert frame.flushes > 0
    return sha256_hex(frame.buf)


def check_pixels(name, buf, w, h, rgba_grid, bg_565):
    for y in range(H):
        for x in range(W):
            got = pixel565(buf, W, x, y)
            if x < w and y < h:
                r, g, b, a = rgba_grid[y][x]
                if a == 0:
                    assert got == bg_565, "%s (%d,%d) alpha=0: got 0x%04x want bg 0x%04x" % (name, x, y, got, bg_565)
                elif a == 255:
                    want = rgb565(r, g, b)
                    assert got == want, "%s (%d,%d) opaque: got 0x%04x want 0x%04x" % (name, x, y, got, want)
                else:
                    want = lvgl_blend_565(r, g, b, a, bg_565)
                    # Allow at most 1 LSB per channel if LVGL's SW blend rounds slightly differently
                    gr, gg, gb = unpack565(got)
                    wr, wg, wb = unpack565(want)
                    assert abs(gr - wr) <= 8 and abs(gg - wg) <= 4 and abs(gb - wb) <= 8, (
                        "%s (%d,%d) alpha=%d: got 0x%04x %s want 0x%04x %s"
                        % (name, x, y, a, got, (gr, gg, gb), want, (wr, wg, wb))
                    )
                    assert got != bg_565 and got != rgb565(r, g, b), (
                        "%s (%d,%d) partial alpha=%d was not blended: got 0x%04x" % (name, x, y, a, got)
                    )
            else:
                assert got == bg_565, "%s outside (%d,%d): got 0x%04x want bg 0x%04x" % (name, x, y, got, bg_565)


def main():
    corpus = make_corpus()
    bg_565 = rgb565(*BG_RGB)
    tmp_files = []

    try:
        # 1. lv.init() alone -- BEFORE `import pngio` in user code!
        print("== 1. lv.init() alone (before `import pngio`) decodes from memory and file")
        assert not lv.is_initialized()
        lv.init()
        frame = Frame()
        disp, draw_buf = setup_display(frame)
        bg = background_digest(disp, frame)
        assert pixel565(frame.buf, W, 0, 0) == bg_565, (hex(pixel565(frame.buf, W, 0, 0)), hex(bg_565))

        w_rgba, h_rgba, png_rgba, grid_rgba = corpus["rgba8"]
        dsc_first = image_dsc(png_rgba, 1, 1)
        img = show(disp, frame, dsc_first)
        assert (img.get_src_width(), img.get_src_height()) == (w_rgba, h_rgba)
        check_pixels("rgba8 (memory, after lv.init() only)", frame.buf, w_rgba, h_rgba, grid_rgba, bg_565)
        print("memory source after lv.init() only: %dx%d RGBA pixels exact" % (w_rgba, h_rgba))

        try:
            import fs_driver
        except ImportError:
            fs_driver = None
        if fs_driver is not None:
            fs_driver.register("S")
            p0 = "pngio_lvgl_init_only.png"
            tmp_files.append(p0)
            with open(p0, "wb") as f:
                f.write(png_rgba)
            img = show(disp, frame, "S:" + p0)
            assert (img.get_src_width(), img.get_src_height()) == (w_rgba, h_rgba)
            check_pixels("rgba8 (file, after lv.init() only)", frame.buf, w_rgba, h_rgba, grid_rgba, bg_565)
            print("file source after lv.init() only: %dx%d RGBA pixels exact" % (w_rgba, h_rgba))
        else:
            print("fs_driver not frozen in: file-source check skipped")

        # 2. registration state & idempotence
        print("== 2. registration: pngio present once, LODEPNG absent, re-registering is a no-op")
        import pngio

        names = list(pngio.lvgl_decoders())
        assert "LODEPNG" not in names, "LODEPNG still registered: %s" % names
        assert names.count(DECODER) == 1, "expected one %s, got %s" % (DECODER, names)
        assert names[0] == DECODER, "%s must lead LVGL's decoder list: %s" % (DECODER, names)
        assert pngio.register_lvgl_decoder() is False
        assert pngio.register_lvgl_decoder() is False
        assert list(pngio.lvgl_decoders()) == names
        print("decoders: %s (register_lvgl_decoder() x2 added nothing)" % names)

        # 3. full PNG corpus: pixel comparison from memory and from file
        print("== 3. pixel comparison across all PNG kinds (memory and file)")
        keep = [dsc_first]
        order = (
            "rgb8", "rgba8", "gray8", "gray1", "gray2", "gray4", "gray4_trns",
            "gray_alpha8", "palette1", "palette2", "palette4", "palette8",
            "palette_trns", "rgb_trns", "late_trns", "adam7_rgba",
        )
        assert sorted(order) == sorted(corpus), "a kind is missing from the comparison"
        for name in order:
            cw, ch, png_bytes, grid = corpus[name]
            dsc = image_dsc(png_bytes, 1, 1)
            keep.append(dsc)
            img = show(disp, frame, dsc)
            assert (img.get_src_width(), img.get_src_height()) == (cw, ch), (name, img.get_src_width(), img.get_src_height())
            mem_digest = sha256_hex(frame.buf)
            assert mem_digest != bg, "%s drew nothing" % name
            check_pixels(name + " (mem)", frame.buf, cw, ch, grid, bg_565)

            if fs_driver is not None:
                fn = "pngio_lvgl_%s.png" % name
                tmp_files.append(fn)
                with open(fn, "wb") as f:
                    f.write(png_bytes)
                img_f = show(disp, frame, "S:" + fn)
                assert (img_f.get_src_width(), img_f.get_src_height()) == (cw, ch), name
                file_digest = sha256_hex(frame.buf)
                assert file_digest == mem_digest, "%s: file digest %s != memory digest %s" % (name, file_digest, mem_digest)
            print("%-14s %2dx%-2d  %4d B  sha256 %s..  pixels OK" % (name, cw, ch, len(png_bytes), mem_digest[:16]))

        # 4. non-PNG sources are not claimed
        print("== 4. non-PNG bytes and RGB565 buffers fall through")
        junk = b"not a PNG image at all " * 4
        img = show(disp, frame, image_dsc(junk, 6, 4))
        assert (img.get_src_width(), img.get_src_height()) == (6, 4)
        px_buf = struct.pack("<H", 0xF800) * 8
        px_dsc = image_dsc(px_buf, 8, 1, lv.COLOR_FORMAT.RGB565)
        keep.append(px_dsc)
        img = show(disp, frame, px_dsc)
        assert (img.get_src_width(), img.get_src_height()) == (8, 1)
        assert pixel565(frame.buf, W, 0, 0) == 0xF800
        if fs_driver is not None:
            txt_fn = "pngio_lvgl_not_png.txt"
            tmp_files.append(txt_fn)
            with open(txt_fn, "wb") as f:
                f.write(b"plain text, not a PNG\n")
            img = show(disp, frame, "S:" + txt_fn)
            assert (img.get_src_width(), img.get_src_height()) == (0, 0)
            assert sha256_hex(frame.buf) == bg
        print("non-PNG memory, RGB565 pixels, and text file handled cleanly")

        # 5. corrupt and truncated PNGs refused without crash
        print("== 5. corrupt and truncated PNGs refused without crash")
        good = corpus["rgb8"][2]
        bad_cases = []

        # Truncated at various points
        bad_cases.append(("empty", b""))
        bad_cases.append(("sig_only", b"\x89PNG\r\n\x1a\n"))
        bad_cases.append(("trunc_ihdr", good[:20]))
        bad_cases.append(("trunc_mid_idat", good[:len(good) - 18]))

        # Bad IHDR dimensions (0x4)
        bad_ihdr = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 0, 4, 8, 2, 0, 0, 0)) + png_chunk(b"IEND", b"")
        bad_cases.append(("zero_width", bad_ihdr))

        # 16-bit depth refused cleanly
        raw16 = (b"\x00" + b"\xff\x00" * 6) * 2
        png16 = build_png(2, 2, 16, 2, raw16)
        bad_cases.append(("depth_16", png16))

        # Palette PNG missing PLTE
        no_plte = build_png(2, 2, 8, 3, b"\x00\x00\x01\x00\x01\x00")
        bad_cases.append(("palette_no_plte", no_plte))

        # Unknown critical chunk
        unk_crit = (
            b"\x89PNG\r\n\x1a\n"
            + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + png_chunk(b"ABCD", b"1234")
            + png_chunk(b"IDAT", zlib_stored(b"\x00" + b"\x00" * 6 + b"\x00" + b"\x00" * 6))
            + png_chunk(b"IEND", b"")
        )
        bad_cases.append(("unknown_critical", unk_crit))

        # Bad IHDR CRC
        bad_crc = bytearray(good)
        bad_crc[30] ^= 0xFF
        bad_cases.append(("bad_ihdr_crc", bytes(bad_crc)))

        # Bad IDAT CRC over intact data (the last chunk before the 12-byte IEND)
        bad_crc = bytearray(good)
        bad_crc[len(good) - 13] ^= 0xFF
        bad_cases.append(("bad_idat_crc", bytes(bad_crc)))

        # Corrupt deflate/Adler-32 payload inside IDAT (valid IDAT chunk CRC, bad zlib stream)
        bad_z = bytearray(zlib_stored(b"\x00\x11\x22\x33\x00\x44\x55\x66"))
        bad_z[-2] ^= 0xFF
        corrupt_z = (
            b"\x89PNG\r\n\x1a\n"
            + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 2, 8, 2, 0, 0, 0))
            + png_chunk(b"IDAT", bytes(bad_z))
            + png_chunk(b"IEND", b"")
        )
        bad_cases.append(("bad_adler32", corrupt_z))

        # Invalid PNG row filter type (9)
        bad_flt = build_png(2, 2, 8, 2, b"\x09" + b"\x00" * 6 + b"\x00" + b"\x00" * 6)
        bad_cases.append(("bad_filter", bad_flt))

        for bname, bdata in bad_cases:
            # Use UNKNOWN cf so LVGL's raw BIN fallback does not echo dummy headers
            bdsc = image_dsc(bdata, 4, 4, lv.COLOR_FORMAT.UNKNOWN)
            keep.append(bdsc)
            show(disp, frame, bdsc)
            assert sha256_hex(frame.buf) == bg, "%s drew pixels onto background" % bname
            if fs_driver is not None and len(bdata) > 0:
                bfn = "pngio_lvgl_bad_%s.png" % bname
                tmp_files.append(bfn)
                with open(bfn, "wb") as f:
                    f.write(bdata)
                show(disp, frame, "S:" + bfn)
                assert sha256_hex(frame.buf) == bg, "%s (file) drew pixels onto background" % bname
        print("%d corrupt/truncated cases refused cleanly (background untouched)" % len(bad_cases))

        # 6. open and close 200 times without memory growth
        print("== 6. 200 open/decode/close cycles without memory growth")
        dsc_loop = image_dsc(png_rgba, 1, 1)
        keep.append(dsc_loop)
        img = show(disp, frame, dsc_loop)
        want_rgba_digest = sha256_hex(frame.buf)
        for _ in range(5):
            img.invalidate()
            lv.refr_now(disp)
        gc.collect()
        free_before = gc.mem_free()
        for _ in range(200):
            img.invalidate()
            lv.refr_now(disp)
        gc.collect()
        free_after = gc.mem_free()
        print("memory source x200: mem_free before %d, after %d (delta %+d)" % (free_before, free_after, free_after - free_before))
        assert free_after >= free_before - 4096, "heap shrank across 200 memory decodes: %d -> %d" % (free_before, free_after)
        assert sha256_hex(frame.buf) == want_rgba_digest

        if fs_driver is not None:
            img_f = show(disp, frame, "S:" + tmp_files[0])
            for _ in range(5):
                img_f.invalidate()
                lv.refr_now(disp)
            gc.collect()
            ff_before = gc.mem_free()
            for _ in range(200):
                img_f.invalidate()
                lv.refr_now(disp)
            gc.collect()
            ff_after = gc.mem_free()
            print("file source   x200: mem_free before %d, after %d (delta %+d)" % (ff_before, ff_after, ff_after - ff_before))
            assert ff_after >= ff_before - 4096, "heap shrank across 200 file decodes: %d -> %d" % (ff_before, ff_after)

        # 7. lv.deinit() / lv.init() cycle (no register_lvgl_decoder() call needed!)
        # Keep last without gc.collect() after re-init, matching test_jpegio_lvgl.py's note.
        print("== 7. lv.deinit() / lv.init() cycle restores pngio automatically")
        lv.deinit()
        assert pngio.lvgl_decoders() == ()
        expect_raises(RuntimeError, pngio.register_lvgl_decoder, "lv.init() first")
        lv.init()
        names_after = list(pngio.lvgl_decoders())
        assert names_after.count(DECODER) == 1 and names_after[0] == DECODER, names_after
        assert "LODEPNG" not in names_after, names_after
        frame2 = Frame()
        disp2, draw_buf2 = setup_display(frame2)
        dsc_after = image_dsc(png_rgba, 1, 1)
        keep.append(dsc_after)
        show(disp2, frame2, dsc_after)
        assert sha256_hex(frame2.buf) == want_rgba_digest, "RGBA digest changed after lv.deinit()/lv.init()"
        print("after lv.deinit() -> lv.init() alone: decoders %s, RGBA digest EXACT" % names_after)

        lv.deinit()
        print("pngio LVGL tests passed")
    finally:
        for fn in tmp_files:
            try:
                os.remove(fn)
            except OSError:
                pass


main()
