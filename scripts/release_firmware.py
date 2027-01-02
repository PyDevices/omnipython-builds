#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The firmware set: which boards, how each is built, and the checks on the result.

.github/workflows/release-firmware.yml calls this; every step also runs by hand
on Linux or WSL.

    release_firmware.py matrix [--pico2]
        Print the build matrix as JSON for the workflow: one row per cell.
        The Pico 2's row is left out unless --pico2 is given.

    release_firmware.py build <cell> <out-dir>
        Build one cell with build_mp.py and put its files, a sha256 of each and
        a cell.json in <out-dir>/<cell>/. LVGL (omnipython-lvgl) comes in at
        the commit DEPENDENCIES.lock pins, for MicroPython and CircuitPython alike.

    release_firmware.py name [--date YYYY-MM-DD] [--repo OWNER/REPO]
                             [--taken NAME,...] [--offline]
        Print the UTC date name for a set: YYYY.MM.DD, with .2, .3... if a
        firmware-<name> tag, release/draft or the nightly manifest already
        uses it.

    release_firmware.py tag <version>
        Print the firmware tag for a set name such as 2026.12.26 or 2026.12.26.2.

    release_firmware.py assemble <in-dir> <out-dir> --tag TAG [--pico2]
                                 [--run-url URL] [--final | --prerelease]
        Check every cell in <in-dir> (one directory per cell, as `build`
        wrote them), name the files for the set and write firmware.json
        beside them in <out-dir>. Exits 1 if any check fails. It never
        uploads or publishes anything.

    Choose the status when drafting. Use --prerelease to mark a set built on
    final interpreters as a pre-release, or --final to release a set built on
    preview interpreters as a final.

    release_firmware.py rename <in-dir> <out-dir> --tag TAG [--final | --prerelease]
        Check every file in an assembled set (<in-dir>, holding firmware.json
        or nightly-firmware.json) against its recorded size and sha256, rename
        its files to TAG's date name and write firmware.json beside them in
        <out-dir>. Exits 1 if any check fails or TAG is not a date tag. With --final
        (also on assemble), a set built on preview interpreters is a final,
        not a pre-release: firmware.json says preview false and keeps the
        reasons as a note.

    release_firmware.py notes <firmware.json> [--previous FILE] [--out FILE]
        Check that the set's tag may go on a draft Release and write the
        Release's notes (to FILE, or stdout). A set built from preview pins
        is drafted as a pre-release. With --previous, the firmware.json of the
        set to compare with, the notes name every board whose
        filesystem this set moves. This is what the workflow's draft step runs.

    release_firmware.py previous <releases.json>
        From the API's release list, print "<firmware.json asset id> <tag>" of
        the set to compare with: the newest published one, else the newest
        draft. Prints nothing when there is none.

    release_firmware.py cells
        List the cells.

The checks in `assemble` are the ones a download would trip over: each file is
the one the build wrote (sha256), none is empty or past its flash, a flash
image starts like one and carries the app image the build also produced, a UF2
is whole blocks, no module was built from a dirty tree, every cell the run
should have built is there, and each MicroPython board's filesystem is where
its cell keeps it.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
from build import esp32_product_board, stm32_product_board  # noqa: E402
import pins as pinfile  # noqa: E402
import rp2_uf2  # noqa: E402

MB = 1024 * 1024

# A cell is one file set for one board. `chip` and `flash` are what the flash
# image is written with: `offset` is the flash address of the merged image's
# first byte (MicroPython's image starts at its bootloader: 0x1000 on the ESP32,
# 0x2000 on the C5, P4 and S31, 0 on the S3; CircuitPython's is padded from 0). The bootloader itself is at BOOTLOADER.
# `deps` names the cache the workflow keeps its toolchains in. An stm32 cell
# also has `base`, where the chip's flash starts: `offset` is an address there,
# and the Wi-Fi firmware goes to WIFI_OFFSET in the QSPI flash.
#
# `fs` is the filesystem a MicroPython board keeps from one release to the next,
# the end of its flash, which build_mp.py builds beside (--keep-fs). An image
# that outgrows the flash left to it fails its build instead of shipping a
# filesystem that moved: a board that updated to that would come up with an
# empty one. Changing `fs` moves the filesystem on that board, so it is done on
# purpose, and the notes of the release that ships it say so (`notes --previous`).
# A cell with `autosize=True` and no `fs` lets build_mp.py grow the app slot to
# the image instead (on rp2, the firmware's part of the flash), so the filesystem is whatever flash is left: it can move
# with any release, and the notes say so whenever it does. A cell with
# `board_table=True` builds with --no-autosize, in the partition table its board
# variant names: an image that outgrows the app slot there fails its build, and the
# filesystem stays where that table puts it.
# ESP32 cells with `romfs=True` split the app's space with their Python ROMFS. A chip
# with no PSRAM keeps its Python frozen: a frozen module's tables stay in flash, and one
# imported from ROMFS builds them in RAM.
#
# A cell's files are named for its board folder and variant. Use `stem` to
# distinguish cells that build the same board and variant with different flash.

# Every MicroPython ESP32 cell with 16 MB of flash or more builds FULL: "all" and the opt-in
# modules beside it. Each one builds as nothing on a chip it can't run on: btclassic is for the
# ESP32 and the S31, openthread for the S31, tflite and vision for the S3 and the P4 (tflite on
# the S31 too). The rows spell it out, since scripts/ci_scope.py reads them as literals.
FULL = "all,btclassic,openthread,tflite,vision,picotts,pdwidgets"

CELLS = [
    # Generic images use the upstream silicon and companion-radio selectors.
    # Keep the filesystem address shared by the 16 MB P4 release images.
    dict(id="mp-p4", label="ESP32_GENERIC_P4", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_P4", variant=None, flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="6400K", romfs=True),
    dict(id="mp-p4-c5", label="ESP32_GENERIC_P4-C5_WIFI", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_P4", variant="C5_WIFI", flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="6400K", romfs=True),
    # The ESP32-P4X-EYE and the Waveshare P4 WIFI6 DEV-KIT use this image with their board configs.
    dict(id="mp-p4-c6", label="ESP32_GENERIC_P4-C6_WIFI", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_P4", variant="C6_WIFI", flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="6400K", romfs=True,
         id_aliases=["mp-p4-eye", "mp-p4-devkit"], asset_aliases=["espressif_esp32_p4x_eye", "esp32_generic_p4-p4x_eye",
                        "waveshare_esp32_p4_wifi6_dev_kit", "esp32_generic_p4-wifi6_dev_kit_h2"]),
    dict(id="mp-p4-pre-rev3", label="ESP32_GENERIC_P4-PRE_REV3",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_P4", variant="PRE_REV3",
         flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="6400K", romfs=True),
    dict(id="mp-p4-pre-rev3-c5", label="ESP32_GENERIC_P4-PRE_REV3_C5_WIFI",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_P4", variant="PRE_REV3_C5_WIFI",
         flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="6400K", romfs=True),
    # A P4 before chip revision 3: the bootloader refuses a revision 3 image on it, and a revision 3
    # chip refuses this one.
    dict(id="mp-p4-panel", label="ESP32-P4 before revision 3 with C6 Wi-Fi, 32 MB flash (Waveshare ESP32-P4-WIFI6-Touch-LCD-4B)", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_P4", variant="PRE_REV3_C6_WIFI", flash="32MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32p4", offset=0x2000, kind="esp32", deps="idf", fs="22784K", romfs=True,
         asset_aliases=["waveshare_esp32_p4_wifi6_touch_lcd_4b_pre_rev3"]),
    # The ESP32-S31 builds on ESP-IDF 6.1, from a tree of its own (see build_mp.py).
    dict(id="mp-s31-box", label="ESP32-S31-Touch-LCD-4.3C", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_S31", variant="LCD_4_3C", flash="16MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32s31", offset=0x2000, kind="esp32", deps="idf6", fs="8128K", romfs=True),
    dict(id="mp-s31-zero", label="ESP32-S31-Zero", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_S31", variant="ZERO", flash="32MB", modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets",
         chip="esp32s31", offset=0x2000, kind="esp32", deps="idf6", fs="24512K", romfs=True),
    dict(id="mp-s3-lcd7", label="ESP32-S3-Touch-LCD-7", interpreter="micropython", port="esp32",
         board="ESP32_GENERIC_S3", variant="LCD_7", flash="8MB", modules="all",
         chip="esp32s3", offset=0, kind="esp32", deps="idf", fs="2304K", romfs=True),
    # The generic S3 images, for the boards that have no cell of their own. Each is a plain
    # upstream board with our S3 settings and no board variant of its own.
    # Octal PSRAM, 16 MB flash: Qualia ESP32-S3, LilyGO T-Embed S3 and other S3 boards.
    dict(id="mp-s3-octal", label="ESP32-S3 with octal PSRAM (Qualia ESP32-S3, T-Display-S3, T-Embed S3, T-HMI, T-RGB, T-Watch S3)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_S3", variant="SPIRAM_OCT", flash="16MB",
         modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets", chip="esp32s3", offset=0, kind="esp32", deps="idf", fs="7552K", romfs=True,
         id_aliases=["mp-s3-tembed"], asset_aliases=["lilygo_t_embed_s3", "esp32_generic_s3-t_embed"]),
    # Quad PSRAM (or none found), 16 MB flash. The octal image finds no PSRAM on these, and the
    # FeatherS3 boot-loops on it.
    dict(id="mp-s3-16mb", label="ESP32-S3 with quad PSRAM, 16 MB flash (WT32-SC01 Plus, Unexpected Maker FeatherS3)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_S3", variant=None, flash="16MB",
         modules="all,btclassic,openthread,tflite,vision,picotts,pdwidgets", chip="esp32s3", offset=0, kind="esp32", deps="idf", fs="7552K", romfs=True,
         stem="esp32_generic_s3-16mb"),
    # Quad PSRAM (or none found), 8 MB flash: the Adafruit QT Py ESP32-S3 that has PSRAM (2 MB) and
    # the other 8 MB quad-PSRAM boards. An image written with an 8 MB header also runs on a board
    # with 16 MB or more, keeping the rest of its flash unused, but a 16 MB image won't boot on an
    # 8 MB board.
    dict(id="mp-s3", label="ESP32-S3 with quad PSRAM, 8 MB flash (QT Py ESP32-S3 with PSRAM, most 8 MB S3 boards)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_S3", variant=None, flash="8MB",
         modules="all", chip="esp32s3", offset=0, kind="esp32", deps="idf", fs="2304K", romfs=True),
    # No PSRAM, 8 MB flash: an S3 board with only its internal RAM, such as the Adafruit QT Py
    # ESP32-S3 with no PSRAM. Our S3 builds put the TLS library in PSRAM, so this one is the
    # NO_PSRAM variant, which keeps it in internal RAM and Wi-Fi joins a WPA2 network. "all" is
    # left out because LVGL, the camera, the H.264 encoder and the audio instruments want
    # megabytes of heap, and the audio modules take about 8 KB of the heap at boot and more
    # at import. This set is C modules that run from flash and take no heap to import (pygraphics
    # takes 48 bytes), which is what runs in a few hundred KB.
    # Keep Python frozen to save RAM and publish its module files for app image builders.
    dict(id="mp-s3-8mb", label="ESP32-S3 with no PSRAM, 8 MB flash (QT Py ESP32-S3 with no PSRAM)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_S3", variant="NO_PSRAM", flash="8MB",
         modules="omnipython,displayif,pygraphics,pngio,palettes,ttfio,icons,svgio,mdns,jpegio,gifio,ulab",
         chip="esp32s3", offset=0, kind="esp32", deps="idf", autosize=True, frozen_files=True),
    # Octal PSRAM, 8 MB flash: the XIAO ESP32-S3 (and Sense) and Waveshare Touch-LCD-4.3.
    # The 8 MB quad image finds no octal PSRAM, which leaves Home about 56 KB of heap.
    dict(id="mp-s3-octal-8mb", label="ESP32-S3 with octal PSRAM, 8 MB flash (Seeed Studio XIAO ESP32-S3, Waveshare ESP32-S3-Touch-LCD-4.3)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC_S3", variant="SPIRAM_OCT", flash="8MB",
         modules="all", chip="esp32s3", offset=0, kind="esp32", deps="idf", fs="2304K", romfs=True,
         stem="esp32_generic_s3-spiram_oct-8mb", id_aliases=["mp-s3-lcd43"], asset_aliases=["waveshare_esp32_s3_touch_lcd_4_3", "esp32_generic_s3-lcd_4_3"]),
    dict(id="mp-xiao-c5", label="Seeed Studio XIAO ESP32-C5", interpreter="micropython", port="esp32",
         board="SEEED_XIAO_ESP32C5", variant=None, flash="8MB", modules="all",
         chip="esp32c5", offset=0x2000, kind="esp32", deps="idf", fs="2240K", romfs=True),
    dict(id="mp-esp32-spiram-8mb", label="ESP32 with PSRAM, 8 MB flash (Adafruit QT Py ESP32 Pico, Feather ESP32 V2)",
         interpreter="micropython", port="esp32", board="ESP32_GENERIC", variant="SPIRAM_8MB", flash="8MB",
         modules="all,btclassic", chip="esp32", offset=0x1000, kind="esp32", deps="idf", fs="1984K", romfs=True,
         stem="esp32_generic-spiram-8mb", id_aliases=["mp-esp32-pico"], asset_aliases=["adafruit_qtpy_esp32_pico", "esp32_generic-qtpy_pico"]),
    # The app and Python ROMFS share the space before the kit's 152 KB filesystem.
    # The module list and AUDIODSP_MODULES carry what Bluetooth Receiver uses.
    # ttfio and icons stay out to save room: applibs draws its controls with LVGL's symbols without them.
    dict(id="mp-esp32-audiokit", label="Ai-Thinker ESP32-Audio-Kit (ESP32-A1S)", interpreter="micropython",
         port="esp32", board="ESP32_GENERIC", variant="AUDIO_KIT", flash="4MB",
         modules="omnipython,lvgl,btclassic,audioif,audiodsp,jpegio,gifio",
         chip="esp32", offset=0x1000, kind="esp32", deps="idf", fs="152K", romfs=True),
    dict(id="cp-p4-devkit", label="ESP32-P4-WIFI6-DEV-KIT", interpreter="circuitpython", port="espressif",
         board="waveshare_esp32p4_wifi6_dev_kit", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,pixelops,jpegio,cameraio,castio,h264enc,usbhost,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32p4", offset=0, kind="espressif", deps="cp-esp"),
    # A P4 before chip revision 3, as for mp-p4-panel: the revision 3 image faults in its bootloader
    # there. The board's own definition uses the first 16 MB of its 32 MB flash.
    dict(id="cp-p4-panel", label="ESP32-P4-WIFI6-Touch-LCD-4B (P4 before revision 3)", interpreter="circuitpython",
         port="espressif", board="waveshare_esp32p4_wifi6_touch_lcd_4b", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,pixelops,jpegio,cameraio,castio,h264enc,usbhost,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32p4", offset=0, kind="espressif", deps="cp-esp"),
    dict(id="cp-s3-lcd7", label="ESP32-S3-Touch-LCD-7", interpreter="circuitpython", port="espressif",
         board="waveshare_esp32s3_touch_lcd_7", variant=None, flash="8MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    dict(id="cp-s3-lcd43", label="ESP32-S3-Touch-LCD-4.3", interpreter="circuitpython", port="espressif",
         board="waveshare_esp32s3_touch_lcd_43", variant=None, flash="8MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    # The Adafruit Qualia ESP32-S3 for RGB666 displays: 16 MB flash, 8 MB octal PSRAM, with one 6 MB
    # app slot so LVGL fits (CircuitPython's own board has 2 MB ones).
    dict(id="cp-s3-qualia", label="Adafruit Qualia ESP32-S3 RGB666", interpreter="circuitpython", port="espressif",
         board="adafruit_qualia_s3_rgb666_single_app", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    dict(id="cp-twatch", label="LilyGO T-Watch S3", interpreter="circuitpython", port="espressif",
         board="lilygo_twatch_s3_single_app", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    # Two 16 MB S3 display boards on the T-Watch's layout, one 6 MB app slot: CircuitPython has
    # no board for the T-HMI or the WT32-SC01 Plus.
    dict(id="cp-t-hmi", label="LilyGO T-HMI", interpreter="circuitpython", port="espressif",
         board="lilygo_thmi_single_app", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    dict(id="cp-wt32-sc01-plus", label="WT32-SC01 Plus", interpreter="circuitpython", port="espressif",
         board="wt32_sc01_plus_single_app", variant=None, flash="16MB",
         modules="audiodsp,audioinstruments,audioeffects,pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,offheap,lvgl",
         chip="esp32s3", offset=0, kind="espressif", deps="cp-esp"),
    dict(id="cp-feather-rp2040", label="Adafruit Feather RP2040 + display wing", interpreter="circuitpython",
         port="raspberrypi", board="feather_rp2040_lvgl", variant=None, flash="8MB",
         modules="pygraphics,pngio,tsmux,omnipython,palettes,ttfio,icons,svgio,lvgl", chip="rp2040", offset=None, kind="rp2", deps="none"),
    # The firmware lives in the chip's 2 MB of flash, and every module's Python goes to the ROMFS
    # image in the QSPI flash, so this is what still fits beside LVGL. tsmux, pngio and svgio don't.
    dict(id="mp-giga-shield", label="Arduino GIGA R1 WiFi + GIGA Display Shield", interpreter="micropython",
         port="stm32", board="ARDUINO_GIGA", variant="DISPLAY_SHIELD", flash="2MB",
         modules="displayif,lvgl,audiodsp,audioif,ulab,usbhost,pygraphics,ttfio,jpegio,gifio,audiocomponents,audioeffects,"
                 "audioinstruments,icons,micropython-lib,omnipython,palettes,pdwidgets",
         chip="stm32h747", offset=0x08040000, base=0x08000000, kind="stm32", deps="none"),
    # Off by default: no board runs it yet. With every module the image takes 3.6 of the 4 MB, so the
    # build grows the firmware's part of the flash and the filesystem ends up 256 KB.
    dict(id="mp-pico2", label="Raspberry Pi Pico 2", interpreter="micropython", port="rp2",
         board="RPI_PICO2", variant=None, flash="4MB", modules="all",
         chip="rp2350", offset=None, kind="rp2", deps="none", autosize=True, optional=True),
    # 16 MB of flash and 8 MB of PSRAM: "all" and the opt-in modules that run on rp2.
    dict(id="mp-pico-plus2-w", label="Pimoroni Pico Plus 2 W", interpreter="micropython", port="rp2",
         board="RPI_PICO2_W", variant="PIMORONI_PICO_PLUS2_W", flash="16MB", modules="all,btclassic,picotts,pdwidgets",
         chip="rp2350", offset=None, kind="rp2", deps="none", fs="11328K", romfs=True),
    # The RP2040s have 264 KB of RAM and no PSRAM: enough for LVGL and a display, not for the apps.
    dict(id="mp-feather-rp2040", label="Adafruit Feather RP2040", interpreter="micropython", port="rp2",
         board="ADAFRUIT_FEATHER_RP2040", variant=None, flash="8MB", modules="all",
         chip="rp2040", offset=None, kind="rp2", deps="none", fs="4160K"),
    dict(id="mp-qtpy-rp2040", label="Adafruit QT Py RP2040", interpreter="micropython", port="rp2",
         board="ADAFRUIT_QTPY_RP2040", variant=None, flash="8MB", modules="all",
         chip="rp2040", offset=None, kind="rp2", deps="none", fs="4160K"),
    # "all" doesn't fit 4 MB of flash.
    dict(id="mp-rp2040-plus", label="Waveshare RP2040-Plus (4 MB)", interpreter="micropython", port="rp2",
         board="WAVESHARE_RP2040_PLUS", variant=None, flash="4MB",
         modules="displayif,lvgl,pygraphics,omnipython,svgio,pngio,jpegio,gifio,ttfio,icons,palettes",
         chip="rp2040", offset=None, kind="rp2", deps="none", fs="1984K"),
    # 2 MB RP2040 boards with no board definition of their own, such as the Waveshare
    # RP2040-Touch-LCD-1.28. Leave out LVGL's built-in Montserrat 40 to keep the
    # 256K filesystem in place and give the frozen libraries room to grow.
    dict(id="mp-pico", label="Raspberry Pi Pico and other 2 MB RP2040 boards (Waveshare RP2040-Touch-LCD-1.28)",
         interpreter="micropython", port="rp2", board="RPI_PICO", variant="COMPACT", stem="rpi_pico", flash="2MB",
         modules="displayif,lvgl,pygraphics,omnipython", chip="rp2040", offset=None, kind="rp2", deps="none",
         fs="256K"),
]

# What each kind of cell must hand over, as (role, file in the build dir, required).
# `flash` is the one file a user writes; `app` is the application image inside it.
FILES = {
    ("micropython", "esp32"): [("flash", "firmware.bin", True), ("app", "micropython.bin", True),
                               ("elf", "micropython.elf", True), ("map", "micropython.map", True),
                               ("partitions", "partition_table/partition-table.bin", True)],
    ("circuitpython", "espressif"): [("flash", "firmware.bin", True), ("app", "circuitpython-firmware.bin", True),
                                     ("elf", "firmware.elf", True), ("map", "firmware.elf.map", True)],
    ("circuitpython", "rp2"): [("uf2", "firmware.uf2", True), ("elf", "firmware.elf", True),
                               ("map", "firmware.elf.map", True)],
    ("micropython", "rp2"): [("uf2", "firmware.uf2", True), ("elf", "firmware.elf", True),
                             ("map", "firmware.elf.map", True)],
    # `flash` is firmware0.bin, for the microcontroller; `wifi` is firmware1.bin, the Wi-Fi chip's.
    # `romfs` is the image of the firmware's own Python modules, which it doesn't freeze, for the
    # ROMFS partition; `romfs-files` is the same modules as a zip, to add to a ROMFS of your own.
    ("micropython", "stm32"): [("flash", "firmware0.bin", True), ("wifi", "firmware1.bin", True),
                               ("romfs", "romfs.img", True), ("romfs-files", "romfs.zip", True),
                               ("elf", "firmware.elf", True), ("map", "firmware.map", True)],
}

EXTENSION = {"flash": ".bin", "app": ".app.bin", "uf2": ".uf2", "elf": ".elf", "map": ".map",
             "partitions": ".partitions.bin", "wifi": ".bin", "romfs": ".img", "romfs-files": ".zip"}

def cell_files(c):
    files = FILES[(c["interpreter"], c["kind"])]
    if c.get("romfs"):
        if c["kind"] == "rp2":
            files = [("uf2", "firmware-romfs.uf2", True), *files[1:]]
        files = files + [("romfs", "romfs.img", True), ("romfs-files", "romfs.zip", True)]
    elif c.get("frozen_files"):
        files = files + [("romfs-files", "frozen-files.zip", True)]
    return files


# The Wi-Fi firmware's address in the GIGA's QSPI flash, and where that flash
# ends. The ROMFS partition is the 4 MB before the Wi-Fi firmware.
WIFI_OFFSET = 0x90F00000
QSPI_END = 0x91000000
ROMFS_OFFSET = 0x90B00000
ROMFS_HEADER = b"\xd2\xcd\x31"


def hex8(n):
    """An address as the flash guide writes it: 0x08040000, 0x90F00000."""
    return "0x%08X" % n


def asset_extension(c, role):
    """The end of a release file's name. A GIGA's two images say which they are
    and where they go, so nobody has to open the notes to tell them apart."""
    if c["kind"] == "stm32" and role == "flash":
        return f".firmware0-at-{hex8(c['offset'])}.bin"
    if c["kind"] == "stm32" and role == "wifi":
        return f".firmware1-at-{hex8(WIFI_OFFSET)}.bin"
    if c["kind"] == "stm32" and role == "romfs":
        return f".romfs-at-{hex8(ROMFS_OFFSET)}.img"
    if c.get("romfs") and role == "romfs":
        return ".romfs.img"
    if role == "romfs-files":
        return ".romfs-files.zip"
    return EXTENSION[role]


class Failed(Exception):
    pass


def cell(cell_id):
    for c in CELLS:
        if c["id"] == cell_id:
            return c
    raise Failed(f"no cell '{cell_id}' (have: {', '.join(c['id'] for c in CELLS)})")


def wanted(pico2=False):
    return [c for c in CELLS if pico2 or not c.get("optional")]


def size_bytes(text):
    """A cell's `fs` in bytes ("2688K", "1M"), or None if it isn't whole 4 KB flash sectors."""
    m = re.fullmatch(r"(\d+)([KM]?)", text or "")
    n = int(m.group(1)) * {"": 1, "K": 1024, "M": MB}[m.group(2)] if m else 0
    return n if n and n % 4096 == 0 else None


def keeps_fs(c):
    """Whether a cell's filesystem is ours to keep in place: MicroPython's on
    esp32 and rp2, whose layout build_mp.py works out. CircuitPython's boards and
    the GIGA's QSPI filesystem have a layout of their own."""
    return c["interpreter"] == "micropython" and c["kind"] in ("esp32", "rp2")


def asset_stem(c):
    """The board and variant stem used in earlier releases."""
    return c.get("stem") or "-".join(p.lower() for p in (c["board"], c["variant"]) if p)


def product(c):
    """The board folder, with a variant suffix when the folder is shared."""
    board, variant = c["board"], c["variant"]
    if c["interpreter"] == "circuitpython":
        return f"cp-{board}"
    if board == "ESP32_GENERIC_P4":
        return asset_stem(c)
    folder = None
    if c["port"] == "esp32":
        folder = esp32_product_board(board, variant)
    elif c["port"] == "stm32":
        folder = stm32_product_board(board, variant)
    elif (board, variant) == ("RPI_PICO2_W", "PIMORONI_PICO_PLUS2_W"):
        folder = REPO / "boards" / "micropython" / "rp2" / variant
    return folder.name.lower() if folder else asset_stem(c)


def versioned_stem(version, c):
    return f"omnipython-{version}-{product(c)}"


# Making a SoundFont drum kit with the frozen audioinstruments takes about
# 1.7 KB of CircuitPython's default 2 KB Python call stack (pystack), so an app
# that makes one a few calls down runs out. A CircuitPython cell that freezes
# audioinstruments sets a deeper one in its board's mpconfigboard.mk.
PYSTACK_MIN = 8192


def board_pystack(c):
    """The CIRCUITPY_PYSTACK_SIZE a CircuitPython cell's board .mk sets, or None."""
    mk = REPO / "boards" / "circuitpython" / c["port"] / c["board"] / "mpconfigboard.mk"
    if not mk.exists():
        return None
    m = re.search(r"^CFLAGS\s*\+=.*-DCIRCUITPY_PYSTACK_SIZE=(\d+)", mk.read_text(), re.M)
    return int(m.group(1)) if m else None


def check_rp2_romfs(c, meta, data):
    if not {"map", "uf2", "romfs"} <= data.keys():
        return []
    try:
        start, size, end = rp2_uf2.flash_layout(data["map"].read_text())
        fs_start = XIP_BASE + meta["flash_bytes"] - size_bytes(c["fs"])
        if end != fs_start:
            raise ValueError(f"the link map places the filesystem at {end:#x}, expected {fs_start:#x}")
        image = data["romfs"].read_bytes()
        rp2_uf2.check_romfs(data["uf2"].read_bytes(), image, start, end, c["chip"])
    except ValueError as exc:
        return [f"{c['id']}: {exc}"]
    meta["romfs_offset"] = hex(start - XIP_BASE)
    return check_romfs(c, data, meta.get("romfs_modules"), size)


def check_cells():
    """Every cell whose filesystem build_mp.py places names the size it keeps,
    or says it autosizes or keeps its board's table, no two cells' files
    share a name, and every CircuitPython cell that freezes audioinstruments
    has a pystack deep enough for it."""
    problems = []
    stems = {}
    for c in CELLS:
        key = product(c)
        if key in stems:
            problems.append(f"{c['id']}: its files would have the names of {stems[key]}'s; give one a stem")
        stems[key] = c["id"]
        if c.get("board_table") and (c.get("fs") or c.get("autosize") or c["kind"] != "esp32"):
            problems.append(f"{c['id']}: board_table is for an esp32 cell that names no fs and doesn't autosize")
        elif c.get("autosize") and (c.get("fs") or c["kind"] not in ("esp32", "rp2")):
            problems.append(f"{c['id']}: autosize is for an esp32 or rp2 cell that names no fs")
        elif keeps_fs(c) and not c.get("autosize") and not c.get("board_table") and not size_bytes(c.get("fs")):
            problems.append(f"{c['id']}: names no filesystem to keep (fs={c.get('fs')!r}), so a release "
                            "could move it and empty every board that updates")
        elif not keeps_fs(c) and "fs" in c:
            problems.append(f"{c['id']}: fs is for MicroPython's esp32 and rp2 cells")
        if c["interpreter"] == "circuitpython" and "audioinstruments" in c["modules"].split(","):
            size = board_pystack(c)
            if size is None or size < PYSTACK_MIN:
                problems.append(f"{c['id']}: freezes audioinstruments, so its board's mpconfigboard.mk needs "
                                f"CFLAGS += -DCIRCUITPY_PYSTACK_SIZE={PYSTACK_MIN} or more (has {size})")
    if problems:
        raise Failed("\n".join(problems))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---- matrix ----------------------------------------------------------------

def matrix(pico2, only=()):
    """The cells to build: all the wanted ones, or just the ids in `only`."""
    check_cells()
    for cell_id in only:
        cell(cell_id)
    rows = [{k: c[k] for k in ("id", "label", "kind", "deps", "interpreter")}
            for c in wanted(pico2) if not only or c["id"] in only]
    return {"include": rows}


# ---- build -----------------------------------------------------------------

def check_version_tag(tag, elf, cell_id, after=b""):
    """The image has to print a version. A build that couldn't ask git for one
    (a clone without tags) prints the commit's hash instead, and still links.
    `after` is what follows the version where the image prints it: a
    CircuitPython version that gained a -dirty contains the clean one."""
    if not tag:
        raise Failed(f"{cell_id}: the build recorded no version, so its sys.version would show a commit hash")
    if tag.encode() + after not in Path(elf).read_bytes():
        raise Failed(f"{cell_id}: {Path(elf).name} does not contain the version {tag}")


def check_frozen_libraries(libraries, elf, cell_id):
    """A CircuitPython image that freezes our Python has to carry asyncio and
    the clock under it, adafruit_ticks: bledev and the rest import asyncio, and
    no CircuitPython board freezes one. The build record names the libraries it
    froze, and the image has to hold their files."""
    names = " ".join(libraries or [])
    for lib in ("Adafruit_CircuitPython_asyncio", "Adafruit_CircuitPython_Ticks"):
        if lib not in names:
            raise Failed(f"{cell_id}: the build record names no frozen {lib}")
    data = Path(elf).read_bytes()
    for module in (b"asyncio/core.py", b"adafruit_ticks.py"):
        if module not in data:
            raise Failed(f"{cell_id}: {Path(elf).name} does not contain the frozen {module.decode()}")


def build_dir(c):
    if c["interpreter"] == "circuitpython":
        return REPO / "builds" / "circuitpython" / c["port"] / c["board"]
    return REPO / "builds" / c["port"] / c["board"] / (c["variant"] or "default")


def build_args(c):
    args = [sys.executable, str(REPO / "build_mp.py"), "--port", c["port"], "--board", c["board"]]
    if c["interpreter"] == "circuitpython":
        args[2:2] = ["--interpreter", "circuitpython"]
    if c["variant"]:
        args += ["--variant", c["variant"]]
    if c["interpreter"] == "micropython" and c["port"] == "esp32":
        args += ["--flash", c["flash"]]
    if c.get("fs"):
        args += ["--keep-fs", c["fs"]]
    if c.get("board_table"):
        args += ["--no-autosize"]
    args += ["--modules", c["modules"]]
    return args


def zip_frozen_files(src):
    """Archive the bytecode inputs listed in MicroPython's generated frozen module table."""
    generated = src / "frozen_content.c"
    if not generated.is_file():
        raise Failed(f"the build left no {generated}")
    table = re.search(r"^const char mp_frozen_names\[\] = \{\n(.*?)^\};", generated.read_text(), re.M | re.S)
    names = re.findall(r'^[ \t]*"([^"\n]+)\\0"$', table[1], re.M) if table else []
    if not names or any(not name.endswith(".py") for name in names):
        raise Failed(f"{generated}: expected a frozen module table of Python files")
    paths = [Path(name).with_suffix(".mpy") for name in sorted(names)]
    for path in paths:
        if not (src / "frozen_mpy" / path).is_file():
            raise Failed(f"the build left no frozen bytecode for {path.as_posix()}")
    with zipfile.ZipFile(src / "frozen-files.zip", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(src / "frozen_mpy" / path, path.as_posix())


def build(cell_id, out):
    c = cell(cell_id)
    out = Path(out) / c["id"]
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    args = build_args(c)
    print("+", " ".join(args), flush=True)
    start = time.time()
    rc = subprocess.run(args, cwd=REPO).returncode
    seconds = round(time.time() - start)
    if rc != 0:
        kept = ("" if not c.get("fs") else
                f". If it says the firmware doesn't fit beside the {c['fs']} filesystem, the image has outgrown "
                "the flash this board keeps for it: build fewer modules into it, or give the cell a smaller fs on "
                "purpose, which moves the board's filesystem (the release notes then tell its users to copy their "
                "files off first)")
        raise Failed(f"build_mp.py failed for {c['id']} (exit {rc}) after {seconds} s{kept}")
    src = build_dir(c)
    record = json.loads((src / "omnipython-build.json").read_text())
    if not record.get("complete"):
        raise Failed(f"{src / 'omnipython-build.json'} says the build is not complete")

    if c.get("frozen_files"):
        zip_frozen_files(src)
    elif (src / "romfs").is_dir():
        # The modules in romfs.img as files, for anyone who deploys a ROMFS of their own.
        (src / "romfs.zip").unlink(missing_ok=True)
        shutil.make_archive(str(src / "romfs"), "zip", src / "romfs")
    files = {}
    for role, name, required in cell_files(c):
        f = src / name
        if not f.is_file():
            if required:
                raise Failed(f"{c['id']}: the build left no {name} in {src}")
            continue
        dest = out / f"{role}{EXTENSION[role]}"
        shutil.copyfile(f, dest)
        files[role] = {"file": dest.name, "size": dest.stat().st_size, "sha256": sha256(dest)}
    shutil.copyfile(src / "omnipython-build.json", out / "build-record.json")
    if c["interpreter"] == "micropython":
        check_version_tag(record.get("micropython_version"), out / f"elf{EXTENSION['elf']}", c["id"])
        print(f"  sys.version tag: {record['micropython_version']}", flush=True)

    if c["interpreter"] == "circuitpython":
        # The banner and os.uname() print "<version> on <date>".
        check_version_tag(record.get("circuitpython_version"), out / f"elf{EXTENSION['elf']}", c["id"], b" on ")
        print(f"  version: {record['circuitpython_version']}", flush=True)
        check_frozen_libraries(record.get("frozen_libraries"), out / f"elf{EXTENSION['elf']}", c["id"])
        print(f"  frozen libraries: {', '.join(record['frozen_libraries'])}", flush=True)

    meta = {k: c[k] for k in ("id", "label", "interpreter", "port", "board", "variant", "chip", "flash", "modules")}
    if c.get("asset_aliases"):
        meta["asset_aliases"] = list(c["asset_aliases"])
    if c.get("id_aliases"):
        meta["id_aliases"] = list(c["id_aliases"])
    meta["flash_offset"] = None if c["offset"] is None else hex(c["offset"])
    if c["kind"] == "stm32":
        meta["flash_offset"], meta["wifi_offset"] = hex8(c["offset"]), hex8(WIFI_OFFSET)
        meta["romfs_offset"], meta["romfs_modules"] = hex8(ROMFS_OFFSET), record.get("romfs_modules") or []
    if c.get("romfs"):
        meta["romfs_modules"] = record.get("romfs_modules") or []
    meta["flash_bytes"] = int(c["flash"][:-2]) * MB
    meta["kind"] = c["kind"]
    if c["interpreter"] == "circuitpython":
        meta["frozen_libraries"] = record["frozen_libraries"]
    meta["files"] = files
    meta["build_seconds"] = seconds
    meta["interpreter_version"] = record[f"{c['interpreter']}_version"]
    meta["module_revisions"] = {n: m for n, m in sorted((record.get("module_revisions") or {}).items())}
    if c["interpreter"] == "circuitpython":
        meta["circuitpython_patches"] = record.get("circuitpython_patches", [])
    if c["kind"] == "rp2" and record.get("rp2_storage_bytes"):
        # A UF2 doesn't say where the filesystem starts; the build's CMake cache does.
        meta["rp2_storage_bytes"] = record["rp2_storage_bytes"]
    if c["kind"] == "esp32":
        args_json = json.loads((src / "flasher_args.json").read_text())
        if c.get("romfs"):
            meta["partition_offset"] = args_json["partition-table"]["offset"]
        meta["esptool"] = {"chip": args_json.get("extra_esptool_args", {}).get("chip"),
                           "flash_settings": args_json.get("flash_settings", {}),
                           "flash_files": args_json.get("flash_files", {})}
    (out / "cell.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{c['id']}: built in {seconds} s into {out}")
    for role, info in files.items():
        print(f"  {role:12} {info['size']:>10}  {info['file']}")


# ---- checks ----------------------------------------------------------------

ESP_IMAGE_MAGIC = 0xE9
BOOTLOADER = {"esp32": 0x1000, "esp32s3": 0x0, "esp32c5": 0x2000, "esp32p4": 0x2000, "esp32s31": 0x2000}
UF2_MAGICS = rp2_uf2.UF2_MAGICS
MIN_BYTES = {"esp32": 1 * MB, "espressif": 1 * MB, "rp2": 512 * 1024, "stm32": 1 * MB}
XIP_BASE, UF2_FAMILY_ABSOLUTE = rp2_uf2.XIP_BASE, rp2_uf2.UF2_FAMILY_ABSOLUTE


def esp32_partitions(table):
    """Yield (type, subtype, label, offset, size) from a binary partition table."""
    for at in range(0, len(table) - 31, 32):
        if table[at:at + 2] != b"\xaa\x50":
            break
        label = table[at + 12:at + 28].split(b"\0", 1)[0]
        offset, size = struct.unpack_from("<II", table, at + 4)
        yield table[at + 2], table[at + 3], label, offset, size


def esp32_fs(table, flash_bytes):
    """(offset, size) of the filesystem MicroPython mounts with this binary
    partition table: the data partition named vfs (or ffat), or else the flash
    after the last partition, which it makes one of at boot."""
    end, named = 0, None
    for ptype, _, label, offset, size in esp32_partitions(table):
        end = max(end, offset + size)
        if ptype == 1 and label in (b"vfs", b"ffat") and named is None:
            named = (offset, size)
    return named or (end, flash_bytes - end)


def uf2_end(blob):
    """The flash address just past the last byte a UF2 writes, leaving out the
    blocks written at an absolute address."""
    end = 0
    for at in range(0, len(blob) - 511, 512):
        flags, addr, size, _, _, family = struct.unpack_from("<IIIIII", blob, at + 8)
        if not (flags & 0x2000 and family == UF2_FAMILY_ABSOLUTE):
            end = max(end, addr + size)
    return end


def check_fs(c, meta, data, flash_bytes):
    """A cell that keeps its filesystem: the build put it where the cell says,
    so a board that updates keeps its files. An autosize or board_table cell has no size to keep:
    its filesystem is recorded, not checked. Adds fs_offset and fs_bytes to meta."""
    want = size_bytes(c.get("fs"))
    if c["kind"] == "esp32":
        if "partitions" not in data:
            return []
        offset, size = esp32_fs(data["partitions"].read_bytes(), flash_bytes)
    else:
        size = meta.get("rp2_storage_bytes")
        if not size:
            return [f"{c['id']}: the build recorded no filesystem size, so where it starts isn't known"]
        offset = flash_bytes - size
    meta["fs_offset"], meta["fs_bytes"] = hex(offset), size
    problems = []
    if want is not None and (size != want or offset != flash_bytes - want):
        problems.append(f"{c['id']}: the filesystem is {size // 1024} KB at {offset:#x}, not the {c['fs']} at "
                        f"{flash_bytes - want:#x} the cell keeps: a board that updates would come up with an empty one")
    if "uf2" in data and uf2_end(data["uf2"].read_bytes()) > XIP_BASE + offset:
        problems.append(f"{c['id']}: {data['uf2'].name} writes past {XIP_BASE + offset:#x}, into the filesystem")
    if "flash" in data and c["offset"] + data["flash"].stat().st_size > offset:
        problems.append(f"{c['id']}: {data['flash'].name} writes past {offset:#x}, into the filesystem")
    return problems


def check_stm32(c, data, flash_bytes, modules):
    """What a download would trip over in a GIGA's two images: firmware0.bin has to
    start with a Cortex-M vector table (a stack in RAM, a Thumb reset address
    inside the image) and fit the chip's flash from where it is written, and
    firmware1.bin has to fit the QSPI flash from where it is written. The firmware
    freezes no Python, so its ROMFS image has to be one, fit the partition, and
    hold every module the build moved there, which the zip has to hold too."""
    problems = []
    if "flash" in data:
        img = data["flash"].read_bytes()
        name = data["flash"].name
        if len(img) < MIN_BYTES["stm32"]:
            problems.append(f"{c['id']}: {name} is only {len(img)} bytes")
        start = c["offset"] - c["base"]
        if start + len(img) > flash_bytes:
            problems.append(f"{c['id']}: {name} ends at {c['base'] + start + len(img):#x}, "
                            f"past the {c['flash']} flash")
        if len(img) >= 8:
            stack, reset = struct.unpack("<II", img[:8])
            if not 0x20000000 <= stack <= 0x30000000 or not reset & 1 \
                    or not c["offset"] <= reset < c["offset"] + len(img):
                problems.append(f"{c['id']}: {name} does not start with a vector table "
                                f"(stack {stack:#x}, reset {reset:#x}) for an image written at {c['offset']:#x}")
    if "wifi" in data:
        size = data["wifi"].stat().st_size
        if WIFI_OFFSET + size > QSPI_END:
            problems.append(f"{c['id']}: {data['wifi'].name} ends at {WIFI_OFFSET + size:#x}, past the QSPI flash")
    return problems + check_romfs(c, data, modules, WIFI_OFFSET - ROMFS_OFFSET)


def check_romfs(c, data, modules, capacity):
    problems = []
    if not modules:
        problems.append(f"{c['id']}: the build moved no Python modules to ROMFS")
    modules = modules or []
    if "romfs" in data:
        img = data["romfs"].read_bytes()
        name = data["romfs"].name
        if img[:3] != ROMFS_HEADER:
            problems.append(f"{c['id']}: {name} does not start with a ROMFS header")
        if len(img) > capacity:
            problems.append(f"{c['id']}: {name} is {len(img)} bytes, more than the ROMFS partition holds "
                            f"({capacity} bytes)")
        # ROMFS stores each name as it is, so a module's file name is in the image.
        missing = [m for m in modules if m.rsplit("/", 1)[-1].encode() not in img]
        if missing:
            problems.append(f"{c['id']}: {name} lacks {', '.join(missing)}")
    if "romfs-files" in data:
        with zipfile.ZipFile(data["romfs-files"]) as z:
            missing = sorted(set(modules) - set(z.namelist()))
        if missing:
            problems.append(f"{c['id']}: {data['romfs-files'].name} lacks {', '.join(missing)}")
    return problems


def check_esp32_romfs(c, meta, data, merged):
    """Check that the ROMFS and table are both in the image written to the board."""
    if "partitions" not in data:
        return []
    table = data["partitions"].read_bytes()
    rom = [(at, size) for t, st, name, at, size in esp32_partitions(table)
           if (t, st, name) == (1, 0x8F, b"romfs")]
    if len(rom) != 1:
        return [f"{c['id']}: the partition table must have one romfs data partition of subtype 0x8f"]
    offset, size = rom[0]
    meta["romfs_offset"] = hex(offset)
    problems = check_romfs(c, data, meta.get("romfs_modules"), size)
    if merged is not None:
        table_offset = int(meta.get("partition_offset", "0x8000"), 0)
        table_at = table_offset - c["offset"]
        if table_at < 0 or merged[table_at:table_at + len(table)] != table:
            problems.append(f"{c['id']}: the partition table is not at {table_offset:#x} in firmware.bin")
        if "romfs" in data:
            image = data["romfs"].read_bytes()
            at = offset - c["offset"]
            if at < 0 or merged[at:at + len(image)] != image:
                problems.append(f"{c['id']}: the ROMFS image is not at {offset:#x} in firmware.bin")
    return problems


def check_cell(d, c):
    """(problems, cell.json) for one cell's directory; no problems means it passed."""
    problems = []
    try:
        meta = json.loads((d / "cell.json").read_text())
    except (OSError, ValueError) as e:
        return [f"{c['id']}: no readable cell.json ({e})"], None
    for key in ("board", "variant", "interpreter", "chip", "flash", "modules"):
        if meta.get(key) != c[key]:
            problems.append(f"{c['id']}: built as {key}={meta.get(key)!r}, the cell says {c[key]!r}")
    files = meta.get("files", {})
    want = [(role, req) for role, _, req in cell_files(c)]
    for role, required in want:
        if required and role not in files:
            problems.append(f"{c['id']}: no {role} file")
    data = {}
    for role, info in files.items():
        f = d / info["file"]
        if not f.is_file():
            problems.append(f"{c['id']}: {info['file']} is missing")
            continue
        size = f.stat().st_size
        if size == 0:
            problems.append(f"{c['id']}: {info['file']} is empty")
        if size != info["size"]:
            problems.append(f"{c['id']}: {info['file']} is {size} bytes, the build wrote {info['size']}")
        got = sha256(f)
        if got != info["sha256"]:
            problems.append(f"{c['id']}: {info['file']} sha256 {got[:12]} is not the build's {info['sha256'][:12]}")
        data[role] = f

    flash_bytes = meta.get("flash_bytes", 0)
    img = None
    if c["kind"] == "stm32":
        problems += check_stm32(c, data, flash_bytes, meta.get("romfs_modules"))
    # A flash image: starts like one, fits the flash, carries the app image.
    elif "flash" in data:
        img = data["flash"].read_bytes()
        offset = c["offset"]
        if len(img) < MIN_BYTES[c["kind"]]:
            problems.append(f"{c['id']}: {data['flash'].name} is only {len(img)} bytes")
        if offset + len(img) > flash_bytes:
            problems.append(f"{c['id']}: {data['flash'].name} ends at {offset + len(img)}, past the {c['flash']} flash")
        boot = BOOTLOADER[c["chip"]] - offset
        if boot < 0 or len(img) <= boot or img[boot] != ESP_IMAGE_MAGIC:
            problems.append(f"{c['id']}: {data['flash'].name} has no ESP image magic 0xE9 at the {c['chip']} "
                            f"bootloader's {hex(BOOTLOADER[c['chip']])}")
        if "app" in data:
            app = data["app"].read_bytes()
            at = img.find(app[:65536])
            if at < 0 or img[at:at + len(app)] != app:
                problems.append(f"{c['id']}: the app image is not inside {data['flash'].name}")
            else:
                meta["app_offset"] = hex(offset + at)
                if len(app) > len(img) - at:
                    problems.append(f"{c['id']}: the app image runs past the end of {data['flash'].name}")
    if c.get("romfs"):
        if c["kind"] == "rp2":
            problems += check_rp2_romfs(c, meta, data)
        else:
            problems += check_esp32_romfs(c, meta, data, img)
    if "uf2" in data:
        blob = data["uf2"].read_bytes()
        if len(blob) < MIN_BYTES[c["kind"]]:
            problems.append(f"{c['id']}: {data['uf2'].name} is only {len(blob)} bytes")
        if len(blob) % 512:
            problems.append(f"{c['id']}: {data['uf2'].name} is not whole 512-byte blocks")
        elif blob[:4] != UF2_MAGICS[0] or blob[4:8] != UF2_MAGICS[1] or blob[-4:] != UF2_MAGICS[2]:
            problems.append(f"{c['id']}: {data['uf2'].name} has no UF2 block magic")
        elif len(blob) // 512 * 256 > flash_bytes:
            problems.append(f"{c['id']}: {data['uf2'].name} carries more than the {c['flash']} flash holds")
    if c.get("fs") or c.get("autosize") or c.get("board_table"):
        problems += check_fs(c, meta, data, flash_bytes)
    for role in ("elf", "map"):
        if role in data and data[role].stat().st_size < 1024:
            problems.append(f"{c['id']}: {data[role].name} is only {data[role].stat().st_size} bytes")
    if "elf" in data and data["elf"].read_bytes()[:4] != b"\x7fELF":
        problems.append(f"{c['id']}: {data['elf'].name} is not an ELF file")
    for name, rev in (meta.get("module_revisions") or {}).items():
        if rev.get("dirty"):
            problems.append(f"{c['id']}: module {name} was built from a dirty tree")
        if not re.fullmatch(r"[0-9a-f]{40}", rev.get("commit") or ""):
            problems.append(f"{c['id']}: module {name} has no full commit ({rev.get('commit')!r})")
    return problems, meta


# Date names: zero-padded UTC date YYYY.MM.DD, with .2, .3... for later sets
# on the same day. Legacy three-part PEP 440 tags (major < 1000 so unpadded
# dates like 2026.1.5 never match) still parse for older sets and notes.
DATE_VERSION = (
    r"(?P<year>[0-9]{4})\.(?P<month>0[1-9]|1[0-2])\.(?P<day>0[1-9]|[12][0-9]|3[01])"
    r"(?:\.(?:[2-9]|[1-9][0-9]+))?"
)
VERSION_NUMBER = r"(?:0|[1-9][0-9]*)"
LEGACY_VERSION = (
    rf"(?:0|[1-9][0-9]{{0,2}})\.{VERSION_NUMBER}\.{VERSION_NUMBER}"
    rf"(?P<prerelease>(?:a|b|rc){VERSION_NUMBER})?(?P<dev>\.dev{VERSION_NUMBER})?"
)
FINAL_TAG = re.compile(rf"firmware-{DATE_VERSION}")
FIRMWARE_TAG = re.compile(rf"firmware-(?P<version>{DATE_VERSION}|{LEGACY_VERSION})")


def parse_firmware_tag(tag):
    match = FIRMWARE_TAG.fullmatch(tag)
    if not match:
        raise Failed(f"{tag!r} must be firmware-YYYY.MM.DD with an optional .N (N>=2) suffix "
                     "(for example, firmware-2026.12.26 or firmware-2026.12.26.2)")
    if match["year"]:
        try:
            datetime.date(int(match["year"]), int(match["month"]), int(match["day"]))
        except ValueError:
            raise Failed(f"{tag!r} is not a calendar date")
        return match["version"], False
    return match["version"], bool(match["prerelease"] or match["dev"])


def parse_date(value=None):
    """A UTC date: today by default, or YYYY-MM-DD / YYYY.MM.DD."""
    if not value:
        return datetime.datetime.now(datetime.timezone.utc).date()
    if isinstance(value, datetime.datetime):
        return value.astimezone(datetime.timezone.utc).date() if value.tzinfo else value.date()
    if isinstance(value, datetime.date):
        return value
    m = re.fullmatch(r"([0-9]{4})[-.]([0-9]{2})[-.]([0-9]{2})", str(value).strip())
    if not m:
        raise Failed(f"{value!r} must be a date in YYYY-MM-DD or YYYY.MM.DD form")
    try:
        return datetime.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        raise Failed(f"{value!r} is not a calendar date")


def taken_names(tags, releases, nightly=None):
    """Set names already used by firmware-* tags, releases/drafts or the nightly manifest."""
    raw = [r.get("ref", "").removeprefix("refs/tags/") if isinstance(r, dict) else str(r) for r in (tags or ())]
    raw += [r.get("tag_name") or "" for r in (releases or ())]
    taken = {t.removeprefix("firmware-") for t in raw if t.startswith("firmware-")}
    if nightly:
        version = nightly.get("version") or (nightly.get("tag") or "").removeprefix("firmware-")
        if version:
            taken.add(version)
    return taken


def pick_name(day, taken=()):
    """The run's set name: YYYY.MM.DD, then .2, .3... if already in `taken`."""
    base = parse_date(day).strftime("%Y.%m.%d")
    used = {str(t).removeprefix("firmware-") for t in taken if t}
    if base not in used:
        return base
    return next(f"{base}.{n}" for n in range(2, len(used) + 3) if f"{base}.{n}" not in used)


def _gh_json(path, accept=None, allow_missing=False):
    cmd = ["gh", "api", "--method", "GET", *(["-H", f"Accept: {accept}"] if accept else []), path]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode:
        if allow_missing and ("404" in out.stderr or "Not Found" in out.stderr):
            return None
        raise Failed(f"gh api {path}: {out.stderr.strip()}")
    return json.loads(out.stdout) if out.stdout.strip() else None


def fetch_taken(repo, base):
    """Query GitHub for firmware-* tags on `base`, releases/drafts and the nightly manifest."""
    tags = _gh_json(f"repos/{repo}/git/matching-refs/tags/firmware-{base}") or []
    releases = _gh_json(f"repos/{repo}/releases?per_page=100") or []
    nightly_rel = (next((r for r in releases if r.get("tag_name") == "nightly"), None)
                   or _gh_json(f"repos/{repo}/releases/tags/nightly", allow_missing=True))
    asset = next((a for a in (nightly_rel or {}).get("assets") or []
                  if a.get("name") == "nightly-firmware.json"), None)
    nightly = (_gh_json(f"repos/{repo}/releases/assets/{asset['id']}", accept="application/octet-stream")
               if asset else None)
    return taken_names(tags, releases, nightly)


def preview_reasons(upstream_describe, cp_versions):
    """Why the interpreter pins still need a pre-release set."""
    reasons = []
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", upstream_describe or ""):
        reasons.append(f"MicroPython is {upstream_describe}, not a tagged release")
    for version in sorted(cp_versions):
        if re.search(r"(alpha|beta|rc|[.-]dev)", version):
            reasons.append(f"CircuitPython is {version}, a pre-release")
    return reasons


def check_preview_pins(tag, prerelease, reasons):
    """Preview pins need a pre-release. A date tag is exempt: whoever drafts it says
    whether it goes out as a final (see `assemble`), and the notes keep the reasons."""
    if reasons and not prerelease and not FINAL_TAG.fullmatch(tag):
        raise Failed(f"{tag} is not marked as a pre-release, but this set uses preview pins ({'; '.join(reasons)}).")


LOCK_FILES = ("DEPENDENCIES.lock", "lib-lock.json")


def _pin_version(pins, key):
    """The version a pin in firmware.json carries: its tag (without leading v), download version, or short commit."""
    p = (pins or {}).get(key) or {}
    return p["tag"].lstrip("v") if p.get("tag") else p.get("version") or (p["commit"][:12] if p.get("commit") else None)


def _date_prerelease(reasons, final, force_prerelease):
    if final and force_prerelease:
        raise Failed("Choose either --final or --prerelease.")
    return (force_prerelease or bool(reasons)) and not final


def assemble(indir, out, pico2, tag, run_url, now=None, final=False, *, force_prerelease=False):
    version, suffix_pre = parse_firmware_tag(tag)
    if force_prerelease and not FINAL_TAG.fullmatch(tag):
        raise Failed("--prerelease requires a firmware date tag.")
    check_cells()
    indir, out = Path(indir), Path(out)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    problems, metas = [], {}
    for c in wanted(pico2):
        d = indir / c["id"]
        if not d.is_dir():
            problems.append(f"{c['id']}: not built (no {d})")
            continue
        probs, meta = check_cell(d, c)
        problems += probs
        if meta:
            metas[c["id"]] = meta
    for extra in sorted(p.name for p in indir.iterdir() if p.is_dir()) if indir.is_dir() else []:
        if extra not in {c["id"] for c in wanted(True)}:
            problems.append(f"{extra}: a directory that is no cell")
    if problems:
        raise Failed("\n".join(problems))

    mp_versions = {m["interpreter_version"] for m in metas.values() if m["interpreter"] == "micropython"}
    cp_versions = {re.sub(r"-dirty$", "", m["interpreter_version"]) for m in metas.values()
                   if m["interpreter"] == "circuitpython"}
    if len(mp_versions) > 1:
        raise Failed(f"the MicroPython cells disagree about what they built: {sorted(mp_versions)}")
    mp_version = mp_versions.pop() if mp_versions else None
    cp_version = next(iter(cp_versions)) if len(cp_versions) == 1 else None
    reasons = preview_reasons(mp_version, cp_versions)
    if FINAL_TAG.fullmatch(tag):
        prerelease = _date_prerelease(reasons, final, force_prerelease)
    else:
        prerelease = suffix_pre
        check_preview_pins(tag, prerelease, reasons)

    out.mkdir(parents=True, exist_ok=True)
    builds = []
    for c in wanted(pico2):
        m = metas[c["id"]]
        d = indir / c["id"]
        base = versioned_stem(version, c)
        files = []
        for role, info in m["files"].items():
            name = base + asset_extension(c, role)
            shutil.copyfile(d / info["file"], out / name)
            files.append({"role": role, "name": name, "size": info["size"], "sha256": info["sha256"]})
        entry = {k: m[k] for k in ("id", "label", "interpreter", "interpreter_version", "board", "variant",
                                   "chip", "flash", "modules", "flash_offset", "build_seconds",
                                   "module_revisions")}
        if m.get("asset_aliases"):
            entry["asset_aliases"] = m["asset_aliases"]
        if m.get("id_aliases"):
            entry["id_aliases"] = m["id_aliases"]
        if m.get("app_offset"):
            entry["app_offset"] = m["app_offset"]
        if m.get("wifi_offset"):
            entry["wifi_offset"] = m["wifi_offset"]
        if m.get("romfs_offset"):
            entry["romfs_offset"], entry["romfs_modules"] = m["romfs_offset"], m["romfs_modules"]
        if "esptool" in m:
            entry["esptool"] = m["esptool"]
        if "circuitpython_patches" in m:
            entry["circuitpython_patches"] = m["circuitpython_patches"]
        if m.get("fs_offset"):
            entry["fs_offset"], entry["fs_bytes"] = m["fs_offset"], m["fs_bytes"]
        entry["files"] = files
        builds.append(entry)

    # Every line of DEPENDENCIES.lock: a checkout's commit (and its tag where
    # the line names one), a download's version.
    pins = {p.name: {"version": p.ref} if p.download else dict({"commit": p.ref}, **({"tag": p.tag} if p.tag else {}))
            for p in pinfile.read(REPO).values()}
    doc = {"schema": 2, "tag": tag, "version": version, "built": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "run": run_url, "omnipython": _pin_version(pins, "omnipython-lib"),
           "micropython": mp_version, "circuitpython": cp_version,
           "prerelease": prerelease, "preview": prerelease, "preview_reasons": reasons,
           "pins": pins, "builds": builds}
    (out / "firmware.json").write_text(json.dumps(doc, indent=1) + "\n")
    return doc


def rename(indir, out, tag, final=False, *, force_prerelease=False):
    """Check every file of an assembled set against its manifest and write it under a date tag."""
    if not FINAL_TAG.fullmatch(tag):
        raise Failed(f"{tag!r} must be a firmware date tag in the form firmware-YYYY.MM.DD (or .N, N>=2)")
    new_version, _ = parse_firmware_tag(tag)
    indir, out = Path(indir), Path(out)
    if not indir.is_dir() or indir.resolve() == out.resolve():
        raise Failed(f"in-dir {indir} must be an existing directory different from out-dir")
    manifests = [p for name in ("firmware.json", "nightly-firmware.json") if (p := indir / name).is_file()]
    if len(manifests) != 1:
        raise Failed(f"{indir} must hold exactly one of firmware.json or nightly-firmware.json")
    try:
        src = json.loads(manifests[0].read_text())
    except (OSError, ValueError) as e:
        raise Failed(f"{manifests[0]} is not readable JSON ({e})")
    old_tag, old_version, builds = src.get("tag"), src.get("version"), src.get("builds")
    if not old_tag or not old_version or not isinstance(builds, list) or not builds:
        raise Failed(f"{manifests[0].name} must have tag, version and builds")

    old_prefix, new_prefix = f"omnipython-{old_version}-", f"omnipython-{new_version}-"
    problems, copies, seen = [], [], set()
    new_builds = json.loads(json.dumps(builds))
    for b in new_builds:
        for f in b.get("files") or []:
            old_name = f.get("name") or ""
            if not old_name or Path(old_name).name != old_name:
                problems.append(f"{b.get('id', '?')}: bad file name {old_name!r}")
                continue
            path = indir / old_name
            if not path.is_file():
                problems.append(f"{b['id']}: {old_name} is missing")
                continue
            if (size := path.stat().st_size) != f.get("size"):
                problems.append(f"{b['id']}: {old_name} is {size} bytes, manifest says {f.get('size')}")
            if (got := sha256(path)) != f.get("sha256"):
                problems.append(f"{b['id']}: {old_name} sha256 {got[:12]} is not the manifest's {str(f.get('sha256'))[:12]}")
            new_name = new_prefix + old_name[len(old_prefix):] if old_name.startswith(old_prefix) else old_name
            if new_name in seen:
                problems.append(f"{b['id']}: duplicate file name {new_name}")
            seen.add(new_name)
            f["name"] = new_name
            copies.append((path, new_name))
    if problems:
        raise Failed("\n".join(problems))

    doc = json.loads(json.dumps(src))
    reasons = list(doc.get("preview_reasons") or [])
    prerelease = _date_prerelease(reasons, final, force_prerelease)
    doc.update(tag=tag, version=new_version, renamed_from=old_tag,
               preview=prerelease, prerelease=prerelease, builds=new_builds)
    if not doc.get("omnipython") and (ov := _pin_version(doc.get("pins"), "omnipython-lib")):
        doc["omnipython"] = ov

    out.mkdir(parents=True, exist_ok=True)
    for src_path, new_name in copies:
        shutil.copyfile(src_path, out / new_name)
    for lock_name in LOCK_FILES:
        if (lock_path := indir / lock_name).is_file():
            shutil.copyfile(lock_path, out / lock_name)
    (out / "firmware.json").write_text(json.dumps(doc, indent=1) + "\n")
    return doc


def summary(doc):
    lines = [f"Firmware set {doc['tag']}" + (" (pre-release)" if doc["prerelease"] else ""),
             "", "| Cell | Build | Flash image | Offset | Filesystem | Build time |", "|---|---|---:|---|---|---:|"]
    for b in doc["builds"]:
        main = next(f for f in b["files"] if f["role"] in ("flash", "uf2"))
        lines.append(f"| {b['id']} | {b['label']} | {main['size'] / MB:.2f} MB | {b.get('flash_offset') or 'UF2'} "
                     f"| {fs_text(b)} | {b['build_seconds'] // 60} min {b['build_seconds'] % 60:02d} s |")
    return "\n".join(lines) + "\n"


# ---- the draft Release -----------------------------------------------------

REPO_SLUG = "PyDevices/omnipython-builds"


def check_draft_tag(doc):
    """Check the firmware tag and the interpreter pins before drafting."""
    tag = doc["tag"]
    _, suffix_pre = parse_firmware_tag(tag)
    prerelease = suffix_pre
    check_preview_pins(tag, prerelease, doc["preview_reasons"])


def write_command(b, f):
    """The line that writes one flash image, or None for a file that isn't one.
    A GIGA's is dfu-util, and its Wi-Fi image goes first (see `notes`)."""
    if b["chip"] == "stm32h747":
        if f["role"] == "wifi":
            return f"dfu-util -a 1 -d 2341:0366 -s {b['wifi_offset']} -D {f['name']}"
        if f["role"] == "romfs":
            return f"dfu-util -a 1 -d 2341:0366 -s {b['romfs_offset']} -D {f['name']}"
        if f["role"] == "flash":
            return f"dfu-util -a 0 -d 2341:0366 -s {b['flash_offset']}:leave -D {f['name']}"
        return None
    if f["role"] != "flash":
        return None
    return f"esptool --chip {b['chip']} write-flash {b['flash_offset']} {f['name']}"


def kind_of(b):
    return "MicroPython" if b["interpreter"] == "micropython" else "CircuitPython-compatible"


def fs_text(b):
    return f"{b['fs_bytes'] // 1024:,} KB at {b['fs_offset']}" if b.get("fs_offset") else ""


def pick_previous(releases):
    """The release to compare a new set with, from the GitHub API's release list (newest first):
    the newest published one that carries a firmware.json, else the newest draft that does,
    else None. Drafts are all there is before the first publication."""
    withset = [r for r in releases if any(a.get("name") == "firmware.json" for a in r.get("assets") or [])]
    return next((r for r in withset if not r.get("draft")), withset[0] if withset else None)


def moved(doc, previous):
    """The builds whose filesystem isn't where the previous set put it."""
    before = {b["id"]: b for b in (previous or {}).get("builds", []) if b.get("fs_offset")}
    return [(b, before[b["id"]]) for b in doc["builds"] if b["id"] in before and b.get("fs_offset")
            and (b["fs_offset"], b["fs_bytes"]) != (before[b["id"]]["fs_offset"], before[b["id"]]["fs_bytes"])]


def notes(doc, previous=None):
    """The draft Release's body, for whoever opens it. `previous` is the
    firmware.json of the last set people could download: a board whose
    filesystem this set moves is named at the top."""
    tag = doc["tag"]
    lines = []
    if doc["preview_reasons"]:
        lines += ["> **Built on preview interpreters.** " + "; ".join(doc["preview_reasons"]) +
                  (", so mcuctl counts this set as a preview and takes it with `--preview`." if doc["preview"]
                   else "."), ""]
    elif doc["preview"]:
        lines += ["> **Pre-release.** Download this set with `mcuctl firmware download --source omnipython --preview`.", ""]
    lines += [f"OmniPython firmware {tag.removeprefix('firmware-')}: MicroPython {doc['micropython']}"
              + (f" and CircuitPython-compatible {doc['circuitpython']}" if doc.get("circuitpython") else "")
              + f", built by [this run]({doc['run']}) on {doc['built'][:10]}.", ""]
    if doc.get("renamed_from"):
        lines += [f"Renamed from `{doc['renamed_from']}` without rebuilding; every file's sha256 is unchanged.", ""]
    inside = [(label, ver) for label, ver in (
        ("OmniPython", doc.get("omnipython") or _pin_version(doc.get("pins"), "omnipython-lib")),
        ("MicroPython", doc.get("micropython")),
        ("CircuitPython", doc.get("circuitpython")),
        ("LVGL (omnipython-lvgl)", _pin_version(doc.get("pins"), "omnipython-lvgl")),
        ("audiodsp", _pin_version(doc.get("pins"), "audiodsp")),
        ("pygraphics", _pin_version(doc.get("pins"), "pygraphics")),
    ) if ver]
    if inside:
        lines += ["### What's inside", "", "| Component | Version |", "|---|---|"]
        lines += [f"| {label} | {ver} |" for label, ver in inside]
        lines += [""]
    if any(b["id"] == "mp-p4-devkit" for b in (previous or {}).get("builds", [])):
        current = {b["id"] for b in doc["builds"]}
        if "mp-p4-devkit" not in current and "mp-p4-c6" in current:
            lines += [
                "**Waveshare ESP32-P4-WIFI6-DEV-KIT.** The dedicated MicroPython image is retired. "
                "Flash the 16 MB `esp32_generic_p4-c6_wifi` image at `0x2000`. Your 6,400 KiB "
                "filesystem stays at `0x9c0000` when updating from the previous 16 MB DEV-KIT image.",
                "",
                "With fresh NVS, H2 switches from TinyUSB CDC to USB Serial/JTAG and the main task "
                "stack drops from 32 to 16 KiB.",
                "",
                "Open the UART REPL on **USB TO UART** (H1). In `esp32.NVS(\"omnipython\")`, use "
                "`set_i32` to save `usb_mode=2` and `task_stack_kb=32`. "
                "Call `commit()` on the NVS object, then run `machine.reset()`. "
                "Reapply these keys through H1 after a flash that clears NVS.",
                "",
                "Use the DEV-KIT board config's `sdcard()` to open the microSD slot with "
                "drive strength 1 and GPIO45 for card power cycling.",
                "",
            ]
    shifted = moved(doc, previous)
    if shifted:
        lines += [f"**This release moves the filesystem** on the boards below. Updating one from {previous['tag']} "
                  "leaves it with an empty filesystem, so copy its files off first, and put them back after.", ""]
        lines += [f"- {b['label']}, {kind_of(b)}: {fs_text(b)}, was {fs_text(old)}" for b, old in shifted]
        lines += [""]
    if previous is None:
        lines += ["**Nothing to compare with.** No earlier set was available when these notes were written, so they "
                  "can't say whether this one moved your board's filesystem. A board that ran another build, "
                  "including one built from a branch or on your own machine, may keep its filesystem somewhere "
                  "else, and then it starts empty. Compare the Filesystem column below with where yours is, and "
                  "copy its files off first either way.", ""]
    lines += ["**Before you flash,** copy your files off the board, `settings.toml` (or an older `secrets.py`) above all. "
              + ("Each MicroPython board's filesystem keeps its size and place from one release to the next, as "
                 "the table gives it, and a release that moves one says so at the top. " if previous is not None else "")
              + "After a flash across a layout change MicroPython "
              "finds the old data where its filesystem now starts, says it looks corrupted and mounts nothing. "
              "So when the filesystem moves, or you come from another firmware (MicroPython to CircuitPython or "
              "back), run `esptool --chip <chip> erase-flash` first, then put your files back.", "",
              "| Board | Interpreter | File to flash | How | Filesystem |", "|---|---|---|---|---|"]
    for b in doc["builds"]:
        f = next(x for x in b["files"] if x["role"] in ("flash", "uf2"))
        how = ("copy it onto the board's BOOTSEL drive" if f["role"] == "uf2"
               else f"`{write_command(b, f)}`")
        names = f"`{f['name']}`"
        if b["chip"] == "stm32h747":
            # The GIGA's images, the Wi-Fi firmware first and firmware0 last.
            before = [x for role in ("wifi", "romfs") for x in b["files"] if x["role"] == role]
            names = ", then ".join(f"`{x['name']}`" for x in before + [f])
            how = ", then ".join(f"`{write_command(b, x)}`" for x in before + [f])
        lines.append(f"| {b['label']} | {kind_of(b)} {b['interpreter_version']} | {names} | {how} | {fs_text(b)} |")
    if any(b["chip"] == "stm32h747" for b in doc["builds"]):
        lines += ["",
                  "The GIGA's three images are written in its bootloader (`machine.bootloader()` at the REPL, or "
                  "double-tap RESET), the Wi-Fi firmware first. The Wi-Fi image only changes when its driver does, "
                  "so after the first time you can leave it out. The ROMFS image holds the firmware's own Python "
                  "modules (asyncio, webrepl, mip, requests and the rest), which it doesn't freeze, so write it with "
                  "every update. The last image overwrites any program on the board's M4 core. To add the "
                  "OmniPython libraries to the ROMFS, unzip the `romfs-files` zip into the folder you deploy, "
                  "because a deploy replaces the whole partition: "
                  f"[the flash guide](https://github.com/{REPO_SLUG}/blob/main/docs/guides/flash-a-board.md"
                  "#stm32-arduino-giga-r1-wifi) has the steps."]
    no_psram = next((b for b in doc["builds"] if b["id"] == "mp-s3-8mb"), None)
    if no_psram:
        lines += ["",
                  "Some QT Py ESP32-S3 boards have no PSRAM, and they need the no-PSRAM image: on the quad-PSRAM one "
                  "they boot but can't join a WPA2 network. Run `esptool chip-id` with the board plugged in. A board "
                  "with PSRAM has an `Embedded PSRAM` entry on its Features line (take the quad-PSRAM image); one "
                  "without it has none (take the no-PSRAM image). The no-PSRAM image freezes Python into the app "
                  "to save RAM and has no ROMFS partition."]
        if any(f["role"] == "romfs-files" for f in no_psram["files"]):
            lines += ["", "Use its `.romfs-files.zip` to see which Python modules are already frozen into the app."]
    if any(b["chip"].startswith("esp32") and b.get("romfs_offset") for b in doc["builds"]):
        lines += ["",
                  "Use the merged MicroPython ESP32 image for updates. For builds with ROMFS, it writes the app, "
                  "partition table and matching Python libraries together. The `.app.bin` file alone leaves out those "
                  "libraries."]
    if any(b["id"] == "mp-esp32-audiokit" for b in doc["builds"]):
        lines += ["",
                  "An Audio Kit whose filesystem is already at `0x3DA000` keeps its files. The images in "
                  "`staged-0.8.3.dev5-20261203` and `staged-final-20261204` put it at `0x3E0000`: coming from one of "
                  "those, or from your own build, copy your files off first, because the filesystem starts empty."]
    if (previous or {}).get("tag", "").startswith("staged-"):
        lines += ["", "### Firmware file names", "",
                  "Find the stem of your old download below to see the new one.", "",
                  "| Previous stem | New stem |", "|---|---|"]
        for b in doc["builds"]:
            c = cell(b["id"])
            interpreter = "mp" if c["interpreter"] == "micropython" else "cp"
            lines.append(f"| `omnipython-{interpreter}-{asset_stem(c)}` | `{versioned_stem(doc['version'], c)}` |")
    lines += ["",
              "Each build also ships its `.elf` and `.map`, and the ESP32 builds their `.app.bin` (the application "
              "alone) and partition table. The `.elf` that matches a "
              "flashed build is what turns a crash report or core dump into a source-level backtrace. "
              "`firmware.json` lists every file's sha256, size, flash offset and the pins the set was built from.", "",
              "Every file here is attested. Check one with:", "",
              "```",
              f"gh attestation verify <file> --repo {REPO_SLUG}",
              "```", ""]
    return "\n".join(lines)


# ---- command line ----------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("matrix")
    m.add_argument("--pico2", action="store_true")
    m.add_argument("--only", default="", help="comma list of cell ids to build instead of the whole set")
    b = sub.add_parser("build")
    b.add_argument("cell")
    b.add_argument("out")
    a = sub.add_parser("assemble")
    a.add_argument("indir")
    a.add_argument("out")
    a.add_argument("--pico2", action="store_true")
    a.add_argument("--tag", required=True)
    a.add_argument("--run-url", default="")
    rn = sub.add_parser("rename")
    rn.add_argument("indir")
    rn.add_argument("out")
    rn.add_argument("--tag", required=True)
    for sp_ in (a, rn):
        status = sp_.add_mutually_exclusive_group()
        status.add_argument("--final", action="store_true",
                            help="release a date set as a final even with preview interpreters")
        status.add_argument("--prerelease", action="store_true",
                            help="release a date set as a pre-release even with final interpreters")
    n = sub.add_parser("notes")
    n.add_argument("firmware_json")
    n.add_argument("--previous", help="the firmware.json of the last set people could download")
    n.add_argument("--out")
    pv = sub.add_parser("previous")
    pv.add_argument("releases_json", help="the GitHub API's release list for this repository")
    nm = sub.add_parser("name", help="print the UTC date name for a firmware set")
    nm.add_argument("--date", default=os.environ.get("FIRMWARE_DATE"), help="UTC date YYYY-MM-DD or YYYY.MM.DD")
    nm.add_argument("--repo", default=REPO_SLUG, help="GitHub repo to check for taken names")
    nm.add_argument("--taken", default=None, help="comma list of taken names (skips GitHub lookup)")
    nm.add_argument("--offline", action="store_true", help="skip GitHub lookup and return the bare date")
    sub.add_parser("tag").add_argument("version")
    sub.add_parser("cells")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "matrix":
            print(json.dumps(matrix(args.pico2, [i for i in args.only.split(",") if i]), separators=(",", ":")))
        elif args.cmd == "name":
            day = parse_date(args.date)
            if args.taken is not None:
                taken = [t.strip() for t in args.taken.split(",") if t.strip()]
            elif args.offline:
                taken = ()
            else:
                taken = fetch_taken(args.repo, day.strftime("%Y.%m.%d"))
            print(pick_name(day, taken))
        elif args.cmd == "tag":
            tag = f"firmware-{args.version}"
            parse_firmware_tag(tag)
            print(tag)
        elif args.cmd == "cells":
            for c in CELLS:
                print(f"{c['id']:20} {c['interpreter']:14} {c['board']} {c['variant'] or ''}"
                      f"{'  (off by default)' if c.get('optional') else ''}")
        elif args.cmd == "previous":
            rel = pick_previous(json.loads(Path(args.releases_json).read_text()))
            if rel:
                asset = next(a for a in rel["assets"] if a["name"] == "firmware.json")
                print(asset["id"], rel["tag_name"])
        elif args.cmd == "notes":
            doc = json.loads(Path(args.firmware_json).read_text())
            check_draft_tag(doc)
            previous = json.loads(Path(args.previous).read_text()) if args.previous else None
            text = notes(doc, previous)
            for b, old in moved(doc, previous):
                print(f"note: {b['id']}'s filesystem moves: {fs_text(b)}, was {fs_text(old)} in {previous['tag']}",
                      file=sys.stderr)
            if args.out:
                Path(args.out).write_text(text)
            else:
                print(text)
        elif args.cmd == "build":
            build(args.cell, args.out)
        elif args.cmd in ("assemble", "rename"):
            if args.cmd == "assemble":
                doc = assemble(args.indir, args.out, args.pico2, args.tag, args.run_url,
                               final=args.final, force_prerelease=args.prerelease)
            else:
                doc = rename(args.indir, args.out, args.tag, final=args.final, force_prerelease=args.prerelease)
            text = summary(doc)
            print(text)
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                    f.write(text)
    except Failed as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
