// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// Bluedroid in ESP-IDF 5.5 and 6.1 keeps the link key of every Classic
// pairing, but tells the other device not to keep it. A pairing the board
// starts during a connect (AudioSource.connect(), say) asks for No Bonding,
// and so does its answer to a device that pairs during a connect of its own.
// A peer such as BlueZ then throws its key away, and every later connect
// pairs again. Bluedroid leaves adding the bonding bit to the application,
// in bta_dm_co_io_req(), which does nothing in ESP-IDF's build. This wraps
// it, at link time (--wrap=bta_dm_co_io_req), to ask for General Bonding,
// keeping the MITM bit, so both sides keep the key. Dedicated Bonding, which
// Bluedroid sets itself when either side pairs on purpose, is left alone.

#include "bta/bta_api.h"

void __real_bta_dm_co_io_req(BD_ADDR bd_addr, tBTA_IO_CAP *p_io_cap,
    tBTA_OOB_DATA *p_oob_data, tBTA_AUTH_REQ *p_auth_req, BOOLEAN is_orig);

void __wrap_bta_dm_co_io_req(BD_ADDR bd_addr, tBTA_IO_CAP *p_io_cap,
    tBTA_OOB_DATA *p_oob_data, tBTA_AUTH_REQ *p_auth_req, BOOLEAN is_orig) {
    __real_bta_dm_co_io_req(bd_addr, p_io_cap, p_oob_data, p_auth_req, is_orig);
    if (!(*p_auth_req & BTA_AUTH_DD_BOND)) {
        *p_auth_req |= BTA_AUTH_GEN_BOND;
    }
}
