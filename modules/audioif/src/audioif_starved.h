// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Copyright (c) 2027 PyDevices
//
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define AUDIOIF_STARVED_RING_MAX (32)

// ESP32 I2S accounting. The caller holds the same lock for writer, reader
// and DMA events. The blocking write itself runs with the lock released.
typedef struct {
    uint32_t desc_us, byte_rate, frame_bytes;
    uint64_t halted_us, holes, said;
    int64_t last_sent_us;
    bool live, pending, settling, write_in_flight, hold_deferred;
    uint32_t wire, refill_wire, audio_end, audio_offset;
    uint8_t **ring;
    uint32_t ring_n, ring_bytes;
    uint32_t ring_done[AUDIOIF_STARVED_RING_MAX];
} audioif_starved_t;

// Count from the next write that starts, with one lap of refill allowance:
// an idle channel can leave the driver's free queue full, so the first
// writes after play or resume can skip a partly filled tail.
static inline void audioif_starved_reanchor(audioif_starved_t *s) {
    s->live = false;
    s->write_in_flight = false;
    s->refill_wire = s->wire;
    s->settling = true;
    s->pending = true;
}

static inline void audioif_starved_reset(audioif_starved_t *s) {
    s->said = 0;
    s->hold_deferred = false;
    s->holes = 0;
    s->halted_us = 0;
    audioif_starved_reanchor(s);
}

static inline void audioif_starved_open(audioif_starved_t *s,
    uint32_t desc_us, uint32_t byte_rate, uint32_t frame_bytes,
    uint8_t **ring, uint32_t count, uint32_t bytes) {
    audioif_starved_reset(s);
    s->desc_us = desc_us;
    s->byte_rate = byte_rate;
    s->frame_bytes = frame_bytes;
    s->last_sent_us = 0;
    // Buffer i starts i buffers from now, as if it finished a lap earlier.
    for (uint32_t i = 0; i < count; i++) {
        s->ring_done[i] = s->wire + (i + 1u) * bytes - count * bytes;
    }
    s->ring = ring;
    s->ring_bytes = bytes;
    s->ring_n = count;
}

// Inline into the IRAM callback. Keep the interrupt free of 64-bit division.
static inline __attribute__((always_inline)) void audioif_starved_sent(
    audioif_starved_t *s, const void *buf, uint32_t size, int64_t now) {
    s->wire += size;
    for (uint32_t i = 0; i < s->ring_n; i++) {
        if (s->ring[i] == buf) {
            s->ring_done[i] = s->wire;
            break;
        }
    }
    const int64_t last = s->last_sent_us;
    s->last_sent_us = now;
    const int64_t one = s->desc_us;
    if (s->live && last != 0 && one > 0 && now - last > 2 * one) {
        s->halted_us += (uint64_t)(now - last - one);
    }
}

static inline bool audioif_starved_write_begin(audioif_starved_t *s) {
    if (s->settling && s->wire - s->refill_wire >= s->ring_n * s->ring_bytes) {
        s->settling = false;
    }
    s->write_in_flight = true;
    return s->settling;
}

static inline void audioif_starved_note_write(audioif_starved_t *s,
    const void *buf, uint32_t offset, uint32_t written, bool settling) {
    for (uint32_t i = 0; i < s->ring_n; i++) {
        if (s->ring[i] != buf) {
            continue;
        }
        const uint32_t bytes = s->ring_bytes;
        // The buffer plays again one lap less itself after it finished.
        const uint32_t end = s->ring_done[i] + (s->ring_n - 1u) * bytes + offset;
        if (s->pending) {
            // Count from where the first audio lands on the wire.
            s->pending = false;
            s->live = true;
        } else if (s->live) {
            int32_t gap = (int32_t)(end - s->audio_end) - (int32_t)written;
            const uint32_t previous = s->audio_offset;
            if (gap > 0 && settling && previous > 0 && previous < bytes
                && offset % bytes == written % bytes) {
                // A write starting at zero left the old buffer's tail behind.
                gap -= (int32_t)(bytes - previous);
            }
            if (gap > 0) {
                s->holes += (uint64_t)gap;
            }
        } else {
            return;
        }
        s->audio_end = end;
        s->audio_offset = offset;
        return;
    }
}

// The wire past the written audio. `running` is whether the pump's loop is
// still going: a finished pump owes no more data, even before it freezes.
static inline uint32_t audioif_starved_past(const audioif_starved_t *s,
    bool running) {
    const int32_t past = (int32_t)(s->wire - s->audio_end);
    return past > 0 && running ? (uint32_t)past : 0;
}

// Fold the live gap once, as the count stops.
static inline void audioif_starved_end_count(audioif_starved_t *s,
    bool running) {
    s->live = false;
    s->holes += audioif_starved_past(s, running);
}

// The pump's loop ended. Its last write booked its gap, and the silence
// after the queued audio is idle.
static inline void audioif_starved_finish(audioif_starved_t *s) {
    s->live = false;
}

static inline void audioif_starved_write_end(audioif_starved_t *s,
    const void *buf, uint32_t offset, uint32_t written, bool settling,
    bool running) {
    if (s->write_in_flight) {
        if (written > 0) {
            audioif_starved_note_write(s, buf, offset, written, settling);
        }
        if (s->hold_deferred) {
            s->hold_deferred = false;
            audioif_starved_end_count(s, running);
        }
        s->write_in_flight = false;
    }
}

static inline void audioif_starved_hold(audioif_starved_t *s, bool running) {
    s->pending = false;
    if (s->live) {
        if (s->write_in_flight) {
            s->hold_deferred = true;
        } else {
            audioif_starved_end_count(s, running);
        }
    }
}

static inline void audioif_starved_resume(audioif_starved_t *s) {
    if (s->hold_deferred) {
        // The pause never took effect while the writer was blocked.
        s->hold_deferred = false;
    } else {
        // Only a write that starts after resume can set the new anchor.
        audioif_starved_reanchor(s);
    }
}

static inline uint64_t audioif_starved_count(audioif_starved_t *s,
    bool running) {
    uint64_t n = s->holes + (s->halted_us * s->byte_rate) / 1000000ULL;
    if (s->live && !s->write_in_flight) {
        n += audioif_starved_past(s, running);
    }
    if (s->frame_bytes > 1u) {
        n -= n % s->frame_bytes;
    }
    // A completed write can measure a smaller gap than the last read did.
    // A read after the wire passes a one-shot's last block, before the
    // pump's final pull comes back empty, keeps that end gap too.
    if (n < s->said) {
        n = s->said;
    }
    s->said = n;
    return n;
}
