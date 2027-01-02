// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// scan_policy.h on the desktop: which scans the board has on, from what the
// program asked for and what the profiles hold. While the board sets up a
// link of its own both scans are off, whatever was asked for. And the hold
// that link keeps: which news ends it, and which timer.
//
// From modules/btclassic:
//   cc -std=c11 -Wall -Wextra -Werror -Iesp-idf/btclassic
//      -o /tmp/test_scan_policy tests/test_scan_policy.c

#include <stdio.h>

#include "scan_policy.h"

static int failures;

static void check(btc_scan_in_t in, bool want_connectable, bool want_discoverable, const char *what) {
    bool c, d;
    btc_scan_wanted(&in, &c, &d);
    if (c != want_connectable || d != want_discoverable) {
        printf("FAIL: %s: connectable %d discoverable %d, wanted %d %d\n",
            what, c, d, want_connectable, want_discoverable);
        failures++;
    }
}

static void expect(bool got, bool want, const char *what) {
    if (got != want) {
        printf("FAIL: %s: %d, wanted %d\n", what, got, want);
        failures++;
    }
}

static void check_hold(void) {
    const uint8_t a[6] = {1, 2, 3, 4, 5, 6};
    const uint8_t b[6] = {1, 2, 3, 4, 5, 7};
    btc_link_hold_t h = {0};

    expect(btc_hold_end(&h, a), false, "ending a hold never taken");
    expect(btc_hold_expire(&h, 100), false, "a timer with no hold");

    expect(btc_hold_take(&h, a, 0, 100), true, "a call");
    expect(btc_hold_take(&h, b, 10, 100), false, "a second call while the first runs");
    expect(btc_hold_end(&h, b), false, "the second call refused");
    expect(h.on, true, "the first call's hold stays");
    expect(btc_hold_end(&h, a), true, "the first call over");
    expect(h.on, false, "no hold after it");

    expect(btc_hold_take(&h, a, 0, 100), true, "a call again");
    expect(btc_hold_end(&h, NULL), true, "the profile stopping");

    // A timer from the first call, late, after a newer hold was taken.
    btc_hold_take(&h, a, 0, 100);
    btc_hold_end(&h, a);
    expect(btc_hold_take(&h, b, 90, 100), true, "a call after the first");
    expect(btc_hold_expire(&h, 100), false, "the first call's timer");
    expect(h.on, true, "the newer hold stays");
    expect(btc_hold_expire(&h, 190), true, "the newer call's timer");
    expect(h.on, false, "no hold after its time");

    // The same device called again moves the time on.
    btc_hold_take(&h, a, 0, 100);
    expect(btc_hold_take(&h, a, 50, 100), true, "the same device again");
    expect(btc_hold_expire(&h, 100), false, "its old time");
    expect(btc_hold_expire(&h, 150), true, "its new time");
}

int main(void) {
    btc_scan_in_t defaults = {.discoverable = true, .connectable = true};
    check(defaults, true, true, "defaults");

    btc_scan_in_t linking = defaults;
    linking.linking = true;
    check(linking, false, false, "a link being set up, with the defaults");

    btc_scan_in_t quiet = {.discoverable = false, .connectable = false, .linking = true};
    check(quiet, false, false, "a link being set up, already quiet");

    btc_scan_in_t only_connectable = {.discoverable = false, .connectable = true};
    check(only_connectable, true, false, "connectable only");
    only_connectable.linking = true;
    check(only_connectable, false, false, "connectable only, linking");

    btc_scan_in_t hidden = defaults;
    hidden.hidden = true;
    check(hidden, false, false, "a profile stopping");

    btc_scan_in_t unlisted = defaults;
    unlisted.unlisted = true;
    check(unlisted, true, false, "a profile holding its one device");

    btc_scan_in_t not_discoverable = {.discoverable = true, .connectable = false};
    check(not_discoverable, false, false, "discoverable needs connectable");

    // When the hold ends the asked-for scans come back.
    linking.linking = false;
    check(linking, true, true, "after the link is up");

    check_hold();

    if (failures) {
        printf("%d failed\n", failures);
        return 1;
    }
    printf("scan policy: all passed\n");
    return 0;
}
