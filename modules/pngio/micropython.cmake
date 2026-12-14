# pngio CMake glue (see micropython.mk).
set(PNGIO_DIR ${CMAKE_CURRENT_LIST_DIR}/src)

# --- which pngio this firmware was built from ---------------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE PNGIO_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT PNGIO_REVISION)
    set(PNGIO_REVISION "unknown")
endif()

add_library(usermod_pngio INTERFACE)
target_compile_definitions(usermod_pngio INTERFACE PNGIO_REVISION=\"${PNGIO_REVISION}\")
target_include_directories(usermod_pngio INTERFACE ${PNGIO_DIR})
target_sources(usermod_pngio INTERFACE
    ${PNGIO_DIR}/mod_pngio.c
    ${PNGIO_DIR}/pngio_core.c
)
target_link_libraries(usermod INTERFACE usermod_pngio)

# The LVGL image decoder (lvgl_decoder.c) is built only when LVGL is in this
# build: when USER_C_MODULES names omnipython-lvgl's ports/micropython.
# Override with -DPNGIO_LVGL=ON/OFF. Putting LV_USE_LODEPNG=0 on the shared
# `usermod` target exposes it to every usermod source, including LVGL's own
# objects, regardless of the order USER_C_MODULES was listed in.
if(NOT DEFINED PNGIO_LVGL)
    set(PNGIO_LVGL OFF)
    foreach(_pngio_mod ${USER_C_MODULES})
        if(NOT IS_DIRECTORY "${_pngio_mod}")
            get_filename_component(_pngio_mod "${_pngio_mod}" DIRECTORY)
        endif()
        if(EXISTS "${_pngio_mod}/../../generated/lvgl_micropython.c")
            set(PNGIO_LVGL ON)
        endif()
    endforeach()
endif()

if(PNGIO_LVGL)
    target_compile_definitions(usermod_pngio INTERFACE PNGIO_LVGL_DECODER=1)
    target_compile_definitions(usermod INTERFACE LV_USE_LODEPNG=0)
    target_sources(usermod_pngio INTERFACE
        ${PNGIO_DIR}/lvgl_decoder.c
    )
endif()
