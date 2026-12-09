// Waveshare ESP32-P4-WIFI6-DEV-KIT: included before ESP32_GENERIC_P4's own
// header. See mpconfigvariant.cmake beside this file for why.

// TinyUSB's device on the full-speed controller (GPIO26/27, header P6 pins 32
// and 37), leaving the high-speed one to usbhost's host. Overlay patch 0032 gives
// the device the full-speed PHY.
#define MICROPY_HW_USB_HS (0)

// The main task's stack. LVGL's timer pass runs a Python callback that builds
// widgets (an app's now-playing screen, say), and with the pass's own frames
// that outgrew the 16 KB default: the interpreter raised "maximum recursion
// depth exceeded" or the board reset.
#define MICROPY_TASK_STACK_SIZE (32 * 1024)

// The microSD slot's pins ring at the stronger drive settings. At strength 2
// (the chip's default) and 3, about one 4-bit write in 80 failed, always on
// the same data patterns. At strength 1, 720 writes of 0.5 to 16 KB in six
// patterns all succeeded.
#define MICROPY_HW_SDMMC_DRIVE_STRENGTH (1)

// GPIO45 switches the microSD card's power off when driven high. A card left
// powered while its slot is idle can stop answering until a power cycle, and
// a reset doesn't cut its power, so card init switches it off and on when
// the card doesn't answer.
#define MICROPY_HW_SDMMC_POWER_PIN (45)
