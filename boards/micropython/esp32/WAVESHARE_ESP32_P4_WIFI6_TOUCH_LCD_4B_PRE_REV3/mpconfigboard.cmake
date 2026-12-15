include(boards/mpconfigboard_esp32p4_common.cmake)

# The compatibility build adds the upstream variant and applies product
# tuning after the shared and module defaults.
if(NOT MICROPY_BOARD_VARIANT)
    include(boards/ESP32_GENERIC_P4/mpconfigvariant_PRE_REV3_C6_WIFI.cmake)
    list(FILTER MICROPY_DEF_BOARD EXCLUDE REGEX "^MICROPY_HW_BOARD_NAME=")
    list(APPEND SDKCONFIG_DEFAULTS
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.flash
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.board
    )
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
