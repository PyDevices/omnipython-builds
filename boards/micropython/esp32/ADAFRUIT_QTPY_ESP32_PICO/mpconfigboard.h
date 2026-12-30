// SPDX-License-Identifier: MIT

#ifndef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "Adafruit QT Py ESP32 Pico"
#endif

#ifndef MICROPY_HW_MCU_NAME
#define MICROPY_HW_MCU_NAME "ESP32"
#endif

// Leave 384 KB of PSRAM free for ESP-IDF on this 2 MB board (the port default
// is 256 KB). Starting Bluetooth audio under Home with Wi-Fi and a browser display
// uses about 285 KB of PSRAM for Bluedroid, the 1 s A2DP sink buffer (192 KB),
// HandsFree and Messages; leaving only 256 KB runs PSRAM down to single digits
// and panics Core 0 inside Bluedroid. A 512 KB reserve shrinks the Python heap
// until Home leaves no block for the speaker's 15,876-byte audio output.
#ifndef MICROPY_GC_SPLIT_HEAP_SPIRAM_RESERVE
#define MICROPY_GC_SPLIT_HEAP_SPIRAM_RESERVE (384 * 1024)
#endif
