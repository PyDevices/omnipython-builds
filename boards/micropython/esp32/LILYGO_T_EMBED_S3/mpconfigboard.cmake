include(boards/mpconfigboard_esp32s3_common.cmake)

list(APPEND SDKCONFIG_DEFAULTS
    boards/sdkconfig.flash_qio_80m
    boards/sdkconfig.csi
    boards/sdkconfig.240mhz
    boards/sdkconfig.spiram_oct
)

# The T_EMBED compatibility variant supplies its flash size and applies the
# board tuning after the shared S3 and module fragments.
if(NOT MICROPY_BOARD_VARIANT)
    list(APPEND SDKCONFIG_DEFAULTS
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.flash
        ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.board
    )
endif()

set(MICROPY_FROZEN_MANIFEST ${CMAKE_CURRENT_LIST_DIR}/manifest.py)
# throwaway: scope check
