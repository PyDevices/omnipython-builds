include(boards/mpconfigboard_esp32p4_common.cmake)

# The full-speed USB compatibility variants add their own C6 Wi-Fi setup.
if(NOT MICROPY_BOARD_VARIANT)
    include(boards/ESP32_GENERIC_P4/mpconfigvariant_C6_WIFI.cmake)
    list(FILTER MICROPY_DEF_BOARD EXCLUDE REGEX "^MICROPY_HW_BOARD_NAME=")
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
