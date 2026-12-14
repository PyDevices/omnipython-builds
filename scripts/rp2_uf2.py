# SPDX-FileCopyrightText: 2026 PyDevices
#
# SPDX-License-Identifier: MIT

"""Merge an RP2 app UF2 and its Python ROMFS."""

import re
import struct

XIP_BASE = 0x10000000
UF2_FAMILY_ABSOLUTE = 0xE48BFF57
FAMILIES = {
    "rp2040": {0xE48BFF56},
    "rp2350": {0xE48BFF59, 0xE48BFF5A},
}
UF2_MAGICS = (b"UF2\n", b"WQ]\x9e", b"\x30\x6f\xb1\x0a")
BLOCK_SIZE, PAGE_SIZE = 512, 256
FAMILY_PRESENT, EXTENSION_PRESENT = 0x2000, 0x8000
RP2_IGNORE_BLOCK = 0x9957E304


def flash_layout(link_map):
    """Return the ROMFS address, its capacity, and the filesystem address."""
    regions = {
        name: (int(address, 16), int(size, 16))
        for name, address, size in re.findall(
            r"^(FLASH(?:_ROMFS|_FS)?)\s+(0x[\da-f]+)\s+(0x[\da-f]+)\s", link_map, re.M)
    }
    if len(regions) != 3:
        raise ValueError("the link map does not record FLASH, FLASH_ROMFS and FLASH_FS")
    app, app_size = regions["FLASH"]
    rom, rom_size = regions["FLASH_ROMFS"]
    fs, _ = regions["FLASH_FS"]
    if app != XIP_BASE or app + app_size != rom or rom + rom_size != fs or (rom | rom_size) & 0xFFF:
        raise ValueError("the link map has an invalid RP2 flash layout")
    return rom, rom_size, fs


def _blocks(blob):
    if not blob or len(blob) % BLOCK_SIZE:
        raise ValueError("UF2 must contain whole 512-byte blocks")
    for at in range(0, len(blob), BLOCK_SIZE):
        block = blob[at:at + BLOCK_SIZE]
        if (block[:4], block[4:8], block[-4:]) != UF2_MAGICS:
            raise ValueError(f"UF2 block {at // BLOCK_SIZE} has bad magic")
        yield block, struct.unpack_from("<6I", block, 8)


def _flash_blocks(blob, chip=None):
    """The RP2350-E10 preamble keeps picotool's special block count."""
    blocks = []
    preamble = b""
    for index, (block, header) in enumerate(_blocks(blob)):
        flags, address, size, number, total, family = header
        if family == UF2_FAMILY_ABSOLUTE:
            extension = struct.unpack_from("<I", block, 32 + PAGE_SIZE)[0]
            if (index or flags & ~EXTENSION_PRESENT != FAMILY_PRESENT or size != PAGE_SIZE
                    or address % PAGE_SIZE or (number, total) != (0, 2)
                    or block[32:32 + PAGE_SIZE] != b"\xef" * PAGE_SIZE
                    or (flags & EXTENSION_PRESENT and extension != RP2_IGNORE_BLOCK)):
                raise ValueError("invalid RP2350 absolute UF2 block")
            preamble = block
            continue
        if flags != FAMILY_PRESENT or size != PAGE_SIZE or address % PAGE_SIZE:
            raise ValueError(f"invalid RP2 flash UF2 block at {address:#x}")
        if number != len(blocks) or total != len(blob) // BLOCK_SIZE - bool(preamble):
            raise ValueError("inconsistent UF2 block numbers or totals")
        blocks.append((block, address, family))
    if not blocks:
        raise ValueError("UF2 has no app blocks")
    family = blocks[0][2]
    families = FAMILIES.get(chip, FAMILIES["rp2040"] | FAMILIES["rp2350"])
    if (family not in families or any(f != family for _, _, f in blocks)
            or (preamble and family not in FAMILIES["rp2350"])):
        raise ValueError("incorrect RP2 UF2 family")
    return preamble, blocks


def app_end(blob):
    _, blocks = _flash_blocks(blob)
    return max(address for _, address, _ in blocks) + PAGE_SIZE


def merge(app, image, start, end):
    preamble, app_blocks = _flash_blocks(app)
    family = app_blocks[0][2]
    total = len(app_blocks) + (len(image) + PAGE_SIZE - 1) // PAGE_SIZE
    merged = bytearray(preamble)
    for number, (block, _, _) in enumerate(app_blocks):
        merged.extend(block[:20] + struct.pack("<II", number, total) + block[28:])
    for number, offset in enumerate(range(0, len(image), PAGE_SIZE), len(app_blocks)):
        header = UF2_MAGICS[0] + UF2_MAGICS[1]
        header += struct.pack("<6I", FAMILY_PRESENT, start + offset, PAGE_SIZE, number, total, family)
        page = image[offset:offset + PAGE_SIZE].ljust(PAGE_SIZE, b"\xff")
        merged.extend(header + page + bytes(BLOCK_SIZE - 36 - PAGE_SIZE) + UF2_MAGICS[2])
    check_romfs(merged, image, start, end)
    return merged


def check_romfs(blob, image, start, end, chip=None):
    _, blocks = _flash_blocks(blob, chip)
    previous_end = XIP_BASE
    rom = bytearray()
    if blocks[0][1] != XIP_BASE:
        raise ValueError("UF2 app does not start at the flash base")
    for block, address, _ in blocks:
        if address + PAGE_SIZE > end:
            raise ValueError(f"UF2 writes into the filesystem at {end:#x}")
        if address < previous_end:
            raise ValueError("UF2 flash blocks overlap or are out of address order")
        previous_end = address + PAGE_SIZE
        if address >= start:
            if address != start + len(rom):
                raise ValueError(f"UF2 ROMFS is not contiguous at {start:#x}")
            rom.extend(block[32:32 + PAGE_SIZE])
    if not image or not rom or rom != image.ljust((len(image) + PAGE_SIZE - 1) // PAGE_SIZE * PAGE_SIZE, b"\xff"):
        raise ValueError(f"UF2 does not contain the ROMFS image at {start:#x}")
