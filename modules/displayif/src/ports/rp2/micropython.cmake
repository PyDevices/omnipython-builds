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
