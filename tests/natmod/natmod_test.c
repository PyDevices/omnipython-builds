// SPDX-License-Identifier: MIT

static mp_obj_t first_item(mp_obj_t seq) {
    size_t len;
    mp_obj_t *items;
    mp_obj_get_array(seq, &len, &items);
    return len ? items[0] : mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(first_item_obj, first_item);

mp_obj_t mpy_init(mp_obj_fun_bc_t *self, size_t n_args, size_t n_kw, mp_obj_t *args) {
    MP_DYNRUNTIME_INIT_ENTRY
    mp_store_global(MP_QSTR_first_item, MP_OBJ_FROM_PTR(&first_item_obj));
    MP_DYNRUNTIME_INIT_EXIT
}
