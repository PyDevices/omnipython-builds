# pymunk CMake glue (see micropython.mk).
set(PYMUNK_DIR ${CMAKE_CURRENT_LIST_DIR}/src)
set(PYMUNK_CP_DIR ${CMAKE_CURRENT_LIST_DIR}/vendor/chipmunk)

# Computed at build time from this repo's own git, never stored; "unknown" when
# there is no git (a tarball). Read on a target as pymunk.__revision__.
execute_process(
    COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
    OUTPUT_VARIABLE PYMUNK_REVISION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    ERROR_QUIET)
if(NOT PYMUNK_REVISION)
    set(PYMUNK_REVISION "unknown")
endif()

file(GLOB PYMUNK_CP_SRC ${PYMUNK_CP_DIR}/src/*.c)

add_library(usermod_pymunk INTERFACE)
target_compile_definitions(usermod_pymunk INTERFACE
    PYMUNK_REVISION=\"${PYMUNK_REVISION}\"
)
target_include_directories(usermod_pymunk INTERFACE ${PYMUNK_DIR})
# Chipmunk's headers as system headers, as in micropython.mk: a board built under
# -Werror=undef refuses the macros they test that only Apple defines.
target_include_directories(usermod_pymunk SYSTEM INTERFACE ${PYMUNK_CP_DIR}/include)
target_sources(usermod_pymunk INTERFACE ${PYMUNK_DIR}/mod_pymunk.c ${PYMUNK_CP_SRC})
target_link_libraries(usermod INTERFACE usermod_pymunk)

# Chipmunk is upstream's code: no warnings on its sources (see micropython.mk).
# NDEBUG and single precision are set per file, as in micropython.mk: a target
# definition would reach the whole firmware and turn off its assert()s.
set_source_files_properties(${PYMUNK_CP_SRC} PROPERTIES
    COMPILE_OPTIONS "-w"
    COMPILE_DEFINITIONS "NDEBUG;CP_USE_DOUBLES=0")
set_source_files_properties(${PYMUNK_DIR}/mod_pymunk.c PROPERTIES
    COMPILE_DEFINITIONS "NDEBUG;CP_USE_DOUBLES=0")
