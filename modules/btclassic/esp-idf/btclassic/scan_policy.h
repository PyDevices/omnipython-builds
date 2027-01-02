// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// What the board's inquiry scan and page scan should be, from what the
// program asked for and what the profiles hold, and the hold a link keeps on
// them. A header on its own so the desktop can test it:
// tests/test_scan_policy.c.
//
// The ESP32-S31's Bluetooth controller can assert (olc_iscan.c, olc_pscan.c)
// while it pages a device with its inquiry and page scans on, so on that chip
// an outgoing AudioSource connection holds both scans off, from connect()
// until the board hears how the link to that address went, or the fallback
// time passes.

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

// ---- sending the scan mode ----

// One reading of what decides the scans.
typedef struct {
    bool on;            // the radio is on
    uint32_t change;    // moves with every change to what decides them
    btc_scan_in_t in;
} btc_scan_now_t;

typedef struct {
    btc_scan_now_t (*read)(void *ctx);    // takes and drops its own lock
    // Queues the scan mode; false if it couldn't. May block, so it is
    // called with no lock held.
    bool (*post)(void *ctx, bool connectable, bool discoverable);
    void *ctx;
} btc_scan_io_t;

// Post the scan mode the flags ask for, and again for as long as they changed
// while posting. Several tasks can do this at once: whoever posts last then
// looks again, so the last scan mode queued is the current one. True if that
// last post went out, or there was none to make.
static inline bool btc_scan_send(const btc_scan_io_t *io) {
    btc_scan_now_t now = io->read(io->ctx);
    while (now.on) {
        bool connectable, discoverable;
        btc_scan_wanted(&now.in, &connectable, &discoverable);
        bool sent = io->post(io->ctx, connectable, discoverable);
        btc_scan_now_t after = io->read(io->ctx);
        if (after.change == now.change) {
            return sent;
        }
        now = after;
    }
    return true;
}

// ---- the hold a link keeps ----

// Which device the board is calling, and when to give up waiting to hear how
// that went. The caller guards it; none of these blocks.
typedef struct {
    bool on;
    uint8_t addr[6];
    int64_t until_us;
    uint32_t call;      // the call that holds, counted from 1
    uint32_t calls;     // calls so far
    // Another address the board heard about while this hold ran.
    bool heard;
    uint8_t heard_addr[6];
} btc_link_hold_t;

// What one call did to the hold, so a call that fails can take it back.
typedef struct {
    uint32_t call;
    bool before_on;
    uint8_t before_addr[6];
    int64_t before_until_us;
    uint32_t before_call;
} btc_hold_claim_t;

// Hold for a call to `addr`, until `for_us` from now. The hold follows the
// latest call: one to another device takes it over.
static inline btc_hold_claim_t btc_hold_take(btc_link_hold_t *h, const uint8_t *addr,
    int64_t now_us, int64_t for_us) {
    btc_hold_claim_t claim = {
        .before_on = h->on,
        .before_until_us = h->until_us,
        .before_call = h->call,
    };
    memcpy(claim.before_addr, h->addr, sizeof(h->addr));
    claim.call = ++h->calls;
    h->on = true;
    h->heard = false;
    h->call = claim.call;
    memcpy(h->addr, addr, sizeof(h->addr));
    h->until_us = now_us + for_us;
    return claim;
}

// The call `claim` came from didn't go out: put the hold back as that call
// found it. Nothing to do if the hold has ended or a later call has it. True
// if the hold changed.
static inline bool btc_hold_undo(btc_link_hold_t *h, const btc_hold_claim_t *claim) {
    if (!h->on || h->call != claim->call) {
        return false;
    }
    // The earlier call's device may have answered meanwhile.
    bool answered = h->heard && memcmp(h->heard_addr, claim->before_addr, sizeof(h->addr)) == 0;
    h->on = claim->before_on && !answered;
    memcpy(h->addr, claim->before_addr, sizeof(h->addr));
    h->until_us = claim->before_until_us;
    h->call = claim->before_call;
    h->heard = false;
    return true;
}

// The link to `addr` is up or has failed, or with NULL every call is over.
// True if that ended the hold: news of another device leaves it.
static inline bool btc_hold_end(btc_link_hold_t *h, const uint8_t *addr) {
    if (!h->on) {
        return false;
    }
    if (addr != NULL && memcmp(h->addr, addr, sizeof(h->addr)) != 0) {
        h->heard = true;
        memcpy(h->heard_addr, addr, sizeof(h->addr));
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

// How long until the timer is next needed, or 0 if it isn't: the end of a
// hold, or else another try in `retry_us` at a scan mode that didn't go out.
static inline int64_t btc_hold_wake(const btc_link_hold_t *h, bool unsent, int64_t now_us,
    int64_t retry_us) {
    if (h->on) {
        return h->until_us > now_us ? h->until_us - now_us : 1;
    }
    return unsent ? retry_us : 0;
}
