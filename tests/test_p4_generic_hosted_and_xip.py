# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check generic ESP32-P4 ESP-Hosted and PSRAM/XIP support.

    PYTHONPATH=tests python3 -m unittest test_p4_generic_hosted_and_xip -v
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "patches"))
import apply_patches  # noqa: E402
import build_mp  # noqa: E402
import release_firmware  # noqa: E402
from pins import read as read_pins  # noqa: E402

PATCH_HOSTED = REPO / "patches" / "esp_hosted" / "0001-esp-hosted-defer-host-init-for-runtime-sdio-config.patch"
PATCH_0129 = REPO / "patches" / "micropython" / "0129-micropython-esp32-configure-esp-hosted-sdio-at-runtime.patch"
PATCH_0130 = REPO / "patches" / "micropython" / "0130-micropython-esp32-cap-psram-split-heap-growth-under-xip.patch"
CAMERAIO_C = REPO / "modules" / "cameraio" / "src" / "mod_cameraio.c"


class PatchSeriesTests(unittest.TestCase):
    def test_main_and_s31_series_include_expected_patches(self):
        main_names = {p.name for p in apply_patches.series(s31=False)}
        s31_names = {p.name for p in apply_patches.series(s31=True)}

        self.assertIn(PATCH_0129.name, main_names)
        self.assertIn(PATCH_0130.name, main_names)
        # S31 has no ESP-Hosted.
        self.assertNotIn(PATCH_0129.name, s31_names)
        self.assertIn(PATCH_0130.name, s31_names)

    def test_provenance_records_new_patches(self):
        data = json.loads((REPO / "provenance.json").read_text())
        self.assertIn(PATCH_HOSTED.name, data["esp_hosted_patches"])
        self.assertIn(PATCH_0129.name, data["patches"])
        self.assertIn(PATCH_0130.name, data["patches"])

    def test_esp_hosted_patch_applies_and_disables_ctor_dtor(self):
        text = PATCH_HOSTED.read_text()
        self.assertIn("port_esp_hosted_host_init.c", text)
        self.assertIn("+#if 0", text)
        self.assertIn("+#endif", text)
        self.assertLess(text.index("+#if 0"), text.index(" DEFINE_LOG_TAG(host_init);"))
        self.assertLess(text.index(" DEFINE_LOG_TAG(host_init);"), text.index("+#endif"))

        override = os.environ.get("ESP_HOSTED")
        hosted = Path(override) if override else REPO / "deps" / "espressif__esp_hosted"
        if not (hosted / ".git").exists():
            message = f"no ESP-Hosted checkout at {hosted}"
            if override or os.environ.get("CI") == "true":
                self.fail(message)
            self.skipTest(message)

        commit = read_pins(REPO)["espressif__esp_hosted"].ref

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "esp_hosted"
            work.mkdir()
            arc = subprocess.Popen(["git", "-C", hosted, "archive", commit], stdout=subprocess.PIPE)
            tar = subprocess.Popen(["tar", "-x", "-C", str(work)], stdin=arc.stdout)
            arc.stdout.close()
            self.assertEqual(tar.wait(), 0)
            self.assertEqual(arc.wait(), 0)
            subprocess.run(["git", "-C", str(work), "init", "-q"], check=True)
            res = subprocess.run(["git", "-C", str(work), "apply", str(PATCH_HOSTED)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)


class RuntimeHostedConfigPatchTests(unittest.TestCase):
    def test_p4_c6_and_p4_eye_selectors_stay_distinct_and_intact(self):
        board = "ESP32_GENERIC_P4"
        variants = build_mp.variants("esp32", board)
        self.assertIn("P4X_EYE", variants)
        eye_board_dir = REPO / "boards" / "micropython" / "esp32" / "ESPRESSIF_ESP32_P4X_EYE"
        eye_variant_dir = REPO / "variants" / "esp32" / "ESP32_GENERIC_P4" / "P4X_EYE"
        self.assertIsNone(build_mp.esp32_product_board(board, "C6_WIFI"))
        self.assertEqual(build_mp.esp32_product_board(board, "P4X_EYE"), eye_board_dir)

        c6_cell = release_firmware.cell("mp-p4-c6")
        eye_cell = release_firmware.cell("mp-p4-eye")
        self.assertEqual((c6_cell["board"], c6_cell["variant"]), (board, "C6_WIFI"))
        self.assertEqual((eye_cell["board"], eye_cell["variant"]), (board, "P4X_EYE"))
        self.assertNotEqual(c6_cell["label"], eye_cell["label"])
        self.assertNotIn("asset_aliases", c6_cell)
        self.assertNotIn("asset_aliases", eye_cell)

        c6_fragment, _ = build_mp.esp32_fragment("esp32p4", [], board, "C6_WIFI", "16MB", None)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=y", c6_fragment)
        self.assertNotIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=n", c6_fragment)
        self.assertNotIn("CONFIG_ESP_HOSTED_ENABLED=n", c6_fragment)
        self.assertNotIn("CONFIG_ESP_WIFI_REMOTE_ENABLED=n", c6_fragment)

        eye_fragment, _ = build_mp.esp32_fragment("esp32p4", [], board, "P4X_EYE", "16MB", None)
        self.assertIn("CONFIG_ESP_HOSTED_PRIV_SDIO_PIN_CMD_SLOT_1=27", eye_fragment)
        self.assertIn("CONFIG_ESP_HOSTED_PRIV_SDIO_PIN_CLK_SLOT_1=28", eye_fragment)
        self.assertIn("CONFIG_ESP_HOSTED_SDIO_GPIO_RESET_SLAVE=9", eye_fragment)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=n", eye_fragment)

        for name in ("board.json", "manifest.py", "mpconfigboard.cmake", "mpconfigboard.h", "sdkconfig.board"):
            self.assertTrue((eye_board_dir / name).is_file(), name)
        for name in ("mpconfigvariant.cmake", "partitions.csv"):
            self.assertTrue((eye_variant_dir / name).is_file(), name)

        eye_sdkconfig = (eye_board_dir / "sdkconfig.board").read_text()
        self.assertIn("CONFIG_ESP_HOSTED_PRIV_SDIO_PIN_CMD_SLOT_1=27", eye_sdkconfig)
        self.assertIn("CONFIG_ESP_HOSTED_PRIV_SDIO_PIN_CLK_SLOT_1=28", eye_sdkconfig)
        self.assertIn("CONFIG_ESP_HOSTED_SDIO_GPIO_RESET_SLAVE=9", eye_sdkconfig)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=n", eye_sdkconfig)
        eye_header = (eye_board_dir / "mpconfigboard.h").read_text()
        self.assertIn("#define MICROPY_TASK_STACK_SIZE (32 * 1024)", eye_header)
        self.assertIn("#define MICROPY_HW_SDMMC_DRIVE_STRENGTH (2)", eye_header)
        eye_variant = (eye_variant_dir / "mpconfigvariant.cmake").read_text()
        self.assertIn("include(boards/ESP32_GENERIC_P4/mpconfigvariant_C6_WIFI.cmake)", eye_variant)
        self.assertIn('MICROPY_HW_BOARD_NAME="Espressif ESP32-P4X-EYE"', eye_variant)

    def test_0129_guards_nvs_validation_and_call_sites(self):
        text = PATCH_0129.read_text()
        # No boot-time esp_hosted_sdio_set_config() hook in MICROPY_ESP_IDF_ENTRY().
        self.assertNotIn("MICROPY_ESP_IDF_ENTRY", text)
        self.assertNotIn("esp_hosted_load_sdio_config", text)
        self.assertIn("static esp_err_t esp_hosted_read_sdio_config(struct esp_hosted_sdio_config *out_cfg)", text)
        # NVS namespace and key match patch 0127's convention.
        self.assertIn('nvs_open("omnipython", NVS_READONLY, &nvs)', text)
        self.assertIn('nvs_get_blob(nvs, "hosted_sdio", blob, &len)', text)
        self.assertIn("slot >= SOC_SDMMC_NUM_SLOTS", text)
        self.assertIn("blob[i] >= SOC_GPIO_PIN_COUNT || !GPIO_IS_VALID_OUTPUT_GPIO((gpio_num_t)blob[i])", text)
        self.assertIn("cfg.iomux_enable = false;", text)
        self.assertIn("esp_hosted_sdio_set_config(&cfg)", text)
        # Safe P4 hold register checks for GPIO 0-15 (LP pads) and rev3+.
        self.assertIn("HAL_CONFIG(CHIP_SUPPORT_MIN_REV) >= 300", text)
        self.assertIn("LP_SYS.pad_rtc_hold_ctrl0", text)
        self.assertIn("LP_IOMUX.lp_pad_hold", text)
        self.assertIn("HP_SYSTEM.gpio_o_hold_ctrl0", text)
        self.assertIn("HP_SYSTEM.gpio_o_hold_ctrl1", text)
        # Both Wi-Fi and NimBLE call esp_hosted_ensure_init() before starting.
        self.assertIn("diff --git a/ports/esp32/network_wlan.c b/ports/esp32/network_wlan.c", text)
        self.assertIn("esp_exceptions(esp_hosted_ensure_init());", text)
        self.assertIn("diff --git a/ports/esp32/mpnimbleport.c b/ports/esp32/mpnimbleport.c", text)
        self.assertIn("esp_err_t hosted_err = esp_hosted_ensure_init();", text)
        self.assertIn("return hosted_err == ESP_ERR_NO_MEM ? MP_ENOMEM : MP_EIO;", text)

    def _extract_0129_hosted_c_block(self):
        """Reconstruct the post-patch CONFIG_ESP_HOSTED_ENABLED C block from patch 0129."""
        lines = PATCH_0129.read_text().splitlines()
        in_main = False
        hunk_lines = []
        hunks = []
        for line in lines:
            if line.startswith("diff --git "):
                if hunk_lines:
                    hunks.append(hunk_lines)
                    hunk_lines = []
                in_main = line == "diff --git a/ports/esp32/main.c b/ports/esp32/main.c"
                continue
            if not in_main:
                continue
            if line.startswith("@@"):
                if hunk_lines:
                    hunks.append(hunk_lines)
                hunk_lines = []
                continue
            hunk_lines.append(line)
        if hunk_lines:
            hunks.append(hunk_lines)

        target_hunk = None
        for hunk in hunks:
            if any("esp_hosted_ensure_init" in line for line in hunk):
                target_hunk = hunk
                break
        self.assertIsNotNone(target_hunk, "failed to locate hosted C hunk in patch 0129")

        collecting = False
        out = []
        for line in target_hunk:
            if not collecting:
                if line == "+#if defined(CONFIG_ESP_HOSTED_ENABLED) && CONFIG_ESP_HOSTED_ENABLED":
                    collecting = True
                    out.append(line[1:])
                continue
            if line.startswith(" void mp_task("):
                break
            if line.startswith("-"):
                continue
            if line.startswith("+") or line.startswith(" "):
                out.append(line[1:])
        while out and not out[-1].strip():
            out.pop()
        self.assertTrue(out, "failed to extract hosted C block from patch 0129")
        self.assertEqual(out[-1].strip(), "#endif")
        return "\n".join(out) + "\n"

    def test_0129_c_unit_harness_pre_rev3_and_rev3_plus(self):
        cc = os.environ.get("CC", "gcc")
        if shutil.which(cc) is None:
            if os.environ.get("CI") == "true":
                self.fail(f"C compiler {cc!r} not found")
            self.skipTest(f"C compiler {cc!r} not found")

        hosted_block = self._extract_0129_hosted_c_block()
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NVS_BASE 0x1100
#define ESP_ERR_NVS_NOT_FOUND (ESP_ERR_NVS_BASE + 0x02)
#define ESP_ERR_NVS_INVALID_HANDLE (ESP_ERR_NVS_BASE + 0x07)
#define ESP_ERR_NVS_INVALID_LENGTH (ESP_ERR_NVS_BASE + 0x0c)

static const char *esp_err_to_name(esp_err_t err) {
    (void)err;
    return "ERR";
}

#define ESP_LOGE(tag, fmt, ...) do { (void)(tag); (void)(fmt); } while (0)
#define ESP_LOGW(tag, fmt, ...) do { (void)(tag); (void)(fmt); } while (0)

typedef int StaticSemaphore_t;
typedef int *SemaphoreHandle_t;
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portMAX_DELAY 0
#define portENTER_CRITICAL(mux) do { (void)(mux); } while (0)
#define portEXIT_CRITICAL(mux) do { (void)(mux); } while (0)
static SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t *buf) { return buf; }
static int xSemaphoreTake(SemaphoreHandle_t sem, int wait) { (void)sem; (void)wait; return 1; }
static int xSemaphoreGive(SemaphoreHandle_t sem) { (void)sem; return 1; }

typedef enum {
    ESP_RST_POWERON = 1,
    ESP_RST_SW = 3,
    ESP_RST_DEEPSLEEP = 8,
} esp_reset_reason_t;

typedef int gpio_num_t;
typedef int gpio_mode_t;
#define GPIO_MODE_OUTPUT 2

#define SOC_SDMMC_NUM_SLOTS 2
#define SOC_GPIO_PIN_COUNT 55
#define SOC_RTCIO_PIN_COUNT 16
#define SOC_GPIO_VALID_DIGITAL_IO_PAD_MASK ((((1ULL << SOC_GPIO_PIN_COUNT) - 1ULL) & ~0xFFFFULL))
#define TEST_INPUT_ONLY_PIN 39
#define GPIO_IS_VALID_OUTPUT_GPIO(pin) ((pin) >= 0 && (pin) < SOC_GPIO_PIN_COUNT && (pin) != TEST_INPUT_ONLY_PIN)

#define HAL_CONFIG_CHIP_SUPPORT_MIN_REV CHIP_REV_VAL
#define HAL_CONFIG(x) HAL_CONFIG_##x
#define HAL_FORCE_READ_U32_REG_FIELD(reg, field) ((reg).field)

static struct {
    struct { uint32_t pad_rtc_hold_ctrl0; } pad_rtc_hold_ctrl0;
    struct { uint32_t pad_rtc_hold_ctrl1; } pad_rtc_hold_ctrl1;
} LP_SYS;

static struct {
    struct { uint32_t reg_lp_gpio_hold; } lp_pad_hold;
} LP_IOMUX;

static struct {
    struct { uint32_t reg_gpio_0_hold_low; } gpio_o_hold_ctrl0;
    struct { uint32_t reg_gpio_0_hold_high; } gpio_o_hold_ctrl1;
} HP_SYSTEM;

static int GPIO;
static bool stub_non_p4_hold[SOC_GPIO_PIN_COUNT];
static bool gpio_ll_is_digital_io_hold(int *hw, gpio_num_t pin) {
    (void)hw;
    return (pin >= 0 && pin < SOC_GPIO_PIN_COUNT) ? stub_non_p4_hold[pin] : false;
}

typedef uint32_t nvs_handle_t;
typedef int nvs_open_mode_t;
#define NVS_READONLY 0

typedef struct {
    void *port;
    int pin;
} gpio_pin_t;

struct esp_hosted_sdio_config {
    uint8_t slot;
    gpio_pin_t pin_clk;
    gpio_pin_t pin_cmd;
    gpio_pin_t pin_d0;
    gpio_pin_t pin_d1;
    gpio_pin_t pin_d2;
    gpio_pin_t pin_d3;
    gpio_pin_t pin_reset;
    bool iomux_enable;
};

static esp_reset_reason_t stub_reset_reason = ESP_RST_DEEPSLEEP;
static esp_err_t stub_hosted_init_err = ESP_OK;
static int stub_hosted_init_calls = 0;

static int stub_gpio_level_calls = 0;
static gpio_num_t stub_last_level_pin = -1;
static uint32_t stub_last_level_val = 99;
static int stub_gpio_dir_calls = 0;
static gpio_num_t stub_last_dir_pin = -1;
static gpio_mode_t stub_last_dir_mode = -1;
static int stub_gpio_hold_dis_calls = 0;
static gpio_num_t stub_last_hold_dis_pin = -1;

static esp_reset_reason_t esp_reset_reason(void) {
    return stub_reset_reason;
}

#if defined(CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE) && CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE
static struct esp_hosted_sdio_config INIT_DEFAULT_HOST_SDIO_CONFIG(void) {
    struct esp_hosted_sdio_config cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.slot = 1;
    cfg.pin_reset.pin = 54;
    cfg.iomux_enable = true;
    return cfg;
}

static esp_err_t stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
static esp_err_t stub_nvs_get_err = ESP_OK;
static uint8_t stub_nvs_blob[16];
static size_t stub_nvs_blob_len = 0;
static int stub_nvs_open_calls = 0;
static int stub_nvs_close_calls = 0;
static esp_err_t stub_set_config_err = ESP_OK;
static int stub_set_config_calls = 0;
static struct esp_hosted_sdio_config stub_last_cfg;

static esp_err_t nvs_open(const char *ns, nvs_open_mode_t mode, nvs_handle_t *out) {
    assert(strcmp(ns, "omnipython") == 0);
    assert(mode == NVS_READONLY);
    stub_nvs_open_calls++;
    if (stub_nvs_open_err != ESP_OK) {
        return stub_nvs_open_err;
    }
    *out = 42;
    return ESP_OK;
}

static esp_err_t nvs_get_blob(nvs_handle_t h, const char *key, void *out_val, size_t *len) {
    assert(h == 42);
    assert(strcmp(key, "hosted_sdio") == 0);
    if (stub_nvs_get_err != ESP_OK) {
        return stub_nvs_get_err;
    }
    if (stub_nvs_blob_len > *len) {
        *len = stub_nvs_blob_len;
        return ESP_ERR_NVS_INVALID_LENGTH;
    }
    memcpy(out_val, stub_nvs_blob, stub_nvs_blob_len);
    *len = stub_nvs_blob_len;
    return ESP_OK;
}

static void nvs_close(nvs_handle_t h) {
    assert(h == 42);
    stub_nvs_close_calls++;
}

static esp_err_t esp_hosted_sdio_set_config(struct esp_hosted_sdio_config *cfg) {
    stub_set_config_calls++;
    if (cfg != NULL) {
        stub_last_cfg = *cfg;
    }
    return stub_set_config_err;
}
#endif

static esp_err_t esp_hosted_init(void) {
    stub_hosted_init_calls++;
    return stub_hosted_init_err;
}

static esp_err_t gpio_set_level(gpio_num_t pin, uint32_t level) {
    stub_gpio_level_calls++;
    stub_last_level_pin = pin;
    stub_last_level_val = level;
    return ESP_OK;
}

static esp_err_t gpio_set_direction(gpio_num_t pin, gpio_mode_t mode) {
    stub_gpio_dir_calls++;
    stub_last_dir_pin = pin;
    stub_last_dir_mode = mode;
    return ESP_OK;
}

static esp_err_t gpio_hold_dis(gpio_num_t pin) {
    stub_gpio_hold_dis_calls++;
    stub_last_hold_dis_pin = pin;
    return ESP_OK;
}

/* --- Patched block from 0129 begins --- */
''' + hosted_block + r'''
/* --- Patched block from 0129 ends --- */

static void clear_hold_regs(void) {
    memset(&LP_SYS, 0, sizeof(LP_SYS));
    memset(&LP_IOMUX, 0, sizeof(LP_IOMUX));
    memset(&HP_SYSTEM, 0, sizeof(HP_SYSTEM));
    memset(stub_non_p4_hold, 0, sizeof(stub_non_p4_hold));
}

static void set_pin_held(gpio_num_t pin) {
#if defined(CONFIG_IDF_TARGET_ESP32P4) && CONFIG_IDF_TARGET_ESP32P4
#if HAL_CONFIG(CHIP_SUPPORT_MIN_REV) >= 300
    if (pin < 32) {
        LP_SYS.pad_rtc_hold_ctrl0.pad_rtc_hold_ctrl0 |= (1UL << pin);
    } else {
        LP_SYS.pad_rtc_hold_ctrl1.pad_rtc_hold_ctrl1 |= (1UL << (pin - 32));
    }
#else
    uint64_t bit_mask = 1ULL << pin;
    if (!(bit_mask & SOC_GPIO_VALID_DIGITAL_IO_PAD_MASK)) {
        LP_IOMUX.lp_pad_hold.reg_lp_gpio_hold |= (uint32_t)bit_mask;
    } else if (pin < 32 + SOC_RTCIO_PIN_COUNT) {
        HP_SYSTEM.gpio_o_hold_ctrl0.reg_gpio_0_hold_low |= (uint32_t)(bit_mask >> SOC_RTCIO_PIN_COUNT);
    } else {
        HP_SYSTEM.gpio_o_hold_ctrl1.reg_gpio_0_hold_high |= (uint32_t)(bit_mask >> (32 + SOC_RTCIO_PIN_COUNT));
    }
#endif
#else
    stub_non_p4_hold[pin] = true;
#endif
}

static void reset_state(void) {
    hosted_init_done = false;
    hosted_init_mutex = NULL;
    clear_hold_regs();
    stub_reset_reason = ESP_RST_DEEPSLEEP;
#if defined(CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE) && CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE
    stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
    stub_nvs_get_err = ESP_OK;
    memset(stub_nvs_blob, 0, sizeof(stub_nvs_blob));
    stub_nvs_blob_len = 0;
    stub_nvs_open_calls = 0;
    stub_nvs_close_calls = 0;
    stub_set_config_err = ESP_OK;
    stub_set_config_calls = 0;
    memset(&stub_last_cfg, 0, sizeof(stub_last_cfg));
#endif
    stub_hosted_init_err = ESP_OK;
    stub_hosted_init_calls = 0;
    stub_gpio_level_calls = 0;
    stub_last_level_pin = -1;
    stub_last_level_val = 99;
    stub_gpio_dir_calls = 0;
    stub_last_dir_pin = -1;
    stub_last_dir_mode = -1;
    stub_gpio_hold_dis_calls = 0;
    stub_last_hold_dis_pin = -1;
}

#if defined(CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE) && CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE
static void set_nvs_blob(const uint8_t *data, size_t len) {
    stub_nvs_open_err = ESP_OK;
    stub_nvs_get_err = ESP_OK;
    memcpy(stub_nvs_blob, data, len);
    stub_nvs_blob_len = len;
}
#endif

int main(void) {
    (void)esp_err_to_name;
    (void)gpio_ll_is_digital_io_hold;
    (void)GPIO;

    /* 1. Pin hold register checks: LP pad GPIO 9, HP low GPIO 20, HP high GPIO 54. */
    reset_state();
    assert(!esp_hosted_pin_is_held(9));
    assert(!esp_hosted_pin_is_held(20));
    assert(!esp_hosted_pin_is_held(54));
    set_pin_held(9);
    assert(esp_hosted_pin_is_held(9));
    assert(!esp_hosted_pin_is_held(20));
    assert(!esp_hosted_pin_is_held(54));
    clear_hold_regs();
    set_pin_held(20);
    assert(!esp_hosted_pin_is_held(9));
    assert(esp_hosted_pin_is_held(20));
    assert(!esp_hosted_pin_is_held(54));
    clear_hold_regs();
    set_pin_held(54);
    assert(!esp_hosted_pin_is_held(9));
    assert(!esp_hosted_pin_is_held(20));
    assert(esp_hosted_pin_is_held(54));

#if defined(CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE) && CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE
    /* 2. Absent at boot -> Python writes reset=10 before radio use -> ensure_init applies reset=10. */
    reset_state();
    esp_hosted_release_reset_hold();
    assert(stub_gpio_hold_dis_calls == 0);
    assert(stub_set_config_calls == 0);
    {
        const uint8_t map10[8] = {1, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(map10, sizeof(map10));
    }
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 1);
    assert(stub_last_cfg.slot == 1);
    assert(stub_last_cfg.pin_clk.pin == 18);
    assert(stub_last_cfg.pin_cmd.pin == 19);
    assert(stub_last_cfg.pin_d0.pin == 14);
    assert(stub_last_cfg.pin_d1.pin == 15);
    assert(stub_last_cfg.pin_d2.pin == 16);
    assert(stub_last_cfg.pin_d3.pin == 17);
    assert(stub_last_cfg.pin_reset.pin == 10);
    assert(stub_last_cfg.iomux_enable == false);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);
    /* Second call is a no-op. */
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 1);
    assert(stub_hosted_init_calls == 1);

    /* 3. Saved reset=9 at boot -> deep-sleep wake releases pin 9 without calling set_config;
          then Python updates NVS to reset=10 -> ensure_init applies reset=10 (NOT 9). */
    reset_state();
    {
        const uint8_t map9[8] = {1, 18, 19, 14, 15, 16, 17, 9};
        set_nvs_blob(map9, sizeof(map9));
    }
    set_pin_held(9);
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 0);
    assert(stub_gpio_level_calls == 1 && stub_last_level_pin == 9 && stub_last_level_val == 0);
    assert(stub_gpio_dir_calls == 1 && stub_last_dir_pin == 9 && stub_last_dir_mode == GPIO_MODE_OUTPUT);
    assert(stub_gpio_hold_dis_calls == 1 && stub_last_hold_dis_pin == 9);
    {
        const uint8_t map10[8] = {1, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(map10, sizeof(map10));
    }
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 1);
    assert(stub_last_cfg.pin_reset.pin == 10);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);

    /* 4. Saved reset=9 at boot -> Python clears key (ESP_ERR_NVS_NOT_FOUND) before radio use ->
          ensure_init makes 0 calls to set_config and 1 call to esp_hosted_init. */
    reset_state();
    {
        const uint8_t map9[8] = {1, 18, 19, 14, 15, 16, 17, 9};
        set_nvs_blob(map9, sizeof(map9));
    }
    set_pin_held(9);
    esp_hosted_release_reset_hold();
    assert(stub_set_config_calls == 0);
    assert(stub_gpio_hold_dis_calls == 1 && stub_last_hold_dis_pin == 9);
    stub_nvs_open_err = ESP_OK;
    stub_nvs_get_err = ESP_ERR_NVS_NOT_FOUND;
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);

    /* Also namespace-not-found on nvs_open -> defaults via esp_hosted_init. */
    reset_state();
    stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);

    /* 5. Injected NVS failure (ESP_ERR_NVS_INVALID_HANDLE = 0x1107) on nvs_open, then recovery. */
    reset_state();
    stub_nvs_open_err = ESP_ERR_NVS_INVALID_HANDLE;
    assert(esp_hosted_ensure_init() == ESP_ERR_NVS_INVALID_HANDLE);
    assert(stub_nvs_close_calls == 0);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 0);
    assert(hosted_init_done == false);
    {
        const uint8_t map10[8] = {1, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(map10, sizeof(map10));
    }
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 1);
    assert(stub_last_cfg.pin_reset.pin == 10);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);

    /* 6. Injected NVS failure (ESP_ERR_NVS_INVALID_HANDLE = 0x1107) on nvs_get_blob, then recovery. */
    reset_state();
    stub_nvs_open_err = ESP_OK;
    stub_nvs_get_err = ESP_ERR_NVS_INVALID_HANDLE;
    assert(esp_hosted_ensure_init() == ESP_ERR_NVS_INVALID_HANDLE);
    assert(stub_nvs_close_calls == 1);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 0);
    assert(hosted_init_done == false);
    stub_nvs_get_err = ESP_ERR_NVS_NOT_FOUND;
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);

    /* 7. Corrupt length (ESP_ERR_NVS_INVALID_LENGTH and short len=7), invalid slot,
          invalid GPIO (>= count and non-output), duplicate GPIO. */
    reset_state();
    stub_nvs_open_err = ESP_OK;
    stub_nvs_get_err = ESP_ERR_NVS_INVALID_LENGTH;
    assert(esp_hosted_ensure_init() == ESP_ERR_NVS_INVALID_LENGTH);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    reset_state();
    {
        const uint8_t short7[7] = {1, 18, 19, 14, 15, 16, 17};
        set_nvs_blob(short7, sizeof(short7));
    }
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_ARG);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    reset_state();
    {
        const uint8_t bad_slot[8] = {SOC_SDMMC_NUM_SLOTS, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(bad_slot, sizeof(bad_slot));
    }
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_ARG);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    reset_state();
    {
        const uint8_t bad_gpio_hi[8] = {1, 18, 19, 14, 15, 16, 17, SOC_GPIO_PIN_COUNT};
        set_nvs_blob(bad_gpio_hi, sizeof(bad_gpio_hi));
    }
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_ARG);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    reset_state();
    {
        const uint8_t bad_gpio_in[8] = {1, 18, 19, 14, 15, 16, 17, TEST_INPUT_ONLY_PIN};
        set_nvs_blob(bad_gpio_in, sizeof(bad_gpio_in));
    }
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_ARG);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    reset_state();
    {
        const uint8_t dup_gpio[8] = {1, 18, 19, 14, 15, 16, 17, 17};
        set_nvs_blob(dup_gpio, sizeof(dup_gpio));
    }
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_ARG);
    assert(stub_set_config_calls == 0 && stub_hosted_init_calls == 0 && !hosted_init_done);

    /* 8. esp_hosted_sdio_set_config() failure (ESP_ERR_INVALID_STATE) aborts init. */
    reset_state();
    {
        const uint8_t map10[8] = {1, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(map10, sizeof(map10));
    }
    stub_set_config_err = ESP_ERR_INVALID_STATE;
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_STATE);
    assert(stub_set_config_calls == 1);
    assert(stub_hosted_init_calls == 0);
    assert(hosted_init_done == false);

    /* 9. esp_hosted_release_reset_hold() error-safe and hold-gated behavior. */
    /* 9a. NVS error must NOT fall back to default pin 54 even when pin 54 is held. */
    reset_state();
    stub_nvs_open_err = ESP_ERR_NVS_INVALID_HANDLE;
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_gpio_level_calls == 0 && stub_gpio_dir_calls == 0 && stub_gpio_hold_dis_calls == 0);

    /* 9b. Corrupt blob must NOT touch default pin 54 even when pin 54 is held. */
    reset_state();
    {
        const uint8_t short7[7] = {1, 18, 19, 14, 15, 16, 17};
        set_nvs_blob(short7, sizeof(short7));
    }
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_gpio_level_calls == 0 && stub_gpio_dir_calls == 0 && stub_gpio_hold_dis_calls == 0);

    /* 9c. ESP_ERR_NVS_NOT_FOUND falls back to default pin 54, gated by pad hold. */
    reset_state();
    stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
    esp_hosted_release_reset_hold();
    assert(stub_gpio_hold_dis_calls == 0);
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_gpio_level_calls == 1 && stub_last_level_pin == 54 && stub_last_level_val == 0);
    assert(stub_gpio_dir_calls == 1 && stub_last_dir_pin == 54 && stub_last_dir_mode == GPIO_MODE_OUTPUT);
    assert(stub_gpio_hold_dis_calls == 1 && stub_last_hold_dis_pin == 54);

    /* 9d. Valid override reset=9 unheld must NOT touch pin 9 or default pin 54. */
    reset_state();
    {
        const uint8_t map9[8] = {1, 18, 19, 14, 15, 16, 17, 9};
        set_nvs_blob(map9, sizeof(map9));
    }
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_gpio_level_calls == 0 && stub_gpio_dir_calls == 0 && stub_gpio_hold_dis_calls == 0);

    /* 9e. Power-on reset never touches pins or NVS. */
    reset_state();
    stub_reset_reason = ESP_RST_POWERON;
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_nvs_open_calls == 0);
    assert(stub_gpio_hold_dis_calls == 0);

    /* 10. esp_hosted_init() failure leaves hosted_init_done false. */
    reset_state();
    stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
    stub_hosted_init_err = ESP_ERR_NO_MEM;
    assert(esp_hosted_ensure_init() == ESP_ERR_NO_MEM);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == false);
#else
    /* Non-SDIO hosted target still releases held default reset pin and initializes hosted. */
    reset_state();
    esp_hosted_release_reset_hold();
    assert(stub_gpio_hold_dis_calls == 0);
    set_pin_held(54);
    esp_hosted_release_reset_hold();
    assert(stub_gpio_hold_dis_calls == 1 && stub_last_hold_dis_pin == 54);
    assert(esp_hosted_ensure_init() == ESP_OK);
    assert(stub_hosted_init_calls == 1);
    assert(hosted_init_done == true);
#endif
    return 0;
}
'''

        configs = (
            ("p4_pre_rev3", ["-DCONFIG_IDF_TARGET_ESP32P4=1", "-DCHIP_REV_VAL=100",
                             "-DCONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE=1"]),
            ("p4_rev3_plus", ["-DCONFIG_IDF_TARGET_ESP32P4=1", "-DCHIP_REV_VAL=300",
                              "-DCONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE=1"]),
            ("non_p4_no_sdio", ["-DCHIP_REV_VAL=100"]),
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "test_0129.c"
            src.write_text(harness)
            for label, extra_defs in configs:
                exe = Path(tmp) / f"test_0129_{label}"
                cmd = [
                    cc, "-Wall", "-Wextra", "-Werror", "-Wundef",
                    "-DCONFIG_ESP_HOSTED_ENABLED=1",
                    "-DCONFIG_ESP_HOSTED_GPIO_SLAVE_RESET_SLAVE=54",
                    *extra_defs,
                    str(src), "-o", str(exe),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"{label} compile failed:\n{res.stderr}")
                run = subprocess.run([str(exe)], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, f"{label} run failed:\n{run.stderr}")


class CameraAndPsramXipTests(unittest.TestCase):
    def test_cameraio_disables_unused_csi_backup_buffer(self):
        text = CAMERAIO_C.read_text()
        m = re.search(r"esp_cam_ctlr_csi_config_t\s+csi_cfg\s*=\s*\{(.*?)\};", text, re.S)
        self.assertIsNotNone(m, "csi_cfg initializer not found")
        self.assertRegex(m.group(1), r"\.bk_buffer_dis\s*=\s*1\b")

    def test_cameraio_frame_bytes_cover_csi_fb_size_for_all_modes(self):
        # ESP-IDF's esp_cam_ctlr_csi.c computes fb_size_in_bytes from
        # output_data_color_type bit depth * w * h / 8 (8-bit aligned).
        text = CAMERAIO_C.read_text()
        self.assertIn("c->raw\n        ? (size_t)c->width * c->height * c->raw_bits / 8\n        : (size_t)c->width * c->height * c->bytes_per_px;", text)
        modes = (
            ("rgb565", 640, 480, 2, 16),
            ("rgb565", 1280, 720, 2, 16),
            ("rgb565", 1920, 1080, 2, 16),
            ("rgb888", 1280, 720, 3, 16),
            ("raw8", 1280, 720, 1, 8),
            ("raw10", 1280, 720, None, 10),
            ("raw12", 1920, 1080, None, 12),
        )
        for name, w, h, bpp, csi_bits in modes:
            cam_bytes = (w * h * csi_bits // 8) if bpp is None else (w * h * bpp)
            csi_bytes = (w * h * csi_bits) // 8
            self.assertEqual((w * h * csi_bits) % 8, 0, name)
            self.assertGreaterEqual(cam_bytes, csi_bytes, name)

    def test_0130_caps_split_heap_growth_without_changing_task_stack(self):
        text = PATCH_0130.read_text()
        self.assertIn("#if defined(MICROPY_GC_SPLIT_HEAP_MAX_GROWTH) && MICROPY_GC_SPLIT_HEAP_MAX_GROWTH > 0", text)
        self.assertIn("size_t to_alloc = MIN(avail, MAX(grow, needed));", text)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM", text)
        self.assertIn("#define MICROPY_GC_SPLIT_HEAP_MAX_GROWTH (512 * 1024)", text)
        self.assertNotIn("MICROPY_TASK_STACK_SIZE", text)


if __name__ == "__main__":
    unittest.main()
