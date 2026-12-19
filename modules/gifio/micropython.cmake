# gifio CMake glue (see micropython.mk).
set(GIFIO_DIR ${CMAKE_CURRENT_LIST_DIR}/src)
set(GIFIO_ANIMATEDGIF ${CMAKE_CURRENT_LIST_DIR}/third_party/animatedgif)

# --- which gifio this firmware was built from ---------------------------
# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as <module>.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE GIFIO_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT GIFIO_REVISION)
    set(GIFIO_REVISION "unknown")
endif()

add_library(usermod_gifio INTERFACE)
target_compile_definitions(usermod_gifio INTERFACE GIFIO_REVISION=\"${GIFIO_REVISION}\")
target_include_directories(usermod_gifio INTERFACE ${GIFIO_DIR} ${GIFIO_ANIMATEDGIF})
target_sources(usermod_gifio INTERFACE
    ${GIFIO_DIR}/mod_gifio.c
    ${GIFIO_DIR}/gifio_core.c
    ${GIFIO_ANIMATEDGIF}/gif.c
)
target_link_libraries(usermod INTERFACE usermod_gifio)
