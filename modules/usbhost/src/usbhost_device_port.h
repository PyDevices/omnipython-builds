// SPDX-License-Identifier: MIT

#ifndef USBHOST_DEVICE_PORT_H
#define USBHOST_DEVICE_PORT_H

#include <stdbool.h>

#if defined(MICROPY_HW_ENABLE_USBDEV) && MICROPY_HW_ENABLE_USBDEV
// Whether starting the host takes the controller the device stack runs on.
// The host runs on the P4's high-speed controller (peripheral_map BIT0 in
// usbhost_host_task), which TinyUSB numbers port 1, and on the one controller
// every other chip has. A P4 board built with MICROPY_HW_USB_HS (0) runs its
// device on the full-speed controller, TinyUSB's port 0, which the host
// never touches.
#if defined(CONFIG_IDF_TARGET_ESP32P4) && TUD_OPT_RHPORT == 0 && !MICROPY_HW_USB_RUNTIME_PORT
#define USBHOST_HOST_TAKES_DEVICE (0)
#else
#define USBHOST_HOST_TAKES_DEVICE (1)
#endif
#else
#define USBHOST_HOST_TAKES_DEVICE (0)
#endif

static inline bool usbhost_device_port_mounted(void) {
    #if USBHOST_HOST_TAKES_DEVICE
    #if MICROPY_HW_USB_RUNTIME_PORT
    if (mp_usbd_rhport() == 0) {
        return false;
    }
    #endif
    return tud_inited() && tud_mounted();
    #else
    return false;
    #endif
}

#endif // USBHOST_DEVICE_PORT_H
