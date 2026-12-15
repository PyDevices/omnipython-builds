list(APPEND SDKCONFIG_DEFAULTS
    boards/sdkconfig.240mhz
    boards/sdkconfig.spiram_oct
    ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.jtag_coredump
)

# Leave the S3's USB PHY with Serial-JTAG for on-chip debugging and the REPL.
list(APPEND MICROPY_DEF_BOARD MICROPY_HW_ENABLE_USBDEV=0)
