# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Host C tests for USB device isochronous IN stream retries and DWC2 parity.

Compiles MicroPython's streaming endpoint runtime (shared/tinyusb/mp_usbd_runtime.c
and extmod/machine_usb_device.c's stream_stats) and TinyUSB's Synopsys DWC2 device
driver (src/portable/synopsys/dwc2/dcd_dwc2.c) with the host C compiler against
stub MicroPython and DWC2 register environments.

Skips cleanly when micropython/ (or $MICROPYTHON) or deps/espressif__tinyusb/
(or $TINYUSB) is absent, unless OMNIPYTHON_REQUIRE_MICROPYTHON or
OMNIPYTHON_REQUIRE_TINYUSB is set.

    PYTHONPATH=tests python3 -m unittest test_usbd_iso_in -v
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "scripts"))
import pins  # noqa: E402

MICROPYTHON = Path(os.environ.get("MICROPYTHON", HERE / "micropython"))
TINYUSB = Path(os.environ.get("TINYUSB", HERE / "deps" / "espressif__tinyusb"))
CC = os.environ.get("CC", "cc")


def _extract_and_patch(repo, commit, files, patch_dir, exclude_patch=None, work=None):
    """Extract `files` at `commit` from `repo` and apply patches touching them."""
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    for rel in files:
        res = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "blob", f"{commit}:{rel}"],
            capture_output=True,
        )
        if res.returncode == 0:
            dst = work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(res.stdout)
    wanted = set(files)
    for patch in sorted(patch_dir.glob("*.patch")):
        if exclude_patch and patch.name.startswith(exclude_patch):
            continue
        text = patch.read_text(errors="replace")
        touched = {
            m.group(1)
            for m in re.finditer(r"^(?:---|\+\+\+) [ab]/(.+?)(?:\t.*)?$", text, re.M)
            if m.group(1) != "/dev/null"
        }
        if not (touched & wanted):
            continue
        inc = [f"--include={rel}" for rel in sorted(touched & wanted)]
        subprocess.run(["git", "-C", str(work), "apply", *inc, str(patch)], check=True)


MP_STUB_HEADERS = {
    "py/mpconfig.h": """\
#ifndef TEST_MPCONFIG_H
#define TEST_MPCONFIG_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef intptr_t mp_int_t;
typedef uintptr_t mp_uint_t;
typedef unsigned int uint;
#define MICROPY_HW_ENABLE_USBDEV (1)
#define MICROPY_HW_ENABLE_USB_RUNTIME_DEVICE (1)
#define MICROPY_HW_USB_CDC (0)
#define MICROPY_PY_THREAD (0)
#define MICROPY_PY_THREAD_GIL (1)
#define CFG_TUD_CDC (0)
#define CFG_TUD_MSC (0)
#define CFG_TUD_NCM (0)
#define MICROPY_HW_USB_NCM_BUILTIN (0)
#define CFG_TUD_MAX_SPEED (0x0200)
#define OPT_MODE_HIGH_SPEED (0x0200)
#define CFG_TUD_ENDPPOINT_MAX (8)
#define USBD_ITF_BUILTIN_MAX (0)
#define TUD_OPT_RHPORT (0)
#define TUD_CONFIG_DESC_LEN (9)
#define TUD_CDC_DESC_LEN (0)
#define TUD_MSC_DESC_LEN (0)
#define TUD_CDC_NCM_DESC_LEN (0)
#define TUSB_VERSION_NUMBER (2100)
#define MP_ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#ifndef MIN
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#endif
#endif
""",
    "py/obj.h": """\
#ifndef TEST_PY_OBJ_H
#define TEST_PY_OBJ_H
#include <assert.h>
#include <setjmp.h>
#include <stdlib.h>
#include "py/mpconfig.h"

typedef void *mp_obj_t;
typedef const void *mp_const_obj_t;

typedef struct _mp_obj_type_t {
    const char *name;
} mp_obj_type_t;

typedef struct _mp_obj_base_t {
    const mp_obj_type_t *type;
} mp_obj_base_t;

typedef struct _mp_rom_map_elem_t {
    uintptr_t key;
    const void *value;
} mp_rom_map_elem_t;

typedef struct _mp_obj_dict_t {
    const mp_rom_map_elem_t *table;
    size_t len;
} mp_obj_dict_t;

typedef struct _mp_obj_tuple_t {
    mp_obj_base_t base;
    size_t len;
    mp_obj_t items[];
} mp_obj_tuple_t;

typedef struct _mp_obj_int_val_t {
    mp_obj_base_t base;
    mp_int_t val;
} mp_obj_int_val_t;

#define MP_OBJ_NULL ((mp_obj_t)0)
#define MP_OBJ_SENTINEL ((mp_obj_t)1)
extern int mp_none_sentinel, mp_false_sentinel, mp_true_sentinel;
#define mp_const_none ((mp_obj_t)&mp_none_sentinel)
#define mp_const_false ((mp_obj_t)&mp_false_sentinel)
#define mp_const_true ((mp_obj_t)&mp_true_sentinel)

#define MP_OBJ_TO_PTR(o) ((void *)(o))
#define MP_OBJ_FROM_PTR(p) ((mp_obj_t)(p))

enum {
    MP_QSTR_Ring = 1,
    MP_QSTR_PacketBuffer,
    MP_QSTR_any,
    MP_QSTR_readinto,
    MP_QSTR_write,
    MP_QSTR_stats,
    MP_QSTR___del__,
};
#define MP_ROM_QSTR(q) ((uintptr_t)(q))
#define MP_ROM_PTR(p) ((const void *)(p))
#define MP_TYPE_FLAG_NONE (0)

#define MP_DEFINE_CONST_FUN_OBJ_1(obj_name, fun_name) \
    const void *const obj_name = (const void *)&(fun_name)
#define MP_DEFINE_CONST_FUN_OBJ_2(obj_name, fun_name) \
    const void *const obj_name = (const void *)&(fun_name)
#define MP_DEFINE_CONST_FUN_OBJ_3(obj_name, fun_name) \
    const void *const obj_name = (const void *)&(fun_name)
#define MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(obj_name, min_args, max_args, fun_name) \
    const void *const obj_name = (const void *)&(fun_name)
#define MP_DEFINE_CONST_DICT(dict_name, table_name) \
    const mp_obj_dict_t dict_name = { table_name, sizeof(table_name) / sizeof((table_name)[0]) }
#define MP_DEFINE_CONST_OBJ_TYPE(type_name, qstr_name, flags, ...) \
    const mp_obj_type_t type_name = { #type_name }

#define mp_obj_malloc(struct_type, obj_type) \
    ((struct_type *)test_mp_obj_malloc(sizeof(struct_type), (obj_type)))
#define mp_obj_malloc_with_finaliser(struct_type, obj_type) \
    ((struct_type *)test_mp_obj_malloc(sizeof(struct_type), (obj_type)))
#define m_new_obj(type) ((type *)calloc(1, sizeof(type)))
#define m_new(type, num) ((type *)calloc((num), sizeof(type)))

void *test_mp_obj_malloc(size_t sz, const mp_obj_type_t *type);
mp_obj_t mp_obj_new_int(mp_int_t v);
mp_obj_t mp_obj_new_int_from_uint(mp_uint_t v);
#define MP_OBJ_NEW_SMALL_INT(v) mp_obj_new_int((mp_int_t)(v))
mp_int_t mp_obj_get_int(mp_const_obj_t arg);
mp_obj_t mp_obj_new_tuple(size_t n, const mp_obj_t *items);
bool mp_obj_is_callable(mp_obj_t o);
bool mp_obj_is_true(mp_obj_t o);
bool mp_obj_is_type(mp_const_obj_t o, const mp_obj_type_t *t);
#endif
""",
    "py/objarray.h": """\
#ifndef TEST_PY_OBJARRAY_H
#define TEST_PY_OBJARRAY_H
#include "py/obj.h"
typedef struct _mp_obj_array_t {
    mp_obj_base_t base;
    size_t len;
    void *items;
} mp_obj_array_t;
mp_obj_t mp_obj_new_bytearray_by_ref(size_t n, void *items);
#endif
""",
    "py/objstr.h": "#ifndef TEST_PY_OBJSTR_H\n#define TEST_PY_OBJSTR_H\n#endif\n",
    "py/gc.h": "#ifndef TEST_PY_GC_H\n#define TEST_PY_GC_H\nstatic inline void gc_collect(void) {}\n#endif\n",
    "py/mperrno.h": "#ifndef TEST_PY_MPERRNO_H\n#define TEST_PY_MPERRNO_H\n#define MP_ENODEV (19)\n#endif\n",
    "py/mphal.h": "#ifndef TEST_PY_MPHAL_H\n#define TEST_PY_MPHAL_H\nstatic inline void mp_hal_delay_ms(unsigned ms) { (void)ms; }\n#endif\n",
    "py/runtime.h": """\
#ifndef TEST_PY_RUNTIME_H
#define TEST_PY_RUNTIME_H
#include <setjmp.h>
#include "py/obj.h"
#include "py/objarray.h"

typedef struct _nlr_buf_t {
    jmp_buf buf;
    void *ret_val;
} nlr_buf_t;
#define nlr_push(n) (0)
#define nlr_pop() ((void)0)

typedef struct _mp_sched_node_t {
    int dummy;
} mp_sched_node_t;

typedef struct _mp_buffer_info_t {
    void *buf;
    size_t len;
} mp_buffer_info_t;

#define MP_BUFFER_READ (1)
#define MP_BUFFER_WRITE (2)
#define MP_BUFFER_RW (3)
#define MP_ERROR_TEXT(s) (s)

extern const mp_obj_type_t mp_type_TypeError;
extern const mp_obj_type_t mp_type_KeyError;
extern const mp_obj_type_t mp_type_IndexError;
extern const mp_obj_type_t mp_type_OSError;
extern const mp_obj_type_t mp_type_ValueError;
extern const mp_obj_type_t mp_type_MemoryError;

typedef struct {
    mp_obj_t usbd;
} test_mp_state_vm_t;
extern test_mp_state_vm_t test_mp_state_vm;
#define MP_STATE_VM(x) (test_mp_state_vm.x)

extern int mp_plat_print;
void mp_arg_check_num(size_t n_args, size_t n_kw, size_t n_min, size_t n_max, bool takes_kw);
bool mp_get_buffer(mp_obj_t obj, mp_buffer_info_t *bufinfo, mp_uint_t flags);
void mp_get_buffer_raise(mp_obj_t obj, mp_buffer_info_t *bufinfo, mp_uint_t flags);
mp_obj_t mp_call_function_n_kw(mp_obj_t fun, size_t n_args, size_t n_kw, const mp_obj_t *args);
mp_obj_t mp_obj_subscr(mp_obj_t base, mp_obj_t index, mp_obj_t val);
mp_obj_t mp_obj_new_exception_msg(const mp_obj_type_t *exc_type, const char *msg);
mp_obj_t mp_obj_new_exception_arg1(const mp_obj_type_t *exc_type, mp_obj_t arg);
void mp_raise_TypeError(const char *msg) __attribute__((noreturn));
void mp_raise_ValueError(const char *msg) __attribute__((noreturn));
void mp_raise_msg(const mp_obj_type_t *exc_type, const char *msg) __attribute__((noreturn));
void mp_raise_msg_varg(const mp_obj_type_t *exc_type, const char *fmt, ...) __attribute__((noreturn));
void m_malloc_fail(size_t num_bytes) __attribute__((noreturn));
void mp_sched_lock(void);
void mp_sched_unlock(void);
void mp_obj_print_exception(const void *print, mp_obj_t exc);
void mp_printf(const void *print, const char *fmt, ...);
#endif
""",
    "esp_attr.h": "#ifndef TEST_ESP_ATTR_H\n#define TEST_ESP_ATTR_H\n#define IRAM_ATTR\n#define DRAM_ATTR\n#endif\n",
    "esp_heap_caps.h": """\
#ifndef TEST_ESP_HEAP_CAPS_H
#define TEST_ESP_HEAP_CAPS_H
#include <stddef.h>
#define MALLOC_CAP_INTERNAL (1u << 0)
#define MALLOC_CAP_SPIRAM   (1u << 1)
#define MALLOC_CAP_8BIT     (1u << 2)
void *heap_caps_malloc(size_t size, unsigned caps);
void *heap_caps_malloc_prefer(size_t size, size_t num, ...);
void heap_caps_free(void *p);
#endif
""",
    "esp_memory_utils.h": """\
#ifndef TEST_ESP_MEMORY_UTILS_H
#define TEST_ESP_MEMORY_UTILS_H
#include <stdbool.h>
bool esp_ptr_internal(const void *p);
#endif
""",
    "esp_private/cache_utils.h": """\
#ifndef TEST_CACHE_UTILS_H
#define TEST_CACHE_UTILS_H
#include <stdbool.h>
bool spi_flash_cache_enabled(void);
#endif
""",
    "tusb.h": """\
#ifndef TEST_TUSB_H
#define TEST_TUSB_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    TUSB_DIR_OUT = 0,
    TUSB_DIR_IN = 1,
} tusb_dir_t;

typedef enum {
    TUSB_SPEED_FULL = 0,
    TUSB_SPEED_LOW = 1,
    TUSB_SPEED_HIGH = 2,
} tusb_speed_t;

typedef enum {
    XFER_RESULT_SUCCESS = 0,
    XFER_RESULT_FAILED = 1,
    XFER_RESULT_STALLED = 2,
    XFER_RESULT_TIMEOUT = 3,
    XFER_RESULT_INVALID = 4,
} xfer_result_t;

enum {
    TUSB_DESC_DEVICE = 1,
    TUSB_DESC_CONFIGURATION = 2,
    TUSB_DESC_INTERFACE = 4,
    TUSB_DESC_ENDPOINT = 5,
    TUSB_DESC_INTERFACE_ASSOCIATION = 11,
};

enum {
    CONTROL_STAGE_SETUP = 0,
    CONTROL_STAGE_DATA = 1,
    CONTROL_STAGE_ACK = 2,
};

typedef struct { uint8_t bLength; uint8_t bDescriptorType; } tusb_desc_device_t;
typedef struct { uint8_t bLength; uint8_t bDescriptorType; } tusb_desc_device_qualifier_t;
typedef struct { uint8_t bLength; uint8_t bDescriptorType; uint16_t wTotalLength; } tusb_desc_configuration_t;
typedef struct {
    uint8_t bLength;
    uint8_t bDescriptorType;
    uint8_t bInterfaceNumber;
    uint8_t bAlternateSetting;
    uint8_t bNumEndpoints;
    uint8_t bInterfaceClass;
    uint8_t bInterfaceSubClass;
} tusb_desc_interface_t;
typedef struct {
    uint8_t bLength;
    uint8_t bDescriptorType;
    uint8_t bFirstInterface;
    uint8_t bInterfaceCount;
} tusb_desc_interface_assoc_t;
typedef struct {
    uint8_t bLength;
    uint8_t bDescriptorType;
    uint8_t bEndpointAddress;
} tusb_desc_endpoint_t;
typedef struct {
    struct { uint8_t recipient : 5; uint8_t type : 2; uint8_t direction : 1; } bmRequestType_bit;
    uint8_t bRequest;
    uint16_t wValue;
    uint16_t wIndex;
    uint16_t wLength;
} tusb_control_request_t;

static inline uint8_t tu_edpt_number(uint8_t addr) { return (uint8_t)(addr & 0x0Fu); }
static inline tusb_dir_t tu_edpt_dir(uint8_t addr) { return (addr & 0x80u) ? TUSB_DIR_IN : TUSB_DIR_OUT; }
static inline uint8_t tu_edpt_addr(uint8_t num, uint8_t dir) { return (uint8_t)(num | (dir ? 0x80u : 0)); }
static inline uint8_t tu_desc_type(const void *p) { return ((const uint8_t *)p)[1]; }
static inline const uint8_t *tu_desc_next(const void *p) { return (const uint8_t *)p + ((const uint8_t *)p)[0]; }

bool tusb_init(void);
bool tusb_inited(void);
bool tud_inited(void);
bool tud_connected(void);
void tud_connect(void);
void tud_disconnect(void);
void tud_task_ext(uint32_t timeout_ms, bool in_isr);
tusb_speed_t tud_speed_get(void);
bool tud_control_xfer(uint8_t rhport, tusb_control_request_t const *request, void *buffer, uint16_t len);
bool tud_control_status(uint8_t rhport, tusb_control_request_t const *request);
#endif
""",
    "device/dcd.h": "#ifndef TEST_DEVICE_DCD_H\n#define TEST_DEVICE_DCD_H\n#include \"tusb.h\"\n#endif\n",
    "class/cdc/cdc_device.h": "#ifndef TEST_CDC_DEVICE_H\n#define TEST_CDC_DEVICE_H\n#endif\n",
    "device/usbd.h": "#ifndef TEST_DEVICE_USBD_H\n#define TEST_DEVICE_USBD_H\n#include \"tusb.h\"\n#endif\n",
    "device/usbd_pvt.h": """\
#ifndef TEST_DEVICE_USBD_PVT_H
#define TEST_DEVICE_USBD_PVT_H
#include "tusb.h"

typedef struct {
    const char *name;
    void (*init)(void);
    void (*reset)(uint8_t rhport);
    uint16_t (*open)(uint8_t rhport, tusb_desc_interface_t const *itf_desc, uint16_t max_len);
    bool (*control_xfer_cb)(uint8_t rhport, uint8_t stage, tusb_control_request_t const *request);
    bool (*xfer_cb)(uint8_t rhport, uint8_t ep_addr, xfer_result_t result, uint32_t xferred_bytes);
    bool (*xfer_isr)(uint8_t rhport, uint8_t ep_addr, xfer_result_t result, uint32_t xferred_bytes);
    void (*sof)(uint8_t rhport, uint32_t frame_count);
} usbd_class_driver_t;

usbd_class_driver_t const *usbd_app_driver_get_cb(uint8_t *driver_count);
bool usbd_edpt_open(uint8_t rhport, tusb_desc_endpoint_t const *desc_ep);
bool usbd_edpt_xfer(uint8_t rhport, uint8_t ep_addr, uint8_t *buffer, uint16_t total_bytes, bool is_isr);
bool usbd_edpt_busy(uint8_t rhport, uint8_t ep_addr);
void usbd_edpt_stall(uint8_t rhport, uint8_t ep_addr);
#endif
""",
}

MP_HARNESS_C = r"""
#define ESP_PLATFORM 1
#define CONFIG_IDF_TARGET_ESP32P4 1
#define TUP_DCD_ISR_IN_IRAM 1

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

// The DWC2 harness below tests the frame arithmetic. Here, inject two
// skipped slots between the first and second successful completions.
static uint16_t dcd_edpt_iso_in_gap(uint8_t rhport, uint8_t ep, uint16_t *previous) {
    uint16_t gap = *previous == UINT16_MAX ? 0 : 2;
    *previous = 1;
    return gap;
}

#include "shared/tinyusb/mp_usbd_runtime.c"
#include "stream_stats_slice.c"

int mp_none_sentinel, mp_false_sentinel, mp_true_sentinel;
int mp_plat_print;
test_mp_state_vm_t test_mp_state_vm;

const mp_obj_type_t mp_type_TypeError = { "TypeError" };
const mp_obj_type_t mp_type_KeyError = { "KeyError" };
const mp_obj_type_t mp_type_IndexError = { "IndexError" };
const mp_obj_type_t mp_type_OSError = { "OSError" };
const mp_obj_type_t mp_type_ValueError = { "ValueError" };
const mp_obj_type_t mp_type_MemoryError = { "MemoryError" };
const mp_obj_type_t mp_type_usb_device_builtin_default = { "BUILTIN_DEFAULT" };
const mp_obj_type_t mp_type_usb_device_builtin_none = { "BUILTIN_NONE" };
const mp_obj_type_t test_tuple_type = { "tuple" };
const mp_obj_type_t test_int_type = { "int" };
const mp_obj_type_t test_array_type = { "bytearray" };

const tusb_desc_device_t mp_usbd_builtin_desc_dev = { 18, 1 };
const uint8_t mp_usbd_builtin_desc_cfg[MP_USBD_BUILTIN_DESC_CFG_LEN] = { 0 };
const tusb_desc_device_qualifier_t mp_usbd_builtin_desc_qual = { 10, 6 };

typedef struct mem_hdr {
    unsigned caps;
    uint64_t pad;
} mem_hdr_t;

static bool g_cache_enabled = true;

bool spi_flash_cache_enabled(void) { return g_cache_enabled; }

void *heap_caps_malloc(size_t size, unsigned caps) {
    mem_hdr_t *h = (mem_hdr_t *)calloc(1, sizeof(mem_hdr_t) + size);
    if (!h) return NULL;
    h->caps = caps;
    return (void *)(h + 1);
}

void *heap_caps_malloc_prefer(size_t size, size_t num, ...) {
    va_list ap;
    va_start(ap, num);
    unsigned caps = va_arg(ap, unsigned);
    va_end(ap);
    return heap_caps_malloc(size, caps);
}

void heap_caps_free(void *p) {
    if (!p) return;
    free(((mem_hdr_t *)p) - 1);
}

bool esp_ptr_internal(const void *p) {
    if (!p) return false;
    const mem_hdr_t *h = ((const mem_hdr_t *)p) - 1;
    return (h->caps & MALLOC_CAP_INTERNAL) != 0;
}

void *test_mp_obj_malloc(size_t sz, const mp_obj_type_t *type) {
    mp_obj_base_t *b = (mp_obj_base_t *)calloc(1, sz);
    b->type = type;
    return b;
}

mp_obj_t mp_obj_new_int(mp_int_t v) {
    mp_obj_int_val_t *o = (mp_obj_int_val_t *)test_mp_obj_malloc(sizeof(*o), &test_int_type);
    o->val = v;
    return MP_OBJ_FROM_PTR(o);
}

mp_obj_t mp_obj_new_int_from_uint(mp_uint_t v) {
    return mp_obj_new_int((mp_int_t)v);
}

mp_int_t mp_obj_get_int(mp_const_obj_t arg) {
    return ((const mp_obj_int_val_t *)arg)->val;
}

mp_obj_t mp_obj_new_tuple(size_t n, const mp_obj_t *items) {
    mp_obj_tuple_t *t = (mp_obj_tuple_t *)test_mp_obj_malloc(sizeof(*t) + n * sizeof(mp_obj_t), &test_tuple_type);
    t->len = n;
    for (size_t i = 0; i < n; i++) t->items[i] = items[i];
    return MP_OBJ_FROM_PTR(t);
}

mp_obj_t mp_obj_new_bytearray_by_ref(size_t n, void *items) {
    mp_obj_array_t *a = (mp_obj_array_t *)test_mp_obj_malloc(sizeof(*a), &test_array_type);
    a->len = n;
    a->items = items;
    return MP_OBJ_FROM_PTR(a);
}

bool mp_obj_is_callable(mp_obj_t o) { (void)o; return false; }
bool mp_obj_is_true(mp_obj_t o) { return o == mp_const_true; }
bool mp_obj_is_type(mp_const_obj_t o, const mp_obj_type_t *t) {
    return o && ((const mp_obj_base_t *)o)->type == t;
}

void mp_arg_check_num(size_t n_args, size_t n_kw, size_t n_min, size_t n_max, bool takes_kw) {
    (void)n_args; (void)n_kw; (void)n_min; (void)n_max; (void)takes_kw;
}
bool mp_get_buffer(mp_obj_t obj, mp_buffer_info_t *bi, mp_uint_t flags) {
    (void)obj; (void)bi; (void)flags; return false;
}
void mp_get_buffer_raise(mp_obj_t obj, mp_buffer_info_t *bi, mp_uint_t flags) {
    (void)flags;
    mp_obj_array_t *a = (mp_obj_array_t *)MP_OBJ_TO_PTR(obj);
    bi->buf = a->items;
    bi->len = a->len;
}
mp_obj_t mp_call_function_n_kw(mp_obj_t f, size_t na, size_t nk, const mp_obj_t *a) {
    (void)f; (void)na; (void)nk; (void)a; return mp_const_none;
}
mp_obj_t mp_obj_subscr(mp_obj_t b, mp_obj_t i, mp_obj_t v) {
    (void)b; (void)i; (void)v; return mp_const_none;
}
mp_obj_t mp_obj_new_exception_msg(const mp_obj_type_t *t, const char *m) { (void)t; (void)m; return mp_const_none; }
mp_obj_t mp_obj_new_exception_arg1(const mp_obj_type_t *t, mp_obj_t a) { (void)t; (void)a; return mp_const_none; }
void mp_raise_TypeError(const char *msg) { fprintf(stderr, "TypeError: %s\n", msg); abort(); }
void mp_raise_ValueError(const char *msg) { fprintf(stderr, "ValueError: %s\n", msg); abort(); }
void mp_raise_msg(const mp_obj_type_t *t, const char *msg) { fprintf(stderr, "%s: %s\n", t->name, msg); abort(); }
void mp_raise_msg_varg(const mp_obj_type_t *t, const char *fmt, ...) { (void)t; (void)fmt; abort(); }
void m_malloc_fail(size_t n) { (void)n; abort(); }
void mp_sched_lock(void) {}
void mp_sched_unlock(void) {}
void mp_usbd_schedule_task(void) {}
void mp_obj_print_exception(const void *p, mp_obj_t e) { (void)p; (void)e; }
void mp_printf(const void *p, const char *f, ...) { (void)p; (void)f; }

bool tusb_init(void) { return true; }
bool tusb_inited(void) { return true; }
bool tud_inited(void) { return true; }
bool tud_connected(void) { return true; }
void tud_connect(void) {}
void tud_disconnect(void) {}
void tud_task_ext(uint32_t t, bool i) { (void)t; (void)i; }
tusb_speed_t tud_speed_get(void) { return TUSB_SPEED_HIGH; }
bool tud_control_xfer(uint8_t r, tusb_control_request_t const *req, void *b, uint16_t l) {
    (void)r; (void)req; (void)b; (void)l; return true;
}
bool tud_control_status(uint8_t r, tusb_control_request_t const *req) { (void)r; (void)req; return true; }
bool usbd_edpt_open(uint8_t r, tusb_desc_endpoint_t const *d) { (void)r; (void)d; return true; }
void usbd_edpt_stall(uint8_t r, uint8_t ep) { (void)r; (void)ep; }

typedef struct {
    bool busy;
    bool refuse_next;
    uint8_t *buf;
    uint16_t len;
    uint8_t snapshot[1024];
    uint32_t xfer_calls;
} fake_ep_t;

static fake_ep_t g_eps[16][2];

static fake_ep_t *ep_slot(uint8_t ep_addr) {
    return &g_eps[tu_edpt_number(ep_addr)][tu_edpt_dir(ep_addr)];
}

bool usbd_edpt_busy(uint8_t rhport, uint8_t ep_addr) {
    (void)rhport;
    return ep_slot(ep_addr)->busy;
}

bool usbd_edpt_xfer(uint8_t rhport, uint8_t ep_addr, uint8_t *buffer, uint16_t total_bytes, bool is_isr) {
    (void)rhport;
    (void)is_isr;
    fake_ep_t *e = ep_slot(ep_addr);
    if (e->busy || e->refuse_next) {
        e->refuse_next = false;
        return false;
    }
    e->busy = true;
    e->buf = buffer;
    e->len = total_bytes;
    if (total_bytes > 0 && buffer != NULL) {
        memcpy(e->snapshot, buffer, total_bytes);
    }
    e->xfer_calls++;
    return true;
}

static int g_failures = 0;
#define CHECK(cond, fmt, ...) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: " fmt "\n", __func__, __LINE__, ##__VA_ARGS__); \
        g_failures++; \
        return; \
    } \
} while (0)

static mp_obj_usb_device_t make_usbd(void) {
    mp_obj_usb_device_t u;
    memset(&u, 0, sizeof(u));
    for (int i = 0; i < MP_USBD_STREAMS; i++) {
        for (int j = 0; j < 3; j++) {
            u.stream_objs[i][j] = mp_const_none;
        }
    }
    memset(g_eps, 0, sizeof(g_eps));
    g_cache_enabled = true;
    return u;
}

static mp_obj_t make_ring(uint32_t size) {
    mp_obj_t arg = mp_obj_new_int((mp_int_t)size);
    return mp_usbd_ring_make_new(&mp_usbd_ring_type, 1, 0, &arg);
}

static bool read_stats(uint8_t ep, size_t *arity, uint32_t *pkts, uint32_t *bytes, uint32_t *drops, uint32_t *errs, uint32_t *skipped) {
    mp_obj_t res = usb_device_stream_stats(mp_const_none, mp_obj_new_int(ep));
    if (res == mp_const_none) return false;
    const mp_obj_tuple_t *t = (const mp_obj_tuple_t *)MP_OBJ_TO_PTR(res);
    *arity = t->len;
    *pkts = (uint32_t)mp_obj_get_int(t->items[0]);
    *bytes = (uint32_t)mp_obj_get_int(t->items[1]);
    *drops = (uint32_t)mp_obj_get_int(t->items[2]);
    *errs = (t->len >= 4) ? (uint32_t)mp_obj_get_int(t->items[3]) : 0;
    *skipped = (t->len >= 5) ? (uint32_t)mp_obj_get_int(t->items[4]) : 0;
    return true;
}

static void complete_ep(uint8_t ep_addr, xfer_result_t result, uint32_t xferred) {
    uint8_t cnt = 0;
    const usbd_class_driver_t *drv = usbd_app_driver_get_cb(&cnt);
    ep_slot(ep_addr)->busy = false;
    drv->xfer_isr(0, ep_addr, result, xferred);
}

static void test_audio_in_resends_failed_packet_and_counts_errors(void) {
    mp_obj_usb_device_t usbd = make_usbd();
    mp_obj_t ring = make_ring(64);
    const uint8_t p0[4] = { 0x10, 0x11, 0x12, 0x13 };
    const uint8_t p1[4] = { 0x20, 0x21, 0x22, 0x23 };
    CHECK(mp_usbd_ring_put(MP_OBJ_TO_PTR(ring), p0, 4), "put p0");
    CHECK(mp_usbd_ring_put(MP_OBJ_TO_PTR(ring), p1, 4), "put p1");

    const uint8_t ep = 0x81;
    mp_usbd_stream_attach(&usbd, ep, ring, 4, 0);
    fake_ep_t *e = ep_slot(ep);
    CHECK(e->busy && e->len == 4 && memcmp(e->snapshot, p0, 4) == 0, "initial arm p0");

    // Two consecutive bus failures on p0: p0 must be re-armed both times without reading p1.
    complete_ep(ep, XFER_RESULT_FAILED, 0);
    CHECK(e->busy && e->len == 4, "re-armed after 1st failure (len=%u)", e->len);
    CHECK(memcmp(e->snapshot, p0, 4) == 0,
          "1st failure lost p0: sent [%02x %02x %02x %02x] instead of [%02x %02x %02x %02x]",
          e->snapshot[0], e->snapshot[1], e->snapshot[2], e->snapshot[3],
          p0[0], p0[1], p0[2], p0[3]);
    CHECK(mp_usbd_ring_used(MP_OBJ_TO_PTR(ring)) == 4, "p1 must still sit in ring");

    complete_ep(ep, XFER_RESULT_FAILED, 0);
    CHECK(e->busy && e->len == 4 && memcmp(e->snapshot, p0, 4) == 0, "re-armed after 2nd failure");

    // Now p0 succeeds; p1 must be armed next.
    complete_ep(ep, XFER_RESULT_SUCCESS, 4);
    CHECK(e->busy && e->len == 4 && memcmp(e->snapshot, p1, 4) == 0, "p1 armed after p0 succeeded");
    complete_ep(ep, XFER_RESULT_SUCCESS, 4);

    size_t arity = 0;
    uint32_t pkts = 0, bytes = 0, drops = 0, errs = 0, skipped = 0;
    CHECK(read_stats(ep, &arity, &pkts, &bytes, &drops, &errs, &skipped), "stats present");
    CHECK(arity == 5, "stream_stats tuple len=%zu, expected 5 (packets, bytes, drops, errors, skipped)", arity);
    CHECK(pkts == 2 && bytes == 8, "packets=%u bytes=%u, expected 2 and 8", pkts, bytes);
    CHECK(drops == 0, "drops=%u, expected 0 (re-sent packets were late, not lost)", drops);
    CHECK(errs == 2, "errors=%u, expected 2", errs);
    CHECK(skipped == 2, "skipped=%u, expected 2", skipped);

    mp_usbd_stream_attach(&usbd, ep, mp_const_none, 0, 0);
    mp_usbd_stream_attach(&usbd, ep, ring, 4, 0);
    complete_ep(ep, XFER_RESULT_SUCCESS, 0); // Previous stream was still busy.
    complete_ep(ep, XFER_RESULT_SUCCESS, 0);
    CHECK(read_stats(ep, &arity, &pkts, &bytes, &drops, &errs, &skipped), "restart stats");
    CHECK(skipped == 0, "a restart must begin with a new reference frame");

    mp_usbd_stream_attach(&usbd, ep, mp_const_none, 0, 0);
}

static void test_uvc_in_resends_midframe_and_eof_with_header_and_fid_intact(void) {
    mp_obj_usb_device_t usbd = make_usbd();
    mp_obj_t ring = make_ring(64);
    const uint8_t frame0[6] = { 1, 2, 3, 4, 5, 6 };
    const uint8_t frame1[6] = { 7, 8, 9, 10, 11, 12 };
    CHECK(mp_usbd_ring_put(MP_OBJ_TO_PTR(ring), frame0, 6), "put frame0");
    CHECK(mp_usbd_ring_put(MP_OBJ_TO_PTR(ring), frame1, 6), "put frame1");

    const uint8_t ep = 0x82;
    // packet=6 -> 2-byte UVC header + 4 payload bytes, then 2-byte header + 2 payload bytes (EOF).
    mp_usbd_stream_attach(&usbd, ep, ring, 6, 6);
    fake_ep_t *e = ep_slot(ep);
    const uint8_t want0_a[6] = { 2, 0x80, 1, 2, 3, 4 };
    const uint8_t want0_b[4] = { 2, 0x82, 5, 6 };
    const uint8_t want1_a[6] = { 2, 0x81, 7, 8, 9, 10 };

    CHECK(e->len == 6 && memcmp(e->snapshot, want0_a, 6) == 0, "frame0 chunk a");
    complete_ep(ep, XFER_RESULT_FAILED, 0);
    CHECK(e->len == 6 && memcmp(e->snapshot, want0_a, 6) == 0, "frame0 chunk a resent with header");
    complete_ep(ep, XFER_RESULT_SUCCESS, 6);

    // Second chunk carries EOF (0x82) and already toggled s->fid for frame1; failing it must resend EOF intact.
    CHECK(e->len == 4 && memcmp(e->snapshot, want0_b, 4) == 0, "frame0 chunk b (EOF)");
    complete_ep(ep, XFER_RESULT_FAILED, 0);
    CHECK(e->len == 4 && memcmp(e->snapshot, want0_b, 4) == 0, "frame0 chunk b (EOF) resent intact");
    complete_ep(ep, XFER_RESULT_SUCCESS, 4);

    // Frame 1 must now start at byte 7 with FID=1 (0x81).
    CHECK(e->len == 6 && memcmp(e->snapshot, want1_a, 6) == 0, "frame1 starts with toggled FID=1");
    mp_usbd_stream_attach(&usbd, ep, mp_const_none, 0, 0);
}

static void test_feedback_and_stop_and_replace_and_empty_and_cache_off(void) {
    mp_obj_usb_device_t usbd = make_usbd();

    // 1. Feedback endpoint sends latest value rather than stale packet on failure.
    const uint8_t ep_fb = 0x83;
    const uint8_t fb1[4] = { 0x00, 0x00, 0x06, 0x00 };
    const uint8_t fb2[4] = { 0x80, 0x00, 0x06, 0x00 };
    mp_usbd_stream_feedback(&usbd, ep_fb, fb1, 4);
    fake_ep_t *efb = ep_slot(ep_fb);
    CHECK(efb->len == 4 && memcmp(efb->snapshot, fb1, 4) == 0, "fb1 armed");
    mp_usbd_stream_feedback(&usbd, ep_fb, fb2, 4);
    complete_ep(ep_fb, XFER_RESULT_FAILED, 0);
    CHECK(efb->len == 4 && memcmp(efb->snapshot, fb2, 4) == 0, "feedback took updated fb2 instead of stale fb1");
    mp_usbd_stream_feedback(&usbd, ep_fb, NULL, 0);

    // 2. Stopping or replacing a stream while a transfer is pending never resends stale data or steals from new ring.
    const uint8_t ep_in = 0x84;
    mp_obj_t ring_a = make_ring(64);
    mp_obj_t ring_b = make_ring(64);
    const uint8_t old_pkt[4] = { 0xAA, 0xBB, 0xCC, 0xDD };
    const uint8_t new_pkt[4] = { 0x01, 0x02, 0x03, 0x04 };
    mp_usbd_ring_put(MP_OBJ_TO_PTR(ring_a), old_pkt, 4);
    mp_usbd_ring_put(MP_OBJ_TO_PTR(ring_b), new_pkt, 4);

    mp_usbd_stream_attach(&usbd, ep_in, ring_a, 4, 0);
    fake_ep_t *ein = ep_slot(ep_in);
    CHECK(ein->busy && memcmp(ein->snapshot, old_pkt, 4) == 0, "old_pkt armed");

    // Stop and immediately attach ring_b while old_pkt is still busy in the controller.
    mp_usbd_stream_attach(&usbd, ep_in, mp_const_none, 0, 0);
    mp_usbd_stream_attach(&usbd, ep_in, ring_b, 4, 0);
    CHECK(mp_usbd_ring_used(MP_OBJ_TO_PTR(ring_b)) == 4, "new_pkt not stolen while endpoint still busy");

    // Old transfer finishes with XFER_RESULT_FAILED: must NOT resend old_pkt, must arm new_pkt from ring_b.
    complete_ep(ep_in, XFER_RESULT_FAILED, 0);
    CHECK(ein->busy && ein->len == 4 && memcmp(ein->snapshot, new_pkt, 4) == 0,
          "after replace, failed stale transfer armed new_pkt instead of resending old_pkt");

    // Stop stream while busy, then fail transfer: must not re-arm at all.
    mp_usbd_stream_attach(&usbd, ep_in, mp_const_none, 0, 0);
    complete_ep(ep_in, XFER_RESULT_FAILED, 0);
    CHECK(!ein->busy, "stopped stream did not resend after failure");

    // 3. Empty (0-byte) transfer failing after ring receives data pulls fresh data instead of resending 0 bytes.
    mp_obj_t ring_c = make_ring(64);
    mp_usbd_stream_attach(&usbd, ep_in, ring_c, 4, 0);
    CHECK(ein->busy && ein->len == 0, "empty ring armed 0-byte packet");
    mp_usbd_ring_put(MP_OBJ_TO_PTR(ring_c), new_pkt, 4);
    complete_ep(ep_in, XFER_RESULT_FAILED, 0);
    CHECK(ein->busy && ein->len == 4 && memcmp(ein->snapshot, new_pkt, 4) == 0,
          "failed 0-byte packet pulled fresh bytes from ring");

    // 4. Flash cache disabled (ESP32-P4 IRAM ISR): internal-RAM packet buffer still resends cleanly.
    g_cache_enabled = false;
    complete_ep(ep_in, XFER_RESULT_FAILED, 0);
    g_cache_enabled = true;
    CHECK(ein->busy && ein->len == 4 && memcmp(ein->snapshot, new_pkt, 4) == 0,
          "internal-RAM packet resent while flash cache was off");

    mp_usbd_stream_attach(&usbd, ep_in, mp_const_none, 0, 0);
}

int main(void) {
    test_audio_in_resends_failed_packet_and_counts_errors();
    test_uvc_in_resends_midframe_and_eof_with_header_and_fid_intact();
    test_feedback_and_stop_and_replace_and_empty_and_cache_off();
    if (g_failures > 0) {
        fprintf(stderr, "%d MicroPython stream retry check(s) failed\n", g_failures);
        return 1;
    }
    printf("MicroPython stream retry checks passed\n");
    return 0;
}
"""


TUSB_STUB_FILES = {
    "tusb_config.h": """\
#ifndef TEST_TUSB_CONFIG_H
#define TEST_TUSB_CONFIG_H
#define CONFIG_IDF_TARGET_ESP32P4 1
#define CFG_TUSB_MCU OPT_MCU_STM32F7
#define CFG_TUD_ENABLED 1
#define CFG_TUH_ENABLED 0
#define CFG_TUD_MAX_SPEED OPT_MODE_HIGH_SPEED
#define CFG_TUD_DWC2_SLAVE_ENABLE 1
#define CFG_TUD_DWC2_DMA_ENABLE 0
#define CFG_TUD_MEM_DCACHE_ENABLE 0
#define CFG_TUD_ENDPOINT0_SIZE 64
#endif
""",
    "src/portable/synopsys/dwc2/dwc2_common.h": """\
#ifndef TUSB_DWC2_COMMON_H
#define TUSB_DWC2_COMMON_H
#include "common/tusb_common.h"
#include "dwc2_type.h"
#include "device/dcd.h"

#define DWC2_EP_MAX 9

extern dwc2_regs_t g_sim_dwc2;
extern const dwc2_controller_t _dwc2_controller[1];
#define DWC2_CONTROLLER_COUNT 1

TU_ATTR_ALWAYS_INLINE static inline dwc2_regs_t *DWC2_REG(uint8_t rhport) {
    (void)rhport;
    return &g_sim_dwc2;
}

bool dwc2_core_is_highspeed_phy(dwc2_regs_t *dwc2, bool prefer_hs_phy);
bool dwc2_core_init(uint8_t rhport, bool is_hs_phy, bool is_dma);
void dwc2_core_deinit(uint8_t rhport);
void dwc2_clock_init(uint8_t rhport, tusb_role_t role);
void dwc2_dcd_int_enable(uint8_t rhport);
void dwc2_dcd_int_disable(uint8_t rhport);
void dwc2_remote_wakeup_delay(void);

TU_ATTR_ALWAYS_INLINE static inline void dfifo_flush_tx(dwc2_regs_t *dwc2, uint8_t fnum) {
    if (fnum < 16 && (dwc2->epin[fnum].diepctl & DIEPCTL_EPDIS)) {
        dwc2->epin[fnum].diepctl &= ~(DIEPCTL_EPENA | DIEPCTL_EPDIS);
    }
    dwc2->grstctl = 0;
}

TU_ATTR_ALWAYS_INLINE static inline void dfifo_flush_rx(dwc2_regs_t *dwc2) {
    dwc2->grstctl = 0;
}
#endif
""",
}

TUSB_HARNESS_C = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tusb_option.h"
#include "device/dcd.h"
#include "device/usbd_pvt.h"
#include "src/portable/synopsys/dwc2/dwc2_common.h"

dwc2_regs_t g_sim_dwc2;
const dwc2_controller_t _dwc2_controller[1] = {
    { .reg_base = 0, .irqnum = 0, .ep_count = 7, .ep_in_count = 6, .otg_dfifo_depth = 1024 }
};

bool dwc2_core_is_highspeed_phy(dwc2_regs_t *dwc2, bool prefer_hs_phy) { (void)dwc2; return prefer_hs_phy; }
bool dwc2_core_init(uint8_t rhport, bool is_hs_phy, bool is_dma) { (void)rhport; (void)is_hs_phy; (void)is_dma; return true; }
void dwc2_core_deinit(uint8_t rhport) { (void)rhport; }
void dwc2_clock_init(uint8_t rhport, tusb_role_t role) { (void)rhport; (void)role; }
void dwc2_dcd_int_enable(uint8_t rhport) { (void)rhport; }
void dwc2_dcd_int_disable(uint8_t rhport) { (void)rhport; }
void dwc2_remote_wakeup_delay(void) {}

// Model DWC2's write-only SEVNFRM / SODDFRM strobes updating DIEPCTL.EO_FrNum (bit 16).
static void sim_sync_hw(void) {
    for (int n = 0; n < 7; n++) {
        dwc2_depctl_t ctl = { .value = g_sim_dwc2.epin[n].diepctl };
        if (ctl.set_data1_iso_odd) {
            ctl.dpid_iso_odd = 1;
        } else if (ctl.set_data0_iso_even) {
            ctl.dpid_iso_odd = 0;
        }
        if (ctl.set_nak) {
            ctl.nak_status = 1;
        }
        if (ctl.clear_nak) {
            ctl.nak_status = 0;
        }
        ctl.set_data1_iso_odd = 0;
        ctl.set_data0_iso_even = 0;
        ctl.set_nak = 0;
        ctl.clear_nak = 0;
        g_sim_dwc2.epin[n].diepctl = ctl.value;
    }
}

void usbd_spin_lock(bool in_isr) { (void)in_isr; }
void usbd_spin_unlock(bool in_isr) { (void)in_isr; sim_sync_hw(); }

static uint8_t g_tx_fifo_buf[16][1024];
static uint16_t g_tx_fifo_len[16];

void tu_hwfifo_write(volatile void *hwfifo, const uint8_t *src, uint16_t len, const tu_hwfifo_access_t *mode) {
    (void)mode;
    ptrdiff_t idx = ((const volatile uint32_t (*)[0x400])hwfifo) - g_sim_dwc2.fifo;
    if (idx >= 0 && idx < 16) {
        if (len <= sizeof(g_tx_fifo_buf[idx]) && src != NULL) {
            memcpy(g_tx_fifo_buf[idx], src, len);
        }
        g_tx_fifo_len[idx] = len;
        dwc2_ep_tsize_t tsiz = { .value = g_sim_dwc2.epin[idx].tsiz };
        tsiz.xfer_size = (tsiz.xfer_size >= len) ? (tsiz.xfer_size - len) : 0;
        g_sim_dwc2.epin[idx].tsiz = tsiz.value;
    }
}

void tu_hwfifo_read(const volatile void *hwfifo, uint8_t *dst, uint16_t len, const tu_hwfifo_access_t *mode) {
    (void)hwfifo; (void)mode;
    if (dst && len) memset(dst, 0x5A, len);
}

uint16_t tu_fifo_read_n_access_mode(tu_fifo_t *f, void *buffer, uint16_t n, const tu_hwfifo_access_t *access_mode) {
    (void)f; (void)buffer; (void)n; (void)access_mode;
    return 0;
}

uint16_t tu_fifo_write_n_access_mode(tu_fifo_t *f, const void *data, uint16_t n, const tu_hwfifo_access_t *access_mode) {
    (void)f; (void)data; (void)n; (void)access_mode;
    return 0;
}

typedef struct {
    bool auto_rearm;
    bool resend_on_fail;
    uint16_t pkt_len;
    uint8_t next_seq;
    uint8_t cur_seq;
    uint8_t buf[64];
    uint16_t previous;
    uint32_t skipped;
    uint32_t ok_count;
    uint32_t fail_count;
    uint8_t delivered_seq[256];
    uint32_t delivered_count;
} sim_ep_stream_t;

static sim_ep_stream_t g_streams[16];

static void arm_ep_seq(uint8_t epnum, uint8_t seq) {
    sim_ep_stream_t *st = &g_streams[epnum];
    st->cur_seq = seq;
    memset(st->buf, seq, st->pkt_len);
    dcd_edpt_xfer(0, (uint8_t)(0x80u | epnum), st->buf, st->pkt_len, true);
    sim_sync_hw();
}

void dcd_event_handler(dcd_event_t const *event, bool in_isr) {
    (void)in_isr;
    if (event->event_id != DCD_EVENT_XFER_COMPLETE) return;
    uint8_t ep_addr = event->xfer_complete.ep_addr;
    if (!(ep_addr & 0x80u)) return;
    uint8_t epnum = ep_addr & 0x0Fu;
    sim_ep_stream_t *st = &g_streams[epnum];
    if (event->xfer_complete.result == XFER_RESULT_SUCCESS) {
        if (st->delivered_count < sizeof(st->delivered_seq)) {
            st->delivered_seq[st->delivered_count] = g_tx_fifo_buf[epnum][0];
        }
        st->delivered_count++;
        st->skipped += dcd_edpt_iso_in_gap(0, ep_addr, &st->previous);
        st->ok_count++;
        if (st->auto_rearm) {
            arm_ep_seq(epnum, st->next_seq++);
        }
    } else {
        st->fail_count++;
        if (st->auto_rearm) {
            uint8_t seq = st->resend_on_fail ? st->cur_seq : st->next_seq++;
            arm_ep_seq(epnum, seq);
        }
    }
}

static void sim_set_uframe(uint16_t uframe, bool high_speed) {
    dwc2_dsts_t dsts = { .value = 0 };
    dsts.enum_speed = high_speed ? DCFG_SPEED_HIGH : DCFG_SPEED_FULL_30_60MHZ;
    dsts.frame_number = high_speed ? (uframe & 0x3FFFu) : (uframe & 0x07FFu);
    g_sim_dwc2.dsts = dsts.value;
}

static void sim_reset_bus(bool high_speed) {
    memset(&g_sim_dwc2, 0, sizeof(g_sim_dwc2));
    memset(g_streams, 0, sizeof(g_streams));
    memset(g_tx_fifo_len, 0, sizeof(g_tx_fifo_len));
    dwc2_ghwcfg2_t cfg2 = { .value = 0 };
    cfg2.num_dev_ep = 6;
    g_sim_dwc2.ghwcfg2 = cfg2.value;
    for (int n = 0; n < 7; n++) {
        g_sim_dwc2.epin[n].dtxfsts = 0x200;
    }
    sim_set_uframe(0, high_speed);
    g_sim_dwc2.gintmsk = GINTMSK_USBRST | GINTMSK_ENUMDNEM;
    g_sim_dwc2.gintsts = GINTSTS_USBRST | GINTSTS_ENUMDNE;
    uint32_t before = g_sim_dwc2.gintsts;
    dcd_int_handler(0);
    g_sim_dwc2.gintsts = before & ~(before & g_sim_dwc2.gintmsk);
    sim_sync_hw();
}

static void sim_open_iso_in(uint8_t epnum, uint16_t mps, uint8_t bInterval) {
    tusb_desc_endpoint_t desc;
    memset(&desc, 0, sizeof(desc));
    desc.bLength = 7;
    desc.bDescriptorType = TUSB_DESC_ENDPOINT;
    desc.bEndpointAddress = (uint8_t)(0x80u | epnum);
    desc.bmAttributes.xfer = TUSB_XFER_ISOCHRONOUS;
    desc.wMaxPacketSize = mps;
    desc.bInterval = bInterval;
    g_streams[epnum].previous = UINT16_MAX;
    if (!dcd_edpt_open(0, &desc)) {
        fprintf(stderr, "dcd_edpt_open failed for ep %u\n", epnum);
        abort();
    }
    sim_sync_hw();
}

static void sim_run_irq(void) {
    uint32_t before = g_sim_dwc2.gintsts;
    uint32_t handled = before & g_sim_dwc2.gintmsk;
    dcd_int_handler(0);
    g_sim_dwc2.gintsts = before & ~handled & ~GINTSTS_IEPINT;
    for (int n = 0; n < 7; n++) {
        g_sim_dwc2.epin[n].diepint = 0;
    }
    g_sim_dwc2.daint = 0;
    sim_sync_hw();
}

// Host sends an IN token to epnum in current microframe: DWC2 transmits only if EPENA=1 and EO_FrNum == SOFFN[0].
static bool sim_host_poll_iso_in(uint8_t epnum) {
    dwc2_depctl_t ctl = { .value = g_sim_dwc2.epin[epnum].diepctl };
    dwc2_dsts_t dsts = { .value = g_sim_dwc2.dsts };
    uint32_t odd_now = dsts.frame_number & 1u;
    if (ctl.enable && ctl.type == DEPCTL_EPTYPE_ISOCHRONOUS && ctl.dpid_iso_odd == odd_now) {
        ctl.enable = 0;
        g_sim_dwc2.epin[epnum].diepctl = ctl.value;
        g_sim_dwc2.epin[epnum].tsiz = 0;
        g_sim_dwc2.epin[epnum].diepint |= DIEPINT_XFRC;
        g_sim_dwc2.daint |= (1u << epnum);
        g_sim_dwc2.gintsts |= GINTSTS_IEPINT;
        return true;
    }
    return false; // DWC2 answers wrong-parity ISO IN poll with a 0-byte ZLP and no XFRC.
}

// At EOPF (80% of microframe), DWC2 latches GINTSTS.IISOIXFR if any active ISO IN EP has EO_FrNum == SOFFN[0].
static bool sim_latch_eopf(void) {
    dwc2_dsts_t dsts = { .value = g_sim_dwc2.dsts };
    uint32_t odd_now = dsts.frame_number & 1u;
    bool hit = false;
    for (int n = 1; n < 7; n++) {
        dwc2_depctl_t ctl = { .value = g_sim_dwc2.epin[n].diepctl };
        if (ctl.enable && ctl.type == DEPCTL_EPTYPE_ISOCHRONOUS && ctl.dpid_iso_odd == odd_now) {
            hit = true;
        }
    }
    if (hit) {
        g_sim_dwc2.gintsts |= GINTSTS_IISOIXFR;
    }
    return hit;
}

static int g_failures = 0;
#define CHECK(cond, fmt, ...) do { \
    if (!(cond)) { \
        fprintf(stderr, "FAIL [%s:%d]: " fmt "\n", __func__, __LINE__, ##__VA_ARGS__); \
        g_failures++; \
        return; \
    } \
} while (0)

// Sequence 1: High-speed bInterval=4 (8 microframes, even polls 8, 16, 24, 32) where EOPF of microframe 15
// (the microframe before poll 16) is delayed > 25 us into microframe 16 before the host's IN token in 16.
static void test_hs_binterval4_late_eopf_before_poll(void) {
    sim_reset_bus(true);
    sim_open_iso_in(1, 196, 4);
    g_streams[1].auto_rearm = true;
    g_streams[1].resend_on_fail = false;
    g_streams[1].pkt_len = 16;
    g_streams[1].next_seq = 2;
    arm_ep_seq(1, 1);

    uint32_t host_polls = 0, wire_packets = 0;
    for (uint16_t uf = 1; uf <= 40; uf++) {
        sim_set_uframe(uf, true);
        // Suppose EOPF latched at the end of uf-1 (15 or 31) ran > 25 us late, at 5 us of uf (16 or 32),
        // before the host's IN token at 20 us of uf.
        if (g_sim_dwc2.gintsts & GINTSTS_IISOIXFR) {
            sim_run_irq();
        }
        if ((uf % 8u) == 0u) {
            host_polls++;
            if (sim_host_poll_iso_in(1)) {
                wire_packets++;
                sim_run_irq();
            }
        }
        sim_latch_eopf();
        // Delay ISR past SOF on microframes 15 and 31 (> 25 us latency from FreeRTOS tick while idle).
        if (uf != 15 && uf != 31 && (g_sim_dwc2.gintsts & GINTSTS_IISOIXFR)) {
            sim_run_irq();
        }
    }

    CHECK(g_streams[1].skipped == 0, "seven idle microframes per poll are normal at bInterval=4");
    CHECK(wire_packets == host_polls,
          "bInterval=4 missed %u/%u host polls (fail_count=%u)",
          host_polls - wire_packets, host_polls, g_streams[1].fail_count);
    CHECK(g_streams[1].fail_count == 0,
          "bInterval=4 raised %u XFER_RESULT_FAILED completions", g_streams[1].fail_count);
}

// Sequence 2: Headset with explicit feedback EP 0x83 (bInterval=4) + microphone EP 0x84 (bInterval=1).
// Feedback's EOPF IISOIXFR from microframe m runs > 25 us late at the start of microframe m+1, while the
// microphone is validly armed for m+1.
static void test_headset_feedback_late_eopf_does_not_corrupt_binterval1_mic(void) {
    sim_reset_bus(true);
    sim_open_iso_in(3, 4, 4);   // EP 0x83 feedback, bInterval=4
    sim_open_iso_in(4, 100, 1); // EP 0x84 mic, bInterval=1

    g_streams[3].auto_rearm = true;
    g_streams[3].pkt_len = 4;
    g_streams[3].next_seq = 2;
    arm_ep_seq(3, 1);

    g_streams[4].auto_rearm = true;
    g_streams[4].pkt_len = 16;
    g_streams[4].next_seq = 2;
    arm_ep_seq(4, 1);

    uint32_t mic_polls = 0, mic_wire = 0;
    for (uint16_t uf = 1; uf <= 24; uf++) {
        sim_set_uframe(uf, true);
        // Late IISOIXFR from uf-1 arrives at 3 us of uf, before uf's IN token!
        if (g_sim_dwc2.gintsts & GINTSTS_IISOIXFR) {
            sim_run_irq();
        }
        mic_polls++;
        if (sim_host_poll_iso_in(4)) {
            mic_wire++;
        }
        if ((uf % 8u) == 0u) {
            sim_host_poll_iso_in(3);
        }
        if (g_sim_dwc2.gintsts & GINTSTS_IEPINT) {
            sim_run_irq();
        }
        sim_latch_eopf();
        // Delay EOPF ISR > 25 us on consecutive microframes (e.g. a 2-uframe RTOS/task critical section)
        // as well as every 5th microframe.
        if (uf != 2 && uf != 3 && (uf % 5u) != 0u && (g_sim_dwc2.gintsts & GINTSTS_IISOIXFR)) {
            sim_run_irq();
        }
    }

    CHECK(mic_wire == mic_polls,
          "headset bInterval=1 mic missed %u/%u polls under late feedback EOPF (mic fails=%u)",
          mic_polls - mic_wire, mic_polls, g_streams[4].fail_count);
    CHECK(g_streams[4].fail_count == 0,
          "headset bInterval=1 mic aborted %u transfer(s) with XFER_RESULT_FAILED",
          g_streams[4].fail_count);
}

// Sequence 3: Stale IISOIXFR latched alongside IEPINT in the same dcd_int_handler pass where SOF advances,
// single bInterval=1 recovery across a host-skipped microframe + late EOPF, Full-Speed 11-bit wrap (0x07FF->0),
// and zero-length ISO IN retry keeping packet_count == 1.
static void test_irq_order_fs_wrap_and_zlp_packet_count(void) {
    // 3a. Stale IISOIXFR + IEPINT in same ISR pass after crossing SOF into uf=2.
    sim_reset_bus(true);
    sim_open_iso_in(2, 64, 1);
    g_streams[2].auto_rearm = true;
    g_streams[2].pkt_len = 8;
    g_streams[2].next_seq = 2;
    arm_ep_seq(2, 1); // armed at uf=0 for uf=1 (odd)

    sim_set_uframe(1, true);
    CHECK(sim_host_poll_iso_in(2), "poll uf=1");
    // Suppose another endpoint or earlier microframe had left GINTSTS_IISOIXFR latched before uf=1 XFRC,
    // and ISR entry crossed into uf=2 before dcd_int_handler ran:
    g_sim_dwc2.gintsts |= GINTSTS_IISOIXFR;
    sim_set_uframe(2, true);
    sim_run_irq(); // XFRC re-arms ep 2 for uf=3 (odd); stale IISOIXFR must NOT run after XFRC!
    sim_set_uframe(3, true);
    CHECK(sim_host_poll_iso_in(2), "stale IISOIXFR ran after XFRC and corrupted uf=3 parity");
    sim_run_irq();

    CHECK(g_streams[2].skipped == 1, "late XFRC left uf=2 unarmed");

    // 3b. Full-Speed 11-bit SOFFN wrap-around (0x07FE -> 0x07FF -> 0x0000) with late EOPF and 0-byte ZLP retry.
    sim_reset_bus(false);
    sim_set_uframe(0x07FE, false);
    sim_open_iso_in(1, 64, 1);
    uint8_t dummy = 0;
    dcd_edpt_xfer(0, 0x81, &dummy, 0, false); // 0-byte ZLP armed at 0x07FE for 0x07FF (odd)
    sim_sync_hw();

    sim_set_uframe(0x07FF, false);
    CHECK(sim_latch_eopf(), "EOPF at 0x07FF");
    // Delay EOPF ISR across 11-bit Full-Speed wrap into frame 0x0000 (even)!
    sim_set_uframe(0x0000, false);
    sim_run_irq();

    dwc2_ep_tsize_t tsiz = { .value = g_sim_dwc2.epin[1].tsiz };
    CHECK(tsiz.packet_count == 1, "0-byte ISO IN retry set packet_count=%u, expected 1", tsiz.packet_count);
    CHECK(sim_host_poll_iso_in(1), "Full-Speed wrap 0x07FF->0x0000 failed to align parity for frame 0x0000");
}

// One-millisecond polls at 8, 16, 24 and 32. A long critical section
// leaves the IN for 16 enabled from 8, then prevents re-arming for 24.
static void test_early_target_does_not_count_an_extra_poll(void) {
    sim_reset_bus(true);
    sim_open_iso_in(1, 196, 4);
    g_streams[1].pkt_len = 24;
    sim_set_uframe(7, true);
    arm_ep_seq(1, 1);
    sim_set_uframe(8, true);
    CHECK(sim_host_poll_iso_in(1), "poll 8");
    sim_run_irq();
    arm_ep_seq(1, 2);
    sim_set_uframe(16, true);
    CHECK(sim_host_poll_iso_in(1), "poll 16");
    sim_set_uframe(24, true);
    CHECK(!sim_host_poll_iso_in(1), "poll 24 should be empty");
    sim_run_irq();
    sim_set_uframe(31, true);
    arm_ep_seq(1, 3);
    sim_set_uframe(32, true);
    CHECK(sim_host_poll_iso_in(1), "poll 32");
    sim_run_irq();
    CHECK(g_streams[1].skipped == 1, "count only poll 24, got %u", g_streams[1].skipped);
}

static void test_skipped_intervals_across_wrap(void) {
    for (int hs = 0; hs <= 1; hs++) {
        for (int cadence = 1; cadence <= (hs ? 8 : 1); cadence *= 8) {
            sim_reset_bus(hs);
            sim_open_iso_in(1, 64, cadence == 8 ? 4 : 1);
            g_streams[1].pkt_len = 24;
            // Deliver consecutive polls straddling SOFFN wrap. Then leave
            // two complete service intervals unarmed before the next IN.
            const int frames[] = {-cadence, 0, 3 * cadence};
            for (unsigned i = 0; i < 3; i++) {
                sim_set_uframe(frames[i] - 1, hs);
                arm_ep_seq(1, i);
                sim_set_uframe(frames[i], hs);
                CHECK(sim_host_poll_iso_in(1), "poll %u, interval %d", i, cadence);
                sim_run_irq();
                CHECK(g_streams[1].skipped == (i == 2 ? 2 : 0),
                      "poll %u, interval %d, skipped %u", i, cadence, g_streams[1].skipped);
            }
        }
    }
}

int main(void) {
    test_early_target_does_not_count_an_extra_poll();
    test_skipped_intervals_across_wrap();
    test_hs_binterval4_late_eopf_before_poll();
    test_headset_feedback_late_eopf_does_not_corrupt_binterval1_mic();
    test_irq_order_fs_wrap_and_zlp_packet_count();
    if (g_failures > 0) {
        fprintf(stderr, "%d TinyUSB DWC2 ISO IN check(s) failed\n", g_failures);
        return 1;
    }
    printf("TinyUSB DWC2 ISO IN checks passed\n");
    return 0;
}
"""


def build_and_run_mp_harness(tmp_dir, exclude_patch=None):
    work = Path(tmp_dir) / "mp"
    commit = pins.get(pins.MICROPYTHON, HERE).ref
    files = (
        "shared/tinyusb/mp_usbd.h",
        "shared/tinyusb/mp_usbd_runtime.c",
        "extmod/machine_usb_device.c",
    )
    _extract_and_patch(MICROPYTHON, commit, files, HERE / "patches" / "micropython", exclude_patch, work)

    # Extract usb_device_stream_stats() from extmod/machine_usb_device.c so both files are tested together.
    ext = (work / "extmod/machine_usb_device.c").read_text()
    m = re.search(
        r"(static mp_obj_t usb_device_stream_stats\(mp_obj_t self_in, mp_obj_t ep_in\)\s*\{.*?\n\})",
        ext,
        re.S,
    )
    assert m, "usb_device_stream_stats not found in machine_usb_device.c"
    (work / "stream_stats_slice.c").write_text(m.group(1) + "\n")

    stubs = work / "stubs"
    for rel, content in MP_STUB_HEADERS.items():
        dst = stubs / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content)

    harness = work / "harness.c"
    harness.write_text(MP_HARNESS_C)
    exe = work / "harness"
    subprocess.run(
        [
            CC, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
            "-Wno-unused-function", "-Wno-unused-parameter", "-Wno-unused-const-variable",
            f"-I{stubs}", f"-I{work}", f"-I{work / 'shared/tinyusb'}",
            str(harness), "-o", str(exe),
        ],
        check=True,
    )
    return subprocess.run([str(exe)], capture_output=True, text=True)


def build_and_run_tusb_harness(tmp_dir, exclude_patch=None):
    work = Path(tmp_dir) / "tusb"
    commit = pins.get("espressif__tinyusb", HERE).ref
    ls = subprocess.run(
        ["git", "-C", str(TINYUSB), "ls-tree", "-r", "--name-only", commit, "src/"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    files = [
        f for f in ls
        if f.startswith(("src/common/", "src/device/", "src/osal/"))
        or f in (
            "src/tusb.h",
            "src/tusb_option.h",
            "src/portable/synopsys/dwc2/dcd_dwc2.c",
            "src/portable/synopsys/dwc2/dwc2_type.h",
        )
    ]
    _extract_and_patch(TINYUSB, commit, files, HERE / "patches" / "tinyusb", exclude_patch, work)

    for rel, content in TUSB_STUB_FILES.items():
        dst = work / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content)

    harness = work / "harness.c"
    harness.write_text(TUSB_HARNESS_C)
    exe = work / "harness"
    subprocess.run(
        [
            CC, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
            f"-I{work}", f"-I{work / 'src'}",
            str(work / "src/portable/synopsys/dwc2/dcd_dwc2.c"),
            str(harness), "-o", str(exe),
        ],
        check=True,
    )
    return subprocess.run([str(exe)], capture_output=True, text=True)


class MicroPythonIsoInRetry(unittest.TestCase):
    def setUp(self):
        if shutil.which(CC) is None:
            self.skipTest(f"needs C compiler {CC!r}")
        if not (MICROPYTHON / ".git").exists():
            why = "needs a MicroPython checkout under micropython/ or $MICROPYTHON"
            if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON"):
                self.fail(why)
            self.skipTest(why)

    def test_failed_in_transfers_resend_and_count_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = build_and_run_mp_harness(tmp)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)


class TinyUSBDwc2IsoInParity(unittest.TestCase):
    def setUp(self):
        if shutil.which(CC) is None:
            self.skipTest(f"needs C compiler {CC!r}")
        if not (TINYUSB / ".git").exists():
            why = "needs an espressif__tinyusb checkout under deps/espressif__tinyusb/ or $TINYUSB"
            if os.environ.get("OMNIPYTHON_REQUIRE_TINYUSB"):
                self.fail(why)
            self.skipTest(why)

    def test_late_eopf_keeps_iso_in_parity_and_protects_sibling_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = build_and_run_tusb_harness(tmp)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)


if __name__ == "__main__":
    unittest.main()
