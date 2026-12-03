/*
 * Minimal MIT ATT client and GATT service discovery over the CMI ACL path.
 *
 * The controller gives the host an H:4 ACL stream.  This module frames an
 * ATT PDU in an L2CAP header (length + CID 0x0004), sends it through the
 * host->CMAC ACL class, and reassembles the reply from the controller's ACL
 * fragments.  On top of ATT it runs just enough GATT to enumerate primary
 * services and their characteristics, plus single reads and writes.
 *
 * The exact host->CMAC ACL envelope (a0 = 0x0801, a1 = 0, a2 = connection
 * handle, payload = L2CAP PDU) is an inference: the stock payload contains
 * no captured ACL transmit path.  It is isolated in acl_send() so it can be
 * corrected without touching ATT/GATT.  No part of this has run on hardware.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef BLE_ATT_H
#define BLE_ATT_H

#include "cmac_cmi.h"

#include <stdint.h>

#define BLE_ATT_CID          0x0004u
#define BLE_ATT_MTU_DEFAULT  23u
#define BLE_ATT_MTU_REQUEST  185u
#define BLE_ATT_MTU_MAX      185u
#define BLE_ATT_MAX_PDU      184u   /* MTU - 1 */

#define BLE_ATT_MAX_SERVICES 8u
#define BLE_ATT_MAX_CHARS    16u

/* ATT opcodes used by the client. */
#define BLE_ATT_OP_ERROR_RSP       0x01u
#define BLE_ATT_OP_MTU_REQ         0x02u
#define BLE_ATT_OP_MTU_RSP         0x03u
#define BLE_ATT_OP_FIND_INFO_REQ   0x04u
#define BLE_ATT_OP_FIND_INFO_RSP   0x05u
#define BLE_ATT_OP_READ_BY_TYPE_REQ 0x08u
#define BLE_ATT_OP_READ_BY_TYPE_RSP 0x09u
#define BLE_ATT_OP_READ_REQ        0x0Au
#define BLE_ATT_OP_READ_RSP        0x0Bu
#define BLE_ATT_OP_READ_BY_GROUP_REQ 0x10u
#define BLE_ATT_OP_READ_BY_GROUP_RSP 0x11u
#define BLE_ATT_OP_WRITE_REQ         0x12u
#define BLE_ATT_OP_WRITE_RSP         0x13u
#define BLE_ATT_OP_NOTIFY           0x1Bu
#define BLE_ATT_OP_INDICATE         0x1Du
#define BLE_ATT_OP_CONFIRM          0x1Eu

/* Common GATT declaration UUIDs. */
#define BLE_GATT_UUID_PRIMARY_SERVICE 0x2800u
#define BLE_GATT_UUID_CHARACTERISTIC  0x2803u
#define BLE_GATT_UUID_CCCD            0x2902u

/* ATT error codes we distinguish. */
#define BLE_ATT_ERR_INVALID_HANDLE   0x01u
#define BLE_ATT_ERR_READ_NOT_ALLOWED 0x02u
#define BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND 0x0Au

typedef struct {
    uint16_t handle;
    uint8_t  uuid_len;         /* 2 or 16 */
    uint16_t uuid16;
    uint8_t  uuid128[16];      /* little-endian as sent on the air */
} ble_att_uuid_t;

typedef struct {
    uint16_t start;
    uint16_t end;
    ble_att_uuid_t uuid;
} ble_att_service_t;

typedef struct {
    uint16_t decl_handle;
    uint16_t value_handle;
    uint8_t  service;          /* index into ble_gatt_t.services */
    uint8_t  properties;
    ble_att_uuid_t uuid;
} ble_att_char_t;

/* One complete ATT PDU: opcode plus the bytes after it. */
typedef struct {
    uint8_t  opcode;
    uint16_t len;
    uint8_t  data[BLE_ATT_MAX_PDU];
} ble_att_msg_t;

typedef struct {
    cmi_t   *cmi;
    uint16_t conn_handle;
    uint16_t mtu;

    uint8_t  tx_frame[CMI_FRAME_HDR + 4u + BLE_ATT_MAX_PDU];
    uint8_t  ctl_frame[CMI_FRAME_HDR + 4u + 1u];
    cmi_stream_t stream;
    cmi_l2cap_rx_t rx;

    uint8_t  pending;          /* a request is in flight */
    uint8_t  req_opcode;
    uint16_t req_handle;
    ble_att_msg_t msg;         /* last complete PDU */
} ble_att_t;

typedef enum {
    BLE_GATT_IDLE = 0,
    BLE_GATT_WAIT_MTU,
    BLE_GATT_WAIT_SERVICES,
    BLE_GATT_WAIT_CHARS,
    BLE_GATT_DONE,
    BLE_GATT_ERROR
} ble_gatt_state;

typedef struct {
    ble_att_t att;
    ble_gatt_state state;

    uint16_t range_start;
    uint16_t range_end;
    uint16_t last_end;
    uint8_t  service_index;
    uint8_t  service_count;
    uint8_t  char_count;

    ble_att_service_t services[BLE_ATT_MAX_SERVICES];
    ble_att_char_t chars[BLE_ATT_MAX_CHARS];
} ble_gatt_t;

/* Bind to a live CMI transport and the connection handle reported by LE
 * Connection Complete.  The MTU starts at the ATT default (23). */
int ble_att_attach(ble_att_t *a, cmi_t *cmi, uint16_t conn_handle);

/* Send a raw ATT PDU in one L2CAP packet.  Only one request may be in
 * flight; responses are collected with ble_att_poll(). */
int ble_att_send(ble_att_t *a, const uint8_t *pdu, uint16_t len);

/* Drain ACL packets.  Returns 1 when one ATT PDU is ready in a->msg, 0 when
 * more bytes are needed, -1 on a malformed packet or a non-ATT CID. */
int ble_att_poll(ble_att_t *a);

/* Request builders.  Each returns 0 on success; the reply arrives through
 * ble_att_poll() with the opcode in a->msg. */
int ble_att_exchange_mtu(ble_att_t *a, uint16_t mtu);
int ble_att_find_info(ble_att_t *a, uint16_t start, uint16_t end);
int ble_att_find_services(ble_att_t *a, uint16_t start, uint16_t end);
int ble_att_find_chars(ble_att_t *a, uint16_t start, uint16_t end);
int ble_att_read(ble_att_t *a, uint16_t handle);
int ble_att_read_by_type(ble_att_t *a, uint16_t start, uint16_t end,
                         uint16_t uuid16);
int ble_att_write(ble_att_t *a, uint16_t handle,
                  const uint8_t *value, uint16_t len);

/* Send an ATT Handle Value Confirmation for an indication.  Does not create
 * a pending transaction (the peer sends no reply). */
int ble_att_confirm(ble_att_t *a);

/* Decode a 2- or 16-byte UUID at p (little-endian), bounded by len. */
int ble_att_uuid_parse(const uint8_t *p, uint16_t len, ble_att_uuid_t *out);

/* Error Response helper: returns the ATT error code, or -1 if msg is not an
 * error response. */
int ble_att_error_code(const ble_att_msg_t *msg);

/* GATT discovery.  ble_gatt_start() exchanges the MTU, then enumerates
 * primary services (0x2800) and characteristics (0x2803).  Poll until 1
 * (done), 0 (working) or -1 (failed). */
int ble_gatt_start(ble_gatt_t *g, cmi_t *cmi, uint16_t conn_handle);
int ble_gatt_poll(ble_gatt_t *g);
int ble_gatt_done(const ble_gatt_t *g);

#endif /* BLE_ATT_H */
