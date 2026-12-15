// SPDX-License-Identifier: MIT

#include <assert.h>
#include <stdbool.h>
#include <stdio.h>

static bool initialized;
static bool mounted;
static unsigned mount_reads;

#if EXPECT_SHARED
static bool tud_inited(void) {
    return initialized;
}

static bool tud_mounted(void) {
    mount_reads++;
    return mounted;
}
#endif

#include "usbhost_device_port.h"

int main(void) {
    assert(USBHOST_HOST_TAKES_DEVICE == EXPECT_SHARED);

    // Even a stale mounted flag doesn't count with the device stack stopped.
    mounted = true;
    assert(!usbhost_device_port_mounted());
    assert(mount_reads == 0);

    // Startup can proceed before a host configures the device and after it
    // unmounts it. Only a mount on the controller being taken blocks startup.
    initialized = true;
    mounted = false;
    assert(!usbhost_device_port_mounted());
    mounted = true;
    assert(usbhost_device_port_mounted() == EXPECT_SHARED);
    mounted = false;
    assert(!usbhost_device_port_mounted());
    assert(mount_reads == (EXPECT_SHARED ? 3 : 0));

    initialized = false;
    mounted = true;
    assert(!usbhost_device_port_mounted());
    assert(mount_reads == (EXPECT_SHARED ? 3 : 0));

    puts("test_device_port: all passed");
    return 0;
}
