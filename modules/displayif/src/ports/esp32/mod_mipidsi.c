// SPDX-License-Identifier: MIT
// MIPI DSI host for ESP32-P4 (ESP-IDF esp_lcd DSI + DPI; displaydev.FBDisplay).
//
// Bus + Display with SPIRAM framebuffer, native blit (Python row slices WDT),
// buffer typecode 'B', custom attr for methods. Soft reset must delete the DPI
// panel, DSI bus and LDO, or the next Bus() fails with ESP_ERR_NOT_FOUND.
// Reference board: ESP32-P4-WIFI6-Touch-LCD-4B + LVGL.
//
// The bus in use is held by a root pointer, the display by its bus, and both are
// torn down by their finalisers (docs/idempotent-lifecycle.md).

#include <math.h>
#include <string.h>
#include <stdlib.h>

#include "py/runtime.h"
#include "displayif/build.h"
#include "py/obj.h"
#include "py/binary.h"
#include "py/objtuple.h"
#include "py/mphal.h"
#include "py/mperrno.h"
#include "displayif/mp_helpers.h"
#include "displayif/fb_fill.h"
#include "displayif/fb_view.h"

#include "sdkconfig.h"
#include "soc/soc_caps.h"

#if SOC_MIPI_DSI_SUPPORTED

#include "esp_err.h"
#include "esp_log.h"
#include "esp_lcd_mipi_dsi.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_ldo_regulator.h"
#include "esp_cache.h"
#include "esp_heap_caps.h"
#include "esp_idf_version.h"
#include "esp_attr.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* How long wait() lets a flip take before it gives up on it. */
#define MIPIDSI_PRESENT_TIMEOUT_US 100000

/* Video mode, clock lane, and the rates the hardware really runs at: ESP-IDF's
 * DPI panel always sends burst-mode video
 * and lets the clock lane drop to LP between lines, with no public way to ask
 * for anything else. A bridge such as the Chipone ICN6211 on Raspberry Pi-style
 * DSI panels needs non-burst video with sync pulses and a continuous HS clock,
 * or it produces nothing. The only route to those registers is the HAL context
 * inside ESP-IDF's private esp_lcd_dsi_bus_t (components/esp_lcd/dsi/
 * mipi_dsi_priv.h), whose leading fields are mirrored below. That layout is
 * checked for v5.5.6 only: on any other ESP-IDF the options raise instead of
 * reaching into a struct that may have moved.
 *
 * The same HAL context holds the lane bit rate the PHY's PLL really produced
 * and the pixel clock the DPI divider really gave (v5.5.6 has no public call
 * for either; ESP-IDF 6 has), which `Bus.frequency` and
 * `Display.pixel_clock_frequency` report. Without the context they report the
 * rate that was asked for. */
#if ESP_IDF_VERSION == ESP_IDF_VERSION_VAL(5, 5, 6)
#define MIPIDSI_VIDEO_MODE_CTRL (1)
#include "hal/mipi_dsi_hal.h"
#include "hal/mipi_dsi_host_ll.h"
#include "hal/mipi_dsi_phy_ll.h"
typedef struct {
    int bus_id;
    mipi_dsi_hal_context_t hal;
} mipidsi_idf_dsi_bus_t;
#else
#define MIPIDSI_VIDEO_MODE_CTRL (0)
#define MIPI_DSI_LL_MIN_PHY_MBPS 80
#define MIPI_DSI_LL_MAX_PHY_MBPS 1500
#endif

#define MIPIDSI_INIT_DELAY_FLAG 0x80

#define MIPIDSI_LDO_CHAN_DEFAULT 3
#define MIPIDSI_LDO_VOLTAGE_MV_DEFAULT 2500

/* The PHY PLL and the reported rate are quantized, so a lane rate a few hertz
 * below the minimum asked for is still the intended rate. Without this, a
 * shortfall of a few hertz would push the link up to the next PHY step. */
#define MIPIDSI_FREQUENCY_TOLERANCE_HZ 1000
/* The finest step between rates the PHY can make. */
#define MIPIDSI_PHY_STEP_MBPS 10
#define MIPIDSI_PHY_ATTEMPTS 8

typedef struct _mipidsi_display_obj_t mipidsi_display_obj_t;

typedef struct _mipidsi_bus_obj_t {
    mp_obj_base_t base;
    mipidsi_display_obj_t *display; /* the Display scanning out on this bus */
    esp_lcd_dsi_bus_handle_t dsi_bus;
    esp_ldo_channel_handle_t ldo_phy;
    uint8_t num_lanes;
    uint32_t lane_bit_rate_mbps;
    uint32_t frequency; /* Hz, the lane rate the PHY really runs at */
    bool deinited;
} mipidsi_bus_obj_t;

struct _mipidsi_display_obj_t {
    mp_obj_base_t base;
    mipidsi_bus_obj_t *bus;
    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_handle_t panel;
    uint16_t width;
    uint16_t height;
    uint16_t row_stride;
    uint8_t bytes_per_pixel; /* 2 (RGB565) or 3 (RGB888) */
    uint32_t pixel_clock_frequency; /* Hz, the clock the DPI divider really gave */
    uint8_t *buf; /* what Python paints: the back buffer, or the staging buffer */
    size_t buf_len;
    uint8_t virtual_channel;
    bool deinited;
    /* Two panel-owned scanout buffers (num_fbs == 2), else one panel buffer fed
     * from the staging buffer in buf. With two, buf is fbs[draw_index]. */
    uint8_t num_fbs;
    uint8_t *fbs[2];
    uint8_t draw_index;
    /* present() promoted fbs[presented] and returned: wait() finishes the flip
     * once the frame counter moves past present_frames. */
    bool present_pending;
    uint8_t presented;
    uint32_t present_frames;
    /* framebuffers() hands back the same objects every call. */
    mp_obj_t views[2];
    mp_obj_t orders[2];
};

/* Frames the DPI DMA has finished, counted in the frame-complete interrupt.
 * There is one live Display, so one counter. */
static volatile uint32_t s_mipidsi_frames;

static bool IRAM_ATTR mipidsi_on_frame_buf_complete(esp_lcd_panel_handle_t panel,
    esp_lcd_dpi_panel_event_data_t *edata, void *user_ctx) {
    (void)panel;
    (void)edata;
    (void)user_ctx;
    s_mipidsi_frames++;
    return false;
}

/* The one Bus that holds the DSI host. It stays reachable until deinit(), a new
 * Bus or the sweep at soft reset, and keeps its Display reachable, so neither is
 * collected while the panel scans out. */
MP_REGISTER_ROOT_POINTER(mp_obj_t displayif_mipidsi_live);

static const mp_obj_type_t mipidsi_bus_type;
static const mp_obj_type_t mipidsi_display_type;

static void mipidsi_raise_esp_err(esp_err_t err) {
    if (err == ESP_OK) {
        return;
    }
    mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("ESP-IDF error %d (%s)"), err, esp_err_to_name(err));
}

#define MIPIDSI_CACHE_LINE 64

static size_t mipidsi_align_up(size_t nbytes) {
    return (nbytes + MIPIDSI_CACHE_LINE - 1) & ~(size_t)(MIPIDSI_CACHE_LINE - 1);
}

static uint8_t *mipidsi_alloc_framebuffer(size_t nbytes) {
    size_t alloc_size = mipidsi_align_up(nbytes);
    uint8_t *ptr = heap_caps_aligned_alloc(
        MIPIDSI_CACHE_LINE, alloc_size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (ptr == NULL) {
        ptr = heap_caps_aligned_alloc(
            MIPIDSI_CACHE_LINE, alloc_size, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    }
    return ptr;
}

static void mipidsi_enable_phy_power(mipidsi_bus_obj_t *bus, int ldo_chan, int ldo_voltage_mv) {
    if (bus->ldo_phy != NULL) {
        return;
    }
    esp_ldo_channel_config_t ldo_config = {
        .chan_id = ldo_chan,
        .voltage_mv = ldo_voltage_mv,
    };
    mipidsi_raise_esp_err(esp_ldo_acquire_channel(&ldo_config, &bus->ldo_phy));
}

static void mipidsi_send_init_sequence(esp_lcd_panel_io_handle_t io, const uint8_t *init_sequence, size_t init_len) {
    size_t i = 0;
    while (i < init_len) {
        if (i + 1 >= init_len) {
            mp_raise_ValueError(MP_ERROR_TEXT("truncated display init sequence"));
        }
        int command = init_sequence[i];
        int data_size = init_sequence[i + 1];
        bool delay = (data_size & MIPIDSI_INIT_DELAY_FLAG) != 0;
        data_size &= ~MIPIDSI_INIT_DELAY_FLAG;

        if (i + 2 + (size_t)data_size > init_len) {
            mp_raise_ValueError(MP_ERROR_TEXT("invalid display init sequence"));
        }

        const void *params = (data_size > 0) ? &init_sequence[i + 2] : NULL;
        mipidsi_raise_esp_err(esp_lcd_panel_io_tx_param(io, command, params, data_size));

        uint32_t delay_time_ms = 10;
        if (delay) {
            if (i + 2 + (size_t)data_size >= init_len) {
                mp_raise_ValueError(MP_ERROR_TEXT("init sequence delay byte missing"));
            }
            delay_time_ms = init_sequence[i + 2 + data_size];
            if (delay_time_ms == 255) {
                delay_time_ms = 500;
            }
            data_size += 1;
        }

        mp_hal_delay_ms(delay_time_ms);
        i += 2 + (size_t)data_size;
    }
}

/* Both teardowns run from deinit(), the constructors and the finalisers, so they
 * must not allocate and a second call must do nothing. The sweep at soft reset
 * runs every finaliser before it frees anything, in heap order: whichever of the
 * two runs first, the other object is still intact. */
static void mipidsi_display_deinit_internal(mipidsi_display_obj_t *self) {
    if (self->deinited) {
        return;
    }
    self->deinited = true;
    /* Detach borrowed framebuffer views before freeing panel memory so direct
     * painters (e.g. LVGL DIRECT) see empty views instead of dangling pointers. */
    displayif_invalidate_fb_views(self->views, 2);
    self->orders[0] = self->orders[1] = MP_OBJ_NULL;
    if (self->panel != NULL) {
        /* No interrupt calls back into us once the panel is going. */
        esp_lcd_dpi_panel_event_callbacks_t no_cbs = {0};
        esp_lcd_dpi_panel_register_event_callbacks(self->panel, &no_cbs, NULL);
        esp_lcd_panel_del(self->panel);
        self->panel = NULL;
    }
    self->present_pending = false;
    if (self->io != NULL) {
        esp_lcd_panel_io_del(self->io);
        self->io = NULL;
    }
    /* After the panel: its DMA reads the framebuffer until it is deleted. The
     * panel owns its own buffers; only the staging buffer is ours. */
    if (self->num_fbs < 2) {
        heap_caps_free(self->buf);
    }
    self->buf = NULL;
    self->fbs[0] = self->fbs[1] = NULL;
    if (self->bus->display == self) {
        self->bus->display = NULL;
    }
}

static void mipidsi_bus_deinit_internal(mipidsi_bus_obj_t *self) {
    if (self->deinited) {
        return;
    }
    self->deinited = true;
    /* The display first: its panel depends on the bus. */
    if (self->display != NULL) {
        mipidsi_display_deinit_internal(self->display);
    }
    if (self->dsi_bus != NULL) {
        esp_lcd_del_dsi_bus(self->dsi_bus);
        self->dsi_bus = NULL;
    }
    if (self->ldo_phy != NULL) {
        esp_ldo_release_channel(self->ldo_phy);
        self->ldo_phy = NULL;
    }
    self->frequency = 0;
    self->num_lanes = 0;
    if (MP_STATE_VM(displayif_mipidsi_live) == MP_OBJ_FROM_PTR(self)) {
        MP_STATE_VM(displayif_mipidsi_live) = MP_OBJ_NULL;
    }
}

static mp_obj_t mipidsi_bus_make(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    enum {
        ARG_minimum_frequency,
        ARG_num_lanes,
        ARG_ldo_chan,
        ARG_ldo_voltage_mv,
    };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_minimum_frequency, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 500000000 } },
        { MP_QSTR_num_lanes, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 2 } },
        { MP_QSTR_ldo_chan, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = MIPIDSI_LDO_CHAN_DEFAULT } },
        { MP_QSTR_ldo_voltage_mv, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = MIPIDSI_LDO_VOLTAGE_MV_DEFAULT } },
    };
    mp_arg_val_t vals[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all_kw_array(n_args, n_kw, args, MP_ARRAY_SIZE(allowed_args), allowed_args, vals);

    if (vals[ARG_minimum_frequency].u_int <= 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("minimum_frequency must be positive"));
    }
    if (vals[ARG_minimum_frequency].u_int > (mp_int_t)MIPI_DSI_LL_MAX_PHY_MBPS * 1000000) {
        mp_raise_ValueError(MP_ERROR_TEXT("minimum_frequency is above what the PHY can run"));
    }
    if (vals[ARG_num_lanes].u_int <= 0 || vals[ARG_num_lanes].u_int > 4) {
        mp_raise_ValueError(MP_ERROR_TEXT("num_lanes out of range"));
    }

    /* A new Bus replaces the one in use. */
    if (MP_STATE_VM(displayif_mipidsi_live) != MP_OBJ_NULL) {
        mipidsi_bus_deinit_internal(MP_OBJ_TO_PTR(MP_STATE_VM(displayif_mipidsi_live)));
    }

    /* Live before it touches the host, so a constructor that raises part way
     * leaves nothing the next one can't release. */
    mipidsi_bus_obj_t *self = mp_obj_malloc_with_finaliser(mipidsi_bus_obj_t, type);
    self->display = NULL;
    self->dsi_bus = NULL;
    self->ldo_phy = NULL;
    self->num_lanes = vals[ARG_num_lanes].u_int;
    self->frequency = 0;
    self->deinited = false;
    MP_STATE_VM(displayif_mipidsi_live) = MP_OBJ_FROM_PTR(self);

    mipidsi_enable_phy_power(self, vals[ARG_ldo_chan].u_int, vals[ARG_ldo_voltage_mv].u_int);

    /* The PHY's PLL makes only certain rates and rounds down. Ask for the
     * minimum in whole Mbps, then step up until the rate it made is at least
     * the minimum. Without the HAL's read-back (see the top of the file) the
     * rate asked for is all there is to report. */
    uint32_t minimum_hz = (uint32_t)vals[ARG_minimum_frequency].u_int;
    uint32_t requested_mbps = (minimum_hz + 999999u) / 1000000u;
    if (requested_mbps < MIPI_DSI_LL_MIN_PHY_MBPS) {
        requested_mbps = MIPI_DSI_LL_MIN_PHY_MBPS;
    }
    for (int attempt = 0; attempt < MIPIDSI_PHY_ATTEMPTS; attempt++) {
        esp_lcd_dsi_bus_config_t bus_config = {
            .bus_id = 0,
            .num_data_lanes = self->num_lanes,
            .lane_bit_rate_mbps = requested_mbps,
        };
        mipidsi_raise_esp_err(esp_lcd_new_dsi_bus(&bus_config, &self->dsi_bus));
        self->lane_bit_rate_mbps = requested_mbps;
        self->frequency = requested_mbps * 1000000u;
        #if MIPIDSI_VIDEO_MODE_CTRL
        float made_mbps = ((mipidsi_idf_dsi_bus_t *)self->dsi_bus)->hal.lane_bit_rate_mbps;
        self->frequency = (uint32_t)lroundf(made_mbps * 1000000.0f);
        #endif
        if (self->frequency + MIPIDSI_FREQUENCY_TOLERANCE_HZ >= minimum_hz) {
            return MP_OBJ_FROM_PTR(self);
        }
        /* The PLL rounded down: try again one step above what it made. */
        esp_lcd_del_dsi_bus(self->dsi_bus);
        self->dsi_bus = NULL;
        requested_mbps = (uint32_t)(self->frequency / 1000000u) + MIPIDSI_PHY_STEP_MBPS;
        if (requested_mbps > MIPI_DSI_LL_MAX_PHY_MBPS) {
            break;
        }
    }
    mipidsi_bus_deinit_internal(self);
    mp_raise_ValueError(MP_ERROR_TEXT("minimum_frequency is not reachable by the PHY"));
}

static mp_obj_t mipidsi_bus_deinit(mp_obj_t self_in) {
    mipidsi_bus_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_bus_deinit_internal(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_bus_deinit_obj, mipidsi_bus_deinit);

static mp_obj_t mipidsi_display_make(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    enum {
        ARG_bus,
        ARG_init_sequence,
        ARG_width,
        ARG_height,
        ARG_hsync_pulse_width,
        ARG_hsync_back_porch,
        ARG_hsync_front_porch,
        ARG_vsync_pulse_width,
        ARG_vsync_back_porch,
        ARG_vsync_front_porch,
        ARG_pixel_clock_frequency,
        ARG_virtual_channel,
        ARG_color_depth,
        ARG_non_burst,
        ARG_continuous_clock,
        ARG_output_color_depth,
        ARG_low_power_blanking,
        ARG_double_buffer,
    };
    static const mp_arg_t allowed_args[] = {
        { MP_QSTR_bus, MP_ARG_REQUIRED | MP_ARG_OBJ, { .u_obj = MP_OBJ_NULL } },
        { MP_QSTR_init_sequence, MP_ARG_REQUIRED | MP_ARG_OBJ, { .u_obj = MP_OBJ_NULL } },
        { MP_QSTR_width, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_height, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_hsync_pulse_width, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_hsync_back_porch, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_hsync_front_porch, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_vsync_pulse_width, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_vsync_back_porch, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_vsync_front_porch, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_pixel_clock_frequency, MP_ARG_REQUIRED | MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_virtual_channel, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 0 } },
        { MP_QSTR_color_depth, MP_ARG_KW_ONLY | MP_ARG_INT, { .u_int = 16 } },
        { MP_QSTR_non_burst, MP_ARG_KW_ONLY | MP_ARG_BOOL, { .u_bool = false } },
        { MP_QSTR_continuous_clock, MP_ARG_KW_ONLY | MP_ARG_BOOL, { .u_bool = false } },
        { MP_QSTR_output_color_depth, MP_ARG_KW_ONLY | MP_ARG_OBJ, { .u_obj = mp_const_none } },
        { MP_QSTR_low_power_blanking, MP_ARG_KW_ONLY | MP_ARG_BOOL, { .u_bool = true } },
        { MP_QSTR_double_buffer, MP_ARG_KW_ONLY | MP_ARG_OBJ, { .u_obj = mp_const_none } },
    };
    mp_arg_val_t vals[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all_kw_array(n_args, n_kw, args, MP_ARRAY_SIZE(allowed_args), allowed_args, vals);

    mp_obj_t bus_obj = vals[ARG_bus].u_obj;
    mipidsi_bus_obj_t *bus = MP_OBJ_TO_PTR(bus_obj);
    if (!mp_obj_is_type(bus_obj, &mipidsi_bus_type)) {
        mp_raise_TypeError(MP_ERROR_TEXT("bus must be mipidsi.Bus"));
    }
    if (bus->deinited || bus->dsi_bus == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("MIPI DSI bus is not initialized"));
    }
    /* color_depth is the framebuffer's, as in CircuitPython: RGB565 or RGB888.
     * output_color_depth is ours: what goes on the wire, which only a 16-bit
     * framebuffer may differ from. The default is the framebuffer's depth. */
    int color_depth = vals[ARG_color_depth].u_int;
    if (color_depth != 16 && color_depth != 24) {
        mp_raise_ValueError(MP_ERROR_TEXT("color_depth must be 16 or 24"));
    }
    int output_color_depth = color_depth;
    if (vals[ARG_output_color_depth].u_obj != mp_const_none) {
        output_color_depth = mp_obj_get_int(vals[ARG_output_color_depth].u_obj);
    }
    lcd_color_format_t out_color_format;
    switch (output_color_depth) {
        case 16:
            out_color_format = LCD_COLOR_FMT_RGB565;
            break;
        case 18:
            out_color_format = LCD_COLOR_FMT_RGB666;
            break;
        case 24:
            out_color_format = LCD_COLOR_FMT_RGB888;
            break;
        default:
            mp_raise_ValueError(MP_ERROR_TEXT("output_color_depth must be 16, 18 or 24"));
    }
    if (color_depth == 24 && output_color_depth != 24) {
        mp_raise_ValueError(MP_ERROR_TEXT("a color_depth of 24 goes out as 24"));
    }
    if (vals[ARG_width].u_int <= 0 || vals[ARG_height].u_int <= 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("width and height must be positive"));
    }
    if (vals[ARG_pixel_clock_frequency].u_int <= 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("pixel_clock_frequency must be positive"));
    }
    if (vals[ARG_virtual_channel].u_int < 0 || vals[ARG_virtual_channel].u_int > 3) {
        mp_raise_ValueError(MP_ERROR_TEXT("virtual_channel must be 0..3"));
    }
    #if !MIPIDSI_VIDEO_MODE_CTRL
    if (vals[ARG_non_burst].u_bool || vals[ARG_continuous_clock].u_bool) {
        mp_raise_NotImplementedError(MP_ERROR_TEXT("non_burst and continuous_clock are checked against ESP-IDF v5.5.6 only"));
    }
    #endif

    mp_buffer_info_t init_bufinfo;
    mp_get_buffer_raise(vals[ARG_init_sequence].u_obj, &init_bufinfo, MP_BUFFER_READ);

    uint8_t virtual_channel = (uint8_t)vals[ARG_virtual_channel].u_int;

    /* Replace any previous Display on this bus without dropping the bus. */
    if (bus->display != NULL) {
        mipidsi_display_deinit_internal(bus->display);
    }

    mipidsi_display_obj_t *self = mp_obj_malloc_with_finaliser(mipidsi_display_obj_t, type);
    self->bus = bus;
    self->io = NULL;
    self->panel = NULL;
    self->buf = NULL;
    self->num_fbs = 0;
    self->fbs[0] = self->fbs[1] = NULL;
    self->draw_index = 0;
    self->present_pending = false;
    self->views[0] = self->views[1] = MP_OBJ_NULL;
    self->orders[0] = self->orders[1] = MP_OBJ_NULL;
    self->width = vals[ARG_width].u_int;
    self->height = vals[ARG_height].u_int;
    self->bytes_per_pixel = color_depth / 8;
    self->row_stride = self->width * self->bytes_per_pixel;
    self->buf_len = (size_t)self->row_stride * self->height;
    self->virtual_channel = virtual_channel;
    self->pixel_clock_frequency = (uint32_t)vals[ARG_pixel_clock_frequency].u_int;
    self->deinited = false;
    bus->display = self;

    esp_lcd_dbi_io_config_t dbi_config = {
        .virtual_channel = virtual_channel,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
    };
    mipidsi_raise_esp_err(esp_lcd_new_panel_io_dbi(bus->dsi_bus, &dbi_config, &self->io));

    mipidsi_send_init_sequence(self->io, init_bufinfo.buf, init_bufinfo.len);

    /* ESP-IDF takes the clock in MHz as a float, so a rate such as HDMI's
     * 74.25 MHz reaches it whole. */
    float dpi_clock_mhz = (float)vals[ARG_pixel_clock_frequency].u_int / 1000000.0f;

    esp_lcd_dpi_panel_config_t dpi_config = {
        .virtual_channel = virtual_channel,
        .dpi_clk_src = MIPI_DSI_DPI_CLK_SRC_DEFAULT,
        .dpi_clock_freq_mhz = dpi_clock_mhz,
        .in_color_format = color_depth == 24 ? LCD_COLOR_FMT_RGB888 : LCD_COLOR_FMT_RGB565,
        .out_color_format = out_color_format,
        .flags.disable_lp = !vals[ARG_low_power_blanking].u_bool,
        .video_timing = {
            .h_size = vals[ARG_width].u_int,
            .v_size = vals[ARG_height].u_int,
            .hsync_pulse_width = vals[ARG_hsync_pulse_width].u_int,
            .hsync_front_porch = vals[ARG_hsync_front_porch].u_int,
            .hsync_back_porch = vals[ARG_hsync_back_porch].u_int,
            .vsync_pulse_width = vals[ARG_vsync_pulse_width].u_int,
            .vsync_front_porch = vals[ARG_vsync_front_porch].u_int,
            .vsync_back_porch = vals[ARG_vsync_back_porch].u_int,
        },
    };

    /* Two scanout buffers let Python paint one while the panel scans the other.
     * None asks for two and settles for one panel buffer fed from a staging
     * buffer if they don't fit; True raises MemoryError instead; False asks for one. */
    bool want_two = vals[ARG_double_buffer].u_obj == mp_const_none
        || mp_obj_is_true(vals[ARG_double_buffer].u_obj);
    bool require_two = vals[ARG_double_buffer].u_obj != mp_const_none
        && mp_obj_is_true(vals[ARG_double_buffer].u_obj);
    esp_err_t panel_err = ESP_ERR_NO_MEM;
    if (want_two) {
        dpi_config.num_fbs = 2;
        panel_err = esp_lcd_new_panel_dpi(bus->dsi_bus, &dpi_config, &self->panel);
    }
    if (panel_err == ESP_OK) {
        self->num_fbs = 2;
    } else if (panel_err == ESP_ERR_NO_MEM && require_two) {
        self->panel = NULL;
        mipidsi_display_deinit_internal(self);
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("MIPI DSI double_buffer=True: two framebuffers do not fit"));
    } else if (panel_err == ESP_ERR_NO_MEM) {
        self->panel = NULL;
        dpi_config.num_fbs = 1;
        mipidsi_raise_esp_err(esp_lcd_new_panel_dpi(bus->dsi_bus, &dpi_config, &self->panel));
        self->num_fbs = 1;
    } else {
        mipidsi_raise_esp_err(panel_err);
    }
    esp_lcd_dpi_panel_event_callbacks_t cbs = {
        .on_frame_buf_complete = mipidsi_on_frame_buf_complete,
    };
    mipidsi_raise_esp_err(esp_lcd_dpi_panel_register_event_callbacks(self->panel, &cbs, NULL));
    #if MIPIDSI_VIDEO_MODE_CTRL
    mipi_dsi_hal_context_t *hal = &((mipidsi_idf_dsi_bus_t *)bus->dsi_bus)->hal;
    /* The DPI divider is an integer: this is the clock it really gave. */
    self->pixel_clock_frequency = (uint32_t)lroundf(hal->real_dpi_clock_freq_mhz * 1000000.0f);
    if (vals[ARG_non_burst].u_bool) {
        /* Before panel init, which turns video mode on. */
        mipi_dsi_host_ll_dpi_set_video_burst_type(hal->host, MIPI_DSI_LL_VIDEO_NON_BURST_WITH_SYNC_PULSES);
    }
    #endif
    mipidsi_raise_esp_err(esp_lcd_panel_init(self->panel));
    #if MIPIDSI_VIDEO_MODE_CTRL
    if (vals[ARG_continuous_clock].u_bool) {
        /* After panel init: the bus left the clock lane on AUTO. */
        mipi_dsi_host_ll_set_clock_lane_state(hal->host, MIPI_DSI_LL_CLOCK_LANE_STATE_HS);
    }
    #endif

    if (self->num_fbs == 2) {
        /* The panel zeroed both. Scanout starts on fbs[0]; paint fbs[1]. */
        void *fb0 = NULL;
        void *fb1 = NULL;
        mipidsi_raise_esp_err(esp_lcd_dpi_panel_get_frame_buffer(self->panel, 2, &fb0, &fb1));
        self->fbs[0] = fb0;
        self->fbs[1] = fb1;
        self->draw_index = 1;
        self->buf = self->fbs[1];
        return MP_OBJ_FROM_PTR(self);
    }

    self->buf = mipidsi_alloc_framebuffer(self->buf_len);
    if (self->buf == NULL) {
        mipidsi_display_deinit_internal(self);
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("MIPI DSI framebuffer allocation failed"));
    }
    memset(self->buf, 0, self->buf_len);
    /* Point DPI engine at the FB once; later updates are CPU write + msync. */
    mipidsi_raise_esp_err(esp_cache_msync(
        self->buf, mipidsi_align_up(self->buf_len), ESP_CACHE_MSYNC_FLAG_DIR_C2M));
    mipidsi_raise_esp_err(esp_lcd_panel_draw_bitmap(self->panel, 0, 0, self->width, self->height, self->buf));

    return MP_OBJ_FROM_PTR(self);
}

static void mipidsi_msync_rows(mipidsi_display_obj_t *self, int y, int h) {
    /* DPI DMA reads SPIRAM; sync the dirty row range (cache-line aligned). */
    size_t start = (size_t)y * self->row_stride;
    size_t end = start + (size_t)h * self->row_stride;
    size_t align_mask = (size_t)MIPIDSI_CACHE_LINE - 1;
    size_t synced = start & ~align_mask;
    size_t sync_end = (end + align_mask) & ~align_mask;
    if (sync_end > self->buf_len) {
        sync_end = mipidsi_align_up(self->buf_len);
    }
    mipidsi_raise_esp_err(esp_cache_msync(
        self->buf + synced, sync_end - synced, ESP_CACHE_MSYNC_FLAG_DIR_C2M));
}

/* Finish a flip that present() started: wait until the DMA has finished a
 * frame since the promote, which is when the new buffer starts scanning, then
 * point painting at the other buffer. If no frame completes in time the flip is
 * dropped, painting stays on the same buffer and OSError(ETIMEDOUT) is raised;
 * the next present retries it. */
static void mipidsi_finish_present(mipidsi_display_obj_t *self) {
    if (!self->present_pending) {
        return;
    }
    int64_t deadline = esp_timer_get_time() + MIPIDSI_PRESENT_TIMEOUT_US;
    while (s_mipidsi_frames == self->present_frames) {
        if (esp_timer_get_time() >= deadline) {
            self->present_pending = false;
            mp_raise_OSError(MP_ETIMEDOUT);
        }
        vTaskDelay(1);
    }
    self->present_pending = false;
    self->draw_index = (uint8_t)(1 - self->presented);
    self->buf = self->fbs[self->draw_index];
}

/* Promote the back buffer without waiting for the scanout to take it. False
 * when there is one buffer only: the caller has nothing to wait for. */
static bool mipidsi_start_present(mipidsi_display_obj_t *self) {
    if (self->num_fbs < 2) {
        mipidsi_raise_esp_err(esp_cache_msync(
            self->buf, mipidsi_align_up(self->buf_len), ESP_CACHE_MSYNC_FLAG_DIR_C2M));
        mipidsi_raise_esp_err(esp_lcd_panel_draw_bitmap(self->panel, 0, 0, self->width, self->height, self->buf));
        return false;
    }
    /* Until a pending flip finishes, the paint target is the buffer on screen. */
    mipidsi_finish_present(self);
    uint8_t presented = self->draw_index;
    /* draw_bitmap with a panel buffer writes the cache back and switches the
     * buffer the DMA restarts on, with no copy. The frame count is read after the
     * promote, so a frame that ends between the two only makes wait() longer. */
    mipidsi_raise_esp_err(esp_lcd_panel_draw_bitmap(
        self->panel, 0, 0, self->width, self->height, self->fbs[presented]));
    self->presented = presented;
    self->present_frames = s_mipidsi_frames;
    self->present_pending = true;
    return true;
}

static void mipidsi_check_live(mipidsi_display_obj_t *self) {
    if (self->deinited || self->panel == NULL || self->buf == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("MIPI DSI display is deinited"));
    }
}

static mp_obj_t mipidsi_display_refresh(mp_obj_t self_in) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_check_live(self);
    if (self->num_fbs == 2) {
        /* Flip, then bring the new back buffer up to date: whatever was painted
         * with fill_rect() and blit() stays on screen, as with one buffer. A
         * program that repaints every frame uses present() and wait(). */
        /* After present() the flip is already under way: finish it rather than
         * flip a second time, which would show the older buffer again. */
        if (self->present_pending || mipidsi_start_present(self)) {
            mipidsi_finish_present(self);
            /* self->presented is the buffer now on screen; painting moved to the other. */
            memcpy(self->fbs[self->draw_index], self->fbs[self->presented], self->buf_len);
        }
        return mp_const_none;
    }
    /* Address and size must be cache-line aligned (see mipidsi_alloc_framebuffer). */
    mipidsi_raise_esp_err(esp_cache_msync(
        self->buf, mipidsi_align_up(self->buf_len), ESP_CACHE_MSYNC_FLAG_DIR_C2M));
    mipidsi_raise_esp_err(esp_lcd_panel_draw_bitmap(self->panel, 0, 0, self->width, self->height, self->buf));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_display_refresh_obj, mipidsi_display_refresh);

/* present() promotes the back buffer and returns at once. Until wait() returns,
 * the buffer just presented is on its way to the screen: don't paint it.
 * blit(), fill_rect(), framebuffers() and refresh() wait for the flip
 * themselves. With one buffer it is refresh(). */
static mp_obj_t mipidsi_display_present(mp_obj_t self_in) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_check_live(self);
    mipidsi_start_present(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_display_present_obj, mipidsi_display_present);

/* wait() returns once the screen shows the buffer present() started on and
 * painting has moved to the other one. At once when nothing is pending. */
static mp_obj_t mipidsi_display_wait(mp_obj_t self_in) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_check_live(self);
    mipidsi_finish_present(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_display_wait_obj, mipidsi_display_wait);

/* The bytearray view of one panel buffer, made once. Panel buffers belong to
 * the panel: the view borrows them and lasts until deinit. */
static mp_obj_t mipidsi_view(mipidsi_display_obj_t *self, size_t i) {
    if (self->views[i] == MP_OBJ_NULL) {
        self->views[i] = mp_obj_new_bytearray_by_ref(self->buf_len, self->fbs[i]);
    }
    return self->views[i];
}

/* framebuffers() gives the buffers in paint order, the one to paint first at
 * the front, as a tuple made once per order: (back, front) with two buffers,
 * (buffer,) with one. */
static mp_obj_t mipidsi_display_framebuffers(mp_obj_t self_in) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_check_live(self);
    mipidsi_finish_present(self);
    if (self->num_fbs < 2) {
        if (self->orders[0] == MP_OBJ_NULL) {
            if (self->views[0] == MP_OBJ_NULL) {
                self->views[0] = mp_obj_new_bytearray_by_ref(self->buf_len, self->buf);
            }
            self->orders[0] = mp_obj_new_tuple(1, &self->views[0]);
        }
        return self->orders[0];
    }
    uint8_t back = self->draw_index;
    if (self->orders[back] == MP_OBJ_NULL) {
        mp_obj_t items[2] = { mipidsi_view(self, back), mipidsi_view(self, 1 - back) };
        self->orders[back] = mp_obj_new_tuple(2, items);
    }
    return self->orders[back];
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_display_framebuffers_obj, mipidsi_display_framebuffers);

/* Present the rows LVGL changed: cache-sync them, then submit that row band.
 *
 * An earlier version synced the cache only, assuming the DPI engine keeps
 * scanning self->buf on its own.  It does not on this panel -- without a
 * draw_bitmap the framebuffer is sampled once and never again, so a GUI
 * rendering straight into the shared framebuffer froze on whatever frame
 * happened to be present when something last called refresh().  Verified on an
 * ESP32-P4 720x720 DSI panel: a UI stuck on its first frame animated smoothly
 * as soon as show() was called per frame.
 *
 * Rows are packed (row_stride == width * 2), so the dirty band is contiguous
 * and can be handed to the panel without a staging copy.  Only the changed
 * rows are submitted, which is what makes this cheaper than a full refresh. */
static mp_obj_t mipidsi_display_refresh_rect(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    if (self->deinited || self->panel == NULL || self->buf == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("MIPI DSI display is deinited"));
    }
    mipidsi_finish_present(self);
    int x = mp_obj_get_int(args[1]);
    int y = mp_obj_get_int(args[2]);
    int w = mp_obj_get_int(args[3]);
    int h = mp_obj_get_int(args[4]);
    if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > self->width || y + h > self->height) {
        mp_raise_ValueError(MP_ERROR_TEXT("refresh rect out of range"));
    }
    mipidsi_msync_rows(self, y, h);
    /* x/w are widened to the full row: the band stays contiguous either way,
     * and partial-width source rows are not a layout esp_lcd accepts. */
    mipidsi_raise_esp_err(esp_lcd_panel_draw_bitmap(
        self->panel, 0, y, self->width, y + h,
        self->buf + (size_t)y * self->row_stride));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mipidsi_display_refresh_rect_obj, 5, 5, mipidsi_display_refresh_rect);

/* blit(buf, x, y, w, h) — fast RGB565 copy; Python memoryview row slices into
 * this SPIRAM FB are ~25ms/row on ESP32-P4 (LVGL partial flushes WDT). */
static mp_obj_t mipidsi_display_blit(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    if (self->deinited || self->buf == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("MIPI DSI display is deinited"));
    }
    mipidsi_finish_present(self);
    mp_buffer_info_t srcinfo;
    mp_get_buffer_raise(args[1], &srcinfo, MP_BUFFER_READ);
    int x = mp_obj_get_int(args[2]);
    int y = mp_obj_get_int(args[3]);
    int w = mp_obj_get_int(args[4]);
    int h = mp_obj_get_int(args[5]);
    if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > self->width || y + h > self->height) {
        mp_raise_ValueError(MP_ERROR_TEXT("blit rect out of range"));
    }
    size_t row_bytes = (size_t)w * self->bytes_per_pixel;
    if (srcinfo.len < row_bytes * (size_t)h) {
        mp_raise_ValueError(MP_ERROR_TEXT("blit buffer too small"));
    }
    const uint8_t *src = srcinfo.buf;
    uint8_t *dst = self->buf + (size_t)y * self->row_stride + (size_t)x * self->bytes_per_pixel;
    for (int row = 0; row < h; row++) {
        memcpy(dst, src, row_bytes);
        dst += self->row_stride;
        src += row_bytes;
    }
    mipidsi_msync_rows(self, y, h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mipidsi_display_blit_obj, 6, 6, mipidsi_display_blit);

/* Without this, displaydev's FBDisplay.fill_rect falls through to a banded blit
 * (a w*rows temporary built in Python) or, before that existed, to per-row
 * memoryview assigns -- 1.387 s for a 100x100 fill on the P4 Touch-LCD-4B
 * (displayif#28). The pointer and the stride are right here. */
static mp_obj_t mipidsi_display_fill_rect(size_t n_args, const mp_obj_t *args) {
    (void)n_args;
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(args[0]);
    if (self->deinited || self->buf == NULL) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("MIPI DSI display is deinited"));
    }
    mipidsi_finish_present(self);
    int x = mp_obj_get_int(args[1]);
    int y = mp_obj_get_int(args[2]);
    int w = mp_obj_get_int(args[3]);
    int h = mp_obj_get_int(args[4]);
    uint32_t color = (uint32_t)mp_obj_get_int_truncated(args[5]);
    if (!displayif_fb_rect_ok(x, y, w, h, self->width, self->height)) {
        mp_raise_ValueError(MP_ERROR_TEXT("fill_rect out of range"));
    }
    if (self->bytes_per_pixel == 2) {
        displayif_fb_fill_rect16(self->buf, self->row_stride, x, y, w, h, (uint16_t)color);
    } else {
        displayif_fb_fill_rect_packed(self->buf, self->row_stride, x, y, w, h, color, 24);
    }
    mipidsi_msync_rows(self, y, h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(mipidsi_display_fill_rect_obj, 6, 6, mipidsi_display_fill_rect);

static mp_int_t mipidsi_display_get_buffer(mp_obj_t self_in, mp_buffer_info_t *bufinfo, mp_uint_t flags) {
    (void)flags;
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (self->deinited || self->buf == NULL) {
        bufinfo->buf = NULL;
        bufinfo->len = 0;
        bufinfo->typecode = 'B';
        return 0;
    }
    mipidsi_finish_present(self);
    bufinfo->buf = self->buf;
    bufinfo->len = self->buf_len;
    /* Byte-addressable for displaysys.FBDisplay (RGB565 packed). */
    bufinfo->typecode = 'B';
    return 0;
}

static mp_obj_t mipidsi_display_deinit(mp_obj_t self_in) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    mipidsi_display_deinit_internal(self);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(mipidsi_display_deinit_obj, mipidsi_display_deinit);

static void mipidsi_display_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    mipidsi_display_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (dest[0] == MP_OBJ_NULL) {
        /* Custom attr replaces locals_dict lookup on this port — expose methods here. */
        if (attr == MP_QSTR_width) {
            dest[0] = mp_obj_new_int(self->width);
        } else if (attr == MP_QSTR_height) {
            dest[0] = mp_obj_new_int(self->height);
        } else if (attr == MP_QSTR_row_stride) {
            dest[0] = mp_obj_new_int(self->row_stride);
        } else if (attr == MP_QSTR_color_depth) {
            dest[0] = mp_obj_new_int(self->bytes_per_pixel * 8);
        } else if (attr == MP_QSTR_pixel_clock_frequency) {
            dest[0] = mp_obj_new_int_from_uint(self->pixel_clock_frequency);
        } else if (attr == MP_QSTR_refresh) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_refresh_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_present) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_present_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_wait) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_wait_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_framebuffers) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_framebuffers_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_buffer_count) {
            dest[0] = mp_obj_new_int(self->num_fbs);
        } else if (attr == MP_QSTR_refresh_rect && self->num_fbs < 2) {
            /* With two buffers a band has no buffer of its own to promote: a GUI
             * presents with present() instead. */
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_refresh_rect_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_blit) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_blit_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_fill_rect) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_fill_rect_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR_deinit) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_deinit_obj);
            dest[1] = self_in;
        } else if (attr == MP_QSTR___del__) {
            dest[0] = MP_OBJ_FROM_PTR(&mipidsi_display_deinit_obj);
            dest[1] = self_in;
        }
    }
}

static void mipidsi_bus_attr(mp_obj_t self_in, qstr attr, mp_obj_t *dest) {
    mipidsi_bus_obj_t *self = MP_OBJ_TO_PTR(self_in);
    if (dest[0] == MP_OBJ_NULL) {
        /* What the PHY really runs at, which can be above minimum_frequency. */
        if (attr == MP_QSTR_frequency) {
            dest[0] = mp_obj_new_int_from_uint(self->frequency);
        } else if (attr == MP_QSTR_num_lanes) {
            dest[0] = mp_obj_new_int(self->num_lanes);
        } else {
            /* deinit and __del__ are in locals_dict. */
            dest[1] = MP_OBJ_SENTINEL;
        }
    }
}

static const mp_rom_map_elem_t mipidsi_bus_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&mipidsi_bus_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&mipidsi_bus_deinit_obj) },
};
static MP_DEFINE_CONST_DICT(mipidsi_bus_locals_dict, mipidsi_bus_locals_dict_table);

static const mp_rom_map_elem_t mipidsi_display_locals_dict_table[] = {
    { MP_ROM_QSTR(MP_QSTR_refresh), MP_ROM_PTR(&mipidsi_display_refresh_obj) },
    { MP_ROM_QSTR(MP_QSTR_refresh_rect), MP_ROM_PTR(&mipidsi_display_refresh_rect_obj) },
    { MP_ROM_QSTR(MP_QSTR_present), MP_ROM_PTR(&mipidsi_display_present_obj) },
    { MP_ROM_QSTR(MP_QSTR_wait), MP_ROM_PTR(&mipidsi_display_wait_obj) },
    { MP_ROM_QSTR(MP_QSTR_framebuffers), MP_ROM_PTR(&mipidsi_display_framebuffers_obj) },
    { MP_ROM_QSTR(MP_QSTR_blit), MP_ROM_PTR(&mipidsi_display_blit_obj) },
    { MP_ROM_QSTR(MP_QSTR_fill_rect), MP_ROM_PTR(&mipidsi_display_fill_rect_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&mipidsi_display_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&mipidsi_display_deinit_obj) },
};
static MP_DEFINE_CONST_DICT(mipidsi_display_locals_dict, mipidsi_display_locals_dict_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    mipidsi_display_type,
    MP_QSTR_Display,
    MP_TYPE_FLAG_NONE,
    make_new, mipidsi_display_make,
    attr, mipidsi_display_attr,
    locals_dict, &mipidsi_display_locals_dict,
    buffer, mipidsi_display_get_buffer
);

static MP_DEFINE_CONST_OBJ_TYPE(
    mipidsi_bus_type,
    MP_QSTR_Bus,
    MP_TYPE_FLAG_NONE,
    make_new, mipidsi_bus_make,
    attr, mipidsi_bus_attr,
    locals_dict, &mipidsi_bus_locals_dict
);

static const mp_rom_map_elem_t mipidsi_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_mipidsi) },
    DISPLAYIF_REVISION_ENTRY,
    { MP_ROM_QSTR(MP_QSTR_Bus), MP_ROM_PTR(&mipidsi_bus_type) },
    { MP_ROM_QSTR(MP_QSTR_Display), MP_ROM_PTR(&mipidsi_display_type) },
};
static MP_DEFINE_CONST_DICT(mipidsi_module_globals, mipidsi_module_globals_table);

const mp_obj_module_t mipidsi_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&mipidsi_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_mipidsi, mipidsi_user_cmodule);

#endif /* SOC_MIPI_DSI_SUPPORTED */
