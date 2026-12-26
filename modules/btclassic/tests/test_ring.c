// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// The A2DP sink's ring, fed the way a phone feeds it: packets in bursts, read
// a block at a time at the output's pace, at each size AudioSink makes. Runs
// on the desktop.
//
// From modules/btclassic:
//   cc -std=c11 -Wall -Wextra -Werror -Iesp-idf/btclassic -Iesp-idf/btclassic/include
//      -o /tmp/test_ring tests/test_ring.c esp-idf/btclassic/ring.c

#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>

#include "ring.h"

#define MAX_FRAMES 48000u
#define BLOCK 256u              // frames a read takes
#define PACKET 2048u            // frames a packet carries at most
#define SECONDS 240u
#define ORDINARY_BURST_MS 81u   // what a phone's bursts usually swing the fill by
#define LARGEST_BURST_MS 110u   // the most they were seen to
#define PEAK_ABOVE_HALF 1728u   // how far above half full a burst carries the fill
#define FAST 3000u              // parts per million: far beyond any real clock
#define FASTEST 3500u           // near the most a frame a block can take out (3906)
#define FASTEST_BURST_MS 93u    // the burst it leaves room for on the smallest ring

// AudioSink makes 48 frames per ms of buffer_ms whatever the stream's rate.
static const uint32_t sizes[] = {48 * 250, 48 * 500, 48 * 1000};
static const uint32_t rates[] = {44100, 48000};

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))

static int16_t storage[MAX_FRAMES * 2];
static int16_t packet[PACKET * 2];
static int16_t block[BLOCK * 2];
static int failures;

#define CHECK(cond, ...) do { \
        if (!(cond)) { \
            printf("FAIL %s:%d: ", __func__, __LINE__); \
            printf(__VA_ARGS__); \
            printf("\n"); \
            failures++; \
        } \
} while (0)

typedef struct {
    btc_ring_t ring;
    uint32_t burst;             // frames the sender sends at a time
    int32_t ppm;                // how far its clock is from ours
    int64_t remainder;
    uint64_t played, next_burst;
    uint32_t high, low;         // the fill's extremes
    uint32_t consec, max_consec; // consecutive reads that adjusted a frame
} sim_t;

static void send(sim_t *s, uint32_t frames) {
    while (frames) {
        uint32_t n = frames > PACKET ? PACKET : frames;
        btc_ring_write(&s->ring, packet, n, 2);
        frames -= n;
    }
}

static void read_one(sim_t *s) {
    btc_ring_stats_t before, after;
    btc_ring_stats(&s->ring, &before);
    btc_ring_read(&s->ring, block, BLOCK, 2, 16129);
    s->played += BLOCK;
    btc_ring_stats(&s->ring, &after);
    if (after.dropped != before.dropped || after.repeated != before.repeated) {
        if (++s->consec > s->max_consec) {
            s->max_consec = s->consec;
        }
    } else {
        s->consec = 0;
    }
    if (after.buffered > s->high) {
        s->high = after.buffered;
    }
    if (after.buffered < s->low) {
        s->low = after.buffered;
    }
}

static void stream(sim_t *s, uint32_t rate, uint32_t seconds) {
    uint64_t end = s->played + (uint64_t)rate * seconds;
    while (s->played < end) {
        if (s->played >= s->next_burst) {
            int64_t scaled = (int64_t)s->burst * (1000000 + s->ppm) + s->remainder;
            send(s, (uint32_t)(scaled / 1000000));
            s->remainder = scaled % 1000000;
            s->next_burst += s->burst;
        }
        read_one(s);
    }
}

// Playing from half full, the fill swinging around it as it does on a board:
// the first burst comes once enough has been read for it to peak where a
// phone's do.
static void start(sim_t *s, uint32_t size, uint32_t burst, int32_t ppm) {
    btc_ring_init(&s->ring, storage, size, 2);
    s->burst = burst;
    s->ppm = ppm;
    s->remainder = 0;
    s->played = 0;
    s->next_burst = burst > PEAK_ABOVE_HALF ? burst - PEAK_ABOVE_HALF + BLOCK - 1 : 0;
    s->next_burst -= s->next_burst % BLOCK;
    send(s, size / 2);
    s->high = 0;
    s->low = size;
    s->consec = 0;
    s->max_consec = 0;
}

static btc_ring_stats_t stats(const sim_t *s) {
    btc_ring_stats_t st;
    btc_ring_stats(&s->ring, &st);
    return st;
}

// In whole reads, so each burst lands at the same point of the swing.
static uint32_t burst_frames(uint32_t rate, uint32_t ms) {
    return (rate * ms / 1000 + BLOCK - 1) / BLOCK * BLOCK;
}

// A fast start leaves the ring high once it is playing, and on a small ring
// the bursts alone reach as far. The clocks agree, so nothing needs correcting
// and no frame may be lost to them.
static void test_ordinary_bursts_drop_nothing(void) {
    static const struct { uint32_t size, high; } cases[] = {
        {48 * 250, 0},
        {48 * 500, 1000}, {48 * 500, 2000}, {48 * 500, 3000},
        {48 * 1000, 2000}, {48 * 1000, 4000}, {48 * 1000, 5000}, {48 * 1000, 6000},
    };
    for (size_t i = 0; i < COUNT(cases); i++) {
        static sim_t s;
        start(&s, cases[i].size, burst_frames(44100, ORDINARY_BURST_MS), 0);
        send(&s, cases[i].high);
        stream(&s, 44100, 60);
        btc_ring_stats_t st = stats(&s);
        CHECK(st.dropped == 0, "%u frames, %u high: dropped %u",
            (unsigned)cases[i].size, (unsigned)cases[i].high, (unsigned)st.dropped);
        CHECK(st.overruns == 0, "%u frames, %u high: overruns %u",
            (unsigned)cases[i].size, (unsigned)cases[i].high, (unsigned)st.overruns);
    }
}

// A phone's bursts swing the fill by 81 to 110 ms either side of where it
// sits, and on a 250 ms ring that swing alone crosses both trim edges. The
// clocks agree, so once the trim has found where the swing sits it leaves the
// bursts alone. Where a stream starts outside the edges it returns to half
// once, then makes no further corrections.
static void test_bursts_alone_are_never_trimmed(void) {
    static const uint32_t bursts[] = {ORDINARY_BURST_MS, LARGEST_BURST_MS};
    static const int32_t offsets[] = {-1024, 0, 1024};
    for (size_t i = 0; i < COUNT(sizes); i++) {
        for (size_t j = 0; j < COUNT(rates); j++) {
            for (size_t k = 0; k < COUNT(bursts); k++) {
                for (size_t m = 0; m < COUNT(offsets); m++) {
                    static sim_t s;
                    uint32_t burst = burst_frames(rates[j], bursts[k]);
                    start(&s, sizes[i], burst, 0);
                    if (offsets[m] > 0) {
                        send(&s, (uint32_t)offsets[m]);
                    } else {
                        s.next_burst += (uint32_t)-offsets[m];
                    }
                    stream(&s, rates[j], 35);
                    btc_ring_stats_t settled = stats(&s);
                    stream(&s, rates[j], 50);
                    btc_ring_stats_t st = stats(&s);
                    CHECK(st.dropped == settled.dropped && st.repeated == settled.repeated
                        && (offsets[m] != 0 || (st.dropped == 0 && st.repeated == 0))
                        && st.dropped + st.repeated < sizes[i] / 4
                        && st.overruns == 0 && st.underruns == 0,
                        "%u frames at %u Hz, %u ms bursts, offset %d: dropped %u (%u settling), "
                        "repeated %u (%u settling), overruns %u, underruns %u, fill %u to %u",
                        (unsigned)sizes[i], (unsigned)rates[j], (unsigned)bursts[k], (int)offsets[m],
                        (unsigned)st.dropped, (unsigned)settled.dropped, (unsigned)st.repeated,
                        (unsigned)settled.repeated, (unsigned)st.overruns, (unsigned)st.underruns,
                        (unsigned)s.low, (unsigned)s.high);
                }
            }
        }
    }
}

// A sender whose clock runs fast is held back with room left for its largest
// burst: an overrun loses a whole packet.
static void test_a_fast_sender_never_overruns(void) {
    static const uint32_t speeds[] = {FAST, FASTEST};
    static const uint32_t bursts[] = {LARGEST_BURST_MS, FASTEST_BURST_MS};
    for (size_t i = 0; i < COUNT(sizes); i++) {
        for (size_t j = 0; j < COUNT(rates); j++) {
            for (size_t k = 0; k < COUNT(speeds); k++) {
                static sim_t s;
                start(&s, sizes[i], burst_frames(rates[j], bursts[k]), (int32_t)speeds[k]);
                stream(&s, rates[j], SECONDS);
                btc_ring_stats_t st = stats(&s);
                CHECK(st.dropped > 0, "%u frames at %u Hz, +%u ppm: nothing dropped",
                    (unsigned)sizes[i], (unsigned)rates[j], (unsigned)speeds[k]);
                CHECK(st.overruns == 0, "%u frames at %u Hz, +%u ppm: overruns %u, fill reached %u",
                    (unsigned)sizes[i], (unsigned)rates[j], (unsigned)speeds[k],
                    (unsigned)st.overruns, (unsigned)s.high);
            }
        }
    }
}

// One whose clock runs slow is filled in, short of an underrun.
static void test_a_slow_sender_is_stretched(void) {
    for (size_t i = 0; i < COUNT(sizes); i++) {
        static sim_t s;
        start(&s, sizes[i], burst_frames(44100, LARGEST_BURST_MS), -(int32_t)FAST);
        stream(&s, 44100, SECONDS);
        btc_ring_stats_t st = stats(&s);
        CHECK(st.repeated > 0, "%u frames: nothing repeated", (unsigned)sizes[i]);
        CHECK(st.underruns == 0, "%u frames: underruns %u", (unsigned)sizes[i], (unsigned)st.underruns);
    }
}

// A call's ring is too small to spare any room: it trims an eighth above half.
static void test_a_small_ring_trims_at_an_eighth(void) {
    static const uint32_t small[] = {3200, 6400};
    for (size_t i = 0; i < COUNT(small); i++) {
        static sim_t s;
        start(&s, small[i], BLOCK, 0);
        send(&s, small[i] / 8 - 2 * BLOCK);
        stream(&s, 16000, 1);
        CHECK(stats(&s).dropped == 0, "%u frames: dropped below the edge", (unsigned)small[i]);
        send(&s, 3 * BLOCK);
        stream(&s, 16000, 1);
        CHECK(stats(&s).dropped > 0, "%u frames: nothing dropped above the edge", (unsigned)small[i]);
    }
}

// A source's ring is paced: the program writes whenever there's room and
// the stream reads at its own clock. Kept full, it rides out a stall in the
// writer as long as the ring, and never drops or repeats a frame.
static void test_a_paced_ring_rides_out_a_stalled_writer(void) {
    for (size_t i = 0; i < COUNT(sizes); i++) {
        static btc_ring_t r;
        btc_ring_init(&r, storage, sizes[i], 2);
        btc_ring_set_paced(&r, 2400);
        uint32_t read = 0, stall = sizes[i] - sizes[i] / 10, stalled = 0;
        for (int n = 0; n < 4000; n++) {
            // The writer tops the ring up between reads, except while it
            // stalls once for nine tenths of the ring.
            bool stalling = n >= 1000 && stalled < stall;
            if (!stalling) {
                for (;;) {
                    btc_ring_stats_t st;
                    btc_ring_stats(&r, &st);
                    uint32_t room = sizes[i] - st.buffered;
                    if (room == 0) {
                        break;
                    }
                    btc_ring_write(&r, packet, room < PACKET ? room : PACKET, 2);
                }
            }
            read += (uint32_t)btc_ring_read(&r, block, BLOCK, 2, 16129);
            if (stalling) {
                stalled += BLOCK;
            }
        }
        btc_ring_stats_t st;
        btc_ring_stats(&r, &st);
        CHECK(st.underruns == 0 && st.dropped == 0 && st.repeated == 0 && st.skipped == 0,
            "%u frames: underruns %u, dropped %u, repeated %u, skipped %u",
            (unsigned)sizes[i], (unsigned)st.underruns, (unsigned)st.dropped,
            (unsigned)st.repeated, (unsigned)st.skipped);
        CHECK(read == st.received - st.buffered, "%u frames: read %u of %u written",
            (unsigned)sizes[i], (unsigned)read, (unsigned)(st.received - st.buffered));
    }
}

// Run dry, a paced ring plays on once `resume` frames are back, not half the
// ring: the gap is as short as the writer's stall allows.
static void test_a_paced_ring_plays_on_from_its_resume_point(void) {
    static btc_ring_t r;
    btc_ring_init(&r, storage, 48 * 750, 2);
    btc_ring_set_paced(&r, 2400);
    btc_ring_write(&r, packet, BLOCK, 2);
    CHECK(btc_ring_read(&r, block, BLOCK, 2, 16129) == 0, "started before the resume point");
    btc_ring_write(&r, packet, 2400 - BLOCK, 2);
    CHECK(btc_ring_read(&r, block, BLOCK, 2, 16129) == BLOCK, "didn't start at the resume point");
    while (btc_ring_read(&r, block, BLOCK, 2, 16129) == BLOCK) {
    }
    btc_ring_stats_t st;
    btc_ring_stats(&r, &st);
    CHECK(st.underruns == 1, "underruns %u", (unsigned)st.underruns);
    btc_ring_write(&r, packet, 2400 - 1, 2);
    CHECK(btc_ring_read(&r, block, BLOCK, 2, 16129) == 0, "played on short of the resume point");
    btc_ring_write(&r, packet, 1, 2);
    CHECK(btc_ring_read(&r, block, BLOCK, 2, 16129) == BLOCK, "didn't play on at the resume point");
}

// A reader pause (a garbage collection or a flash erase) lets the sender pile
// up 150 to 250 ms of audio before the reader catches up. With clocks agreeing,
// that transient spike must not trigger a trim burst on a 24,000- or 48,000-
// frame ring, even when the ring is sitting above half (still under the edge).
static void test_reader_pauses_cause_no_burst(void) {
    static const struct { uint32_t size, rate, pause_ms, offset; } cases[] = {
        {48 * 500, 44100, 150, 0},
        {48 * 500, 44100, 176, 0},
        {48 * 500, 44100, 200, 0},
        {48 * 500, 44100, 176, 2500},   // Pico Plus 2 W: 176 ms erase on 24k ring
        {48 * 500, 48000, 150, 2500},
        {48 * 1000, 44100, 200, 0},
        {48 * 1000, 48000, 200, 0},
        {48 * 1000, 48000, 235, 8000},  // S31 Box: 235 ms GC on 48k ring sitting at ~32k
        {48 * 1000, 48000, 250, 8000},
    };
    for (size_t i = 0; i < COUNT(cases); i++) {
        static sim_t s;
        uint32_t rate = cases[i].rate;
        uint32_t burst = burst_frames(rate, ORDINARY_BURST_MS);
        start(&s, cases[i].size, burst, 0);
        // Start playback first so the offset isn't skipped at start-up.
        read_one(&s);
        if (cases[i].offset) {
            send(&s, cases[i].offset);
        }
        // Repeat the pause every 15 s over 90 s.
        for (int p = 0; p < 6; p++) {
            stream(&s, rate, 15);
            // Reader pauses: sender keeps sending during pause_ms.
            uint32_t pause_frames = (rate * cases[i].pause_ms / 1000 + BLOCK - 1) / BLOCK * BLOCK;
            uint64_t wake = s.played + pause_frames;
            while (s.next_burst <= wake) {
                send(&s, s.burst);
                s.next_burst += s.burst;
            }
            // Reader wakes and drains the backlog back into its output queue.
            while (s.played < wake) {
                read_one(&s);
            }
        }
        stream(&s, rate, 10);
        btc_ring_stats_t st = stats(&s);
        CHECK(st.overruns == 0 && st.underruns == 0
            && st.dropped == 0 && st.repeated == 0 && s.max_consec == 0,
            "%u frames at %u Hz, %u ms pause (offset %u): dropped %u, repeated %u, "
            "max_consec %u, overruns %u, underruns %u, fill %u..%u",
            (unsigned)cases[i].size, (unsigned)rate, (unsigned)cases[i].pause_ms,
            (unsigned)cases[i].offset, (unsigned)st.dropped, (unsigned)st.repeated,
            (unsigned)s.max_consec, (unsigned)st.overruns, (unsigned)st.underruns,
            (unsigned)s.low, (unsigned)s.high);
    }
}

// Real clock drift (+/-130 ppm and +/-1000 ppm) is tracked with the fill
// bounded and without bursts of consecutive corrected pulls.
static void test_real_drift_tracked_without_bursts(void) {
    static const uint32_t ring_sizes[] = {48 * 500, 48 * 1000};
    static const int32_t ppms[] = {130, -130, 1000, -1000};
    for (size_t i = 0; i < COUNT(ring_sizes); i++) {
        for (size_t j = 0; j < COUNT(ppms); j++) {
            static sim_t s;
            int32_t ppm = ppms[j];
            uint32_t rate = 48000;
            uint32_t secs = (ppm == 130 || ppm == -130) ? 3600u : 300u;
            start(&s, ring_sizes[i], burst_frames(rate, ORDINARY_BURST_MS), ppm);
            stream(&s, rate, secs);
            btc_ring_stats_t st = stats(&s);
            bool dir_ok = ppm > 0 ? (st.dropped > 0 && st.repeated == 0)
                                  : (st.repeated > 0 && st.dropped == 0);
            CHECK(dir_ok && st.overruns == 0 && st.underruns == 0
                && s.low > 0 && s.high < ring_sizes[i] && s.max_consec == 1,
                "%u frames, %+d ppm (%u s): dropped %u, repeated %u, max_consec %u, "
                "overruns %u, underruns %u, fill %u..%u",
                (unsigned)ring_sizes[i], (int)ppm, (unsigned)secs,
                (unsigned)st.dropped, (unsigned)st.repeated, (unsigned)s.max_consec,
                (unsigned)st.overruns, (unsigned)st.underruns,
                (unsigned)s.low, (unsigned)s.high);
        }
    }
}

// Once trimming starts it carries the level all the way back to target (half
// the ring), not just under the edge, and then stops completely.
static void test_trim_returns_to_target(void) {
    static const uint32_t ring_sizes[] = {48 * 500, 48 * 1000};
    for (size_t i = 0; i < COUNT(ring_sizes); i++) {
        uint32_t size = ring_sizes[i];
        uint32_t target = size / 2;
        uint32_t margin = size / 16;

        // Push above the upper edge (3/4 full + 1024) once running, clocks agreeing.
        static sim_t s;
        start(&s, size, BLOCK, 0);
        read_one(&s);
        send(&s, size / 4 + 1024);
        stream(&s, 48000, 240);
        btc_ring_stats_t after = stats(&s);
        stream(&s, 48000, 30);
        btc_ring_stats_t later = stats(&s);
        uint32_t diff = after.buffered > target ? after.buffered - target : target - after.buffered;
        CHECK(after.dropped > size / 4 && diff <= margin
            && later.dropped == after.dropped && later.repeated == after.repeated
            && s.max_consec <= 4,
            "%u frames high start: dropped %u -> %u, fill %u (target %u), max_consec %u",
            (unsigned)size, (unsigned)after.dropped, (unsigned)later.dropped,
            (unsigned)after.buffered, (unsigned)target, (unsigned)s.max_consec);

        // Pull below the lower edge (3/8 full - 1024), clocks agreeing.
        start(&s, size, BLOCK, 0);
        s.next_burst += size / 8 + 1024;
        stream(&s, 48000, 120);
        after = stats(&s);
        stream(&s, 48000, 30);
        later = stats(&s);
        diff = after.buffered > target ? after.buffered - target : target - after.buffered;
        CHECK(after.repeated > size / 8 && diff <= margin
            && later.dropped == after.dropped && later.repeated == after.repeated
            && s.max_consec <= 4,
            "%u frames low start: repeated %u -> %u, fill %u (target %u), max_consec %u",
            (unsigned)size, (unsigned)after.repeated, (unsigned)later.repeated,
            (unsigned)after.buffered, (unsigned)target, (unsigned)s.max_consec);
    }
}

// Active trimming on a -18 dBFS 600 Hz sine at 48 kHz produces no clicks (no
// hard single-frame step discontinuities) and conserves frames exactly.
static void test_trim_is_click_free_on_sine(void) {
    // One exact period of 600 Hz at 48 kHz (80 samples), amplitude 4125 (-18 dBFS).
    // Generated with round(4125 * sin(2 * pi * k / 80)), verified against the
    // second-order recurrence c2_q15 = round(2 * cos(2 * pi / 80) * 32768) = 65334.
    static const int16_t sine80[80] = {
           0,   324,   645,   963,  1275,  1579,  1873,  2155,
        2425,  2679,  2917,  3137,  3337,  3517,  3675,  3811,
        3923,  4011,  4074,  4112,  4125,  4112,  4074,  4011,
        3923,  3811,  3675,  3517,  3337,  3137,  2917,  2679,
        2425,  2155,  1873,  1579,  1275,   963,   645,   324,
           0,  -324,  -645,  -963, -1275, -1579, -1873, -2155,
       -2425, -2679, -2917, -3137, -3337, -3517, -3675, -3811,
       -3923, -4011, -4074, -4112, -4125, -4112, -4074, -4011,
       -3923, -3811, -3675, -3517, -3337, -3137, -2917, -2679,
       -2425, -2155, -1873, -1579, -1275,  -963,  -645,  -324,
    };
    static const int32_t ppms[] = {1000, -1000, 3000};
    const int32_t c2_q15 = 65334;
    for (size_t c = 0; c < COUNT(ppms); c++) {
        static btc_ring_t r;
        uint32_t size = 48 * 500;   // 24,000 frames
        btc_ring_init(&r, storage, size, 2);
        uint32_t in_phase = 0;
        int64_t rem = 0;
        uint64_t total_played = 0;
        int32_t prev2 = 0, prev1 = 0;
        uint64_t seen = 0;
        int32_t max_err = 0;
        uint32_t clicks = 0;

        // Prefill to half so reading starts immediately.
        for (uint32_t left = size / 2; left > 0; ) {
            uint32_t n = left > PACKET ? PACKET : left;
            for (uint32_t i = 0; i < n; i++) {
                int16_t v = sine80[in_phase++ % 80u];
                packet[i * 2] = v;
                packet[i * 2 + 1] = v;
            }
            btc_ring_write(&r, packet, n, 2);
            left -= n;
        }

        // Stream 180 s (long enough to cross the edge at +/-1000 ppm and trim
        // thousands of frames, including both trim start and trim stop).
        uint32_t pulls = (48000u * 180u) / BLOCK;
        for (uint32_t p = 0; p < pulls; p++) {
            int64_t scaled = (int64_t)BLOCK * (1000000 + ppms[c]) + rem;
            uint32_t n = (uint32_t)(scaled / 1000000);
            rem = scaled % 1000000;
            for (uint32_t i = 0; i < n; i++) {
                int16_t v = sine80[in_phase++ % 80u];
                packet[i * 2] = v;
                packet[i * 2 + 1] = v;
            }
            btc_ring_write(&r, packet, n, 2);
            size_t got = btc_ring_read(&r, block, BLOCK, 2, 16129);
            if (got > 0) {
                total_played += BLOCK;
                for (size_t i = 0; i < BLOCK; i++) {
                    int32_t v = block[i * 2];
                    if (seen >= 2) {
                        int32_t e = (int32_t)(((int64_t)(v + prev2) * 32768 - (int64_t)c2_q15 * prev1) >> 15);
                        if (e < 0) {
                            e = -e;
                        }
                        if (e > max_err) {
                            max_err = e;
                        }
                        if (e > 30) {
                            clicks++;
                        }
                    }
                    prev2 = prev1;
                    prev1 = v;
                    seen++;
                }
            }
        }
        btc_ring_stats_t st;
        btc_ring_stats(&r, &st);
        uint32_t adj = ppms[c] > 0 ? st.dropped : st.repeated;
        int64_t conserved = (int64_t)st.received - (int64_t)st.skipped
            - ((int64_t)total_played + (int64_t)st.dropped - (int64_t)st.repeated + (int64_t)st.buffered);
        CHECK(adj > 500 && st.overruns == 0 && st.underruns == 0
            && clicks == 0 && max_err <= 30 && conserved == 0,
            "%+d ppm sine: dropped %u, repeated %u, clicks %u, max_err %d, conserved %lld",
            (int)ppms[c], (unsigned)st.dropped, (unsigned)st.repeated,
            (unsigned)clicks, (int)max_err, (long long)conserved);
    }
}

// A short read (underrun) while resampling is active must still record the
// frames dropped or repeated before the ring ran dry, so frame conservation
// holds across underruns for both compressing and stretching.
static void test_underrun_mid_trim_conserves_frames(void) {
    static int16_t big[1024 * 2];
    const uint32_t size = 3200;     // target = 1600, slack = 400, edges 1200 / 2000
    for (int dir = -1; dir <= 1; dir += 2) {
        static btc_ring_t r;
        btc_ring_init(&r, storage, size, 2);
        uint64_t total_played = 0;

        // Prefill to target and read one block so playback starts cleanly.
        btc_ring_write(&r, packet, size / 2, 2);
        total_played += btc_ring_read(&r, block, BLOCK, 2, 16129);
        btc_ring_write(&r, packet, BLOCK, 2);

        // Move fill past the edge and run past the 2*size warm-up so trimming
        // is active in `dir`.
        if (dir > 0) {
            btc_ring_write(&r, packet, 800, 2);
        } else {
            for (int i = 0; i < 3; i++) {
                total_played += btc_ring_read(&r, block, BLOCK, 2, 16129);
            }
        }
        for (int i = 0; i < 32; i++) {
            total_played += btc_ring_read(&r, block, BLOCK, 2, 16129);
            btc_ring_write(&r, packet, BLOCK, 2);
        }

        // Stop writing and drain in BLOCK reads until ~700 frames remain, then
        // issue a 1024-frame read so it runs dry mid-trim after at least one
        // frame drop or repeat (base step is 1 frame per <= 683 frames).
        btc_ring_stats_t st;
        btc_ring_stats(&r, &st);
        while (st.buffered > 800) {
            total_played += btc_ring_read(&r, block, BLOCK, 2, 16129);
            btc_ring_stats(&r, &st);
        }
        btc_ring_stats_t before = st;
        size_t got = btc_ring_read(&r, big, 1024, 2, 16129);
        total_played += got;
        btc_ring_stats(&r, &st);

        int64_t conserved = (int64_t)st.received - (int64_t)st.skipped
            - ((int64_t)total_played + (int64_t)st.dropped - (int64_t)st.repeated + (int64_t)st.buffered);
        uint32_t delta = dir > 0 ? (st.dropped - before.dropped) : (st.repeated - before.repeated);
        CHECK(got < 1024 && st.underruns == before.underruns + 1
            && st.buffered == 0 && delta > 0 && conserved == 0,
            "dir %+d underrun (avail %u -> got %u): delta %u, underruns %u, "
            "buffered %u, conserved %lld",
            dir, (unsigned)before.buffered, (unsigned)got, (unsigned)delta,
            (unsigned)st.underruns, (unsigned)st.buffered, (long long)conserved);
    }
}

// Stretching a full-scale wave makes the curve between samples overshoot the
// 16-bit range. Played at half volume, those peaks fit, so they must come out
// taller than a clipped full-scale sample would at that volume.
static void test_trim_keeps_overshoot_at_low_volume(void) {
    static int16_t wave[BLOCK * 2];
    static const int16_t shape[4] = {-32768, 32767, 32767, -32768};
    for (uint32_t i = 0; i < BLOCK; i++) {
        wave[2 * i] = wave[2 * i + 1] = shape[i % 4];
    }
    const int32_t half = 16129 / 2;
    const uint32_t size = 3200;     // target = 1600, low edge 1200
    static btc_ring_t r;
    btc_ring_init(&r, storage, size, 2);
    for (int i = 0; i < 7; i++) {   // past half full, so it starts playing
        btc_ring_write(&r, wave, BLOCK, 2);
    }
    for (int i = 0; i < 3; i++) {
        btc_ring_read(&r, block, BLOCK, 2, half);
    }
    int32_t peak = 0;
    btc_ring_stats_t before, after;
    btc_ring_stats(&r, &before);
    for (int i = 0; i < 128; i++) {
        btc_ring_read(&r, block, BLOCK, 2, half);
        btc_ring_write(&r, wave, BLOCK, 2);
        for (uint32_t j = 0; j < BLOCK * 2; j++) {
            int32_t v = block[j] < 0 ? -(int32_t)block[j] : block[j];
            if (v > peak) {
                peak = v;
            }
        }
    }
    btc_ring_stats(&r, &after);
    int32_t clipped = 32767 * half / 16129;
    CHECK(after.repeated > before.repeated && peak > clipped,
        "repeated %u, peak %d at half volume, a clipped sample gives %d",
        (unsigned)(after.repeated - before.repeated), (int)peak, (int)clipped);
}

int main(void) {
    test_ordinary_bursts_drop_nothing();
    test_bursts_alone_are_never_trimmed();
    test_a_fast_sender_never_overruns();
    test_a_slow_sender_is_stretched();
    test_a_small_ring_trims_at_an_eighth();
    test_a_paced_ring_rides_out_a_stalled_writer();
    test_a_paced_ring_plays_on_from_its_resume_point();
    test_reader_pauses_cause_no_burst();
    test_real_drift_tracked_without_bursts();
    test_trim_returns_to_target();
    test_trim_is_click_free_on_sine();
    test_underrun_mid_trim_conserves_frames();
    test_trim_keeps_overshoot_at_low_volume();
    if (failures) {
        printf("%d failed\n", failures);
        return EXIT_FAILURE;
    }
    printf("ok\n");
    return EXIT_SUCCESS;
}
