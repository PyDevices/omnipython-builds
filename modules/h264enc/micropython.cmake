# h264enc: the ESP32-P4's hardware H.264 encoder, fed RGB565 through the PPA.
# build_mp.py adds components/h264enc_esp_h264 to EXTRA_COMPONENT_DIRS; that
# component's idf_component.yml has the component manager fetch Espressif's
# esp_h264, which then exists as espressif__esp_h264. The usermod sources are
# also compiled in the executable's own target, which sees only what is linked
# here, so the headers' components are named explicitly. Every other port and
# chip skips it whole, so `all` needs no exception for it. CircuitPython
# builds it through micropython.mk, with esp_h264 fetched by build_mp.py.
if(ESP_PLATFORM AND IDF_TARGET STREQUAL "esp32p4")
    # --- which h264enc this firmware was built from ---------------------------
    # Computed at build time from this repo's own git, never stored; "unknown" when
    # there is no git (a tarball). Read on a target as <module>.__revision__.
    execute_process(
        COMMAND git -C ${CMAKE_CURRENT_LIST_DIR} describe --always --dirty --abbrev=7
        OUTPUT_VARIABLE H264ENC_REVISION
        OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET)
    if(NOT H264ENC_REVISION)
        set(H264ENC_REVISION "unknown")
    endif()
    # module_api.h and module_api_head.h are the natmod kit's (natmod/include in
    # PyDevices/micropython-natmod). build.py sets MODULE_API_DIR to that folder, as
    # an environment variable; without it they are looked for in
    # modules/.micropython-natmod.
    if(NOT MODULE_API_DIR)
        if(DEFINED ENV{MODULE_API_DIR})
            set(MODULE_API_DIR $ENV{MODULE_API_DIR})
        else()
            set(MODULE_API_DIR ${CMAKE_CURRENT_LIST_DIR}/../.micropython-natmod/natmod/include)
        endif()
    endif()

    add_library(usermod_h264enc INTERFACE)
    target_compile_definitions(usermod_h264enc INTERFACE H264ENC_REVISION=\"${H264ENC_REVISION}\")
    target_sources(usermod_h264enc INTERFACE ${CMAKE_CURRENT_LIST_DIR}/src/mod_h264enc.c)
    target_include_directories(usermod_h264enc INTERFACE
        ${MODULE_API_DIR}
        ${CMAKE_CURRENT_LIST_DIR}/../pixelops/src
        ${CMAKE_CURRENT_LIST_DIR}/src
    )
    target_link_libraries(usermod_h264enc INTERFACE idf::espressif__esp_h264
        idf::esp_timer idf::esp_mm)
    target_link_libraries(usermod INTERFACE usermod_h264enc)
elseif(ESP_PLATFORM)
    message(STATUS
        "h264enc: skipped -- builds only on the ESP32-P4. "
        "The firmware builds without the h264enc module.")
endif()
