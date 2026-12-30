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
            subprocess.run(
                [
                    os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra",
                    "-Werror", "-Wno-unused-function", "-Wno-unused-const-variable",
                    "-Wno-unused-parameter", "-I", str(build),
                    f'-DSPIBUS_SOURCE="{native}"', str(TESTS / "test_esp32_spibus.c"),
                    "-o", str(binary),
                ],
                check=True, timeout=15,
            )
            subprocess.run([str(binary)], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
