# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check native module evidence against the bytes being released."""

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("evidence", ROOT / "natmod/evidence.py")
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


class EvidenceTests(unittest.TestCase):
    def test_asset_name_hash_and_representation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "module.mpy"
            asset = Path(tmp) / "dist/module-x64.mpy"
            source.write_bytes(b"native module\x00")
            evidence.write_evidence(source, asset, "prefix\nenum { NATMOD_OBJECT_REPR_C };\nsuffix\n")
            self.assertEqual(asset.read_bytes(), source.read_bytes())
            self.assertEqual(json.loads(Path(str(asset) + ".json").read_text()), {
                "asset": "module-x64.mpy",
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "object_repr": "C",
            })

    def test_rejects_missing_or_multiple_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "module.mpy"
            source.write_bytes(b"module")
            for output in ("", "enum { NATMOD_OBJECT_REPR_A };\nenum { NATMOD_OBJECT_REPR_B };\n"):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    evidence.write_evidence(source, Path(tmp) / "release.mpy", output)
            with self.assertRaises(ValueError):
                evidence.write_evidence(source, source, "enum { NATMOD_OBJECT_REPR_A };\n")

    def test_changed_configuration_rebuilds_before_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kit = root / "kit"
            kit.mkdir()
            for name in ("natmod.mk", "object_repr.h", "evidence.py"):
                shutil.copy(ROOT / "natmod" / name, kit / name)
            for name in ("natmod_shims.h", "merge_link.py", "merge.ld"):
                (kit / name).touch()
            (kit / "natmod_prefix.h").write_text(
                "#define MICROPY_OBJ_REPR_A 0\n#define MICROPY_OBJ_REPR_B 1\n"
                "#define MICROPY_OBJ_REPR_C 2\n#define MICROPY_OBJ_REPR_D 3\n")
            (root / "binding.c").write_text("int value = MICROPY_OBJ_REPR;\n")
            (root / "Makefile").write_text(
                "MOD = module\nNATMOD_DIR = kit\nNATMOD_BINDING_OBJ = binding.o\n"
                "MPY_DIR = mpy\ninclude kit/natmod.mk\n")
            (root / "mpy/py").mkdir(parents=True)
            (root / "mpy/py/dynruntime.mk").write_text(
                "BUILD = build\nCC = cc\nPYTHON = python3\nQ = @\n"
                "CONFIG_H = build/config.h\nCFLAGS += $(CFLAGS_EXTRA)\n"
                "all: module.mpy\nclean:\n\trm -rf build module.mpy\n"
                "build/config.h:\n\tmkdir -p build\n\ttouch $@\n"
                "build/binding.o: binding.c build/config.h\n\t$(CC) $(CFLAGS) -c $< -o $@\n"
                "module.mpy: build/binding.o\n\tcp $< $@\n")
            asset = root / "dist/module-x64.mpy"
            records = []
            for value in (0, 1):
                result = subprocess.run(
                    ["make", "natmod-evidence", "NATMOD_ASSET=" + str(asset),
                     "CFLAGS_EXTRA=-DMICROPY_OBJ_REPR=" + str(value)],
                    cwd=root, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                record = json.loads(Path(str(asset) + ".json").read_text())
                self.assertEqual(record["sha256"], hashlib.sha256(asset.read_bytes()).hexdigest())
                records.append(record)
            self.assertEqual([record["object_repr"] for record in records], ["A", "B"])
            self.assertNotEqual(records[0]["sha256"], records[1]["sha256"])

    def test_compiler_rejects_invalid_and_ambiguous_values(self):
        header = ROOT / "natmod/object_repr.h"
        base = ["cc", "-x", "c", "-fsyntax-only", "-DMICROPY_OBJ_REPR_A=0", "-DMICROPY_OBJ_REPR_B=1", "-DMICROPY_OBJ_REPR_C=2", "-DMICROPY_OBJ_REPR_D=3"]
        for value in ("0", "1", "2", "3"):
            with self.subTest(value=value):
                result = subprocess.run(base + ["-DMICROPY_OBJ_REPR=" + value, str(header)], capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
        for flags in ([], ["-DMICROPY_OBJ_REPR=unknown"], ["-DMICROPY_OBJ_REPR=4"], ["-UMICROPY_OBJ_REPR_B", "-DMICROPY_OBJ_REPR_B=0", "-DMICROPY_OBJ_REPR=0"]):
            with self.subTest(flags=flags):
                result = subprocess.run(base + flags + [str(header)], capture_output=True)
                self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
