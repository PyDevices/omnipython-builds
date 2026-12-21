// gifio's engine, in portable C with no MicroPython in it: the reader's scan
// of a file and its compositing of each frame into an RGB565 canvas, on the
// AnimatedGIF decoder in third_party/animatedgif, and the writer's encoding.
// The binding (mod_gifio.c) allocates, and reads and writes the file.
//
// SPDX-License-Identifier: MIT

#ifndef GIFIO_CORE_H
#define GIFIO_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "AnimatedGIF_circuitpy.h"

// What a GifWriter's pixels are. RGB565 and GS8 are framebuf's numbers; the
// rest take theirs from the shared list in docs/reference/pixel-formats.md.
enum {
    GIFIO_CS_RGB565 = 1,            // native-order 16-bit
    GIFIO_CS_GS8 = 6,               // one byte of grey (CircuitPython's L8)
    GIFIO_CS_RGB565_SWAPPED = 23,   // RGB565 with its two bytes exchanged
    GIFIO_CS_BGR565 = 24,           // native-order 16-bit, blue in the top five bits
    GIFIO_CS_BGR565_SWAPPED = 25,   // BGR565 with its two bytes exchanged
};

// The most pixels a canvas may have, for OnDiskGif and GifWriter alike. Two
// bytes each then come to under 2 GiB, so a count of bytes fits a 32-bit
// size_t and every row * width + x in the engine fits an int32_t.
#define GIFIO_MAX_PIXELS 0x3fffffffu

// True when a width x height canvas, each 1..65535, is over that limit. The
// product of two such numbers always fits 32 bits.
static inline bool gifio_canvas_too_large(int32_t width, int32_t height) {
    return (uint32_t)width * (uint32_t)height > GIFIO_MAX_PIXELS;
}

// --- reading -------------------------------------------------------------------

typedef struct {
    int32_t width, height;      // the canvas
    int32_t frame_count;
    int32_t duration_ms;        // every frame's delay, added up; stops at INT32_MAX
    int32_t min_delay_ms, max_delay_ms;
    bool restores_previous;     // some frame's disposal is "restore to previous"
} gifio_info_t;

typedef struct {
    GIFIMAGE gif;               // the decoder's state and tables, about 23.6 KB
    gifio_info_t info;
    uint16_t *canvas;           // width * height pixels, the caller's
    uint16_t *saved;            // the same size when info.restores_previous, else NULL
    int32_t index;              // the frame the next call decodes
    bool dirty;                 // a decode failed part-way: start over next time
    bool started;               // the current frame has drawn a line
    // The last frame drawn and how it asked to be removed.
    int32_t last_x, last_y, last_w, last_h;
    uint8_t last_disposal;
    uint16_t last_fill;
} gifio_reader_t;

// Clear `r` and point the decoder at a file `size` bytes long, read through
// `read` and `seek` with `handle` in GIFFILE.fHandle. A callback keeps
// GIFFILE.iPos current, and returns fewer bytes only at the end of the file.
void gifio_reader_init(gifio_reader_t *r, GIF_READ_CALLBACK *read, GIF_SEEK_CALLBACK *seek,
    void *handle, int32_t size);

// Walk the whole file once and fill r->info. NULL when it is a GIF this
// decoder can play, else why not.
const char *gifio_reader_scan(gifio_reader_t *r);

// Give the reader its pixels: `canvas` and `line` (info.width bytes) always,
// `saved` when info.restores_previous. The canvas is cleared.
void gifio_reader_attach(gifio_reader_t *r, uint16_t *canvas, uint16_t *saved, uint8_t *line);

// Composite the next frame into the canvas, starting over after the last.
// NULL when done, with *delay_ms set; else why not.
const char *gifio_reader_next(gifio_reader_t *r, int32_t *delay_ms);

// --- writing -------------------------------------------------------------------

#define GIFIO_BLOCK_PIXELS 126  // one data sub-block: a clear code and 126 pixels
#define GIFIO_HEADER_MAX (13 + 128 * 3 + 19)
#define GIFIO_FRAME_HEADER_MAX (8 + 10 + 1)
#define GIFIO_FRAME_END 3

bool gifio_colorspace_ok(int colorspace);

// Bytes of one pixel in the caller's buffer.
size_t gifio_pixel_size(int colorspace);

// The file header, its 128-colour palette and the loop extension, into `out`
// (GIFIO_HEADER_MAX bytes). Returns the length.
size_t gifio_write_header(uint8_t *out, int width, int height, int colorspace, bool loop);

// What comes before a frame's pixels, into `out` (GIFIO_FRAME_HEADER_MAX
// bytes). `delay_cs` is in hundredths of a second. Returns the length.
size_t gifio_write_frame_header(uint8_t *out, int width, int height, int delay_cs);

// Pixels `*index` onward of a width x height frame, as whole sub-blocks, into
// `out` until `cap` (at least 128) is full or the frame ends. Advances *index
// and returns the length.
size_t gifio_write_blocks(uint8_t *out, size_t cap, const uint8_t *pixels, size_t *index,
    int width, int height, int colorspace, bool dither);

// What follows a frame's pixels, into `out` (GIFIO_FRAME_END bytes).
size_t gifio_write_frame_end(uint8_t *out);

#endif // GIFIO_CORE_H
