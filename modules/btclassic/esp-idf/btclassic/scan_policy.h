// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// What the board's inquiry scan and page scan should be, from what the
// program asked for and what the profiles hold. A header on its own so the
// desktop can test it: tests/test_scan_policy.c.
//
// The ESP32-S31's Bluetooth controller can assert (olc_iscan.c, olc_pscan.c)
// while it pages a device with its inquiry and page scans on, so a link the
// board starts (an outgoing A2DP connection) holds both scans off until it is
// up or has failed.

#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef struct {
    bool discoverable;  // the program's setting
    bool connectable;   // the program's setting
    bool hidden;        // a profile is stopping: no new links at all
    bool unlisted;      // a profile holds its one device: out of searches
    bool linking;       // the board is setting up a link of its own
} btc_scan_in_t;

static inline void btc_scan_wanted(const btc_scan_in_t *in, bool *connectable, bool *discoverable) {
    bool c = in->connectable && !in->hidden && !in->linking;
    *connectable = c;
    *discoverable = c && in->discoverable && !in->unlisted;
}

// The hold a link the board starts keeps on its scans: which device it is
// calling, and when to give up waiting to hear how that went.
typedef struct {
    bool on;
    uint8_t addr[6];
    int64_t until_us;
} btc_link_hold_t;

// Hold for a call to `addr`, until `for_us` from now. A hold already on for
// another device stays as it is: that device is still the one being called,
// and Bluedroid drops or refuses a second call meanwhile. True if the hold
// was taken or renewed, so the caller's timer starts again.
static inline bool btc_hold_take(btc_link_hold_t *h, const uint8_t *addr, int64_t now_us, int64_t for_us) {
    if (h->on && memcmp(h->addr, addr, sizeof(h->addr)) != 0) {
        return false;
    }
    h->on = true;
    memcpy(h->addr, addr, sizeof(h->addr));
    h->until_us = now_us + for_us;
    return true;
}

// The call to `addr` is over, or every call with NULL. True if that ended
// the hold: news of another device leaves it.
static inline bool btc_hold_end(btc_link_hold_t *h, const uint8_t *addr) {
    if (!h->on || (addr != NULL && memcmp(h->addr, addr, sizeof(h->addr)) != 0)) {
        return false;
    }
    h->on = false;
    return true;
}

// The timer fired. True if that ended the hold: a timer left over from an
// earlier call, which fires before the newer hold's time, does not.
static inline bool btc_hold_expire(btc_link_hold_t *h, int64_t now_us) {
    if (!h->on || now_us < h->until_us) {
        return false;
    }
    h->on = false;
    return true;
}
