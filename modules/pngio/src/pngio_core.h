// pngio's engine: PNG encode (filters and deflate) and the decode side's
// parsing, unfiltering and conversion, in portable C with no MicroPython in
// it. The binding (mod_pngio.c) allocates, and inflates through
// MicroPython's uzlib.
//
// The encoder writes one zlib stream in a single fixed-Huffman deflate block.
// Matches come from a hash of the next three bytes, with a chain of earlier
// positions searched as deep as the level asks (level 1: the newest only). Each
// row takes the filter (None, Sub, Up or Paeth) whose output has the smallest
// sum of absolute values, the usual heuristic.
//
// SPDX-License-Identifier: MIT

#ifndef PNGIO_CORE_H
#define PNGIO_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// Pixel formats in, and what they become in the PNG. The numbers are
// framebuf's, so framebuf.RGB565 means the same here; RGB888, which framebuf
// lacks, takes its number from the shared list in docs/reference/pixel-formats.md.
enum {
    PNGIO_RGB565 = 1,     // native-order 16-bit; widened by bit replication (31 -> 255)
    PNGIO_MONO_HLSB = 3,  // one bit a pixel, most significant first; a 1-bit grey PNG
    PNGIO_GS8 = 6,        // one byte of grey
    PNGIO_RGB888 = 16,    // R, G, B bytes
};

// Channels in the PNG.
int pngio_channels(int fmt);

// Bytes of one input row `stride` pixels long, and of one PNG scanline
// without its filter byte.
size_t pngio_src_row(uint32_t stride, int fmt);
size_t pngio_png_row(uint32_t w, int fmt);

// The input bytes a w x h image with rows `stride` pixels apart reaches.
size_t pngio_src_need(uint32_t w, uint32_t h, uint32_t stride, int fmt);

// The most bytes a w x h image can encode to, and the scratch encode needs.
size_t pngio_encode_bound(uint32_t w, uint32_t h, int fmt);
size_t pngio_encode_work(uint32_t w, uint32_t h, int fmt, int level);

// Encode. `stride` is in pixels (0: w). `swap`: RGB565 is big-endian.
// `level` 1..9. NULL when done, with *out_len set; else why not.
const char *pngio_encode(const uint8_t *src, uint32_t w, uint32_t h, uint32_t stride, int fmt,
    bool swap, int level, void *work, uint8_t *out, size_t cap, size_t *out_len);

// --- decoding ----------------------------------------------------------------

typedef struct {
    uint32_t width, height;
    uint8_t depth, ctype, interlace;
    uint16_t npalette, ntrans;
    uint8_t palette[256 * 3];
    uint8_t trans[256];     // palette alpha (ctype 3), or 2/6-byte colour key (ctype 0/2)
    bool has_alpha;         // ctype 4/6, or a valid tRNS chunk before IDAT
    int bpp;                // bytes per complete pixel, at least 1 (for the filters)
    size_t rowbytes;        // bytes of one scanline, without its filter byte
} pngio_info_t;

// Read the signature, IHDR, PLTE and tRNS. NULL when the image can be decoded
// (8-bit gray, RGB, palette, gray+alpha, RGBA; 1/2/4-bit gray and palette;
// not interlaced), else why not.
const char *pngio_parse(const uint8_t *png, size_t len, pngio_info_t *info);

// The same for the LVGL decoder, which also takes Adam7 interlace, and
// refuses a bad tRNS or chunk CRC. It reads up to the first IDAT, so `png`
// can be the start of a file: it returns pngio_truncated itself when it needs
// more.
extern const char pngio_truncated[];
const char *pngio_parse_lvgl(const uint8_t *png, size_t len, pngio_info_t *info);

// Whether a chunk's CRC matches, given its body and length.
bool pngio_chunk_crc_ok(const uint8_t *body, size_t len);

// Walk the IDAT chunks: *pos starts at 0; true with the next chunk's payload,
// false after the last.
bool pngio_next_idat(const uint8_t *png, size_t len, size_t *pos, const uint8_t **data, size_t *dlen);

// Undo one row's filter in place (prev is the previous unfiltered row, or
// zeros for the first). NULL, or why the filter type is bad.
const char *pngio_unfilter(uint8_t ftype, uint8_t *row, const uint8_t *prev, size_t rowbytes, int bpp);

// One unfiltered row to native-order RGB565 (the colour only).
void pngio_row_to_565(const pngio_info_t *info, const uint8_t *row, uint16_t *dst, uint32_t w);

// One unfiltered row to its opacity, a byte a pixel (255: opaque).
void pngio_row_to_alpha(const pngio_info_t *info, const uint8_t *row, uint8_t *dst, uint32_t w);

// One unfiltered row to LVGL's B, G, R (3 bytes/px) or B, G, R, A (4 bytes/px).
void pngio_row_to_bgr888(const pngio_info_t *info, const uint8_t *row, uint8_t *dst, uint32_t w);
void pngio_row_to_bgra8888(const pngio_info_t *info, const uint8_t *row, uint8_t *dst, uint32_t w);

#endif
