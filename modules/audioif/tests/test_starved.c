// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Copyright (c) 2027 PyDevices
//
// A three-descriptor DMA ring, clocked by explicit completion events.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

#include "audioif_starved.h"

enum { DESCRIPTORS = 3, BYTES = 16, PERIOD_US = 1000, FRAME_BYTES = 4 };
static uint8_t buffers[DESCRIPTORS][BYTES];
static uint8_t *ring[] = { buffers[0], buffers[1], buffers[2] };

typedef struct {
    audioif_starved_t counter;
    int64_t now;
    unsigned next;
    bool running;    // the pump's loop is still going
} fixture_t;

static fixture_t start(void) {
    fixture_t f = {0};
    f.running = true;
    audioif_starved_open(&f.counter, PERIOD_US, 16000, FRAME_BYTES,
        ring, DESCRIPTORS, BYTES);
    return f;
}

static void sent_after(fixture_t *f, int64_t us) {
    f->now += us;
    audioif_starved_sent(&f->counter, ring[f->next], BYTES, f->now);
    f->next = (f->next + 1) % DESCRIPTORS;
}

static void send(fixture_t *f, unsigned count) {
    for (unsigned i = 0; i < count; i++) {
        sent_after(f, PERIOD_US);
    }
}

static void write_audio(fixture_t *f, unsigned buffer, uint32_t offset, uint32_t written) {
    const bool settling = audioif_starved_write_begin(&f->counter);
    audioif_starved_write_end(&f->counter, ring[buffer], offset, written, settling,
        f->running);
}

static void expect(fixture_t *f, const char *event, uint64_t bytes) {
    const uint64_t actual = audioif_starved_count(&f->counter, f->running);
    if (actual != bytes) {
        fprintf(stderr, "FAIL %s: expected %" PRIu64 " bytes, got %" PRIu64 "\n",
            event, bytes, actual);
        exit(EXIT_FAILURE);
    }
}

static void late_writer(void) {
    fixture_t f = start();
    send(&f, 3);
    expect(&f, "startup zeros", 0);
    write_audio(&f, 0, 12, 12);
    expect(&f, "first write anchors playback", 0);

    bool settling = audioif_starved_write_begin(&f.counter);
    send(&f, 1);
    expect(&f, "read during blocking write", 0);
    audioif_starved_write_end(&f.counter, ring[1], 4, 4, settling,
        f.running);
    expect(&f, "late write leaves a four-byte tail", 4);

    write_audio(&f, 1, 16, 12);
    send(&f, 2);
    write_audio(&f, 0, 4, 4);
    expect(&f, "one whole missed buffer", 20);

    // A pump park leaves the count live. DMA sends three more descriptors.
    send(&f, 3);
    expect(&f, "planted park while the wire runs", 64);
    settling = audioif_starved_write_begin(&f.counter);
    expect(&f, "read during recovery keeps the count monotonic", 64);
    audioif_starved_write_end(&f.counter, ring[0], 4, 4, settling,
        f.running);
    expect(&f, "writer books the park gap once", 64);
    write_audio(&f, 0, 8, 4);
    expect(&f, "contiguous writes after recovery", 64);
}

static void pause_and_stop(void) {
    fixture_t f = start();
    write_audio(&f, 0, 8, 8);
    send(&f, 1);
    audioif_starved_hold(&f.counter, f.running);
    send(&f, 3);
    expect(&f, "pause keeps the eight-byte gap", 8);

    audioif_starved_resume(&f.counter);
    send(&f, 1);
    write_audio(&f, 2, 8, 8);
    write_audio(&f, 0, 4, 4);
    expect(&f, "resume subtracts only the skipped tail", 8);
    send(&f, 1);
    write_audio(&f, 2, 4, 4);
    expect(&f, "resume still counts a whole missed buffer", 24);
    send(&f, 1);
    write_audio(&f, 0, 4, 4);
    expect(&f, "resume tail allowance expires after one lap", 36);

    audioif_starved_hold(&f.counter, f.running);
    send(&f, 6);
    audioif_starved_hold(&f.counter, f.running);
    expect(&f, "stop and repeated stop freeze the count", 36);
}

static void play_timeouts(void) {
    fixture_t f = start();
    bool settling = audioif_starved_write_begin(&f.counter);
    send(&f, 2);
    audioif_starved_write_end(&f.counter, NULL, 0, 0, settling,
        f.running);
    send(&f, 1);
    expect(&f, "first sink write times out with zero bytes", 0);
    write_audio(&f, 0, 12, 12);
    send(&f, 1);
    write_audio(&f, 1, 4, 4);
    expect(&f, "old performance before play retries", 4);

    settling = audioif_starved_write_begin(&f.counter);
    send(&f, 1);
    // play() requests a hold. Its join times out, so it hasn't reset the count.
    audioif_starved_hold(&f.counter, f.running);
    send(&f, 2);
    expect(&f, "play join timeout preserves the old count", 4);
    audioif_starved_write_end(&f.counter, ring[1], 8, 4, settling,
        f.running);
    expect(&f, "old writer still books its last gap", 52);
    send(&f, 2);
    expect(&f, "deferred hold freezes the final count", 52);

    audioif_starved_reset(&f.counter);
    expect(&f, "successful play retry resets the count", 0);
}

static void dma_halt(void) {
    fixture_t f = start();
    write_audio(&f, 2, 16, 48);
    send(&f, 1);
    sent_after(&f, 2 * PERIOD_US);
    expect(&f, "DMA gap at twice the descriptor period", 0);
    sent_after(&f, 2400);
    expect(&f, "DMA halt charges elapsed silence in whole frames", 20);
}

static void play_first_lap(void) {
    fixture_t f = start();
    send(&f, 3);
    // play() on an idle channel: the driver's free queue is full of zeros.
    audioif_starved_reset(&f.counter);
    send(&f, 1);
    write_audio(&f, 1, 8, 8);
    write_audio(&f, 2, 4, 4);
    expect(&f, "play subtracts the skipped tail", 0);
    send(&f, 1);
    write_audio(&f, 1, 4, 4);
    expect(&f, "play still counts a whole missed buffer", 16);
}

// A one-shot with a 16-byte underrun two writes before its end.
static fixture_t one_shot(void) {
    fixture_t f = start();
    send(&f, 3);
    write_audio(&f, 0, 16, 16);
    write_audio(&f, 1, 16, 16);
    send(&f, 3);
    write_audio(&f, 0, 16, 16);
    write_audio(&f, 1, 16, 16);
    expect(&f, "underrun before the end", 16);
    return f;
}

static void one_shot_end(void) {
    fixture_t f = one_shot();
    audioif_starved_finish(&f.counter);
    send(&f, 6);
    expect(&f, "finished pump freezes the count", 16);
    audioif_starved_hold(&f.counter, f.running);
    expect(&f, "stop after the end keeps the total", 16);

    // The loop ended but its task hasn't frozen the count yet.
    f = one_shot();
    f.running = false;
    send(&f, 6);
    expect(&f, "ended pump owes no more data", 16);
    audioif_starved_hold(&f.counter, f.running);
    audioif_starved_finish(&f.counter);
    expect(&f, "hold after the loop ends folds no idle silence", 16);

    // A read while the wire runs past the last block, before the pump's
    // final pull comes back empty, latches that tail.
    f = one_shot();
    send(&f, 3);
    expect(&f, "read before the final pull sees the end gap", 32);
    audioif_starved_finish(&f.counter);
    send(&f, 3);
    expect(&f, "the latched end gap stays after the freeze", 32);
}

int main(void) {
    late_writer();
    pause_and_stop();
    play_timeouts();
    dma_halt();
    play_first_lap();
    one_shot_end();
    puts("ESP32 I2S starved accounting: all cases passed");
    return EXIT_SUCCESS;
}
