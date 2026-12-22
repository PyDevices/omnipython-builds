// SPDX-License-Identifier: MIT
#ifndef CASTIO_EXT_H
#define CASTIO_EXT_H

#include <stdbool.h>
#include <stdint.h>

// A firmware with no network stack (CircuitPython's ESP32-P4 port, which
// doesn't drive the boards' radio yet) builds castio with CASTIO_NO_NETWORK=1:
// castio_nonet.c stands in for lwIP, and starting a cast says why it can't.
#ifndef CASTIO_NO_NETWORK
#define CASTIO_NO_NETWORK 0
#endif

#ifdef CASTIO_HOST_TEST
#include "../../h264enc/src/h264enc.h"
#include "../../tsmux/src/tsmux_core.h"
#else
#include "module_api.h"
#include "h264enc.h"
#include "tsmux_core.h"
#include "audiopump_api.h"

// Workers can outlive an interpreter reset, so their tables must live in firmware.
extern const h264enc_api_t *h264enc_firmware_api(void) __attribute__((weak));
extern const tsmux_api_t *tsmux_firmware_api(void) __attribute__((weak));
extern const audiopump_api_t *audiopump_firmware_api(void) __attribute__((weak));

static inline const h264enc_api_t *castio_encoder_api(void) {
    return h264enc_firmware_api != NULL ? h264enc_firmware_api() : NULL;
}

static inline const tsmux_api_t *castio_mux_api(void) {
    return tsmux_firmware_api != NULL ? tsmux_firmware_api() : NULL;
}

static inline const audiopump_api_t *castio_audiopump_api(void) {
    return audiopump_firmware_api != NULL ? audiopump_firmware_api() : NULL;
}
#endif

#endif
