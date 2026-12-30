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
typedef unsigned qstr;
typedef struct { int unused; } mp_obj_type_t;
typedef struct { const mp_obj_type_t *type; } mp_obj_base_t;
typedef int mp_obj_dict_t;
typedef struct { int key, value; } mp_rom_map_elem_t;
typedef struct { mp_obj_base_t base; mp_obj_dict_t *globals; } mp_obj_module_t;
typedef struct { void *buf; size_t len; } mp_buffer_info_t;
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
#define mp_printf(...) ((void)0)
#define displayif_pin_spec_unset(o) ((o) == mp_const_none || (o) == MP_OBJ_NEW_SMALL_INT(-1))
#define displayif_esp32_pin_gpio(o) mp_obj_get_int(o)
#define mp_obj_new_bool(x) ((mp_obj_t)(x))
#define mp_obj_is_callable(o) (true)
#define MP_BUFFER_READ 1
#define MP_BUFFER_WRITE 2
#define mp_import_name(...) MP_OBJ_NULL
#define mp_load_attr(obj, attr) ((void)(obj), MP_OBJ_NEW_SMALL_INT(1))
#define displayif_machine_pin_cfg(spec, mode, value) ((void)(mode), MP_OBJ_NULL)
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
}
#define mp_get_buffer mp_get_buffer_raise
#define MP_THREAD_GIL_EXIT() ((void)0)
#define MP_THREAD_GIL_ENTER() ((void)0)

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
typedef struct {
    int command_bits, mode, clock_speed_hz, spics_io_num, queue_size, flags;
} spi_device_interface_config_t;
typedef struct {
    unsigned cmd, flags;
    size_t length, rxlength;
    uint8_t tx_data[4];
    void *rx_buffer;
} spi_transaction_t;

#define ESP_OK 0
#define ESP_ERR_NO_MEM 1
#define ESP_ERR_INVALID_STATE 2
#define SPI_DMA_CH_AUTO 1
#define SPI_DEVICE_HALFDUPLEX 1
#define SPI_DEVICE_NO_DUMMY 2
#define SPI_TRANS_USE_TXDATA 1
#define SOC_SPI_PERIPH_NUM 3
#define MALLOC_CAP_DMA 1
#define MALLOC_CAP_INTERNAL 2
#define IRAM_ATTR
#define pdTRUE 1
#define pdFALSE 0
#define pdMS_TO_TICKS(ms) (ms)
#define portYIELD_FROM_ISR() ((void)0)
#define heap_caps_aligned_alloc(alignment, size, caps) aligned_alloc(alignment, size)
#define heap_caps_free free

static int host_live, lcd_live, touch_live, pending, removes, touch_calls;
static bool stall, fail_add, fail_touch, fail_panel, fail_color, fail_remove;
static bool pending_has_callback;
static uint8_t wire[8];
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
    assert(config->cs_gpio_num == 1 && config->dc_gpio_num == 3);
    if (fail_panel) {
        return ESP_ERR_NO_MEM;
    }
    lcd_live = 1;
    done_callback = config->on_color_trans_done;
    *lcd = &lcd_live;
    return ESP_OK;
}
static void complete_lcd(void) {
    if (pending && pending_has_callback) {
        // The completion event describes the whole send, including when
        // earlier chunks run with LCD CS held between them.
        pending = 0;
        done_callback(&lcd_live, NULL, NULL);
    }
    pending = 0;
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
    assert(config->mode == 1 && config->clock_speed_hz == 1000000 && config->spics_io_num == 38);
    assert(config->command_bits == 8 && config->flags == (SPI_DEVICE_HALFDUPLEX | SPI_DEVICE_NO_DUMMY));
    if (fail_add) {
        return ESP_ERR_NO_MEM;
    }
    touch_live = 1;
    *touch = &touch_live;
    return ESP_OK;
}
static esp_err_t spi_bus_remove_device(spi_device_handle_t touch) {
    assert(touch == &touch_live && touch_live && !lcd_live && host_live && !pending);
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
    memcpy(wire, buf, sizeof(wire));
    assert(!pending);
    pending = fail_color ? 1 : (len + host_config.max_transfer_sz - 1) / host_config.max_transfer_sz;
    pending_has_callback = !fail_color;
    return fail_color ? ESP_ERR_NO_MEM : ESP_OK;
}
static esp_err_t esp_lcd_panel_io_tx_param(void *lcd, int cmd, const void *buf, size_t len) {
    assert(lcd == &lcd_live && lcd_live && !pending);
    if (len) {
        assert(len <= sizeof(wire));
        memcpy(wire, buf, len);
    }
    return ESP_OK;
}
static esp_err_t spi_device_polling_transmit(spi_device_handle_t touch, spi_transaction_t *tx) {
    assert(touch == &touch_live && touch_live && !pending);
    ++touch_calls;
    if (fail_touch) {
        return ESP_ERR_NO_MEM;
    }
    if (tx->cmd & 0x80) {
        assert(tx->cmd == 0xd7 && tx->length == 0 && tx->flags == 0 && tx->rxlength == 24);
        memcpy(tx->rx_buffer, "abc", 3);
    } else {
        assert(tx->cmd == 3 && tx->length == 8 && tx->flags == SPI_TRANS_USE_TXDATA);
        assert(tx->tx_data[0] == 2 && tx->rxlength == 0);
    }
    return ESP_OK;
}
static SemaphoreHandle_t xSemaphoreCreateBinary(void) { return &done_callback; }
static int xSemaphoreTake(SemaphoreHandle_t sem, unsigned ticks) {
    if (!pending || stall) {
        return pdFALSE;
    }
    complete_lcd();
    return pdTRUE;
}
static void xSemaphoreGiveFromISR(SemaphoreHandle_t sem, BaseType_t *woken) {}
static void vSemaphoreDelete(SemaphoreHandle_t sem) { assert(!pending); }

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

static mp_obj_t create_bus(size_t n_kw) {
    const mp_obj_t kw[] = {
        MP_QSTR_id, OBJ(1), MP_QSTR_sck, OBJ(36), MP_QSTR_mosi, OBJ(35),
        MP_QSTR_miso, OBJ(37), MP_QSTR_command, OBJ(3), MP_QSTR_chip_select, OBJ(1),
        MP_QSTR_dma, OBJ(32768), MP_QSTR_swap_bytes, OBJ(1),
    };
    return spibus_make(&spibus_type, 0, n_kw, kw);
}

int main(void) {
    mp_obj_t blocking = create_bus(6);
    assert(!host_live && ((spibus_obj_t *)blocking)->fallback != MP_OBJ_NULL);
    spibus_deinit(blocking);
    free((void *)blocking);

    mp_obj_t bus = create_bus(8);
    if (host_config.miso_io_num != 37) {
        fputs("explicit DMA must configure MISO on the display host\n", stderr);
        return 1;
    }
    assert(host_config.sclk_io_num == 36 && host_config.mosi_io_num == 35);

#ifdef MP_QSTR__attach_stmpe610
    EXPECT_ERROR(spibus_attach_stmpe610(bus, OBJ(1), OBJ(1000000)), 1002);
    fail_add = true;
    EXPECT_ERROR(spibus_attach_stmpe610(bus, OBJ(38), OBJ(1000000)), ESP_ERR_NO_MEM);
    assert(host_live && lcd_live && !touch_live);
    fail_add = false;
    spibus_attach_stmpe610(bus, OBJ(38), OBJ(1000000));
    spibus_attach_stmpe610(bus, OBJ(38), OBJ(1000000));
    EXPECT_ERROR(spibus_attach_stmpe610(bus, OBJ(39), OBJ(1000000)), MP_EBUSY);

    static uint8_t color[SPIBUS_CHUNK + 2] = {1, 2, 3, 4, 5, 6, 7, 8};
    mp_buffer_info_t pixels = {color, sizeof(color)};
    const mp_obj_t args[] = {bus, OBJ(0x2c), (mp_obj_t)&pixels};
    spibus_send_color(3, args);
    assert(pending == 2 && memcmp(wire, "\x02\x01\x04\x03\x06\x05\x08\x07", 8) == 0);
    assert(memcmp(color, "\x01\x02\x03\x04\x05\x06\x07\x08", 8) == 0);

    uint8_t bytes[3] = {0};
    mp_buffer_info_t readback = {bytes, sizeof(bytes)};
    stall = true;
    EXPECT_ERROR(spibus_stmpe610_transfer(bus, OBJ(0xd7), (mp_obj_t)&readback), MP_ETIMEDOUT);
    assert(!touch_calls && pending && spibus_busy(bus));
    stall = false;
    fail_touch = true;
    EXPECT_ERROR(spibus_stmpe610_transfer(bus, OBJ(0xd7), (mp_obj_t)&readback), ESP_ERR_NO_MEM);
    fail_touch = false;
    spibus_stmpe610_transfer(bus, OBJ(0xd7), (mp_obj_t)&readback);
    assert(memcmp(bytes, "abc", 3) == 0 && touch_calls == 2 && !spibus_busy(bus));
    spibus_stmpe610_transfer(bus, OBJ(3), OBJ(2));

    pixels.len = 4;
    spibus_send(3, args);
    assert(memcmp(wire, "\x01\x02\x03\x04", 4) == 0);
    spibus_send_color(3, args);
    assert(memcmp(wire, "\x02\x01\x04\x03", 4) == 0);
    pixels.len = sizeof(color);
    spibus_send(3, args);
    assert(memcmp(wire, color, sizeof(wire)) == 0);

    // A failed LCD submit may still own CS and DMA until the SDK drains it.
    fail_color = true;
    EXPECT_ERROR(spibus_send_color(3, args), ESP_ERR_NO_MEM);
    fail_color = false;
    EXPECT_ERROR(spibus_stmpe610_transfer(bus, OBJ(3), OBJ(2)), 1003);
    assert(touch_calls == 3 && pending == 1);
    fail_remove = true;
    EXPECT_ERROR(spibus_deinit(bus), ESP_ERR_INVALID_STATE);
    assert(host_live && !lcd_live && touch_live);
    fail_remove = false;
    spibus_deinit(bus);
    spibus_deinit(bus);
    assert(removes == 1 && !host_live);

    fail_panel = true;
    EXPECT_ERROR(create_bus(8), ESP_ERR_NO_MEM);
    assert(!host_live && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    fail_panel = false;
    mp_obj_t first = create_bus(8);
    spibus_attach_stmpe610(first, OBJ(38), OBJ(1000000));
    const mp_obj_t first_args[] = {first, OBJ(0x2c), (mp_obj_t)&pixels};
    spibus_send_color(3, first_args);
    assert(pending == 2);
    mp_obj_t next = create_bus(8);
    assert(!pending);
    EXPECT_ERROR(spibus_stmpe610_transfer(first, OBJ(3), OBJ(2)), 1003);
    spibus_del(first);
    assert(host_live && lcd_live && !touch_live && removes == 2);
    spibus_attach_stmpe610(next, OBJ(38), OBJ(1000000));
    spibus_del(next);
    assert(!host_live && removes == 3 && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    free((void *)first);
    free((void *)next);
    next = create_bus(8);
    spibus_attach_stmpe610(next, OBJ(38), OBJ(1000000));
    fail_remove = true;
    spibus_del(next);
    assert(host_live && touch_live && MP_STATE_VM(displayif_spibus_esp32_live) == MP_OBJ_NULL);
    free((void *)next);
    fail_remove = false;
    next = create_bus(8);
    assert(host_live && lcd_live && !touch_live && removes == 4);
    spibus_deinit(next);
    free((void *)next);
#else
    spibus_deinit(bus);
#endif
    free((void *)bus);
    puts("SPIBus host checks passed");
}
