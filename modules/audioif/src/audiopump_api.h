// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT
//
// audiopump's C function table, published as `audiopump._api` when audioif is
// in the build and looked up with modules/module_api.h. Usable on its own by
// modules (castio, btclassic) that may be built without audioif or audiodsp.
#ifndef AUDIOPUMP_API_H
#define AUDIOPUMP_API_H

#include "../../module_api.h"

#include <stdbool.h>
#include <stdint.h>

#include "py/obj.h"

#define AUDIOPUMP_API_MODULE MP_QSTR_audiopump
#define AUDIOPUMP_API_VERSION 1

typedef struct {
    module_api_head_t head;
    uint32_t (*tap_position)(mp_obj_t tap);
    uint32_t (*tap_frame_bytes)(mp_obj_t tap);
    uint32_t (*tap_read_since)(mp_obj_t tap, uint32_t *cursor,
        uint8_t *dst, uint32_t max, bool *lapped);
    uint32_t (*i2s_rx_pull)(uint8_t *dst, uint32_t want);
} audiopump_api_t;

// The table, or NULL when there's none to use. audiodsp has audiopump without
// audioif, and then the module is there and its `_api` isn't: that counts as
// absent. A table of another version still raises ImportError.
static inline const audiopump_api_t *audiopump_api_find(void) {
    mp_obj_t mod = module_api_import(AUDIOPUMP_API_MODULE);
    if (mod == MP_OBJ_NULL) {
        return NULL;
    }
    mp_obj_t api[2];
    mp_load_method_maybe(mod, MP_QSTR__api, api);
    if (api[0] == MP_OBJ_NULL) {
        return NULL;
    }
    return module_api_lookup(mod, AUDIOPUMP_API_MODULE, AUDIOPUMP_API_VERSION, sizeof(audiopump_api_t));
}

#endif
