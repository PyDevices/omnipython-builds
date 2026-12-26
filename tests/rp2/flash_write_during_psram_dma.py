# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise flash writes while RP2350 DMA reads PSRAM.

Run on a board with PSRAM, such as the Pimoroni Pico Plus 2 W, with
`mcuctl run --follow --timeout 120 tests/rp2/flash_write_during_psram_dma.py`.
The single and paced ping-pong cases stream a ring twice the XIP cache
size to keep QMI busy. Short chains expose duplicate and dropped triggers.
A control block loop starts each transfer by writing a trigger alias.
A three-writer loop races pause and restore in both channel orders.
PIO TX checks that peripheral requests resume after the FIFO empties.
PIO RX triggers PIO TX through a DMA register in a feedback loop. A second
RX writer forces a refused flash operation and checks DMA and filesystem recovery.
"""
import errno
import gc
import os
import time

import rp2
import uctypes
from machine import mem32

ITERATIONS = 50
SHORT_ITERATIONS = 12
RING_BITS = 15  # 32 KiB (> 16 KiB XIP cache)
RING_SIZE = 1 << RING_BITS
PSRAM_BASE = 0x11000000
PSRAM_END = 0x12000000
SRAM_BASE = 0x20000000
PATH = "/_dma_flash_test.bin"
TRANSFER_COUNT = 0x0FFFFFFF
CHAIN_COUNT = 16  # 16 words at 200 kHz = 80 us per buffer
SINK_BITS = 10
SINK_SIZE = 1 << SINK_BITS
DMA_INTR = 0x50000400
DMA_INTE0_SET = 0x50002404
DMA_INTE0_CLR = 0x50003404
DMA_TIMER3 = 0x5000044C
DMA_CTDREQ = 0x50000800
PIO1_FSTAT = 0x50300004
PIO1_FDEBUG = 0x50300008
AHB_ERROR = 1 << 31


def write_and_verify_files(iterations, faults, label, start=0):
    for i in range(start, start + iterations):
        # 5 KiB spans multiple flash pages and forces sector erases.
        payload = bytes(((i + j) & 0xFF) for j in range(5120))
        with open(PATH, "wb") as f:
            f.write(payload)
        with open(PATH, "rb") as f:
            got = f.read()
        os.remove(PATH)
        if got != payload:
            faults.append(f"{label}: readback mismatch at iteration {i}")
            break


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
        if completions[0] == 0:
            faults.append("chained: ping-pong DMA did not start reading PSRAM")

        write_and_verify_files(ITERATIONS, faults, "chained")

        # The buffer count shows whether the pair still runs. Reading active()
        # on the two channels in turn races the chain hand-off between them.
        before = completions[0]
        time.sleep_ms(20)
        after = completions[0]
        delta = after - before
        ahb_err = (
            dma_a.unpack_ctrl(dma_a.ctrl)["ahb_err"]
            or dma_b.unpack_ctrl(dma_b.ctrl)["ahb_err"]
        )

        if delta <= 0:
            faults.append(
                f"chained: ping-pong DMA stopped during flash writes ({before} -> {after})"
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


def aligned_sram(buf, size):
    addr = (uctypes.addressof(buf) + size - 1) & -size
    if not SRAM_BASE <= addr < 0x20082000:
        raise RuntimeError("DMA buffer not in SRAM")
    return addr


def run_short_chain(ring_addr, ping_pong):
    # A finite A -> B exposes an extra B even if the pair would keep running.
    # In ping-pong mode only hardware starts the next block. A Python IRQ on
    # every short block would starve the foreground, so sample one IRQ from
    # each channel per file. TRANS_COUNT reloads even between samples.
    gc.collect()
    label = "unpaced" if ping_pong else "finite"
    sinks = bytearray(3 * SINK_SIZE)
    first = aligned_sram(sinks, SINK_SIZE)
    second = first + SINK_SIZE
    count = 2 if ping_pong else 1
    timer = None if ping_pong else rp2.DMATimer(freq=16_000)
    a, b = rp2.DMA(), rp2.DMA()
    mask = (1 << a.channel) | (1 << b.channel)
    samples = [0, 0]
    faults = []

    def rearm(ch):
        mem32[DMA_INTE0_CLR] = 1 << ch.channel
        ch.count = count
        samples[ch is b] += 1

    def restart(ch):
        # Only B's completion starts another finite pair. Leave enough time
        # before A's next word for the foreground to keep writing flash.
        samples[1] += 1
        a.active(1)

    try:
        ctrl_a = a.pack_ctrl(
            inc_read=False, ring_sel=1, ring_size=SINK_BITS, chain_to=b.channel,
            treq_sel=63 if ping_pong else int(timer), irq_quiet=not ping_pong,
        )
        ctrl_b = b.pack_ctrl(
            inc_read=False, ring_sel=1, ring_size=SINK_BITS, irq_quiet=False,
            chain_to=a.channel if ping_pong else b.channel,
        )
        if ping_pong:
            a.irq(handler=rearm, hard=True)
        b.irq(handler=rearm if ping_pong else restart, hard=True)
        b.config(read=ring_addr + 4, write=second, count=count, ctrl=ctrl_b)
        a.config(read=ring_addr, write=first, count=count, ctrl=ctrl_a, trigger=True)
        time.sleep_ms(1)
        if not samples[1]:
            faults.append(f"{label}: DMA did not start")
        for i in range(SHORT_ITERATIONS):
            write_and_verify_files(1, faults, label, i)
            before = samples[1]
            if ping_pong:
                # Clear stale completions before unmasking either IRQ.
                mem32[DMA_INTR] = mask
                mem32[DMA_INTE0_SET] = mask
            time.sleep_ms(1)
            if samples[1] == before or (ping_pong and samples[0] != samples[1]):
                faults.append(f"{label}: stopped after file {i + 1}")
                break
        if ping_pong:
            a.irq(None)
        b.irq(None)
        # Break only the return link. A good run ends with exactly one B per
        # A, so both sink pointers must agree modulo the ring, even if the
        # IRQ flags coalesced. Never compare two live pointers mid-handoff.
        b.ctrl = b.pack_ctrl(default=ctrl_b, chain_to=b.channel)
        time.sleep_ms(1)
        words_a = (a.write - first) // 4
        words_b = (b.write - second) // 4
        if a.active() or b.active() or (a.ctrl | b.ctrl) & AHB_ERROR:
            faults.append(f"{label}: DMA busy or bus error at stop")
        if words_a != words_b:
            faults.append(f"{label}: unequal sink word counts ({words_a}, {words_b})")
        print(label, "files", i + 1, "irqs", samples, "sink_words_mod", words_a, words_b)
    finally:
        if ping_pong:
            a.irq(None)
        b.irq(None)
        a.ctrl = a.pack_ctrl(enable=0)
        b.ctrl = b.pack_ctrl(enable=0)
        a.close()
        b.close()
        if timer:
            timer.close()
    return faults


def run_control_blocks(ring_addr):
    # Control writes one pointer per block to AL3_READ_ADDR_TRIG. Data
    # chains back, so a lost alias trigger leaves both channels idle.
    gc.collect()
    table = bytearray(32)
    pointers = aligned_sram(table, 16)
    sink = bytearray(2 * SINK_SIZE)
    dest = aligned_sram(sink, SINK_SIZE)
    for i in range(4):
        addr = ring_addr + i * (RING_SIZE // 4)
        mem32[addr] = i + 1
        mem32[pointers + 4 * i] = addr

    # Let the control channel wait for a beat after data completes so
    # the trigger write can land while the flash code is stopping DMA.
    timer = rp2.DMATimer(freq=2_500_000)
    data, control = rp2.DMA(), rp2.DMA()
    faults = []
    try:
        data.config(
            read=ring_addr, write=dest, count=1,
            ctrl=data.pack_ctrl(
                inc_read=False, ring_sel=1, ring_size=SINK_BITS, chain_to=control.channel,
            ),
        )
        control.config(
            read=pointers, write=uctypes.addressof(data.registers) + 0x3C, count=1,
            ctrl=control.pack_ctrl(inc_write=False, ring_size=4, treq_sel=int(timer)),
            trigger=True,
        )
        for i in range(SHORT_ITERATIONS):
            write_and_verify_files(1, faults, "control", i)
            before = data.write
            start = time.ticks_ms()
            while data.write == before:
                if time.ticks_diff(time.ticks_ms(), start) >= 10:
                    faults.append(f"control: stopped after file {i + 1}")
                    break
            if faults:
                break
        # Let a final pointer write run its data block before comparing
        # the table and sink positions.
        data.ctrl = data.pack_ctrl(default=data.ctrl, chain_to=data.channel)
        time.sleep_ms(1)
        if (data.write - dest) % 16 != control.read - pointers:
            faults.append("control: pointer and data counts disagree")
        if (data.ctrl | control.ctrl) & AHB_ERROR:
            faults.append("control: DMA bus error")
        for j in range(SINK_SIZE // 4):
            if mem32[dest + 4 * j] != (j % 4) + 1:
                faults.append(f"control: bad sequence at sink word {j}")
                break
        print("control: files", i + 1, "sink_word", (data.write - dest) // 4)
    finally:
        control.ctrl = control.pack_ctrl(enable=0)
        data.ctrl = data.pack_ctrl(enable=0)
        control.close()
        timer.close()
        data.close()
    return faults


def run_nested_writers(ring_addr, reverse):
    # Source writes the target's full AL1_CTRL. Middle reloads the target
    # from PSRAM, and the target reloads the source. A stalled target stops
    # the next lap from hiding the error. Source last races the pause scan,
    # source first races the restore.
    label = "writers-reverse" if reverse else "writers"
    gc.collect()
    words = bytearray(8)
    addr = aligned_sram(words, 4)
    first, middle, last = rp2.DMA(), rp2.DMA(), rp2.DMA()
    source, target = (first, last) if reverse else (last, first)
    slow = rp2.DMATimer(freq=500_000)
    fast = rp2.DMATimer(freq=2_500_000)
    faults = []
    try:
        assert first.channel < middle.channel < last.channel
        ctrl = target.pack_ctrl(inc_read=False, inc_write=False, chain_to=source.channel)
        mem32[addr] = ctrl
        mem32[addr + 4] = addr
        for j in range(0, 256, 4):
            mem32[ring_addr + j] = addr + 4
        target.config(read=addr + 4, write=uctypes.addressof(source.registers), count=1, ctrl=ctrl)
        middle.config(
            read=ring_addr, write=uctypes.addressof(target.registers), count=1,
            ctrl=middle.pack_ctrl(inc_write=False, ring_size=8, treq_sel=int(slow), chain_to=target.channel),
        )
        source.config(
            read=addr, write=uctypes.addressof(target.registers) + 0x10, count=1,
            ctrl=source.pack_ctrl(
                inc_read=False, inc_write=False, treq_sel=int(fast), chain_to=middle.channel,
            ),
            trigger=True,
        )
        for i in range(SHORT_ITERATIONS):
            write_and_verify_files(1, faults, label, i)
            before = middle.read
            start = time.ticks_ms()
            while middle.read == before:
                if time.ticks_diff(time.ticks_ms(), start) >= 10:
                    faults.append(f"{label}: stalled after file {i + 1}")
                    break
            treq = target.unpack_ctrl(target.ctrl)["treq_sel"]
            if treq != 63:
                faults.append(f"{label}: target TREQ changed from 63 to {treq}")
            if (target.ctrl | middle.ctrl | source.ctrl) & AHB_ERROR:
                faults.append(f"{label}: DMA bus error")
            if faults:
                break
        print(label, "target", target.channel, "source", source.channel, "files", i + 1, "target_treq", treq)
    finally:
        for d in (source, middle, target):
            d.ctrl = d.pack_ctrl(enable=0)
        for d in (source, middle, target):
            d.close()
        fast.close()
        slow.close()
    return faults


# One word every 32 cycles. A blocking pull keeps requesting data even
# after a flash write has left the TX FIFO empty. No pins are driven.
@rp2.asm_pio()
def drain_tx():
    pull(block)  # noqa: F821
    nop()[30]  # noqa: F821


def run_pio_tx(ring_addr, mode):
    gc.collect()
    label = "pio-" + mode
    # PIO1 TX0 and TX1 have separate DREQs. Use a second state machine
    # only for the one-word peripheral ping-pong loop.
    n = 2 if mode == "pair" else 1
    sms = [rp2.StateMachine(4 + i, drain_tx, freq=48_000 * 32) for i in range(n)]
    channels = [rp2.DMA() for _ in range(n)]
    count = {"ring": TRANSFER_COUNT, "self": 0x10000001, "pair": 1}[mode]
    faults = []
    stalled = 0
    mask = (1 << n) - 1
    try:
        for i, dma in enumerate(channels):
            dma.config(
                read=ring_addr, write=sms[i], count=count,
                ctrl=dma.pack_ctrl(
                    inc_write=False, ring_size=RING_BITS, treq_sel=8 + i,
                    chain_to=channels[(i + 1) % n].channel,
                ),
            )
            sms[i].active(1)
        channels[0].active(1)
        time.sleep_ms(2)
        for i in range(SHORT_ITERATIONS):
            # Clear sticky TXSTALL and TXOVER before each file.
            mem32[PIO1_FDEBUG] = (mask << 24) | (mask << 16)
            write_and_verify_files(1, faults, label, i)
            before = [d.read for d in channels]
            time.sleep_ms(5)
            debug = mem32[PIO1_FDEBUG]
            stalled |= (debug >> 24) & mask
            if debug & (mask << 16):
                faults.append(f"{label}: TX overflow after file {i + 1}")
            for j, d in enumerate(channels):
                if before[j] == d.read or (d.ctrl & AHB_ERROR):
                    faults.append(f"{label}: stopped or bus error after file {i + 1}")
                    print(
                        label, "ch", d.channel, "ctrl", hex(d.ctrl), "count", d.count,
                        "treq", d.unpack_ctrl(d.ctrl)["treq_sel"],
                        "credits", mem32[DMA_CTDREQ + 64 * d.channel],
                        "timer3", hex(mem32[DMA_TIMER3]), "fstat", hex(mem32[PIO1_FSTAT]),
                        "fdebug", hex(debug), "tx", sms[j].tx_fifo(),
                    )
            if faults:
                break
        if stalled != mask:
            faults.append(f"{label}: did not exercise empty TX FIFO")
        print(label, "files", i + 1, "tx_stall_mask", stalled)
    finally:
        for d in channels:
            d.ctrl = d.pack_ctrl(enable=0)
        for d in channels:
            d.close()
        for sm in sms:
            sm.active(0)
        rp2.PIO(1).remove_program(drain_tx)
    return faults


# PIO echoes each PSRAM word back as the address for the next transfer.
# A lost trigger breaks the loop, so another write cannot hide it.
@rp2.asm_pio()
def echo_address():
    pull(block)  # noqa: F821
    mov(isr, osr)  # noqa: F821
    push(block)  # noqa: F821


def run_pio_writer(ring_addr):
    gc.collect()
    sm = rp2.StateMachine(4, echo_address, freq=1_000_000)
    target, writer = rp2.DMA(), rp2.DMA()
    faults = []
    try:
        assert target.channel < writer.channel
        mem32[ring_addr] = ring_addr
        # PIO1 TX0 consumes one word per trigger. PIO1 RX0 writes the
        # lower channel's AL3_READ_ADDR_TRIG, with no CHAIN_TO link.
        target.config(
            read=ring_addr, write=sm, count=1,
            ctrl=target.pack_ctrl(inc_read=False, inc_write=False, treq_sel=8),
        )
        writer.config(
            read=sm, write=uctypes.addressof(target.registers) + 0x3C, count=TRANSFER_COUNT,
            ctrl=writer.pack_ctrl(inc_read=False, inc_write=False, treq_sel=12), trigger=True,
        )
        sm.put(ring_addr)
        sm.active(1)
        time.sleep_ms(1)
        if TRANSFER_COUNT - writer.count < 2:
            return ["pio-writer: feedback did not start"]
        for i in range(SHORT_ITERATIONS):
            write_and_verify_files(1, faults, "pio-writer", i)
            before = writer.count
            time.sleep_ms(1)
            beats = before - writer.count
            if (target.ctrl | writer.ctrl) & AHB_ERROR:
                faults.append("pio-writer: DMA bus error")
            if beats < 2:
                faults.append(f"pio-writer: lost trigger after file {i + 1}")
            if faults:
                break
        print("pio-writer target", target.channel, "source", writer.channel, "files", i + 1, "triggers", beats)
    finally:
        writer.active(0)
        writer.close()
        target.active(0)
        target.close()
        sm.active(0)
        rp2.PIO(1).remove_program(echo_address)
    return faults


# Repeat one CTRL word on PIO1 RX0 without driving pins.
@rp2.asm_pio()
def repeat_ctrl():
    pull(block)  # noqa: F821
    mov(x, osr)  # noqa: F821
    wrap_target()  # noqa: F821
    mov(isr, x)  # noqa: F821
    push(block)  # noqa: F821
    wrap()  # noqa: F821


def run_busy(ring_addr, sink):
    # A full CTRL write can change the target's pacing or chain. Refuse
    # flash and return the error through littlefs. Both the writer and
    # the data channel must keep running.
    gc.collect()
    directory = "/_dma_flash_busy"
    os.mkdir(directory)
    sm = rp2.StateMachine(4, repeat_ctrl, freq=12_000_000)
    data, writer = rp2.DMA(), rp2.DMA()
    faults = []
    try:
        ctrl = data.pack_ctrl(inc_write=False, ring_size=RING_BITS)
        data.config(read=ring_addr, write=sink, count=TRANSFER_COUNT, ctrl=ctrl, trigger=True)
        sm.put(ctrl)
        sm.active(1)
        writer.config(
            read=sm, write=uctypes.addressof(data.registers) + 0x10, count=TRANSFER_COUNT,
            ctrl=writer.pack_ctrl(inc_read=False, inc_write=False, treq_sel=12), trigger=True,
        )
        time.sleep_ms(1)
        if writer.count == TRANSFER_COUNT:
            return ["ebusy: writer did not start"]

        # An offset skips erase. The empty SRAM view reaches the direct
        # program path without supplying any bytes to change on disk.
        empty = memoryview(sink)[:0]
        try:
            status = rp2.Flash().writeblocks(0, empty, 0)
        except OSError as exc:
            return [f"ebusy: writeblocks raised {exc.errno} instead of returning {-errno.EBUSY}"]
        if status != -errno.EBUSY:
            return [f"ebusy: writeblocks returned {status}"]

        # Removing a directory links a temporary entry into littlefs's
        # open list. Its error path must unlink it before the VFS raises.
        try:
            os.rmdir(directory)
        except OSError as exc:
            error = exc.errno
        else:
            return ["ebusy: rmdir unexpectedly succeeded"]
        if error != errno.EBUSY:
            faults.append(f"ebusy: rmdir errno {error}")
        before = (writer.count, data.count)
        time.sleep_ms(1)
        progress = (before[0] - writer.count, before[1] - data.count)
        if min(progress) <= 0 or (writer.ctrl | data.ctrl) & AHB_ERROR:
            faults.append("ebusy: DMA stopped or bus error after refusal")
    finally:
        writer.active(0)
        writer.close()
        sm.active(0)
        rp2.PIO(1).remove_program(repeat_ctrl)
        data.active(0)
        data.close()
        if directory[1:] in os.listdir("/"):
            os.rmdir(directory)

    write_and_verify_files(1, faults, "ebusy")
    entries = os.listdir("/")
    if PATH[1:] in entries or directory[1:] in entries:
        faults.append("ebusy: test entry still present")
    print("ebusy writeblocks", status, "rmdir", error, "writer_data_beats", progress, "files", "FAIL" if faults else "PASS")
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
all_faults.extend(run_short_chain(ring_addr, False))
all_faults.extend(run_short_chain(ring_addr, True))
all_faults.extend(run_control_blocks(ring_addr))
all_faults.extend(run_nested_writers(ring_addr, False))
all_faults.extend(run_nested_writers(ring_addr, True))

for mode in ("ring", "self", "pair"):
    all_faults.extend(run_pio_tx(ring_addr, mode))

all_faults.extend(run_pio_writer(ring_addr))
all_faults.extend(run_busy(ring_addr, sink))

for msg in all_faults:
    print(" ", msg)
print("FAIL" if all_faults else "PASS")
