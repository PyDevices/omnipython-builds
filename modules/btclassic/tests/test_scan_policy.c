// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// scan_policy.h on the desktop: which scans the board has on, from what the
// program asked for and what the profiles hold. While the board sets up a
// link of its own both scans are off, whatever was asked for.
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

    if (failures) {
        printf("%d failed\n", failures);
        return 1;
    }
    printf("scan policy: all passed\n");
    return 0;
}
