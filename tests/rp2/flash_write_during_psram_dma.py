# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Flash writes on littlefs while a DMA channel reads PSRAM, on an rp2 board
# with PSRAM (such as the Pimoroni Pico Plus 2 W):
#
#     mcuctl run tests/rp2/flash_write_during_psram_dma.py
#
# A 32 KiB ring in PSRAM (twice the 16 KiB XIP cache, so reads keep hitting
# QMI CS1) is read by rp2.DMA into a fixed SRAM word while 50 files are
# written, read back and removed on littlefs. It takes a few seconds and ends
# with PASS. Without pausing DMA around flash erase and program, the QMI
# wedges and the board hangs without printing it.
import gc
import os
import time

import rp2
import uctypes

ITERATIONS = 50
RING_BITS = 15  # 32 KiB (> 16 KiB XIP cache)
RING_SIZE = 1 << RING_BITS
PSRAM_BASE = 0x11000000
PSRAM_END = 0x12000000
SRAM_BASE = 0x20000000
PATH = "/_dma_flash_test.bin"
TRANSFER_COUNT = 0x0FFFFFFF

gc.collect()
sink = bytearray(4)
sink_addr = uctypes.addressof(sink)

# A 512 KiB allocation exceeds internal SRAM and lands in the PSRAM GC heap.
raw = bytearray(512 * 1024 + RING_SIZE)
raw_addr = uctypes.addressof(raw)
if not (PSRAM_BASE <= raw_addr < PSRAM_END):
    print("FAIL: buffer not in PSRAM:", hex(raw_addr))
    raise SystemExit
if sink_addr < SRAM_BASE:
    print("FAIL: sink not in SRAM:", hex(sink_addr))
    raise SystemExit

offset = (-raw_addr) & (RING_SIZE - 1)
ring_addr = raw_addr + offset
for i in range(0, RING_SIZE, 256):
    raw[offset + i] = (i >> 8) & 0xFF

timer = rp2.DMATimer(freq=200_000)
dma = rp2.DMA()
ctrl = dma.pack_ctrl(
    size=2,
    inc_read=True,
    inc_write=False,
    ring_size=RING_BITS,
    ring_sel=0,
    treq_sel=int(timer),
)

faults = []
delta = 0
try:
    dma.config(
        read=ring_addr,
        write=sink_addr,
        count=TRANSFER_COUNT,
        ctrl=ctrl,
        trigger=True,
    )
    time.sleep_ms(5)
    start_count = dma.count
    if not dma.active() or start_count >= TRANSFER_COUNT:
        faults.append("DMA did not start reading PSRAM")

    for i in range(ITERATIONS):
        # 5 KiB spans multiple flash pages and forces sector erases.
        payload = bytes(((i + j) & 0xFF) for j in range(5120))
        with open(PATH, "wb") as f:
            f.write(payload)
        with open(PATH, "rb") as f:
            got = f.read()
        if got != payload:
            faults.append(f"readback mismatch at iteration {i}")
            break
        os.remove(PATH)

    still_active = dma.active()
    before = dma.count
    time.sleep_ms(10)
    after = dma.count
    delta = before - after
    ahb_err = dma.unpack_ctrl(dma.ctrl)["ahb_err"]

    if not still_active:
        faults.append("DMA stopped during flash writes")
    if after >= before:
        faults.append(
            f"DMA not advancing after flash writes ({before} -> {after})"
        )
    if ahb_err:
        faults.append("DMA reported AHB bus error")
finally:
    dma.active(0)
    dma.close()
    timer.close()
    try:
        os.remove(PATH)
    except OSError:
        pass

print(
    "psram", hex(ring_addr),
    "sram", hex(sink_addr),
    "iterations", ITERATIONS,
    "transfers_after_10ms", delta,
)
for msg in faults:
    print(" ", msg)
print("FAIL" if faults else "PASS")
