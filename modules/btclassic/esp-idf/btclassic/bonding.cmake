# General Bonding for Classic pairing (bonding.c): the board keeps the link
# key of every pairing, so it asks the other device to keep it too, and the
# next connect needs no pairing. It wraps an internal function at link time,
# so it's on only for the ESP-IDF versions it was written against.
#
#   btclassic_bonding(<target> <path of bonding.c>)

function(btclassic_bonding target file)
    set(known "5.5" "6.1")
    set(version "${IDF_VERSION_MAJOR}.${IDF_VERSION_MINOR}")
    if(NOT version IN_LIST known)
        message(WARNING "btclassic: Classic pairing asks for no bonding on ESP-IDF ${version}")
        return()
    endif()
    idf_build_get_property(idf_path IDF_PATH)
    set(bt ${idf_path}/components/bt)
    set_source_files_properties(${file} DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR} ${CMAKE_SOURCE_DIR} PROPERTIES INCLUDE_DIRECTORIES
        "${bt}/common/btc/include;${bt}/common/include;${bt}/host/bluedroid/common/include;${bt}/host/bluedroid/stack/include;${bt}/host/bluedroid/bta/include")
    get_target_property(type ${target} TYPE)
    if(type STREQUAL "INTERFACE_LIBRARY")
        set(scope INTERFACE)
        target_sources(${target} INTERFACE ${file})
    else()
        set(scope PUBLIC)
        target_sources(${target} PRIVATE ${file})
    endif()
    # -u pulls the wrapper in from a component's archive, which nothing else
    # in it would otherwise reach.
    target_link_libraries(${target} ${scope} "-Wl,--wrap=bta_dm_co_io_req" "-Wl,-u,__wrap_bta_dm_co_io_req")
endfunction()
