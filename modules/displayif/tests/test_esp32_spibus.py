# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Compile the ESP32 SPIBus implementation against a small host SPI model."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


TESTS = Path(__file__).resolve().parent
SOURCE = TESTS.parent / "src/ports/esp32/mod_spibus.c"


class ESP32SPIBusTest(unittest.TestCase):
    def test_shared_host(self):
        # An alternate source lets the same harness check the regression on
        # an earlier revision without switching the checkout.
        source = Path(os.environ.get("DISPLAYIF_SPIBUS_SOURCE", SOURCE)).resolve()
        code = source.read_text(encoding="utf-8")
        print(f"Testing ESP32 SPIBus source: {source}", flush=True)
        for name, implementation in (
            ("device", "spibus_device_obj"),
            ("write", "spibus_device_write_obj"),
            ("write_readinto", "spibus_device_write_readinto_obj"),
        ):
            binding = f"MP_ROM_QSTR(MP_QSTR_{name}), MP_ROM_PTR(&{implementation})"
            self.assertTrue(binding in code, f"missing public SPI binding for {name}")
        self.assertIsNone(
            re.search(r"_attach_stmpe610|_stmpe610_transfer", code),
            "the former private STMPE610 transport is still present",
        )
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            for header in re.findall(r'^#include "([^"]+)"', code, re.M):
                stub = build / header
                stub.parent.mkdir(exist_ok=True, parents=True)
                stub.touch()
            qstrs = sorted(set(re.findall(r"\bMP_QSTR_\w+", code)))
            (build / "qstrs.h").write_text(
                "".join(f"#define {name} {index}\n" for index, name in enumerate(qstrs, 100)),
                encoding="utf-8",
            )
            native = build / "mod_spibus.c"
            native.write_text(code, encoding="utf-8")
            binary = build / "spibus"
            # The earlier source can still run the contention regression.
            finaliser = ["-DSPIBUS_PRIVATE_FINALISER"] if "spibus_finaliser_type" in code else []
            subprocess.run(
                [
                    os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra",
                    "-Werror", "-Wno-unused-function", "-Wno-unused-const-variable",
                    "-Wno-unused-parameter", "-I", str(build),
                    *finaliser, f'-DSPIBUS_SOURCE="{native}"', str(TESTS / "test_esp32_spibus.c"),
                    "-o", str(binary),
                ],
                check=True, timeout=15,
            )
            subprocess.run([str(binary)], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
