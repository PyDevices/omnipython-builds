// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// The audio ring. See ring.h.

#include <string.h>

#include "ring.h"

static inline uint32_t load(const volatile uint32_t *p) {
    return __atomic_load_n(p, __ATOMIC_ACQUIRE);
}

static inline void store(volatile uint32_t *p, uint32_t v) {
    __atomic_store_n(p, v, __ATOMIC_RELEASE);
}

static inline uint16_t mag(int16_t v) {
    return v < 0 ? (uint16_t)(v == INT16_MIN ? 32767 : -v) : (uint16_t)v;
}

// The frames kept free above the trim's upper edge. A sender held at the edge
// rides it for most of each burst, so this leaves room for a 110 ms burst from
// a clock 0.3% fast, or half the ring's worth from one 0.1% fast. A phone's
// bursts measured 81 to 110 ms.
#define BURST_ROOM 4096u

// Smooth fractional resampling step sizes in Q16 frames (65536 = 1.0 frame):
// base is ~1465 ppm (1 frame per ~683 frames, ~2.5 cents, safely tracks up to
// +/-1000 ppm while keeping consecutive corrected pulls at 1); max is ~3906 ppm
// (1 frame per 256 frames), ramped up only if fill keeps moving past an edge.
#define TRIM_STEP_BASE 96u
#define TRIM_STEP_MAX  256u

// How full the ring gets before the reader starts trimming. A phone can
// start a stream faster than real time just after playing begins, which leaves
// the ring high, and its ordinary bursts then rise above that. An edge a quarter
// of the ring above half leaves them alone, though the clocks agree. A small
// ring can't spare that: the edge comes in to leave BURST_ROOM free, and no
// closer to half than an eighth of the ring.
static uint32_t upper_edge(uint32_t limit) {
    uint32_t near = limit / 2 + limit / 8;
    uint32_t edge = limit / 2 + limit / 4;
    if (limit < edge + BURST_ROOM) {
        edge = limit > BURST_ROOM ? limit - BURST_ROOM : 0;
    }
    return edge > near ? edge : near;
}

// A phone sends in bursts of 80 to 110 ms, and an unpumped reader can pause
// for 150 to 250 ms during a garbage collection or a flash erase. A running
// mean with a time constant of two ring lengths averages out several bursts
// and barely moves on a single pause, while still following genuine clock
// drift. Until the first window ends it reports half full: a sender can't
// drift far in that time.
static uint32_t level_of(btc_ring_t *r, uint32_t avail, size_t frames) {
    uint32_t tau = 2 * r->limit;
    if (tau == 0) {
        return 0;
    }
    // Midpoint fill across this read, so the estimate doesn't depend on block size.
    uint32_t mid = avail > frames / 2 ? avail - (uint32_t)(frames / 2) : 0;
    if (!r->have_level) {
        r->level_sum += (uint64_t)mid * (uint32_t)frames;
        r->level_frames += (uint32_t)frames;
        if (r->level_frames >= tau) {
            r->level_q = (r->level_sum << 16) / r->level_frames;
            r->have_level = true;
        }
        return r->limit / 2;
    }
    uint32_t step = (uint32_t)frames < tau ? (uint32_t)frames : tau;
    int64_t diff = ((int64_t)mid << 16) - (int64_t)r->level_q;
    r->level_q = (uint64_t)((int64_t)r->level_q + (diff * (int64_t)step) / (int64_t)tau);
    return (uint32_t)(r->level_q >> 16);
}

static void level_restart(btc_ring_t *r) {
    r->level_sum = 0;
    r->level_q = 0;
    r->level_frames = 0;
    r->have_level = false;
    r->trim_dir = 0;
    r->frac = 0;
    r->have_prev = false;
}

// Four-point cubic Hermite (Catmull-Rom) interpolation between y1 and y2 at
// fraction `frac` / 65536. Pure integer arithmetic, exact at frac == 0. The
// curve can overshoot the 16-bit range near a full-scale peak: the caller
// clips after applying the gain, so a peak played at low volume keeps its
// height.
static inline int32_t hermite(int32_t y0, int32_t y1, int32_t y2, int32_t y3, uint32_t frac) {
    int64_t t = (int64_t)(frac >> 1);   // Q15 (0..32767)
    int64_t a3 = -y0 + 3 * y1 - 3 * y2 + y3;
    int64_t a2 = 2 * y0 - 5 * y1 + 4 * y2 - y3;
    int64_t a1 = y2 - y0;
    int64_t acc = ((a3 * t) >> 15) + a2;
    acc = ((acc * t) >> 15) + a1;
    return (int32_t)(((acc * t + (1 << 15)) >> 16) + y1);
}

// A sample scaled by gain / 16129, clipped to 16 bits.
static inline int16_t scaled(int32_t v, int32_t gain) {
    int32_t x = (v * gain) / 16129;
    if (x > 32767) {
        return 32767;
    }
    if (x < -32768) {
        return -32768;
    }
    return (int16_t)x;
}

static inline uint32_t trim_step_for(const btc_ring_t *r, uint32_t level, uint32_t hi_edge, uint32_t lo_edge) {
    uint32_t span = 1;
    uint32_t beyond = 0;
    if (r->trim_dir > 0 && level > hi_edge) {
        uint32_t room = r->limit > hi_edge ? r->limit - hi_edge : 1;
        span = room / 4;
        beyond = level - hi_edge;
    } else if (r->trim_dir < 0 && level < lo_edge) {
        span = lo_edge / 4;
        beyond = lo_edge - level;
    } else {
        return TRIM_STEP_BASE;
    }
    if (span < 1) {
        span = 1;
    }
    if (beyond >= span) {
        return TRIM_STEP_MAX;
    }
    return TRIM_STEP_BASE + (uint32_t)((uint64_t)beyond * (TRIM_STEP_MAX - TRIM_STEP_BASE) / span);
}

void btc_ring_init(btc_ring_t *r, int16_t *buf, uint32_t capacity, uint8_t channels) {
    memset(r, 0, sizeof(*r));
    r->buf = buf;
    r->capacity = buf ? capacity : 0;
    r->limit = r->capacity;
    r->channels = channels == 1 ? 1 : 2;
}

void btc_ring_set_limit(btc_ring_t *r, uint32_t limit) {
    r->limit = limit < r->capacity ? limit : r->capacity;
    r->reset = true;
}

void btc_ring_set_paced(btc_ring_t *r, uint32_t resume) {
    r->resume = resume ? resume : 1;
}

void btc_ring_restart(btc_ring_t *r) {
    r->reset = true;
}

uint32_t btc_ring_write(btc_ring_t *r, const int16_t *in, uint32_t frames, uint8_t in_channels) {
    if (r->buf == NULL) {
        return 0;
    }
    if (r->peak_clear) {
        r->peak_l = 0;
        r->peak_r = 0;
        r->peak_clear = false;
    }
    uint32_t wp = r->write_pos;
    uint32_t used = wp - load(&r->read_pos);
    uint32_t space = used < r->limit ? r->limit - used : 0;
    uint32_t n = frames < space ? frames : space;
    uint32_t pl = r->peak_l, pr = r->peak_r;
    for (uint32_t i = 0; i < n; i++) {
        int16_t left = in[i * in_channels];
        int16_t right = in_channels == 2 ? in[i * 2 + 1] : left;
        uint32_t at = (wp + i) % r->capacity;
        if (r->channels == 2) {
            r->buf[at * 2] = left;
            r->buf[at * 2 + 1] = right;
        } else {
            r->buf[at] = left;
        }
        uint16_t ml = mag(left), mr = mag(right);
        if (ml > pl) {
            pl = ml;
        }
        if (mr > pr) {
            pr = mr;
        }
    }
    store(&r->write_pos, wp + n);
    r->peak_l = pl;
    r->peak_r = pr;
    r->received += n;
    if (n < frames) {
        r->overruns++;
    }
    return n;
}

size_t btc_ring_read(btc_ring_t *r, int16_t *dst, size_t frames, uint8_t out_channels, int32_t gain) {
    size_t width = out_channels == 1 ? 1 : 2;
    if (r->buf == NULL) {
        memset(dst, 0, frames * width * sizeof(int16_t));
        return 0;
    }
    if (r->reset) {
        r->reset = false;
        store(&r->read_pos, load(&r->write_pos));
        r->running = false;
        level_restart(r);
    }
    uint32_t rp = r->read_pos;
    uint32_t avail = load(&r->write_pos) - rp;
    uint32_t target = r->limit / 2;
    uint32_t slack = r->limit / 8;

    if (!r->running) {
        // A paced ring plays on from a little: its writer is waiting for
        // room and fills it far faster than it plays, so the rest follows
        // at once. Not from a frame or two, though, or a writer that only
        // just keeps up would come out as a buzz of tiny fragments.
        uint32_t start = r->resume ? (r->resume < r->limit ? r->resume : r->limit) : target;
        if (avail < start) {
            memset(dst, 0, frames * width * sizeof(int16_t));
            return 0;
        }
        r->running = true;
        // Play from the fill point. A reader that came late while the ring
        // refilled (a stream that starts as the program decodes a cover)
        // finds it well above, and at one frame a read the excess takes
        // minutes to drain; meanwhile any short stall overflows the ring and
        // loses packets. Skipping the oldest costs the first moment of the
        // stream, once. Only here: in steady state a program that keeps a
        // deep output queue reads its backlog back after a stall, and a skip
        // then would throw away audio about to play. A paced ring never
        // skips: its writer only ever adds what fits.
        if (r->resume == 0 && avail > target + slack) {
            uint32_t skip = avail - target;
            rp += skip;
            avail = target;
            r->skipped += skip;
        }
        level_restart(r);
    }

    // Smoothly resample slightly faster or slower when the mean fill drifts
    // past an edge, carrying on until it returns to half full. A paced ring's
    // writer follows the reader's clock, so it never drifts.
    bool want_stop = false;
    uint32_t step_frac = TRIM_STEP_BASE;
    if (r->resume == 0) {
        uint32_t level = level_of(r, avail, frames);
        uint32_t hi_edge = upper_edge(r->limit);
        uint32_t lo_edge = target - slack;
        if (r->trim_dir == 0) {
            if (r->have_level) {
                if (level > hi_edge) {
                    r->trim_dir = 1;
                } else if (level < lo_edge) {
                    r->trim_dir = -1;
                }
            }
        } else if (r->trim_dir > 0) {
            if (level <= target) {
                want_stop = true;
            }
        } else {
            if (level >= target) {
                want_stop = true;
            }
        }
        if (want_stop && r->frac == 0) {
            r->trim_dir = 0;
        }
        if (r->trim_dir != 0) {
            step_frac = trim_step_for(r, level, hi_edge, lo_edge);
        }
    }

    uint8_t ch = r->channels;
    uint32_t cap = r->capacity;
    size_t out = 0;
    uint32_t idx = 0;
    uint32_t dropped_now = 0;
    uint32_t repeated_now = 0;

    if (r->trim_dir == 0 && r->frac == 0) {
        // Exact 1:1 passthrough when no clock correction is active.
        size_t from_ring = frames <= avail ? frames : avail;
        for (size_t i = 0; i < from_ring; i++) {
            const int16_t *src = &r->buf[((rp + i) % cap) * ch];
            int16_t *o = &dst[i * width];
            o[0] = (int16_t)(((int32_t)src[0] * gain) / 16129);
            if (width == 2) {
                o[1] = (int16_t)(((int32_t)src[ch - 1] * gain) / 16129);
            }
        }
        if (from_ring > 0) {
            const int16_t *last = &r->buf[((rp + from_ring - 1) % cap) * ch];
            r->prev[0] = last[0];
            r->prev[1] = last[ch - 1];
            r->have_prev = true;
        }
        out = from_ring;
        idx = (uint32_t)from_ring;
    } else {
        for (; out < frames && idx < avail; out++) {
            const int16_t *s1 = &r->buf[((rp + idx) % cap) * ch];
            int16_t cur_l = s1[0];
            int16_t cur_r = s1[ch - 1];
            if (!r->have_prev) {
                r->prev[0] = cur_l;
                r->prev[1] = cur_r;
                r->have_prev = true;
            }
            int32_t val_l, val_r;
            if (r->frac == 0) {
                val_l = cur_l;
                val_r = cur_r;
            } else {
                const int16_t *s2 = (idx + 1 < avail)
                    ? &r->buf[((rp + idx + 1) % cap) * ch] : s1;
                const int16_t *s3 = (idx + 2 < avail)
                    ? &r->buf[((rp + idx + 2) % cap) * ch] : s2;
                val_l = hermite(r->prev[0], cur_l, s2[0], s3[0], r->frac);
                val_r = (width == 2 && ch == 2)
                    ? hermite(r->prev[1], cur_r, s2[1], s3[1], r->frac) : val_l;
            }
            int16_t *o = &dst[out * width];
            o[0] = scaled(val_l, gain);
            if (width == 2) {
                o[1] = scaled(val_r, gain);
            }

            uint32_t adv = 1;
            if (r->trim_dir > 0) {
                uint32_t next = r->frac + 65536u + step_frac;
                adv = next >> 16;
                uint32_t new_frac = next & 0xffffu;
                if (adv == 2) {
                    if (idx + 2 <= avail) {
                        dropped_now++;
                        if (want_stop) {
                            new_frac = 0;
                            r->trim_dir = 0;
                        }
                    } else {
                        adv = 1;
                        new_frac = 0;
                    }
                }
                r->frac = new_frac;
            } else if (r->trim_dir < 0) {
                if (want_stop && r->frac > 0 && r->frac <= step_frac) {
                    adv = 1;
                    r->frac = 0;
                    r->trim_dir = 0;
                } else {
                    uint32_t next = r->frac + (65536u - step_frac);
                    adv = next >> 16;
                    r->frac = next & 0xffffu;
                    if (adv == 0) {
                        repeated_now++;
                    }
                    if (want_stop && r->frac == 0) {
                        r->trim_dir = 0;
                    }
                }
            }

            if (adv == 1) {
                r->prev[0] = cur_l;
                r->prev[1] = cur_r;
                idx += 1;
            } else if (adv == 2) {
                const int16_t *skipped = &r->buf[((rp + idx + 1) % cap) * ch];
                r->prev[0] = skipped[0];
                r->prev[1] = skipped[ch - 1];
                idx += 2;
            }
        }
    }
    store(&r->read_pos, rp + idx);
    r->dropped += dropped_now;
    r->repeated += repeated_now;

    if (out < frames) {
        r->underruns++;
        memset(&dst[out * width], 0, (frames - out) * width * sizeof(int16_t));
        r->running = false;  // ran dry: refill before playing on
        level_restart(r);
    }
    return out;
}

void btc_ring_stats(const btc_ring_t *r, btc_ring_stats_t *out) {
    out->buffered = load(&r->write_pos) - load(&r->read_pos);
    out->capacity = r->capacity;
    out->received = r->received;
    out->underruns = r->underruns;
    out->overruns = r->overruns;
    out->dropped = r->dropped;
    out->repeated = r->repeated;
    out->skipped = r->skipped;
}

void btc_ring_levels(btc_ring_t *r, uint16_t *left, uint16_t *right) {
    *left = (uint16_t)r->peak_l;
    *right = (uint16_t)r->peak_r;
    r->peak_clear = true;
}
