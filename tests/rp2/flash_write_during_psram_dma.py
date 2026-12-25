# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Flash writes on littlefs while DMA channels read PSRAM, on an rp2 board
# with PSRAM (such as the Pimoroni Pico Plus 2 W):
#
#     mcuctl run tests/rp2/flash_write_during_psram_dma.py
#
# Runs two cases against a 32 KiB ring in PSRAM (twice the 16 KiB XIP cache,
# so reads keep hitting QMI CS1) while 50 files are written, read back and
# removed on littlefs:
#   1. A single DMA channel reading PSRAM into SRAM. Without pausing DMA around
#      flash erase and program, the QMI wedges and the board hangs.
#   2. Two DMA channels chained ping-pong, paced by rp2.DMATimer with short
#      buffers so buffer ends often land inside a flash write, rearming each
#      channel's count from its IRQ without triggering (like rp2 I2S). Without
#      recovering chain triggers dropped while channels are paused, the
#      ping-pong stalls and stops advancing.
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
CHAIN_COUNT = 16  # 16 words at 200 kHz = 80 us per buffer


def write_and_verify_files(iterations, faults, label):
    for i in range(iterations):
        # 5 KiB spans multiple flash pages and forces sector erases.
        payload = bytes(((i + j) & 0xFF) for j in range(5120))
        with open(PATH, "wb") as f:
            f.write(payload)
        with open(PATH, "rb") as f:
            got = f.read()
        if got != payload:
            faults.append(f"{label}: readback mismatch at iteration {i}")
            break
        os.remove(PATH)


def run_single_channel(ring_addr, sink_addr):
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
            faults.append("single: DMA did not start reading PSRAM")

        write_and_verify_files(ITERATIONS, faults, "single")

        still_active = dma.active()
        before = dma.count
        time.sleep_ms(10)
        after = dma.count
        delta = before - after
        ahb_err = dma.unpack_ctrl(dma.ctrl)["ahb_err"]

        if not still_active:
            faults.append("single: DMA stopped during flash writes")
        if after >= before:
            faults.append(
                f"single: DMA not advancing after flash writes ({before} -> {after})"
            )
        if ahb_err:
            faults.append("single: DMA reported AHB bus error")
    finally:
        dma.active(0)
        dma.close()
        timer.close()
        try:
            os.remove(PATH)
        except OSError:
            pass

    print(
        "single:",
        "psram", hex(ring_addr),
        "sram", hex(sink_addr),
        "iterations", ITERATIONS,
        "transfers_after_10ms", delta,
    )
    return faults


def run_chained_ping_pong(ring_addr, sink_addr):
    timer = rp2.DMATimer(freq=200_000)
    dma_a = rp2.DMA()
    dma_b = rp2.DMA()
    ch_a = dma_a.channel
    ch_b = dma_b.channel
    ctrl_a = dma_a.pack_ctrl(
        size=2,
        inc_read=True,
        inc_write=False,
        ring_size=RING_BITS,
        ring_sel=0,
        chain_to=dma_b.channel,
        treq_sel=int(timer),
        irq_quiet=False,
    )
    ctrl_b = dma_b.pack_ctrl(
        size=2,
        inc_read=True,
        inc_write=False,
        ring_size=RING_BITS,
        ring_sel=0,
        chain_to=dma_a.channel,
        treq_sel=int(timer),
        irq_quiet=False,
    )

    completions = [0]

    def on_done(ch):
        # Rearm count without triggering, the way rp2 I2S rearms its buffers.
        ch.count = CHAIN_COUNT
        completions[0] += 1

    faults = []
    delta = 0
    try:
        dma_a.irq(handler=on_done, hard=True)
        dma_b.irq(handler=on_done, hard=True)
        dma_b.config(
            read=ring_addr,
            write=sink_addr,
            count=CHAIN_COUNT,
            ctrl=ctrl_b,
            trigger=False,
        )
        dma_a.config(
            read=ring_addr,
            write=sink_addr,
            count=CHAIN_COUNT,
            ctrl=ctrl_a,
            trigger=True,
        )
        time.sleep_ms(10)
        if completions[0] == 0 or not (dma_a.active() or dma_b.active()):
            faults.append("chained: ping-pong DMA did not start reading PSRAM")

        write_and_verify_files(ITERATIONS, faults, "chained")

        still_active = dma_a.active() or dma_b.active()
        before = completions[0]
        time.sleep_ms(20)
        after = completions[0]
        delta = after - before
        ahb_err = (
            dma_a.unpack_ctrl(dma_a.ctrl)["ahb_err"]
            or dma_b.unpack_ctrl(dma_b.ctrl)["ahb_err"]
        )

        if not still_active:
            faults.append("chained: ping-pong DMA stopped during flash writes")
        if delta <= 0:
            faults.append(
                f"chained: ping-pong DMA not advancing after flash writes ({before} -> {after})"
            )
        if ahb_err:
            faults.append("chained: DMA reported AHB bus error")
    finally:
        dma_a.irq(None)
        dma_b.irq(None)
        dma_a.ctrl = dma_a.pack_ctrl(enable=0)
        dma_b.ctrl = dma_b.pack_ctrl(enable=0)
        dma_a.active(0)
        dma_b.active(0)
        dma_a.close()
        dma_b.close()
        timer.close()
        try:
            os.remove(PATH)
        except OSError:
            pass

    print(
        "chained:",
        "channels", (ch_a, ch_b),
        "iterations", ITERATIONS,
        "buffers_total", completions[0],
        "buffers_after_20ms", delta,
    )
    return faults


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

all_faults = []
all_faults.extend(run_single_channel(ring_addr, sink_addr))
all_faults.extend(run_chained_ping_pong(ring_addr, sink_addr))

for msg in all_faults:
    print(" ", msg)
print("FAIL" if all_faults else "PASS")
