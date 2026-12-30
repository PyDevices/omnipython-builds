# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check generic ESP32-P4 ESP-Hosted and PSRAM/XIP support.

    PYTHONPATH=tests python3 -m unittest test_p4_generic_hosted_and_xip -v
"""

import json
import os
import re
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
        # S31 has no ESP-Hosted and skips 0127 (whose main.c hook sits beside 0129).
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
    def test_eye_uses_the_generic_c6_image_with_hosted_and_xip(self):
        board, variant = "ESP32_GENERIC_P4", "C6_WIFI"
        self.assertIsNone(build_mp.esp32_product_board(board, variant))
        self.assertNotIn("P4X_EYE", build_mp.variants("esp32", board))
        cell = release_firmware.cell("mp-p4-c6")
        self.assertEqual((cell["board"], cell["variant"]), (board, variant))
        fragment, _ = build_mp.esp32_fragment("esp32p4", [], board, variant, "16MB", None)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=y", fragment)
        self.assertNotIn("CONFIG_SPIRAM_XIP_FROM_PSRAM=n", fragment)
        self.assertNotIn("CONFIG_ESP_HOSTED_ENABLED=n", fragment)
        self.assertNotIn("CONFIG_ESP_WIFI_REMOTE_ENABLED=n", fragment)

    def test_0129_guards_nvs_validation_and_call_sites(self):
        text = PATCH_0129.read_text()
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

    def test_0130_caps_split_heap_growth_and_raises_p4_task_stack(self):
        text = PATCH_0130.read_text()
        self.assertIn("#if defined(MICROPY_GC_SPLIT_HEAP_MAX_GROWTH) && MICROPY_GC_SPLIT_HEAP_MAX_GROWTH > 0", text)
        self.assertIn("size_t to_alloc = MIN(avail, MAX(grow, needed));", text)
        self.assertIn("CONFIG_SPIRAM_XIP_FROM_PSRAM", text)
        self.assertIn("#define MICROPY_GC_SPLIT_HEAP_MAX_GROWTH (512 * 1024)", text)
        self.assertIn("#define MICROPY_TASK_STACK_SIZE             (32 * 1024)", text)


if __name__ == "__main__":
    unittest.main()
