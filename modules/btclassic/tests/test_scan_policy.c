// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// scan_policy.h on the desktop: which scans the board has on, from what the
// program asked for and what the profiles hold. While the board sets up a
// link of its own both scans are off, whatever was asked for. Then how the
// scan mode is sent while the flags change under it, and the hold a link
// keeps: which call has it, which news ends it, and which timer.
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

static void expect_num(int64_t got, int64_t want, const char *what) {
    if (got != want) {
        printf("FAIL: %s: %lld, wanted %lld\n", what, (long long)got, (long long)want);
        failures++;
    }
}

// A board for btc_scan_send: flags that another task can change while the
// scan mode is on its way.
typedef struct {
    btc_scan_now_t now;
    int posts;
    bool connectable, discoverable;   // the last mode posted
    int change_at;      // which post the other task gets in during, 0 for none
    bool other_links;   // what it does: a link starts, or ends
    int fail_at;        // which post can't be queued, 0 for none
} board_t;

static btc_scan_now_t board_read(void *ctx) {
    return ((board_t *)ctx)->now;
}

static bool board_post(void *ctx, bool connectable, bool discoverable) {
    board_t *b = ctx;
    b->posts++;
    if (b->posts == b->change_at) {
        b->now.in.linking = b->other_links;
        b->now.change++;
    }
    if (b->posts == b->fail_at) {
        return false;
    }
    b->connectable = connectable;
    b->discoverable = discoverable;
    return true;
}

static bool send(board_t *b) {
    const btc_scan_io_t io = {.read = board_read, .post = board_post, .ctx = b};
    return btc_scan_send(&io);
}

static void check_send(void) {
    const btc_scan_now_t defaults = {.on = true, .in = {.discoverable = true, .connectable = true}};

    board_t b = {.now = defaults};
    expect(send(&b), true, "a post");
    expect_num(b.posts, 1, "nothing changed: one post");
    expect(b.connectable && b.discoverable, true, "the defaults posted");

    b = (board_t){.now = defaults, .change_at = 1, .other_links = true};
    expect(send(&b), true, "a link starting during a post");
    expect_num(b.posts, 2, "posted again");
    expect(b.connectable || b.discoverable, false, "the last post has the scans off");

    b = (board_t){.now = defaults, .change_at = 1, .other_links = false};
    b.now.in.linking = true;
    expect(send(&b), true, "a link ending during a post");
    expect(b.connectable && b.discoverable, true, "the last post has the scans on");

    b = (board_t){.now = defaults, .fail_at = 1};
    expect(send(&b), false, "a post that can't be queued");

    b = (board_t){.now = defaults, .change_at = 1, .other_links = true, .fail_at = 2};
    expect(send(&b), false, "the last post can't be queued");

    b = (board_t){.now = defaults, .change_at = 1, .other_links = true, .fail_at = 1};
    expect(send(&b), true, "a stale post failed, the current one went");

    b = (board_t){.now = defaults};
    b.now.on = false;
    expect(send(&b), true, "the radio off");
    expect_num(b.posts, 0, "nothing posted with the radio off");
}

static const uint8_t A[6] = {1, 2, 3, 4, 5, 6};
static const uint8_t B[6] = {1, 2, 3, 4, 5, 7};

static void check_hold(void) {
    btc_link_hold_t h = {0};

    expect(btc_hold_end(&h, A), false, "ending a hold never taken");
    expect(btc_hold_expire(&h, 100), false, "a timer with no hold");

    btc_hold_take(&h, A, 0, 100);
    expect(h.on, true, "a call");
    expect(btc_hold_end(&h, A), true, "the call over");
    expect(h.on, false, "no hold after it");

    btc_hold_take(&h, A, 0, 100);
    expect(btc_hold_end(&h, NULL), true, "the profile stopping");

    // Calls that overlap: the hold follows the latest one.
    btc_hold_take(&h, A, 0, 100);
    btc_hold_take(&h, B, 10, 100);
    expect(btc_hold_end(&h, A), false, "the first call's result, the second under way");
    expect(h.on, true, "the second call keeps the scans off");
    expect(btc_hold_end(&h, B), true, "the second call's result");

    // A second call that fails gives the hold back to the first.
    btc_hold_take(&h, A, 0, 100);
    btc_hold_claim_t claim = btc_hold_take(&h, B, 10, 100);
    expect(btc_hold_undo(&h, &claim), true, "the second call didn't go out");
    expect(h.on, true, "the first call's hold stays");
    expect(btc_hold_expire(&h, 99), false, "before the first call's time");
    expect(btc_hold_end(&h, B), false, "news of the second device");
    expect(btc_hold_end(&h, A), true, "the first call's result");

    // So does a retry to the same device: the first call's time, too.
    btc_hold_take(&h, A, 0, 100);
    claim = btc_hold_take(&h, A, 50, 100);
    expect(btc_hold_undo(&h, &claim), true, "the retry didn't go out");
    expect(h.on, true, "the first call's hold stays after a retry");
    expect(btc_hold_expire(&h, 100), true, "at the first call's time");

    // A failed call with nothing before it leaves no hold.
    claim = btc_hold_take(&h, A, 0, 100);
    expect(btc_hold_undo(&h, &claim), true, "the only call didn't go out");
    expect(h.on, false, "no hold after it");
    expect(btc_hold_undo(&h, &claim), false, "undone twice");

    // The first device answered while the failing call had the hold.
    btc_hold_take(&h, A, 0, 100);
    claim = btc_hold_take(&h, B, 10, 100);
    btc_hold_end(&h, A);
    expect(btc_hold_undo(&h, &claim), true, "the second call fails after the first's result");
    expect(h.on, false, "nothing left to hold for");

    // A claim that a later call replaced takes nothing back.
    claim = btc_hold_take(&h, A, 0, 100);
    btc_hold_take(&h, B, 10, 100);
    expect(btc_hold_undo(&h, &claim), false, "an older claim");
    expect(h.on, true, "the later call's hold");
    btc_hold_end(&h, NULL);

    // A timer from the first call, late, after a newer hold was taken.
    btc_hold_take(&h, A, 0, 100);
    btc_hold_end(&h, A);
    btc_hold_take(&h, B, 90, 100);
    expect(btc_hold_expire(&h, 100), false, "the first call's timer");
    expect(h.on, true, "the newer hold stays");
    expect(btc_hold_expire(&h, 190), true, "the newer call's timer");
    expect(h.on, false, "no hold after its time");

    // The same device called again moves the time on.
    btc_hold_take(&h, A, 0, 100);
    btc_hold_take(&h, A, 50, 100);
    expect(btc_hold_expire(&h, 100), false, "its old time");
    expect(btc_hold_expire(&h, 150), true, "its new time");

    // What the timer is set for.
    expect_num(btc_hold_wake(&h, false, 200, 7), 0, "no hold, all sent: no timer");
    expect_num(btc_hold_wake(&h, true, 200, 7), 7, "no hold, scans unsent: try again");
    btc_hold_take(&h, A, 200, 100);
    expect_num(btc_hold_wake(&h, false, 240, 7), 60, "what is left of the hold");
    expect_num(btc_hold_wake(&h, true, 400, 7), 1, "a hold past its time: at once");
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

    check_send();
    check_hold();

    if (failures) {
        printf("%d failed\n", failures);
        return 1;
    }
    printf("scan policy: all passed\n");
    return 0;
}
