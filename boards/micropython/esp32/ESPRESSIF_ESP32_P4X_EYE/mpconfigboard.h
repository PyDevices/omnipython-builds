// SPDX-License-Identifier: MIT

#ifndef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "Espressif ESP32-P4X-EYE"
#endif

// The USB-C marked "Debug" carries the USB Serial/JTAG REPL.
// The USB-C marked "USB 2.0" carries high-speed OTG.

// The main task's stack, as on the WIFI6_DEV_KIT: LVGL's timer pass runs
// Python callbacks that build whole screens, which outgrew the 16 KB default.
#define MICROPY_TASK_STACK_SIZE (32 * 1024)

// The microSD slot's pins at ESP-IDF's full drive strength (3) ring enough
// that about one 4 KB write in 5,000 fails. At the chip's default strength
// (2) 200 MB copies write with no errors.
#define MICROPY_HW_SDMMC_DRIVE_STRENGTH (2)

#include "boards/ESP32_GENERIC_P4/mpconfigboard.h"
