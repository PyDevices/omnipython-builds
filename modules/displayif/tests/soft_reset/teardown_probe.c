// SPDX-License-Identifier: MIT
// _teardown_probe: what displayif's root pointers hold once the VM is gone.
// watch() registers an exit handler that runs after main() has swept the heap.
// A root pointer still set then is one the next session would follow into freed
// memory, which a soft reset on a board does and a unix process can't.
//
// SPI stands in for machine.SPI. It is in C because MicroPython runs no __del__
// on a class written in Python, and it prints when it is released and when its
// own finaliser runs, so a test can see which went first.

#include <stdlib.h>

#include "py/runtime.h"

static void teardown_probe_report(void) {
    mp_printf(&mp_plat_print, "roots left: spibus=%d sdl2=%d\n",
        MP_STATE_VM(displayif_spibus_live) != MP_OBJ_NULL,
        MP_STATE_VM(usdl2_teardown_guard) != MP_OBJ_NULL);
}

static mp_obj_t teardown_probe_watch(void) {
    atexit(teardown_probe_report);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(teardown_probe_watch_obj, teardown_probe_watch);

typedef struct _teardown_probe_spi_obj_t {
    mp_obj_base_t base;
    char name;
    bool live;
} teardown_probe_spi_obj_t;

static mp_obj_t teardown_probe_spi_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    static char next_name = 'A';
    teardown_probe_spi_obj_t *self = mp_obj_malloc_with_finaliser(teardown_probe_spi_obj_t, type);
    self->name = next_name++;
    self->live = true;
    return MP_OBJ_FROM_PTR(self);
}

static mp_obj_t teardown_probe_spi_nop(size_t n_args, const mp_obj_t *args, mp_map_t *kwargs) {
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(teardown_probe_spi_nop_obj, 1, teardown_probe_spi_nop);

static mp_obj_t teardown_probe_spi_deinit(mp_obj_t self_in) {
    teardown_probe_spi_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (self->live) {
        self->live = false;
        mp_printf(&mp_plat_print, "released %c\n", self->name);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(teardown_probe_spi_deinit_obj, teardown_probe_spi_deinit);

static mp_obj_t teardown_probe_spi_del(mp_obj_t self_in) {
    teardown_probe_spi_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mp_printf(&mp_plat_print, "finalised %c\n", self->name);
    return teardown_probe_spi_deinit(self_in);
}
static MP_DEFINE_CONST_FUN_OBJ_1(teardown_probe_spi_del_obj, teardown_probe_spi_del);

static const mp_rom_map_elem_t teardown_probe_spi_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_init), MP_ROM_PTR(&teardown_probe_spi_nop_obj) },
    { MP_ROM_QSTR(MP_QSTR_write), MP_ROM_PTR(&teardown_probe_spi_nop_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&teardown_probe_spi_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&teardown_probe_spi_del_obj) },
    { MP_ROM_QSTR(MP_QSTR_LSB), MP_ROM_INT(0) },
    { MP_ROM_QSTR(MP_QSTR_MSB), MP_ROM_INT(1) },
};
static MP_DEFINE_CONST_DICT(teardown_probe_spi_locals, teardown_probe_spi_locals_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    teardown_probe_spi_type,
    MP_QSTR_SPI,
    MP_TYPE_FLAG_NONE,
    make_new, teardown_probe_spi_make_new,
    locals_dict, &teardown_probe_spi_locals
    );

static const mp_rom_map_elem_t teardown_probe_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__teardown_probe) },
    { MP_ROM_QSTR(MP_QSTR_watch), MP_ROM_PTR(&teardown_probe_watch_obj) },
    { MP_ROM_QSTR(MP_QSTR_SPI), MP_ROM_PTR(&teardown_probe_spi_type) },
};
static MP_DEFINE_CONST_DICT(teardown_probe_globals, teardown_probe_globals_table);

const mp_obj_module_t teardown_probe_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&teardown_probe_globals,
};
MP_REGISTER_MODULE(MP_QSTR__teardown_probe, teardown_probe_module);
