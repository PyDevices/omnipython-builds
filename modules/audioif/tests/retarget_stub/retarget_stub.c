// SPDX-License-Identifier: MIT
// SPDX-FileCopyrightText: Copyright (c) 2027 PyDevices

#include "py/runtime.h"
#include "py/nlr.h"
#include "audiopump/audiopump.h"

void __real_audiopump_c_retarget(mp_obj_t sample, int loop);
void __wrap_audiopump_c_retarget(mp_obj_t sample, int loop);

bool __real_audiopump_c_park_in_write(uint32_t timeout_us);
bool __wrap_audiopump_c_park_in_write(uint32_t timeout_us);

static bool park_timeout;

MP_REGISTER_ROOT_POINTER(mp_obj_t retarget_stub_error);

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
    { MP_ROM_QSTR(MP_QSTR_arm), MP_ROM_PTR(&arm_obj) },
    { MP_ROM_QSTR(MP_QSTR_arm_park_timeout), MP_ROM_PTR(&arm_park_timeout_obj) },
};
static MP_DEFINE_CONST_DICT(globals_dict, globals_table);

const mp_obj_module_t retarget_stub = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&globals_dict,
};
MP_REGISTER_MODULE(MP_QSTR_retarget_stub, retarget_stub);
