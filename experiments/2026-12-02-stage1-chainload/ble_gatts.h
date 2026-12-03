/*
 * Minimal MIT GATT server for the MIT OS.
 *
 * The server side of ATT: a fixed attribute table is built from a compact
 * service description, client requests are decoded and answered over the
 * same CMI ACL path the client uses, and CCCD subscriptions drive
 * notifications and indications.
 *
 * Handles are assigned in declaration order, starting at 0x0001:
 *
 *   service declaration (0x2800)
 *     characteristic declaration (0x2803)
 *     characteristic value (the characteristic UUID)
 *     CCCD (0x2902), when `add_cccd` is set
 *
 * Supported requests: Exchange MTU, Find Information, Find By Type Value
 * (0x2800), Read By Type (0x2803 and plain values), Read By Group Type
 * (0x2800/0x2801), Read, Read Blob, Write, Write Command, Handle Value
 * Confirmation.  Everything else gets an ATT Error Response.
 *
 * Offline only: tested against a simulated central.  No part of this has
 * run on hardware, and no pairing/encryption is implemented yet, so all
 * attributes are open to any connected central.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef BLE_GATTS_H
#define BLE_GATTS_H

#include "ble_att.h"
#include "cmac_cmi.h"

#include <stdint.h>

#define BLE_GATTS_MAX_ATTRS   32u
#define BLE_GATTS_MAX_VALUE   128u
#define BLE_GATTS_MAX_PDU     BLE_ATT_MAX_PDU
#define BLE_GATTS_MTU_DEFAULT BLE_ATT_MTU_DEFAULT
#define BLE_GATTS_MTU_MAX     BLE_ATT_MTU_MAX

/* Characteristic properties. */
#define BLE_GATT_PROP_READ       0x02u
#define BLE_GATT_PROP_WRITE_NR   0x04u
#define BLE_GATT_PROP_WRITE      0x08u
#define BLE_GATT_PROP_NOTIFY     0x10u
#define BLE_GATT_PROP_INDICATE   0x20u

/* Server-side ATT error codes beyond those used by the client. */
#define BLE_ATT_ERR_WRITE_NOT_ALLOWED    0x03u
#define BLE_ATT_ERR_REQUEST_NOT_SUPPORTED 0x06u
#define BLE_ATT_ERR_INVALID_OFFSET       0x07u
#define BLE_ATT_ERR_INVALID_VALUE_LENGTH 0x0Du

typedef struct {
    uint16_t handle;
    uint8_t  kind;            /* 0 service, 1 char decl, 2 value, 3 CCCD */
    uint8_t  props;           /* characteristic properties for kind 1 */
    const uint8_t *uuid;      /* attribute type, little-endian on the air */
    uint8_t  uuid_len;
    const uint8_t *decl_uuid; /* service/characteristic UUID (the value) */
    uint8_t  decl_uuid_len;
    uint8_t *value;           /* backing store for kind 2 (may be NULL) */
    uint16_t value_len;
    uint16_t value_max;       /* 0: not writable through the store */
    uint8_t  readable;
    uint8_t  writable;
    uint16_t owner;           /* CCCD: index of the value attribute */
    uint16_t subs;            /* value attribute: CCCD bits, filled by CCCD */
    void    *ctx;
    /* Materialise/consume the value.  Read returns 0 and sets *len or -1.
     * Write returns 0 or an ATT error code. */
    int (*read_cb)(void *ctx, uint16_t handle, uint8_t *dst, uint16_t max,
                   uint16_t *len);
    int (*write_cb)(void *ctx, uint16_t handle, const uint8_t *src,
                    uint16_t len);
} ble_gatts_attr_t;

typedef struct {
    const uint8_t *uuid;
    uint8_t  uuid_len;
    uint8_t  props;
    uint8_t *value;
    uint16_t value_len;
    uint16_t value_max;
    uint8_t  add_cccd;
    void    *ctx;
    int (*read_cb)(void *ctx, uint16_t handle, uint8_t *dst, uint16_t max,
                   uint16_t *len);
    int (*write_cb)(void *ctx, uint16_t handle, const uint8_t *src,
                    uint16_t len);
} ble_gatts_char_def_t;

typedef struct {
    const uint8_t *uuid;
    uint8_t  uuid_len;
    const ble_gatts_char_def_t *chars;
    uint8_t  char_count;
} ble_gatts_service_def_t;

typedef struct {
    cmi_t   *cmi;
    uint16_t conn_handle;
    uint16_t mtu;
    uint8_t  connected;
    uint8_t  count;
    uint8_t  indicate_pending;

    uint32_t requests;
    uint32_t notifications;
    uint32_t indications;

    cmi_l2cap_rx_t rx;
    uint8_t tx[CMI_FRAME_HDR + 4u + BLE_GATTS_MAX_PDU];
    ble_gatts_attr_t attrs[BLE_GATTS_MAX_ATTRS];
} ble_gatts_t;

/* Build the attribute table.  Handles are assigned from 0x0001.  A NULL or
 * malformed definition returns -1 and leaves `count` at zero. */
int ble_gatts_init(ble_gatts_t *g,
                   const ble_gatts_service_def_t *svcs, uint8_t service_count);

/* Bind to a live connection.  Clears all CCCD subscriptions and resets the
 * MTU to 23.  The CMI transport stays owned by the caller. */
int ble_gatts_attach(ble_gatts_t *g, cmi_t *cmi, uint16_t conn_handle);

/* Forget the connection and its subscriptions. */
void ble_gatts_detach(ble_gatts_t *g);

/* Feed one complete H:4 ACL packet (type 0x02) from the controller.  Returns
 * 1 if an ATT request was answered, 0 if more fragments are needed or the
 * packet was ignored, -1 on a malformed packet. */
int ble_gatts_rx(ble_gatts_t *g, const uint8_t *pkt, uint16_t len);

/* Value handle of characteristic `char_index` in service `service_index`:
 * e.g. ble_gatts_char_handle(g, 2, 0) for the first characteristic of the
 * third service.  Returns 0 when the index is out of range. */
uint16_t ble_gatts_char_handle(const ble_gatts_t *g, uint8_t service_index,
                               uint8_t char_index);

/* Look up an attribute by handle; NULL when out of range. */
const ble_gatts_attr_t *ble_gatts_attr_at(const ble_gatts_t *g,
                                          uint16_t handle);

/* Send a notification/indication of the stored value.  Returns 0 on
 * success, -1 when the attribute is not notifiable, is not subscribed, or
 * an indication is already pending.  `len` is clamped to MTU-3. */
int ble_gatts_notify(ble_gatts_t *g, uint16_t value_handle,
                     const uint8_t *value, uint16_t len);
int ble_gatts_indicate(ble_gatts_t *g, uint16_t value_handle,
                       const uint8_t *value, uint16_t len);

/* True while an indication awaits the peer's confirmation. */
int ble_gatts_confirm_pending(const ble_gatts_t *g);

#endif /* BLE_GATTS_H */
