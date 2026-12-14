// SPDX-License-Identifier: MIT
// pngio's LVGL image decoder: PNG decoding through pngio_core and MicroPython's
// uzlib, registered with LVGL's public lv_image_decoder_create API. When built
// beside omnipython-lvgl, pngio turns LVGL's built-in LodePNG off
// (LV_USE_LODEPNG 0 across the build) and omnipython-lvgl's lv.init() imports
// pngio after lv_init(), so one PNG decoder serves both APIs and lv.init()
// alone is enough to draw PNGs.
//
// Whole-image decode at open(), cached when LVGL's image cache is enabled,
// matching lv_lodepng.c and jpegio's lvgl_decoder.c. Transparent PNGs
// (gray+alpha, RGBA, or any colour type carrying a tRNS chunk) decode to
// LV_COLOR_FORMAT_ARGB8888; opaque PNGs decode to LV_COLOR_FORMAT_RGB888,
// saving a quarter of the draw buffer without losing any channel bit.
//
// Every allocation inside LVGL's decoder callbacks uses lv_malloc / lv_free
// (which never raise a MicroPython exception through LVGL's C frames), and
// uzlib's inflate calls return error codes without touching the MicroPython
// runtime.

#include "lvgl/lvgl.h"
#include "lvgl/src/lvgl_private.h"

#include <string.h>

#include "py/mpconfig.h"
#if MICROPY_PY_DEFLATE
#include "lib/uzlib/uzlib.h"
#endif

#include "pngio_core.h"
#include "lvgl_decoder.h"

#if defined(LV_BIG_ENDIAN_SYSTEM) && LV_BIG_ENDIAN_SYSTEM
#error "pngio's LVGL decoder emits little-endian BGR888 / BGRA8888; LV_BIG_ENDIAN_SYSTEM is not supported"
#endif

#define PNGIO_UZLIB_WINDOW_SIZE 32768u
#define PNGIO_FILE_READ_CHUNK   4096u
#define PNGIO_INFO_READ         1024u   // enough to reach the first IDAT of most files

#define image_cache_draw_buf_handlers &(LV_GLOBAL_DEFAULT()->image_cache_draw_buf_handlers)

static lv_result_t decoder_info(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc, lv_image_header_t *header);
static lv_result_t decoder_open(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc);
static void decoder_close(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc);

// --- registration -----------------------------------------------------------

static lv_image_decoder_t *find_registered(void) {
    lv_image_decoder_t *dec = NULL;
    while ((dec = lv_image_decoder_get_next(dec)) != NULL) {
        if (dec->info_cb == decoder_info) {
            return dec;
        }
    }
    return NULL;
}

bool pngio_lvgl_decoder_registered(void) {
    return lv_is_initialized() && find_registered() != NULL;
}

const char *pngio_lvgl_decoder_name_at(size_t i) {
    if (!lv_is_initialized()) {
        return NULL;
    }
    lv_image_decoder_t *dec = NULL;
    while ((dec = lv_image_decoder_get_next(dec)) != NULL) {
        if (i-- == 0) {
            return dec->name != NULL ? dec->name : "";
        }
    }
    return NULL;
}

bool pngio_lvgl_decoder_register(void) {
    if (!lv_is_initialized()) {
        return false;
    }
    if (find_registered() != NULL) {
        return true;    // registering twice adds nothing
    }
    lv_image_decoder_t *dec = lv_image_decoder_create();
    if (dec == NULL) {
        return false;
    }
    lv_image_decoder_set_info_cb(dec, decoder_info);
    lv_image_decoder_set_open_cb(dec, decoder_open);
    lv_image_decoder_set_close_cb(dec, decoder_close);
    dec->name = PNGIO_LVGL_DECODER_NAME;
    return true;
}

// --- file loading & inflate -------------------------------------------------

static bool load_lv_file(lv_fs_file_t *f, uint8_t **out_buf, size_t *out_len) {
    *out_buf = NULL;
    *out_len = 0;
    if (lv_fs_seek(f, 0, LV_FS_SEEK_SET) != LV_FS_RES_OK) {
        return false;
    }
    uint32_t size = 0;
    if (lv_fs_seek(f, 0, LV_FS_SEEK_END) == LV_FS_RES_OK
        && lv_fs_tell(f, &size) == LV_FS_RES_OK
        && lv_fs_seek(f, 0, LV_FS_SEEK_SET) == LV_FS_RES_OK
        && size > 0) {
        uint8_t *buf = lv_malloc(size);
        if (buf == NULL) {
            return false;
        }
        uint32_t rn = 0;
        if (lv_fs_read(f, buf, size, &rn) != LV_FS_RES_OK || rn != size) {
            lv_free(buf);
            return false;
        }
        *out_buf = buf;
        *out_len = size;
        return true;
    }
    if (lv_fs_seek(f, 0, LV_FS_SEEK_SET) != LV_FS_RES_OK) {
        return false;
    }
    size_t cap = PNGIO_FILE_READ_CHUNK;
    size_t len = 0;
    uint8_t *buf = lv_malloc(cap);
    if (buf == NULL) {
        return false;
    }
    for (;;) {
        if (len == cap) {
            if (cap > SIZE_MAX / 2) {
                lv_free(buf);
                return false;
            }
            size_t new_cap = cap * 2;
            uint8_t *grown = lv_realloc(buf, new_cap);
            if (grown == NULL) {
                lv_free(buf);
                return false;
            }
            buf = grown;
            cap = new_cap;
        }
        uint32_t want = (uint32_t)(cap - len);
        uint32_t rn = 0;
        if (lv_fs_read(f, buf + len, want, &rn) != LV_FS_RES_OK) {
            lv_free(buf);
            return false;
        }
        len += rn;
        if (rn < want) {
            break;
        }
    }
    *out_buf = buf;
    *out_len = len;
    return true;
}

static bool has_png_sig(const uint8_t *p, size_t n) {
    static const uint8_t sig[8] = { 137, 'P', 'N', 'G', 13, 10, 26, 10 };
    return p != NULL && n >= sizeof(sig) && memcmp(p, sig, sizeof(sig)) == 0;
}

static bool source_bytes(const lv_image_decoder_dsc_t *dsc, lv_fs_file_t *open_file,
    const uint8_t **out_data, size_t *out_len, uint8_t **out_owned) {
    *out_data = NULL;
    *out_len = 0;
    *out_owned = NULL;
    if (dsc->src_type == LV_IMAGE_SRC_VARIABLE) {
        const lv_image_dsc_t *img = dsc->src;
        if (!has_png_sig(img->data, img->data_size)) {
            return false;
        }
        *out_data = img->data;
        *out_len = img->data_size;
        return true;
    }
    if (dsc->src_type == LV_IMAGE_SRC_FILE && open_file != NULL) {
        uint8_t sig[8];
        uint32_t rn = 0;
        if (lv_fs_seek(open_file, 0, LV_FS_SEEK_SET) != LV_FS_RES_OK
            || lv_fs_read(open_file, sig, sizeof(sig), &rn) != LV_FS_RES_OK
            || !has_png_sig(sig, rn)) {
            return false;
        }
        uint8_t *buf = NULL;
        size_t len = 0;
        if (!load_lv_file(open_file, &buf, &len)) {
            return false;
        }
        *out_data = buf;
        *out_len = len;
        *out_owned = buf;
        return true;
    }
    return false;
}

#if MICROPY_PY_DEFLATE
typedef struct {
    uzlib_uncomp_t d;
    const uint8_t *png;
    size_t len, pos;
} pngio_lvgl_inflate_t;

static int next_idat_byte(void *data) {
    pngio_lvgl_inflate_t *z = data;
    const uint8_t *p;
    size_t n;
    while (pngio_next_idat(z->png, z->len, &z->pos, &p, &n)) {
        if (!pngio_chunk_crc_ok(p, n)) {
            return -1;
        }
        if (n) {
            z->d.source = p + 1;
            z->d.source_limit = p + n;
            return p[0];
        }
    }
    return -1;
}

static const char *inflate_exact(pngio_lvgl_inflate_t *z, uint8_t *dst, size_t n) {
    z->d.dest = dst;
    z->d.dest_limit = dst + n;
    while (z->d.dest < z->d.dest_limit) {
        int st = uzlib_uncompress_chksum(&z->d);
        if (st == UZLIB_DONE) {
            break;
        }
        if (st < 0) {
            return "PNG image data is corrupt";
        }
    }
    return z->d.dest == z->d.dest_limit ? NULL : "PNG image data ends early";
}

static const char *inflate_finish(pngio_lvgl_inflate_t *z) {
    uint8_t tail[16];
    for (int i = 0; i < 64; i++) {
        z->d.dest = tail;
        z->d.dest_limit = tail + sizeof(tail);
        int st = uzlib_uncompress_chksum(&z->d);
        if (st == UZLIB_DONE) {
            return NULL;
        }
        if (st < 0) {
            return "PNG image data is corrupt";
        }
    }
    return "PNG image data runs on past the image";
}
#endif

static lv_color_format_t choose_cf(const pngio_info_t *info) {
    return info->has_alpha ? LV_COLOR_FORMAT_ARGB8888 : LV_COLOR_FORMAT_RGB888;
}

#if MICROPY_PY_DEFLATE
// Decode one scanline stream (non-interlaced, or one Adam7 sub-image pass) into
// `decoded`, scattering pixels at (x0 + x * dx, y0 + y * dy). `rows` holds at
// least `2 * (1 + pass_rowbytes)` bytes.
static const char *decode_pass(pngio_lvgl_inflate_t *z, const pngio_info_t *info,
    uint8_t *rows, uint8_t *pass_out, uint32_t pw, uint32_t ph,
    uint32_t x0, uint32_t y0, uint32_t dx, uint32_t dy,
    uint8_t *dst, uint32_t stride) {
    if (pw == 0 || ph == 0) {
        return NULL;
    }
    const uint32_t channels = info->ctype == 2 ? 3u : info->ctype == 4 ? 2u : info->ctype == 6 ? 4u : 1u;
    const size_t prowbytes = ((size_t)pw * channels * info->depth + 7) / 8;
    const size_t pline = 1 + prowbytes;
    uint8_t *cur = rows;
    uint8_t *prev = rows + pline;
    memset(prev, 0, pline);
    const uint32_t px_bytes = info->has_alpha ? 4u : 3u;
    const char *why = NULL;

    for (uint32_t r = 0; r < ph && why == NULL; r++) {
        why = inflate_exact(z, cur, pline);
        if (why == NULL) {
            why = pngio_unfilter(cur[0], cur + 1, prev + 1, prowbytes, info->bpp);
        }
        if (why == NULL) {
            uint8_t *row_dst = (dx == 1) ? dst + (size_t)(y0 + r * dy) * stride + (size_t)x0 * px_bytes : pass_out;
            if (info->has_alpha) {
                pngio_row_to_bgra8888(info, cur + 1, row_dst, pw);
            } else {
                pngio_row_to_bgr888(info, cur + 1, row_dst, pw);
            }
            if (dx > 1) {
                uint8_t *out_row = dst + (size_t)(y0 + r * dy) * stride;
                for (uint32_t x = 0; x < pw; x++) {
                    memcpy(out_row + (size_t)(x0 + x * dx) * px_bytes, pass_out + (size_t)x * px_bytes, px_bytes);
                }
            }
            uint8_t *t = prev;
            prev = cur;
            cur = t;
        }
    }
    return why;
}
#endif

// --- LVGL decoder callbacks -------------------------------------------------

#if MICROPY_PY_DEFLATE
// A file's header needs only the chunks before its first IDAT, so read the
// start of the file and read more only when that isn't enough.
static const char *parse_file_header(lv_fs_file_t *f, pngio_info_t *info) {
    const char *why = pngio_truncated;
    for (uint32_t want = PNGIO_INFO_READ; why == pngio_truncated && want <= UINT32_MAX / 8; want *= 4) {
        uint8_t *buf = lv_malloc(want);
        if (buf == NULL) {
            return "out of memory";
        }
        uint32_t got = 0;
        if (lv_fs_seek(f, 0, LV_FS_SEEK_SET) != LV_FS_RES_OK
            || lv_fs_read(f, buf, want, &got) != LV_FS_RES_OK) {
            lv_free(buf);
            return "read error";
        }
        why = pngio_parse_lvgl(buf, got, info);
        lv_free(buf);
        if (got < want) {
            break;
        }
    }
    return why;
}
#endif

static lv_result_t decoder_info(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc, lv_image_header_t *header) {
    LV_UNUSED(decoder);
    #if !MICROPY_PY_DEFLATE
    LV_UNUSED(dsc);
    LV_UNUSED(header);
    return LV_RESULT_INVALID;
    #else
    pngio_info_t info;
    const char *why;
    if (dsc->src_type == LV_IMAGE_SRC_FILE) {
        why = parse_file_header(&dsc->file, &info);
    } else if (dsc->src_type == LV_IMAGE_SRC_VARIABLE) {
        const lv_image_dsc_t *img = dsc->src;
        if (!has_png_sig(img->data, img->data_size)) {
            return LV_RESULT_INVALID;
        }
        why = pngio_parse_lvgl(img->data, img->data_size, &info);
    } else {
        return LV_RESULT_INVALID;
    }
    if (why != NULL || info.width > UINT16_MAX || info.height > UINT16_MAX) {
        if (why != NULL) {
            LV_LOG_INFO("pngio: %s", why);
        }
        return LV_RESULT_INVALID;
    }
    lv_color_format_t cf = choose_cf(&info);
    header->cf = cf;
    header->w = info.width;
    header->h = info.height;
    header->stride = info.width * (cf == LV_COLOR_FORMAT_ARGB8888 ? 4u : 3u);
    return LV_RESULT_OK;
    #endif
}

static lv_result_t decoder_open(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc) {
    #if !MICROPY_PY_DEFLATE
    LV_UNUSED(decoder);
    LV_UNUSED(dsc);
    return LV_RESULT_INVALID;
    #else
    lv_fs_file_t *f = NULL;
    if (dsc->src_type == LV_IMAGE_SRC_FILE) {
        f = lv_malloc(sizeof(*f));
        if (f == NULL) {
            return LV_RESULT_INVALID;
        }
        if (lv_fs_open(f, dsc->src, LV_FS_MODE_RD) != LV_FS_RES_OK) {
            lv_free(f);
            return LV_RESULT_INVALID;
        }
    }

    const uint8_t *png = NULL;
    size_t len = 0;
    uint8_t *owned = NULL;
    bool have_src = source_bytes(dsc, f, &png, &len, &owned);
    if (f != NULL) {
        lv_fs_close(f);
        lv_free(f);
    }
    if (!have_src) {
        return LV_RESULT_INVALID;
    }

    pngio_info_t info;
    const char *why = pngio_parse_lvgl(png, len, &info);
    if (why == NULL && (info.width > UINT16_MAX || info.height > UINT16_MAX)) {
        why = "PNG dimensions exceed LVGL limit";
    }

    lv_draw_buf_t *decoded = NULL;
    pngio_lvgl_inflate_t *z = NULL;
    uint8_t *window = NULL;
    uint8_t *rows = NULL;
    uint8_t *pass_out = NULL;

    if (why == NULL) {
        lv_color_format_t cf = choose_cf(&info);
        decoded = lv_draw_buf_create_ex(image_cache_draw_buf_handlers, info.width, info.height, cf, LV_STRIDE_AUTO);
        z = lv_malloc(sizeof(*z));
        window = lv_malloc(PNGIO_UZLIB_WINDOW_SIZE);
        const size_t line = 1 + info.rowbytes;
        rows = (line <= SIZE_MAX / 2) ? lv_malloc(2 * line) : NULL;
        if (info.interlace == 1) {
            const size_t max_sub_w = (info.width + 1) / 2;
            pass_out = lv_malloc(max_sub_w * (info.has_alpha ? 4u : 3u));
        }
        if (decoded == NULL || z == NULL || window == NULL || rows == NULL || (info.interlace == 1 && pass_out == NULL)) {
            why = "out of memory";
        } else {
            memset(z, 0, sizeof(*z));
            z->png = png;
            z->len = len;
            z->d.source_read_data = z;
            z->d.source_read_cb = next_idat_byte;
            int wbits = 0;
            if (uzlib_parse_zlib_gzip_header(&z->d, &wbits) != UZLIB_HEADER_ZLIB) {
                why = "PNG image data has no zlib header";
            } else {
                uzlib_uncompress_init(&z->d, window, PNGIO_UZLIB_WINDOW_SIZE);
                uint8_t *dst = decoded->data;
                const uint32_t stride = decoded->header.stride;
                if (info.interlace == 0) {
                    why = decode_pass(z, &info, rows, NULL, info.width, info.height, 0, 0, 1, 1, dst, stride);
                } else {
                    static const uint8_t adam7_x0[7] = { 0, 4, 0, 2, 0, 1, 0 };
                    static const uint8_t adam7_y0[7] = { 0, 0, 4, 0, 2, 0, 1 };
                    static const uint8_t adam7_dx[7] = { 8, 8, 4, 4, 2, 2, 1 };
                    static const uint8_t adam7_dy[7] = { 8, 8, 8, 4, 4, 2, 2 };
                    for (int p = 0; p < 7 && why == NULL; p++) {
                        const uint32_t x0 = adam7_x0[p], y0 = adam7_y0[p];
                        const uint32_t dx = adam7_dx[p], dy = adam7_dy[p];
                        const uint32_t pw = info.width > x0 ? (info.width - x0 + dx - 1) / dx : 0;
                        const uint32_t ph = info.height > y0 ? (info.height - y0 + dy - 1) / dy : 0;
                        why = decode_pass(z, &info, rows, pass_out, pw, ph, x0, y0, dx, dy, dst, stride);
                    }
                }
                if (why == NULL) {
                    why = inflate_finish(z);
                }
            }
        }
    }

    if (pass_out != NULL) {
        lv_free(pass_out);
    }

    if (rows != NULL) {
        lv_free(rows);
    }
    if (window != NULL) {
        lv_free(window);
    }
    if (z != NULL) {
        lv_free(z);
    }
    if (owned != NULL) {
        lv_free(owned);
    }

    if (why != NULL) {
        LV_LOG_WARN("pngio: %s", why);
        if (decoded != NULL) {
            lv_draw_buf_destroy(decoded);
        }
        return LV_RESULT_INVALID;
    }

    lv_draw_buf_t *adjusted = lv_image_decoder_post_process(dsc, decoded);
    if (adjusted == NULL) {
        lv_draw_buf_destroy(decoded);
        return LV_RESULT_INVALID;
    }
    if (adjusted != decoded) {
        lv_draw_buf_destroy(decoded);
        decoded = adjusted;
    }
    dsc->decoded = decoded;

    if (dsc->args.no_cache || !lv_image_cache_is_enabled()) {
        return LV_RESULT_OK;
    }
    lv_image_cache_data_t search_key;
    search_key.src_type = dsc->src_type;
    search_key.src = dsc->src;
    search_key.slot.size = decoded->data_size;
    lv_cache_entry_t *entry = lv_image_decoder_add_to_cache(decoder, &search_key, decoded, NULL);
    if (entry == NULL) {
        lv_draw_buf_destroy(decoded);
        dsc->decoded = NULL;
        return LV_RESULT_INVALID;
    }
    dsc->cache_entry = entry;
    return LV_RESULT_OK;
    #endif
}

static void decoder_close(lv_image_decoder_t *decoder, lv_image_decoder_dsc_t *dsc) {
    LV_UNUSED(decoder);
    if (dsc->args.no_cache || !lv_image_cache_is_enabled()) {
        lv_draw_buf_destroy((lv_draw_buf_t *)dsc->decoded);
    }
}
