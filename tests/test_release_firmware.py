# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for scripts/release_firmware.py: the cell table and the checks
`assemble` makes on what the builds hand over. Nothing is built.

    PYTHONPATH=tests python3 -m unittest test_release_firmware -v

Each check is shown to fail by planting its fault in a set that passes.
"""
import contextlib
import datetime
import hashlib
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import release_firmware as rf

COMMIT = "a" * 40


def put(d, name, data):
    (d / name).write_bytes(data)
    return {"file": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def table_bin(rows):
    """A binary ESP32 partition table: (name, type, subtype, offset, size) rows."""
    return b"".join(struct.pack("<2sBBII16sI", b"\xaa\x50", t, st, off, size, name.encode(), 0)
                    for name, t, st, off, size in rows) + b"\xff" * 64


def kept_table(c, rom_at=None):
    """A partition table with the last release's filesystem and room for the test app."""
    flash, fs = int(c["flash"][:-2]) * rf.MB, rf.size_bytes(c.get("fs")) or 4992 * 1024
    fs_at = flash - fs
    app_end = fs_at - (0x10000 if c["chip"] == "esp32s3" else 0)
    rows = [("nvs", 1, 2, 0x9000, 0x6000), ("phy_init", 1, 1, 0xF000, 0x1000),
            ("factory", 0, 0, 0x10000, (rom_at or app_end) - 0x10000)]
    if rom_at:
        rows.append(("romfs", 1, 0x8F, rom_at, app_end - rom_at))
    if c["chip"] == "esp32s3":
        rows.append(("coredump", 1, 3, app_end, 0x10000))
    if c["id"] == "mp-esp32-audiokit":
        rows.append(("vfs", 1, 0x81, fs_at, fs))
    return table_bin(rows)


# Python libraries that can be frozen or moved to ROMFS.
ROMFS_MODULES = ["asyncio/core.mpy", "webrepl.mpy"]


def modules_zip():
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        for name in ROMFS_MODULES:
            z.writestr(name, b"M")
    return zipped.getvalue()


def romfs_files(d):
    image = rf.ROMFS_HEADER + b"\x80\x01" + b"core.mpy webrepl.mpy" + b"r" * 30000
    return {"romfs": put(d, "romfs.img", image),
            "romfs-files": put(d, "romfs-files.zip", modules_zip())}


def fake_cell(root, c, version="v1.30.0-preview", cp_version="11.0.0-alpha.1-dirty"):
    """A cell directory as `build` leaves it, with files that pass every check."""
    d = Path(root) / c["id"]
    d.mkdir(parents=True)
    pad = b"\xff" * 4096
    app = b"\xe9" + bytes(range(256)) * 5000      # 1.28 MB
    files = {}
    if c["kind"] in ("esp32", "espressif"):
        boot = rf.BOOTLOADER[c["chip"]] - c["offset"]
        merged = b"\xff" * boot + b"\xe9" + b"\x00" * (0x10000 - boot - 1) + app + pad
        files["flash"] = put(d, "flash.bin", merged)
        files["app"] = put(d, "app.bin", app)
        if c.get("romfs"):
            rom_at = 0x300000 if c["id"] == "mp-esp32-audiokit" else 0x200000
            table = kept_table(c, rom_at)
            files.update(romfs_files(d))
            flash = bytearray(merged.ljust(rom_at - c["offset"], b"\xff"))
            table_at = 0x8000 - c["offset"]
            flash[table_at:table_at + len(table)] = table
            files["partitions"] = put(d, "partitions.bin", table)
            files["flash"] = put(d, "flash.bin", flash + (d / "romfs.img").read_bytes())
        elif c["kind"] == "esp32":
            files["partitions"] = put(d, "partitions.bin", kept_table(c))
        if c.get("frozen_files"):
            files["romfs-files"] = put(d, "romfs-files.zip", modules_zip())
    elif c["kind"] == "stm32":
        # A vector table at the image's start: a stack in RAM, then a Thumb reset address inside it.
        head = struct.pack("<II", 0x24080000, c["offset"] + 0x2001)
        files["flash"] = put(d, "firmware0.bin", head + b"\x00" * (1536 * 1024))
        files["wifi"] = put(d, "firmware1.bin", b"w" * 400000)
        files.update(romfs_files(d))
    else:
        block = b"UF2\n" + b"WQ]\x9e" + b"\x00" * 500 + b"\x30\x6f\xb1\x0a"
        files["uf2"] = put(d, "firmware.uf2", block * 2000)   # 1 MB
    if c["kind"] == "rp2" and c.get("romfs"):
        from rp2_uf2 import merge

        start, end = rf.XIP_BASE + 0x4D0000, rf.XIP_BASE + 0x4F0000
        files.update(romfs_files(d))
        blocks = []
        for i in range(1024):
            block = Assemble.uf2_block(rf.XIP_BASE + i * 256)
            blocks.append(block[:20] + struct.pack("<II", i, 1024) + block[28:])
        merged = merge(b"".join(blocks), (d / "romfs.img").read_bytes(), start, end)
        files["uf2"] = put(d, "firmware.uf2", merged)
    files["elf"] = put(d, "firmware.elf", b"\x7fELF" + b"\x00" * 4096)
    link_map = b"m" * 4096
    if c["kind"] == "rp2" and c.get("romfs"):
        link_map = (b"FLASH 0x10000000 0x4d0000 xr\n"
                    b"FLASH_ROMFS 0x104d0000 0x20000 xr\n"
                    b"FLASH_FS 0x104f0000 0xb10000 xr\n") + link_map
    files["map"] = put(d, "firmware.map", link_map)
    meta = {k: c[k] for k in ("id", "label", "interpreter", "port", "board", "variant", "chip", "flash", "modules")}
    if c.get("asset_aliases"):
        meta["asset_aliases"] = c["asset_aliases"]
    if c.get("id_aliases"):
        meta["id_aliases"] = c["id_aliases"]
    if c["kind"] == "stm32":
        meta["wifi_offset"] = rf.hex8(rf.WIFI_OFFSET)
        meta["romfs_offset"], meta["romfs_modules"] = rf.hex8(rf.ROMFS_OFFSET), ROMFS_MODULES
    if c.get("romfs"):
        meta["romfs_modules"] = ROMFS_MODULES
    meta.update(kind=c["kind"], flash_offset=None if c["offset"] is None else rf.hex8(c["offset"]) if c["kind"] == "stm32" else hex(c["offset"]),
                flash_bytes=int(c["flash"][:-2]) * rf.MB, files=files, build_seconds=61,
                interpreter_version=version if c["interpreter"] == "micropython" else cp_version,
                module_revisions={"omnipython": {"commit": COMMIT, "dirty": False}})
    if c["kind"] == "rp2" and (c.get("fs") or c.get("autosize")):
        # An autosize cell has no size to keep: what the build ended up with is recorded.
        meta["rp2_storage_bytes"] = rf.size_bytes(c["fs"]) if c.get("fs") else 704 * 1024
    (d / "cell.json").write_text(json.dumps(meta))
    return d


def fake_set(root, pico2=False, **versions):
    for c in rf.wanted(pico2):
        fake_cell(root, c, **versions)


class Rp2Romfs(unittest.TestCase):
    def test_merge_keeps_the_absolute_block_and_extends_the_flash_family(self):
        from rp2_uf2 import merge, check_romfs

        absolute = struct.pack("<8I", 0x0A324655, 0x9E5D5157, 0xA000, 0x10FFFF00, 256, 0, 2,
                               rf.UF2_FAMILY_ABSOLUTE)
        absolute += b"\xef" * 256 + struct.pack("<I", 0x9957E304) + bytes(216) + rf.UF2_MAGICS[2]
        app = Assemble.uf2_block(rf.XIP_BASE)
        image = b"ROMFS" * 100
        start, end = rf.XIP_BASE + 0x4D0000, rf.XIP_BASE + 0x4F0000
        merged = merge(absolute + app, image, start, end)
        self.assertEqual(merged[:512], absolute)
        self.assertEqual(len(merged), 4 * 512)
        for i in range(3):
            self.assertEqual(struct.unpack_from("<III", merged, (i + 1) * 512 + 20),
                             (i, 3, 0xE48BFF59))
        check_romfs(merged, image, start, end, "rp2350")
        with self.assertRaisesRegex(ValueError, "absolute UF2 block"):
            check_romfs(merged[:288] + bytes(4) + merged[292:], image, start, end, "rp2350")
        with self.assertRaisesRegex(ValueError, "ROMFS"):
            check_romfs(merged, image, start + 4096, end, "rp2350")
        with self.assertRaisesRegex(ValueError, "filesystem"):
            check_romfs(merged, image, start, start + 256, "rp2350")
        with self.assertRaisesRegex(ValueError, "block number"):
            check_romfs(merged[:532] + app[20:28] + merged[540:], image, start, end, "rp2350")

    def test_merge_supports_rp2040_without_an_absolute_block(self):
        from rp2_uf2 import merge, check_romfs

        app = Assemble.uf2_block(rf.XIP_BASE, 0xE48BFF56)
        start, end = rf.XIP_BASE + 0x100000, rf.XIP_BASE + 0x110000
        merged = merge(app, b"ROMFS", start, end)
        check_romfs(merged, b"ROMFS", start, end, "rp2040")
        with self.assertRaisesRegex(ValueError, "family"):
            check_romfs(merged, b"ROMFS", start, end, "rp2350")


class Esp32Romfs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cell = rf.cell("mp-esp32-audiokit")
        self.dir = fake_cell(tmp.name, self.cell)
        self.meta = json.loads((self.dir / "cell.json").read_text())
        self.img = (self.dir / "romfs.img").read_bytes()
        self.table = (self.dir / "partitions.bin").read_bytes()

    def rewrite(self, role, name, data):
        self.meta["files"][role] = put(self.dir, name, data)

    def check(self):
        (self.dir / "cell.json").write_text(json.dumps(self.meta))
        return rf.check_cell(self.dir, self.cell)

    def test_the_released_image_records_the_partition(self):
        problems, meta = self.check()
        self.assertEqual(problems, [])
        self.assertEqual(meta["romfs_offset"], "0x300000")

    def test_romfs_is_required_as_a_release_artifact(self):
        del self.meta["files"]["romfs"]
        self.assertIn("no romfs file", "\n".join(self.check()[0]))

    def test_a_romfs_without_magic_is_refused(self):
        self.rewrite("romfs", "romfs.img", b"invalid")
        self.assertIn("does not start with a ROMFS header", "\n".join(self.check()[0]))

    def test_a_romfs_larger_than_its_partition_is_refused(self):
        self.rewrite("romfs", "romfs.img", self.img.ljust(0xDA001, b"x"))
        self.assertIn("more than the ROMFS partition holds", "\n".join(self.check()[0]))

    def test_a_merged_image_without_romfs_is_refused(self):
        self.rewrite("flash", "flash.bin", (self.dir / "flash.bin").read_bytes()[:-len(self.img)])
        self.assertIn("ROMFS image is not at", "\n".join(self.check()[0]))

    def test_each_esp32_romfs_cell_rejects_a_filesystem_moved_by_one_sector(self):
        for c in rf.CELLS:
            if c["kind"] != "esp32" or not c.get("romfs"):
                continue
            with self.subTest(cell=c["id"]):
                flash = int(c["flash"][:-2]) * rf.MB
                moved = dict(c, fs=str(rf.size_bytes(c["fs"]) - 4096))
                path = self.dir / "test-partitions.bin"
                path.write_bytes(kept_table(moved, 0x200000))
                self.assertIn("would come up with an empty one",
                              "\n".join(rf.check_fs(c, {}, {"partitions": path}, flash)))

    def test_a_merged_image_with_the_old_table_is_refused(self):
        flash = bytearray((self.dir / "flash.bin").read_bytes())
        flash[0x7000:0x7000 + len(self.table)] = b"\xff" * len(self.table)
        self.rewrite("flash", "flash.bin", flash)
        self.assertIn("partition table is not at", "\n".join(self.check()[0]))


class Table(unittest.TestCase):
    def test_thirty_two_cells_by_default_and_the_pico2_only_when_asked(self):
        self.assertEqual(len(rf.matrix(False)["include"]), 32)
        ids = [c["id"] for c in rf.matrix(True)["include"]]
        self.assertEqual(len(ids), 33)
        self.assertIn("mp-pico2", ids)
        self.assertNotIn("mp-s3-tembed", ids)
        self.assertNotIn("mp-s3-lcd43", ids)
        self.assertNotIn("mp-pico2", [c["id"] for c in rf.matrix(False)["include"]])
        self.assertIn("mp-pico-plus2-w", [c["id"] for c in rf.matrix(False)["include"]])
        self.assertEqual(len(set(ids)), len(ids))

    def test_twenty_three_micropython_and_nine_circuitpython(self):
        rows = rf.wanted(False)
        self.assertEqual(sum(c["interpreter"] == "micropython" for c in rows), 23)
        self.assertEqual(sum(c["interpreter"] == "circuitpython" for c in rows), 9)

    def test_no_two_cells_name_their_files_alike(self):
        products = [rf.product(c) for c in rf.CELLS]
        self.assertEqual(len(products), len(set(products)))
        rf.check_cells()
        cells = [dict(c, stem=None) if c["id"] == "mp-s3-16mb" else c for c in rf.CELLS]
        with mock.patch.object(rf, "CELLS", cells):
            with self.assertRaisesRegex(rf.Failed, "mp-s3: its files would have the names of mp-s3-16mb's"):
                rf.check_cells()

    def test_each_chip_flashes_from_its_bootloader(self):
        offsets = {c["id"]: c["offset"] for c in rf.CELLS}
        self.assertEqual(offsets["mp-esp32-spiram-8mb"], 0x1000)
        self.assertEqual(offsets["mp-esp32-audiokit"], 0x1000)
        self.assertEqual(offsets["mp-xiao-c5"], 0x2000)
        self.assertEqual(offsets["mp-s31-box"], 0x2000)
        for c in rf.CELLS:
            if c["interpreter"] == "micropython" and c["kind"] == "esp32":
                self.assertEqual(c["offset"], rf.BOOTLOADER[c["chip"]], c["id"])

    def test_the_generic_s3_cells_fit_the_boards_they_name(self):
        by = {c["id"]: c for c in rf.CELLS}
        self.assertEqual((by["mp-s3-octal"]["variant"], by["mp-s3-octal"]["flash"]), ("SPIRAM_OCT", "16MB"))
        self.assertEqual((by["mp-s3-octal-8mb"]["variant"], by["mp-s3-octal-8mb"]["flash"]), ("SPIRAM_OCT", "8MB"))
        self.assertEqual((by["mp-s3"]["variant"], by["mp-s3"]["flash"]), (None, "8MB"))
        self.assertEqual((by["mp-s3-8mb"]["variant"], by["mp-s3-8mb"]["flash"]), ("NO_PSRAM", "8MB"))
        self.assertEqual(by["cp-s3-qualia"]["board"], "adafruit_qualia_s3_rgb666_single_app")
        self.assertEqual((by["mp-s3-16mb"]["variant"], by["mp-s3-16mb"]["flash"]), (None, "16MB"))
        for cid, board in (("mp-s3-octal", "Qualia"), ("mp-s3", "QT Py"), ("mp-s3-8mb", "QT Py"), ("cp-s3-qualia", "Qualia"),
                           ("mp-s3-16mb", "WT32-SC01 Plus")):
            self.assertIn(board, by[cid]["label"])

    def test_every_esp32_cell_with_16_mb_or_more_builds_the_full_list(self):
        # picotts and the rest are opt-in: `all` leaves them out, so a cell gets them only by naming them.
        for c in rf.CELLS:
            big = c["interpreter"] == "micropython" and c["kind"] == "esp32" and int(c["flash"][:-2]) >= 16
            self.assertEqual(c["modules"] == rf.FULL, big, c["id"])
            if not big and c["id"] != "mp-pico-plus2-w":
                self.assertNotIn("picotts", c["modules"].split(","), c["id"])

    def test_the_pico_uses_the_compact_variant_with_the_same_release_name(self):
        pico = rf.cell("mp-pico")
        self.assertEqual(pico["variant"], "COMPACT")
        args = rf.build_args(pico)
        self.assertEqual(args[args.index("--variant") + 1], "COMPACT")
        self.assertEqual(rf.versioned_stem("2027.01.02.2", pico), "omnipython-2027.01.02.2-rpi_pico")
        self.assertEqual(args[args.index("--keep-fs") + 1], "256K")

    def test_the_pico_plus_2_w_carries_picotts(self):
        # 16 MB of flash and 8 MB of PSRAM: room for the engine and its voice.
        args = rf.build_args(rf.cell("mp-pico-plus2-w"))
        self.assertEqual(args[args.index("--modules") + 1].split(","), ["all", "btclassic", "picotts", "pdwidgets"])

    def test_every_cell_names_its_files(self):
        for c in rf.CELLS:
            self.assertIn((c["interpreter"], c["kind"]), rf.FILES, c["id"])

    def test_build_command(self):
        c = rf.cell("mp-s3-lcd7")
        args = rf.build_args(c)
        self.assertIn("--flash", args)
        self.assertEqual(args[args.index("--variant") + 1], "LCD_7")
        self.assertEqual(args[args.index("--modules") + 1], "all")

    def test_the_p4_and_s31_cells_carry_the_opt_in_modules(self):
        for cell_id in ("mp-p4-c6", "mp-p4-panel", "mp-s31-box", "mp-s31-zero"):
            args = rf.build_args(rf.cell(cell_id))
            self.assertEqual(args[args.index("--modules") + 1].split(","),
                             ["all", "btclassic", "openthread", "tflite", "vision", "picotts", "pdwidgets"], cell_id)

    def test_the_p4_eye_has_no_cell_and_the_generic_c6_image_answers_to_its_names(self):
        with self.assertRaises(rf.Failed):
            rf.cell("mp-p4-eye")
        c6 = rf.cell("mp-p4-c6")
        self.assertEqual((c6["board"], c6["variant"], c6["label"]),
                         ("ESP32_GENERIC_P4", "C6_WIFI", "ESP32_GENERIC_P4-C6_WIFI"))
        self.assertIn("espressif_esp32_p4x_eye", c6["asset_aliases"])
        self.assertIn("esp32_generic_p4-p4x_eye", c6["asset_aliases"])
        self.assertEqual(rf.build_args(c6)[rf.build_args(c6).index("--variant") + 1], "C6_WIFI")

    def test_the_audio_kit_sizes_romfs_with_a_pinned_filesystem(self):
        args = rf.build_args(rf.cell("mp-esp32-audiokit"))
        self.assertNotIn("--no-autosize", args)
        self.assertEqual(args[args.index("--keep-fs") + 1], "152K")
        self.assertEqual((args[args.index("--variant") + 1], args[args.index("--flash") + 1]), ("AUDIO_KIT", "4MB"))
        for c in rf.CELLS:
            if not c.get("board_table"):
                self.assertNotIn("--no-autosize", rf.build_args(c), c["id"])

    def test_board_table_on_a_cell_that_also_autosizes_is_caught(self):
        cells = [dict(c, board_table=True) if c["id"] == "mp-esp32-audiokit" else c for c in rf.CELLS]
        with mock.patch.object(rf, "CELLS", cells):
            with self.assertRaisesRegex(rf.Failed, "mp-esp32-audiokit: board_table is for"):
                rf.check_cells()

    def test_every_micropython_esp32_and_rp2_cell_keeps_its_filesystem(self):
        rf.check_cells()
        kept = [c["id"] for c in rf.CELLS if c.get("fs")]
        self.assertEqual(len(kept), 21)
        self.assertEqual([c["id"] for c in rf.CELLS if c.get("autosize")], ["mp-s3-8mb", "mp-pico2"])
        for c in rf.CELLS:
            args = rf.build_args(c)
            if c.get("fs"):
                self.assertEqual(args[args.index("--keep-fs") + 1], c["fs"], c["id"])
            else:
                self.assertNotIn("--keep-fs", args, c["id"])

    def test_a_cell_that_names_no_filesystem_is_caught(self):
        for planted in (None, "2690K", "big"):
            cells = [dict(c) for c in rf.CELLS]
            next(c for c in cells if c["id"] == "mp-p4-panel")["fs"] = planted
            with mock.patch.object(rf, "CELLS", cells):
                with self.assertRaises(rf.Failed) as cm:
                    rf.matrix(False)
                self.assertIn("mp-p4-panel: names no filesystem to keep", str(cm.exception))

    def test_an_autosize_cell_that_also_names_a_filesystem_is_caught(self):
        cells = [dict(c, autosize=True) if c["id"] == "mp-s3-lcd7" else c for c in rf.CELLS]
        with mock.patch.object(rf, "CELLS", cells):
            with self.assertRaisesRegex(rf.Failed, "mp-s3-lcd7: autosize is for an esp32 or rp2 cell that names no fs"):
                rf.check_cells()

    def test_a_filesystem_on_a_cell_that_cannot_keep_one_is_caught(self):
        cells = [dict(c, fs="1536K") if c["id"] == "cp-feather-rp2040" else c for c in rf.CELLS]
        with mock.patch.object(rf, "CELLS", cells):
            with self.assertRaisesRegex(rf.Failed, "cp-feather-rp2040: fs is for"):
                rf.check_cells()

    def test_every_circuitpython_cell_with_audioinstruments_has_a_deep_pystack(self):
        rf.check_cells()
        cp = [c for c in rf.CELLS if c["interpreter"] == "circuitpython"]
        frozen = [c["id"] for c in cp if "audioinstruments" in c["modules"].split(",")]
        self.assertEqual(len(frozen), 8)
        for c in cp:
            if c["id"] in frozen:
                self.assertGreaterEqual(rf.board_pystack(c), rf.PYSTACK_MIN, c["id"])

    def test_a_circuitpython_cell_with_audioinstruments_and_the_default_pystack_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            for size, line in ((None, "CIRCUITPY_ESP_PSRAM_SIZE = 8MB\n"),
                               (2048, "CFLAGS += -DCIRCUITPY_PYSTACK_SIZE=2048\n"),
                               (None, "# CFLAGS += -DCIRCUITPY_PYSTACK_SIZE=8192\n")):
                c = rf.cell("cp-twatch")
                mk = Path(tmp) / "boards" / "circuitpython" / c["port"] / c["board"] / "mpconfigboard.mk"
                mk.parent.mkdir(parents=True, exist_ok=True)
                mk.write_text(line)
                with mock.patch.object(rf, "REPO", Path(tmp)):
                    self.assertEqual(rf.board_pystack(c), size)
                    with self.assertRaises(rf.Failed) as cm:
                        rf.check_cells()
                self.assertIn(f"cp-twatch: freezes audioinstruments, so its board's mpconfigboard.mk needs "
                              f"CFLAGS += -DCIRCUITPY_PYSTACK_SIZE={rf.PYSTACK_MIN} or more (has {size})",
                              str(cm.exception))

    def test_circuitpython_names_lvgl_like_micropython(self):
        c = rf.cell("cp-s3-lcd7")
        args = rf.build_args(c)
        self.assertIn("--interpreter", args)
        self.assertNotIn("--flash", args)
        self.assertEqual(args[args.index("--modules") + 1].split(",")[-1], "lvgl")


class BuildTheGiga(unittest.TestCase):
    """`build` hands over the GIGA's ROMFS image, and the same modules as a zip."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.src = self.root / "src"
        (self.src / "romfs" / "asyncio").mkdir(parents=True)
        (self.src / "romfs" / "asyncio" / "core.mpy").write_bytes(b"M1")
        (self.src / "romfs" / "webrepl.mpy").write_bytes(b"M2")
        for name, data in (("firmware0.bin", b"0" * 64), ("firmware1.bin", b"1" * 64), ("romfs.img", b"r" * 64),
                           ("firmware.elf", b"\x7fELF v1.30.0-preview"), ("firmware.map", b"m")):
            (self.src / name).write_bytes(data)
        (self.src / "omnipython-build.json").write_text(json.dumps(
            {"complete": True, "micropython_version": "v1.30.0-preview", "romfs_modules": ROMFS_MODULES}))

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_the_romfs_image_and_zip_go_with_firmware0(self):
        with mock.patch.object(rf, "build_dir", return_value=self.src), \
                mock.patch.object(rf.subprocess, "run", return_value=mock.Mock(returncode=0)), \
                contextlib.redirect_stdout(io.StringIO()):
            rf.build("mp-giga-shield", self.root / "out")
        out = self.root / "out" / "mp-giga-shield"
        meta = json.loads((out / "cell.json").read_text())
        self.assertEqual(sorted(meta["files"]), ["elf", "flash", "map", "romfs", "romfs-files", "wifi"])
        self.assertEqual((out / "romfs.img").read_bytes(), b"r" * 64)
        with zipfile.ZipFile(out / "romfs-files.zip") as z:
            self.assertEqual(z.read("asyncio/core.mpy"), b"M1")
            self.assertEqual(z.read("webrepl.mpy"), b"M2")
        self.assertEqual((meta["romfs_offset"], meta["romfs_modules"]), ("0x90B00000", ROMFS_MODULES))


class BuildNoPsram(unittest.TestCase):
    def test_the_zip_contains_only_modules_frozen_into_the_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            (src / "frozen_mpy" / "asyncio").mkdir(parents=True)
            (src / "partition_table").mkdir()
            for name, data in (("firmware.bin", b"flash"), ("micropython.bin", b"app"),
                               ("micropython.elf", b"\x7fELF v1.30.0-preview"), ("micropython.map", b"map"),
                               ("partition_table/partition-table.bin", b"table"),
                               ("frozen_mpy/asyncio/core.mpy", b"M1"), ("frozen_mpy/webrepl.mpy", b"M2"),
                               ("frozen_mpy/removed.mpy", b"stale")):
                (src / name).write_bytes(data)
            (src / "frozen_content.c").write_text(
                'const char mp_frozen_names[] = {\n'
                '    #ifdef MP_FROZEN_STR_NAMES\n'
                '    MP_FROZEN_STR_NAMES\n'
                '    #endif\n'
                '    "asyncio/core.py\\0"\n'
                '    "webrepl.py\\0"\n'
                '    "\\0"\n'
                '};\n')
            (src / "omnipython-build.json").write_text(json.dumps(
                {"complete": True, "micropython_version": "v1.30.0-preview"}))
            (src / "flasher_args.json").write_text("{}")
            with mock.patch.object(rf, "build_dir", return_value=src), \
                    mock.patch.object(rf.subprocess, "run", return_value=mock.Mock(returncode=0)), \
                    contextlib.redirect_stdout(io.StringIO()):
                rf.build("mp-s3-8mb", root / "out")
            out = root / "out" / "mp-s3-8mb"
            meta = json.loads((out / "cell.json").read_text())
            self.assertIn("romfs-files", meta["files"])
            self.assertNotIn("romfs", meta["files"])
            with zipfile.ZipFile(out / "romfs-files.zip") as z:
                self.assertEqual(sorted(z.namelist()), ROMFS_MODULES)
                self.assertEqual(z.read("asyncio/core.mpy"), b"M1")
                self.assertEqual(z.read("webrepl.mpy"), b"M2")


class Assemble(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.indir, self.out = self.root / "in", self.root / "out"
        self.indir.mkdir()
        fake_set(self.indir)

    def run_assemble(self, **kw):
        return rf.assemble(self.indir, self.out, kw.pop("pico2", False), kw.pop("tag", "firmware-0.9.1rc15"), "https://run", **kw)

    def fails_with(self, text):
        with self.assertRaises(rf.Failed) as cm:
            self.run_assemble()
        self.assertIn(text, str(cm.exception))

    def test_a_good_set_assembles(self):
        doc = self.run_assemble()
        self.assertEqual(len(doc["builds"]), 32)
        self.assertTrue((self.out / "firmware.json").is_file())
        names = {f["name"] for b in doc["builds"] for f in b["files"]}
        for name in names:
            self.assertTrue((self.out / name).is_file(), name)
        self.assertTrue(doc["preview"])
        self.assertTrue(doc["prerelease"])
        self.assertEqual(doc["version"], "0.9.1rc15")

    def test_the_no_psram_cell_publishes_its_frozen_modules_zip(self):
        doc = self.run_assemble()
        s3 = next(b for b in doc["builds"] if b["id"] == "mp-s3-8mb")
        names = {f["role"]: f["name"] for f in s3["files"]}
        self.assertEqual(names["romfs-files"], "omnipython-0.9.1rc15-esp32_generic_s3-no_psram.romfs-files.zip")
        self.assertNotIn("romfs", names)
        with zipfile.ZipFile(self.out / names["romfs-files"]) as z:
            self.assertEqual(sorted(z.namelist()), ROMFS_MODULES)
        notes = rf.notes(doc)
        self.assertIn("freezes Python into the app to save RAM and has no ROMFS partition", notes)
        self.assertIn("Use its `.romfs-files.zip` to see which Python modules", notes)

    def test_the_no_psram_cell_requires_its_frozen_modules_zip(self):
        path = self.indir / "mp-s3-8mb" / "cell.json"
        meta = json.loads(path.read_text())
        del meta["files"]["romfs-files"]
        path.write_text(json.dumps(meta))
        self.fails_with("mp-s3-8mb: no romfs-files file")

    def test_firmware_json_records_the_pins_and_the_run(self):
        doc = json.loads((self.out / "firmware.json").read_text()) if self.run_assemble() else None
        self.assertEqual(doc["run"], "https://run")
        lock = rf.pinfile.read(rf.REPO)
        self.assertEqual(doc["omnipython"], lock["omnipython-lib"].tag.lstrip("v"))
        # A release pin carries its tag; a commit pin has no tag key at all.
        micropython = {"commit": lock["micropython"].ref}
        if lock["micropython"].tag:
            micropython["tag"] = lock["micropython"].tag
        self.assertEqual(doc["pins"]["micropython"], micropython)
        self.assertEqual(doc["pins"]["esp-idf"], {"commit": lock["esp-idf"].ref, "tag": lock["esp-idf"].tag})
        self.assertEqual(doc["pins"]["SDL2"], {"version": lock["SDL2"].ref})
        self.assertEqual(set(doc["pins"]), set(lock))
        s3 = next(b for b in doc["builds"] if b["id"] == "mp-s3-lcd7")
        self.assertEqual(s3["flash_offset"], "0x0")
        self.assertEqual(s3["app_offset"], "0x10000")
        self.assertEqual((s3["romfs_offset"], s3["romfs_modules"]), ("0x200000", ROMFS_MODULES))
        p4 = next(b for b in doc["builds"] if b["id"] == "mp-p4-c6")
        self.assertEqual(p4["flash_offset"], "0x2000")
        cp4 = next(b for b in doc["builds"] if b["id"] == "cp-p4-devkit")
        self.assertEqual(cp4["flash_offset"], "0x0")
        self.assertEqual(cp4["app_offset"], "0x10000")

    def test_p4_catalog_names_variants_without_board_config_selectors(self):
        builds = {build["id"]: build for build in self.run_assemble()["builds"]}
        self.assertNotIn("mp-p4-devkit", sorted(builds))
        for cell_id, variant in (
            ("mp-p4", None),
            ("mp-p4-c5", "C5_WIFI"),
            ("mp-p4-c6", "C6_WIFI"),
            ("mp-p4-pre-rev3", "PRE_REV3"),
            ("mp-p4-pre-rev3-c5", "PRE_REV3_C5_WIFI"),
            ("mp-p4-panel", "PRE_REV3_C6_WIFI"),
        ):
            with self.subTest(cell=cell_id):
                build = builds[cell_id]
                self.assertEqual(build["variant"], variant)
                selector = f"ESP32_GENERIC_P4-{variant}" if variant else "ESP32_GENERIC_P4"
                label = ("ESP32-P4 before revision 3 with C6 Wi-Fi, 32 MB flash (Waveshare ESP32-P4-WIFI6-Touch-LCD-4B)"
                         if cell_id == "mp-p4-panel" else selector)
                self.assertEqual(build["label"], label)
                self.assertNotIn("board_configs", build)
                flash = next(file["name"] for file in build["files"] if file["role"] == "flash")
                self.assertEqual(flash, f"omnipython-0.9.1rc15-{selector.lower()}.bin")

    def test_the_firmware_catalog_lists_aliases_for_retired_images(self):
        doc = self.run_assemble()
        aliases = {b["id"]: b["asset_aliases"] for b in doc["builds"] if "asset_aliases" in b}
        self.assertEqual(aliases, {
            "mp-p4-c6": ["espressif_esp32_p4x_eye", "esp32_generic_p4-p4x_eye",
                         "waveshare_esp32_p4_wifi6_dev_kit", "esp32_generic_p4-wifi6_dev_kit_h2"],
            "mp-p4-panel": ["waveshare_esp32_p4_wifi6_touch_lcd_4b_pre_rev3"],
            "mp-s3-octal": ["lilygo_t_embed_s3", "esp32_generic_s3-t_embed"],
            "mp-s3-octal-8mb": ["waveshare_esp32_s3_touch_lcd_4_3", "esp32_generic_s3-lcd_4_3"],
            "mp-esp32-spiram-8mb": ["adafruit_qtpy_esp32_pico", "esp32_generic-qtpy_pico"],
        })

    def test_the_firmware_catalog_lists_retired_build_ids(self):
        doc = self.run_assemble()
        aliases = {b["id"]: b["id_aliases"] for b in doc["builds"] if "id_aliases" in b}
        self.assertEqual(aliases, {
            "mp-p4-c6": ["mp-p4-eye", "mp-p4-devkit"],
            "mp-s3-octal": ["mp-s3-tembed"],
            "mp-s3-octal-8mb": ["mp-s3-lcd43"],
            "mp-esp32-spiram-8mb": ["mp-esp32-pico"],
        })

    def test_classic_esp32_catalog_publishes_the_generic_name_and_old_aliases(self):
        builds = {build["id"]: build for build in self.run_assemble()["builds"]}
        build = builds["mp-esp32-spiram-8mb"]
        self.assertEqual(build["asset_aliases"], ["adafruit_qtpy_esp32_pico", "esp32_generic-qtpy_pico"])
        flash = next(file["name"] for file in build["files"] if file["role"] == "flash")
        self.assertEqual(flash, "omnipython-0.9.1rc15-esp32_generic-spiram-8mb.bin")

    def test_the_giga_ships_three_images_named_for_where_they_go(self):
        doc = self.run_assemble()
        giga = next(b for b in doc["builds"] if b["id"] == "mp-giga-shield")
        names = {f["role"]: f["name"] for f in giga["files"]}
        stem = "omnipython-0.9.1rc15-arduino_giga_display_shield"
        self.assertEqual(names["flash"], stem + ".firmware0-at-0x08040000.bin")
        self.assertEqual(names["wifi"], stem + ".firmware1-at-0x90F00000.bin")
        self.assertEqual(names["romfs"], stem + ".romfs-at-0x90B00000.img")
        self.assertEqual(names["romfs-files"], stem + ".romfs-files.zip")
        self.assertEqual((giga["flash_offset"], giga["wifi_offset"], giga["romfs_offset"]),
                         ("0x08040000", "0x90F00000", "0x90B00000"))
        self.assertEqual(giga["romfs_modules"], ROMFS_MODULES)
        for name in names.values():
            self.assertTrue((self.out / name).is_file(), name)

    def test_files_use_the_version_and_the_product_or_variant(self):
        doc = self.run_assemble()
        by_id = {b["id"]: b for b in doc["builds"]}
        for cell_id, name in (
            ("mp-p4-panel", "omnipython-0.9.1rc15-esp32_generic_p4-pre_rev3_c6_wifi.bin"),
            ("mp-s3-octal", "omnipython-0.9.1rc15-esp32_generic_s3-spiram_oct.bin"),
            ("mp-s3-lcd7", "omnipython-0.9.1rc15-waveshare_esp32_s3_touch_lcd_7.bin"),
            ("cp-s3-lcd7", "omnipython-0.9.1rc15-cp-waveshare_esp32s3_touch_lcd_7.bin"),
        ):
            with self.subTest(cell=cell_id):
                flash = next(f for f in by_id[cell_id]["files"] if f["role"] == "flash")
                self.assertEqual(flash["name"], name)
        self.assertEqual(doc["circuitpython"], "11.0.0-alpha.1")

    def test_the_version_controls_prerelease_even_with_final_pins(self):
        shutil.rmtree(self.indir)
        fake_set(self.indir, version="v1.30.0", cp_version="11.0.0")
        for version, prerelease in (("1.0.0", False), ("1.0.1rc1", True)):
            with self.subTest(version=version):
                self.out = self.root / version
                doc = self.run_assemble(tag=f"firmware-{version}")
                self.assertEqual(doc["preview"], prerelease)
                self.assertEqual(doc["preview_reasons"], [])
                self.assertEqual(doc["version"], version)
                self.assertEqual(doc["prerelease"], prerelease)

    def test_date_tags_take_prerelease_from_preview_pins(self):
        for version in ("2026.12.26", "2026.12.26.2"):
            with self.subTest(version=version, preview=True):
                self.out = self.root / ("pre-" + version)
                doc = self.run_assemble(tag=f"firmware-{version}")
                self.assertTrue(doc["preview"])
                self.assertTrue(doc["prerelease"])
                self.assertEqual(doc["version"], version)
                s3 = next(b for b in doc["builds"] if b["id"] == "mp-s3-octal")
                flash = next(f for f in s3["files"] if f["role"] == "flash")
                self.assertEqual(flash["name"], f"omnipython-{version}-esp32_generic_s3-spiram_oct.bin")
        shutil.rmtree(self.indir)
        fake_set(self.indir, version="v1.30.0", cp_version="11.0.0")
        self.out = self.root / "final-date"
        doc = self.run_assemble(tag="firmware-2026.12.26")
        self.assertFalse(doc["preview"])
        self.assertFalse(doc["prerelease"])

    def test_prerelease_can_be_selected_with_final_interpreters(self):
        shutil.rmtree(self.indir)
        fake_set(self.indir, version="v1.30.0", cp_version="11.0.0")
        promoted = self.root / "promoted"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rf.main(["assemble", str(self.indir), str(self.out),
                                      "--tag", "firmware-2026.12.28", "--prerelease"]), 0)
            self.assertEqual(rf.main(["rename", str(self.out), str(promoted),
                                      "--tag", "firmware-2026.12.28.2", "--prerelease"]), 0)
        for out in (self.out, promoted):
            with self.subTest(out=out):
                doc = json.loads((out / "firmware.json").read_text())
                self.assertIs(doc["prerelease"], True)
                self.assertIs(doc["preview"], True)
                self.assertEqual(doc["preview_reasons"], [])
                self.assertIn("**Pre-release.**", rf.notes(doc))

    def test_a_date_set_marked_final_is_not_a_preview_for_mcuctl(self):
        # Built on v1.30.0-preview, published as a final: mcuctl reads firmware.json's
        # "preview" to decide it needs --preview, so it must be false.
        doc = self.run_assemble(tag="firmware-2026.12.28", final=True)
        self.assertEqual((doc["prerelease"], doc["preview"]), (False, False))
        self.assertIn("MicroPython is v1.30.0-preview", doc["preview_reasons"][0])
        rf.check_draft_tag(doc)
        text = rf.notes(doc)
        self.assertIn("**Built on preview interpreters.** MicroPython is v1.30.0-preview", text)
        self.assertNotIn("--preview", text)
        self.assertNotIn("mcuctl", text)

    def test_preview_follows_prerelease(self):
        for tag in ("firmware-2026.12.28", "firmware-0.9.1rc15"):
            with self.subTest(tag=tag):
                self.out = self.root / tag
                doc = self.run_assemble(tag=tag)
                self.assertEqual((doc["prerelease"], doc["preview"]), (True, True))
                self.assertIn("takes it with `--preview`", rf.notes(doc))
        shutil.rmtree(self.indir)
        fake_set(self.indir, version="v1.30.0", cp_version="11.0.0")
        self.out = self.root / "rc-final-pins"
        doc = self.run_assemble(tag="firmware-1.0.1rc1")
        self.assertEqual((doc["prerelease"], doc["preview"]), (True, True))

    def test_a_final_release_refuses_each_kind_of_preview_pin(self):
        for mp, cp, reason in (
            ("v1.30.0.1.g123abcd", "11.0.0", "MicroPython"),
            ("v1.30.0", "11.0.0-alpha.1", "CircuitPython"),
        ):
            with self.subTest(mp=mp, cp=cp):
                shutil.rmtree(self.indir)
                fake_set(self.indir, version=mp, cp_version=cp)
                with self.assertRaisesRegex(rf.Failed, f"preview pins.*{reason}"):
                    self.run_assemble(tag="firmware-1.0.0")
                self.assertFalse(self.out.exists())

    # -- planted faults: each must be caught --

    def edit_file(self, cell_id, role, fn):
        d = self.indir / cell_id
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"][role]["file"]
        f.write_bytes(fn(f.read_bytes()))

    def test_a_flipped_byte_is_caught_by_the_checksum(self):
        self.edit_file("mp-s3-lcd7", "elf", lambda b: b[:100] + b"X" + b[101:])
        self.fails_with("sha256")

    def test_a_truncated_image_is_caught(self):
        self.edit_file("mp-s3-lcd7", "flash", lambda b: b[:-1000])
        self.fails_with("mp-s3-lcd7")

    def test_an_empty_file_is_caught(self):
        self.edit_file("cp-twatch", "map", lambda b: b"")
        self.fails_with("is empty")

    def test_a_missing_cell_is_caught(self):
        shutil.rmtree(self.indir / "mp-p4-panel")
        self.fails_with("mp-p4-panel: not built")

    def test_a_pico2_asked_for_but_not_built_is_caught(self):
        with self.assertRaises(rf.Failed) as cm:
            self.run_assemble(pico2=True)
        self.assertIn("mp-pico2: not built", str(cm.exception))

    def test_a_flash_image_not_starting_with_the_magic_is_caught(self):
        def rewrite(b):
            return b"\x00" + b[1:]
        # keep checksums honest: rewrite the recorded sha too
        d = self.indir / "mp-s3-octal-8mb"
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"]["flash"]["file"]
        f.write_bytes(rewrite(f.read_bytes()))
        meta["files"]["flash"]["sha256"] = rf.sha256(f)
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("magic 0xE9")

    def test_an_app_that_is_not_in_the_flash_image_is_caught(self):
        d = self.indir / "mp-p4-panel"
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"]["app"]["file"]
        f.write_bytes(b"\xe9" + b"\x01" * 100000)
        meta["files"]["app"] = {"file": f.name, "size": f.stat().st_size, "sha256": rf.sha256(f)}
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("app image is not inside")

    def test_an_image_past_its_flash_is_caught(self):
        d = self.indir / "mp-p4-c6"
        meta = json.loads((d / "cell.json").read_text())
        meta["flash_bytes"] = 1 * rf.MB
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("past the 16MB flash")

    def rewrite_giga(self, role, fn):
        d = self.indir / "mp-giga-shield"
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"][role]["file"]
        f.write_bytes(fn(f.read_bytes()))
        meta["files"][role].update(size=f.stat().st_size, sha256=rf.sha256(f))
        (d / "cell.json").write_text(json.dumps(meta))

    def test_a_giga_image_without_a_vector_table_is_caught(self):
        self.rewrite_giga("flash", lambda b: b"\xff" * 8 + b[8:])
        self.fails_with("does not start with a vector table")

    def test_a_giga_image_that_expects_another_address_is_caught(self):
        self.rewrite_giga("flash", lambda b: struct.pack("<II", 0x24080000, 0x08000001) + b[8:])
        self.fails_with("does not start with a vector table")

    def test_a_giga_image_past_the_flash_is_caught(self):
        self.rewrite_giga("flash", lambda b: b + b"\x00" * (1 * rf.MB))
        self.fails_with("past the 2MB flash")

    def test_a_giga_wifi_image_past_the_qspi_flash_is_caught(self):
        self.rewrite_giga("wifi", lambda b: b + b"w" * (1 * rf.MB))
        self.fails_with("past the QSPI flash")

    def test_a_giga_without_its_romfs_image_is_caught(self):
        d = self.indir / "mp-giga-shield"
        meta = json.loads((d / "cell.json").read_text())
        del meta["files"]["romfs"]
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("mp-giga-shield: no romfs file")

    def test_a_giga_build_that_moved_no_python_is_caught(self):
        d = self.indir / "mp-giga-shield"
        meta = json.loads((d / "cell.json").read_text())
        meta["romfs_modules"] = []
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("moved no Python modules to ROMFS")

    def test_a_giga_romfs_image_that_is_not_one_is_caught(self):
        self.rewrite_giga("romfs", lambda b: b"\xff" * 3 + b[3:])
        self.fails_with("does not start with a ROMFS header")

    def test_a_giga_romfs_image_past_its_partition_is_caught(self):
        self.rewrite_giga("romfs", lambda b: b + b"r" * (4 * rf.MB))
        self.fails_with("more than the ROMFS partition holds")

    def test_a_giga_romfs_image_without_a_module_is_caught(self):
        self.rewrite_giga("romfs", lambda b: b.replace(b"webrepl.mpy", b"other.mpy"))
        self.fails_with("lacks webrepl.mpy")

    def test_a_giga_romfs_zip_without_a_module_is_caught(self):
        def drop(blob):
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(out, "w") as z:
                for name in src.namelist():
                    if name != "asyncio/core.mpy":
                        z.writestr(name, src.read(name))
            return out.getvalue()
        self.rewrite_giga("romfs-files", drop)
        self.fails_with("romfs-files.zip lacks asyncio/core.mpy")

    def test_a_uf2_cut_off_mid_block_is_caught(self):
        d = self.indir / "cp-feather-rp2040"
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"]["uf2"]["file"]
        f.write_bytes(f.read_bytes()[:-100])
        meta["files"]["uf2"]["sha256"] = rf.sha256(f)
        meta["files"]["uf2"]["size"] = f.stat().st_size
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("whole 512-byte blocks")

    def test_an_elf_that_is_not_one_is_caught(self):
        self.edit_file("cp-s3-lcd7", "elf", lambda b: b"NOPE" + b[4:])
        d = self.indir / "cp-s3-lcd7"
        meta = json.loads((d / "cell.json").read_text())
        meta["files"]["elf"]["sha256"] = rf.sha256(d / meta["files"]["elf"]["file"])
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("not an ELF")

    def test_a_dirty_module_is_caught(self):
        d = self.indir / "mp-s3-lcd7"
        meta = json.loads((d / "cell.json").read_text())
        meta["module_revisions"]["omnipython"]["dirty"] = True
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("dirty")

    def test_a_cell_built_for_another_board_is_caught(self):
        d = self.indir / "mp-s3-lcd7"
        meta = json.loads((d / "cell.json").read_text())
        meta["variant"] = "SPIRAM_OCT"
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("variant")

    def test_micropython_cells_that_disagree_are_caught(self):
        d = self.indir / "mp-s3-lcd7"
        meta = json.loads((d / "cell.json").read_text())
        meta["interpreter_version"] = "v1.29.0"
        (d / "cell.json").write_text(json.dumps(meta))
        with self.assertRaises(rf.Failed) as cm:
            self.run_assemble()
        self.assertIn("disagree", str(cm.exception))

    def test_a_stray_directory_is_caught(self):
        (self.indir / "mp-extra").mkdir()
        self.fails_with("no cell")

    def test_firmware_json_says_where_each_filesystem_is(self):
        doc = self.run_assemble()
        fs = {b["id"]: (b.get("fs_offset"), b.get("fs_bytes")) for b in doc["builds"]}
        self.assertEqual(fs["mp-s3-lcd7"], ("0x5c0000", 2304 * 1024))
        self.assertEqual(fs["mp-s3-octal-8mb"], ("0x5c0000", 2304 * 1024))
        self.assertEqual(fs["mp-s3-octal"], ("0x8a0000", 7552 * 1024))
        self.assertEqual(fs["mp-p4-panel"], ("0x9c0000", 22784 * 1024))
        self.assertEqual(fs["mp-p4-c6"], ("0x9c0000", 6400 * 1024))
        self.assertEqual(fs["mp-esp32-audiokit"], ("0x3da000", 152 * 1024))
        self.assertEqual(fs["mp-pico"], (hex(2048 * 1024 - 256 * 1024), 256 * 1024))
        self.assertEqual(fs["cp-s3-lcd7"], (None, None))

    def rewrite(self, cell_id, role, data):
        d = self.indir / cell_id
        meta = json.loads((d / "cell.json").read_text())
        f = d / meta["files"][role]["file"]
        f.write_bytes(data)
        meta["files"][role].update(size=len(data), sha256=rf.sha256(f))
        (d / "cell.json").write_text(json.dumps(meta))

    def test_a_filesystem_that_moved_is_caught(self):
        # autosize's table for a bigger image: the app grown by 64 KB, the filesystem after it.
        self.rewrite("mp-p4-panel", "partitions", table_bin([
            ("nvs", 1, 2, 0x9000, 0x6000), ("phy_init", 1, 1, 0xF000, 0x1000),
            ("factory", 0, 0, 0x10000, 0x930000), ("coredump", 1, 3, 0x940000, 0x10000)]))
        self.fails_with("mp-p4-panel: the filesystem is 23232 KB at 0x950000, not the 22784K at 0x9c0000")

    def test_a_named_filesystem_in_the_wrong_place_is_caught(self):
        self.rewrite("mp-p4-c6", "partitions", table_bin([
            ("nvs", 1, 2, 0x9000, 0x6000), ("factory", 0, 0, 0x10000, 0x500000),
            ("vfs", 1, 0x81, 0x510000, 0xAF0000)]))
        self.fails_with("mp-p4-c6: the filesystem is 11200 KB at 0x510000")

    def test_a_flash_image_that_runs_into_the_filesystem_is_caught(self):
        d = self.indir / "mp-p4-panel"
        meta = json.loads((d / "cell.json").read_text())
        flash = (d / meta["files"]["flash"]["file"]).read_bytes()
        self.rewrite("mp-p4-panel", "flash", flash + b"\xff" * (0x9c0000 - len(flash) + 1))
        self.fails_with("mp-p4-panel: flash.bin writes past 0x9c0000, into the filesystem")

    def pico2_set(self):
        for c in rf.wanted(True):
            if c.get("optional"):
                fake_cell(self.indir, c)
        return self.indir / "mp-pico2"

    @staticmethod
    def uf2_block(addr, family=0xE48BFF59):
        head = struct.pack("<IIIIIIII", 0x0A324655, 0x9E5D5157, 0x2000, addr, 256, 0, 1, family)
        return head + b"\x00" * 476 + struct.pack("<I", 0x0AB16F30)

    def test_a_pico2_set_records_the_filesystem_its_build_ended_with(self):
        self.pico2_set()
        doc = self.run_assemble(pico2=True)
        pico2 = next(b for b in doc["builds"] if b["id"] == "mp-pico2")
        self.assertEqual((pico2["fs_offset"], pico2["fs_bytes"]), ("0x350000", 704 * 1024))

    def test_an_rp2_filesystem_that_moved_is_caught(self):
        d = self.indir / "mp-pico-plus2-w"
        meta = json.loads((d / "cell.json").read_text())
        meta["rp2_storage_bytes"] = 11264 * 1024
        (d / "cell.json").write_text(json.dumps(meta))
        self.fails_with("mp-pico-plus2-w: the filesystem is 11264 KB at 0x500000, not the 11328K at 0x4f0000")

    def test_an_rp2_build_that_recorded_no_filesystem_is_caught(self):
        d = self.pico2_set()
        meta = json.loads((d / "cell.json").read_text())
        del meta["rp2_storage_bytes"]
        (d / "cell.json").write_text(json.dumps(meta))
        with self.assertRaisesRegex(rf.Failed, "mp-pico2: the build recorded no filesystem size"):
            self.run_assemble(pico2=True)

    def test_rp2_romfs_must_match_the_link_map(self):
        link_map = (self.indir / "mp-pico-plus2-w" / "firmware.map").read_bytes()
        self.rewrite("mp-pico-plus2-w", "map", link_map.replace(
            b"0x4d0000", b"0x4cf000").replace(b"0x104d0000 0x20000", b"0x104cf000 0x21000"))
        self.fails_with("mp-pico-plus2-w: UF2 ROMFS is not contiguous at 0x104cf000")

    def test_a_uf2_that_writes_into_the_filesystem_is_caught(self):
        self.pico2_set()
        last = rf.XIP_BASE + 0x350000 - 256
        # The RP2350's errata block past the image is written at an absolute address and doesn't count.
        good = self.uf2_block(rf.XIP_BASE) * 2000 + self.uf2_block(last) + self.uf2_block(0x10FFFF00, rf.UF2_FAMILY_ABSOLUTE)
        self.rewrite("mp-pico2", "uf2", good)
        self.run_assemble(pico2=True)
        self.rewrite("mp-pico2", "uf2", good + self.uf2_block(last + 256))
        with self.assertRaisesRegex(rf.Failed, "mp-pico2: firmware.uf2 writes past 0x10350000, into the filesystem"):
            self.run_assemble(pico2=True)


class VersionTag(unittest.TestCase):
    """An image that prints a commit hash instead of a version must not pass."""

    def elf(self, body):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        f = Path(d) / "elf.elf"
        f.write_bytes(body)
        return f

    def test_the_tag_in_the_image_passes(self):
        rf.check_version_tag("v1.30.0-preview.160.gb70ae1aca6", self.elf(b"\0MicroPython v1.30.0-preview.160.gb70ae1aca6 on \0"), "x")

    def test_a_build_that_recorded_no_version_fails(self):
        with self.assertRaisesRegex(rf.Failed, "no version"):
            rf.check_version_tag(None, self.elf(b"MicroPython 2818d7fb1d-dirty"), "x")

    def test_an_image_with_a_commit_instead_fails(self):
        with self.assertRaisesRegex(rf.Failed, "does not contain"):
            rf.check_version_tag("v1.30.0-preview.160.gb70ae1aca6", self.elf(b"MicroPython 2818d7fb1d-dirty on"), "x")


class FrozenLibraries(unittest.TestCase):
    """A CircuitPython image without asyncio and adafruit_ticks must not pass."""

    LIBS = ["Adafruit_CircuitPython_asyncio 3.1.1", "Adafruit_CircuitPython_Ticks 1.1.7"]

    def elf(self, body):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        f = Path(d) / "elf.elf"
        f.write_bytes(body)
        return f

    def test_an_image_with_both_passes(self):
        rf.check_frozen_libraries(self.LIBS, self.elf(b"..asyncio/core.py..adafruit_ticks.py.."), "x")

    def test_a_record_with_no_libraries_fails(self):
        for libs in (None, [], self.LIBS[:1], self.LIBS[1:]):
            with self.assertRaisesRegex(rf.Failed, "names no frozen"):
                rf.check_frozen_libraries(libs, self.elf(b"asyncio/core.py adafruit_ticks.py"), "x")

    def test_an_image_without_the_files_fails(self):
        for body in (b"adafruit_ticks.py", b"asyncio/core.py", b""):
            with self.assertRaisesRegex(rf.Failed, "does not contain"):
                rf.check_frozen_libraries(self.LIBS, self.elf(body), "x")


class CircuitpythonVersionTag(unittest.TestCase):
    """A CircuitPython image prints "<version> on <date>"; a -dirty one must not pass for a clean record."""

    def elf(self, body):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        f = Path(d) / "elf.elf"
        f.write_bytes(body)
        return f

    def test_the_clean_version_in_the_banner_passes(self):
        rf.check_version_tag("11.0.0-alpha.1", self.elf(b"\0Adafruit CircuitPython 11.0.0-alpha.1 on 2026-10-21\0"), "x", b" on ")

    def test_an_image_that_printed_dirty_fails(self):
        with self.assertRaisesRegex(rf.Failed, "does not contain"):
            rf.check_version_tag("11.0.0-alpha.1", self.elf(b"Adafruit CircuitPython 11.0.0-alpha.1-dirty on 2026-10-21"), "x", b" on ")

    def test_a_build_that_recorded_no_version_fails(self):
        with self.assertRaisesRegex(rf.Failed, "no version"):
            rf.check_version_tag(None, self.elf(b"CircuitPython 11.0.0-alpha.1 on"), "x", b" on ")


class DraftRelease(unittest.TestCase):
    """Check firmware versions and write release notes."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        indir = self.root / "in"
        indir.mkdir()
        fake_set(indir)
        self.doc = rf.assemble(indir, self.root / "out", False, "firmware-0.9.1rc15", "https://run")

    def test_previews_require_a_prerelease_tag(self):
        for version in ("1.0.1rc1", "0.9.1rc15", "0.9.1.dev3", "1.0.0a1", "1.0.0b2", "1.0.0rc1.dev2"):
            with self.subTest(version=version):
                tag = f"firmware-{version}"
                rf.check_draft_tag(dict(self.doc, tag=tag))
                self.assertEqual(rf.parse_firmware_tag(tag), (version, True))
        with self.assertRaisesRegex(rf.Failed, "preview pins"):
            rf.check_draft_tag(dict(self.doc, tag="firmware-1.0.0"))

    def test_date_tags_and_legacy_tags_parse_and_check_draft(self):
        for tag, version in (("firmware-2026.01.05", "2026.01.05"), ("firmware-2026.12.26", "2026.12.26"),
                             ("firmware-2026.12.26.2", "2026.12.26.2"), ("firmware-2026.12.26.10", "2026.12.26.10")):
            with self.subTest(tag=tag):
                self.assertIsNotNone(rf.FINAL_TAG.fullmatch(tag))
                self.assertEqual(rf.parse_firmware_tag(tag), (version, False))
                rf.check_draft_tag(dict(self.doc, tag=tag, prerelease=True))
                rf.check_draft_tag(dict(self.doc, tag=tag, prerelease=False, preview=False))
        self.assertIsNone(rf.FINAL_TAG.fullmatch("firmware-0.10.0rc19"))
        self.assertEqual(rf.parse_firmware_tag("firmware-0.10.0rc19"), ("0.10.0rc19", True))
        text = rf.notes(dict(self.doc, tag="firmware-2026.12.26", version="2026.12.26"),
                        dict(self.doc, tag="firmware-0.10.0rc19"))
        self.assertIn("OmniPython firmware 2026.12.26", text)
        self.assertIn("Built on preview interpreters", text)
        self.assertIn("mcuctl counts this set as a preview", text)
        self.assertNotIn("is a pre-release", text)

    def test_bad_tags_are_refused_in_assemble_and_notes(self):
        self.doc.update(preview=False, preview_reasons=[])
        rf.check_draft_tag(dict(self.doc, tag="firmware-1.0.0"))
        for tag in ("", "staged-1", "v1.30.0-20261101", "1.0.0", "firmware-v1.0.0",
                    "firmware-1.0", "firmware-1.0.0-20261101", "firmware-1.0.0rc", "firmware-1.0.0.dev",
                    "firmware-2026.1.5", "firmware-2026.12.26.0", "firmware-2026.12.26.1",
                    "firmware-2026.12.26.02", "firmware-2026.13.01", "firmware-2026.12.26rc1"):
            with self.subTest(tag=tag):
                self.assertIsNone(rf.FINAL_TAG.fullmatch(tag))
                with self.assertRaisesRegex(rf.Failed, "must be firmware-YYYY.MM.DD"):
                    rf.check_draft_tag(dict(self.doc, tag=tag))
                with self.assertRaisesRegex(rf.Failed, "must be firmware-YYYY.MM.DD"):
                    rf.assemble(self.root / "in", self.root / "bad", False, tag, "")
                self.assertFalse((self.root / "bad").exists())
        with self.assertRaisesRegex(rf.Failed, "calendar date"):
            rf.parse_firmware_tag("firmware-2026.02.30")

    def test_notes_map_each_staged_stem_to_the_new_one(self):
        text = rf.notes(self.doc, dict(self.doc, tag="staged-20261001"))
        self.assertIn("### Firmware file names", text)
        self.assertIn("| `omnipython-mp-esp32_generic_s3-lcd_7` | `omnipython-0.9.1rc15-waveshare_esp32_s3_touch_lcd_7` |", text)
        self.assertIn("| `omnipython-cp-waveshare_esp32s3_touch_lcd_7` | `omnipython-0.9.1rc15-cp-waveshare_esp32s3_touch_lcd_7` |", text)
        rows = [line for line in text.splitlines() if line.startswith("| `omnipython-")]
        self.assertEqual(len(rows), len(self.doc["builds"]))
        for row, build in zip(rows, self.doc["builds"]):
            new_stem = row.split("`")[3]
            self.assertTrue(all(f["name"].startswith(new_stem + ".") for f in build["files"]))

    def test_notes_omit_the_names_table_without_a_staged_set(self):
        for tag in ("firmware-0.10.0rc1", None):
            with self.subTest(tag=tag):
                previous = dict(self.doc, tag=tag) if tag else None
                text = rf.notes(self.doc, previous)
                self.assertNotIn("### Firmware file names", text)
                self.assertIn("Each build also ships its `.elf` and `.map`", text)
                self.assertIn("gh attestation verify", text)

    def test_the_notes_warn_name_every_board_and_say_how_to_verify(self):
        text = rf.notes(self.doc)
        self.assertIn("Built on preview interpreters", text)
        self.assertIn("### What's inside", text)
        lock = rf.pinfile.read(rf.REPO)
        for label, ver in (
            ("OmniPython", lock["omnipython-lib"].tag.lstrip("v")),
            ("MicroPython", "v1.30.0-preview"),
            ("CircuitPython", "11.0.0-alpha.1"),
            ("LVGL (omnipython-lvgl)", lock["omnipython-lvgl"].tag.lstrip("v")),
            ("audiodsp", lock["audiodsp"].tag.lstrip("v")),
            ("pygraphics", lock["pygraphics"].tag.lstrip("v")),
        ):
            self.assertIn(f"| {label} | {ver} |", text)
        self.assertLess(text.index("### What's inside"), text.index("| Board | Interpreter |"))
        self.assertIn("settings.toml", text)
        self.assertIn("gh attestation verify", text)
        for b in self.doc["builds"]:
            self.assertIn(b["label"], text)
        self.assertIn("esptool --chip esp32p4 write-flash 0x2000 omnipython-0.9.1rc15-esp32_generic_p4-c6_wifi.bin", text)
        self.assertIn("--chip esp32s3 write-flash 0x0 ", text)
        self.assertIn("BOOTSEL drive", text)

    def test_the_notes_give_the_giga_three_dfu_commands_wifi_first_firmware0_last(self):
        text = rf.notes(self.doc)
        stem = "omnipython-0.9.1rc15-arduino_giga_display_shield"
        wifi = f"dfu-util -a 1 -d 2341:0366 -s 0x90F00000 -D {stem}.firmware1-at-0x90F00000.bin"
        romfs = f"dfu-util -a 1 -d 2341:0366 -s 0x90B00000 -D {stem}.romfs-at-0x90B00000.img"
        main = f"dfu-util -a 0 -d 2341:0366 -s 0x08040000:leave -D {stem}.firmware0-at-0x08040000.bin"
        self.assertIn(wifi + "`, then `" + romfs + "`, then `" + main, text)
        self.assertIn("romfs-files", text)
        self.assertIn("flash-a-board.md#stm32-arduino-giga-r1-wifi", text)

    def test_the_notes_give_the_audio_kit_one_merged_image_to_flash(self):
        text = rf.notes(self.doc)
        row = next(line for line in text.splitlines() if line.startswith("| Ai-Thinker ESP32-Audio-Kit"))
        self.assertIn("esptool --chip esp32 write-flash 0x1000 ", row)
        self.assertNotIn("romfs.img", row)
        self.assertNotIn("`None`", row)
        self.assertIn("Use the merged MicroPython ESP32 image for updates", text)

    def test_the_notes_give_each_micropython_board_its_filesystem(self):
        text = rf.notes(self.doc)
        self.assertIn("| ESP32-S3-Touch-LCD-7 | MicroPython v1.30.0-preview | ", text)
        self.assertIn(" | 2,304 KB at 0x5c0000 |", text)
        self.assertIn(" | 22,784 KB at 0x9c0000 |", text)
        self.assertNotIn("This release moves the filesystem", text)

    def test_the_first_release_with_generic_devkit_firmware_explains_the_switch(self):
        generic = next(b for b in self.doc["builds"] if b["id"] == "mp-p4-c6")
        previous = dict(self.doc, builds=[*self.doc["builds"], dict(generic, id="mp-p4-devkit")])
        text = rf.notes(self.doc, previous)
        for detail in ("dedicated MicroPython image is retired", "esp32_generic_p4-c6_wifi",
                       "H2 switches from TinyUSB CDC to USB Serial/JTAG",
                       "stack drops from 32 to 16 KiB", "**USB TO UART** (H1)",
                       "usb_mode=2", "task_stack_kb=32", "commit()", "machine.reset()",
                       "DEV-KIT board config's `sdcard()`", "drive strength 1 and GPIO45",
                       "Reapply these keys through H1 after a flash that clears NVS"):
            self.assertIn(detail, text)
        self.assertNotIn("sdmmc_power_pin", text)
        self.assertNotIn("sdmmc_drive", text)
        self.assertNotIn("dedicated MicroPython image is retired", rf.notes(self.doc, self.doc))
        self.assertNotIn("dedicated MicroPython image is retired", rf.notes(previous, previous))
        self.assertNotIn("dedicated MicroPython image is retired", rf.notes(self.doc))

    def test_a_release_that_moves_a_filesystem_says_which_board(self):
        previous = json.loads(json.dumps(self.doc))
        previous["tag"] = "v1.30.0-20261101"
        self.assertNotIn("moves the filesystem", rf.notes(self.doc, previous))
        lcd7 = next(b for b in previous["builds"] if b["id"] == "mp-s3-lcd7")
        lcd7.update(fs_offset="0x5a0000", fs_bytes=2432 * 1024)
        text = rf.notes(self.doc, previous)
        self.assertIn("**This release moves the filesystem** on the boards below. Updating one from v1.30.0-20261101", text)
        self.assertIn("- ESP32-S3-Touch-LCD-7, MicroPython: 2,304 KB at 0x5c0000, was 2,432 KB at 0x5a0000", text)
        self.assertNotIn("- ESP32-S3 with octal PSRAM", text)

    def test_the_notes_without_a_previous_set_say_they_cannot_say_what_moved(self):
        text = rf.notes(self.doc)
        self.assertIn("**Nothing to compare with.**", text)
        self.assertIn("copy its files off first", text)
        self.assertIn("Filesystem column", text)
        previous = json.loads(json.dumps(self.doc))
        previous["tag"] = "v1.30.0-20261101"
        self.assertNotIn("Nothing to compare with", rf.notes(self.doc, previous))

    def test_the_previous_set_is_the_newest_published_one_else_the_newest_draft(self):
        def rel(tag, draft, manifest=True):
            return {"id": len(tag), "tag_name": tag, "draft": draft,
                    "assets": [{"id": 7, "name": "firmware.json" if manifest else "x.bin"}]}
        drafts = [rel("staged-b", True), rel("staged-a", True)]
        self.assertEqual(rf.pick_previous(drafts)["tag_name"], "staged-b")
        mixed = [rel("staged-c", True), rel("staged-20261101", False), rel("v1.29.0-20260901", False)]
        self.assertEqual(rf.pick_previous(mixed)["tag_name"], "staged-20261101")
        self.assertIsNone(rf.pick_previous([rel("junk", False, manifest=False)]))
        self.assertIsNone(rf.pick_previous([]))

    def test_the_command_reads_the_previous_set(self):
        j = self.root / "out" / "firmware.json"
        previous = json.loads(j.read_text())
        previous["tag"] = "staged-20261001"
        for key in ("version", "prerelease"):
            previous.pop(key)
        next(b for b in previous["builds"] if b["id"] == "mp-p4-panel")["fs_bytes"] = 1
        p = self.root / "previous.json"
        p.write_text(json.dumps(previous))
        out = self.root / "notes.md"
        self.assertEqual(rf.main(["notes", str(j), "--previous", str(p), "--out", str(out)]), 0)
        text = out.read_text()
        self.assertIn("### Firmware file names", text)
        self.assertIn("- ESP32-P4 before revision 3 with C6 Wi-Fi, 32 MB flash (Waveshare ESP32-P4-WIFI6-Touch-LCD-4B), MicroPython: 22,784 KB at 0x9c0000, was 0 KB at 0x9c0000",
                      text)

    def test_a_set_on_final_pins_has_no_preview_banner(self):
        self.doc.update(preview=False, preview_reasons=[], tag="firmware-1.0.0", version="1.0.0", prerelease=False)
        self.assertNotIn("Built on preview interpreters", rf.notes(self.doc))

    def test_the_command_refuses_a_bad_tag_and_writes_notes_for_a_good_one(self):
        j = self.root / "out" / "firmware.json"
        out = self.root / "notes.md"
        self.assertEqual(rf.main(["notes", str(j), "--out", str(out)]), 0)
        self.assertIn("OmniPython firmware 0.9.1rc15", out.read_text())
        bad = json.loads(j.read_text())
        bad["tag"] = "v1.30.0-20261020"
        j.write_text(json.dumps(bad))
        out.unlink()
        self.assertEqual(rf.main(["notes", str(j), "--out", str(out)]), 1)
        self.assertFalse(out.exists())


class SetName(unittest.TestCase):
    """UTC date naming: zero padding, .2/.3 collisions and taken-name sources."""

    def test_pick_name_pads_and_increments(self):
        self.assertEqual(rf.pick_name(datetime.date(2026, 1, 5), []), "2026.01.05")
        self.assertEqual(rf.pick_name("2026-01-05", ["2026.01.05"]), "2026.01.05.2")
        self.assertEqual(rf.pick_name("2026.12.26", ["firmware-2026.12.26", "2026.12.26.2"]), "2026.12.26.3")
        self.assertEqual(rf.pick_name("2026-12-26", ["2026.12.25"]), "2026.12.26")
        cst = datetime.timezone(datetime.timedelta(hours=-6))
        self.assertEqual(rf.pick_name(datetime.datetime(2026, 12, 25, 23, 30, tzinfo=cst), []), "2026.12.26")
        for bad in ("2026-1-5", "2026-02-30", "yesterday"):
            with self.assertRaises(rf.Failed):
                rf.pick_name(bad, [])

    def test_taken_names_reads_tags_releases_drafts_and_nightly(self):
        tags = [{"ref": "refs/tags/firmware-2026.12.26"}]
        releases = [{"tag_name": "firmware-2026.12.26.2", "draft": True},
                    {"tag_name": "nightly", "draft": False}, {"tag_name": "pngio-v1.0.0"}]
        taken = rf.taken_names(tags, releases, nightly={"version": "2026.12.26.3"})
        self.assertEqual(taken, {"2026.12.26", "2026.12.26.2", "2026.12.26.3"})
        self.assertEqual(rf.pick_name("2026-12-26", taken), "2026.12.26.4")

    def test_name_cli_offline_taken_env_and_github(self):
        def run_name(*argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = rf.main(["name", *argv])
            return rc, buf.getvalue().strip()

        self.assertEqual(run_name("--date", "2026-01-05", "--offline"), (0, "2026.01.05"))
        self.assertEqual(run_name("--date", "2026-12-26", "--taken", "2026.12.26,2026.12.26.2"), (0, "2026.12.26.3"))
        with mock.patch.dict(os.environ, {"FIRMWARE_DATE": "2026-03-04"}):
            self.assertEqual(run_name("--offline"), (0, "2026.03.04"))
        responses = {
            "repos/PyDevices/omnipython-builds/git/matching-refs/tags/firmware-2026.12.26": [
                {"ref": "refs/tags/firmware-2026.12.26"}],
            "repos/PyDevices/omnipython-builds/releases?per_page=100": [
                {"tag_name": "firmware-2026.12.26.2", "draft": True},
                {"tag_name": "nightly", "assets": [{"id": 99, "name": "nightly-firmware.json"}]}],
            "repos/PyDevices/omnipython-builds/releases/assets/99": {"version": "2026.12.26.3"},
        }
        with mock.patch.object(rf, "_gh_json", side_effect=lambda path, **_: responses[path]):
            self.assertEqual(run_name("--date", "2026-12-26"), (0, "2026.12.26.4"))


class Rename(unittest.TestCase):
    """Promoting an assembled set renames files and manifest without changing bytes."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp())
        (cls.base / "cells").mkdir()
        fake_set(cls.base / "cells")
        cls.src = cls.base / "src"
        cls.doc = rf.assemble(cls.base / "cells", cls.src, False, "firmware-0.10.0rc20", "https://run")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base)

    def copy_src(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(self.src, tmp / "in")
        return tmp, tmp / "in"

    def test_rename_preserves_hashes_updates_names_and_notes(self):
        tmp, src = self.copy_src()
        (src / "DEPENDENCIES.lock").write_text("# lock\n")
        (src / "lib-lock.json").write_text("{}\n")
        raw = json.loads((src / "firmware.json").read_text())
        raw.pop("omnipython", None)  # older pre-omnipython-field manifest
        (src / "firmware.json").write_text(json.dumps(raw))
        dst = tmp / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rf.main(["rename", str(src), str(dst), "--tag", "firmware-2026.12.26"]), 0)
        doc = json.loads((dst / "firmware.json").read_text())
        self.assertEqual((doc["tag"], doc["version"], doc["renamed_from"], doc["prerelease"]),
                         ("firmware-2026.12.26", "2026.12.26", "firmware-0.10.0rc20", True))
        self.assertEqual(doc["omnipython"], rf.pinfile.read(rf.REPO)["omnipython-lib"].tag.lstrip("v"))
        self.assertTrue((dst / "DEPENDENCIES.lock").is_file() and (dst / "lib-lock.json").is_file())
        for old_b, new_b in zip(self.doc["builds"], doc["builds"]):
            for old_f, new_f in zip(old_b["files"], new_b["files"]):
                self.assertEqual(new_f["name"], "omnipython-2026.12.26-" + old_f["name"].removeprefix("omnipython-0.10.0rc20-"))
                self.assertEqual((new_f["size"], new_f["sha256"]), (old_f["size"], old_f["sha256"]))
                self.assertEqual(rf.sha256(dst / new_f["name"]), old_f["sha256"])
        rf.check_draft_tag(doc)
        text = rf.notes(doc)
        for want in ("Renamed from `firmware-0.10.0rc20`", "sha256", "### What's inside"):
            self.assertIn(want, text)

    def test_rename_from_nightly_and_final_pins(self):
        tmp, src = self.copy_src()
        (src / "firmware.json").rename(src / "nightly-firmware.json")
        dst = tmp / "out"
        doc = rf.rename(src, dst, "firmware-2026.12.26.2")
        self.assertTrue((dst / "firmware.json").is_file() and not (dst / "nightly-firmware.json").exists())
        self.assertEqual((doc["tag"], doc["version"]), ("firmware-2026.12.26.2", "2026.12.26.2"))
        raw = json.loads((src / "nightly-firmware.json").read_text())
        raw.update(preview=False, preview_reasons=[], prerelease=True)
        (src / "nightly-firmware.json").write_text(json.dumps(raw))
        final_doc = rf.rename(src, tmp / "final", "firmware-2026.12.26")
        self.assertEqual((final_doc["preview"], final_doc["prerelease"]), (False, False))

    def test_rename_final_keeps_the_reasons_but_not_the_preview_flag(self):
        tmp, src = self.copy_src()
        doc = rf.rename(src, tmp / "final", "firmware-2026.12.28", final=True)
        self.assertEqual((doc["preview"], doc["prerelease"]), (False, False))
        self.assertTrue(doc["preview_reasons"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rf.main(["rename", str(src), str(tmp / "cli"), "--tag", "firmware-2026.12.28", "--final"]), 0)
        self.assertFalse(json.loads((tmp / "cli" / "firmware.json").read_text())["preview"])

    def test_rename_refuses_changed_byte_missing_file_and_non_date_tag(self):
        tmp, src = self.copy_src()
        first = src / self.doc["builds"][0]["files"][0]["name"]
        data = bytearray(first.read_bytes())
        data[0] ^= 0xFF
        first.write_bytes(data)
        for pattern in ("sha256", "is missing"):
            dst = tmp / pattern.replace(" ", "_")
            with self.assertRaisesRegex(rf.Failed, pattern):
                rf.rename(src, dst, "firmware-2026.12.26")
            self.assertFalse(dst.exists())
            first.unlink(missing_ok=True)
        for bad in ("firmware-0.10.0rc21", "firmware-1.0.0", "staged-20261226", "firmware-2026.02.30"):
            with self.subTest(tag=bad):
                with self.assertRaises(rf.Failed):
                    rf.rename(self.src, tmp / ("bad-" + bad), bad)
                self.assertFalse((tmp / ("bad-" + bad)).exists())


if __name__ == "__main__":
    unittest.main()
