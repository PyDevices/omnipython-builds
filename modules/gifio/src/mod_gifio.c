// gifio for MicroPython: play and write animated GIFs, after CircuitPython's
// gifio.
//
//   with gifio.OnDiskGif("clip.gif") as gif:
//       delay = gif.next_frame()            # composites into gif.bitmap, RGB565
//   with gifio.GifWriter("out.gif", 120, 80, gifio.RGB565) as writer:
//       writer.add_frame(buffer, 0.1)
//
// The engine is gifio_core.c, on the AnimatedGIF decoder in
// third_party/animatedgif. This file is all of the MicroPython in the module:
// the two classes, their memory and the file's stream.
//
// A port of CircuitPython's shared-bindings/gifio:
//   Copyright (c) 2021 Jeff Epler for Adafruit Industries
//   Copyright (c) 2023 Mark Komus
//
// SPDX-License-Identifier: MIT

#include <string.h>

#include "py/builtin.h"
#include "py/mperrno.h"
#include "py/obj.h"
#include "py/objstr.h"
#include "py/runtime.h"
#include "py/stream.h"

#include "gifio_core.h"

// Argument tables for mp_arg_parse_all. Constant in a firmware build; a native
// .mpy builds them on the stack, because its qstrs aren't constants.
#if MICROPY_ENABLE_DYNRUNTIME
#define GIFIO_ARG_TABLE const
#else
#define GIFIO_ARG_TABLE static const
#endif

// Seconds as a float from milliseconds, and add_frame()'s delay as hundredths
// of a second. A native .mpy does both through the interpreter's own
// arithmetic, so the file holds no floating point: one file then runs on a
// chip with a floating-point unit and on one without, such as the ESP32-S2,
// whichever way the firmware passes floats.
#if MICROPY_ENABLE_DYNRUNTIME
static mp_obj_t gifio_seconds(int32_t ms) {
    return mp_binary_op(MP_BINARY_OP_TRUE_DIVIDE, mp_obj_new_int(ms), MP_OBJ_NEW_SMALL_INT(1000));
}

static int gifio_delay_cs(mp_obj_t delay_in) {
    mp_obj_t delay = mp_call_function_1(mp_load_global(MP_QSTR_float), delay_in);
    // Written so that a delay that is not a number is refused too.
    if (mp_binary_op(MP_BINARY_OP_MORE_EQUAL, delay, MP_OBJ_NEW_SMALL_INT(0)) != mp_const_true) {
        return -1;
    }
    if (mp_binary_op(MP_BINARY_OP_MORE, delay, MP_OBJ_NEW_SMALL_INT(655)) == mp_const_true) {
        return 65536;
    }
    // int((delay * 200 + 1) / 2) is int(delay * 100 + 0.5), bit for bit.
    mp_obj_t x = mp_binary_op(MP_BINARY_OP_MULTIPLY, delay, MP_OBJ_NEW_SMALL_INT(200));
    x = mp_binary_op(MP_BINARY_OP_ADD, x, MP_OBJ_NEW_SMALL_INT(1));
    x = mp_binary_op(MP_BINARY_OP_TRUE_DIVIDE, x, MP_OBJ_NEW_SMALL_INT(2));
    return mp_obj_get_int(mp_call_function_1(mp_load_global(MP_QSTR_int), x));
}
#else
static mp_obj_t gifio_seconds(int32_t ms) {
    return mp_obj_new_float((mp_float_t)ms / 1000);
}

static int gifio_delay_cs(mp_obj_t delay_in) {
    mp_float_t delay = mp_obj_get_float(delay_in);
    // Written so that a delay that is not a number is refused too.
    if (!(delay >= 0)) {
        return -1;
    }
    if (delay > 655) {
        return 65536;
    }
    return (int)(delay * 100 + MICROPY_FLOAT_CONST(0.5));
}
#endif

static MP_NORETURN void gifio_raise_deinited(void) {
    mp_raise_ValueError(MP_ERROR_TEXT("Object has been deinitialized and can no longer be used. Create a new object."));
}

// `file` as a binary stream that can do `ops`: a path is opened in `mode`, and
// *own says the stream is ours to close.
static mp_obj_t gifio_open(mp_obj_t file, qstr mode, int ops, bool *own) {
    *own = false;
    if (mp_obj_is_str(file)) {
        mp_obj_t args[2] = { file, MP_OBJ_NEW_QSTR(mode) };
        file = mp_builtin_open(2, args, (mp_map_t *)&mp_const_empty_map);
        *own = true;
    }
    const mp_stream_p_t *stream = mp_get_stream_raise(file, ops | MP_STREAM_OP_IOCTL);
    if (stream->is_text) {
        if (*own) {
            mp_stream_close(file);
        }
        mp_raise_TypeError(MP_ERROR_TEXT("file must be a file opened in byte mode"));
    }
    return file;
}

// --- OnDiskGif -----------------------------------------------------------------

typedef struct {
    mp_obj_base_t base;
    mp_obj_t file;              // MP_OBJ_NULL once deinited
    mp_obj_t bitmap;            // a bytearray of width * height RGB565 pixels
    gifio_reader_t *reader;     // the decoder and its tables
    uint16_t *saved;            // a second canvas, when a frame restores what it covered
    uint8_t *line;              // one line of palette indices
    bool own_file;
} gifio_ondiskgif_obj_t;

// The decoder's file callbacks. The stream is in fHandle. An OSError leaves
// straight through the decoder, which holds nothing that needs releasing.
static int32_t gifio_read_cb(GIFFILE *f, uint8_t *buf, int32_t len) {
    if (len <= 0) {
        return 0;
    }
    int err = 0;
    mp_uint_t n = mp_stream_rw(MP_OBJ_FROM_PTR(f->fHandle), buf, len, &err, MP_STREAM_RW_READ);
    if (err != 0) {
        mp_raise_OSError(err);
    }
    if (n > (mp_uint_t)len) {
        // A stream object that says it read more than it was asked for.
        mp_raise_OSError(MP_EIO);
    }
    f->iPos += n;
    return n;
}

static int32_t gifio_seek_cb(GIFFILE *f, int32_t position) {
    if (position < 0) {
        position = 0;
    } else if (position > f->iSize) {
        position = f->iSize;
    }
    int err = 0;
    if (mp_stream_seek(MP_OBJ_FROM_PTR(f->fHandle), position, MP_SEEK_SET, &err) == (mp_off_t)-1) {
        mp_raise_OSError(err);
    }
    f->iPos = position;
    return position;
}

static void gifio_ondiskgif_release(gifio_ondiskgif_obj_t *self) {
    if (self->reader != NULL) {
        size_t pixels = (size_t)self->reader->info.width * self->reader->info.height;
        if (self->saved != NULL) {
            m_del(uint16_t, self->saved, pixels);
        }
        if (self->line != NULL) {
            m_del(uint8_t, self->line, self->reader->info.width);
        }
        m_del_obj(gifio_reader_t, self->reader);
    }
    self->reader = NULL;
    self->saved = NULL;
    self->line = NULL;
    mp_obj_t file = self->file;
    self->file = MP_OBJ_NULL;
    if (file != MP_OBJ_NULL && self->own_file) {
        mp_stream_close(file);
    }
}

// The size, scan and allocations of a new OnDiskGif whose file is open.
static void gifio_ondiskgif_setup(gifio_ondiskgif_obj_t *self) {
    int err = 0;
    mp_off_t size = mp_stream_seek(self->file, 0, MP_SEEK_END, &err);
    if (size == (mp_off_t)-1) {
        mp_raise_OSError(err);
    }
    if (size > 0x7fffffff) {
        mp_raise_ValueError(MP_ERROR_TEXT("gifio: the file is too large"));
    }
    self->reader = m_new_obj(gifio_reader_t);
    gifio_reader_init(self->reader, gifio_read_cb, gifio_seek_cb, MP_OBJ_TO_PTR(self->file), (int32_t)size);
    const char *why = gifio_reader_scan(self->reader);
    if (why != NULL) {
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("gifio: %s"), why);
    }
    const gifio_info_t *info = &self->reader->info;
    size_t pixels = (size_t)info->width * info->height;
    self->line = m_new(uint8_t, info->width);
    if (info->restores_previous) {
        self->saved = m_new(uint16_t, pixels);
    }
    // m_new and memset: a native .mpy has no m_new0.
    uint16_t *canvas = m_new(uint16_t, pixels);
    memset(canvas, 0, pixels * 2);
    self->bitmap = mp_obj_new_bytearray_by_ref(pixels * 2, canvas);
    gifio_reader_attach(self->reader, canvas, self->saved, self->line);
}

static mp_obj_t gifio_ondiskgif_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    mp_arg_check_num(n_args, n_kw, 1, 1, false);
    gifio_ondiskgif_obj_t *self = mp_obj_malloc(gifio_ondiskgif_obj_t, type);
    self->bitmap = mp_const_none;
    self->reader = NULL;
    self->saved = NULL;
    self->line = NULL;
    self->file = gifio_open(all_args[0], MP_QSTR_rb, MP_STREAM_OP_READ, &self->own_file);
    nlr_buf_t nlr;
    if (nlr_push(&nlr) == 0) {
        gifio_ondiskgif_setup(self);
        nlr_pop();
    } else {
        // Not a GIF, or no memory for it: give back what was taken, the
        // file included.
        gifio_ondiskgif_release(self);
        nlr_raise(MP_OBJ_FROM_PTR(nlr.ret_val));
    }
    return MP_OBJ_FROM_PTR(self);
}

static gifio_ondiskgif_obj_t *gifio_ondiskgif_live(mp_obj_t self_in) {
    gifio_ondiskgif_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (self->file == MP_OBJ_NULL) {
        gifio_raise_deinited();
    }
    return self;
}

// next_frame() -> float: composite the next frame into bitmap; how long to show it
static mp_obj_t gifio_ondiskgif_next_frame(mp_obj_t self_in) {
    gifio_ondiskgif_obj_t *self = gifio_ondiskgif_live(self_in);
    const gifio_info_t *info = &self->reader->info;
    // A bytearray can be resized, which moves it.
    mp_buffer_info_t b;
    mp_get_buffer_raise(self->bitmap, &b, MP_BUFFER_WRITE);
    if (b.len != (size_t)info->width * info->height * 2) {
        mp_raise_ValueError(MP_ERROR_TEXT("gifio: bitmap was resized"));
    }
    self->reader->canvas = b.buf;
    int32_t delay_ms = 0;
    const char *why = gifio_reader_next(self->reader, &delay_ms);
    if (why != NULL) {
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("gifio: %s"), why);
    }
    return gifio_seconds(delay_ms);
}
static MP_DEFINE_CONST_FUN_OBJ_1(gifio_ondiskgif_next_frame_obj, gifio_ondiskgif_next_frame);

static mp_obj_t gifio_ondiskgif_deinit(mp_obj_t self_in) {
    gifio_ondiskgif_release(MP_OBJ_TO_PTR(self_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(gifio_ondiskgif_deinit_obj, gifio_ondiskgif_deinit);

static mp_obj_t gifio_ondiskgif___exit__(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    gifio_ondiskgif_release(MP_OBJ_TO_PTR(args[0]));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(gifio_ondiskgif___exit___obj, 4, 4, gifio_ondiskgif___exit__);

static void gifio_ondiskgif_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    if (dest[0] != MP_OBJ_NULL) {
        return;                         // nothing here can be set
    }
    if (attr != MP_QSTR_width && attr != MP_QSTR_height && attr != MP_QSTR_bitmap
        && attr != MP_QSTR_palette && attr != MP_QSTR_duration && attr != MP_QSTR_frame_count
        && attr != MP_QSTR_min_delay && attr != MP_QSTR_max_delay) {
        dest[1] = MP_OBJ_SENTINEL;      // the methods
        return;
    }
    gifio_ondiskgif_obj_t *self = gifio_ondiskgif_live(self_in);
    const gifio_info_t *info = &self->reader->info;
    if (attr == MP_QSTR_width) {
        dest[0] = MP_OBJ_NEW_SMALL_INT(info->width);
    } else if (attr == MP_QSTR_height) {
        dest[0] = MP_OBJ_NEW_SMALL_INT(info->height);
    } else if (attr == MP_QSTR_bitmap) {
        dest[0] = self->bitmap;
    } else if (attr == MP_QSTR_palette) {
        dest[0] = mp_const_none;
    } else if (attr == MP_QSTR_frame_count) {
        dest[0] = mp_obj_new_int(info->frame_count);
    } else if (attr == MP_QSTR_duration) {
        dest[0] = gifio_seconds(info->duration_ms);
    } else if (attr == MP_QSTR_min_delay) {
        dest[0] = gifio_seconds(info->min_delay_ms);
    } else {
        dest[0] = gifio_seconds(info->max_delay_ms);
    }
}

#if !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t gifio_ondiskgif_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_next_frame), MP_ROM_PTR(&gifio_ondiskgif_next_frame_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&gifio_ondiskgif_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___enter__), MP_ROM_PTR(&mp_identity_obj) },
    { MP_ROM_QSTR(MP_QSTR___exit__), MP_ROM_PTR(&gifio_ondiskgif___exit___obj) },
};
static MP_DEFINE_CONST_DICT(gifio_ondiskgif_locals, gifio_ondiskgif_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    gifio_ondiskgif_type,
    MP_QSTR_OnDiskGif,
    MP_TYPE_FLAG_NONE,
    make_new, gifio_ondiskgif_make_new,
    attr, gifio_ondiskgif_attr,
    locals_dict, &gifio_ondiskgif_locals
    );
#endif

// --- GifWriter -----------------------------------------------------------------

// Eight sub-blocks go to the file at a time.
#define GIFIO_WRITER_BUF (8 * (GIFIO_BLOCK_PIXELS + 2))

typedef struct {
    mp_obj_base_t base;
    mp_obj_t file;              // MP_OBJ_NULL once deinited
    int width, height;
    int colorspace;
    bool dither;
    bool own_file;
    uint8_t buf[GIFIO_WRITER_BUF];
} gifio_gifwriter_obj_t;

static void gifio_gifwriter_write(gifio_gifwriter_obj_t *self, size_t len) {
    int err = 0;
    mp_uint_t n = mp_stream_rw(self->file, self->buf, len, &err, MP_STREAM_RW_WRITE);
    if (err == 0 && n != len) {
        err = MP_EIO;
    }
    if (err != 0) {
        mp_raise_OSError(err);
    }
}

static mp_obj_t gifio_gifwriter_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *all_args) {
    enum { ARG_file, ARG_width, ARG_height, ARG_colorspace, ARG_loop, ARG_dither };
    GIFIO_ARG_TABLE mp_arg_t allowed[] = {
        { MP_QSTR_file, MP_ARG_OBJ | MP_ARG_REQUIRED, { .u_obj = MP_OBJ_NULL } },
        { MP_QSTR_width, MP_ARG_INT | MP_ARG_REQUIRED, { .u_int = 0 } },
        { MP_QSTR_height, MP_ARG_INT | MP_ARG_REQUIRED, { .u_int = 0 } },
        { MP_QSTR_colorspace, MP_ARG_INT | MP_ARG_REQUIRED, { .u_int = 0 } },
        { MP_QSTR_loop, MP_ARG_BOOL, { .u_bool = true } },
        { MP_QSTR_dither, MP_ARG_BOOL, { .u_bool = false } },
    };
    mp_arg_val_t a[MP_ARRAY_SIZE(allowed)];
    mp_arg_parse_all_kw_array(n_args, n_kw, all_args, MP_ARRAY_SIZE(allowed), allowed, a);
    mp_int_t width = a[ARG_width].u_int, height = a[ARG_height].u_int;
    if (width < 1 || width > 65535 || height < 1 || height > 65535) {
        mp_raise_ValueError(MP_ERROR_TEXT("width and height must be 1..65535"));
    }
    if (gifio_canvas_too_large(width, height)) {
        // Past this, width * height * 2 no longer fits a 32-bit count of bytes.
        mp_raise_ValueError(MP_ERROR_TEXT("gifio: the canvas is too large"));
    }
    if (!gifio_colorspace_ok(a[ARG_colorspace].u_int)) {
        mp_raise_TypeError(MP_ERROR_TEXT("unsupported colorspace for GifWriter"));
    }
    gifio_gifwriter_obj_t *self = mp_obj_malloc_with_finaliser(gifio_gifwriter_obj_t, type);
    self->file = MP_OBJ_NULL;
    self->width = width;
    self->height = height;
    self->colorspace = a[ARG_colorspace].u_int;
    self->dither = a[ARG_dither].u_bool;
    self->file = gifio_open(a[ARG_file].u_obj, MP_QSTR_wb, MP_STREAM_OP_WRITE, &self->own_file);
    gifio_gifwriter_write(self, gifio_write_header(self->buf, width, height, self->colorspace, a[ARG_loop].u_bool));
    return MP_OBJ_FROM_PTR(self);
}

// add_frame(bitmap, delay=0.1): one more frame, shown for `delay` seconds
static mp_obj_t gifio_gifwriter_add_frame(size_t n_args, const mp_obj_t *pos, mp_map_t *kw) {
    enum { ARG_self, ARG_bitmap, ARG_delay };
    GIFIO_ARG_TABLE mp_arg_t allowed[] = {
        { MP_QSTR_self, MP_ARG_OBJ | MP_ARG_REQUIRED, { .u_obj = MP_OBJ_NULL } },
        { MP_QSTR_bitmap, MP_ARG_OBJ | MP_ARG_REQUIRED, { .u_obj = MP_OBJ_NULL } },
        { MP_QSTR_delay, MP_ARG_OBJ, { .u_obj = MP_OBJ_NULL } },
    };
    mp_arg_val_t a[MP_ARRAY_SIZE(allowed)];
    mp_arg_parse_all(n_args, pos, kw, MP_ARRAY_SIZE(allowed), allowed, a);
    gifio_gifwriter_obj_t *self = MP_OBJ_TO_PTR(a[ARG_self].u_obj);
    if (self->file == MP_OBJ_NULL) {
        gifio_raise_deinited();
    }
    int delay_cs = 10;
    if (a[ARG_delay].u_obj != MP_OBJ_NULL) {
        delay_cs = gifio_delay_cs(a[ARG_delay].u_obj);
    }
    if (delay_cs < 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("delay must be non-negative"));
    }
    if (delay_cs > 65535) {
        mp_raise_ValueError(MP_ERROR_TEXT("delay must be <= 655"));
    }
    mp_buffer_info_t b;
    mp_get_buffer_raise(a[ARG_bitmap].u_obj, &b, MP_BUFFER_READ);
    size_t total = (size_t)self->width * self->height;
    if (b.len < total * gifio_pixel_size(self->colorspace)) {
        mp_raise_msg(&mp_type_IndexError, MP_ERROR_TEXT("bitmap is smaller than width * height pixels"));
    }
    gifio_gifwriter_write(self, gifio_write_frame_header(self->buf, self->width, self->height, delay_cs));
    size_t index = 0;
    while (index < total) {
        gifio_gifwriter_write(self, gifio_write_blocks(self->buf, sizeof(self->buf), b.buf, &index,
            self->width, self->height, self->colorspace, self->dither));
    }
    gifio_gifwriter_write(self, gifio_write_frame_end(self->buf));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(gifio_gifwriter_add_frame_obj, 2, gifio_gifwriter_add_frame);

// deinit(): end the file. A path's file is closed; a stream is flushed and
// left open.
static mp_obj_t gifio_gifwriter_deinit(mp_obj_t self_in) {
    gifio_gifwriter_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (self->file == MP_OBJ_NULL) {
        return mp_const_none;
    }
    mp_obj_t file = self->file;
    self->buf[0] = ';';
    int err = 0;
    mp_uint_t n = mp_stream_rw(file, self->buf, 1, &err, MP_STREAM_RW_WRITE);
    if (err == 0 && n != 1) {
        err = MP_EIO;
    }
    self->file = MP_OBJ_NULL;
    if (self->own_file) {
        mp_stream_close(file);
    } else if (err == 0) {
        const mp_stream_p_t *stream = mp_get_stream(file);
        if (stream->ioctl(file, MP_STREAM_FLUSH, 0, &err) != MP_STREAM_ERROR) {
            err = 0;
        }
    }
    if (err != 0) {
        mp_raise_OSError(err);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(gifio_gifwriter_deinit_obj, gifio_gifwriter_deinit);

static mp_obj_t gifio_gifwriter___exit__(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    return gifio_gifwriter_deinit(args[0]);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(gifio_gifwriter___exit___obj, 4, 4, gifio_gifwriter___exit__);

#if !MICROPY_ENABLE_DYNRUNTIME
static const mp_rom_map_elem_t gifio_gifwriter_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_add_frame), MP_ROM_PTR(&gifio_gifwriter_add_frame_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&gifio_gifwriter_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&gifio_gifwriter_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___enter__), MP_ROM_PTR(&mp_identity_obj) },
    { MP_ROM_QSTR(MP_QSTR___exit__), MP_ROM_PTR(&gifio_gifwriter___exit___obj) },
};
static MP_DEFINE_CONST_DICT(gifio_gifwriter_locals, gifio_gifwriter_locals_table);

MP_DEFINE_CONST_OBJ_TYPE(
    gifio_gifwriter_type,
    MP_QSTR_GifWriter,
    MP_TYPE_FLAG_NONE,
    make_new, gifio_gifwriter_make_new,
    locals_dict, &gifio_gifwriter_locals
    );
#endif

// --- the module ----------------------------------------------------------------

// gifio.__revision__: which gifio this firmware was built from. The build
// passes GIFIO_REVISION (git describe) as a compile definition; a build with no
// git says "unknown" rather than guessing.
#ifndef GIFIO_REVISION
#define GIFIO_REVISION "unknown"
#endif
#if !MICROPY_ENABLE_DYNRUNTIME
static const MP_DEFINE_STR_OBJ(gifio_revision_obj, GIFIO_REVISION);

static const mp_rom_map_elem_t gifio_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_gifio) },
    { MP_ROM_QSTR(MP_QSTR___revision__), MP_ROM_PTR(&gifio_revision_obj) },
    { MP_ROM_QSTR(MP_QSTR_OnDiskGif), MP_ROM_PTR(&gifio_ondiskgif_type) },
    { MP_ROM_QSTR(MP_QSTR_GifWriter), MP_ROM_PTR(&gifio_gifwriter_type) },
    { MP_ROM_QSTR(MP_QSTR_RGB565), MP_ROM_INT(GIFIO_CS_RGB565) },
    { MP_ROM_QSTR(MP_QSTR_RGB565_SWAPPED), MP_ROM_INT(GIFIO_CS_RGB565_SWAPPED) },
    { MP_ROM_QSTR(MP_QSTR_BGR565), MP_ROM_INT(GIFIO_CS_BGR565) },
    { MP_ROM_QSTR(MP_QSTR_BGR565_SWAPPED), MP_ROM_INT(GIFIO_CS_BGR565_SWAPPED) },
    { MP_ROM_QSTR(MP_QSTR_GS8), MP_ROM_INT(GIFIO_CS_GS8) },
    { MP_ROM_QSTR(MP_QSTR_L8), MP_ROM_INT(GIFIO_CS_GS8) },     // CircuitPython's name for it
};
static MP_DEFINE_CONST_DICT(gifio_module_globals, gifio_module_globals_table);

const mp_obj_module_t gifio_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&gifio_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_gifio, gifio_user_cmodule);
#endif
