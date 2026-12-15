# The Pico SDK board header supplies the flash size, PSRAM and RM2 wiring.
set(PICO_BOARD "pimoroni_pico_plus2_w_rp2350")
set(PICO_PLATFORM "rp2350")
set(PICO_NUM_GPIOS 48)

set(MICROPY_HW_ENABLE_PSRAM 1)
set(MICROPY_HW_PSRAM_CS_PIN 47)

set(MICROPY_PY_LWIP ON)
set(MICROPY_PY_NETWORK_CYW43 ON)
set(MICROPY_PY_BLUETOOTH ON)
set(MICROPY_BLUETOOTH_BTSTACK ON)
set(MICROPY_PY_BLUETOOTH_CYW43 ON)
set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)

# Leave 3 MiB for stock firmware. A build can set its own filesystem size.
if(NOT DEFINED MICROPY_HW_FLASH_STORAGE_BYTES)
    set(MICROPY_HW_FLASH_STORAGE_BYTES 13631488)
endif()

# Keep the RM2 PIO bus at half the system clock.
list(APPEND MICROPY_DEF_BOARD
    CYW43_PIO_CLOCK_DIV_INT=2
    CYW43_PIO_CLOCK_DIV_FRAC8=0
)
