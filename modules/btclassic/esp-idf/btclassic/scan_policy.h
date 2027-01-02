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
