// SPDX-FileCopyrightText: 2026 Brad Barnett
//
// SPDX-License-Identifier: MIT

// File Transfer Profile client. Keep one response packet until Python has
// consumed it, then ask the peer for the next packet.

#include <string.h>

#include "btstack.h"
#include "classic/goep_client.h"
#include "classic/obex_parser.h"

#include "btc_btstack.h"

static const uint8_t ftp_target[] = {
    0xf9, 0xec, 0x7b, 0xc4, 0x95, 0x3c, 0x11, 0xd2,
    0x98, 0x4e, 0x52, 0x54, 0x00, 0xdc, 0x9e, 0x09,
};

typedef enum {
    FTP_IDLE,
    FTP_OPENING,
    FTP_SEND,
    FTP_REPLY,
    FTP_CHUNK,
    FTP_READY,
    FTP_CLOSING,
} ftp_state_t;

static struct {
    goep_client_t client;
    obex_parser_t parser;
    ftp_state_t state;
    btc_ftp_op_t op;
    uint16_t cid;
    uint16_t peer_max;
    int result;
    bool cancelled;
    bool first;
    bool more;
    bool overflow;
    uint8_t connection_id[4];
    uint8_t name[BTC_FTP_NAME_MAX];
    size_t name_len;
    uint8_t body[1024];
    size_t length;
} ftp;

// Allow older RFCOMM servers and FTP 1.3 servers that advertise GOEP over L2CAP.
static _Alignas(16) uint8_t ertm_buffer[4400];
static l2cap_ertm_config_t ertm_config = { 1, 2, 2000, 12000, 1000, 2, 2, 1 };

static void close_bearer(int result) {
    ftp.result = result;
    ftp.state = FTP_CLOSING;
    goep_client_disconnect(ftp.cid);
}

static void send_next(void) {
    ftp.length = 0;
    ftp.overflow = false;
    ftp.state = FTP_SEND;
    goep_client_request_can_send_now(ftp.cid);
}

static bool reading_body(void) {
    return ftp.op == BTC_FTP_GET || ftp.op == BTC_FTP_LIST;
}

static void on_header(void *user, uint8_t id, uint16_t total, uint16_t offset,
    const uint8_t *data, uint16_t len) {
    (void)user;
    if (ftp.op == BTC_FTP_CONNECT && id == OBEX_HEADER_CONNECTION_ID) {
        if (obex_parser_header_store(ftp.connection_id, sizeof(ftp.connection_id),
            total, offset, data, len) == OBEX_PARSER_HEADER_COMPLETE) {
            goep_client_set_connection_id(ftp.cid, big_endian_read_32(ftp.connection_id, 0));
        }
    }
    if (reading_body() && (id == OBEX_HEADER_BODY || id == OBEX_HEADER_END_OF_BODY)) {
        if (len > sizeof(ftp.body) - ftp.length) {
            ftp.overflow = true;
            return;
        }
        memcpy(ftp.body + ftp.length, data, len);
        ftp.length += len;
    }
}

static void send_request(void) {
    uint8_t opcode;
    switch (ftp.op) {
        case BTC_FTP_CONNECT:
            opcode = OBEX_OPCODE_CONNECT;
            goep_client_request_create_connect(ftp.cid, OBEX_VERSION, 0, sizeof(ftp.body));
            goep_client_header_add_target(ftp.cid, ftp_target, sizeof(ftp_target));
            break;
        case BTC_FTP_DISCONNECT:
            opcode = OBEX_OPCODE_DISCONNECT;
            goep_client_request_create_disconnect(ftp.cid);
            break;
        case BTC_FTP_CHDIR:
        case BTC_FTP_UP:
            opcode = OBEX_OPCODE_SETPATH;
            // Bit 1 forbids creating a folder. Bit 0 goes to the parent.
            goep_client_request_create_set_path(ftp.cid, ftp.op == BTC_FTP_UP ? 3 : 2);
            if (ftp.op == BTC_FTP_CHDIR) {
                goep_client_header_add_variable(ftp.cid, OBEX_HEADER_NAME, ftp.name, ftp.name_len);
            }
            break;
        default:
            opcode = OBEX_OPCODE_GET;
            goep_client_request_create_get(ftp.cid);
            if (ftp.first && ftp.op == BTC_FTP_LIST) {
                goep_client_header_add_type(ftp.cid, "x-obex/folder-listing");
            } else if (ftp.first) {
                goep_client_header_add_variable(ftp.cid, OBEX_HEADER_NAME, ftp.name, ftp.name_len);
            }
            ftp.first = false;
            break;
    }
    obex_parser_init_for_response(&ftp.parser, opcode, on_header, NULL);
    ftp.state = FTP_REPLY;
    if (goep_client_execute(ftp.cid) != ERROR_CODE_SUCCESS) {
        close_bearer(BTC_ERR_FAIL);
    }
}

static void on_response(void) {
    obex_parser_operation_info_t info;
    obex_parser_get_operation_info(&ftp.parser, &info);
    uint8_t code = info.response_code;
    ftp.result = code == OBEX_RESP_SUCCESS ? BTC_OK : code;
    if (ftp.op == BTC_FTP_CONNECT) {
        if (code != OBEX_RESP_SUCCESS || info.max_packet_length < 255) {
            close_bearer(code == OBEX_RESP_SUCCESS ? BTC_ERR_FAIL : code);
            return;
        }
        ftp.peer_max = btstack_min(info.max_packet_length, ftp.client.bearer_mtu);
    } else if (ftp.op == BTC_FTP_DISCONNECT) {
        close_bearer(ftp.result);
        return;
    } else if (reading_body() && (code == OBEX_RESP_SUCCESS || code == OBEX_RESP_CONTINUE)) {
        if (ftp.overflow) {
            close_bearer(BTC_ERR_FAIL);
            return;
        }
        ftp.more = code == OBEX_RESP_CONTINUE;
        ftp.result = BTC_OK;
        ftp.state = FTP_CHUNK;
        return;
    }
    ftp.state = FTP_READY;
}

static void on_client(uint8_t type, uint16_t channel, uint8_t *packet, uint16_t size) {
    if (type == GOEP_DATA_PACKET && channel == ftp.cid && ftp.state == FTP_REPLY) {
        obex_parser_object_state_t state = obex_parser_process_data(&ftp.parser, packet, size);
        if (state == OBEX_PARSER_OBJECT_STATE_COMPLETE) {
            on_response();
        } else if (state != OBEX_PARSER_OBJECT_STATE_INCOMPLETE) {
            close_bearer(BTC_ERR_FAIL);
        }
        return;
    }
    if (type != HCI_EVENT_PACKET || hci_event_packet_get_type(packet) != HCI_EVENT_GOEP_META) {
        return;
    }
    switch (hci_event_goep_meta_get_subevent_code(packet)) {
        case GOEP_SUBEVENT_CONNECTION_OPENED: {
            uint8_t status = goep_subevent_connection_opened_get_status(packet);
            ftp.cid = goep_subevent_connection_opened_get_goep_cid(packet);
            if (status != ERROR_CODE_SUCCESS) {
                ftp.state = FTP_IDLE;
                ftp.cid = 0;
                ftp.result = status == SDP_SERVICE_NOT_FOUND ? BTC_FTP_NO_SERVICE : BTC_ERR_FAIL;
            } else if (ftp.cancelled) {
                close_bearer(BTC_ERR_STATE);
            } else {
                send_next();
            }
            break;
        }
        case GOEP_SUBEVENT_CAN_SEND_NOW:
            if (ftp.state == FTP_SEND) {
                send_request();
            }
            break;
        case GOEP_SUBEVENT_CONNECTION_CLOSED:
            if (ftp.state != FTP_CLOSING) {
                ftp.result = BTC_ERR_STATE;
            }
            ftp.state = FTP_IDLE;
            ftp.cid = 0;
            break;
        default:
            break;
    }
}

int btc_ftp_connect(const uint8_t *addr) {
    if (!btc_radio_active() || ftp.state != FTP_IDLE) {
        return BTC_ERR_STATE;
    }
    bd_addr_t peer;
    if (addr) {
        memcpy(peer, addr, sizeof(peer));
    } else if (!btc_radio_last_peer(peer)) {
        btc_addr_t paired[1];
        if (btc_radio_paired(paired, 1) < 1) {
            return BTC_ERR_STATE;
        }
        memcpy(peer, paired[0], sizeof(peer));
    }
    btc_rfcomm_init_once();
    btc_goep_init_once();
    ftp.op = BTC_FTP_CONNECT;
    ftp.state = FTP_OPENING;
    ftp.cancelled = false;
    if (goep_client_connect(&ftp.client, &ertm_config, ertm_buffer, sizeof(ertm_buffer),
        on_client, peer, BLUETOOTH_SERVICE_CLASS_OBEX_FILE_TRANSFER, 0, &ftp.cid) != ERROR_CODE_SUCCESS) {
        ftp.state = FTP_IDLE;
        return BTC_ERR_FAIL;
    }
    return BTC_OK;
}

int btc_ftp_request(btc_ftp_op_t op, const uint8_t *name, size_t name_len) {
    btc_radio_active();
    if (ftp.state == FTP_IDLE) {
        if (op == BTC_FTP_DISCONNECT) {
            ftp.result = BTC_OK;
            return BTC_OK;
        }
        return BTC_ERR_STATE;
    }
    if (ftp.state != FTP_READY) {
        return BTC_ERR_STATE;
    }
    if (name_len > sizeof(ftp.name) || (name_len && name_len + 13 > ftp.peer_max)) {
        return BTC_ERR_ARG;
    }
    if (name_len) {
        memcpy(ftp.name, name, name_len);
    }
    ftp.name_len = name_len;
    ftp.op = op;
    ftp.first = true;
    send_next();
    return BTC_OK;
}

bool btc_ftp_poll(int *result, const uint8_t **data, size_t *len) {
    btc_radio_active(); // Notice if BLE has taken the shared host down.
    *result = ftp.result;
    *data = ftp.state == FTP_CHUNK ? ftp.body : NULL;
    *len = ftp.state == FTP_CHUNK ? ftp.length : 0;
    return ftp.state == FTP_CHUNK || ftp.state == FTP_READY || ftp.state == FTP_IDLE;
}

int btc_ftp_advance(void) {
    if (ftp.state != FTP_CHUNK) {
        return BTC_ERR_STATE;
    }
    if (!ftp.more) {
        ftp.state = FTP_READY;
        return BTC_OK;
    }
    send_next();
    return 1;
}

void btc_ftp_cancel(void) {
    if (ftp.state == FTP_OPENING) {
        // GOEP has no bearer to disconnect until SDP and the open finish.
        ftp.cancelled = true;
    } else if (ftp.state == FTP_SEND || ftp.state == FTP_REPLY || ftp.state == FTP_CHUNK) {
        close_bearer(BTC_ERR_STATE);
    }
}

void btc_ftp_deinit(void) {
    if (ftp.state == FTP_READY) {
        close_bearer(BTC_OK);
    } else {
        btc_ftp_cancel();
    }
}

void btc_ftp_radio_lost(void) {
    ftp.state = FTP_IDLE;
    ftp.cid = 0;
    ftp.result = BTC_ERR_STATE;
}
