// SPDX-License-Identifier: MIT
// JpegEncoder's method table and type, in the form the native module's
// generated init reads (natmod/gen_init.py). Included by jpegio_enc.c after
// the methods it names.

static const mp_rom_map_elem_t jpegio_jpegencoder_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_encode), MP_ROM_PTR(&jpegio_jpegencoder_encode_obj) },
};
static MP_DEFINE_CONST_DICT(jpegio_jpegencoder_locals_dict, jpegio_jpegencoder_locals_dict_table);

MP_DEFINE_CONST_OBJ_TYPE(
    jpegio_jpegencoder_type,
    MP_QSTR_JpegEncoder,
    MP_TYPE_FLAG_NONE,
    make_new, jpegio_jpegencoder_make_new,
    attr, jpegio_jpegencoder_attr,
    locals_dict, &jpegio_jpegencoder_locals_dict
    );
