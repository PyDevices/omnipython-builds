# rp2 CMake glue.

add_library(displayif_rp2 INTERFACE)
target_include_directories(displayif_rp2 INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/rp2
    ${MICROPY_PORT_DIR}
)
target_link_libraries(usermod INTERFACE displayif_rp2)

target_sources(displayif_rp2 INTERFACE
    ${DISPLAYIF_MOD_DIR}/src/ports/rp2/rgbmatrix_pm.c
    ${DISPLAYIF_MOD_DIR}/src/ports/rp2/mod_i80bus.c
    ${DISPLAYIF_MOD_DIR}/src/ports/common/notimpl/mod_dotclockframebuffer.c
    ${DISPLAYIF_MOD_DIR}/src/ports/common/notimpl/mod_mipidsi.c
    ${DISPLAYIF_MOD_DIR}/src/ports/common/notimpl/mod_qspibus.c
)

target_compile_definitions(displayif_rp2 INTERFACE
    DISPLAYIF_STUB_DOTCLOCKFRAMEBUFFER_MSG="RP2040 has no native RGB LCD scanout"
    DISPLAYIF_STUB_MIPIDSI_MSG="RP2040 has no MIPI DSI host"
    DISPLAYIF_STUB_QSPIBUS_MSG="qspibus not supported on rp2"
)

target_link_libraries(displayif_rp2 INTERFACE
    hardware_pwm
    hardware_irq
    hardware_pio
    hardware_dma
    hardware_gpio
    hardware_interp
    hardware_sync_spin_lock
    pico_stdlib
    pico_multicore
    pico_util
)
