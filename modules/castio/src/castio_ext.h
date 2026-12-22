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

static inline const h264enc_api_t *castio_encoder_api(void) {
    return module_api_find(MP_QSTR_h264enc, H264ENC_API_VERSION, sizeof(h264enc_api_t));
}

static inline const tsmux_api_t *castio_mux_api(void) {
    mp_obj_t mod = module_api_import(MP_QSTR_tsmux);
    if (mod == MP_OBJ_NULL) return NULL;
    mp_obj_t api[2], standalone[2];
    mp_load_method_maybe(mod, MP_QSTR__api, api);
    mp_load_method_maybe(mod, MP_QSTR__standalone, standalone);
    if (api[0] == MP_OBJ_NULL && standalone[0] == mp_const_true) return NULL;
    return module_api_lookup(mod, MP_QSTR_tsmux, TSMUX_API_VERSION, sizeof(tsmux_api_t));
}

static inline const audiopump_api_t *castio_audiopump_api(void) {
    #if defined(CIRCUITPY)
    // audioif is MicroPython-only, so CircuitPython's audiopump carries no
    // table. start() can't cast there yet either.
    return NULL;
    #else
    return audiopump_api_find();
    #endif
}
#endif

#endif
