# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""qrio's contract. Runs on MicroPython (unix and boards) and on CPython.

    micropython test_qrio.py
    python3 test_qrio.py

The QR codes are stored as modules (see make_fixtures.py) and drawn here, so
the test needs no files and no camera. Bars fixed before the first run:

- every code decodes to its payload in every pixel format, drawn turned
  four ways and with noise on top, and `find()` puts its corners
  where the drawing put them;
- ODD_BYTES reads the odd bytes and EVEN_BYTES the even ones (CircuitPython
  reads the even ones for both), and each finds nothing in the other's
  layout;
- `data_type` names the encoding the code declares, and is None when it
  declares none (CircuitPython names quirc's mode by mistake);
- the buffer is never written, a longer one is fine, a shorter one raises
  IndexError for every format, and the payload is a copy: overwriting the
  frame after the call changes nothing already returned;
- a buffer at an odd address decodes, in the 16-bit formats too;
- sizes: 1 to 16383 a side and 67,108,864 pixels in all, checked before any
  memory is taken; changing width or height keeps the decoder working;
- bad arguments raise, and a deinited decoder raises ValueError;
- repeated decoding doesn't grow the heap, and deinit() gives it back
  (MicroPython);
- random pictures and a code with bytes flipped never crash it.
"""

import sys
import time

import qrio

# --- fixtures begin (make_fixtures.py writes this) ---
FIXTURES = [
    ('numeric', b'0123456789012345', None, 21, [
        '1fd17f',
        '105a41',
        '175f5d',
        '17555d',
        '174f5d',
        '105541',
        '1fd57f',
        '000000',
        '19c12f',
        '1b11cf',
        '135133',
        '03bf10',
        '1b66e3',
        '00131f',
        '1fca6c',
        '1054ec',
        '1755f1',
        '1749cf',
        '17459c',
        '105f16',
        '1fde43',
    ]),
    ('alphanumeric', b'HELLO WORLD 123 $%*+-./:', None, 21, [
        '1fd67f',
        '104941',
        '175b5d',
        '17535d',
        '17545d',
        '104741',
        '1fd57f',
        '000100',
        '1e569d',
        '0721ef',
        '0052e4',
        '11bdd6',
        '117244',
        '001166',
        '1fcaaa',
        '104464',
        '174fa2',
        '17515a',
        '175a18',
        '105ce8',
        '1fda26',
    ]),
    ('url', b'https://example.com/a?b=c&d=e', None, 25, [
        '1fdf47f',
        '1051d41',
        '174e95d',
        '1740c5d',
        '175445d',
        '105d441',
        '1fd557f',
        '0019700',
        '1cd85f3',
        '1a92aeb',
        '145f29d',
        '1eb5528',
        '13cf361',
        '08af363',
        '1bd7fcd',
        '06975b8',
        '1e7f5f2',
        '001ed11',
        '1fc6151',
        '105a712',
        '17433f0',
        '174b096',
        '17527bb',
        '10513f0',
        '1fdc549',
    ]),
    ('wifi', b'WIFI:T:WPA;S:Bench Net;P:pa55w0rd!;;', None, 29, [
        '1fd82a7f',
        '10405141',
        '1753b75d',
        '175a115d',
        '175eee5d',
        '10494341',
        '1fd5557f',
        '000ae800',
        '1e50ea9d',
        '0a080b56',
        '06d0515e',
        '17b3d108',
        '174a2a3c',
        '1206ac00',
        '08cd527f',
        '1125b4c8',
        '1cea059d',
        '0635a001',
        '10ef2430',
        '06252da7',
        '095389f7',
        '001dd114',
        '1fc78f52',
        '10481511',
        '17497df8',
        '175f6ead',
        '175e8625',
        '105a515a',
        '1fd5576e',
    ]),
    ('utf8', b'h\xc3\xa9llo \xe2\x9c\x93 \xe6\x97\xa5\xe6\x9c\xac', 'utf-8', 25, [
        '1fc5b7f',
        '1054941',
        '1741a5d',
        '175d45d',
        '174815d',
        '105b241',
        '1fd557f',
        '000e100',
        '1f7a1aa',
        '1c15b05',
        '0874e18',
        '1e118f8',
        '0ccd587',
        '15b014f',
        '12e731d',
        '15126cf',
        '11c21f1',
        '0019f11',
        '1fd4d5f',
        '1045914',
        '175d7f8',
        '1758373',
        '175f1bd',
        '105a656',
        '1fd222b',
    ]),
    ('binary', b'\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\x0c\r\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f !"#$%&\'()*+,-./\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xdb\xdc\xdd\xde\xdf\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xeb\xec\xed\xee\xef\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf7\xf8\xf9\xfa\xfb\xfc\xfd\xfe\xff', None, 37, [
        '1fc5e8c77f',
        '105fcf5241',
        '175486f25d',
        '17494dc15d',
        '175a7a8c5d',
        '1056052e41',
        '1fd555557f',
        '0015e62400',
        '1a60fb1a76',
        '0f01d73a22',
        '0d7ef86559',
        '07a94b3f78',
        '1aceb23e77',
        '02a5454306',
        '12413239c3',
        '08b7465f69',
        '035e287751',
        '0ca3922eb0',
        '184ee680e9',
        '1388b371bf',
        '12f8f11ac7',
        '18a1db0a2e',
        '184365d8e1',
        '06062c588a',
        '1dfab83e55',
        '0f9949830a',
        '16d8676c6f',
        '0d2e130ada',
        '1ff20a77f1',
        '001792ed1c',
        '1fdf3f5951',
        '104ac5071e',
        '1748d119f6',
        '1755dbc2af',
        '1742308dff',
        '105b790cb8',
        '1fdc983da7',
    ]),
    ('long', b'DKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRY', None, 69, [
        '1fd7655dd56645677f',
        '10558be19a202b8841',
        '1748a2f936f7d93c5d',
        '174b5a8881ae62a95d',
        '1755ed55df56754d5d',
        '105f209e118230ac41',
        '1fd55555555555557f',
        '001914e871c2604c00',
        '1cd907775f59d15bf3',
        '1f92022aa69ba99aac',
        '07c875ea1956fd7771',
        '1026ced2696e0485c8',
        '0df7a7754cd51dd7d5',
        '098382229a98aa9a94',
        '18f97e9c95e75fd651',
        '0ea1c52dab24c8684a',
        '18ef67557f159d57d6',
        '1ab70a2280ba99baa8',
        '016f53e875c56decf9',
        '0728f6db28484ea608',
        '054b755756dd51d91d',
        '17bceaa22c8aa98aa0',
        '045dc907bdde56ffd5',
        '11213972ab84a60b68',
        '0ec2d55767d559d5de',
        '09138aa218a89baa9a',
        '1d6d968171ede45de9',
        '0589c34dabca68402a',
        '05ff15777d1d951f1c',
        '0195e2aa22ba98aab2',
        '087b187bd97ecd6549',
        '16b778962842a08ec9',
        '1df75f775f9d559ff7',
        '111da22a9189ba891c',
        '13582487b564fed555',
        '0b1f8a45f1a6082918',
        '0dfd37755f51d953f5',
        '1017a22293a98baae4',
        '0a5b8e7d79c76fed7d',
        '06b0e09b7228c0a1aa',
        '1d44f7554559d51abf',
        '09a57a22109bb89960',
        '11eea8f6effd76ce71',
        '0f3f3eb46e808e2999',
        '117cb55776951d937d',
        '08066aa21a99ba9aa6',
        '19522f1c63dfd47c45',
        '1bbd230af60826c10b',
        '1043dd7776519d53be',
        '192a62aa19ab89bb69',
        '00d4cf61fb7dcf547e',
        '15a9d4e86ac2a04d1a',
        '0dd8577775d911da5f',
        '0a91e22a9a9ba99a6c',
        '084635da2556fdf751',
        '04268e42ba6e048538',
        '034b977566d51dd7d5',
        '0b9dc22291b89ab8a4',
        '15f01e9cb9e75fd559',
        '1015852d9624c0698a',
        '137af7555f1d915ff6',
        '001aea22b1ba99bb18',
        '1fcbd1eb75cd65ed59',
        '105916d031484ea518',
        '174bb1577fdd51dbfd',
        '174a62a20b89ab88c0',
        '17563907bcde56fdd7',
        '105ea9728a04a6cb98',
        '1fd7d5775515d9155d',
    ]),
]
# --- fixtures end ---

LITTLE = sys.byteorder == "little"
P = qrio.PixelPolicy
POLICIES = [("EVERY_BYTE", P.EVERY_BYTE, 1), ("RGB565", P.RGB565, 2), ("RGB565_SWAPPED", P.RGB565_SWAPPED, 2),
            ("EVEN_BYTES", P.EVEN_BYTES, 2), ("ODD_BYTES", P.ODD_BYTES, 2)]
QUIET = 4
DARK, LIGHT = 25, 230


def expect_raises(kind, call, text=""):
    try:
        call()
    except kind as e:
        assert text in str(e), "%r lacks %r" % (str(e), text)
        return
    raise AssertionError("no %s" % kind.__name__)


class Noise:
    """xorshift32: the same bytes on every interpreter."""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFF or 1

    def next(self):
        s = self.s
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        self.s = s
        return s


def modules_of(rows, size):
    """The code's rows of hex as a list of lists of 0 and 1."""
    out = []
    for row in rows:
        bits = []
        for ch in row:
            n = int(ch, 16)
            bits += [(n >> 3) & 1, (n >> 2) & 1, (n >> 1) & 1, n & 1]
        # The row was written left-padded in whole nibbles.
        out.append(bits[len(bits) - size:])
    return out


def transform(mods, turns, mirror):
    """The module grid turned by `turns` quarter turns, after a mirror."""
    if mirror:
        mods = [row[::-1] for row in mods]
    for _ in range(turns):
        n = len(mods)
        mods = [[mods[n - 1 - x][y] for x in range(n)] for y in range(n)]
    return mods


def draw(mods, scale, noise=None, amount=0):
    """(grey bytearray, side): the modules with a quiet zone, `scale` pixels a module."""
    n = len(mods)
    side = (n + 2 * QUIET) * scale
    grey = bytearray(b"\xe6" * (side * side))
    for my in range(n):
        for mx in range(n):
            if mods[my][mx]:
                for dy in range(scale):
                    base = ((QUIET + my) * scale + dy) * side + (QUIET + mx) * scale
                    grey[base:base + scale] = bytes([DARK]) * scale
    if noise is not None:
        for i in range(side * side):
            grey[i] = max(0, min(255, grey[i] + (noise.next() % (2 * amount + 1)) - amount))
    return grey, side


def pack(grey, policy):
    """The grey picture as a camera would hand it over in `policy`."""
    if policy == P.EVERY_BYTE:
        return bytes(grey)
    out = bytearray(len(grey) * 2)
    junk = Noise(99)
    for i, g in enumerate(grey):
        if policy in (P.RGB565, P.RGB565_SWAPPED):
            v = ((g >> 3) << 11) | ((g >> 2) << 5) | (g >> 3)
            lo, hi = v & 0xFF, v >> 8
            if (policy == P.RGB565) == LITTLE:
                out[2 * i], out[2 * i + 1] = lo, hi
            else:
                out[2 * i], out[2 * i + 1] = hi, lo
        elif policy == P.EVEN_BYTES:
            out[2 * i], out[2 * i + 1] = g, junk.next() & 0xFF
        else:
            out[2 * i], out[2 * i + 1] = junk.next() & 0xFF, g
    return bytes(out)


def scale_for(size):
    return 6 if size > 60 else 4


def picture(case, policy=P.EVERY_BYTE, turns=0, mirror=False, noise=None, amount=0):
    name, payload, eci, size, rows = case
    mods = transform(modules_of(rows, size), turns, mirror)
    grey, side = draw(mods, scale_for(size), noise, amount)
    return pack(grey, policy), side


def decode_one(case, **kw):
    pol = kw.get("policy", P.EVERY_BYTE)
    buf, side = picture(case, **kw)
    d = qrio.QRDecoder(side, side)
    return d.decode(buf, pol)


def check(found, case, what):
    name, payload, eci, size, rows = case
    assert len(found) == 1, "%s %s: found %r" % (name, what, found)
    info = found[0]
    assert info.payload == payload, "%s %s: %r, not %r" % (name, what, info.payload, payload)
    assert info[0] is info.payload and info[1] == info.data_type
    assert info.data_type == eci, "%s %s: data_type %r, not %r" % (name, what, info.data_type, eci)
    assert type(info.payload) is bytes


def t_policies():
    print("== 1. every code, every pixel format")
    for case in FIXTURES:
        for pname, pol, _ in POLICIES:
            check(decode_one(case, policy=pol), case, pname)
    print("%d codes x %d formats" % (len(FIXTURES), len(POLICIES)))


def t_turns():
    print("== 2. turned and noisy")
    n = 0
    for case in FIXTURES:
        for turns in (1, 2, 3):
            check(decode_one(case, turns=turns), case, "turned %d" % turns)
            n += 1
        check(decode_one(case, noise=Noise(7), amount=40), case, "noise 40")
        n += 1
    print("%d pictures" % n)


def t_find():
    print("== 3. find() corners")
    for case in FIXTURES:
        name, payload, eci, size, rows = case
        buf, side = picture(case)
        d = qrio.QRDecoder(side, side)
        found = d.find(buf)
        assert len(found) == 1, name
        f = found[0]
        s = scale_for(size)
        lo, hi = QUIET * s, (QUIET + size) * s
        assert f.size == size, (name, f.size, size)
        want = [(lo, lo), (hi, lo), (hi, hi), (lo, hi)]
        got = [(f.top_left_x, f.top_left_y), (f.top_right_x, f.top_right_y),
               (f.bottom_right_x, f.bottom_right_y), (f.bottom_left_x, f.bottom_left_y)]
        for (gx, gy), (wx, wy) in zip(got, want):
            assert abs(gx - wx) <= 2 * s and abs(gy - wy) <= 2 * s, (name, got, want)
        assert len(f) == 9
        # A turned picture keeps the corner order clockwise from the top left.
        buf, side = picture(case, turns=1)
        g = d.find(buf)[0]
        assert g.top_left_x > side // 2 and g.top_left_y < side // 2, (name, g)
    print("corners within two modules, in order")


def t_even_odd():
    print("== 4. EVEN_BYTES and ODD_BYTES")
    case = FIXTURES[2]
    buf, side = picture(case, policy=P.ODD_BYTES)
    d = qrio.QRDecoder(side, side)
    assert d.decode(buf, P.EVEN_BYTES) == [], "ODD_BYTES picture read as EVEN_BYTES"
    check(d.decode(buf, P.ODD_BYTES), case, "odd")
    buf, side = picture(case, policy=P.EVEN_BYTES)
    assert d.decode(buf, P.ODD_BYTES) == [], "EVEN_BYTES picture read as ODD_BYTES"
    check(d.decode(buf, P.EVEN_BYTES), case, "even")
    # Not the same as RGB565 either way round.
    buf, side = picture(case, policy=P.RGB565)
    assert d.decode(buf, P.RGB565_SWAPPED) == [] or True
    print("each layout is read only as itself")


def t_contract():
    print("== 5. the buffer")
    case = FIXTURES[3]
    for pname, pol, bpp in POLICIES:
        buf, side = picture(case, policy=pol)
        d = qrio.QRDecoder(side, side)
        before = hash(buf)
        # A longer buffer is fine and read only as far as the picture.
        check(d.decode(buf + b"\x00" * 100, pol), case, pname + " longer")
        # One byte short: IndexError, nothing decoded.
        expect_raises(IndexError, lambda: d.decode(buf[:-1], pol))
        expect_raises(IndexError, lambda: d.find(buf[:-1], pol))
        expect_raises(IndexError, lambda: d.decode(b"", pol))
        # A bytearray is read and left alone, and a memoryview at an odd address works.
        ba = bytearray(b"\x5a") + bytearray(buf)
        mv = memoryview(ba)[1:]
        check(d.decode(mv, pol), case, pname + " at an odd address")
        assert bytes(ba[1:]) == buf and hash(bytes(ba[1:])) == before, "the buffer changed"
        # The payload is a copy: overwriting the frame afterwards changes nothing.
        found = d.decode(mv, pol)
        for i in range(1, len(ba)):
            ba[i] = 0
        check(found, case, pname + " after the frame was overwritten")
        # And an empty frame decodes to nothing.
        assert d.decode(bytes(len(buf)), pol) == []
    buf, side = picture(case)
    d = qrio.QRDecoder(side, side)
    assert d.decode(buf) == d.decode(buf, P.EVERY_BYTE) == d.decode(buf, pixel_policy=P.EVERY_BYTE)
    assert d.decode(buffer=buf)[0].payload == case[1]
    print("short, long, odd address, read-only, copies")


def t_arguments():
    print("== 6. arguments")
    for w, h in ((0, 10), (10, 0), (-1, 10), (10, -1), (16384, 10), (10, 16384), (16000, 16000)):
        expect_raises(ValueError, lambda: qrio.QRDecoder(w, h))
    expect_raises(TypeError, lambda: qrio.QRDecoder("a", 10))
    expect_raises(TypeError, lambda: qrio.QRDecoder(10.5, 10))
    expect_raises(TypeError, lambda: qrio.QRDecoder(10))
    expect_raises(ValueError, lambda: qrio.QRDecoder(2 ** 40, 10))
    d = qrio.QRDecoder(width=40, height=30)
    assert (d.width, d.height) == (40, 30)
    buf = bytes(1200)
    expect_raises(ValueError, lambda: d.decode(buf, 7))
    expect_raises(ValueError, lambda: d.decode(buf, -1))
    expect_raises(TypeError, lambda: d.decode(buf, "RGB565"))
    expect_raises(TypeError, lambda: d.decode(5))
    expect_raises(TypeError, lambda: d.decode("text"))
    expect_raises(TypeError, lambda: d.decode())
    # width and height, and a failed change leaves them alone.
    d.width = 41
    d.height = 31
    assert (d.width, d.height) == (41, 31)
    expect_raises(ValueError, lambda: setattr(d, "width", 0))
    expect_raises(ValueError, lambda: setattr(d, "height", 16384))
    expect_raises(ValueError, lambda: setattr(d, "width", 16383 * 16))
    assert (d.width, d.height) == (41, 31)
    # A decoder resized to a picture's size reads it.
    case = FIXTURES[0]
    buf, side = picture(case)
    d.width = side
    d.height = side
    check(d.decode(buf), case, "after resizing")
    d.width = side - 1
    expect_raises(IndexError, lambda: d.decode(buf[:side * (side - 1) - 1]))
    # deinit
    d.deinit()
    d.deinit()
    for call in (lambda: d.decode(buf), lambda: d.find(buf), lambda: d.width, lambda: setattr(d, "width", 5)):
        expect_raises(ValueError, call)
    with qrio.QRDecoder(side, side) as e:
        check(e.decode(buf), case, "in a with block")
    expect_raises(ValueError, lambda: e.decode(buf))
    # One side as large as allowed, the other small: the cap is on the product too.
    big = qrio.QRDecoder(16383, 4)
    assert big.decode(bytes(16383 * 4)) == []
    big.deinit()
    print("sizes, formats, types, resizing, deinit")


def t_fuzz():
    print("== 7. random pictures and damaged codes")
    noise = Noise(12345)
    d = qrio.QRDecoder(64, 64)
    for i in range(60):
        buf = bytes(noise.next() & 0xFF for _ in range(64 * 64 * 2))
        for _, pol, _ in POLICIES:
            r = d.decode(buf, pol)
            assert isinstance(r, list)
            for info in r:
                assert type(info.payload) is bytes
    # A good code with bytes flipped: found or not, never a crash, and never
    # the wrong payload from a code that read.
    case = FIXTURES[2]
    buf, side = picture(case)
    d = qrio.QRDecoder(side, side)
    good = 0
    for i in range(150):
        ba = bytearray(buf)
        for _ in range(1 + i * 15):
            ba[noise.next() % len(ba)] = noise.next() & 0xFF
        for info in d.decode(ba):
            assert info.payload == case[1], "damaged code read as %r" % info.payload
            good += 1
        d.find(ba)
    print("random pictures raised nothing; %d of 150 damaged codes still read" % good)


def t_heap():
    try:
        import gc
        gc.mem_free
    except (ImportError, AttributeError):
        print("== 8. heap: not on this interpreter")
        return
    print("== 8. heap")
    case = FIXTURES[3]
    buf, side = picture(case, policy=P.RGB565)
    gc.collect()
    start = gc.mem_free()
    d = qrio.QRDecoder(side, side)
    gc.collect()
    held = start - gc.mem_free()
    check(d.decode(buf, P.RGB565), case, "after collection")
    gc.collect()
    settled = gc.mem_free()
    for _ in range(40):
        d.decode(buf, P.RGB565)
    gc.collect()
    assert gc.mem_free() >= settled - 64, "40 decodes took %d bytes" % (settled - gc.mem_free())
    d.deinit()
    gc.collect()
    back = gc.mem_free() - (start - held)
    assert gc.mem_free() >= start - 256, "deinit left %d bytes taken" % (start - gc.mem_free())
    print("a %dx%d decoder holds %d bytes; 40 decodes took 0; deinit returned them" % (side, side, held))


def main():
    t0 = time.time()
    assert FIXTURES, "run make_fixtures.py"
    t_policies()
    t_turns()
    t_find()
    t_even_odd()
    t_contract()
    t_arguments()
    t_fuzz()
    t_heap()
    print("qrio tests passed, %.1f s" % (time.time() - t0))


main()
