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
PATCH_0075 = REPO / "patches" / "micropython" / "0075-micropython-usb-networking-leases-name-no-dns-server.patch"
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

            self._check_hosted_init_callback(work)

    def _check_hosted_init_callback(self, work):
        cc = os.environ.get("CC", "gcc")
        if shutil.which(cc) is None:
            if os.environ.get("CI") == "true":
                self.fail(f"C compiler {cc!r} not found")
            self.skipTest(f"C compiler {cc!r} not found")

        host = work / "host"
        api = (host / "api/src/esp_hosted_api.c").read_text()
        api_headers = re.findall(r'^#include "([^"]+)"', api.split("#if H_DPP_SUPPORT", 1)[0], re.M)
        public_headers = (host / "esp_hosted.h").read_text()
        headers = set(api_headers) | set(re.findall(r'^#include "([^"]+)"', public_headers, re.M))
        harness = work / "init-callback"
        harness.mkdir()

        # Keep the actual headers that define the table, and emulate only their
        # ESP-IDF dependencies and the headers that load the host configuration.
        stubs = {
            "esp_event_base.h": "typedef const char *esp_event_base_t;\n",
            "esp_hosted_api_types.h": "typedef int esp_hosted_coprocessor_fwver_t;\n",
            "esp_hosted_event.h": '#define ESP_HOSTED_EVENT "hosted"\n#define ESP_HOSTED_EVENT_TRANSPORT_UP 3\n',
            "esp_hosted_api_priv.h": '#include "port_esp_hosted_host_config.h"\n',
            "port_esp_hosted_host_os.h": (
                '#include "port_esp_hosted_host_config.h"\n#include "esp_hosted_os_abstraction.h"\n'
            ),
            "port_esp_hosted_host_config.h": "#define H_USE_MEMPOOL 1\n",
            "transport_drv.h": "uint8_t is_transport_tx_ready(void);\n",
        }
        for name in headers | stubs.keys():
            path = harness / name
            if name in ("esp_hosted.h", "esp_hosted_os_abstraction.h"):
                shutil.copyfile(host / name, path)
            else:
                path.write_text(stubs.get(name, ""))

        callback = re.search(r"static void transport_active_cb\(void\)\n\{.*?\n\}", api, re.S)
        self.assertIsNotNone(callback)
        queries = re.findall(r"uint8_t esp_hosted_is_transport_\w+\(void\)\n\{.*?\n\}", api, re.S)
        self.assertEqual(len(queries), 2)
        (harness / "api.c").write_text(
            "".join(f'#include "{name}"\n' for name in api_headers)
            + '#define ESP_LOGI(...) ((void)0)\n#define HOSTED_BLOCK_MAX UINT32_MAX\n'
            + "static uint8_t esp_hosted_transport_up;\n"
            + "\n".join([*queries, callback[0]]) + "\n"
            + "void (*init_callback)(void) = transport_active_cb;\n"
            + "size_t api_event_offset(void) { return offsetof(hosted_osi_funcs_t, _h_event_post); }\n"
        )
        (harness / "driver.c").write_text(r'''
#include <assert.h>
#include <string.h>
#include "port_esp_hosted_host_os.h"
#include "esp_hosted.h"

extern void (*init_callback)(void);
size_t api_event_offset(void);
static int posted;
static uint8_t tx_ready;

uint8_t is_transport_tx_ready(void) {
    return tx_ready;
}

static int event_post(esp_event_base_t base, int32_t id, void *data, size_t size, uint32_t wait) {
    assert(strcmp(base, ESP_HOSTED_EVENT) == 0 && id == ESP_HOSTED_EVENT_TRANSPORT_UP);
    assert(data == NULL && size == 0 && wait == UINT32_MAX);
    assert(esp_hosted_is_transport_up() && !esp_hosted_is_transport_ready());
    posted++;
    return 0;
}
hosted_osi_funcs_t g_hosted_osi_funcs = { ._h_event_post = event_post };
struct hosted_config_t g_h = HOSTED_CONFIG_INIT_DEFAULT();

int main(void) {
    assert(api_event_offset() == offsetof(hosted_osi_funcs_t, _h_event_post));
    init_callback();
    assert(posted == 1);
    tx_ready = 1;
    assert(esp_hosted_is_transport_ready());
}
''')
        command = [cc, "-Wall", "-Wextra", "-Werror", "api.c", "driver.c", "-o", "handshake"]
        build = subprocess.run(command, cwd=harness, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        result = subprocess.run(["./handshake"], cwd=harness, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class RuntimeSDCardConfigTests(unittest.TestCase):
    def test_stored_power_pin_cannot_drive_a_pin_used_by_the_slot(self):
        patch = next((REPO / "patches/micropython").glob("0134-*.patch")).read_text()
        added = "\n".join(line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++"))
        loader = re.search(r"^static int sdcard_default_drive.*?^}", added, re.M | re.S)
        validate = re.search(r"^static gpio_num_t sdcard_checked_power_pin.*?^}", added, re.M | re.S)
        self.assertIsNotNone(loader)
        self.assertIsNotNone(validate, "The stored SDMMC power pin bypasses the slot's conflict check")
        self.assertIn("power_pin = sdcard_checked_power_pin(self->host.slot, &slot_config, power_pin, "
                      "power_arg != mp_const_none);", added)

        cc = os.environ.get("CC", "gcc")
        if shutil.which(cc) is None:
            if os.environ.get("CI") == "true":
                self.fail(f"C compiler {cc!r} not found")
            self.skipTest(f"C compiler {cc!r} not found")

        stubs = r"""
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define GPIO_NUM_NC (-1)
#define GPIO_DRIVE_CAP_MAX 4
#define SOC_GPIO_PIN_COUNT 55
#define GPIO_IS_VALID_OUTPUT_GPIO(pin) ((UINT64_C(1) << (pin)) & UINT64_C(0x007FFFFFFFFFFFFF))
#define MICROPY_HW_SDMMC_DRIVE_STRENGTH (-1)
#define MICROPY_HW_SDMMC_POWER_PIN GPIO_NUM_NC
#define ESP_OK 0
#define MP_ERROR_TEXT(s) (s)
#define ESP_LOGW(...) (++warnings)

typedef int gpio_num_t;
typedef int nvs_handle_t;
typedef struct {
    gpio_num_t clk, gpio_cd, gpio_wp;
} sdmmc_slot_config_t;

static int32_t stored_power = 43, stored_drive = 1;
static int warnings;
static jmp_buf raised;
static const char *error;

static int nvs_get_i32(nvs_handle_t nvs, const char *key, int32_t *value) {
    assert(nvs == 1);
    if (strcmp(key, "sdmmc_power_pin") == 0) {
        *value = stored_power;
    } else {
        assert(strcmp(key, "sdmmc_drive") == 0);
        *value = stored_drive;
    }
    return ESP_OK;
}

static size_t sdcard_slot_pins(int slot, const sdmmc_slot_config_t *config, gpio_num_t *pins) {
    assert(slot == 0);
    pins[0] = config->clk == GPIO_NUM_NC ? 43 : config->clk;
    return 1;
}

static _Noreturn void mp_raise_ValueError(const char *message) {
    error = message;
    longjmp(raised, 1);
}
"""
        probe = r"""
int main(void) {
    sdmmc_slot_config_t config = {GPIO_NUM_NC, 12, 13};
    sdcard_load_settings(1);
    assert(sdcard_default_power_pin == 43 && sdcard_default_drive == 1);
    assert(sdcard_checked_power_pin(0, &config, sdcard_default_power_pin, false) == GPIO_NUM_NC);
    assert(sdcard_checked_power_pin(0, &config, 12, false) == GPIO_NUM_NC);
    assert(sdcard_checked_power_pin(0, &config, 13, false) == GPIO_NUM_NC);
    assert(warnings == 1);

    if (setjmp(raised) == 0) {
        sdcard_checked_power_pin(0, &config, 43, true);
        assert(false);
    }
    assert(strcmp(error, "SDMMC power pin is a bus pin") == 0);
    if (setjmp(raised) == 0) {
        sdcard_checked_power_pin(0, &config, 12, true);
        assert(false);
    }
    assert(strcmp(error, "SDMMC power pin is a slot control pin") == 0);

    config.clk = 38;
    assert(sdcard_checked_power_pin(0, &config, 43, false) == 43);
    assert(sdcard_checked_power_pin(0, &config, 38, false) == GPIO_NUM_NC);
    assert(sdcard_checked_power_pin(0, &config, 45, false) == 45);

    sdcard_default_power_pin = GPIO_NUM_NC;
    sdcard_default_drive = -1;
    stored_power = SOC_GPIO_PIN_COUNT;
    stored_drive = GPIO_DRIVE_CAP_MAX;
    sdcard_load_settings(1);
    assert(sdcard_default_power_pin == GPIO_NUM_NC && sdcard_default_drive == -1);
    stored_power = -2;
    sdcard_load_settings(1);
    assert(sdcard_default_power_pin == GPIO_NUM_NC);
    stored_power = INT32_MAX;
    sdcard_load_settings(1);
    assert(sdcard_default_power_pin == GPIO_NUM_NC);
    assert(warnings == 1);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "sdmmc.c"
            exe = Path(tmp) / "sdmmc"
            source.write_text("\n".join((stubs, loader[0], validate[0], probe)))
            subprocess.run([cc, "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", str(source), "-o", str(exe)], check=True, timeout=15)
            subprocess.run([str(exe)], check=True, timeout=10)


class RuntimeHostedConfigPatchTests(unittest.TestCase):
    def test_the_p4_eye_is_served_by_the_generic_c6_selector(self):
        board = "ESP32_GENERIC_P4"
        self.assertNotIn("P4X_EYE", build_mp.variants("esp32", board))
        self.assertIsNone(build_mp.esp32_product_board(board, "C6_WIFI"))
        self.assertIsNone(build_mp.esp32_product_board(board, "P4X_EYE"))
        self.assertFalse((REPO / "boards" / "micropython" / "esp32" / "ESPRESSIF_ESP32_P4X_EYE").exists())

        c6_cell = release_firmware.cell("mp-p4-c6")
        self.assertEqual((c6_cell["board"], c6_cell["variant"]), (board, "C6_WIFI"))
        self.assertIn("espressif_esp32_p4x_eye", c6_cell["asset_aliases"])

        c6_fragment, _ = build_mp.esp32_fragment("esp32p4", [], board, "C6_WIFI", "16MB", None)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=y", c6_fragment)
        self.assertNotIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=n", c6_fragment)
        self.assertNotIn("CONFIG_ESP_HOSTED_ENABLED=n", c6_fragment)
        self.assertNotIn("CONFIG_ESP_WIFI_REMOTE_ENABLED=n", c6_fragment)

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
        wlan_diff = self._extract_patch_file_diff(PATCH_0129, "ports/esp32/network_wlan.c")
        self.assertIn(
            " void esp_initialise_wifi(void) {\n"
            "     static int wifi_initialized = 0;\n"
            "     if (!wifi_initialized) {\n"
            "+        #if defined(CONFIG_ESP_HOSTED_ENABLED) && CONFIG_ESP_HOSTED_ENABLED\n"
            "+        esp_err_t hosted_err = esp_hosted_ensure_init();\n",
            wlan_diff,
        )
        self.assertEqual(wlan_diff.count("esp_hosted_ensure_init"), 1)
        nimble_diff = self._extract_patch_file_diff(PATCH_0129, "ports/esp32/mpnimbleport.c")
        self.assertIn("esp_err_t hosted_err = esp_hosted_ensure_init();", nimble_diff)
        self.assertIn(
            "mp_bluetooth_deinit();\n"
            "+            mp_raise_msg(&mp_type_OSError, ESP_HOSTED_SDIO_RESET_MESSAGE);",
            nimble_diff,
        )
        self.assertIn("return hosted_err == ESP_ERR_NO_MEM ? MP_ENOMEM : MP_EIO;", text)

    def _extract_patch_file_diff(self, patch_path, rel_path):
        """Return the unified diff section for a single file inside a patch."""
        text = patch_path.read_text()
        header = f"diff --git a/{rel_path} b/{rel_path}\n"
        self.assertIn(header, text, f"{rel_path} not found in {patch_path.name}")
        start = text.index(header)
        nxt = text.find("\ndiff --git ", start + len(header))
        return text[start:] if nxt == -1 else text[start:nxt + 1]

    def _upstream_network_wlan_c(self):
        """Load pinned upstream ports/esp32/network_wlan.c, or a minimal verbatim excerpt.

        CI's unit job only sparse-checks-out MicroPython's manifest tools and board
        dirs, so when ports/esp32/network_wlan.c is absent we construct a minimal
        file containing the verbatim upstream include block and esp_initialise_wifi()
        at their original line numbers so 0075 and 0129 apply cleanly via git apply.
        """
        override = os.environ.get("MICROPYTHON")
        mp = Path(override) if override else REPO / "micropython"
        if (mp / ".git").exists():
            commit = read_pins(REPO)["micropython"].ref
            res = subprocess.run(
                ["git", "-C", str(mp), "show", f"{commit}:ports/esp32/network_wlan.c"],
                capture_output=True, text=True,
            )
            if res.returncode == 0:
                return res.stdout

        # Verbatim excerpt from MicroPython v1.30.0 ports/esp32/network_wlan.c
        # (lines 51-59 and lines 223-266), padded to original line numbers.
        includes = (
            '#include "esp_log.h"\n'
            '#include "esp_psram.h"\n'
            '#if !CONFIG_ESP_HOSTED_ENABLED\n'
            '#include "esp_wifi_ap_get_sta_list.h"\n'
            '#endif\n'
            '\n'
            '#ifndef NO_QSTR\n'
            '#include "mdns.h"\n'
            '#endif\n'
        )
        init_wifi = (
            '}\n'
            '\n'
            'void esp_initialise_wifi(void) {\n'
            '    static int wifi_initialized = 0;\n'
            '    if (!wifi_initialized) {\n'
            '        esp_exceptions(esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, network_wlan_wifi_event_handler, NULL, NULL));\n'
            '        esp_exceptions(esp_event_handler_instance_register(IP_EVENT, ESP_EVENT_ANY_ID, network_wlan_ip_event_handler, NULL, NULL));\n'
            '\n'
            '        wlan_sta_obj.base.type = &esp_network_wlan_type;\n'
            '        wlan_sta_obj.if_id = ESP_IF_WIFI_STA;\n'
            '        wlan_sta_obj.netif = esp_netif_create_default_wifi_sta();\n'
            '        wlan_sta_obj.active = false;\n'
            '\n'
            '        wlan_ap_obj.base.type = &esp_network_wlan_type;\n'
            '        wlan_ap_obj.if_id = ESP_IF_WIFI_AP;\n'
            '        wlan_ap_obj.netif = esp_netif_create_default_wifi_ap();\n'
            '        wlan_ap_obj.active = false;\n'
            '\n'
            '        wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();\n'
            '        #if CONFIG_SPIRAM_IGNORE_NOTFOUND\n'
            '        if (!esp_psram_is_initialized()) {\n'
            '            // If PSRAM failed to initialize, disable "Wi-Fi Cache TX Buffers"\n'
            '            // (default SPIRAM config ESP32_WIFI_CACHE_TX_BUFFER_NUM==32, this is 54,400 bytes of heap)\n'
            '            cfg.cache_tx_buf_num = 0;\n'
            '            cfg.feature_caps &= ~CONFIG_FEATURE_CACHE_TX_BUF_BIT;\n'
            '\n'
            '            // Set some other options back to the non-SPIRAM default values\n'
            '            // to save more RAM.\n'
            '            //\n'
            '            // These can be determined from ESP-IDF components/esp_wifi/Kconfig and the\n'
            '            // WIFI_INIT_CONFIG_DEFAULT macro\n'
            '            cfg.tx_buf_type = 1; // Dynamic, this "magic number" is defined in IDF KConfig\n'
            '            cfg.static_tx_buf_num = 0; // Probably don\'t need, due to tx_buf_type\n'
            '            cfg.dynamic_tx_buf_num = 32; // ESP-IDF default value (maximum)\n'
            '        }\n'
            '        #endif\n'
            '        ESP_LOGD("modnetwork", "Initializing WiFi");\n'
            '        esp_exceptions(esp_wifi_init(&cfg));\n'
            '        esp_exceptions(esp_wifi_set_storage(WIFI_STORAGE_RAM));\n'
            '\n'
            '        ESP_LOGD("modnetwork", "Initialized");\n'
            '        wifi_initialized = 1;\n'
            '    }\n'
            '}\n'
        )
        return ("\n" * 50) + includes + ("\n" * 163) + init_wifi

    def _patched_esp_initialise_wifi(self):
        """Apply 0075 and 0129 to ports/esp32/network_wlan.c and extract esp_initialise_wifi()."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            target = work / "ports" / "esp32" / "network_wlan.c"
            target.parent.mkdir(parents=True)
            target.write_text(self._upstream_network_wlan_c())
            subprocess.run(["git", "-C", str(work), "init", "-q"], check=True)
            for patch in (PATCH_0075, PATCH_0129):
                diff_text = self._extract_patch_file_diff(patch, "ports/esp32/network_wlan.c")
                res = subprocess.run(
                    ["git", "-C", str(work), "apply"],
                    input=diff_text, capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 0, f"{patch.name} failed to apply:\n{res.stderr}")
            patched = target.read_text()

        m = re.search(r"void esp_initialise_wifi\(void\) \{.*?\n\}\n", patched, re.S)
        self.assertIsNotNone(m, "failed to extract patched esp_initialise_wifi()")
        return m.group(0)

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

    def _hosted_c_harness_prefix(self, hosted_block):
        return r'''
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL (-1)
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
#define ESP_LOGD(tag, fmt, ...) do { (void)(tag); (void)(fmt); } while (0)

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

#if defined(CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE) && CONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE
static int stub_hosted_connect_calls;
static esp_err_t stub_hosted_connect_err;
static bool stub_hosted_transport_up;
static bool stub_hosted_transport_tx_ready;

static inline uint8_t esp_hosted_is_transport_up(void) {
    return stub_hosted_transport_up;
}

static inline uint8_t esp_hosted_is_transport_ready(void) {
    return esp_hosted_is_transport_up() && stub_hosted_transport_tx_ready;
}

static esp_err_t esp_hosted_connect_to_slave(void) {
    stub_hosted_connect_calls++;
    return stub_hosted_connect_err;
}
#endif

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
    hosted_sdio_init_failed = false;
    stub_hosted_connect_calls = 0;
    stub_hosted_connect_err = ESP_OK;
    stub_hosted_transport_up = false;
    stub_hosted_transport_tx_ready = false;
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
'''

    def test_0129_c_unit_harness_pre_rev3_and_rev3_plus(self):
        cc = os.environ.get("CC", "gcc")
        if shutil.which(cc) is None:
            if os.environ.get("CI") == "true":
                self.fail(f"C compiler {cc!r} not found")
            self.skipTest(f"C compiler {cc!r} not found")

        hosted_block = self._extract_0129_hosted_c_block()
        harness = self._hosted_c_harness_prefix(hosted_block) + r'''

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
    assert(esp_hosted_sdio_init_needs_reset());
    assert(esp_hosted_ensure_init() == ESP_ERR_INVALID_STATE);
    assert(stub_hosted_init_calls == 1 && stub_hosted_connect_calls == 0);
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

    def test_0129_wlan_initialise_wifi_retries_cleanly_after_hosted_failure(self):
        cc = os.environ.get("CC", "gcc")
        if shutil.which(cc) is None:
            if os.environ.get("CI") == "true":
                self.fail(f"C compiler {cc!r} not found")
            self.skipTest(f"C compiler {cc!r} not found")

        init_fn = self._patched_esp_initialise_wifi()
        # Static ordering check on the patched esp_initialise_wifi() body.
        self.assertLess(init_fn.index("if (!wifi_initialized)"), init_fn.index("esp_hosted_ensure_init()"))
        self.assertLess(init_fn.index("esp_hosted_ensure_init()"), init_fn.index("esp_event_handler_instance_register"))
        self.assertLess(init_fn.index("esp_event_handler_instance_register"), init_fn.index("esp_netif_create_default_wifi_sta"))
        self.assertLess(init_fn.index("esp_netif_create_default_wifi_sta"), init_fn.index("esp_wifi_init(&cfg)"))

        # Lift the function-local `static int wifi_initialized = 0;` to file scope
        # so the harness can assert its value directly while keeping every statement verbatim.
        decl = "    static int wifi_initialized = 0;\n"
        self.assertEqual(init_fn.count(decl), 1)
        init_fn_exposed = "static int wifi_initialized = 0;\n" + init_fn.replace(decl, "", 1)

        hosted_block = self._extract_0129_hosted_c_block()
        reset_message = next(
            line[1:] for line in PATCH_0129.read_text().splitlines()
            if line.startswith("+#define ESP_HOSTED_SDIO_RESET_MESSAGE ")
        )
        harness = self._hosted_c_harness_prefix(hosted_block) + reset_message + r'''

#define MP_ERROR_TEXT(msg) msg
#define CONFIG_SPIRAM_IGNORE_NOTFOUND 0
#define ESP_EVENT_ANY_ID (-1)
#define ESP_IF_WIFI_STA 0
#define ESP_IF_WIFI_AP 1
#define WIFI_STORAGE_RAM 1

typedef const char *esp_event_base_t;
typedef void (*esp_event_handler_t)(void *, esp_event_base_t, int32_t, void *);
typedef struct { int dummy; } mp_obj_type_t;
typedef struct { const mp_obj_type_t *type; } mp_obj_base_t;
typedef struct { int dummy; } esp_netif_t;
typedef struct {
    mp_obj_base_t base;
    int if_id;
    esp_netif_t *netif;
    bool active;
} wlan_if_obj_t;
typedef struct { int dummy; } wifi_init_config_t;
#define WIFI_INIT_CONFIG_DEFAULT() { 0 }

static const char *const WIFI_EVENT = "WIFI_EVENT";
static const char *const IP_EVENT = "IP_EVENT";
static const mp_obj_type_t esp_network_wlan_type = { 0 };
static wlan_if_obj_t wlan_sta_obj;
static wlan_if_obj_t wlan_ap_obj;
static esp_netif_t stub_sta_netif_storage;
static esp_netif_t stub_ap_netif_storage;

static jmp_buf stub_exc_jmp;
static bool stub_exc_armed = false;
static esp_err_t stub_last_exc_err = ESP_OK;
static const char *stub_runtime_error;
static const mp_obj_type_t mp_type_RuntimeError = { 0 };

static int events = 0;
static int sta_creates = 0;
static int ap_creates = 0;
static int ap_dns_calls = 0;
static int wifi_init = 0;
static int wifi_storage_calls = 0;
static bool wifi_sta_def_registered = false;
static bool wifi_ap_def_registered = false;

static void esp_exceptions(esp_err_t err) {
    if (err != ESP_OK) {
        stub_last_exc_err = err;
        assert(stub_exc_armed);
        longjmp(stub_exc_jmp, 1);
    }
}

static void mp_raise_msg(const mp_obj_type_t *type, const char *message) {
    assert(type == &mp_type_RuntimeError);
    assert(stub_exc_armed);
    stub_runtime_error = message;
    longjmp(stub_exc_jmp, 1);
}

static void network_wlan_wifi_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg; (void)base; (void)id; (void)data;
}

static void network_wlan_ip_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data) {
    (void)arg; (void)base; (void)id; (void)data;
}

static esp_err_t esp_event_handler_instance_register(
    esp_event_base_t base, int32_t id, esp_event_handler_t handler, void *arg, void *inst) {
    (void)base; (void)id; (void)handler; (void)arg; (void)inst;
    events++;
    return ESP_OK;
}

static esp_netif_t *esp_netif_create_default_wifi_sta(void) {
    /* Duplicate WIFI_STA_DEF registration fails in ESP-IDF with assert(netif). */
    assert(!wifi_sta_def_registered);
    wifi_sta_def_registered = true;
    sta_creates++;
    return &stub_sta_netif_storage;
}

static esp_netif_t *esp_netif_create_default_wifi_ap(void) {
    /* Duplicate WIFI_AP_DEF registration fails in ESP-IDF with assert(netif). */
    assert(!wifi_ap_def_registered);
    wifi_ap_def_registered = true;
    ap_creates++;
    return &stub_ap_netif_storage;
}

static void esp_ap_offer_own_dns(esp_netif_t *netif) {
    assert(netif == &stub_ap_netif_storage);
    ap_dns_calls++;
}

static esp_err_t esp_wifi_init(const wifi_init_config_t *cfg) {
    (void)cfg;
    wifi_init++;
    return ESP_OK;
}

static esp_err_t esp_wifi_set_storage(int storage) {
    assert(storage == WIFI_STORAGE_RAM);
    wifi_storage_calls++;
    return ESP_OK;
}

/* --- Patched esp_initialise_wifi() from ports/esp32/network_wlan.c --- */
''' + init_fn_exposed + r'''
/* --- End patched esp_initialise_wifi() --- */

static void reset_wlan_test(void) {
    reset_state();
    wifi_initialized = 0;
    events = 0;
    sta_creates = 0;
    ap_creates = 0;
    ap_dns_calls = 0;
    wifi_init = 0;
    wifi_storage_calls = 0;
    wifi_sta_def_registered = false;
    wifi_ap_def_registered = false;
    stub_exc_armed = false;
    stub_last_exc_err = ESP_OK;
    memset(&wlan_sta_obj, 0, sizeof(wlan_sta_obj));
    memset(&wlan_ap_obj, 0, sizeof(wlan_ap_obj));
}

static bool call_esp_initialise_wifi_catching(void) {
    stub_runtime_error = NULL;
    stub_last_exc_err = ESP_OK;
    stub_exc_armed = true;
    if (setjmp(stub_exc_jmp) != 0) {
        stub_exc_armed = false;
        return true;
    }
    esp_initialise_wifi();
    stub_exc_armed = false;
    return false;
}

int main(void) {
    (void)esp_err_to_name;
    (void)gpio_ll_is_digital_io_hold;
    (void)GPIO;
    (void)set_pin_held;
    (void)esp_hosted_release_reset_hold;

    /* 1. NVS error (ESP_ERR_NVS_INVALID_HANDLE = 0x1107) on attempt 1 raises out
          before any event registration or netif creation; attempt 2 after clearing
          NVS succeeds cleanly without hitting the duplicate WIFI_STA_DEF guard. */
    reset_wlan_test();
    stub_nvs_open_err = ESP_ERR_NVS_INVALID_HANDLE;
    assert(call_esp_initialise_wifi_catching() == true);
    assert(stub_last_exc_err == ESP_ERR_NVS_INVALID_HANDLE);
    assert(events == 0);
    assert(sta_creates == 0);
    assert(ap_creates == 0);
    assert(ap_dns_calls == 0);
    assert(stub_hosted_init_calls == 0);
    assert(wifi_init == 0);
    assert(wifi_storage_calls == 0);
    assert(wifi_initialized == 0);
    assert(hosted_init_done == false);

    stub_nvs_open_err = ESP_ERR_NVS_NOT_FOUND;
    assert(call_esp_initialise_wifi_catching() == false);
    assert(stub_last_exc_err == ESP_OK);
    assert(events == 2);
    assert(sta_creates == 1);
    assert(ap_creates == 1);
    assert(ap_dns_calls == 1);
    assert(stub_set_config_calls == 0);
    assert(stub_hosted_init_calls == 1);
    assert(wifi_init == 1);
    assert(wifi_storage_calls == 1);
    assert(wifi_initialized == 1);
    assert(hosted_init_done == true);

    /* Subsequent WLAN() call in same boot reuses the working link. */
    assert(call_esp_initialise_wifi_catching() == false);
    assert(events == 2);
    assert(sta_creates == 1);
    assert(ap_creates == 1);
    assert(stub_hosted_init_calls == 1);
    assert(stub_hosted_connect_calls == 1);
    assert(wifi_init == 1);
    assert(wifi_initialized == 1);

    /* 2. Corrupt NVS blob validation failure on attempt 1, then valid NVS override on attempt 2. */
    reset_wlan_test();
    {
        const uint8_t bad_len[7] = {1, 18, 19, 14, 15, 16, 17};
        set_nvs_blob(bad_len, sizeof(bad_len));
    }
    assert(call_esp_initialise_wifi_catching() == true);
    assert(stub_last_exc_err == ESP_ERR_INVALID_ARG);
    assert(events == 0 && sta_creates == 0 && ap_creates == 0);
    assert(stub_hosted_init_calls == 0 && wifi_init == 0 && wifi_initialized == 0);
    {
        const uint8_t good_map[8] = {1, 18, 19, 14, 15, 16, 17, 9};
        set_nvs_blob(good_map, sizeof(good_map));
    }
    assert(call_esp_initialise_wifi_catching() == false);
    assert(events == 2 && sta_creates == 1 && ap_creates == 1);
    assert(stub_set_config_calls == 1 && stub_last_cfg.pin_reset.pin == 9);
    assert(stub_hosted_init_calls == 1 && wifi_init == 1 && wifi_initialized == 1);

    /* Wrong default pins fail during link setup, after esp_hosted_init succeeds. */
    reset_wlan_test();
    stub_hosted_connect_err = ESP_FAIL;
    assert(call_esp_initialise_wifi_catching());
    assert(stub_runtime_error != NULL);
    assert(strcmp(stub_runtime_error, "ESP-Hosted SDIO startup failed. Reset the board to retry.") == 0);
    assert(stub_hosted_connect_calls == 1 && stub_hosted_init_calls == 1);
    assert(events == 0 && sta_creates == 0 && ap_creates == 0 && wifi_init == 0);
    {
        const uint8_t eye_map[8] = {1, 28, 27, 29, 30, 31, 32, 9};
        set_nvs_blob(eye_map, sizeof(eye_map));
    }
    stub_hosted_connect_err = ESP_OK;
    assert(call_esp_initialise_wifi_catching());
    assert(stub_runtime_error != NULL);
    assert(strcmp(stub_runtime_error, "ESP-Hosted SDIO startup failed. Reset the board to retry.") == 0);
    assert(stub_hosted_connect_calls == 1 && stub_hosted_init_calls == 1);
    assert(stub_set_config_calls == 0);
    assert(events == 0 && sta_creates == 0 && ap_creates == 0 && wifi_init == 0);

    /* INIT arrives after the connect timeout, just before WLAN checks the link. */
    reset_wlan_test();
    const uint8_t eye_map[8] = {1, 28, 27, 29, 30, 31, 32, 9};
    set_nvs_blob(eye_map, sizeof(eye_map));
    stub_hosted_connect_err = ESP_FAIL;
    stub_hosted_transport_up = true;
    stub_hosted_transport_tx_ready = true;
    assert(!call_esp_initialise_wifi_catching());
    assert(hosted_init_done && !esp_hosted_sdio_init_needs_reset());
    assert(stub_hosted_connect_calls == 1 && stub_hosted_init_calls == 1);
    assert(stub_set_config_calls == 1 && wifi_init == 1);

    /* INIT raises link-up before the driver finishes its TX-ready transition. */
    reset_wlan_test();
    set_nvs_blob(eye_map, sizeof(eye_map));
    stub_hosted_connect_err = ESP_FAIL;
    stub_hosted_transport_up = true;
    assert(call_esp_initialise_wifi_catching());
    assert(!hosted_init_done && esp_hosted_sdio_init_needs_reset());
    assert(call_esp_initialise_wifi_catching());
    assert(!hosted_init_done && esp_hosted_sdio_init_needs_reset());
    assert(stub_hosted_connect_calls == 1 && stub_hosted_init_calls == 1);
    assert(events == 0 && sta_creates == 0 && ap_creates == 0 && wifi_init == 0);

    /* A later call can reuse the existing link once TX is ready. */
    stub_hosted_transport_tx_ready = true;
    assert(!call_esp_initialise_wifi_catching());
    assert(hosted_init_done && !esp_hosted_sdio_init_needs_reset());
    assert(stub_hosted_connect_calls == 1 && stub_hosted_init_calls == 1);
    assert(stub_set_config_calls == 1 && wifi_init == 1);

    /* 3. esp_hosted_sdio_set_config() failure on attempt 1, then recovery on attempt 2. */
    reset_wlan_test();
    {
        const uint8_t good_map[8] = {1, 18, 19, 14, 15, 16, 17, 10};
        set_nvs_blob(good_map, sizeof(good_map));
    }
    stub_set_config_err = ESP_ERR_INVALID_STATE;
    assert(call_esp_initialise_wifi_catching() == true);
    assert(stub_last_exc_err == ESP_ERR_INVALID_STATE);
    assert(events == 0 && sta_creates == 0 && ap_creates == 0);
    assert(stub_hosted_init_calls == 0 && wifi_init == 0 && wifi_initialized == 0);

    stub_set_config_err = ESP_OK;
    assert(call_esp_initialise_wifi_catching() == false);
    assert(events == 2 && sta_creates == 1 && ap_creates == 1);
    assert(stub_set_config_calls == 2 && stub_last_cfg.pin_reset.pin == 10);
    assert(stub_hosted_init_calls == 1 && wifi_init == 1 && wifi_initialized == 1);

    return 0;
}
'''

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "test_0129_wlan_caller.c"
            exe = Path(tmp) / "test_0129_wlan_caller"
            src.write_text(harness)
            cmd = [
                cc, "-Wall", "-Wextra", "-Werror", "-Wundef",
                "-DCONFIG_ESP_HOSTED_ENABLED=1",
                "-DCONFIG_ESP_HOSTED_SDIO_HOST_INTERFACE=1",
                "-DCONFIG_ESP_HOSTED_GPIO_SLAVE_RESET_SLAVE=54",
                "-DCONFIG_IDF_TARGET_ESP32P4=1",
                "-DCHIP_REV_VAL=100",
                str(src), "-o", str(exe),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"compile failed:\n{res.stderr}")
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, f"run failed:\n{run.stderr}")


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
