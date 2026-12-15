include(boards/mpconfigboard_esp32_common.cmake)

list(APPEND SDKCONFIG_DEFAULTS
    boards/sdkconfig.csi
    boards/sdkconfig.spiram_esp32
)

# The compatibility variant sets its flash size separately and applies its
# board tuning after the shared and module fragments.
if(NOT MICROPY_BOARD_VARIANT)
    list(APPEND SDKCONFIG_DEFAULTS
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.flash
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.board
    )
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
