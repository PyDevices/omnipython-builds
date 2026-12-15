// USB host on the USB-A socket, for usbhost's TinyUSB engine: TinyUSB's host
// stack on OTG_HS (root port 1) through its internal full-speed PHY, beside
// the device on USB-C (root port 0). Root port 1 gets no mode, so boot starts
// only the device, and usb.core.start() starts the host. No DMA: the M7's
// data cache would need every buffer cleaned and invalidated.
#define CFG_TUH_ENABLED             (1)
#define CFG_TUH_MAX_SPEED           (OPT_MODE_FULL_SPEED)
#define CFG_TUH_DWC2_SLAVE_ENABLE   (1)
#define CFG_TUH_DWC2_DMA_ENABLE     (0)
#define CFG_TUH_HUB                 (1)
#define CFG_TUH_DEVICE_MAX          (4)
#define CFG_TUH_API_EDPT_XFER       (1)
#define CFG_TUH_ENUMERATION_BUFSIZE (1024)
#define USBHOST_TUH_RHPORT          (1)
#define MICROPY_BOARD_PENDSV_ENTRIES PENDSV_DISPATCH_USBHOST,

// A running host turns on the socket's 5 V switch.
#define USBHOST_TUH_VBUS_PIN        (pin_A15)

// os.dupterm_notify(), which bledev's BLE REPL calls so a Ctrl-C sent over
// Bluetooth interrupts a running program.
#define MICROPY_PY_OS_DUPTERM_NOTIFY (1)
