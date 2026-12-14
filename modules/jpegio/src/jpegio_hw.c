// The ESP32-P4's hardware JPEG engine behind jpegio.JpegEncoder and
// JpegDecoder(hardware=True), when micropython.cmake sees an esp32p4 target
// (JPEGIO_HW=1). Everywhere else this file is two stubs that say no.
//
// The JPEG engine uses aligned DMA buffers. The encoder copies its input
// when it needs to repack rows or swap bytes. The decoder gives its output
// to the PPA for full-range conversion, directly into the target when the
// cache alignment and row layout allow it, and converts what the PPA can't
// read on the CPU. Scratch buffers are kept between
// frames and shrink when a smaller image would leave most of one idle.

#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"

#include "jpegio.h"
#include "jpegio_hw.h"

#if JPEGIO_HW

// The QSTR scan only sees this module's include paths, not IDF's.
#ifndef NO_QSTR
#include "driver/jpeg_decode.h"
#include "driver/jpeg_encode.h"
#include "esp_heap_caps.h"
#include "esp_memory_utils.h"
#include "esp_err.h"
#include "esp_idf_version.h"
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 0, 0) && defined(CONFIG_SECURE_FLASH_ENC_ENABLED)
#include "esp_psram.h"
#endif
#ifdef JPEGIO_HW_SRM
#include "driver/ppa.h"
#include "esp_async_memcpy.h"
#include "esp_attr.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "sdkconfig.h"
#endif
#endif

#define JPEGIO_HW_TIMEOUT_MS 1000

// One aligned, DMA-capable buffer, kept between calls.
typedef struct {
    uint8_t *buf;
    size_t size;
} jpegio_hw_buf_t;

static jpeg_encoder_handle_t jpegio_hw_encoder;
static jpegio_hw_buf_t jpegio_hw_enc_in, jpegio_hw_enc_out;
bool jpegio_hw_no_room;

// Makes b at least `need` bytes. Keeps it when it is big enough and not more
// than twice what is asked. false when the memory is not there.
static bool jpegio_hw_reserve(jpegio_hw_buf_t *b, size_t need, bool encoder, int direction) {
    if (b->buf != NULL && b->size >= need && b->size / 2 <= need) {
        return true;
    }
    if (b->buf != NULL) {
        heap_caps_free(b->buf);
        b->buf = NULL;
        b->size = 0;
    }
    size_t got = 0;
    if (encoder) {
        jpeg_encode_memory_alloc_cfg_t cfg = { .buffer_direction = direction };
        b->buf = jpeg_alloc_encoder_mem(need, &cfg, &got);
    } else {
        jpeg_decode_memory_alloc_cfg_t cfg = { .buffer_direction = direction };
        b->buf = jpeg_alloc_decoder_mem(need, &cfg, &got);
    }
    b->size = b->buf != NULL ? got : 0;
    return b->buf != NULL;
}

// ESP-IDF 6 (CircuitPython) refuses any engine buffer in encrypted PSRAM.
static bool jpegio_hw_unencrypted(const void *p) {
    #if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 0, 0) && defined(CONFIG_SECURE_FLASH_ENC_ENABLED)
    return !esp_ptr_external_ram(p) || esp_psram_ptr_is_no_enc(p);
    #else
    return true;
    #endif
}

static bool jpegio_hw_dma_readable(const void *p) {
    return (esp_ptr_dma_capable(p) || esp_ptr_dma_ext_capable(p)) && jpegio_hw_unencrypted(p);
}

// --- encode ------------------------------------------------------------------

// One RGB565 pixel as B, G, R bytes in the low 24 bits, each channel widened
// by replicating its top bits (31 -> 255), as a display shows it.
static uint8_t jpegio_hw_w5[32], jpegio_hw_w6[64];

static inline uint32_t jpegio_hw_px(unsigned v) {
    return jpegio_hw_w5[v & 31] | ((uint32_t)jpegio_hw_w6[(v >> 5) & 63] << 8) | ((uint32_t)jpegio_hw_w5[v >> 11] << 16);
}

// RGB565 rows (any stride, native or swapped) to tight 24-bit B, G, R. Four
// pixels at a time make three word stores, the PSRAM's best case; the word
// path needs the source and destination word-aligned, which a tight row of a
// Python buffer is, and anything else takes the byte path.
static void jpegio_hw_widen(const uint8_t *src, int width, int height, size_t stride, bool swap, uint8_t *dst) {
    if (jpegio_hw_w5[31] == 0) {
        for (int i = 0; i < 64; i++) {
            jpegio_hw_w6[i] = (uint8_t)((i << 2) | (i >> 4));
            if (i < 32) {
                jpegio_hw_w5[i] = (uint8_t)((i << 3) | (i >> 2));
            }
        }
    }
    for (int y = 0; y < height; y++, src += stride) {
        const uint8_t *p = src;
        int x = 0;
        if ((((uintptr_t)p | (uintptr_t)dst) & 3) == 0) {
            // Through void *: the alignment was checked just above, which
            // -Wcast-align (CircuitPython builds with it) can't see.
            const uint32_t *pw = (const uint32_t *)(const void *)p;
            uint32_t *dw = (uint32_t *)(void *)dst;
            for (; x + 4 <= width; x += 4, pw += 2, dw += 3) {
                uint32_t a = pw[0], b = pw[1];
                if (swap) {
                    a = ((a & 0x00FF00FF) << 8) | ((a >> 8) & 0x00FF00FF);
                    b = ((b & 0x00FF00FF) << 8) | ((b >> 8) & 0x00FF00FF);
                }
                uint32_t c0 = jpegio_hw_px(a & 0xFFFF), c1 = jpegio_hw_px(a >> 16);
                uint32_t c2 = jpegio_hw_px(b & 0xFFFF), c3 = jpegio_hw_px(b >> 16);
                dw[0] = c0 | (c1 << 24);
                dw[1] = (c1 >> 8) | (c2 << 16);
                dw[2] = (c2 >> 16) | (c3 << 8);
            }
            p = (const uint8_t *)pw;
            dst = (uint8_t *)dw;
        }
        int lo = swap ? 1 : 0;
        for (; x < width; x++, p += 2, dst += 3) {
            uint32_t c = jpegio_hw_px((unsigned)p[lo] | ((unsigned)p[1 - lo] << 8));
            dst[0] = (uint8_t)c;
            dst[1] = (uint8_t)(c >> 8);
            dst[2] = (uint8_t)(c >> 16);
        }
    }
}

mp_obj_t jpegio_hw_encode(const void *pixels, int width, int height, size_t stride,
    int format, bool swap, int quality, bool subsample, bool exact) {
    jpegio_hw_no_room = false;
    if (jpegio_hw_encoder == NULL) {
        jpeg_encode_engine_cfg_t eng = { .timeout_ms = JPEGIO_HW_TIMEOUT_MS };
        if (jpeg_new_encoder_engine(&eng, &jpegio_hw_encoder) != ESP_OK) {
            jpegio_hw_encoder = NULL;
            return MP_OBJ_NULL;
        }
    }
    bool gray = format == JPEGIO_FORMAT_GS8;
    const uint8_t *in = pixels;
    size_t in_len;
    bool rgb888 = !gray && exact;
    if (!rgb888) {
        // GS8, or RGB565 as the engine reads it: from the buffer itself when
        // it is tight, native and DMA-readable, else from a copy.
        size_t row = (size_t)width * (gray ? 1 : 2);
        in_len = row * (size_t)height;
        if (stride != row || swap || !jpegio_hw_dma_readable(pixels)) {
            if (!jpegio_hw_reserve(&jpegio_hw_enc_in, in_len, true, JPEG_ENC_ALLOC_INPUT_BUFFER)) {
                return MP_OBJ_NULL;
            }
            const uint8_t *src = pixels;
            uint8_t *dst = jpegio_hw_enc_in.buf;
            for (int y = 0; y < height; y++, src += stride, dst += row) {
                if (swap) {
                    for (size_t i = 0; i < row; i += 2) {
                        dst[i] = src[i + 1];
                        dst[i + 1] = src[i];
                    }
                } else {
                    memcpy(dst, src, row);
                }
            }
            in = jpegio_hw_enc_in.buf;
        }
    } else {
        // The engine widens RGB565 by zero-filling (31 -> 248), which leaves
        // every pixel at the bottom of its step: a round trip loses a step
        // whenever the noise is negative, which caps it near 33 dB. It is
        // given RGB888 widened the way a display does it (31 -> 255) instead.
        in_len = (size_t)width * height * 3;
        if (!jpegio_hw_reserve(&jpegio_hw_enc_in, in_len, true, JPEG_ENC_ALLOC_INPUT_BUFFER)) {
            jpegio_hw_no_room = true;
            return MP_OBJ_NULL;
        }
        jpegio_hw_widen(pixels, width, height, stride, swap, jpegio_hw_enc_in.buf);
        in = jpegio_hw_enc_in.buf;
    }

    jpeg_encode_cfg_t cfg = {
        .width = (uint32_t)width,
        .height = (uint32_t)height,
        .src_type = gray ? JPEG_ENCODE_IN_FORMAT_GRAY : (rgb888 ? JPEG_ENCODE_IN_FORMAT_RGB888 : JPEG_ENCODE_IN_FORMAT_RGB565),
        .sub_sample = gray ? JPEG_DOWN_SAMPLING_GRAY : (subsample ? JPEG_DOWN_SAMPLING_YUV420 : JPEG_DOWN_SAMPLING_YUV444),
        .image_quality = (uint32_t)quality,
    };
    // A byte a pixel holds nearly every photograph; a noisy one at high
    // quality can need more, and the engine says so rather than overrun, so
    // that one gets a second try with room for anything.
    uint32_t out_len = 0;
    esp_err_t err = ESP_FAIL;
    size_t sizes[2] = { (size_t)width * height + 4096, (size_t)width * height * 4 + 4096 };
    for (int attempt = 0; attempt < 2 && err != ESP_OK; attempt++) {
        if (!jpegio_hw_reserve(&jpegio_hw_enc_out, sizes[attempt], true, JPEG_ENC_ALLOC_OUTPUT_BUFFER)) {
            return MP_OBJ_NULL;
        }
        err = jpeg_encoder_process(jpegio_hw_encoder, &cfg, in, in_len,
            jpegio_hw_enc_out.buf, jpegio_hw_enc_out.size, &out_len);
    }
    if (err != ESP_OK) {
        return MP_OBJ_NULL;
    }
    return mp_obj_new_bytes(jpegio_hw_enc_out.buf, out_len);
}

// --- decode ------------------------------------------------------------------

#ifdef JPEGIO_HW_SRM

// With flash encryption on, the PPA cannot read its input from PSRAM.
#if defined(CONFIG_SECURE_FLASH_ENC_ENABLED)
#define JPEGIO_HW_PPA 0
#else
#define JPEGIO_HW_PPA 1
#endif

static jpeg_decoder_handle_t jpegio_hw_decoder;
static ppa_client_handle_t jpegio_hw_srm;
static jpegio_hw_buf_t jpegio_hw_dec_in, jpegio_hw_dec_yuv, jpegio_hw_dec_rgb;

// A decoded frame goes on to the caller's buffer through the AXI GDMA, which
// copies PSRAM to PSRAM in half the time the CPU's memcpy takes (5 ms for
// 640x480 against 10). The channel is taken on the first copy and kept until a soft reset.
static async_memcpy_handle_t jpegio_hw_mcp;
static SemaphoreHandle_t jpegio_hw_mcp_done;

static IRAM_ATTR bool jpegio_hw_mcp_cb(async_memcpy_handle_t mcp, async_memcpy_event_t *event, void *arg) {
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(jpegio_hw_mcp_done, &woken);
    return woken == pdTRUE;
}

// NULL once n bytes are at dst. *refused is set, and nothing copied, when the
// DMA can't address dst (the caller then copies with the CPU).
static const char *jpegio_hw_dma_copy(void *dst, const void *src, size_t n, bool *refused) {
    *refused = false;
    if (jpegio_hw_mcp_done == NULL) {
        jpegio_hw_mcp_done = xSemaphoreCreateBinary();
        if (jpegio_hw_mcp_done == NULL) {
            return "no memory for the copy's semaphore";
        }
    }
    if (jpegio_hw_mcp == NULL) {
        async_memcpy_config_t cfg = ASYNC_MEMCPY_DEFAULT_CONFIG();
        cfg.dma_burst_size = 64;
        if (esp_async_memcpy_install_gdma_axi(&cfg, &jpegio_hw_mcp) != ESP_OK) {
            jpegio_hw_mcp = NULL;
            return "no AXI GDMA channel for the copy";
        }
    }
    esp_err_t err = esp_async_memcpy(jpegio_hw_mcp, dst, (void *)src, n, jpegio_hw_mcp_cb, NULL);
    if (err == ESP_ERR_INVALID_ARG) {
        *refused = true;
        return NULL;
    }
    if (err != ESP_OK) {
        return "the copy's DMA would not start";
    }
    if (xSemaphoreTake(jpegio_hw_mcp_done, pdMS_TO_TICKS(JPEGIO_HW_TIMEOUT_MS)) != pdTRUE) {
        return "the copy's DMA did not finish";
    }
    return NULL;
}

static mp_obj_t jpegio_hw_decode_deinit(mp_obj_t guard) {
    (void)guard;
    if (jpegio_hw_mcp != NULL) {
        esp_async_memcpy_uninstall(jpegio_hw_mcp);
        jpegio_hw_mcp = NULL;
    }
    if (jpegio_hw_mcp_done != NULL) {
        vSemaphoreDelete(jpegio_hw_mcp_done);
        jpegio_hw_mcp_done = NULL;
    }
    if (jpegio_hw_srm != NULL) {
        ppa_unregister_client(jpegio_hw_srm);
        jpegio_hw_srm = NULL;
    }
    if (jpegio_hw_decoder != NULL) {
        jpeg_del_decoder_engine(jpegio_hw_decoder);
        jpegio_hw_decoder = NULL;
    }
    heap_caps_free(jpegio_hw_dec_in.buf);
    heap_caps_free(jpegio_hw_dec_yuv.buf);
    heap_caps_free(jpegio_hw_dec_rgb.buf);
    jpegio_hw_dec_in = (jpegio_hw_buf_t){0};
    jpegio_hw_dec_yuv = (jpegio_hw_buf_t){0};
    jpegio_hw_dec_rgb = (jpegio_hw_buf_t){0};
    MP_STATE_VM(jpegio_hw_decode_guard) = MP_OBJ_NULL;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(jpegio_hw_decode_deinit_obj, jpegio_hw_decode_deinit);

static const mp_rom_map_elem_t jpegio_hw_guard_table[] = {
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&jpegio_hw_decode_deinit_obj) },
};
static MP_DEFINE_CONST_DICT(jpegio_hw_guard_locals, jpegio_hw_guard_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    jpegio_hw_guard_type,
    MP_QSTR_jpegio,
    MP_TYPE_FLAG_NONE,
    locals_dict, &jpegio_hw_guard_locals
    );

static const char *jpegio_hw_decode_init(bool use_ppa) {
    // Keep the native buffers between frames and release them at soft reset.
    if (MP_STATE_VM(jpegio_hw_decode_guard) == MP_OBJ_NULL) {
        mp_obj_base_t *guard = mp_obj_malloc_with_finaliser(mp_obj_base_t, &jpegio_hw_guard_type);
        MP_STATE_VM(jpegio_hw_decode_guard) = MP_OBJ_FROM_PTR(guard);
    }
    if (jpegio_hw_decoder == NULL) {
        jpeg_decode_engine_cfg_t cfg = { .timeout_ms = JPEGIO_HW_TIMEOUT_MS };
        if (jpeg_new_decoder_engine(&cfg, &jpegio_hw_decoder) != ESP_OK) {
            return "no JPEG decoder engine";
        }
    }
    if (use_ppa && jpegio_hw_srm == NULL) {
        ppa_client_config_t cfg = { .oper_type = PPA_OPERATION_SRM, .max_pending_trans_num = 1 };
        if (ppa_register_client(&cfg, &jpegio_hw_srm) != ESP_OK) {
            return "no PPA SRM client";
        }
    }
    return NULL;
}

static inline unsigned jpegio_hw_clamp(int v) {
    return v < 0 ? 0 : (v > 255 ? 255 : (unsigned)v);
}

// The engine's V, U, Y bytes, or its one grey byte, for each pixel to RGB565
// with JFIF's full-range BT.601 matrix, 16 fractional bits.
static void jpegio_hw_convert(const uint8_t *src, size_t src_w, bool grey, int width, int height,
    uint16_t *dst, size_t stride) {
    for (int row = 0; row < height; row++, src += src_w * (grey ? 1 : 3), dst += stride) {
        if (grey) {
            for (int col = 0; col < width; col++) {
                unsigned v = src[col];
                dst[col] = (uint16_t)(((v & 0xF8) << 8) | ((v & 0xFC) << 3) | (v >> 3));
            }
            continue;
        }
        const uint8_t *p = src;
        for (int col = 0; col < width; col++, p += 3) {
            int cr = p[0] - 128, cb = p[1] - 128, luma = (p[2] << 16) + 32768;
            unsigned r = jpegio_hw_clamp((luma + 91881 * cr) >> 16);
            unsigned g = jpegio_hw_clamp((luma - 22554 * cb - 46802 * cr) >> 16);
            unsigned b = jpegio_hw_clamp((luma + 116130 * cb) >> 16);
            dst[col] = (uint16_t)(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
        }
    }
}

const char *jpegio_hw_decode(const uint8_t *data, size_t len, int width, int height,
    uint16_t *pixels, size_t stride, int x, int y) {
    jpeg_decode_picture_info_t info;
    if (jpeg_decoder_get_info(data, len, &info) != ESP_OK) {
        return "the engine cannot read this JPEG's header";
    }
    // The engine's own RGB, and the PPA's 4:4:4 input, go through the 2D-DMA's
    // limited-range matrix, which crushes a JPEG's blacks and clips its
    // whites. The PPA converts 4:2:0 with the full range, and 4:2:2 from
    // rev 3.0. The CPU converts the rest, from 4:4:4 or grey.
    jpeg_dec_output_format_t jpeg_format = JPEG_DECODE_OUT_FORMAT_YUV444;
    size_t mcux = 8, mcuy = 8, bits_per_pixel = 24;
    bool use_ppa = false;
    ppa_srm_color_mode_t ppa_format = PPA_SRM_COLOR_MODE_YUV420;
    switch (info.sample_method) {
        case JPEG_DOWN_SAMPLING_YUV420:
            mcux = mcuy = 16;
            #if JPEGIO_HW_PPA
            use_ppa = true;
            jpeg_format = JPEG_DECODE_OUT_FORMAT_YUV420;
            bits_per_pixel = 12;
            #endif
            break;
        case JPEG_DOWN_SAMPLING_YUV422:
            mcux = 16;
            #if JPEGIO_HW_PPA && CONFIG_ESP_REV_MIN_FULL >= 300
            use_ppa = true;
            ppa_format = PPA_SRM_COLOR_MODE_YUV422_UYVY;
            jpeg_format = JPEG_DECODE_OUT_FORMAT_YUV422;
            bits_per_pixel = 16;
            #endif
            break;
        case JPEG_DOWN_SAMPLING_YUV444:
            break;
        case JPEG_DOWN_SAMPLING_GRAY:
            jpeg_format = JPEG_DECODE_OUT_FORMAT_GRAY;
            bits_per_pixel = 8;
            break;
        default:
            return "the engine cannot decode this JPEG's sampling";
    }
    const char *why = jpegio_hw_decode_init(use_ppa);
    if (why != NULL) {
        return why;
    }

    size_t pw = ((size_t)width + mcux - 1) / mcux * mcux;
    size_t ph = ((size_t)height + mcuy - 1) / mcuy * mcuy;
    // Both drivers put their padded picture dimensions in 14-bit descriptors.
    if (pw >= (1U << 14) || ph >= (1U << 14)) {
        return "this JPEG exceeds the DMA picture dimensions";
    }
    size_t yuv_size = pw * ph * bits_per_pixel / 8;

    if (!jpegio_hw_dma_readable(data)) {
        if (!jpegio_hw_reserve(&jpegio_hw_dec_in, len, false, JPEG_DEC_ALLOC_INPUT_BUFFER)) {
            return "no memory for the engine's input";
        }
        memcpy(jpegio_hw_dec_in.buf, data, len);
        data = jpegio_hw_dec_in.buf;
    }
    if (!jpegio_hw_reserve(&jpegio_hw_dec_yuv, yuv_size, false, JPEG_DEC_ALLOC_OUTPUT_BUFFER)) {
        return "no memory for the engine's output";
    }
    jpeg_decode_cfg_t jpeg_cfg = { .output_format = jpeg_format };
    uint32_t out_len = 0;
    if (jpeg_decoder_process(jpegio_hw_decoder, &jpeg_cfg, data, len,
        jpegio_hw_dec_yuv.buf, jpegio_hw_dec_yuv.size, &out_len) != ESP_OK) {
        return "the engine refused this JPEG (baseline only)";
    }
    if (out_len != yuv_size) {
        return "the engine's output is not the size its MCUs imply";
    }

    uint16_t *dst = pixels + (size_t)y * stride + x;
    if (!use_ppa) {
        jpegio_hw_convert(jpegio_hw_dec_yuv.buf, pw, jpeg_format == JPEG_DECODE_OUT_FORMAT_GRAY,
            width, height, dst, stride);
        return NULL;
    }

    // SRM invalidates the destination cache lines before writing. Only target
    // the caller directly when it owns all those lines and needs no cropping.
    size_t rw = ((size_t)width + 1) & ~(size_t)1, rh = (size_t)height;
    if (ppa_format == PPA_SRM_COLOR_MODE_YUV420) {
        rh = (rh + 1) & ~(size_t)1;
    }
    size_t rgb_size = rw * rh * sizeof(*dst);
    bool direct = rw == (size_t)width && rh == (size_t)height && stride == rw
        && jpegio_hw_dma_readable(dst)
        && (((uintptr_t)dst | rgb_size) % CONFIG_CACHE_L2_CACHE_LINE_SIZE == 0);
    if (!direct && !jpegio_hw_reserve(&jpegio_hw_dec_rgb, rgb_size, false, JPEG_DEC_ALLOC_OUTPUT_BUFFER)) {
        return "no memory for the PPA's output";
    }
    ppa_srm_oper_config_t ppa_cfg = {
        .in = {
            .buffer = jpegio_hw_dec_yuv.buf,
            .pic_w = pw, .pic_h = ph,
            .block_w = rw, .block_h = rh,
            .srm_cm = ppa_format,
            .yuv_range = PPA_COLOR_RANGE_FULL,
            .yuv_std = PPA_COLOR_CONV_STD_RGB_YUV_BT601,
        },
        .out = {
            .buffer = direct ? (void *)dst : jpegio_hw_dec_rgb.buf,
            .buffer_size = direct ? rgb_size : jpegio_hw_dec_rgb.size,
            .pic_w = rw, .pic_h = rh,
            .srm_cm = PPA_SRM_COLOR_MODE_RGB565,
        },
        .scale_x = 1,
        .scale_y = 1,
        .mode = PPA_TRANS_MODE_BLOCKING,
    };
    if (ppa_do_scale_rotate_mirror(jpegio_hw_srm, &ppa_cfg) != ESP_OK) {
        return "the PPA refused to convert the decoded JPEG";
    }
    if (!direct) {
        // A target whose rows run on from each other takes one DMA copy; a
        // narrower window into a wider buffer is copied a row at a time.
        const uint8_t *src = jpegio_hw_dec_rgb.buf;
        bool refused = true;
        if (rw == (size_t)width && stride == rw) {
            why = jpegio_hw_dma_copy(dst, src, rw * (size_t)height * sizeof(*dst), &refused);
            if (why != NULL) {
                return why;
            }
        }
        if (refused) {
            for (int row = 0; row < height; row++, src += rw * sizeof(*dst), dst += stride) {
                memcpy(dst, src, (size_t)width * sizeof(*dst));
            }
        }
    }
    return NULL;
}

#else

const char *jpegio_hw_decode(const uint8_t *data, size_t len, int width, int height,
    uint16_t *pixels, size_t stride, int x, int y) {
    return "no hardware JPEG decoder on this chip";
}

#endif // JPEGIO_HW_SRM

#else // !JPEGIO_HW

bool jpegio_hw_no_room;

mp_obj_t jpegio_hw_encode(const void *pixels, int width, int height, size_t stride,
    int format, bool swap, int quality, bool subsample, bool exact) {
    return MP_OBJ_NULL;
}

const char *jpegio_hw_decode(const uint8_t *data, size_t len, int width, int height,
    uint16_t *pixels, size_t stride, int x, int y) {
    return "no hardware JPEG decoder on this chip";
}

#endif // JPEGIO_HW
