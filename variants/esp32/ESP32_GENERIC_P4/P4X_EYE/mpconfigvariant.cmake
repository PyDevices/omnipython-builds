# Keep the P4X_EYE selector and its hosted Wi-Fi defaults. The product
# sdkconfig overrides the upstream pin preset after the module defaults.
include(boards/ESP32_GENERIC_P4/mpconfigvariant_C6_WIFI.cmake)

list(FILTER MICROPY_DEF_BOARD EXCLUDE REGEX "^MICROPY_HW_BOARD_NAME=")
list(APPEND MICROPY_DEF_BOARD
    MICROPY_HW_BOARD_NAME="Espressif ESP32-P4X-EYE"
)
