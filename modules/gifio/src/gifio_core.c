// gifio's engine. See gifio_core.h.
//
// The writer is a port of CircuitPython's shared-module/gifio/GifWriter.c,
// which came from OpenMV:
//   Copyright (c) 2021 Jeff Epler for Adafruit Industries
//   Copyright (c) 2013-2021 Ibrahim Abdelkader <iabdalkader@openmv.io>
//   Copyright (c) 2013-2021 Kwabena W. Agyeman <kwagyeman@openmv.io>
// The reader's draw callback began as the one in CircuitPython's
// shared-module/gifio/OnDiskGif.c, Copyright (c) 2023 Mark Komus.
//
// SPDX-License-Identifier: MIT

#include <string.h>

#include "gifio_core.h"

// --- reading -------------------------------------------------------------------

static bool gifio_read(gifio_reader_t *r, uint8_t *buf, int32_t n) {
    return (*r->gif.pfnRead)(&r->gif.GIFFile, buf, n) == n;
}

// Read past data sub-blocks, the first of them `len` bytes long.
static bool gifio_skip_blocks(gifio_reader_t *r, uint8_t len) {
    uint8_t *b = r->gif.ucFileBuf;
    while (len != 0) {
        if (!gifio_read(r, b, len + 1)) {
            return false;
        }
        len = b[len];
    }
    return true;
}

// A graphic control extension's delay as the decoder reports it: hundredths
// of a second, with 0 played as a tenth of a second.
static int32_t gifio_delay_ms(int centiseconds) {
    int32_t ms = centiseconds * 10;
    return ms <= 1 ? 100 : ms;
}

static const char *const gifio_truncated = "the file ends early";

void gifio_reader_init(gifio_reader_t *r, GIF_READ_CALLBACK *read, GIF_SEEK_CALLBACK *seek,
    void *handle, int32_t size) {
    memset(r, 0, sizeof(*r));
    GIF_begin(&r->gif, GIF_PALETTE_RGB565_LE);
    r->gif.pfnRead = read;
    r->gif.pfnSeek = seek;
    r->gif.GIFFile.fHandle = handle;
    r->gif.GIFFile.iSize = size;
}

const char *gifio_reader_scan(gifio_reader_t *r) {
    uint8_t *b = r->gif.ucFileBuf;
    gifio_info_t *info = &r->info;
    memset(info, 0, sizeof(*info));
    (*r->gif.pfnSeek)(&r->gif.GIFFile, 0);
    if (!gifio_read(r, b, 13) || (memcmp(b, "GIF89", 5) != 0 && memcmp(b, "GIF87", 5) != 0)) {
        return "not a GIF file";
    }
    info->width = b[6] | (b[7] << 8);
    info->height = b[8] | (b[9] << 8);
    if (info->width == 0 || info->height == 0) {
        return "the canvas has no size";
    }
    if (gifio_canvas_too_large(info->width, info->height)) {
        return "the canvas is too large";
    }
    if ((b[10] & 0x80) && !gifio_read(r, b, 3 << ((b[10] & 7) + 1))) {
        return gifio_truncated;
    }
    bool have_delay = false;
    int delay = 0;
    int disposal = 0;
    for (;;) {
        if ((*r->gif.pfnRead)(&r->gif.GIFFile, b, 1) != 1) {
            if (have_delay) {
                return gifio_truncated;     // a graphic control extension with no frame after it
            }
            break;      // a file that stops after a whole frame
        }
        if (b[0] == ';') {
            break;
        }
        if (b[0] == '!') {
            if (!gifio_read(r, b, 2)) {
                return gifio_truncated;
            }
            uint8_t kind = b[0], len = b[1];
            if (kind == 0xf9) {
                if (len != 4) {
                    return "bad graphic control extension";
                }
                if (!gifio_read(r, b, 5)) {
                    return gifio_truncated;
                }
                have_delay = true;
                delay = b[1] | (b[2] << 8);
                disposal = (b[0] & 0x1c) >> 2;
            } else if (kind == 0xff || kind == 0xfe || kind == 0x01) {
                if (!gifio_skip_blocks(r, len)) {
                    return gifio_truncated;
                }
            } else {
                return "unknown extension block";
            }
        } else if (b[0] == ',') {
            if (!gifio_read(r, b, 9)) {
                return gifio_truncated;
            }
            int32_t x = b[0] | (b[1] << 8), y = b[2] | (b[3] << 8);
            int32_t w = b[4] | (b[5] << 8), h = b[6] | (b[7] << 8);
            if (w == 0 || h == 0 || x + w > info->width || y + h > info->height) {
                return "a frame reaches outside the canvas";
            }
            if ((b[8] & 0x80) && !gifio_read(r, b, 3 << ((b[8] & 7) + 1))) {
                return gifio_truncated;
            }
            if (!gifio_read(r, b, 2)) {
                return gifio_truncated;
            }
            if (b[0] < 1 || b[0] > 8) {
                return "bad LZW code size";
            }
            if (!gifio_skip_blocks(r, b[1])) {
                return gifio_truncated;
            }
            int32_t ms = have_delay ? gifio_delay_ms(delay) : 0;
            if (info->frame_count == 0 || ms < info->min_delay_ms) {
                info->min_delay_ms = ms;
            }
            if (ms > info->max_delay_ms) {
                info->max_delay_ms = ms;
            }
            info->duration_ms = ms > INT32_MAX - info->duration_ms ? INT32_MAX : info->duration_ms + ms;
            info->frame_count++;
            if (disposal >= 3) {
                info->restores_previous = true;
            }
            have_delay = false;
            disposal = 0;
        } else {
            return "unknown block";
        }
    }
    if (info->frame_count == 0) {
        return "no frames";
    }
    // The decoder reads the header again on every pass, and plays only a
    // file that still has this canvas: the caller sizes the line buffer and
    // the bitmap from it.
    r->gif.iCanvasWidth = info->width;
    r->gif.iCanvasHeight = info->height;
    return NULL;
}

static void gifio_rows(uint16_t *dst, const uint16_t *src, int32_t stride,
    int32_t x, int32_t y, int32_t w, int32_t h) {
    for (int32_t row = y; row < y + h; row++) {
        memcpy(dst + row * stride + x, src + row * stride + x, (size_t)w * 2);
    }
}

// One decoded line of the frame, as palette indices.
static void gifio_draw(GIFDRAW *d) {
    gifio_reader_t *r = (gifio_reader_t *)d->pUser;
    int32_t stride = r->info.width;
    if (!r->started) {
        r->started = true;
        if (d->ucDisposalMethod >= 3 && r->saved != NULL) {
            // What this frame is about to cover comes back when it goes.
            gifio_rows(r->saved, r->canvas, stride, d->iX, d->iY, d->iWidth, d->iHeight);
        }
    }
    if (d->y < 0 || d->y >= d->iHeight) {
        return;
    }
    uint16_t *dst = r->canvas + (d->iY + d->y) * stride + d->iX;
    const uint8_t *src = d->pPixels;
    const uint16_t *palette = d->pPalette;
    if (d->ucHasTransparency) {
        uint8_t transparent = d->ucTransparent;
        for (int x = 0; x < d->iWidth; x++) {
            uint8_t c = src[x];
            if (c != transparent) {
                dst[x] = palette[c];
            }
        }
    } else {
        for (int x = 0; x < d->iWidth; x++) {
            dst[x] = palette[src[x]];
        }
    }
}

void gifio_reader_attach(gifio_reader_t *r, uint16_t *canvas, uint16_t *saved, uint8_t *line) {
    r->canvas = canvas;
    r->saved = saved;
    r->gif.ucLineBuf = line;
    r->gif.pfnDraw = gifio_draw;
    r->index = 0;
    r->dirty = true;
}

// Remove the last frame the way it asked.
static void gifio_dispose(gifio_reader_t *r) {
    int32_t stride = r->info.width;
    if (r->last_disposal == 2) {
        for (int32_t row = r->last_y; row < r->last_y + r->last_h; row++) {
            uint16_t *dst = r->canvas + row * stride + r->last_x;
            for (int32_t x = 0; x < r->last_w; x++) {
                dst[x] = r->last_fill;
            }
        }
    } else if (r->last_disposal >= 3 && r->saved != NULL) {
        gifio_rows(r->canvas, r->saved, stride, r->last_x, r->last_y, r->last_w, r->last_h);
    }
}

static const char *gifio_error_text(int error) {
    switch (error) {
        case GIF_EARLY_EOF:
            return gifio_truncated;
        case GIF_TOO_WIDE:
            return "a frame is wider than the canvas";
        case GIF_EMPTY_FRAME:
            return "a frame is missing";
        case GIF_BAD_FILE:
            return "not a GIF file";
        case GIF_INVALID_PARAMETER:
            return "the file changed after it was opened";
        default:
            return "corrupt GIF data";
    }
}

const char *gifio_reader_next(gifio_reader_t *r, int32_t *delay_ms) {
    GIFIMAGE *g = &r->gif;
    if (r->dirty || r->index >= r->info.frame_count) {
        // The first frame of a pass draws on an empty canvas.
        (*g->pfnSeek)(&g->GIFFile, 0);
        r->index = 0;
        r->last_disposal = 0;
        memset(r->canvas, 0, (size_t)r->info.width * r->info.height * 2);
    } else {
        gifio_dispose(r);
    }
    r->dirty = true;
    r->started = false;
    g->iError = GIF_SUCCESS;
    int delay = 0;
    GIF_playFrame(g, &delay, r);
    if (g->iError != GIF_SUCCESS) {
        return gifio_error_text(g->iError);
    }
    if (g->iYCount > 0) {
        return "a frame's data ends early";
    }
    bool transparent = (g->ucGIFBits & 1) != 0;
    const uint16_t *palette = g->bUseLocalPalette ? g->pLocalPalette : g->pPalette;
    r->last_x = g->iX;
    r->last_y = g->iY;
    r->last_w = g->iWidth;
    r->last_h = g->iHeight;
    r->last_disposal = (g->ucGIFBits & 0x1c) >> 2;
    // Disposal to background shows what is behind a frame that had a
    // transparent colour, and the background colour behind one that had none.
    r->last_fill = transparent ? 0 : palette[g->ucBackground];
    r->index++;
    r->dirty = false;
    *delay_ms = delay;
    return NULL;
}

// --- writing -------------------------------------------------------------------

static const uint8_t gifio_rb_bayer[4][4] = {
    { 0, 33,  8, 42},
    {50, 16, 58, 25},
    {12, 46,  4, 37},
    {63, 29, 54, 21}
};

static const uint8_t gifio_g_bayer[4][4] = {
    { 0, 16,  4, 20},
    {24,  8, 28, 12},
    { 6, 22,  2, 18},
    {31, 14, 26, 10}
};

static uint8_t *gifio_put16(uint8_t *out, unsigned value) {
    *out++ = value & 0xff;
    *out++ = (value >> 8) & 0xff;
    return out;
}

bool gifio_colorspace_ok(int colorspace) {
    switch (colorspace) {
        case GIFIO_CS_RGB565:
        case GIFIO_CS_RGB565_SWAPPED:
        case GIFIO_CS_BGR565:
        case GIFIO_CS_BGR565_SWAPPED:
        case GIFIO_CS_GS8:
            return true;
        default:
            return false;
    }
}

size_t gifio_pixel_size(int colorspace) {
    return colorspace == GIFIO_CS_GS8 ? 1 : 2;
}

size_t gifio_write_header(uint8_t *out, int width, int height, int colorspace, bool loop) {
    uint8_t *p = out;
    memcpy(p, "GIF89a", 6);
    p += 6;
    p = gifio_put16(p, width);
    p = gifio_put16(p, height);
    *p++ = 0xF6;    // a global palette of 128 colours
    *p++ = 0x00;
    *p++ = 0x00;
    bool bgr = (colorspace == GIFIO_CS_BGR565 || colorspace == GIFIO_CS_BGR565_SWAPPED);
    for (int i = 0; i < 128; i++) {
        if (colorspace == GIFIO_CS_GS8) {
            // Seven bits of grey, spread over 0..255.
            uint8_t gray = (i * 510 + 127) / 254;
            *p++ = gray;
            *p++ = gray;
            *p++ = gray;
        } else {
            // The index is two bits, three bits, two bits, from the top of
            // the pixel's three fields.
            uint8_t high = ((i & 0x60) >> 5) * 85;
            uint8_t green = (((i & 0x1C) >> 2) * 510 + 7) / 14;
            uint8_t low = (i & 0x3) * 85;
            *p++ = bgr ? low : high;
            *p++ = green;
            *p++ = bgr ? high : low;
        }
    }
    if (loop) {
        static const uint8_t netscape[19] = {
            '!', 0xFF, 0x0B, 'N', 'E', 'T', 'S', 'C', 'A', 'P', 'E', '2', '.', '0',
            0x03, 0x01, 0x00, 0x00, 0x00
        };
        memcpy(p, netscape, sizeof(netscape));
        p += sizeof(netscape);
    }
    return p - out;
}

size_t gifio_write_frame_header(uint8_t *out, int width, int height, int delay_cs) {
    uint8_t *p = out;
    if (delay_cs != 0) {
        *p++ = '!';
        *p++ = 0xF9;
        *p++ = 0x04;
        *p++ = 0x04;
        p = gifio_put16(p, delay_cs);
        p = gifio_put16(p, 0);
    }
    *p++ = 0x2C;
    p = gifio_put16(p, 0);
    p = gifio_put16(p, 0);
    p = gifio_put16(p, width);
    p = gifio_put16(p, height);
    *p++ = 0x00;
    *p++ = 0x07;    // seven-bit codes
    return p - out;
}

static unsigned gifio_get16(const uint8_t *p, bool swap) {
    uint16_t v;
    memcpy(&v, p, 2);
    return swap ? (unsigned)(((v & 0xff) << 8) | (v >> 8)) : v;
}

static int gifio_floor0(int v) {
    return v < 0 ? 0 : v;
}

size_t gifio_write_blocks(uint8_t *out, size_t cap, const uint8_t *pixels, size_t *index,
    int width, int height, int colorspace, bool dither) {
    size_t total = (size_t)width * height;
    size_t i = *index;
    uint8_t *p = out;
    bool swap = (colorspace == GIFIO_CS_RGB565_SWAPPED || colorspace == GIFIO_CS_BGR565_SWAPPED);
    while (i < total && (size_t)(p - out) + GIFIO_BLOCK_PIXELS + 2 <= cap) {
        size_t n = total - i;
        if (n > GIFIO_BLOCK_PIXELS) {
            n = GIFIO_BLOCK_PIXELS;
        }
        // Every sub-block opens with a clear code, so the code width never
        // grows past eight bits and each pixel is one byte.
        *p++ = 1 + n;
        *p++ = 0x80;
        for (size_t end = i + n; i < end; i++) {
            if (colorspace == GIFIO_CS_GS8) {
                *p++ = pixels[i] >> 1;
                continue;
            }
            unsigned pixel = gifio_get16(pixels + 2 * i, swap);
            if (!dither) {
                unsigned high = (pixel >> (11 + (5 - 2))) & 0x3;
                unsigned green = (pixel >> (5 + (6 - 3))) & 0x7;
                unsigned low = (pixel >> (0 + (5 - 2))) & 0x3;
                *p++ = (high << 5) | (green << 2) | low;
            } else {
                int x = i % width, y = i / width;
                int high = (pixel >> 8) & 0xf8;
                int green = (pixel >> 3) & 0xfc;
                int low = (pixel << 3) & 0xf8;
                high = gifio_floor0(high - gifio_rb_bayer[x % 4][y % 4]);
                green = gifio_floor0(green - gifio_g_bayer[x % 4][(y + 2) % 4]);
                low = gifio_floor0(low - gifio_rb_bayer[(x + 2) % 4][y % 4]);
                *p++ = ((high >> 1) & 0x60) | ((green >> 3) & 0x1c) | (low >> 6);
            }
        }
    }
    *index = i;
    return p - out;
}

size_t gifio_write_frame_end(uint8_t *out) {
    out[0] = 0x01;  // a sub-block of one byte:
    out[1] = 0x81;  // the end code
    out[2] = 0x00;  // no more sub-blocks
    return GIFIO_FRAME_END;
}
