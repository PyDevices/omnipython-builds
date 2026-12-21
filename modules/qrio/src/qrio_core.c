// qrio's engine over quirc. See qrio_core.h.
//
// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include <string.h>

#include "qrio_alloc.h"
#include "qrio_core.h"
#include "qrio_quirc.h"

struct qrio {
    struct quirc *quirc;
    int width;
    int height;
    // Where qrio_decode() works. They are here, not on the stack, because
    // together they are 13 KB.
    struct quirc_code code;
    struct quirc_data data;
};

void *qrio_calloc(size_t count, size_t size) {
    if (size != 0 && count > (size_t)-1 / size) {
        return NULL;
    }
    size_t total = count * size;
    void *p = qrio_alloc(total);
    if (p != NULL) {
        memset(p, 0, total);
    }
    return p;
}

int qrio_check_size(long width, long height) {
    if (width < 1 || height < 1 || width > QRIO_MAX_SIDE || height > QRIO_MAX_SIDE) {
        return QRIO_E_SIZE;
    }
    if (width * height > QRIO_MAX_PIXELS) {
        return QRIO_E_SIZE;
    }
    return 0;
}

size_t qrio_picture_bytes(long width, long height, int policy) {
    if (qrio_check_size(width, height) != 0) {
        return 0;
    }
    size_t pixels = (size_t)width * (size_t)height;
    switch (policy) {
        case QRIO_EVERY_BYTE:
            return pixels;
        case QRIO_RGB565:
        case QRIO_RGB565_SWAPPED:
        case QRIO_EVEN_BYTES:
        case QRIO_ODD_BYTES:
            return pixels * 2;
    }
    return 0;
}

qrio_t *qrio_create(int width, int height) {
    if (qrio_check_size(width, height) != 0) {
        return NULL;
    }
    qrio_t *q = qrio_alloc(sizeof(*q));
    if (q == NULL) {
        return NULL;
    }
    memset(q, 0, sizeof(*q));
    q->quirc = quirc_new();
    if (q->quirc == NULL) {
        qrio_free(q);
        return NULL;
    }
    if (quirc_resize(q->quirc, width, height) != 0) {
        quirc_destroy(q->quirc);
        qrio_free(q);
        return NULL;
    }
    q->width = width;
    q->height = height;
    return q;
}

void qrio_destroy(qrio_t *q) {
    if (q == NULL) {
        return;
    }
    quirc_destroy(q->quirc);
    qrio_free(q);
}

int qrio_width(const qrio_t *q) {
    return q->width;
}

int qrio_height(const qrio_t *q) {
    return q->height;
}

int qrio_resize(qrio_t *q, int width, int height) {
    if (qrio_check_size(width, height) != 0) {
        return QRIO_E_SIZE;
    }
    if (width == q->width && height == q->height) {
        return 0;
    }
    // quirc_resize() leaves the decoder as it was when it fails.
    if (quirc_resize(q->quirc, width, height) != 0) {
        return QRIO_E_MEMORY;
    }
    q->width = width;
    q->height = height;
    // quirc_begin() forgets the last scan's codes, which were about the old size.
    quirc_begin(q->quirc, NULL, NULL);
    return 0;
}

// One 16-bit pixel's green as a byte, 0 to 255. The six green bits of RGB565
// are bits 5 to 10 of the 16-bit value.
static inline uint8_t green_of(uint16_t v) {
    unsigned g = (v >> 5) & 0x3f;
    return (uint8_t)((g << 2) | (g >> 4));
}

int qrio_scan(qrio_t *q, const void *buf, size_t len, int policy) {
    size_t need = qrio_picture_bytes(q->width, q->height, policy);
    if (need == 0) {
        return QRIO_E_POLICY;
    }
    if (len < need) {
        return QRIO_E_SHORT;
    }
    size_t pixels = (size_t)q->width * (size_t)q->height;
    uint8_t *dst = quirc_begin(q->quirc, NULL, NULL);
    const uint8_t *src = buf;
    switch (policy) {
        case QRIO_EVERY_BYTE:
            memcpy(dst, src, pixels);
            break;
        case QRIO_EVEN_BYTES:
            for (size_t i = 0; i < pixels; i++) {
                dst[i] = src[2 * i];
            }
            break;
        case QRIO_ODD_BYTES:
            for (size_t i = 0; i < pixels; i++) {
                dst[i] = src[2 * i + 1];
            }
            break;
        case QRIO_RGB565:
            // memcpy, not a cast: the buffer may sit at an odd address.
            for (size_t i = 0; i < pixels; i++) {
                uint16_t v;
                memcpy(&v, src + 2 * i, 2);
                dst[i] = green_of(v);
            }
            break;
        case QRIO_RGB565_SWAPPED:
            for (size_t i = 0; i < pixels; i++) {
                uint16_t v;
                memcpy(&v, src + 2 * i, sizeof(v));
                dst[i] = green_of((uint16_t)((v << 8) | (v >> 8)));
            }
            break;
    }
    quirc_end(q->quirc);
    return quirc_count(q->quirc);
}

int qrio_position(qrio_t *q, int index, qrio_position_t *out) {
    if (index < 0 || index >= quirc_count(q->quirc)) {
        return QRIO_E_INDEX;
    }
    // quirc_extract() fills the whole 3.9 KB cell bitmap too, so it goes
    // through the decoder's own copy, which a later decode overwrites.
    quirc_extract(q->quirc, index, &q->code);
    for (int i = 0; i < 4; i++) {
        out->x[i] = q->code.corners[i].x;
        out->y[i] = q->code.corners[i].y;
    }
    out->size = q->code.size;
    return 0;
}

int qrio_decode(qrio_t *q, int index, qrio_result_t *out) {
    if (index < 0 || index >= quirc_count(q->quirc)) {
        return QRIO_E_INDEX;
    }
    quirc_extract(q->quirc, index, &q->code);
    int err = quirc_decode(&q->code, &q->data);
    if (err == QUIRC_ERROR_NO_MEMORY) {
        return QRIO_E_MEMORY;
    }
    if (err != QUIRC_SUCCESS) {
        return err;
    }
    // quirc's payload_len is at most its payload array; a negative or larger
    // one would be a decoder bug, and is refused here rather than trusted.
    if (q->data.payload_len < 0 || (size_t)q->data.payload_len > sizeof(q->data.payload)) {
        return QUIRC_ERROR_DATA_OVERFLOW;
    }
    out->payload = q->data.payload;
    out->length = (size_t)q->data.payload_len;
    out->eci = q->data.eci;
    out->mode = q->data.data_type;
    out->version = q->data.version;
    out->ecc_level = q->data.ecc_level;
    return 0;
}

const char *qrio_strerror(int err) {
    switch (err) {
        case QRIO_E_MEMORY:
            return "out of memory";
        case QRIO_E_SIZE:
            return "width and height must each be 1 to 16383, and no more than 67108864 pixels in all";
        case QRIO_E_POLICY:
            return "unknown pixel policy";
        case QRIO_E_SHORT:
            return "buffer is smaller than width * height pixels";
        case QRIO_E_INDEX:
            return "no such code";
    }
    return quirc_strerror((quirc_decode_error_t)err);
}

const char *qrio_eci_name(uint32_t eci) {
    switch (eci) {
        case 1:
        case 3:
            return "iso_8859-1";
        case 2:
            return "cp437";
        case 4:
            return "iso_8859-2";
        case 5:
            return "iso_8859-3";
        case 6:
            return "iso_8859-4";
        case 7:
            return "iso_8859-5";
        case 8:
            return "iso_8859-6";
        case 9:
            return "iso_8859-7";
        case 10:
            return "iso_8859-8";
        case 11:
            return "iso_8859-9";
        case 13:
            return "cp874";
        case 15:
            return "iso_8859-13";
        case 17:
            return "iso_8859-15";
        case 20:
            return "shift_jis";
        case 26:
            return "utf-8";
    }
    return NULL;
}
