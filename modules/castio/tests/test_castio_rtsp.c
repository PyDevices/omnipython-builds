// SPDX-License-Identifier: MIT
// castio.Rtsp's RTSP session, RTP packing and queues, on a PC.
//
// From modules/castio:
//
//   cc -O2 -Wall -Werror -Wno-unused-function -DRTP_MAX=200 -Itests/host -I../.micropython-natmod/natmod/include -o test_castio_rtsp tests/test_castio_rtsp.c -lm
//   ./test_castio_rtsp PORT SECONDS
//
// modules/tsmux (castio_ext.h reads its header) and modules/.micropython-natmod
// (for module_api.h) are clones of tsmux and micropython-natmod at the commits
// `scripts/pins.py` names; castio.yml fetches them the same way.
//
// It compiles src/castio_rtsp.c itself, everything but the encoder task and
// the Python API, and serves tsmux's canned 160x96 stream (90 frames, a
// keyframe every 30) at 30 fps on PORT for SECONDS, then prints its counters
// as JSON. tests/check_castio_rtsp.py starts it and has ffmpeg play it.
// RTP_MAX=200 splits most frames into FU-A fragments, the part of RFC 6184 a
// small stream would otherwise never reach. Built with -DCASTIO_RTSP_PLANT,
// every fragment claims to start a NAL unit, and the check must fail.
//
// Beside the video it offers a 1 kHz tone at 16 kHz, 20 ms at a time, as a
// microphone would: the sound track. Built with -DCASTIO_RTSP_PLANT_AUDIO,
// the mu-law bits go out uninverted, and the check must fail.

#define NO_QSTR
#define CASTIO_HOST_TEST
#include "../src/castio_rtsp.c"

#include <math.h>
#include <signal.h>

#ifndef CANNED
#define CANNED "../tsmux/tests/canned_160x96.h264"
#endif

typedef struct {
    const uint8_t *p;
    uint32_t len;
    bool idr;
} au_t;

static uint8_t *canned;
static au_t aus[256];
static int n_aus;

static bool au_is_idr(const uint8_t *p, uint32_t len) {
    for (uint32_t i = 0; i + 3 < len; i++) {
        if (p[i] == 0 && p[i + 1] == 0 && p[i + 2] == 1 && (p[i + 3] & 31) == 5) {
            return true;
        }
    }
    return false;
}

// Split at the access-unit delimiters, dropping each, as the encoder writes none.
static void load_canned(const char *path) {
    FILE *f = fopen(path, "rb");
    if (f == NULL) {
        printf("can't open %s\n", path);
        exit(2);
    }
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    canned = malloc(n);
    if (fread(canned, 1, n, f) != (size_t)n) {
        exit(2);
    }
    fclose(f);
    static const uint8_t aud[] = { 0, 0, 0, 1, 9 };
    long starts[256];
    int ns = 0;
    for (long i = 0; i + 5 <= n && ns < 256; i++) {
        if (memcmp(canned + i, aud, 5) == 0) {
            starts[ns++] = i;
        }
    }
    for (int k = 0; k < ns; k++) {
        long s = starts[k] + 6;
        long e = k + 1 < ns ? starts[k + 1] : n;
        aus[n_aus].p = canned + s;
        aus[n_aus].len = e - s;
        aus[n_aus].idr = au_is_idr(canned + s, e - s);
        n_aus++;
    }
}

int main(int argc, char **argv) {
    if (argc < 3) {
        printf("usage: test_castio_rtsp PORT SECONDS\n");
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    load_canned(CANNED);
    castio_rtsp_obj_t *h = calloc(1, sizeof(*h));
    h->port = atoi(argv[1]);
    h->fps = 30;
    h->frame_us = 1000000 / 30;
    h->max_clients = 4;
    h->backlog = rtsp_backlog(2000000);
    h->ssrc = 0x12345678;
    h->ts_base = 1000;
    h->seq = 65000;               // wraps during the run
    h->a_div = 2;                 // 16 kHz in
    h->a_ssrc = 0x9abcdef0;
    h->a_ts_base = 4000000000u;   // wraps during the run
    h->a_seq = 65500;
    h->a_slots = calloc(RTSP_A_SLOTS, sizeof(rtsp_a_slot_t));
    h->ls = h->udp_rtp = h->udp_rtcp = -1;
    h->cl = calloc(h->max_clients, sizeof(rtsp_client_t));
    for (int i = 0; i < h->max_clients; i++) {
        h->cl[i].sock = -1;
        h->cl[i].q = malloc(RTSP_QUEUE);
    }
    const char *why = rtsp_listen(h);
    if (why) {
        printf("listen: %s\n", why);
        return 2;
    }
    h->t0 = rtsp_now_us();
    int64_t end = h->t0 + (int64_t)atoi(argv[2]) * 1000000;
    int64_t next = h->t0;
    int64_t next_a = h->t0 + 20000;
    uint32_t phase = 0;
    int16_t tone[320];
    int i = 0;
    printf("serving rtsp://127.0.0.1:%u/ (%d frames)\n", h->port, n_aus);
    fflush(stdout);
    while (rtsp_now_us() < end) {
        int64_t now = rtsp_now_us();
        if (now >= next) {
            next += h->frame_us;
            au_t *a = &aus[i++ % n_aus];
            rtsp_send_au(h, a->p, a->len, a->idr, rtsp_rtp_now(h, now));
            h->frames++;
        }
        if (now >= next_a) {
            next_a += 20000;
            for (int k = 0; k < 320; k++, phase++) {
                tone[k] = (int16_t)(12000 * sin(2 * M_PI * 1000 * phase / 16000.0));
            }
            rtsp_audio_put(h, tone, 320, now);
            rtsp_audio_send(h);
        }
        int64_t left = ((next < next_a ? next : next_a) - rtsp_now_us()) / 1000;
        rtsp_serve(h, left < 1 ? 1 : (left > 20 ? 20 : (int)left));
    }
    printf("{\"frames\": %u, \"requests\": %u, \"sessions\": %u, \"drops\": %u, \"audio_packets\": %u, \"audio_lost\": %u}\n",
        (unsigned)h->frames, (unsigned)h->requests, (unsigned)h->sessions, (unsigned)h->drops,
        (unsigned)h->a_packets, (unsigned)h->a_lost);
    rtsp_unlisten(h);
    return 0;
}
