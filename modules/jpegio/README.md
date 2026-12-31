# jpegio — baseline JPEG decoder (CircuitPython API, TJpgDec R0.03) and encoder

`import jpegio` gives MicroPython the same `JpegDecoder` CircuitPython ships
natively, so one script decodes on both — CircuitPython uses its own, a
MicroPython firmware built with this module uses this one. It exists so a
`displaydev` firmware can show a camera's MJPEG frames (or a JPEG on flash)
without carrying LVGL for its decoder.

```bash
./build.py --port esp32 --board ESP32_GENERIC_P4 --variant C6_WIFI --flash 16MB --modules displayif,jpegio
```

It lived in displayif until 2026-10-06, when it moved here on its own (the
media modules roadmap's Phase 1), so a firmware that wants JPEG now names
`jpegio` (`all` includes it). Platform-neutral C: built on every port from this
directory's [`micropython.mk`](micropython.mk) / [`micropython.cmake`](micropython.cmake). Output is native-order RGB565, block by block, straight
from TJpgDec — no full-frame buffer inside the module.

Beside the `lvgl` usermod it is also LVGL's JPEG decoder: the
same TJpgDec, registered through LVGL's public `lv_image_decoder_create`
API, so `lv.image` shows JPEGs (webcam MJPEG frames included) with one
decoder in the firmware — see [LVGL image decoder](#lvgl-image-decoder).

```python
import jpegio
decoder = jpegio.JpegDecoder()          # allocates its ~3.7 KB work area once
width, height = decoder.open("/sd/photo.jpg")
buf = bytearray(width * height * 2)     # RGB565, tight, row-major
decoder.decode(buf)
display_drv.blit_rect(buf, 0, 0, width, height)

# camera: hand each MCU block straight to the display, no frame buffer
width, height = decoder.open(frame)     # bytes/bytearray/memoryview of one MJPEG frame
decoder.decode(lambda x, y, w, h, mv: display_drv.blit_rect(mv, x, y, w, h), 1)

# and back: any RGB565 buffer to JPEG bytes
data = jpegio.JpegEncoder(quality=80).encode(buf, width, height)
```

`JpegEncoder` encodes on every port, in software, and on the ESP32-P4 it uses
the chip's JPEG engine instead. The P4 can decode on its engine too, when you
ask: `JpegDecoder(hardware=True)`. See [Encoding](#encoding) and
[Hardware decode](#hardware-decode-esp32-p4).

[`examples/jpegio_simpletest.py`](examples/jpegio_simpletest.py) encodes a picture to JPEG and decodes it back, at full size and at one eighth.

[`examples/jpegio_viewer.py`](examples/jpegio_viewer.py) shows the JPEGs another board or a computer sends on a screen, decoding each one at the size the screen needs.

## API

### `jpegio.JpegDecoder(*, hardware=False)`

No positional arguments (`hardware=` is below, under
[Hardware decode](#hardware-decode-esp32-p4)). Holds TJpgDec's decoder state and its `TJPGD_WORKSPACE_SIZE`
(3500-byte, CircuitPython's number) work area inside the object, allocated
once — create one decoder and reuse it, as CP's docs advise.

### `open(source) -> (width, height)`

Positional-only, like CP. `source` is one of:

- `str` — a path; opened `"rb"` by the module and closed after `decode()`
  (or when `open()` fails, or on the next `open()`).
- a bytes-like object (`bytes`, `bytearray`, `memoryview`, anything with the
  buffer protocol) — read in place through the buffer protocol; the source is
  not copied. Keep it alive and unchanged until `decode()` returns.
- a binary stream: any object with MicroPython's native stream protocol
  (`open(...)` files, `io.BytesIO`, sockets). Unseekable streams are fine;
  skipped segments are read through, never seeked. Text streams,
  pure-Python objects that merely define `read()`, and anything else
  (`None`, an int, a list) are not accepted (TypeError).

Parses the headers (`jd_prepare`) and returns the image size. `width` and
`height` are also readable as properties and track the last `open()`:
valid after a successful one (still valid after its `decode()`, so
`blit_rect(buf, 0, 0, decoder.width, decoder.height)` works), RuntimeError
`width needs a successful open()` before any `open()` or after one that
failed — a failed `open()` never leaves the previous image's size behind.

**What is sniffed: nothing beyond SOI.** The stream goes to `jd_prepare`,
which scans for `FF D8` and then takes the segments in whatever order they
arrive. There is deliberately no JFIF/APP0 check: UVC MJPEG frames from a
webcam are `SOI → DQT → SOF0 → DHT → … → DRI → SOS`, not JFIF-first, and an
`is_jpg()`-style sniff rejects every one of them. Restart markers (DRI) are
handled by TJpgDec.

### `decode(target, scale=0, x=0, y=0, *, stride=None) -> None`

Decodes the image opened by the last `open()`. One-shot, like CP: the stream
is consumed, so `open()` again before the next `decode()` (RuntimeError
`decode() without open()` otherwise).

- `scale` 0..3 — downscale by 1, 1/2, 1/4, 1/8 (TJpgDec's `JD_USE_SCALE`).
  The decoded image is `(width >> scale) x (height >> scale)`; 1/8 is the
  cheap one (DC-only, no IDCT). Other values: ValueError.
- `x`, `y` (0..65535, the range of the image size itself) — where the
  decoded image's top-left corner lands, in pixels, in both target modes.
  Anything else: ValueError.
- `target` — either a **buffer** or a **callable**.

**Buffer target.** A writable buffer-protocol object (`bytearray`,
`memoryview`, a `framebuf.FrameBuffer`-compatible object) of native-order
RGB565 pixels, row-major. Rows are `stride` pixels apart (default: the
decoded width, i.e. a tight buffer of exactly
`(width >> scale) * (height >> scale) * 2` bytes). Before decoding, the
module checks `x + decoded_width <= stride` and that the last pixel written
fits in the buffer; otherwise ValueError naming the numbers, e.g.
`target too small: 320x240 at (0, 0) with stride 320 needs 153600 bytes,
buffer has 1024`. The fit is decided without computing
`(y + decoded_height - 1) * stride`, so a `stride` / `y` pair whose product
wraps `size_t` (32 bits on the MCU ports) is refused too (`... the last
pixel's offset overflows size_t`), never let through. Because the default
`stride` is the decoded width, `x > 0` always needs `stride` — the row
width of the target in pixels — and the error says so (`x + decoded width
(5 + 320) exceeds the default stride 320 (the decoded width): pass
stride=...`); `y > 0` needs only a buffer with enough rows. A rejected call
leaves the opened image in place, so `decode()` can be retried with a
better target without another `open()`. Each TJpgDec output block is
copied row by row into place.

**Callable target.** Called once per TJpgDec output block, in raster order:

```python
callback(x, y, w, h, mv)
```

`x, y` are the block's position (with `decode()`'s `x`, `y` added), `w, h`
its size, `mv` a read-only `memoryview('H')` of `w * h` native-order RGB565
pixels — `len(mv) == w * h`, `mv[0]` is the first pixel as an int, and
`bytes(mv)` / any buffer-protocol consumer (`display_drv.blit_rect`) sees
`w * h * 2` bytes. `mv` views TJpgDec's own output buffer and is valid only
until the callback returns; a reference kept past that reads a zero-length
view (the module truncates it after each decode). One memoryview object is
created per decoder and reused for every block, so the callback path
allocates nothing per block. Blocks are MCU-sized (8x8, 16x8 or 16x16 pixels
before scaling) and clipped at the right/bottom edge; together they cover
the decoded image exactly once. An exception raised inside the callback
propagates out of `decode()`; the decoder closes its source and needs a new
`open()`. `stride` is not accepted with a callable (TypeError).

**No byte swapping.** Pixels are native-order RGB565 (on little-endian
targets `0xF800` red is the bytes `00 F8`). Displays that want big-endian
RGB565 get it from `display_drv`, which byte-swaps itself; CP's
`RGB565_SWAPPED` output is CP's convention, not this module's.

## Encoding

### `jpegio.JpegEncoder(quality=80, subsampling=420, *, hardware=None, exact=True)`

`quality` is 1..100. `subsampling` is `420` (chroma at half resolution each
way, what cameras and the web use) or `444` (full colour resolution, larger).
`hardware=None` uses the chip's JPEG engine where there is one (the ESP32-P4)
and software everywhere else, `False` always uses software, and `True` insists
on the engine, raising `OSError` here on a chip without one.

`exact=False` matters only on the P4's engine. That engine widens RGB565 by
zero-filling, so full red reads as 248 rather than 255, and every colour sits
at the bottom of its step. By default jpegio widens each pixel the way a
display does before the engine sees it, which makes the engine's JPEG as
faithful as the software one. With `exact=False` the engine reads the buffer
itself: no copy, and on a 720x720 frame about 10 ms instead of 57. In return,
red and blue run up to 7 levels dark. That's the right trade for a camera
stream; it's what cameraio's `capture_jpeg()` uses.

### `encode(buffer, width, height, *, format=jpegio.RGB565, stride=None, swap=False) -> bytes`

`buffer` holds `height` rows of `width` pixels, each row starting `stride`
bytes after the last (default: rows are tight). `format` is `jpegio.RGB565`
(native byte order, what `decode()` writes; `swap=True` for the byte-swapped
order many SPI displays keep) or `jpegio.GS8` (one byte per pixel). Returns a
baseline JFIF JPEG that any decoder reads, Pillow and browsers included.
After a call, the encoder's `hardware` attribute says whether the engine did it.

The software encoder is stb_image_write's JPEG writer (see
[NOTICE](#notice--stb_image_write)), reading the buffer in place. Measured at
quality 80, 4:2:0:

| 720x720 frame | ms |
|---|---|
| ESP32-P4 engine, `exact=False` | 10 |
| ESP32-P4 engine (default) | 57–77 |
| ESP32-P4 software | 262 |
| desktop (unix port) software | 11 |

The engine's input copy and output buffer are kept for the next call, and
given back when a much smaller image comes along.

The default `exact=True` needs that copy at 3 bytes a pixel, in one piece:
6.2 MB for a 1920x1080 frame. With a camera running, an ESP32-P4X-EYE had
about 4 MB in one piece, so anything over about 1280x720 doesn't get it.
`hardware=None` then encodes in software, about 9 s for that frame at
quality 90, and `hardware=True` raises `OSError` saying so. With
`exact=False` the same frame takes 57 ms on the engine, so use it for camera
frames this size:

| 1920x1080 camera frame, quality 90, camera running | ms |
|---|---|
| ESP32-P4 engine, `exact=False` | 57 |
| ESP32-P4 engine, `exact=True` | no room |
| ESP32-P4 software | about 9,400 |

The software and hardware encoders write different bytes for the same image
(different quantisation and rounding); both decode to the source within the
same quality threshold (the test, [`tests/test_jpegio_encode.py`](tests/test_jpegio_encode.py), holds both
to it).

Other C modules can encode through `jpegio._api`, the `jpegio_api_t` in
[`src/jpegio.h`](src/jpegio.h); cameraio's `capture_jpeg()` does. Look it up with
`module_api_find()` in [`module_api.h`](https://github.com/PyDevices/micropython-natmod/blob/v0.2.0/natmod/include/module_api.h), which gives `NULL` in a
firmware without jpegio.

### Hardware decode (ESP32-P4)

`JpegDecoder(hardware=True)` uses the P4's JPEG engine to decode a whole
baseline image into an RGB565 buffer at `scale=0`. Use `x`, `y` and `stride`
as usual. A path or stream is read whole at `open()` because the engine needs
the full JPEG.

TJpgDec still handles callable targets, nonzero scales and JPEGs the engine
refuses, such as one whose width times height isn't a multiple of 8. The
decoder's `hardware` attribute reports which path ran. Software decode is the
default for pixel-exact TJpgDec output. On other chips, `hardware=True` raises
`OSError`.

The chip's Pixel Processing Accelerator (PPA) turns the engine's output into
RGB565 with JPEG's full colour range. It takes 4:2:0 JPEGs on every P4, and
4:2:2 from chip revision 3.0. The CPU does that step for 4:4:4, for greyscale,
and for 4:2:2 on earlier chips, so those take longer.

The PPA can write straight into a tight DMA-capable buffer when the dimensions
fit its pixel format and the address and size are cache-line aligned.
You can align a 640×480 target for either P4 cache-line size with
`memoryview(buf)[off:off + w * h * 2]`, where `buf` is
`bytearray(w * h * 2 + 127)` and `off = -uctypes.addressof(buf) % 128`.
Any other tight buffer gets a DMA copy, and a window into a wider one is copied
a row at a time.

| 640×480, ESP32-P4 rev 3.1 | engine, aligned buffer | engine, any tight buffer | software |
|---|---|---|---|
| 4:2:0 | 8 ms | 13 ms | 75 ms |
| 4:2:2 | 9 ms | 14 ms | 79 ms |
| 4:4:4 | 51 ms | 51 ms | 85 ms |

Run [`tests/board_hw_colour.py`](tests/board_hw_colour.py) on a P4 to compare
colours with the software decoder and time 640×480 frames.

## Errors

TJpgDec's `JRESULT` codes map to exceptions whose message starts with the
TJpgDec name, so a caller can tell them apart without module constants:

| `JRESULT` | Exception | When |
|-----------|-----------|------|
| `JDR_INP` | `ValueError` | input ended before SOI, or the JPEG is truncated (an I/O error on a stream raises `OSError(errno)` instead) |
| `JDR_FMT1` | `ValueError` | unsupported or malformed JPEG: corrupt entropy data, a missing DQT/DHT — **this is what a DHT-less MJPEG frame produces** |
| `JDR_FMT2` | `ValueError` | right format but not supported (unused by R0.03) |
| `JDR_FMT3` | `ValueError` | not baseline: **progressive** (SOF2), lossless, arithmetic, CMYK, or 4:1:1 / 4:4:0 chroma subsampling |
| `JDR_MEM1` | `MemoryError` | the image's tables do not fit the 3500-byte work area |
| `JDR_MEM2` | `MemoryError` | a segment is larger than TJpgDec's 512-byte input buffer (`JD_SZBUF`) |
| `JDR_PAR` | `ValueError` | parameter error (scale is validated before TJpgDec sees it) |
| `JDR_INTR` | `RuntimeError` | output function interrupted the decode (the module's output functions never do) |

A DHT-less frame (some cameras omit the standard Huffman tables and expect
the decoder to supply them) fails `open()` with `JDR_FMT1`; whether the
module should inject the default tables is an open decision recorded in the
vision doc, not something done silently here.

## Differences from CircuitPython

One, deliberate: `decode()` takes a buffer or a callable instead of a
`displayio.Bitmap`, and consequently has **no** `x1`/`y1`/`x2`/`y2` crop
window and no `skip_source_index` / `skip_dest_index`. Those are
`bitmaptools.blit` palette semantics that only make sense against a
`displayio.Bitmap`; the `stride` keyword and the callable target are the
replacements. Everything else — constructor, `open()` (positional-only,
str/buffer/stream), the `(width, height)` return, `scale` 0..3, `x`/`y`,
one-shot decode — follows CP's `shared-bindings/jpegio`.

Also unlike CP, TJpgDec here emits native-order RGB565 (CP patches its copy
to byte-swap for `RGB565_SWAPPED`); see above. And errors are typed
(`ValueError` / `MemoryError` / `RuntimeError`) rather than CP's uniform
`RuntimeError`.

## Build

- [`jpegio.c`](src/jpegio.c) — the module (`MP_REGISTER_MODULE(MP_QSTR_jpegio, ...)`) and
  `JpegDecoder`.
- [`jpegio_enc.c`](src/jpegio_enc.c), [`jpegio.h`](src/jpegio.h) — `JpegEncoder` and the C API.
- [`third_party/jpegenc/`](third_party/jpegenc/) — the software encoder, generated from stb_image_write by
  [`tools/make_jpegenc.py`](tools/make_jpegenc.py) (rerun it to take a newer stb).
- [`jpegio_hw.c`](src/jpegio_hw.c), [`jpegio_hw.h`](src/jpegio_hw.h) — the ESP32-P4's JPEG engine
  (`esp_driver_jpeg`), compiled in when [`micropython.cmake`](micropython.cmake) sees an esp32p4
  target; two stubs everywhere else.
- [`third_party/tjpgd/`](third_party/tjpgd/) — vendored TJpgDec: `tjpgd.c`, `tjpgd.h`, `tjpgdcnf.h`. The
  firmware's only TJpgDec, always compiled.
- [`lvgl_decoder.c`](src/lvgl_decoder.c) / [`lvgl_decoder.h`](src/lvgl_decoder.h) — the LVGL image decoder on that
  TJpgDec; compiled only beside `lvgl` (below).
- [`micropython.mk`](micropython.mk) / [`micropython.cmake`](micropython.cmake) — the module's glue ([`manifest.py`](manifest.py)
  names it with `c_module`).

**Decoder only.** A board short of flash that never encodes can leave
`JpegEncoder` out: `set(JPEGIO_ENCODER OFF)` in its board or variant CMake
drops `jpegio_enc.c` and the software encoder, about 10 KB on an ESP32. The
ESP32 Audio Kit's variant does. CMake ports only; make ports always build the
encoder.

`tjpgdcnf.h` is CircuitPython's, verbatim: `JD_SZBUF 512`, `JD_FORMAT 1`
(RGB565), `JD_USE_SCALE 1`, `JD_TBLCLIP 1`, `JD_FASTDECODE 1`. `jpegio.c`
refuses to build with any other `JD_FORMAT`.

**With LVGL (jpegio
self-detects).** LVGL's own TJPGD is off by config on MicroPython
(`LV_USE_TJPGD 0` in omnipython-lvgl's `lv_conf.h`), so nothing clashes with
the vendored copy and LVGL has no JPEG decoder of its own; this module
supplies one. When LVGL is in the same build (`USER_C_MODULES`
names omnipython-lvgl's `ports/micropython`, which a [`build.py`](../../build.py) build with both modules does), both glue files
compile [`lvgl_decoder.c`](src/lvgl_decoder.c) with `-DJPEGIO_LVGL_DECODER=1`; its `lvgl/lvgl.h`
resolves through the repository root that port puts on the include
path. `JPEGIO_LVGL=0` / `1` (make) or `-DJPEGIO_LVGL=OFF` / `ON` (CMake)
forces the decision. Without LVGL nothing links against LVGL
(this module's CI builds it both ways), but the module still exports
`register_lvgl_decoder()` and `lvgl_decoders()`; see *Why these two names
are unconditional* below.

## A native .mpy for stock MicroPython

[`natmod/`](natmod) builds `jpegio.mpy` against the matching MicroPython
release. The release workflow uses v1.29.0. It carries `JpegDecoder` and
`JpegEncoder`, both in software.

```sh
make -C modules/jpegio/natmod MPY_DIR=/path/to/micropython ARCH=x64
```

Install pyelftools and the compiler for your target, and put that compiler
on your `PATH`.

| `ARCH` | Target | Compiler | Size |
|---|---|---|---|
| `x64` | MicroPython unix on x86-64 | `gcc` | 23,972 bytes |
| `xtensawin` | ESP32, ESP32-S3 | `xtensa-esp-elf-gcc` | 20,298 bytes |
| `rv32imc` | ESP32-C3, ESP32-C6, ESP32-P4 | `riscv64-unknown-elf-gcc` with picolibc | 26,106 bytes |
| `armv6m` | RP2040 | `arm-none-eabi-gcc` | 25,258 bytes |
| `armv7emsp` | RP2350 in Arm mode, STM32 with a single-precision FPU | `arm-none-eabi-gcc` | 19,330 bytes |

The released `xtensawin` file uses hardware floating-point instructions in
the encoder and zero-overhead loop instructions in both codecs. The
ESP32-S2 lacks both instruction sets.

Copy the file to `/lib/jpegio.mpy`. A `jpegio` package folder or `jpegio.py`
in the same directory takes precedence over the native file.

The native file has no hardware decoder and no LVGL decoder, the same as a
firmware build without them: `JpegDecoder(hardware=True)` raises `OSError`,
`register_lvgl_decoder()` raises `RuntimeError` and `lvgl_decoders()` is
empty. It leaves out `jpegio._api`, the table other firmware modules use to
call the encoder from C.

When you publish a `jpegio-vX.Y.Z` release, untick **Set as latest**.

## Credits

The decoder is ChaN's TJpgDec and the software encoder is the JPEG writer
from Sean Barrett's stb_image_write. Both are under
[`third_party/`](third_party/), each with its license and an `ORIGIN.txt`
that names the upstream commit and every change made. [`jpegio.c`](src/jpegio.c) is a port
of CircuitPython's jpegio by Jeff Epler for Adafruit Industries (MIT).
[`NOTICE`](NOTICE) lists them all.

## LVGL image decoder

The decoder itself ([`lvgl_decoder.c`](src/lvgl_decoder.c)) is compiled only beside
`lvgl` (see Build); the two Python names below exist on every
build. It is an ordinary LVGL image decoder named `"jpegio"`
(`lv_image_decoder_t.name`), created with `lv_image_decoder_create`, so
`lv.image(...).set_src(...)` and every other LVGL image path decode
baseline JPEGs through this module's TJpgDec:

```python
import lvgl as lv
import jpegio
lv.init()
jpegio.register_lvgl_decoder()     # needed only if `import jpegio` ran before lv.init()

with open("/sd/photo.jpg", "rb") as f:
    jpeg = f.read()
dsc = lv.image_dsc_t({"header": {"w": 320, "h": 240, "cf": lv.COLOR_FORMAT.RAW},
                      "data_size": len(jpeg), "data": jpeg})
lv.image(lv.screen_active()).set_src(dsc)
```

**Registration.** Two ways, both idempotent — registering twice never adds
a second decoder:

- On `import jpegio`, if LVGL is already initialised (`lv.init()` ran), the
  module registers itself. MicroPython runs a built-in module's `__init__`
  on every `import` statement (`MICROPY_MODULE_BUILTIN_INIT`, on by default
  at the "extra features" ROM level: unix, esp32, rp2, stm32, mimxrt,
  SAMD51; not on SAMD21's "basic" level). Upstream's windows variants sit at
  the core level and leave it off; the OmniPython windows variant in
  omnipython-builds turns it on, so `micropython.exe` registers on import
  like unix. On any other windows build, call `register_lvgl_decoder()`.
- `jpegio.register_lvgl_decoder() -> bool` registers explicitly: `True`
  when this call added the decoder, `False` when it was already there,
  `RuntimeError` when LVGL is not initialised. Use it when `import jpegio`
  came before `lv.init()`, and after every `lv.deinit()` / `lv.init()` cycle
  (LVGL clears its decoder list on deinit). On a build with no decoder in it
  the call always raises `RuntimeError`, and the message names both the cause
  and the way out: *lvgl was not in the build (name both modules, or rebuild
  with `JPEGIO_LVGL=1`)*.

`jpegio.lvgl_decoders() -> tuple` lists LVGL's registered image decoders by
name in the order LVGL consults them — `("jpegio", "LODEPNG", "BIN")` once
registered (a new decoder goes to the head of LVGL's list), `()` before
`lv.init()`. A diagnostic: the binding cannot walk that list from Python
(MicroPython's builtin-method self check refuses
`lv.image_decoder_t.get_next(None)`), and it is how the test proves that
registering twice adds nothing. On a build with no decoder in it, `()`
always.

**Why these two names are unconditional.** The general rule and the check that
enforces it are in [displayif's docs/qstrs-and-usermod-defines.md](../displayif/docs/qstrs-and-usermod-defines.md);
this is where it was first found. They are module attributes on
every build, and only `lvgl_decoder.c` is conditional. Partly so the API
never silently disappears when the sibling scan misses — a decoder-less
build says so, in an exception, instead of raising `AttributeError` — and
partly because the CMake ports cannot compile them any other way.
MicroPython's `py/mkrules.cmake` builds the QSTR-extraction preprocessor
flags from the *port target's* own `COMPILE_DEFINITIONS`
(`get_target_property(MICROPY_CPP_DEF ${MICROPY_TARGET} COMPILE_DEFINITIONS)`),
so a usermod's `INTERFACE` define — which is how `micropython.cmake`
passes `JPEGIO_LVGL_DECODER=1` — never reaches `makeqstrdefs.py`. An
`MP_QSTR_*` referenced only inside
`#if JPEGIO_LVGL_DECODER` is therefore never collected on a CMake port, and
the build fails with `error: 'MP_QSTR_register_lvgl_decoder' undeclared`.
In MicroPython v1.28.0 that means esp32 and rp2, the only two ports with a
`CMakeLists.txt`; samd, mimxrt and stm32 carry CMake glue here for the day
they gain one, and build through their Makefile today. (The Makefile ports
put the define in `CFLAGS_USERMOD`, which `py/py.mk` folds into `CFLAGS`,
and their QSTR pass reads `CFLAGS`, which is why unix builds never showed
it.) `MP_QSTR___init__` survives inside the `#if` only because it is one of
MicroPython's static-pool qstrs (`py/makeqstrdata.py`), not because
anything here collects it, so any *new* `MP_QSTR_*` put under that `#if`
brings the break straight back. Do not re-conditionalise either function.

**Sources.** A variable source (`lv.image_dsc_t`) whose `data` starts with
the SOI marker `FF D8`, or a file (through a registered `lv.fs_drv_t`, e.g.
omnipython-lvgl's `fs_driver.py`) whose first two bytes are `FF D8` — the
extension is not consulted. Nothing more is sniffed: LVGL's own `is_jpg()`
wants a 10-byte JFIF signature and so rejects every UVC MJPEG frame; here
`jd_prepare` judges, for both source kinds, in the decoder's *info* step.
So the image size LVGL sees is the stream's own — the `w`/`h` in your
`lv.image_dsc_t` header are not echoed (LVGL's TJPGD echoed them) — and a
pixel buffer that merely starts `FF D8` fails `jd_prepare` and falls
through to LVGL's built-in decoder. `cf` in the header should be
`lv.COLOR_FORMAT.RAW` (or `RAW_ALPHA`), the convention for "not pixels";
`data_size` must be the JPEG's length.

**Output.** `LV_COLOR_FORMAT_RGB565`, native byte order, stride `w * 2`,
the same pixels `JpegDecoder.decode()` produces (the LVGL test asserts
jpegio's own golden digests through `lv.image`). LVGL's software renderer
blends RGB565 into an RGB565 display by row copy, its fast path.

**Memory.** The decoder decodes the whole image in its *open* step into a
draw buffer of `w * h * 2` bytes (from LVGL's image-cache allocator, i.e.
the MicroPython heap), which LVGL frees at *close* — every refresh, unless
LVGL's image cache is on (`LV_CACHE_DEF_SIZE`, 0 in omnipython-lvgl). That is
what LVGL's own full-decode decoders (`lv_lodepng.c`) do. It is not the
block-wise, no-frame-buffer path `JpegDecoder.decode(callable)` offers:
LVGL's `lv_tjpgd.c` decodes MCU by MCU only through exports it added to its
private TJpgDec (`jd_mcu_load`, `jd_mcu_output`, `jd_restart`), which ChaN's
R0.03 does not have, and `jd_decomp` is all-or-nothing. A camera preview
that must not hold a frame buffer uses `jpegio.JpegDecoder` and
`display_drv.blit_rect` directly. Scaling (`scale` 1..3) is a
`JpegDecoder` feature, not exposed to LVGL (its zoom is its own).

**Errors.** A source the decoder does not recognise in its *info* step (no
`FF D8`, or `jd_prepare` refuses the headers: progressive, DHT-less, not a
JPEG at all) is not claimed (`LV_RESULT_INVALID`), so LVGL tries its other
decoders and, when none claims it, draws nothing. A source whose *info*
succeeded but whose *open* fails (a truncated scan, a decode error inside
the frame, no memory for the `w * h * 2` buffer) also draws nothing, but
LVGL does **not** try another decoder after a failed open — its
`lv_image_decoder.c` assumes a decoder that could read the info can open
the image — so the failure is final for that draw and logged at
`LV_LOG_WARN`. No Python exception is raised from inside LVGL's draw path.
