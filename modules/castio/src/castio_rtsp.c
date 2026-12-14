// SPDX-License-Identifier: MIT
// castio.Rtsp: an RTSP server for a camera or a framebuffer, as a FreeRTOS
// task on core 0.
//
//   rtsp = castio.Rtsp(1280, 720, fps=25)
//   rtsp.start()                 # serving rtsp://<board>:8554/
//   buf = rtsp.buffer()          # the next frame to fill, or None while busy
//   camera.capture_scaled(buf, 1280, 720); rtsp.offer()
//   rtsp.offer(framebuffer)      # or copy a frame you drew
//
// The task encodes the newest frame (h264enc), packs each access unit into
// RTP as RFC 6184 says (single NAL unit packets, FU-A for the big ones) and
// queues the packets for each viewer that is playing. Viewers take RTP over
// UDP or interleaved in their RTSP connection, which is what gets through a
// firewall. Each viewer has its own queue: one that falls behind loses whole
// frames up to the next keyframe, and the others never notice.
//
// Every viewer shares the one encode, so they share the RTP sequence and
// timestamps too: RTP-Info at PLAY tells each where it joins. A viewer that
// starts playing, or has lost a frame, gets a keyframe at once.

#include <errno.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <strings.h>
#include "py/runtime.h"
#include "py/objstr.h"
#ifndef CASTIO_HOST_TEST
#include "py/objarray.h"
#endif

#ifndef NO_QSTR
#include <sys/time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_random.h"
#include "lwip/sockets.h"
#endif

#include "castio_ext.h"

#define RTSP_MAX_CLIENTS 8
#define RTSP_REQ 2048         // one request, its headers and any body
#define RTSP_RESP 1536        // one response, the SDP included
#define RTSP_QUEUE (512 * 1024)   // per viewer, in PSRAM: a 1080p keyframe and change
#ifndef RTP_MAX
#define RTP_MAX 1400          // RTP payload bytes, under any Wi-Fi MTU
#endif
#define RTP_UDP_BASE 6970     // our RTP port over UDP, and RTCP on the next
#define RTSP_TIMEOUT_S 60     // a viewer silent this long is gone
#define RTSP_SR_US 2000000    // an RTCP sender report this often
#define RTSP_A_PKT 160        // samples in a sound packet: 20 ms at 8 kHz
#define RTSP_A_SLOTS 50       // sound packets waiting for the task: a second

typedef struct {
    int sock;                 // the RTSP connection, -1 when the slot is free
    uint32_t ip;
    char req[RTSP_REQ];
    int req_len;
    char resp[RTSP_RESP];     // a response still to send
    int resp_len, resp_pos;
    bool close_after;         // TEARDOWN: close once the response is out
    // the transport SETUP chose
    bool setup, tcp, playing;
    uint8_t ch_rtp, ch_rtcp;  // interleaved channels
    uint16_t port_rtp, port_rtcp;   // the viewer's UDP ports
    uint32_t session;
    // what's queued for it: records of '$', channel, length (2), packet --
    // exactly the interleaved wire format, which UDP viewers unwrap
    uint8_t *q;
    uint32_t q_head, q_tail, q_used;
    bool synced;              // has had a keyframe since PLAY or a loss
    int64_t last_seen, last_sr;
    uint32_t packets, octets, drops;
    // which tracks SETUP chose, and the sound track's own channels or ports
    bool v_setup, a_setup;
    uint8_t a_ch_rtp, a_ch_rtcp;
    uint16_t a_port_rtp, a_port_rtcp;
    uint32_t a_packets, a_octets;
    int64_t a_last_sr;
} rtsp_client_t;

// A sound packet waiting for the task: its RTP time and 20 ms of mu-law.
typedef struct {
    uint32_t ts;
    uint8_t ulaw[RTSP_A_PKT];
} rtsp_a_slot_t;

typedef struct _castio_rtsp_obj_t {
    mp_obj_base_t base;
    const h264enc_api_t *enc_api;
    h264enc_session_t *enc;
    uint16_t w, h;
    uint16_t port;
    uint8_t max_clients;
    uint32_t fps, frame_us;
    // the two frame buffers: the task encodes front, offer() fills back
    uint8_t *front, *back;
    uint32_t frame_bytes;
    bool yuv;                   // the buffers hold the encoder's own YUV420
    uint32_t backlog;           // bytes a viewer may have waiting and still take a frame
    volatile bool want, fresh, lent;
    // the stream every viewer shares
    uint32_t ssrc, ts_base;
    uint16_t seq;
    int64_t t0;
    uint8_t sps[64], pps[32];
    uint8_t sps_len, pps_len;
    bool idr_wanted;
    int64_t last_idr_req;
    // sockets
    int ls, udp_rtp, udp_rtcp;
    rtsp_client_t *cl;        // max_clients of them, in PSRAM
    uint8_t pkt[4 + 12 + 2 + RTP_MAX];   // the packet being built, framed
    TaskHandle_t task;
    volatile bool running;
    volatile uint32_t frames, offers, enc_us, ppa_us, requests, drops, sessions;
    volatile int udp_errno;     // the last error a UDP send gave
    // sound: G.711 mu-law at 8 kHz in its own RTP stream. offer_audio()
    // fills slots, the task sends them: one writer, one reader.
    uint8_t a_div;              // the offered rate / 8000; 0: no sound track
    uint32_t a_ssrc, a_ts_base;
    uint16_t a_seq;
    rtsp_a_slot_t *a_slots;     // RTSP_A_SLOTS of them
    volatile uint32_t a_head, a_tail;
    rtsp_a_slot_t a_stage;      // the packet being filled
    uint32_t a_staged, a_next_ts;   // samples in it; RTP time of the next sample
    int32_t a_acc;
    uint8_t a_accn;             // samples summed toward the next 8 kHz one
    volatile uint32_t a_packets, a_lost;
} castio_rtsp_obj_t;

static int64_t rtsp_now_us(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000000 + tv.tv_usec;
}

// The 90 kHz RTP clock, from the task's own start.
static uint32_t rtsp_rtp_now(castio_rtsp_obj_t *h, int64_t now_us) {
    return h->ts_base + (uint32_t)(((now_us - h->t0) * 9) / 100);
}

// --- base64, for sprop-parameter-sets -------------------------------------------

static int rtsp_b64(const uint8_t *in, int n, char *out) {
    static const char tab[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    int k = 0;
    for (int i = 0; i < n; i += 3) {
        uint32_t v = in[i] << 16 | (i + 1 < n ? in[i + 1] << 8 : 0) | (i + 2 < n ? in[i + 2] : 0);
        out[k++] = tab[(v >> 18) & 63];
        out[k++] = tab[(v >> 12) & 63];
        out[k++] = i + 1 < n ? tab[(v >> 6) & 63] : '=';
        out[k++] = i + 2 < n ? tab[v & 63] : '=';
    }
    out[k] = 0;
    return k;
}

// --- each viewer's queue ----------------------------------------------------------

static void rtsp_q_put(rtsp_client_t *c, const uint8_t *p, uint32_t n) {
    uint32_t first = RTSP_QUEUE - c->q_head;
    if (first > n) {
        first = n;
    }
    memcpy(c->q + c->q_head, p, first);
    memcpy(c->q, p + first, n - first);
    c->q_head = (c->q_head + n) % RTSP_QUEUE;
    c->q_used += n;
}

static void rtsp_q_get(rtsp_client_t *c, uint32_t off, uint8_t *p, uint32_t n) {
    uint32_t at = (c->q_tail + off) % RTSP_QUEUE;
    uint32_t first = RTSP_QUEUE - at;
    if (first > n) {
        first = n;
    }
    memcpy(p, c->q + at, first);
    memcpy(p + first, c->q, n - first);
}

static void rtsp_q_drop(rtsp_client_t *c, uint32_t n) {
    c->q_tail = (c->q_tail + n) % RTSP_QUEUE;
    c->q_used -= n;
}

// --- RTP --------------------------------------------------------------------------

// The NAL units of an Annex B access unit: calls fn for each, start codes off.
typedef void rtsp_nal_fn(castio_rtsp_obj_t *h, const uint8_t *nal, uint32_t len, bool last, void *arg);

static void rtsp_each_nal(castio_rtsp_obj_t *h, const uint8_t *au, uint32_t len, rtsp_nal_fn *fn, void *arg) {
    uint32_t i = 0, start = 0;
    bool have = false;
    while (i + 3 <= len) {
        if (au[i] == 0 && au[i + 1] == 0 && au[i + 2] == 1) {
            if (have) {
                uint32_t end = i;
                while (end > start && au[end - 1] == 0) {
                    end--;            // a four-byte start code's leading zero
                }
                if (end > start) {
                    fn(h, au + start, end - start, false, arg);
                }
            }
            i += 3;
            start = i;
            have = true;
        } else {
            i++;
        }
    }
    if (have && len > start) {
        fn(h, au + start, len - start, true, arg);
    }
}

// How many bytes an access unit takes in a queue, framing included.
static void rtsp_count_nal(castio_rtsp_obj_t *h, const uint8_t *nal, uint32_t len, bool last, void *arg) {
    (void)h;
    (void)last;
    uint32_t *total = arg;
    uint32_t pkts = len <= RTP_MAX ? 1 : (len - 1 + RTP_MAX - 2 - 1) / (RTP_MAX - 2);
    *total += len + pkts * (4 + 12 + 2);
}

// The parameter sets, kept for the SDP.
static void rtsp_keep_ps(castio_rtsp_obj_t *h, const uint8_t *nal, uint32_t len, bool last, void *arg) {
    (void)last;
    (void)arg;
    int type = nal[0] & 31;
    if (type == 7 && len <= sizeof(h->sps)) {
        memcpy(h->sps, nal, len);
        h->sps_len = len;
    } else if (type == 8 && len <= sizeof(h->pps)) {
        memcpy(h->pps, nal, len);
        h->pps_len = len;
    }
}

typedef struct {
    uint32_t ts;
    bool take[RTSP_MAX_CLIENTS];
} rtsp_au_t;

// Queues h->pkt (payload of n bytes after the RTP header) for every viewer
// taking this access unit.
static void rtsp_emit(castio_rtsp_obj_t *h, rtsp_au_t *a, uint32_t n, bool marker) {
    uint8_t *p = h->pkt;
    uint32_t len = 12 + n;
    p[0] = '$';
    p[2] = len >> 8;
    p[3] = len & 255;
    uint8_t *r = p + 4;
    r[0] = 0x80;
    r[1] = (marker ? 0x80 : 0) | 96;
    r[2] = h->seq >> 8;
    r[3] = h->seq & 255;
    r[4] = a->ts >> 24;
    r[5] = a->ts >> 16;
    r[6] = a->ts >> 8;
    r[7] = a->ts;
    r[8] = h->ssrc >> 24;
    r[9] = h->ssrc >> 16;
    r[10] = h->ssrc >> 8;
    r[11] = h->ssrc;
    h->seq++;
    for (int i = 0; i < h->max_clients; i++) {
        if (a->take[i]) {
            rtsp_client_t *c = &h->cl[i];
            p[1] = c->ch_rtp;
            rtsp_q_put(c, p, 4 + len);
            c->packets++;
            c->octets += n;
        }
    }
}

static void rtsp_pack_nal(castio_rtsp_obj_t *h, const uint8_t *nal, uint32_t len, bool last, void *arg) {
    rtsp_au_t *a = arg;
    uint8_t *pl = h->pkt + 4 + 12;
    if (len <= RTP_MAX) {
        // a single NAL unit packet
        memcpy(pl, nal, len);
        rtsp_emit(h, a, len, last);
        return;
    }
    // FU-A: the NAL header's bits split between an indicator and a header
    uint8_t ind = (nal[0] & 0xe0) | 28, type = nal[0] & 31;
    uint32_t pos = 1;
    while (pos < len) {
        uint32_t n = len - pos;
        if (n > RTP_MAX - 2) {
            n = RTP_MAX - 2;
        }
        bool end = pos + n == len;
        pl[0] = ind;
        pl[1] = (pos == 1 ? 0x80 : 0) | (end ? 0x40 : 0) | type;
        #ifdef CASTIO_RTSP_PLANT
        pl[1] |= 0x80;        // the PC test's planted fault: every fragment claims to start a NAL unit
        #endif
        memcpy(pl + 2, nal + pos, n);
        rtsp_emit(h, a, n + 2, last && end);
        pos += n;
    }
}

// --- sound -----------------------------------------------------------------------

// G.711 mu-law, as every RTP viewer decodes payload type 0.
static uint8_t rtsp_ulaw(int s) {
    int sign = 0;
    if (s < 0) {
        sign = 0x80;
        s = -s;
    }
    if (s > 32635) {
        s = 32635;
    }
    s += 0x84;
    int e = 7;
    for (int m = 0x4000; (s & m) == 0 && e > 0; m >>= 1) {
        e--;
    }
    int code = sign | (e << 4) | ((s >> (e + 3)) & 0x0f);
    #ifdef CASTIO_RTSP_PLANT_AUDIO
    return code;              // planted fault: the bits go out uninverted
    #else
    return ~code & 0xff;
    #endif
}

// The 8 kHz RTP clock of the sound track, from the task's start.
static uint32_t rtsp_a_now(castio_rtsp_obj_t *h, int64_t now_us) {
    return h->a_ts_base + (uint32_t)(((now_us - h->t0) * 8) / 1000);
}

// Takes n 16-bit samples at a_div * 8 kHz that ended at now_us: averages
// each a_div of them to one 8 kHz sample, encodes it, and queues each full
// 20 ms packet for the task. Their RTP time follows the samples, and jumps
// to the clock's only when the two drift 100 ms apart. Returns how many
// samples it took; the rest didn't fit.
static uint32_t rtsp_audio_put(castio_rtsp_obj_t *h, const int16_t *pcm, uint32_t n, int64_t now_us) {
    uint32_t out = (h->a_accn + n) / h->a_div;
    uint32_t start = rtsp_a_now(h, now_us) - out - h->a_staged;
    int32_t gap = (int32_t)(start - (h->a_next_ts - h->a_staged));
    if (h->a_packets + h->a_staged == 0 || gap > 800 || gap < -800) {
        h->a_next_ts = start + h->a_staged;
    }
    uint32_t i = 0;
    for (; i < n; i++) {
        h->a_acc += pcm[i];
        if (++h->a_accn < h->a_div) {
            continue;
        }
        if (h->a_staged == 0) {
            h->a_stage.ts = h->a_next_ts;
        }
        h->a_stage.ulaw[h->a_staged++] = rtsp_ulaw(h->a_acc / h->a_div);
        h->a_acc = 0;
        h->a_accn = 0;
        h->a_next_ts++;
        if (h->a_staged == RTSP_A_PKT) {
            uint32_t head = h->a_head;
            if (head - h->a_tail >= RTSP_A_SLOTS) {
                h->a_lost++;      // the task is a second behind: lose this one
            } else {
                h->a_slots[head % RTSP_A_SLOTS] = h->a_stage;
                __sync_synchronize();
                h->a_head = head + 1;
            }
            h->a_packets++;
            h->a_staged = 0;
        }
    }
    return i;
}

// Sends every waiting sound packet to each viewer playing the sound track.
// Sound is small beside video, and video's own half-second rule keeps the
// queue short, so only a full queue loses any.
static void rtsp_audio_send(castio_rtsp_obj_t *h) {
    while (h->a_tail != h->a_head) {
        __sync_synchronize();
        rtsp_a_slot_t *sl = &h->a_slots[h->a_tail % RTSP_A_SLOTS];
        uint8_t *p = h->pkt;
        uint32_t len = 12 + RTSP_A_PKT;
        p[0] = '$';
        p[2] = len >> 8;
        p[3] = len & 255;
        uint8_t *r = p + 4;
        r[0] = 0x80;
        r[1] = 0;                 // PCMU
        r[2] = h->a_seq >> 8;
        r[3] = h->a_seq & 255;
        uint32_t v[2] = { sl->ts, h->a_ssrc };
        for (int k = 0; k < 2; k++) {
            r[4 + k * 4] = v[k] >> 24;
            r[5 + k * 4] = v[k] >> 16;
            r[6 + k * 4] = v[k] >> 8;
            r[7 + k * 4] = v[k];
        }
        memcpy(r + 12, sl->ulaw, RTSP_A_PKT);
        h->a_seq++;
        for (int i = 0; i < h->max_clients; i++) {
            rtsp_client_t *c = &h->cl[i];
            if (c->sock < 0 || !c->playing || !c->a_setup) {
                continue;
            }
            if (RTSP_QUEUE - c->q_used < 4 + len) {
                continue;             // no room: this 20 ms is lost to it
            }
            p[1] = c->a_ch_rtp;
            rtsp_q_put(c, p, 4 + len);
            c->a_packets++;
            c->a_octets += RTSP_A_PKT;
        }
        h->a_tail++;
    }
}

// Half a second of the stream, between 64 KB and half the queue: how far
// behind a viewer may be and still take frames.
static uint32_t rtsp_backlog(uint32_t bitrate) {
    uint32_t b = bitrate / 16;
    if (b < 65536) {
        b = 65536;
    }
    if (b > RTSP_QUEUE / 2) {
        b = RTSP_QUEUE / 2;
    }
    return b;
}

// One access unit to every viewer that can take it whole.
static void rtsp_send_au(castio_rtsp_obj_t *h, const uint8_t *au, uint32_t len, bool idr, uint32_t ts) {
    if (idr) {
        rtsp_each_nal(h, au, len, rtsp_keep_ps, NULL);
    }
    uint32_t need = 0;
    rtsp_each_nal(h, au, len, rtsp_count_nal, &need);
    rtsp_au_t a = { .ts = ts };
    bool any = false;
    for (int i = 0; i < h->max_clients; i++) {
        rtsp_client_t *c = &h->cl[i];
        if (c->sock < 0 || !c->playing || !c->v_setup) {
            continue;
        }
        if (!c->synced && !idr) {
            continue;             // waiting for a keyframe
        }
        // Live video drops rather than lags: a viewer takes a frame only while
        // what waits for it is under the backlog (half a second of bitrate).
        if (c->q_used > h->backlog || RTSP_QUEUE - c->q_used < need) {
            c->drops++;           // behind: lose this frame, and the rest up to a keyframe
            h->drops++;
            c->synced = false;
            h->idr_wanted = true;
            continue;
        }
        c->synced = true;
        a.take[i] = true;
        any = true;
    }
    if (any) {
        rtsp_each_nal(h, au, len, rtsp_pack_nal, &a);
    }
}

// An RTCP sender report with the CNAME the RFC asks for, to one viewer.
static void rtsp_sender_report(castio_rtsp_obj_t *h, rtsp_client_t *c, int64_t now_us, bool sound) {
    if (RTSP_QUEUE - c->q_used < 64) {
        return;
    }
    uint32_t ssrc = sound ? h->a_ssrc : h->ssrc;
    uint8_t p[4 + 28 + 20];
    uint8_t *r = p + 4;
    // NTP time: seconds since 1900, and a 32-bit fraction
    uint32_t sec = (uint32_t)(now_us / 1000000) + 2208988800u;
    uint32_t frac = (uint32_t)((((uint64_t)(now_us % 1000000)) << 32) / 1000000);
    uint32_t ts = sound ? rtsp_a_now(h, now_us) : rtsp_rtp_now(h, now_us);
    uint32_t v[6] = { ssrc, sec, frac, ts, sound ? c->a_packets : c->packets, sound ? c->a_octets : c->octets };
    r[0] = 0x80;
    r[1] = 200;
    r[2] = 0;
    r[3] = 6;
    for (int i = 0; i < 6; i++) {
        r[4 + i * 4] = v[i] >> 24;
        r[5 + i * 4] = v[i] >> 16;
        r[6 + i * 4] = v[i] >> 8;
        r[7 + i * 4] = v[i];
    }
    // SDES: CNAME "castio", ended and padded to a word
    uint8_t *s = r + 28;
    static const uint8_t sdes[20] = { 0x81, 202, 0, 4, 0, 0, 0, 0, 1, 6, 'c', 'a', 's', 't', 'i', 'f', 0, 0, 0, 0 };
    memcpy(s, sdes, sizeof(sdes));
    s[4] = ssrc >> 24;
    s[5] = ssrc >> 16;
    s[6] = ssrc >> 8;
    s[7] = ssrc;
    uint32_t len = 28 + 20;
    p[0] = '$';
    p[1] = sound ? c->a_ch_rtcp : c->ch_rtcp;
    p[2] = 0;
    p[3] = len;
    rtsp_q_put(c, p, 4 + len);
    if (sound) {
        c->a_last_sr = now_us;
    } else {
        c->last_sr = now_us;
    }
}

// --- RTSP ---------------------------------------------------------------------------

static void rtsp_client_close(rtsp_client_t *c) {
    if (c->sock >= 0) {
        closesocket(c->sock);
    }
    uint8_t *q = c->q;
    memset(c, 0, sizeof(*c));
    c->q = q;
    c->sock = -1;
}

// A header's value, or NULL. Names match case-insensitively at a line start.
static const char *rtsp_header(const char *req, const char *name, int *vlen) {
    int n = strlen(name);
    for (const char *p = strstr(req, "\r\n"); p; p = strstr(p + 2, "\r\n")) {
        const char *l = p + 2;
        if (l[0] == '\r') {
            break;                // the blank line: no more headers
        }
        if (strncasecmp(l, name, n) == 0 && l[n] == ':') {
            const char *v = l + n + 1;
            while (*v == ' ') {
                v++;
            }
            const char *e = strstr(v, "\r\n");
            *vlen = e ? (int)(e - v) : (int)strlen(v);
            return v;
        }
    }
    return NULL;
}

static int rtsp_status(castio_rtsp_obj_t *h, rtsp_client_t *c, const char *status, const char *cseq, int cseq_len) {
    (void)h;
    return snprintf(c->resp, RTSP_RESP, "RTSP/1.0 %s\r\nCSeq: %.*s\r\nServer: castio\r\n", status, cseq_len, cseq);
}

static void rtsp_end(rtsp_client_t *c, int k, const char *body, int body_len, const char *ctype) {
    if (body) {
        k += snprintf(c->resp + k, RTSP_RESP - k, "Content-Type: %s\r\nContent-Length: %d\r\n\r\n%.*s",
            ctype, body_len, body_len, body);
    } else {
        k += snprintf(c->resp + k, RTSP_RESP - k, "\r\n");
    }
    c->resp_len = k < RTSP_RESP ? k : RTSP_RESP - 1;
    c->resp_pos = 0;
}

static void rtsp_request_idr(castio_rtsp_obj_t *h) {
    h->idr_wanted = true;
}

// Answers one request. false: not yet (DESCRIBE before the first keyframe).
static bool rtsp_handle(castio_rtsp_obj_t *h, rtsp_client_t *c, char *req) {
    int cl = 0;
    const char *cseq = rtsp_header(req, "CSeq", &cl);
    if (!cseq) {
        cseq = "0";
        cl = 1;
    }
    char *sp = strchr(req, ' ');
    int mlen = sp ? (int)(sp - req) : 0;
    const char *url = sp ? sp + 1 : "";
    const char *ue = strchr(url, ' ');
    int ulen = ue ? (int)(ue - url) : 0;
    #define IS(m) (mlen == (int)strlen(m) && memcmp(req, m, mlen) == 0)
    int k;
    h->requests++;
    if (IS("OPTIONS")) {
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        k += snprintf(c->resp + k, RTSP_RESP - k,
            "Public: OPTIONS, DESCRIBE, SETUP, PLAY, PAUSE, TEARDOWN, GET_PARAMETER, SET_PARAMETER\r\n");
        rtsp_end(c, k, NULL, 0, NULL);
    } else if (IS("DESCRIBE")) {
        if (h->sps_len == 0 || h->pps_len == 0) {
            rtsp_request_idr(h);
            return false;         // answered once the encoder has given us its SPS and PPS
        }
        struct sockaddr_in me;
        socklen_t ml = sizeof(me);
        uint32_t ip = 0;
        if (getsockname(c->sock, (struct sockaddr *)&me, &ml) == 0) {
            ip = me.sin_addr.s_addr;
        }
        char sps64[100], pps64[48];
        rtsp_b64(h->sps, h->sps_len, sps64);
        rtsp_b64(h->pps, h->pps_len, pps64);
        char sdp[800];
        int n = snprintf(sdp, sizeof(sdp),
            "v=0\r\no=- %u 1 IN IP4 %u.%u.%u.%u\r\ns=castio\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
            "a=control:*\r\na=range:npt=0-\r\n"
            "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
            "a=fmtp:96 packetization-mode=1;profile-level-id=%02X%02X%02X;sprop-parameter-sets=%s,%s\r\n"
            "a=framerate:%u\r\na=control:track1\r\n",
            (unsigned)h->ssrc, (unsigned)(ip & 255), (unsigned)((ip >> 8) & 255), (unsigned)((ip >> 16) & 255),
            (unsigned)(ip >> 24), h->sps[1], h->sps[2], h->sps[3], sps64, pps64, (unsigned)h->fps);
        if (h->a_div) {
            n += snprintf(sdp + n, sizeof(sdp) - n, "m=audio 0 RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\na=control:track2\r\n");
        }
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        bool slash = ulen > 0 && url[ulen - 1] == '/';
        k += snprintf(c->resp + k, RTSP_RESP - k, "Content-Base: %.*s%s\r\n", ulen, url, slash ? "" : "/");
        rtsp_end(c, k, sdp, n, "application/sdp");
    } else if (IS("SETUP")) {
        bool sound = ulen >= 6 && memcmp(url + ulen - 6, "track2", 6) == 0;
        if (sound && !h->a_div) {
            k = rtsp_status(h, c, "404 Not Found", cseq, cl);
            rtsp_end(c, k, NULL, 0, NULL);
            return true;
        }
        int tl = 0;
        const char *t = rtsp_header(req, "Transport", &tl);
        char tr[160];
        snprintf(tr, sizeof(tr), "%.*s", tl, t ? t : "");
        const char *il = strstr(tr, "interleaved=");
        const char *cp = strstr(tr, "client_port=");
        if (t && strstr(tr, "/TCP") && il) {
            int a = 0, b = 1;
            sscanf(il + 12, "%d-%d", &a, &b);
            c->tcp = true;
            if (sound) {
                c->a_ch_rtp = a;
                c->a_ch_rtcp = b;
            } else {
                c->ch_rtp = a;
                c->ch_rtcp = b;
            }
        } else if (t && !strstr(tr, "/TCP") && cp && !strstr(tr, "multicast")) {
            int a = 0, b = 0;
            if (sscanf(cp + 12, "%d-%d", &a, &b) < 2) {
                b = a + 1;
            }
            // over UDP the channels only tell the queue's records apart
            c->tcp = false;
            if (sound) {
                c->a_port_rtp = a;
                c->a_port_rtcp = b;
                c->a_ch_rtp = 2;
                c->a_ch_rtcp = 3;
            } else {
                c->port_rtp = a;
                c->port_rtcp = b;
                c->ch_rtp = 0;
                c->ch_rtcp = 1;
            }
        } else {
            k = rtsp_status(h, c, "461 Unsupported Transport", cseq, cl);
            rtsp_end(c, k, NULL, 0, NULL);
            return true;
        }
        if (!c->setup) {
            c->session = h->ssrc ^ (uint32_t)(c - h->cl) * 0x9e3779b9u ^ (uint32_t)rtsp_now_us();
            h->sessions++;
        }
        c->setup = true;
        if (sound) {
            c->a_setup = true;
        } else {
            c->v_setup = true;
        }
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        unsigned ssrc = sound ? h->a_ssrc : h->ssrc;
        if (c->tcp) {
            k += snprintf(c->resp + k, RTSP_RESP - k, "Transport: RTP/AVP/TCP;unicast;interleaved=%u-%u;ssrc=%08X\r\n",
                sound ? c->a_ch_rtp : c->ch_rtp, sound ? c->a_ch_rtcp : c->ch_rtcp, ssrc);
        } else {
            k += snprintf(c->resp + k, RTSP_RESP - k,
                "Transport: RTP/AVP;unicast;client_port=%u-%u;server_port=%u-%u;ssrc=%08X\r\n",
                sound ? c->a_port_rtp : c->port_rtp, sound ? c->a_port_rtcp : c->port_rtcp,
                RTP_UDP_BASE, RTP_UDP_BASE + 1, ssrc);
        }
        k += snprintf(c->resp + k, RTSP_RESP - k, "Session: %08X;timeout=%d\r\n", (unsigned)c->session, RTSP_TIMEOUT_S);
        rtsp_end(c, k, NULL, 0, NULL);
    } else if (IS("PLAY")) {
        if (!c->setup) {
            k = rtsp_status(h, c, "455 Method Not Valid in This State", cseq, cl);
            rtsp_end(c, k, NULL, 0, NULL);
            return true;
        }
        int64_t now = rtsp_now_us();
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        // RTP-Info names each track by its URL: the aggregate's plus trackN
        bool slash = ulen > 0 && url[ulen - 1] == '/';
        k += snprintf(c->resp + k, RTSP_RESP - k, "Range: npt=0.000-\r\nSession: %08X;timeout=%d\r\nRTP-Info: ",
            (unsigned)c->session, RTSP_TIMEOUT_S);
        if (c->v_setup) {
            k += snprintf(c->resp + k, RTSP_RESP - k, "url=%.*s%strack1;seq=%u;rtptime=%u%s", ulen, url, slash ? "" : "/",
                h->seq, (unsigned)rtsp_rtp_now(h, now), c->a_setup ? "," : "");
        }
        if (c->a_setup) {
            k += snprintf(c->resp + k, RTSP_RESP - k, "url=%.*s%strack2;seq=%u;rtptime=%u", ulen, url, slash ? "" : "/",
                h->a_seq, (unsigned)rtsp_a_now(h, now));
        }
        k += snprintf(c->resp + k, RTSP_RESP - k, "\r\n");
        rtsp_end(c, k, NULL, 0, NULL);
        c->playing = true;
        c->synced = false;
        c->last_sr = 0;
        c->a_last_sr = 0;
        rtsp_request_idr(h);
    } else if (IS("PAUSE")) {
        c->playing = false;
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        k += snprintf(c->resp + k, RTSP_RESP - k, "Session: %08X\r\n", (unsigned)c->session);
        rtsp_end(c, k, NULL, 0, NULL);
    } else if (IS("TEARDOWN")) {
        c->playing = false;
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        rtsp_end(c, k, NULL, 0, NULL);
        c->close_after = true;
    } else if (IS("GET_PARAMETER") || IS("SET_PARAMETER")) {
        // keep-alives
        k = rtsp_status(h, c, "200 OK", cseq, cl);
        if (c->setup) {
            k += snprintf(c->resp + k, RTSP_RESP - k, "Session: %08X\r\n", (unsigned)c->session);
        }
        rtsp_end(c, k, NULL, 0, NULL);
    } else {
        k = rtsp_status(h, c, "501 Not Implemented", cseq, cl);
        rtsp_end(c, k, NULL, 0, NULL);
    }
    #undef IS
    return true;
}

// Requests and interleaved RTCP in what the viewer sent. false: close it.
static bool rtsp_parse(castio_rtsp_obj_t *h, rtsp_client_t *c) {
    while (c->req_len > 0 && c->resp_len == 0) {
        if (c->req[0] == '$') {
            // the viewer's RTCP, interleaved: skipped
            if (c->req_len < 4) {
                return true;
            }
            int n = 4 + ((uint8_t)c->req[2] << 8 | (uint8_t)c->req[3]);
            if (n > RTSP_REQ - 1) {
                return false;
            }
            if (c->req_len < n) {
                return true;
            }
            memmove(c->req, c->req + n, c->req_len - n);
            c->req_len -= n;
            continue;
        }
        c->req[c->req_len] = 0;
        char *end = strstr(c->req, "\r\n\r\n");
        if (!end) {
            return c->req_len < RTSP_REQ - 1;
        }
        int head = (int)(end - c->req) + 4;
        int bl = 0;
        const char *b = rtsp_header(c->req, "Content-Length", &bl);
        int body = b ? atoi(b) : 0;
        if (head + body > RTSP_REQ - 1) {
            return false;
        }
        if (c->req_len < head + body) {
            return true;
        }
        char save = c->req[head];
        c->req[head] = 0;
        bool done = rtsp_handle(h, c, c->req);
        c->req[head] = save;
        if (!done) {
            return true;          // ask again on the next pass
        }
        memmove(c->req, c->req + head + body, c->req_len - head - body);
        c->req_len -= head + body;
    }
    return true;
}

// Sends what the socket takes: the response, then queued packets. A TCP
// viewer's response goes into its queue while packets wait there, so it never
// lands in the middle of one.
static bool rtsp_flush(castio_rtsp_obj_t *h, rtsp_client_t *c) {
    if (c->resp_len && c->tcp && c->q_used) {
        if (RTSP_QUEUE - c->q_used >= (uint32_t)(c->resp_len - c->resp_pos)) {
            rtsp_q_put(c, (const uint8_t *)c->resp + c->resp_pos, c->resp_len - c->resp_pos);
            c->resp_len = c->resp_pos = 0;
        }
    }
    // straight to the socket only at a record boundary: an empty queue
    if (c->resp_len && !(c->tcp && c->q_used)) {
        while (c->resp_pos < c->resp_len) {
            int r = send(c->sock, c->resp + c->resp_pos, c->resp_len - c->resp_pos, MSG_DONTWAIT);
            if (r <= 0) {
                return r < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
            }
            c->resp_pos += r;
        }
        c->resp_len = c->resp_pos = 0;
    }
    if (c->tcp) {
        while (c->q_used) {
            uint32_t n = RTSP_QUEUE - c->q_tail;
            if (n > c->q_used) {
                n = c->q_used;
            }
            if (n > 16384) {
                n = 16384;
            }
            int r = send(c->sock, c->q + c->q_tail, n, MSG_DONTWAIT);
            if (r <= 0) {
                return r < 0 && (errno == EAGAIN || errno == EWOULDBLOCK);
            }
            rtsp_q_drop(c, r);
        }
        if (c->close_after && c->resp_len == 0) {
            return false;
        }
    } else {
        // UDP: one record at a time; a full send queue leaves the rest for later
        struct sockaddr_in to = { .sin_family = AF_INET, .sin_addr.s_addr = c->ip };
        uint8_t hdr[4];
        while (c->q_used >= 4) {
            rtsp_q_get(c, 0, hdr, 4);
            uint32_t n = hdr[2] << 8 | hdr[3];
            rtsp_q_get(c, 4, h->pkt, n);
            uint8_t ch = hdr[1];
            bool rtcp = ch == c->ch_rtcp || (c->a_setup && ch == c->a_ch_rtcp);
            to.sin_port = htons(ch == c->ch_rtcp ? c->port_rtcp : ch == c->ch_rtp ? c->port_rtp
                : ch == c->a_ch_rtcp ? c->a_port_rtcp : c->a_port_rtp);
            int r = sendto(rtcp ? h->udp_rtcp : h->udp_rtp, h->pkt, n, MSG_DONTWAIT, (struct sockaddr *)&to, sizeof(to));
            if (r < 0) {
                // Wi-Fi's transmit queue is full (ENOMEM, ENOBUFS, EAGAIN or,
                // through some drivers, EIO): try again on the next pass. A
                // UDP send never ends the session; a full viewer queue drops
                // frames, and a viewer that has gone times out.
                h->udp_errno = errno;
                return true;
            }
            rtsp_q_drop(c, 4 + n);
        }
        if (c->close_after && c->resp_len == 0 && c->q_used < 4) {
            return false;
        }
    }
    return true;
}

// Reads what a viewer sent, answers it, and sends. false: close it.
static bool rtsp_client_step(castio_rtsp_obj_t *h, rtsp_client_t *c, bool readable, int64_t now) {
    if (readable) {
        int r = recv(c->sock, c->req + c->req_len, RTSP_REQ - 1 - c->req_len, MSG_DONTWAIT);
        if (r == 0 || (r < 0 && errno != EAGAIN && errno != EWOULDBLOCK)) {
            return false;
        }
        if (r > 0) {
            c->req_len += r;
            c->last_seen = now;
        }
    }
    if (!rtsp_parse(h, c)) {
        return false;
    }
    return rtsp_flush(h, c);
}

// The viewers' RTCP over UDP: proof they're still there.
static void rtsp_udp_rtcp(castio_rtsp_obj_t *h, int64_t now) {
    uint8_t buf[256];
    struct sockaddr_in from;
    socklen_t fl = sizeof(from);
    while (recvfrom(h->udp_rtcp, buf, sizeof(buf), MSG_DONTWAIT, (struct sockaddr *)&from, &fl) > 0) {
        for (int i = 0; i < h->max_clients; i++) {
            rtsp_client_t *c = &h->cl[i];
            if (c->sock >= 0 && !c->tcp && c->ip == from.sin_addr.s_addr) {
                c->last_seen = now;
            }
        }
        fl = sizeof(from);
    }
}

static void rtsp_serve(castio_rtsp_obj_t *h, int wait_ms) {
    fd_set rd, wr;
    FD_ZERO(&rd);
    FD_ZERO(&wr);
    int maxfd = h->ls;
    FD_SET(h->ls, &rd);
    if (h->udp_rtcp >= 0) {
        FD_SET(h->udp_rtcp, &rd);
        if (h->udp_rtcp > maxfd) {
            maxfd = h->udp_rtcp;
        }
    }
    bool udp_waiting = false;
    for (int i = 0; i < h->max_clients; i++) {
        rtsp_client_t *c = &h->cl[i];
        if (c->sock < 0) {
            continue;
        }
        FD_SET(c->sock, &rd);
        if (c->resp_len || (c->tcp && c->q_used)) {
            FD_SET(c->sock, &wr);
        }
        if (!c->tcp && c->q_used) {
            udp_waiting = true;
        }
        if (c->sock > maxfd) {
            maxfd = c->sock;
        }
    }
    if (udp_waiting && wait_ms > 2) {
        wait_ms = 2;              // UDP has no "writable" to wait on: come back soon
    }
    struct timeval tv = { .tv_sec = 0, .tv_usec = wait_ms * 1000 };
    int n = select(maxfd + 1, &rd, &wr, NULL, &tv);
    int64_t now = rtsp_now_us();
    if (n > 0 && FD_ISSET(h->ls, &rd)) {
        struct sockaddr_in from;
        socklen_t fl = sizeof(from);
        int s = accept(h->ls, (struct sockaddr *)&from, &fl);
        if (s >= 0) {
            rtsp_client_t *slot = NULL;
            for (int i = 0; i < h->max_clients && !slot; i++) {
                if (h->cl[i].sock < 0) {
                    slot = &h->cl[i];
                }
            }
            if (slot == NULL) {
                static const char busy[] = "RTSP/1.0 503 Service Unavailable\r\nCSeq: 1\r\n\r\n";
                send(s, busy, sizeof(busy) - 1, MSG_DONTWAIT);
                closesocket(s);
            } else {
                int one = 1;
                setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
                slot->sock = s;
                slot->ip = from.sin_addr.s_addr;
                slot->last_seen = now;
            }
        }
    }
    if (n > 0 && h->udp_rtcp >= 0 && FD_ISSET(h->udp_rtcp, &rd)) {
        rtsp_udp_rtcp(h, now);
    }
    for (int i = 0; i < h->max_clients; i++) {
        rtsp_client_t *c = &h->cl[i];
        if (c->sock < 0) {
            continue;
        }
        if (c->playing && c->v_setup && now - c->last_sr >= RTSP_SR_US) {
            rtsp_sender_report(h, c, now, false);
        }
        if (c->playing && c->a_setup && now - c->a_last_sr >= RTSP_SR_US) {
            rtsp_sender_report(h, c, now, true);
        }
        bool readable = n > 0 && FD_ISSET(c->sock, &rd);
        if (!rtsp_client_step(h, c, readable, now) || now - c->last_seen > (int64_t)RTSP_TIMEOUT_S * 1000000) {
            rtsp_client_close(c);
        }
    }
}

static int rtsp_playing(castio_rtsp_obj_t *h) {
    int n = 0;
    for (int i = 0; i < h->max_clients; i++) {
        n += h->cl[i].sock >= 0 && h->cl[i].playing;
    }
    return n;
}

// Opens the listening socket and the two UDP ones. NULL, or why not.
static const char *rtsp_listen(castio_rtsp_obj_t *h) {
    int one = 1;
    h->ls = socket(AF_INET, SOCK_STREAM, 0);
    if (h->ls < 0) {
        return "no socket";
    }
    setsockopt(h->ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(h->port), .sin_addr.s_addr = htonl(INADDR_ANY) };
    if (bind(h->ls, (struct sockaddr *)&a, sizeof(a)) != 0 || listen(h->ls, 4) != 0) {
        return "can't listen on that port";
    }
    int *u[2] = { &h->udp_rtp, &h->udp_rtcp };
    for (int i = 0; i < 2; i++) {
        *u[i] = socket(AF_INET, SOCK_DGRAM, 0);
        setsockopt(*u[i], SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
        a.sin_port = htons(RTP_UDP_BASE + i);
        if (*u[i] < 0 || bind(*u[i], (struct sockaddr *)&a, sizeof(a)) != 0) {
            return "can't bind the RTP ports";
        }
    }
    return NULL;
}

static void rtsp_unlisten(castio_rtsp_obj_t *h) {
    int *s[3] = { &h->ls, &h->udp_rtp, &h->udp_rtcp };
    for (int i = 0; i < 3; i++) {
        if (*s[i] >= 0) {
            closesocket(*s[i]);
            *s[i] = -1;
        }
    }
    if (h->cl) {
        for (int i = 0; i < h->max_clients; i++) {
            if (h->cl[i].sock >= 0) {
                rtsp_client_close(&h->cl[i]);
            }
        }
    }
}

// Everything above is plain C over BSD sockets. tests/test_castio_rtsp.c
// compiles it on a PC and has ffmpeg play what it serves; the task and the
// Python API below need the board.
#ifndef CASTIO_HOST_TEST

// --- the task (core 0) ----------------------------------------------------------

static void rtsp_task(void *arg) {
    castio_rtsp_obj_t *h = arg;
    int64_t last_enc = 0;
    // frames come at most fps a second: a little slack, so a camera running
    // at exactly fps isn't held back a whole frame by jitter
    int64_t gap = (int64_t)h->frame_us * 9 / 10;
    h->t0 = rtsp_now_us();
    while (h->running) {
        int64_t now = esp_timer_get_time();
        int viewers = rtsp_playing(h);
        // a new frame is taken only while someone watches, so a camera loop
        // that waits on buffer() rests when no one does
        bool fresh = h->fresh && (viewers || h->sps_len == 0);
        bool idr = h->idr_wanted && now - h->last_idr_req > 300000;
        // encode a new frame as soon as it's offered, a keyframe when asked
        // (a DESCRIBE waits for the SPS), and an unchanged picture once a
        // second so players don't call the stream stalled
        bool go = (fresh && now - last_enc >= gap) || h->sps_len == 0 || idr ||
            (viewers && now - last_enc >= 1000000);
        if (go) {
            if (fresh) {
                uint8_t *t = h->front;
                h->front = h->back;
                h->back = t;
                h->fresh = false;
                __sync_synchronize();
                h->want = true;
            }
            if (idr) {
                h->enc_api->force_idr(h->enc);
                h->idr_wanted = false;
                h->last_idr_req = now;
            }
            last_enc = now;
            int64_t at = rtsp_now_us();
            const uint8_t *au;
            uint32_t len;
            bool key;
            int err = h->yuv ? h->enc_api->encode_yuv(h->enc, h->front, &au, &len, &key)
                : h->enc_api->encode(h->enc, h->front, &au, &len, &key);
            if (err == 0) {
                uint32_t ppa, enc;
                h->enc_api->timing(h->enc, &ppa, &enc);
                h->ppa_us = ppa;
                h->enc_us = enc;
                rtsp_send_au(h, au, len, key, rtsp_rtp_now(h, at));
                h->frames++;
            }
        }
        // short waits, so an offered frame is picked up within a few ms
        int wait = 4;
        if (fresh && !go) {
            int64_t left = (last_enc + gap - esp_timer_get_time()) / 1000;
            wait = left < 1 ? 1 : (left > 4 ? 4 : (int)left);
        }
        if (h->a_div) {
            rtsp_audio_send(h);
        }
        rtsp_serve(h, wait);
    }
    rtsp_unlisten(h);
    h->task = NULL;
    vTaskDelete(NULL);
}

// --- Python API -------------------------------------------------------------------

static void rtsp_free(castio_rtsp_obj_t *h) {
    if (h->enc) {
        h->enc_api->close(h->enc);
        h->enc = NULL;
    }
    rtsp_unlisten(h);
    if (h->cl) {
        for (int i = 0; i < h->max_clients; i++) {
            if (h->cl[i].q) {
                heap_caps_free(h->cl[i].q);
            }
        }
        heap_caps_free(h->cl);
        h->cl = NULL;
    }
    if (h->a_slots) {
        heap_caps_free(h->a_slots);
        h->a_slots = NULL;
    }
    if (h->front) {
        heap_caps_free(h->front);
        h->front = NULL;
    }
    if (h->back) {
        heap_caps_free(h->back);
        h->back = NULL;
    }
}

static mp_obj_t castio_rtsp_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    enum { ARG_width, ARG_height, ARG_fps, ARG_gop, ARG_bitrate, ARG_port, ARG_clients, ARG_yuv420, ARG_audio_rate };
    static const mp_arg_t allowed[] = {
        { MP_QSTR_width, MP_ARG_REQUIRED | MP_ARG_INT, {.u_int = 0} },
        { MP_QSTR_height, MP_ARG_REQUIRED | MP_ARG_INT, {.u_int = 0} },
        { MP_QSTR_fps, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 25} },
        { MP_QSTR_gop, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 0} },
        { MP_QSTR_bitrate, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 2000000} },
        { MP_QSTR_port, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 8554} },
        { MP_QSTR_clients, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 4} },
        { MP_QSTR_yuv420, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = false} },
        { MP_QSTR_audio_rate, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 0} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed)];
    mp_arg_parse_all_kw_array(n_args, n_kw, all_args, MP_ARRAY_SIZE(allowed), allowed, args);
    const h264enc_api_t *enc_api = castio_encoder_api();
    if (enc_api == NULL) {
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("castio.Rtsp needs h264enc in this firmware"));
    }
    mp_int_t fps = args[ARG_fps].u_int, gop = args[ARG_gop].u_int, clients = args[ARG_clients].u_int;
    if (gop == 0) {
        gop = fps * 2 > 255 ? 255 : fps * 2;
    }
    if (fps < 1 || fps > 60 || gop < 1 || gop > 255 || clients < 1 || clients > RTSP_MAX_CLIENTS) {
        mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: fps 1..60, gop 1..255, clients 1..8"));
    }
    mp_int_t arate = args[ARG_audio_rate].u_int;
    if (arate < 0 || arate > 48000 || arate % 8000) {
        mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: audio_rate is 0 or 8000, 16000 .. 48000"));
    }
    castio_rtsp_obj_t *h = mp_obj_malloc_with_finaliser(castio_rtsp_obj_t, type);
    memset((char *)h + sizeof(mp_obj_base_t), 0, sizeof(*h) - sizeof(mp_obj_base_t));
    h->ls = h->udp_rtp = h->udp_rtcp = -1;
    h->enc_api = enc_api;
    h->w = args[ARG_width].u_int;
    h->h = args[ARG_height].u_int;
    h->fps = fps;
    h->frame_us = 1000000 / fps;
    h->port = args[ARG_port].u_int;
    h->max_clients = clients;
    h->ssrc = esp_random();
    h->a_div = arate / 8000;
    h->a_ssrc = esp_random();
    h->a_ts_base = esp_random();
    h->a_seq = esp_random() & 0xffff;
    h->ts_base = esp_random();
    h->seq = esp_random() & 0xffff;
    const char *why = h->enc_api->open(&h->enc, h->w, h->h, 0, 0, fps, gop, args[ARG_bitrate].u_int, 10, 45, 0);
    if (why != NULL) {
        h->enc = NULL;
        if (strcmp(why, "busy") == 0) {
            mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("castio.Rtsp: the H.264 encoder is busy (a cast, Hls or an h264enc.Encoder has it)"));
        }
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("castio.Rtsp: %s"), why);
    }
    h->yuv = args[ARG_yuv420].u_bool;
    h->backlog = rtsp_backlog(args[ARG_bitrate].u_int);
    h->frame_bytes = (uint32_t)h->w * h->h * (h->yuv ? 3 : 4) / 2;
    // the PPA reads and writes these, and the encoder reads a YUV one
    // straight, so they start on 128 bytes (a cache line is 64)
    h->front = heap_caps_aligned_calloc(128, 1, h->frame_bytes, MALLOC_CAP_SPIRAM);
    h->back = heap_caps_aligned_calloc(128, 1, h->frame_bytes, MALLOC_CAP_SPIRAM);
    h->cl = heap_caps_calloc(clients, sizeof(rtsp_client_t), MALLOC_CAP_SPIRAM);
    if (h->a_div) {
        h->a_slots = heap_caps_calloc(RTSP_A_SLOTS, sizeof(rtsp_a_slot_t), MALLOC_CAP_SPIRAM);
    }
    bool ok = h->front && h->back && h->cl && (h->a_slots || !h->a_div);
    for (int i = 0; ok && i < clients; i++) {
        h->cl[i].sock = -1;
        h->cl[i].q = heap_caps_malloc(RTSP_QUEUE, MALLOC_CAP_SPIRAM);
        ok = h->cl[i].q != NULL;
    }
    if (!ok) {
        rtsp_free(h);
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("castio.Rtsp: buffers"));
    }
    h->want = true;
    return MP_OBJ_FROM_PTR(h);
}

static mp_obj_t castio_rtsp_start(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    if (h->task) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("castio.Rtsp: already running"));
    }
    if (!h->enc) {
        mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: closed"));
    }
    #if CASTIO_NO_NETWORK
    mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("castio.Rtsp: this firmware has no network"));
    #endif
    const char *why = rtsp_listen(h);
    if (why) {
        rtsp_unlisten(h);
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("castio.Rtsp: %s"), why);
    }
    h->running = true;
    // core 0, beside the cast and Hls tasks
    xTaskCreatePinnedToCore(rtsp_task, "rtsp", 12288, h, 17, &h->task, 0);
    if (!h->task) {
        h->running = false;
        rtsp_unlisten(h);
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("castio.Rtsp: no task"));
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_start_obj, castio_rtsp_start);

// buffer() -> the frame to fill next, or None while the task still holds it
static mp_obj_t castio_rtsp_buffer(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    if (!h->want || !h->back) {
        return mp_const_none;
    }
    h->lent = true;
    // writable, so a camera can fill it
    return mp_obj_new_memoryview('B' | MP_OBJ_ARRAY_TYPECODE_FLAG_RW, h->frame_bytes, h->back);
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_buffer_obj, castio_rtsp_buffer);

// offer() hands over the buffer() you filled; offer(framebuffer) copies one in.
// True when taken.
static mp_obj_t castio_rtsp_offer(size_t n_args, const mp_obj_t *args) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(args[0]);
    if (!h->want || !h->back) {
        return mp_const_false;
    }
    if (n_args > 1) {
        mp_buffer_info_t b;
        mp_get_buffer_raise(args[1], &b, MP_BUFFER_READ);
        if (b.len < h->frame_bytes) {
            mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: framebuffer too small"));
        }
        if (b.buf != h->back) {
            memcpy(h->back, b.buf, h->frame_bytes);
        }
    } else if (!h->lent) {
        mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: offer() without a frame needs buffer() first"));
    }
    h->lent = false;
    h->want = false;
    __sync_synchronize();
    h->fresh = true;
    h->offers++;
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(castio_rtsp_offer_obj, 1, 2, castio_rtsp_offer);

// offer_audio(samples): 16-bit native mono at audio_rate, just captured.
// Returns how many samples it took.
static mp_obj_t castio_rtsp_offer_audio(mp_obj_t self_in, mp_obj_t buf_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    if (!h->a_div) {
        mp_raise_ValueError(MP_ERROR_TEXT("castio.Rtsp: open it with audio_rate to offer sound"));
    }
    mp_buffer_info_t b;
    mp_get_buffer_raise(buf_in, &b, MP_BUFFER_READ);
    if (!h->running) {
        return MP_OBJ_NEW_SMALL_INT(0);
    }
    return mp_obj_new_int_from_uint(rtsp_audio_put(h, b.buf, b.len / 2, rtsp_now_us()));
}
static MP_DEFINE_CONST_FUN_OBJ_2(castio_rtsp_offer_audio_obj, castio_rtsp_offer_audio);

static mp_obj_t castio_rtsp_stop(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    if (h->task) {
        h->running = false;
        for (int i = 0; i < 200 && h->task; i++) {
            vTaskDelay(pdMS_TO_TICKS(5));
        }
    }
    if (!h->task) {
        rtsp_unlisten(h);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_stop_obj, castio_rtsp_stop);

static mp_obj_t castio_rtsp_close(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    castio_rtsp_stop(self_in);
    rtsp_free(h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_close_obj, castio_rtsp_close);

static mp_obj_t castio_rtsp_force_idr(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    h->idr_wanted = true;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_force_idr_obj, castio_rtsp_force_idr);

static mp_obj_t castio_rtsp_stats(mp_obj_t self_in) {
    castio_rtsp_obj_t *h = MP_OBJ_TO_PTR(self_in);
    mp_obj_t d = mp_obj_new_dict(0);
    #define PUT(k, v) mp_obj_dict_store(d, MP_ROM_QSTR(k), mp_obj_new_int_from_uint(v))
    PUT(MP_QSTR_frames, h->frames);
    PUT(MP_QSTR_offers, h->offers);
    PUT(MP_QSTR_requests, h->requests);
    PUT(MP_QSTR_sessions, h->sessions);
    PUT(MP_QSTR_drops, h->drops);
    PUT(MP_QSTR_udp_errno, h->udp_errno);
    PUT(MP_QSTR_audio_packets, h->a_packets);
    PUT(MP_QSTR_audio_lost, h->a_lost);
    PUT(MP_QSTR_enc_us, h->enc_us);
    PUT(MP_QSTR_ppa_us, h->ppa_us);
    PUT(MP_QSTR_running, h->task != NULL);
    int viewers = 0, connected = 0;
    if (h->cl) {
        for (int i = 0; i < h->max_clients; i++) {
            connected += h->cl[i].sock >= 0;
        }
        viewers = rtsp_playing(h);
    }
    PUT(MP_QSTR_viewers, viewers);
    PUT(MP_QSTR_connected, connected);
    #undef PUT
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_1(castio_rtsp_stats_obj, castio_rtsp_stats);

static const mp_rom_map_elem_t castio_rtsp_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&castio_rtsp_start_obj) },
    { MP_ROM_QSTR(MP_QSTR_buffer), MP_ROM_PTR(&castio_rtsp_buffer_obj) },
    { MP_ROM_QSTR(MP_QSTR_offer), MP_ROM_PTR(&castio_rtsp_offer_obj) },
    { MP_ROM_QSTR(MP_QSTR_offer_audio), MP_ROM_PTR(&castio_rtsp_offer_audio_obj) },
    { MP_ROM_QSTR(MP_QSTR_force_idr), MP_ROM_PTR(&castio_rtsp_force_idr_obj) },
    { MP_ROM_QSTR(MP_QSTR_stop), MP_ROM_PTR(&castio_rtsp_stop_obj) },
    { MP_ROM_QSTR(MP_QSTR_stats), MP_ROM_PTR(&castio_rtsp_stats_obj) },
    { MP_ROM_QSTR(MP_QSTR_close), MP_ROM_PTR(&castio_rtsp_close_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&castio_rtsp_close_obj) },
};
static MP_DEFINE_CONST_DICT(castio_rtsp_locals_dict, castio_rtsp_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    castio_rtsp_type, MP_QSTR_Rtsp, MP_TYPE_FLAG_NONE,
    make_new, castio_rtsp_make_new, locals_dict, &castio_rtsp_locals_dict);

#endif // CASTIO_HOST_TEST
