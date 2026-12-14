// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

#include "module_api.h"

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

static const mp_rom_map_elem_t globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_module_api_test) },
    { MP_ROM_QSTR(MP_QSTR_lookup), MP_ROM_PTR(&lookup_obj) },
};
static MP_DEFINE_CONST_DICT(globals_dict, globals_table);

const mp_obj_module_t module_api_test = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&globals_dict,
};
MP_REGISTER_MODULE(MP_QSTR_module_api_test, module_api_test);
