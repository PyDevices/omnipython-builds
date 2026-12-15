// SPDX-License-Identifier: MIT

#ifndef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "Waveshare ESP32-S3-Touch-LCD-4.3"
#endif
#define MICROPY_HW_MCU_NAME "ESP32-S3"

// Keep the REPL available on the USB-UART connector.
#define MICROPY_HW_ENABLE_UART_REPL (1)

// The CH422G expander and GT911 touch controller share this bus.
#define MICROPY_HW_I2C0_SCL (9)
#define MICROPY_HW_I2C0_SDA (8)
