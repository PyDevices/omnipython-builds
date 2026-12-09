# Bluedroid sizes its OBEX and GOEP tables for one profile at a time: three
# OBEX connections, three GOEP client connections and eight L2CAP
# registrations. btclassic runs several at once against one phone. The audio
# sink's cover art, the phone book and Messages each hold a GOEP client over
# L2CAP, and Messages adds a notification server the phone connects to. With
# all three open, Object Push couldn't send at all: there was no fourth GOEP
# client, no OBEX connection left, and its L2CAP link had no registration.
#
# So the build gives Bluedroid room for all of them at once: four GOEP
# clients (cover art, phone book, Messages, Object Push), six OBEX
# connections (those four, the notifications Messages takes in and the file
# Object Push takes in), and twelve L2CAP registrations (the five Bluedroid
# makes at start, the four clients above, and HID's two with one to spare).
# Every table is internal to ESP-IDF's bt component and each entry is a few
# dozen bytes. bt_target.h sets these only where they aren't set already.
#
# The SDP database is the same: six records, which the profiles a speaker
# runs (audio sink, remote control, hands-free, Messages) fill, so Object
# Push couldn't listen while a speaker ran. Ten leaves room for Object Push, a Service and HID. Each record
# is about 600 bytes, from Bluedroid's heap.
function(btclassic_obex_slots)
    if(NOT CONFIG_BT_BLUEDROID_ENABLED OR NOT CONFIG_BT_GOEPC_ENABLED)
        return()
    endif()
    if(NOT TARGET __idf_bt)
        message(FATAL_ERROR "btclassic: ESP-IDF's bt component isn't a target yet, so its OBEX "
            "tables can't grow, and Object Push couldn't send while Messages is open (obex_slots.cmake)")
    endif()
    target_compile_definitions(__idf_bt PRIVATE
        OBEX_MAX_CONNECTION=6
        GOEPC_MAX_CONNECTION=4
        MAX_L2CAP_CLIENTS=12
        SDP_MAX_RECORDS=10)
endfunction()
