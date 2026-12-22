// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include <string.h>

#include "module_api.h"
#include "audiopump_api.h"

static mp_obj_t lookup(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    qstr module = mp_obj_str_get_qstr(args[0]);
    uint16_t version = mp_obj_get_int(args[1]);
    size_t size = mp_obj_get_int(args[2]);
    const void *api = mp_obj_is_true(args[3])
        ? module_api_require(module, version, size)
        : module_api_find(module, version, size);
    return mp_obj_new_bool(api != NULL);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(lookup_obj, 4, 4, lookup);

static mp_obj_t audiopump_probe(mp_obj_t tap) {
    const audiopump_api_t *api = module_api_find(
        AUDIOPUMP_API_MODULE, AUDIOPUMP_API_VERSION, sizeof(audiopump_api_t));
    if (api == NULL) {
        return mp_const_none;
    }
    uint32_t frame_bytes = api->tap_frame_bytes(tap);
    uint32_t cursor = 0;
    bool lapped = false;
    uint8_t buf[64];
    uint32_t got = api->tap_read_since(tap, &cursor, buf, sizeof(buf), &lapped);
    uint32_t pos = api->tap_position(tap);
    uint8_t rx_buf[16];
    uint32_t rx = api->i2s_rx_pull(rx_buf, sizeof(rx_buf));
    mp_obj_t items[5] = {
        mp_obj_new_int_from_uint(frame_bytes),
        mp_obj_new_bytes(buf, got),
        mp_obj_new_int_from_uint(cursor),
        mp_obj_new_int_from_uint(pos),
        mp_obj_new_int_from_uint(rx),
    };
    return mp_obj_new_tuple(5, items);
}
static MP_DEFINE_CONST_FUN_OBJ_1(audiopump_probe_obj, audiopump_probe);

// A table whose microphone always has sound, counting how often it's read.
static uint32_t mic_pulls;
static uint32_t fake_rx_pull(uint8_t *dst, uint32_t want) {
    memset(dst, 0x11, want);
    mic_pulls++;
    return want;
}
static const audiopump_api_t fake_pump = {
    .head = MODULE_API_HEAD(audiopump_api_t, AUDIOPUMP_API_VERSION),
    .i2s_rx_pull = fake_rx_pull,
};
MODULE_API_DEFINE_OBJ(fake_pump_obj, fake_pump);

static mp_obj_t mic_pull_count(void) {
    return mp_obj_new_int_from_uint(mic_pulls);
}
static MP_DEFINE_CONST_FUN_OBJ_0(mic_pull_count_obj, mic_pull_count);

typedef uint32_t (*btc_mic_pull_t)(uint8_t *, uint32_t);
extern btc_mic_pull_t btc_mic_pull_hook __attribute__((weak));

static mp_obj_t mic_pull_enable(mp_obj_t enabled) {
    if (&btc_mic_pull_hook == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("btclassic unavailable"));
    }
    btc_mic_pull_hook = mp_obj_is_true(enabled) ? fake_rx_pull : NULL;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mic_pull_enable_obj, mic_pull_enable);


// Whether audiopump_api_find() finds a table.
static mp_obj_t audiopump_found(void) {
    return mp_obj_new_bool(audiopump_api_find() != NULL);
}
static MP_DEFINE_CONST_FUN_OBJ_0(audiopump_found_obj, audiopump_found);

typedef struct {
    mp_obj_base_t base;
    module_api_owner_t owner;
    const audiopump_api_t *api;
} retained_api_t;

static MP_DEFINE_CONST_OBJ_TYPE(retained_api_type, MP_QSTR_retained_api, MP_TYPE_FLAG_NONE);

static mp_obj_t retain_api(size_t n_args, const mp_obj_t *args) {
    retained_api_t *retained = mp_obj_malloc(retained_api_t, &retained_api_type);
    retained->owner = (module_api_owner_t){0};
    retained->api = module_api_find_owned(mp_obj_str_get_qstr(args[0]), AUDIOPUMP_API_VERSION,
        sizeof(audiopump_api_t), &retained->owner);
    if (retained->api == NULL) {
        mp_raise_ValueError(MP_ERROR_TEXT("provider missing"));
    }
    if (n_args == 2) {
        mp_int_t drop = mp_obj_get_int(args[1]);
        if (drop & 1) retained->owner.module = MP_OBJ_NULL;
        if (drop & 2) retained->owner.backing = MP_OBJ_NULL;
    }
    return MP_OBJ_FROM_PTR(retained);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(retain_api_obj, 1, 2, retain_api);

static mp_obj_t retained_owners(mp_obj_t obj) {
    retained_api_t *retained = MP_OBJ_TO_PTR(obj);
    mp_obj_t items[] = {retained->owner.module == MP_OBJ_NULL ? mp_const_none : retained->owner.module,
        retained->owner.backing == MP_OBJ_NULL ? mp_const_none : retained->owner.backing};
    return mp_obj_new_tuple(2, items);
}
static MP_DEFINE_CONST_FUN_OBJ_1(retained_owners_obj, retained_owners);

static mp_obj_t retained_call(mp_obj_t obj) {
    retained_api_t *retained = MP_OBJ_TO_PTR(obj);
    uint8_t buf[4];
    return mp_obj_new_int_from_uint(retained->api->i2s_rx_pull(buf, sizeof(buf)));
}
static MP_DEFINE_CONST_FUN_OBJ_1(retained_call_obj, retained_call);

static const mp_rom_map_elem_t globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_module_api_test) },
    { MP_ROM_QSTR(MP_QSTR_retain_api), MP_ROM_PTR(&retain_api_obj) },
    { MP_ROM_QSTR(MP_QSTR_retained_owners), MP_ROM_PTR(&retained_owners_obj) },
    { MP_ROM_QSTR(MP_QSTR_retained_call), MP_ROM_PTR(&retained_call_obj) },
    { MP_ROM_QSTR(MP_QSTR_lookup), MP_ROM_PTR(&lookup_obj) },
    { MP_ROM_QSTR(MP_QSTR_audiopump_probe), MP_ROM_PTR(&audiopump_probe_obj) },
    { MP_ROM_QSTR(MP_QSTR_audiopump_found), MP_ROM_PTR(&audiopump_found_obj) },
    { MP_ROM_QSTR(MP_QSTR_mic_pull_enable), MP_ROM_PTR(&mic_pull_enable_obj) },
    { MP_ROM_QSTR(MP_QSTR_mic_pull_count), MP_ROM_PTR(&mic_pull_count_obj) },
    { MP_ROM_QSTR(MP_QSTR_fake_pump_api), MP_ROM_PTR(&fake_pump_obj) },
};
static MP_DEFINE_CONST_DICT(globals_dict, globals_table);

const mp_obj_module_t module_api_test = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&globals_dict,
};
MP_REGISTER_MODULE(MP_QSTR_module_api_test, module_api_test);
