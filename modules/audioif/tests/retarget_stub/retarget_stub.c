// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Copyright (c) 2027 PyDevices

#include "py/runtime.h"
#include "py/nlr.h"
#include "audiopump/audiopump.h"

void __real_audiopump_c_retarget(mp_obj_t sample, int loop);
void __wrap_audiopump_c_retarget(mp_obj_t sample, int loop);

bool __real_audiopump_c_park_in_write(uint32_t timeout_us);
bool __wrap_audiopump_c_park_in_write(uint32_t timeout_us);

// Run a one-shot Python callback at the driver's wait boundary, before the
// real join. This can also propagate an exception, as mp_hal_delay_ms can.
bool __real_audiopump_c_join(uint32_t timeout_ms);
bool __wrap_audiopump_c_join(uint32_t timeout_ms);
bool __real_audiopump_c_join_generation(uint32_t generation, uint32_t timeout_ms)
    __attribute__((weak));
bool __wrap_audiopump_c_join_generation(uint32_t generation, uint32_t timeout_ms);

bool __real_audiopump_i2s_have(void);
bool __wrap_audiopump_i2s_have(void);
void __real_audiopump_i2s_shutdown(void);
void __wrap_audiopump_i2s_shutdown(void);

static bool fake_i2s;
static unsigned shutdowns;

bool __wrap_audiopump_i2s_have(void) {
    return fake_i2s || __real_audiopump_i2s_have();
}

void __wrap_audiopump_i2s_shutdown(void) {
    if (fake_i2s) {
        shutdowns++;
    } else {
        __real_audiopump_i2s_shutdown();
    }
}

static mp_obj_t set_fake_i2s(mp_obj_t enabled) {
    fake_i2s = mp_obj_is_true(enabled);
    shutdowns = 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(set_fake_i2s_obj, set_fake_i2s);

static mp_obj_t i2s_shutdowns(void) {
    return MP_OBJ_NEW_SMALL_INT(shutdowns);
}
static MP_DEFINE_CONST_FUN_OBJ_0(i2s_shutdowns_obj, i2s_shutdowns);

static bool park_timeout;

MP_REGISTER_ROOT_POINTER(mp_obj_t retarget_stub_error);
MP_REGISTER_ROOT_POINTER(mp_obj_t retarget_stub_join_callback);

static mp_obj_t arm_join(mp_obj_t callback) {
    MP_STATE_VM(retarget_stub_join_callback) = callback;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(arm_join_obj, arm_join);

static void run_join_callback(uint32_t timeout_ms) {
    mp_obj_t callback = MP_STATE_VM(retarget_stub_join_callback);
    if (timeout_ms != 0 && callback != MP_OBJ_NULL) {
        MP_STATE_VM(retarget_stub_join_callback) = MP_OBJ_NULL;
        mp_call_function_0(callback);
    }
}

bool __wrap_audiopump_c_join(uint32_t timeout_ms) {
    run_join_callback(timeout_ms);
    return __real_audiopump_c_join(timeout_ms);
}

bool __wrap_audiopump_c_join_generation(uint32_t generation, uint32_t timeout_ms) {
    run_join_callback(timeout_ms);
    return __real_audiopump_c_join_generation(generation, timeout_ms);
}

static mp_obj_t arm(mp_obj_t error) {
    MP_STATE_VM(retarget_stub_error) = error;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(arm_obj, arm);

void __wrap_audiopump_c_retarget(mp_obj_t sample, int loop) {
    mp_obj_t error = MP_STATE_VM(retarget_stub_error);
    if (error != MP_OBJ_NULL) {
        MP_STATE_VM(retarget_stub_error) = MP_OBJ_NULL;
        nlr_raise(error);
    }
    __real_audiopump_c_retarget(sample, loop);
}

static mp_obj_t arm_park_timeout(void) {
    park_timeout = true;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(arm_park_timeout_obj, arm_park_timeout);

bool __wrap_audiopump_c_park_in_write(uint32_t timeout_us) {
    if (park_timeout) {
        park_timeout = false;
        return false;
    }
    return __real_audiopump_c_park_in_write(timeout_us);
}

static const mp_rom_map_elem_t globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_retarget_stub) },
    { MP_ROM_QSTR(MP_QSTR_set_fake_i2s), MP_ROM_PTR(&set_fake_i2s_obj) },
    { MP_ROM_QSTR(MP_QSTR_i2s_shutdowns), MP_ROM_PTR(&i2s_shutdowns_obj) },
    { MP_ROM_QSTR(MP_QSTR_arm_join), MP_ROM_PTR(&arm_join_obj) },
    { MP_ROM_QSTR(MP_QSTR_arm), MP_ROM_PTR(&arm_obj) },
    { MP_ROM_QSTR(MP_QSTR_arm_park_timeout), MP_ROM_PTR(&arm_park_timeout_obj) },
};
static MP_DEFINE_CONST_DICT(globals_dict, globals_table);

const mp_obj_module_t retarget_stub = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&globals_dict,
};
MP_REGISTER_MODULE(MP_QSTR_retarget_stub, retarget_stub);
