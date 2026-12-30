# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise the pinned ESP-IDF SPI attachment rollback on the host."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parents[2]
sys.path.insert(0, str(REPO))
import build_mp as build  # noqa: E402

FUNCTIONS = {
    "esp_hw_support/spi_bus_lock.c": (
        "spi_bus_init_lock", "spi_bus_deinit_lock", "try_acquire_free_dev",
        "spi_bus_lock_register_dev", "spi_bus_lock_unregister_dev", "mask_get_id",
        "dev_lock_get_id", "spi_bus_lock_get_dev_id",
    ),
    "esp_driver_spi/src/gpspi/spi_master.c": ("spi_bus_add_device", "spi_bus_remove_device"),
}
FAULTS = ("lock allocation", "lock semaphore", "driver allocation", "TX queue", "RX queue", "timing")
RAW_LEAKS = {"lock allocation", "driver allocation", "timing"}


def extract(path, names):
    """Use whole vendor functions, delimited by their column-zero braces."""
    source = path.read_text(encoding="utf-8")
    functions = []
    for name in names:
        matches = re.findall(rf"^[\w *]+\b{name}\([^;]*?\n\{{.*?^\}}", source, re.M | re.S)
        if len(matches) != 1:
            raise AssertionError(f"expected one definition of {name} in {path}, got {len(matches)}")
        functions.append(matches[0])
    return "\n\n".join(functions)


class IdfSPIAttachTest(unittest.TestCase):
    def _compile(self, root, components, name):
        header = root / "idf_spi_functions.h"
        header.write_text(
            "static inline int dev_lock_get_id(spi_bus_lock_dev_t *dev_lock);\n\n"
            + "\n\n".join(
                extract(components / path, names) for path, names in FUNCTIONS.items()
            ) + "\n",
            encoding="utf-8",
        )
        binary = root / name
        subprocess.run(
            [
                os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                "-Wno-unused-function", "-Wno-unused-parameter", "-Wno-sign-compare", "-I", str(root),
                str(TESTS / "test_idf_spi_attach.c"), "-o", str(binary),
            ],
            check=True, timeout=15,
        )
        return binary

    def _check(self, idf_name, env):
        idf = Path(os.environ.get(env, REPO / "deps" / idf_name)).resolve()
        if env not in os.environ and not idf.exists():
            self.skipTest(f"{idf} is missing. Set {env} to the pinned checkout.")
        pin = build.pin(idf_name).ref
        head = subprocess.check_output(["git", "-C", str(idf), "rev-parse", "HEAD"],
                                       text=True, timeout=5).strip()
        self.assertEqual(head, pin, idf)
        components = sorted({path.split("/", 1)[0] for path in FUNCTIONS})
        subprocess.run(
            ["git", "-C", str(idf), "diff", "--quiet", "HEAD", "--",
             *(f"components/{name}" for name in components)],
            check=True, timeout=5,
        )
        print(f"Testing {idf_name} {head} from {idf}", flush=True)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "DEPENDENCIES.lock").symlink_to(REPO / "DEPENDENCIES.lock")
            patch_root = root / "patches" / idf_name
            patch_root.mkdir(parents=True)
            for name in components:
                (patch_root / name).symlink_to(REPO / "patches" / idf_name / name, target_is_directory=True)
            with mock.patch.object(build, "DEPS", root), mock.patch.object(build, "REPO", root):
                copies = build.idf_component_copies(idf_name, idf)
            self.assertEqual(sorted(copy.name for copy in copies), components)
            patched = self._compile(root, copies[0].parent, "patched")
            upstream = self._compile(root, idf / "components", "upstream")

            for stage, fault in enumerate(FAULTS, 1):
                for binary in (patched, upstream):
                    for action in ("retry", "teardown"):
                        with self.subTest(fault=fault, source=binary.name, action=action):
                            run = subprocess.run(
                                [str(binary), str(stage), action], timeout=5,
                                capture_output=True, text=True,
                            )
                            print(f"{binary.name}, {fault}: {run.stdout.strip()}", flush=True)
                            leaks = binary == upstream and fault in RAW_LEAKS
                            self.assertEqual(run.returncode, int(leaks), run.stderr)
                            expected = {
                                ("retry", False): "retry and teardown passed",
                                ("retry", True): "retry failed: chip-select slot 1 stayed reserved",
                                ("teardown", False): "teardown immediately after failure passed",
                                ("teardown", True): "ESP-IDF assertion: atomic_load(&lock->dev[i]) == (intptr_t)NULL",
                            }
                            self.assertEqual(run.stdout.strip(), expected[action, leaks])

    def test_idf_5(self):
        self._check("esp-idf", "DISPLAYIF_IDF5")

    def test_idf_6(self):
        self._check("esp-idf6", "DISPLAYIF_IDF6")


if __name__ == "__main__":
    unittest.main()
