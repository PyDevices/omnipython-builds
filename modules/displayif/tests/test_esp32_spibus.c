// SPDX-License-Identifier: MIT

#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qstrs.h"

// Minimal MicroPython object and exception stand-ins.
typedef uintptr_t mp_obj_t;
typedef intptr_t mp_int_t;
typedef uintptr_t mp_uint_t;
typedef unsigned qstr;
typedef struct { int unused; } mp_obj_type_t;
typedef struct { const mp_obj_type_t *type; } mp_obj_base_t;
typedef int mp_obj_dict_t;
typedef struct { int key, value; } mp_rom_map_elem_t;
typedef struct { mp_obj_base_t base; mp_obj_dict_t *globals; } mp_obj_module_t;
typedef struct { void *buf; size_t len; bool readonly; } mp_buffer_info_t;
typedef union { mp_obj_t u_obj; mp_int_t u_int; } mp_arg_val_t;
typedef struct { qstr qst; unsigned flags; mp_arg_val_t defval; } mp_arg_t;
typedef struct { qstr key; mp_obj_t value; } keyword_t;
typedef struct { const keyword_t *entries; size_t count; } mp_map_t;
typedef struct _nlr_buf_t {
    jmp_buf jb;
    struct _nlr_buf_t *prev;
    void *volatile ret_val;
} nlr_buf_t;

static nlr_buf_t *handler;
static void nlr_pop(void) { handler = handler->prev; }
static _Noreturn void nlr_jump(void *value) {
    nlr_buf_t *target = handler;
    assert(target);
    nlr_pop();
    target->ret_val = value;
    longjmp(target->jb, 1);
}
static jmp_buf *push_handler(nlr_buf_t *frame) {
    frame->prev = handler;
    handler = frame;
    return &frame->jb;
}
#define nlr_push(frame) setjmp(*push_handler(frame))
#define mp_raise_OSError(err) nlr_jump((void *)(intptr_t)(err))
#define mp_raise_TypeError(...) mp_raise_OSError(1001)
#define mp_raise_ValueError(...) mp_raise_OSError(1002)
#define mp_raise_msg(...) mp_raise_OSError(1003)
#define mp_raise_msg_varg(type, fmt, err, ...) mp_raise_OSError(err)
#define MP_ERROR_TEXT(s) s
#define MP_EBUSY 16
#define MP_ETIMEDOUT 110

#define mp_const_none ((mp_obj_t)2)
#define mp_const_false ((mp_obj_t)4)
#define mp_const_empty_bytes ((mp_obj_t)6)
#define MP_OBJ_NULL ((mp_obj_t)0)
#define MP_OBJ_FROM_PTR(p) ((mp_obj_t)(p))
#define MP_OBJ_TO_PTR(o) ((void *)(o))
#define MP_OBJ_NEW_SMALL_INT(i) ((((mp_obj_t)(i)) << 1) | 1)
#define mp_obj_get_int(o) (((mp_int_t)(o)) >> 1)
#define mp_obj_is_int(o) ((o) & 1)
#define mp_obj_is_true(o) (mp_obj_get_int(o) != 0)
#define mp_obj_is_qstr(o) (true)
#define MP_OBJ_QSTR_VALUE(o) (o)
#define MP_STATE_VM(name) name
#define MP_REGISTER_ROOT_POINTER(decl) static decl
#define MP_DEFINE_CONST_FUN_OBJ_1(name, ...) const int name = 0
#define MP_DEFINE_CONST_FUN_OBJ_2 MP_DEFINE_CONST_FUN_OBJ_1
#define MP_DEFINE_CONST_FUN_OBJ_3 MP_DEFINE_CONST_FUN_OBJ_1
#define MP_DEFINE_CONST_FUN_OBJ_KW MP_DEFINE_CONST_FUN_OBJ_1
#define MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN MP_DEFINE_CONST_FUN_OBJ_1
#define MP_DEFINE_CONST_DICT(name, ...) const int name = 0
#define MP_DEFINE_CONST_OBJ_TYPE(name, ...) const mp_obj_type_t name = {0}
#define MP_ROM_QSTR(q) 0
#define MP_ROM_PTR(p) 0
#define MP_ROM_INT(i) 0
#define DISPLAYIF_REVISION_ENTRY {0}
#define MP_REGISTER_MODULE(...)
#define DISPLAYIF_EMPTY_DICT 0
#define mp_type_module (mock_type)
static const mp_obj_type_t mock_type;
#define mp_obj_malloc_with_finaliser(type, obj_type) calloc(1, sizeof(type))
static void *last_device_alloc;
static bool fail_device_alloc, fail_reset;
static void *allocate_device(size_t size) {
    if (fail_device_alloc) {
        mp_raise_OSError(1004);
    }
    return last_device_alloc = calloc(1, size);
}
#define mp_obj_malloc(type, obj_type) allocate_device(sizeof(type))
#define mp_printf(...) ((void)0)
#define displayif_pin_spec_unset(o) ((o) == mp_const_none || (o) == MP_OBJ_NEW_SMALL_INT(-1))
#define displayif_esp32_pin_gpio(o) mp_obj_get_int(o)
#define mp_obj_new_bool(x) ((mp_obj_t)(x))
#define mp_obj_is_callable(o) (true)
#define MP_BUFFER_READ 1
#define MP_BUFFER_WRITE 2
#define mp_import_name(...) MP_OBJ_NULL
#define mp_load_attr(obj, attr) ((void)(obj), MP_OBJ_NEW_SMALL_INT(1))
static mp_obj_t configure_pin(mp_obj_t spec) {
    if (fail_reset) {
        mp_raise_ValueError("reset pin");
    }
    return spec;
}
#define displayif_machine_pin_cfg(spec, mode, value) ((void)(mode), configure_pin(spec))
#define displayif_pin_set(...) ((void)0)
#define mp_hal_delay_us(...) ((void)0)
#define mp_hal_delay_us_fast(...) ((void)0)
static mp_obj_t displayif_obj_call_method0(mp_obj_t obj, qstr method) { return mp_const_none; }
#define mp_call_function_0(...) ((void)0)
#define mp_load_method(...) ((void)0)
#define mp_call_method_n_kw(n, kw, dest) ((void)(dest)[2])
static mp_obj_t mp_call_function_n_kw(mp_obj_t fun, int pos, size_t n_kw, mp_obj_t *kw) {
    return 8;
}
static void mp_get_buffer_raise(mp_obj_t obj, mp_buffer_info_t *buf, int mode) {
    *buf = *(mp_buffer_info_t *)obj;
    if (mode == MP_BUFFER_WRITE && buf->readonly) {
        mp_raise_TypeError("writable buffer required");
    }
}
#define mp_get_buffer mp_get_buffer_raise

#define MP_ARG_REQUIRED 1
#define MP_ARG_KW_ONLY 2
#define MP_ARG_INT 4
#define MP_ARG_OBJ 8
#define MP_ARRAY_SIZE(a) (sizeof(a) / sizeof(*(a)))
static void mp_arg_parse_all(size_t n_pos, const mp_obj_t *pos, mp_map_t *kw,
    size_t n_allowed, const mp_arg_t *allowed, mp_arg_val_t *out) {
    size_t used = 0;
    for (size_t i = 0; i < n_allowed; i++) {
        mp_obj_t arg = MP_OBJ_NULL;
        if (i < n_pos) {
            if (allowed[i].flags & MP_ARG_KW_ONLY) {
                mp_raise_TypeError("keyword-only argument");
            }
            arg = pos[i];
        }
        for (size_t j = 0; j < kw->count; j++) {
            if (kw->entries[j].key == allowed[i].qst) {
                if (arg != MP_OBJ_NULL) {
                    mp_raise_TypeError("duplicate argument");
                }
                arg = kw->entries[j].value;
                ++used;
            }
        }
        if (arg != MP_OBJ_NULL) {
            out[i] = (allowed[i].flags & MP_ARG_INT)
                ? (mp_arg_val_t){ .u_int = mp_obj_get_int(arg) } : (mp_arg_val_t){ .u_obj = arg };
        } else {
            if (allowed[i].flags & MP_ARG_REQUIRED) {
                mp_raise_TypeError("missing argument");
            }
            out[i] = allowed[i].defval;
        }
    }
    if (used != kw->count || n_pos > n_allowed) {
        mp_raise_TypeError("unexpected argument");
    }
}

static bool gil_held = true;
#define MP_THREAD_GIL_EXIT() do { assert(gil_held); gil_held = false; } while (0)
#define MP_THREAD_GIL_ENTER() do { assert(!gil_held); gil_held = true; } while (0)

const mp_obj_type_t *const displayif_spibus_machine_type_ptr = &mock_type;
void displayif_spibus_machine_teardown(void) {}

// Model separate device CS ownership and a deferred LCD completion.
typedef int esp_err_t;
typedef int spi_host_device_t;
typedef int esp_lcd_spi_bus_handle_t;
typedef void *esp_lcd_panel_io_handle_t;
typedef void *spi_device_handle_t;
typedef void esp_lcd_panel_io_event_data_t;
typedef bool (*done_callback_t)(esp_lcd_panel_io_handle_t, esp_lcd_panel_io_event_data_t *, void *);
typedef int BaseType_t;
typedef void *SemaphoreHandle_t;
typedef int StaticSemaphore_t;

typedef struct {
    int sclk_io_num, mosi_io_num, miso_io_num, quadwp_io_num, quadhd_io_num;
    int max_transfer_sz;
} spi_bus_config_t;
typedef struct {
    int cs_gpio_num, dc_gpio_num, spi_mode, pclk_hz, trans_queue_depth;
    done_callback_t on_color_trans_done;
    void *user_ctx;
    int lcd_cmd_bits, lcd_param_bits;
    struct { bool lsb_first; } flags;
} esp_lcd_panel_io_spi_config_t;
typedef struct spi_transaction_t spi_transaction_t;
typedef struct {
    void (*post_cb)(spi_transaction_t *);
    int command_bits, mode, clock_speed_hz, spics_io_num, queue_size, flags;
} spi_device_interface_config_t;
struct spi_transaction_t {
    unsigned cmd, flags;
    size_t length, rxlength;
    union { const void *tx_buffer; uint8_t tx_data[4]; };
    union { void *rx_buffer; uint8_t rx_data[4]; };
};

#define ESP_OK 0
#define ESP_ERR_NO_MEM 1
#define ESP_ERR_INVALID_STATE 2
#define SPI_DMA_CH_AUTO 1
#define SPI_DEVICE_NO_DUMMY (1 << 6)
#define SPI_TRANS_USE_TXDATA 1
#define SPI_TRANS_USE_RXDATA 2
#define GPIO_PIN_COUNT 49
#define GPIO_IS_VALID_OUTPUT_GPIO(pin) ((pin) >= 0 && (pin) < 49 && (pin) != 46)
#define SOC_SPI_PERIPH_NUM 3
#define MALLOC_CAP_DMA 1
#define MALLOC_CAP_INTERNAL 2
#define DMA_ATTR
#define portMAX_DELAY UINT32_MAX
#define IRAM_ATTR
#define pdTRUE 1
#define pdFALSE 0
#define pdMS_TO_TICKS(ms) (ms)
#define portYIELD_FROM_ISR() ((void)0)
#define heap_caps_aligned_alloc(alignment, size, caps) aligned_alloc(alignment, size)
#define heap_caps_free free

static int host_live, lcd_live, touch_live, pending, removes, touch_calls;
static bool stall, fail_add, fail_touch, fail_result, fail_panel, fail_color, fail_remove;
static bool device_done;
static spi_transaction_t *queued_device_trans;
static unsigned wire_time_us, expected_baudrate = 1000000;
static void (*during_device_wait)(void);
static unsigned color_callbacks;
static uint8_t wire[8];
static int wire_command, expected_mode;
static void (*during_wait)(void);
static spi_device_interface_config_t device_config;
static spi_bus_config_t host_config;
static done_callback_t done_callback;

static esp_err_t spi_bus_initialize(int host, const spi_bus_config_t *config, int dma) {
    assert(host == 1 && !host_live && dma == SPI_DMA_CH_AUTO);
    host_live = 1;
    host_config = *config;
    return ESP_OK;
}
static esp_err_t esp_lcd_new_panel_io_spi(int host, const esp_lcd_panel_io_spi_config_t *config,
    esp_lcd_panel_io_handle_t *lcd) {
    assert(host == 1 && host_live && !lcd_live);
    assert((config->cs_gpio_num == 1 || config->cs_gpio_num == -1) && config->dc_gpio_num == 3);
    if (fail_panel) {
        return ESP_ERR_NO_MEM;
    }
    lcd_live = 1;
    done_callback = config->on_color_trans_done;
    *lcd = &lcd_live;
    return ESP_OK;
}
static void complete_lcd(void) {
    pending = 0;
    // Each completion event describes a whole send, even for an LCD
    // transaction with several chunks and CS held between them.
    while (color_callbacks > 0) {
        --color_callbacks;
        done_callback(&lcd_live, NULL, NULL);
    }
}
static esp_err_t esp_lcd_panel_io_del(esp_lcd_panel_io_handle_t lcd) {
    assert(lcd == &lcd_live && lcd_live && host_live);
    complete_lcd();
    lcd_live = 0;
    return ESP_OK;
}
static esp_err_t spi_bus_add_device(int host, const spi_device_interface_config_t *config,
    spi_device_handle_t *touch) {
    assert(host == 1 && host_live && lcd_live && !touch_live && !pending);
    assert(gil_held && config->mode == expected_mode && (unsigned)config->clock_speed_hz == expected_baudrate
        && config->spics_io_num == 38 && config->queue_size == 1);
    assert(config->command_bits == 0 && config->flags == SPI_DEVICE_NO_DUMMY);
    if (fail_add) {
        return ESP_ERR_NO_MEM;
    }
    device_config = *config;
    touch_live = 1;
    *touch = &touch_live;
    return ESP_OK;
}
static esp_err_t spi_bus_remove_device(spi_device_handle_t touch) {
    assert(touch == &touch_live && touch_live && !lcd_live && host_live && !pending && !queued_device_trans);
    if (fail_remove) {
        return ESP_ERR_INVALID_STATE;
    }
    touch_live = 0;
    ++removes;
    return ESP_OK;
}
static esp_err_t spi_bus_free(int host) {
    assert(host == 1 && host_live && !lcd_live && !touch_live && !pending);
    host_live = 0;
    return ESP_OK;
}
static esp_err_t esp_lcd_panel_io_tx_color(void *lcd, int cmd, const void *buf, size_t len) {
    assert(lcd == &lcd_live && lcd_live);
    wire_command = cmd;
    memcpy(wire, buf, len < sizeof(wire) ? len : sizeof(wire));
    if (fail_color) {
        assert(!pending);
        pending = 1;
    } else {
        pending += (len + host_config.max_transfer_sz - 1) / host_config.max_transfer_sz;
        ++color_callbacks;
    }
    return fail_color ? ESP_ERR_NO_MEM : ESP_OK;
}
static esp_err_t esp_lcd_panel_io_tx_param(void *lcd, int cmd, const void *buf, size_t len) {
    assert(lcd == &lcd_live && lcd_live && !pending);
    wire_command = cmd;
    if (len) {
        assert(len <= sizeof(wire));
        memcpy(wire, buf, len);
    }
    return ESP_OK;
}
static void clock_device(spi_transaction_t *tx) {
    assert(tx->cmd == 0 && tx->length > 0 && tx->length % 8 == 0);
    size_t len = tx->length / 8;
    const uint8_t *out = (tx->flags & SPI_TRANS_USE_TXDATA) ? tx->tx_data : tx->tx_buffer;
    assert((len <= 4) == ((tx->flags & SPI_TRANS_USE_TXDATA) != 0));
    if (len > 4) {
        assert((uintptr_t)out % 64 == 0);
    }
    memcpy(wire, out, len < sizeof(wire) ? len : sizeof(wire));
    if (tx->rxlength) {
        assert(tx->rxlength == tx->length && host_config.miso_io_num == 37);
        uint8_t *in = (tx->flags & SPI_TRANS_USE_RXDATA) ? tx->rx_data : tx->rx_buffer;
        assert((len <= 4) == ((tx->flags & SPI_TRANS_USE_RXDATA) != 0));
        if (len > 4) {
            assert((uintptr_t)in % 64 == 0 && in != out);
        }
        for (size_t i = 0; i < len; ++i) {
            in[i] = out[i] ^ 0xff;
        }
    }
}

// The polling stub lets the fixture run against the preceding source.
static esp_err_t spi_device_polling_transmit(spi_device_handle_t touch, spi_transaction_t *tx) {
    assert(gil_held && touch == &touch_live && touch_live && !pending && lcd_live);
    ++touch_calls;
    if (fail_touch) {
        return ESP_ERR_NO_MEM;
    }
    clock_device(tx);
    return ESP_OK;
}

static esp_err_t spi_device_queue_trans(spi_device_handle_t touch, spi_transaction_t *tx, unsigned ticks) {
    assert(gil_held && ticks == 0 && touch == &touch_live && touch_live && !pending && lcd_live);
    assert(!queued_device_trans && device_config.post_cb);
    ++touch_calls;
    if (fail_touch) {
        return ESP_ERR_NO_MEM;
    }
    queued_device_trans = tx;
    device_done = false;
    wire_time_us = (uint64_t)tx->length * 1000000 / device_config.clock_speed_hz;
    return ESP_OK;
}

static void complete_device(void) {
    assert(queued_device_trans && !device_done);
    clock_device(queued_device_trans);
    device_done = true;
    device_config.post_cb(queued_device_trans);
}

static esp_err_t spi_device_get_trans_result(spi_device_handle_t touch, spi_transaction_t **tx, unsigned ticks) {
    assert(gil_held && ticks == portMAX_DELAY && touch == &touch_live && touch_live && queued_device_trans);
    if (!device_done) {
        // A reset can reap the result after deleting the waiting task.
        complete_device();
    }
    *tx = queued_device_trans;
    queued_device_trans = NULL;
    return fail_result ? ESP_ERR_INVALID_STATE : ESP_OK;
}

static SemaphoreHandle_t xSemaphoreCreateBinaryStatic(StaticSemaphore_t *storage) { return storage; }
static int xSemaphoreTake(SemaphoreHandle_t sem, unsigned ticks) {
    assert(sem != NULL);
    if (ticks == 0) {
        assert(gil_held && !queued_device_trans);
        bool ready = *(StaticSemaphore_t *)sem != 0;
        *(StaticSemaphore_t *)sem = 0;
        return ready ? pdTRUE : pdFALSE;
    }
    assert(!gil_held);
    if (ticks == portMAX_DELAY) {
        assert(queued_device_trans && !device_done && *(StaticSemaphore_t *)sem == 0);
        if (during_device_wait) {
            gil_held = true;
            during_device_wait();
            gil_held = false;
        }
        complete_device();
        assert(*(StaticSemaphore_t *)sem == 1);
        *(StaticSemaphore_t *)sem = 0;
        return pdTRUE;
    }
    assert(ticks == 1000);
    if (during_wait) {
        // Model a second Python thread running while the first is blocked.
        gil_held = true;
        during_wait();
        gil_held = false;
    }
    if (!pending || stall) {
        bool ready = *(StaticSemaphore_t *)sem != 0;
        *(StaticSemaphore_t *)sem = 0;
        return ready ? pdTRUE : pdFALSE;
    }
    complete_lcd();
    *(StaticSemaphore_t *)sem = 0;
    return pdTRUE;
}
static void xSemaphoreGive(SemaphoreHandle_t sem) { *(StaticSemaphore_t *)sem = 1; }
static void xSemaphoreGiveFromISR(SemaphoreHandle_t sem, BaseType_t *woken) { xSemaphoreGive(sem); }

#include SPIBUS_SOURCE

#define OBJ(i) MP_OBJ_NEW_SMALL_INT(i)
#define EXPECT_ERROR(call, expected) do { \
    nlr_buf_t frame; \
    if (nlr_push(&frame) == 0) { \
        call; \
        nlr_pop(); \
        assert(!"expected an exception"); \
    } else { \
        assert((intptr_t)frame.ret_val == (expected)); \
    } \
} while (0)

static mp_obj_t make_bus(bool dma, bool miso, int panel_cs) {
    const mp_obj_t kw[] = {
        MP_QSTR_id, OBJ(1), MP_QSTR_sck, OBJ(36), MP_QSTR_mosi, OBJ(35),
        MP_QSTR_miso, OBJ(miso ? 37 : -1), MP_QSTR_command, OBJ(3), MP_QSTR_chip_select, OBJ(panel_cs),
        MP_QSTR_reset, OBJ(2), MP_QSTR_dma, OBJ(32768), MP_QSTR_swap_bytes, OBJ(1),
    };
    return spibus_make(&spibus_type, 0, dma ? 9 : 7, kw);
}

static mp_obj_t create_device(mp_obj_t bus, int cs, mp_int_t hz, int polarity, int phase) {
    const mp_obj_t pos[] = {bus, OBJ(cs)};
    const keyword_t entries[] = {
        { MP_QSTR_baudrate, OBJ(hz) }, { MP_QSTR_polarity, OBJ(polarity) },
        { MP_QSTR_phase, OBJ(phase) },
    };
    mp_map_t kw = {entries, MP_ARRAY_SIZE(entries)};
    return spibus_device(MP_ARRAY_SIZE(pos), pos, &kw);
}

static mp_obj_t wait_bus, wait_device, replacement;
static mp_buffer_info_t *mutable_tx, *mutable_rx;
static uint8_t relocated_rx[SPIBUS_CHUNK];
static unsigned device_waits;
#ifdef SPIBUS_PRIVATE_FINALISER
static jmp_buf reset_jump;
#endif

static void free_bus(mp_obj_t bus) {
    #ifdef SPIBUS_PRIVATE_FINALISER
    free((void *)((spibus_obj_t *)bus)->finaliser);
    #endif
    free((void *)bus);
}
static mp_buffer_info_t *redirect_buffer;
static uint8_t alternate_pixels[] = {9, 10, 11, 12};

static void move_display_buffer(void) {
    assert(pending && redirect_buffer->len == sizeof(alternate_pixels));
    redirect_buffer->buf = alternate_pixels;
}
static void check_contention(void) {
    assert((pending || queued_device_trans) && spibus_busy(wait_bus));
    EXPECT_ERROR(make_bus(true, true, 1), MP_EBUSY);
    EXPECT_ERROR(spibus_deinit(wait_bus), MP_EBUSY);
    EXPECT_ERROR(spibus_reset(wait_bus), MP_EBUSY);
    EXPECT_ERROR(spibus_wait(wait_bus), MP_EBUSY);
    EXPECT_ERROR(create_device(wait_bus, 38, 1000000, 0, 0), MP_EBUSY);
    const mp_obj_t args[] = {wait_bus, OBJ(0x2c)};
    EXPECT_ERROR(spibus_send(2, args), MP_EBUSY);
    EXPECT_ERROR(spibus_send_color(2, args), MP_EBUSY);
    mp_buffer_info_t empty = {0};
    if (wait_device != MP_OBJ_NULL) {
        EXPECT_ERROR(spibus_device_write(wait_device, MP_OBJ_FROM_PTR(&empty)), MP_EBUSY);
        EXPECT_ERROR(spibus_device_write_readinto(wait_device, MP_OBJ_FROM_PTR(&empty),
            MP_OBJ_FROM_PTR(&empty)), MP_EBUSY);
    }
}

static void move_device_buffers(void) {
    assert(gil_held && wire_time_us == 1310720 && queued_device_trans && !device_done);
    check_contention();
    EXPECT_ERROR(spibus_del(wait_bus), MP_EBUSY);
    EXPECT_ERROR(spibus_register_callback(wait_bus, mp_const_none), MP_EBUSY);
    // The SDK must only see the snapshot even if the caller reuses TX.
    ((uint8_t *)mutable_tx->buf)[0] = 0x11;
    mutable_tx->buf = NULL;
    mutable_tx->len = 0;
    mutable_rx->buf = relocated_rx;
    ++device_waits;
}

static void shrink_receive_buffer(void) {
    mutable_rx->len--;
    ++device_waits;
}

static void freeze_receive_buffer(void) {
    mutable_rx->readonly = true;
    ++device_waits;
}

#ifdef SPIBUS_PRIVATE_FINALISER
static void delete_waiting_thread(void) {
    assert(gil_held && queued_device_trans && !device_done && wire_time_us == 1310720);
    longjmp(reset_jump, 1);
}

static void check_soft_reset(void) {
    wait_bus = make_bus(true, true, 1);
    wait_device = create_device(wait_bus, 38, 100000, 0, 0);
    mp_buffer_info_t data = { .buf = relocated_rx, .len = sizeof(relocated_rx) };
    during_device_wait = delete_waiting_thread;
    if (setjmp(reset_jump) == 0) {
        spibus_device_write(wait_device, MP_OBJ_FROM_PTR(&data));
        assert(!"the waiting task should have been deleted");
    }
    during_device_wait = NULL;
    // The SDK still holds the descriptor even though the transfer frame is gone.
    assert(gil_held && queued_device_trans && !device_done);
    spibus_finalize(((spibus_obj_t *)wait_bus)->finaliser);
    assert(!host_live && !touch_live && !queued_device_trans && spibus_busy(wait_bus) == mp_const_false);
    EXPECT_ERROR(spibus_device_write(wait_device, MP_OBJ_FROM_PTR(&data)), 1003);
    free((void *)wait_device);
    free_bus(wait_bus);

    // A subsequent bus needs a fresh completion, even if the abandoned
    // transfer signalled the semaphore during finalization.
    wait_bus = make_bus(true, true, 1);
    wait_device = create_device(wait_bus, 38, 100000, 0, 0);
    spibus_device_write(wait_device, MP_OBJ_FROM_PTR(&data));
    spibus_deinit(wait_bus);
    free((void *)wait_device);
    free_bus(wait_bus);
    puts("Soft-reset fixture collected an abandoned DMA transaction and reused the host");
}
#endif

static void replace_after_finalizer(void) {
    spibus_del(wait_bus);
    replacement = make_bus(true, true, 1);
}

int main(void) {
    mp_obj_t blocking = make_bus(false, true, 1);
    assert(!host_live && ((spibus_obj_t *)blocking)->fallback != MP_OBJ_NULL);
    EXPECT_ERROR(create_device(blocking, 38, 1000000, 0, 0), 1002);
    spibus_deinit(blocking);
    free_bus(blocking);

    mp_obj_t no_cs = make_bus(true, true, -1);
    EXPECT_ERROR(create_device(no_cs, 38, 1000000, 0, 0), 1002);
    spibus_deinit(no_cs);
    free_bus(no_cs);

    mp_obj_t bus = make_bus(true, true, 1);
    assert(host_config.miso_io_num == 37 && host_config.sclk_io_num == 36 && host_config.mosi_io_num == 35);
    const int invalid_cs[] = {-1, 1, 2, 3, 35, 36, 37, 46, 49, 102};
    for (volatile size_t i = 0; i < MP_ARRAY_SIZE(invalid_cs); ++i) {
        EXPECT_ERROR(create_device(bus, invalid_cs[i], 1000000, 0, 0), 1002);
    }
    EXPECT_ERROR(create_device(bus, 38, 0, 0, 0), 1002);
    EXPECT_ERROR(create_device(bus, 38, -1, 0, 0), 1002);
    EXPECT_ERROR(create_device(bus, 38, (mp_int_t)INT_MAX + 1, 0, 0), 1002);
    EXPECT_ERROR(create_device(bus, 38, 1000000, -1, 0), 1002);
    EXPECT_ERROR(create_device(bus, 38, 1000000, 0, 2), 1002);
    const mp_obj_t pos[] = {bus, OBJ(38), OBJ(1000000)};
    mp_map_t no_keywords = {0};
    EXPECT_ERROR(spibus_device(2, pos, &no_keywords), 1001);
    EXPECT_ERROR(spibus_device(3, pos, &no_keywords), 1001);

    // Unrelated DMA panels still run other Python threads during LCD waits.
    static uint8_t color[SPIBUS_CHUNK + 2] = {1, 2, 3, 4, 5, 6, 7, 8};
    mp_buffer_info_t pixels = { .buf = color, .len = sizeof(color) };
    mp_obj_t args[] = {bus, OBJ(0x2c), MP_OBJ_FROM_PTR(&pixels)};
    spibus_send_color(3, args);
    assert(pending == 2 && wire_command == 0x2c);
    assert(memcmp(wire, "\x02\x01\x04\x03\x06\x05\x08\x07", 8) == 0);
    assert(memcmp(color, "\x01\x02\x03\x04\x05\x06\x07\x08", 8) == 0);
    wait_bus = bus;
    during_wait = check_contention;
    spibus_wait(bus);
    during_wait = NULL;

    static uint8_t streamed[2 * SPIBUS_CHUNK + 2];
    streamed[2 * SPIBUS_CHUNK] = 0x14;
    streamed[2 * SPIBUS_CHUNK + 1] = 0x25;
    pixels = (mp_buffer_info_t){ .buf = streamed, .len = sizeof(streamed) };
    spibus_send_color(3, args);
    assert(wire_command == -1 && wire[0] == 0x25 && wire[1] == 0x14);
    assert(streamed[2 * SPIBUS_CHUNK] == 0x14 && streamed[2 * SPIBUS_CHUNK + 1] == 0x25);
    spibus_wait(bus);

    pixels = (mp_buffer_info_t){ .buf = color, .len = sizeof(color) };
    spibus_send_color(3, args);
    pixels.len = sizeof(alternate_pixels);
    redirect_buffer = &pixels;
    during_wait = move_display_buffer;
    spibus_send(3, args);
    during_wait = NULL;
    assert(wire_command == 0x2c && memcmp(wire, alternate_pixels, sizeof(alternate_pixels)) == 0);
    pixels = (mp_buffer_info_t){ .buf = color, .len = sizeof(color) };

    fail_device_alloc = true;
    EXPECT_ERROR(create_device(bus, 38, 1000000, 0, 0), 1004);
    fail_device_alloc = false;
    fail_add = true;
    EXPECT_ERROR(create_device(bus, 38, 1000000, 0, 0), ESP_ERR_NO_MEM);
    free(last_device_alloc);
    assert(host_live && lcd_live && !touch_live);
    fail_add = false;

    expected_mode = 1;
    expected_baudrate = 100000;
    mp_obj_t device = create_device(bus, 38, 100000, 0, 1);
    EXPECT_ERROR(create_device(bus, 38, 1000000, 0, 1), MP_EBUSY);
    EXPECT_ERROR(create_device(bus, 39, 1000000, 0, 1), MP_EBUSY);

    uint8_t command[] = {0xd7, 0, 0, 0};
    uint8_t bytes[4] = {0};
    mp_buffer_info_t request = { .buf = command, .len = sizeof(command), .readonly = true };
    mp_buffer_info_t readback = { .buf = bytes, .len = sizeof(bytes) };
    mp_obj_t tx = MP_OBJ_FROM_PTR(&request), rx = MP_OBJ_FROM_PTR(&readback);

    spibus_send_color(3, args);
    stall = true;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), MP_ETIMEDOUT);
    assert(!touch_calls && pending && spibus_busy(bus));
    stall = false;
    wait_device = device;
    during_wait = check_contention;
    fail_touch = true;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), ESP_ERR_NO_MEM);
    assert(memcmp(bytes, "\x00\x00\x00\x00", 4) == 0);
    during_wait = NULL;
    fail_touch = false;
    spibus_device_write_readinto(device, tx, rx);
    assert(memcmp(wire, command, sizeof(command)) == 0);
    assert(memcmp(bytes, "\x28\xff\xff\xff", 4) == 0 && touch_calls == 2 && !spibus_busy(bus));

    readback.len = 3;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), 1002);
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, tx), 1001);
    request.len = SPIBUS_CHUNK + 1;
    EXPECT_ERROR(spibus_device_write(device, tx), 1002);
    request.len = readback.len = 0;
    spibus_device_write(device, tx);
    spibus_device_write_readinto(device, tx, rx);
    assert(touch_calls == 2);

    static uint8_t shared[SPIBUS_CHUNK + 1];
    shared[0] = 0x71;
    request = (mp_buffer_info_t){ .buf = shared, .len = SPIBUS_CHUNK };
    readback = (mp_buffer_info_t){ .buf = shared + 1, .len = SPIBUS_CHUNK };
    spibus_device_write_readinto(device, tx, rx);
    assert(shared[0] == 0x71 && shared[1] == 0x8e && shared[SPIBUS_CHUNK] == 0xff);
    // At 100 kHz a full DMA chunk occupies the wire for 1.31072 s. The
    // model schedules the contender before the interrupt, without sleeping.
    memset(shared, 0, sizeof(shared));
    shared[0] = 0x71;
    readback.buf = shared;
    mutable_tx = &request;
    mutable_rx = &readback;
    during_device_wait = move_device_buffers;
    spibus_device_write_readinto(device, tx, rx);
    assert(device_waits == 1 && "peripheral transfer did not let another Python thread run");
    assert(shared[0] == 0x11 && relocated_rx[0] == 0x8e && relocated_rx[SPIBUS_CHUNK - 1] == 0xff);

    request = (mp_buffer_info_t){ .buf = command, .len = 4 };
    readback = (mp_buffer_info_t){ .buf = bytes, .len = 4 };
    memset(bytes, 0, sizeof(bytes));
    during_device_wait = shrink_receive_buffer;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), 1002);
    assert(readback.len == 3 && !spibus_busy(bus) && memcmp(bytes, "\x00\x00\x00\x00", 4) == 0);
    readback.len = 4;
    during_device_wait = freeze_receive_buffer;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), 1001);
    assert(readback.readonly && !spibus_busy(bus) && memcmp(bytes, "\x00\x00\x00\x00", 4) == 0);
    readback.readonly = false;
    during_device_wait = NULL;
    fail_result = true;
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), ESP_ERR_INVALID_STATE);
    assert(!spibus_busy(bus) && memcmp(bytes, "\x00\x00\x00\x00", 4) == 0);
    fail_result = false;
    spibus_device_write_readinto(device, tx, rx);
    assert(memcmp(bytes, "\x28\xff\xff\xff", 4) == 0 && device_waits == 3);
    puts("16 KiB at 100 kHz modeled 1310720 us on wire; GIL released, contention and RX changes checked");

    request = (mp_buffer_info_t){ .buf = command, .len = 2 };
    command[0] = 3;
    command[1] = 2;
    spibus_device_write(device, tx);
    assert(memcmp(wire, "\x03\x02", 2) == 0 && touch_calls == 9);

    pixels.len = 4;
    spibus_send(3, args);
    assert(wire_command == 0x2c && memcmp(wire, "\x01\x02\x03\x04", 4) == 0);
    spibus_send_color(3, args);
    assert(wire_command == 0x2c && memcmp(wire, "\x02\x01\x04\x03", 4) == 0);
    pixels.len = 3;
    EXPECT_ERROR(spibus_send_color(3, args), 1002);
    spibus_send(3, args);
    assert(memcmp(wire, "\x01\x02\x03", 3) == 0);
    pixels.len = sizeof(color);
    spibus_send(3, args);
    assert(memcmp(wire, color, sizeof(wire)) == 0);

    // A failed LCD submit may still own CS and DMA until the SDK drains it.
    fail_color = true;
    EXPECT_ERROR(spibus_send_color(3, args), ESP_ERR_NO_MEM);
    fail_color = false;
    EXPECT_ERROR(spibus_device_write(device, tx), 1003);
    assert(touch_calls == 9 && pending == 1);
    fail_remove = true;
    EXPECT_ERROR(spibus_deinit(bus), ESP_ERR_INVALID_STATE);
    assert(host_live && !lcd_live && touch_live);
    EXPECT_ERROR(spibus_device_write(device, tx), 1003);
    fail_remove = false;
    spibus_deinit(bus);
    spibus_deinit(bus);
    assert(removes == 1 && !host_live);
    free((void *)device);
    free_bus(bus);

    fail_panel = true;
    EXPECT_ERROR(make_bus(true, true, 1), ESP_ERR_NO_MEM);
    assert(!host_live && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    fail_panel = false;
    fail_reset = true;
    EXPECT_ERROR(make_bus(true, true, 1), 1002);
    assert(!host_live && !lcd_live && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    fail_reset = false;

    expected_baudrate = 1000000;
    mp_obj_t first = make_bus(true, true, 1);
    device = create_device(first, 38, 1000000, 0, 1);
    args[0] = first;
    spibus_send_color(3, args);
    assert(pending == 2);
    mp_obj_t next = make_bus(true, false, 1);
    assert(!pending && host_config.miso_io_num == -1);
    const keyword_t rate[] = {{ MP_QSTR_baudrate, OBJ(1000000) }};
    mp_map_t keywords = {rate, MP_ARRAY_SIZE(rate)};
    const mp_obj_t default_mode[] = {next, OBJ(38)};
    expected_mode = 0;
    mp_obj_t next_device = spibus_device(2, default_mode, &keywords);
    EXPECT_ERROR(spibus_device_write(device, tx), 1003);
    EXPECT_ERROR(spibus_device_write_readinto(device, tx, rx), 1003);
    spibus_del(first);
    assert(host_live && lcd_live && touch_live && removes == 2 && device_config.mode == 0);
    spibus_device_write(next_device, tx);
    EXPECT_ERROR(spibus_device_write_readinto(next_device, tx, rx), 1002);
    spibus_del(next);
    assert(!host_live && removes == 3 && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    free((void *)device);
    free_bus(first);
    free((void *)next_device);
    free_bus(next);

    next = make_bus(true, true, 1);
    expected_mode = 3;
    device = create_device(next, 38, 1000000, 1, 1);
    fail_remove = true;
    spibus_del(next);
    assert(host_live && touch_live && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    free((void *)device);
    free_bus(next);
    fail_remove = false;
    next = make_bus(true, true, 1);
    assert(host_live && lcd_live && !touch_live && removes == 4);

    args[0] = next;
    spibus_send_color(3, args);
    wait_bus = next;
    during_wait = replace_after_finalizer;
    EXPECT_ERROR(spibus_wait(next), 1003);
    during_wait = NULL;
    assert(host_live && lcd_live && !pending);
    spibus_deinit(replacement);
    free_bus(replacement);
    free_bus(next);
    #ifdef SPIBUS_PRIVATE_FINALISER
    expected_baudrate = 100000;
    expected_mode = 0;
    check_soft_reset();
    #endif
    puts("SPIBus host checks passed");
}
