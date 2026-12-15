# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check Viper on an ESP32-S31 when only RTC RAM has room for code.

Run on an idle board with PSRAM. A reset before PASS is a failure.
Soft-reset afterwards to release the native code.

    mcuctl run -d PORT tests/s31_viper_heap.py --follow --timeout 120
"""

import esp32
import gc
import micropython

# Only HP RAM has both flags in the S31 heap table. These are queries,
# since ESP-IDF refuses an allocation that requests both EXEC and DMA.
HP = esp32.HEAP_EXEC | (1 << 3)  # MALLOC_CAP_DMA
RTC = 1 << 15  # MALLOC_CAP_RTCRAM


def source(steps):
    # Compile at run time so the final function is allocated under pressure.
    return (
        "@micropython.viper\ndef add(x: int) -> int:\n"
        + "    x += 1\n" * steps
        + "    return x\n"
    )


def check():
    fill = source(64)
    probe = source(128)
    ns = {"micropython": micropython}
    gc.collect()
    print("Initial EXEC", esp32.idf_heap_info(esp32.HEAP_EXEC))
    before = esp32.idf_heap_info(HP)
    exec(fill, ns)
    if ns["add"](1) != 65:
        raise AssertionError("Viper failed before filling HP RAM")
    after = esp32.idf_heap_info(HP)
    cost = sum(h[1] for h in before) - sum(h[1] for h in after)
    if cost <= 0:
        raise RuntimeError("No HP executable RAM consumed")

    # The ESP32 port keeps every native allocation until soft reset, even
    # when exec replaces the function. Leave room in RTC for the larger probe.
    for count in range(1, 4097):
        if max(h[2] for h in esp32.idf_heap_info(HP)) < cost:
            break
        exec(fill, ns)
    else:
        raise RuntimeError("HP executable RAM did not fill")

    gc.collect()
    rtc = esp32.idf_heap_info(RTC)
    print("After", count, "functions, HP", esp32.idf_heap_info(HP), "RTC", rtc)
    if not rtc or max(h[2] for h in rtc) < 2 * cost:
        raise RuntimeError("Too little RTC RAM to test the fallback")
    try:
        exec(probe, ns)
    except MemoryError:
        print("PASS MemoryError")
        return
    result = ns["add"](1)
    if result != 129:
        raise AssertionError("Viper returned %d" % result)
    print("PASS", result)


check()
