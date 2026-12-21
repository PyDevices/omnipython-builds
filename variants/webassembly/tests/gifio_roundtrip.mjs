// gifio in the browser build: GifWriter writes a GIF to the in-memory
// filesystem and OnDiskGif plays it back, and a file with transparent frames
// plays to the pixels worked out by hand, and a canvas too large for a 32-bit
// count of bytes is refused.
//
//   node variants/webassembly/tests/gifio_roundtrip.mjs builds/webassembly/omnipython
import path from "node:path";

const dir = path.resolve(process.argv[2]);
const { loadMicroPython } = await import(path.join(dir, "micropython.mjs"));
const mp = await loadMicroPython({ stdout: (l) => console.log(l), stderr: (l) => console.error(l) });

await mp.runPythonAsync(`
import io, os, gifio

# Red, green, blue, white and black are in the writer's palette, so each comes
# back as written.
W, H = 16, 12
COLOURS = (0xF800, 0x07E0, 0x001F, 0xFFFF, 0x0000)

def picture(n):
    buf = bytearray(W * H * 2)
    for y in range(H):
        for x in range(W):
            c = COLOURS[(x // 3 + y // 2 + n) % len(COLOURS)]
            buf[(y * W + x) * 2] = c & 0xFF
            buf[(y * W + x) * 2 + 1] = c >> 8
    return buf

frames = [picture(n) for n in range(3)]
with gifio.GifWriter("/roundtrip.gif", W, H, gifio.RGB565) as writer:
    for n, frame in enumerate(frames):
        writer.add_frame(frame, 0.1 + n / 10)
print("GifWriter wrote", os.stat("/roundtrip.gif")[6], "bytes to /roundtrip.gif")

with gifio.OnDiskGif("/roundtrip.gif") as gif:
    assert (gif.width, gif.height, gif.frame_count) == (W, H, 3)
    assert round(gif.duration * 100) == 60, gif.duration
    for n in range(4):
        delay = gif.next_frame()
        assert round(delay * 10) == 1 + n % 3, delay
        assert gif.bitmap == frames[n % 3], "frame %d is not what was written" % (n % 3)
print("OnDiskGif played its 3 frames and the first again, as written")
os.remove("/roundtrip.gif")

# test_gifio.py's file: frame 0 is removed to the background colour, frame 1
# has transparent pixels and is removed to empty, frame 2 is put back to what
# was there, and frame 3 has no graphic control extension.
TRANSPARENT_GIF = (
    b"GIF89a\\x04\\x00\\x04\\x00\\xf1\\x02\\x00\\xff\\x00\\x00\\x00\\xff\\x00\\x00\\x00\\xff\\xff\\xff\\xff"
    b"!\\xff\\x0bNETSCAPE2.0\\x03\\x01\\x00\\x00\\x00"
    b"!\\xf9\\x04\\x08\\x05\\x00\\x00\\x00,\\x00\\x00\\x00\\x00\\x04\\x00\\x03\\x00\\x00\\x02\\x05\\x04\\x12\\x86\\xc2R\\x00"
    b"!\\xf9\\x04\\t\\x00\\x00\\x03\\x00,\\x01\\x00\\x01\\x00\\x02\\x00\\x02\\x00\\x00\\x02\\x03\\xcc\\x06\\x05\\x00"
    b"!\\xf9\\x04\\r\\x07\\x00\\x03\\x00,\\x02\\x00\\x00\\x00\\x02\\x00\\x02\\x00\\x00\\x02\\x03\\x04\\x06\\x05\\x00"
    b",\\x00\\x00\\x03\\x00\\x04\\x00\\x01\\x00\\x00\\x02\\x02\\x8cS\\x00;")
PLAYS = (
    (("RRGG", "RRGG", "BBBB", "...."), 5),
    (("BBBB", "BGBB", "BBRB", "...."), 10),
    (("BBRR", "B..R", "B..B", "...."), 7),
    (("BBBB", "B..B", "B..B", "GGGG"), 0),
    (("RRGG", "RRGG", "BBBB", "...."), 5),
)
letters = {0xF800: "R", 0x07E0: "G", 0x001F: "B", 0: "."}
with gifio.OnDiskGif(io.BytesIO(TRANSPARENT_GIF)) as gif:
    for n, (rows, delay) in enumerate(PLAYS):
        assert round(gif.next_frame() * 100) == delay, "play %d's delay" % n
        bitmap = gif.bitmap
        got = tuple("".join(letters.get(bitmap[i] | (bitmap[i + 1] << 8), "?")
                            for i in range(y * 8, y * 8 + 8, 2)) for y in range(4))
        assert got == rows, "play %d: %s, not %s" % (n, got, rows)
print("transparent frames and each way of removing a frame: as worked out by hand")
# This build counts bytes in 32 bits. A 46341 x 46341 canvas needs 4,294,976,562
# for its bitmap, which wraps to 9,266: it must be refused, not opened small.
def big_canvas(width, height):
    return (b"GIF89a" + width.to_bytes(2, "little") + height.to_bytes(2, "little") + b"\\x80\\x00\\x00"
            + b"\\x00\\x00\\x00\\xff\\xff\\xff" + b",\\x00\\x00\\x01\\x00\\x01\\x00\\x01\\x00\\x00"
            + b"\\x02\\x02\\x4c\\x01\\x00" + b";")

for w, h in ((46341, 46341), (65535, 65535), (32768, 32768), (65535, 32769)):
    for make in (lambda: gifio.OnDiskGif(io.BytesIO(big_canvas(w, h))),
                 lambda: gifio.GifWriter(io.BytesIO(), w, h, gifio.RGB565)):
        try:
            made = make()
        except ValueError as e:
            assert "too large" in str(e), e
        else:
            size = len(made.bitmap) if hasattr(made, "bitmap") else None
            raise AssertionError("a %d x %d canvas was accepted; bitmap of %s bytes" % (w, h, size))
print("canvases whose size doesn't fit 32 bits: refused by both classes")
print("gifio: ok")
`);
