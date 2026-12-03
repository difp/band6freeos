/*
 * Minimal MIT ATT client and GATT service discovery over the CMI ACL path.
 * See ble_att.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_att.h"

#include <string.h>

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

/* The one unproven wire detail: stock never exposes an ACL transmit path, so
 * the class field is inferred from the controller's ACL receive dispatch
 * (0x0801, a2 = connection handle, payload = L2CAP PDU). */
static int acl_send(ble_att_t *a, uint8_t *frame, size_t cap,
                    const uint8_t *l2cap, uint16_t len)
{
    size_t n;

    if (len == 0 || len > 4u + BLE_ATT_MAX_PDU)
        return -1;
    n = cmi_pack(CMI_CLASS_ACL, 0, a->conn_handle, l2cap, len,
                 frame, cap);
    if (n == 0)
        return -1;
    if (cmi_write(a->cmi, frame, (uint16_t)n, NULL, NULL) < 0)
        return -1;
    return 0;
}

int ble_att_attach(ble_att_t *a, cmi_t *cmi, uint16_t conn_handle)
{
    if (a == NULL || cmi == NULL)
        return -1;
    memset(a, 0, sizeof(*a));
    a->cmi = cmi;
    a->conn_handle = conn_handle;
    a->mtu = BLE_ATT_MTU_DEFAULT;
    cmi_stream_init(&a->stream);
    return 0;
}

static int att_transmit(ble_att_t *a, uint8_t *frame, size_t cap,
                        const uint8_t *pdu, uint16_t len, int make_pending)
{
    uint8_t l2[4u + BLE_ATT_MAX_PDU];

    if (a == NULL || pdu == NULL || len == 0 || len > BLE_ATT_MAX_PDU)
        return -1;
    if (make_pending && a->pending)
        return -1;
    put16(l2, len);
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, pdu, len);
    if (acl_send(a, frame, cap, l2, (uint16_t)(4u + len)) != 0)
        return -1;
    if (make_pending) {
        a->pending = 1;
        a->req_opcode = pdu[0];
        a->req_handle = len >= 3 ? get16(pdu + 1) : 0;
    }
    return 0;
}

int ble_att_send(ble_att_t *a, const uint8_t *pdu, uint16_t len)
{
    if (a == NULL)
        return -1;
    return att_transmit(a, a->tx_frame, sizeof(a->tx_frame), pdu, len, 1);
}

int ble_att_confirm(ble_att_t *a)
{
    uint8_t p[1] = { BLE_ATT_OP_CONFIRM };

    if (a == NULL)
        return -1;
    /* Separate buffer: a deferred request may still point at tx_frame. */
    return att_transmit(a, a->ctl_frame, sizeof(a->ctl_frame), p,
                        sizeof(p), 0);
}

int ble_att_poll(ble_att_t *a)
{
    int rc;

    if (a == NULL || a->cmi == NULL)
        return -1;
    cmi_pump(a->cmi);

    for (;;) {
        const uint8_t *pdu;
        uint16_t pdu_len;
        cmi_acl_pkt_t pkt;

        rc = cmi_stream_pump(a->cmi, &a->stream);
        if (rc < 0)
            return -1;
        if (rc == 0)
            return 0;
        if (a->stream.type != CMI_H4_ACL)
            continue;                  /* HCI event: leave it to the HCI layer */

        if (cmi_acl_parse(a->stream.pkt, a->stream.pkt_len, &pkt) != 0)
            return -1;
        rc = cmi_l2cap_feed(&a->rx, &pkt, &pdu, &pdu_len);
        if (rc < 0)
            return -1;
        if (rc == 0)
            continue;
        if (pdu_len < 5 || pdu_len - 5u > BLE_ATT_MAX_PDU)
            return -1;
        if (get16(pdu + 2) != BLE_ATT_CID)
            return -1;
        a->msg.opcode = pdu[4];
        a->msg.len = (uint16_t)(pdu_len - 5u);
        memcpy(a->msg.data, pdu + 5, a->msg.len);
        /* Notifications and indications are unsolicited and do not answer
         * the outstanding request. */
        if (a->msg.opcode != BLE_ATT_OP_NOTIFY &&
            a->msg.opcode != BLE_ATT_OP_INDICATE)
            a->pending = 0;
        return 1;
    }
}

int ble_att_exchange_mtu(ble_att_t *a, uint16_t mtu)
{
    uint8_t p[3];

    p[0] = BLE_ATT_OP_MTU_REQ;
    put16(p + 1, mtu);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_find_info(ble_att_t *a, uint16_t start, uint16_t end)
{
    uint8_t p[5];

    p[0] = BLE_ATT_OP_FIND_INFO_REQ;
    put16(p + 1, start);
    put16(p + 3, end);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_find_services(ble_att_t *a, uint16_t start, uint16_t end)
{
    uint8_t p[7];

    p[0] = BLE_ATT_OP_READ_BY_GROUP_REQ;
    put16(p + 1, start);
    put16(p + 3, end);
    put16(p + 5, BLE_GATT_UUID_PRIMARY_SERVICE);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_find_chars(ble_att_t *a, uint16_t start, uint16_t end)
{
    uint8_t p[7];

    p[0] = BLE_ATT_OP_READ_BY_TYPE_REQ;
    put16(p + 1, start);
    put16(p + 3, end);
    put16(p + 5, BLE_GATT_UUID_CHARACTERISTIC);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_read(ble_att_t *a, uint16_t handle)
{
    uint8_t p[3];

    p[0] = BLE_ATT_OP_READ_REQ;
    put16(p + 1, handle);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_read_by_type(ble_att_t *a, uint16_t start, uint16_t end,
                         uint16_t uuid16)
{
    uint8_t p[7];

    p[0] = BLE_ATT_OP_READ_BY_TYPE_REQ;
    put16(p + 1, start);
    put16(p + 3, end);
    put16(p + 5, uuid16);
    return ble_att_send(a, p, sizeof(p));
}

int ble_att_write(ble_att_t *a, uint16_t handle,
                  const uint8_t *value, uint16_t len)
{
    uint8_t p[3u + BLE_ATT_MAX_PDU];

    if (len > BLE_ATT_MAX_PDU - 3u || (value == NULL && len != 0))
        return -1;
    p[0] = BLE_ATT_OP_WRITE_REQ;
    put16(p + 1, handle);
    if (len != 0)
        memcpy(p + 3, value, len);
    return ble_att_send(a, p, (uint16_t)(3u + len));
}

int ble_att_uuid_parse(const uint8_t *p, uint16_t len, ble_att_uuid_t *out)
{
    if (p == NULL || out == NULL)
        return -1;
    memset(out, 0, sizeof(*out));
    if (len >= 16) {
        out->uuid_len = 16;
        memcpy(out->uuid128, p, 16);
        return 0;
    }
    if (len >= 2) {
        out->uuid_len = 2;
        out->uuid16 = get16(p);
        return 0;
    }
    return -1;
}

int ble_att_error_code(const ble_att_msg_t *msg)
{
    if (msg == NULL || msg->opcode != BLE_ATT_OP_ERROR_RSP || msg->len < 4)
        return -1;
    return msg->data[3];
}

/* ---- GATT discovery ---------------------------------------------------- */

static int gatt_add_services(ble_gatt_t *g)
{
    const ble_att_msg_t *m = &g->att.msg;
    uint8_t elen;
    uint8_t count;
    uint8_t i;
    uint16_t off = 1;

    if (m->len < 2)
        return -1;
    elen = m->data[0];
    if (elen < 6 || elen > 20)
        return -1;
    count = (uint8_t)((m->len - 1u) / elen);
    if (count == 0 || (uint16_t)(1u + (uint16_t)count * elen) != m->len)
        return -1;

    for (i = 0; i < count; i++) {
        const uint8_t *e = m->data + off;
        ble_att_service_t svc;

        memset(&svc, 0, sizeof(svc));
        svc.start = get16(e);
        svc.end = get16(e + 2);
        if (svc.start == 0 || svc.start > svc.end)
            return -1;
        if (ble_att_uuid_parse(e + 4, (uint16_t)(elen - 4u), &svc.uuid) != 0)
            return -1;
        if (g->service_count < BLE_ATT_MAX_SERVICES)
            g->services[g->service_count++] = svc;
        g->last_end = svc.end;
        off = (uint16_t)(off + elen);
    }
    return 0;
}

static int gatt_add_chars(ble_gatt_t *g)
{
    const ble_att_msg_t *m = &g->att.msg;
    uint8_t elen;
    uint8_t count;
    uint8_t i;
    uint16_t off = 1;

    if (m->len < 2)
        return -1;
    elen = m->data[0];
    if (elen < 7 || elen > 21)
        return -1;
    count = (uint8_t)((m->len - 1u) / elen);
    if (count == 0 || (uint16_t)(1u + (uint16_t)count * elen) != m->len)
        return -1;

    for (i = 0; i < count; i++) {
        const uint8_t *e = m->data + off;
        ble_att_char_t ch;

        memset(&ch, 0, sizeof(ch));
        ch.decl_handle = get16(e);
        ch.properties = e[2];
        ch.value_handle = get16(e + 3);
        ch.service = g->service_index;
        if (ch.decl_handle == 0 || ch.value_handle == 0)
            return -1;
        if (ble_att_uuid_parse(e + 5, (uint16_t)(elen - 5u), &ch.uuid) != 0)
            return -1;
        if (g->char_count < BLE_ATT_MAX_CHARS)
            g->chars[g->char_count++] = ch;
        g->last_end = ch.decl_handle;
        off = (uint16_t)(off + elen);
    }
    return 0;
}

static int begin_chars(ble_gatt_t *g)
{
    for (;;) {
        if (g->service_index >= g->service_count) {
            g->state = BLE_GATT_DONE;
            return 0;
        }
        g->range_start = g->services[g->service_index].start;
        g->range_end = g->services[g->service_index].end;
        if (g->range_start <= g->range_end) {
            g->state = BLE_GATT_WAIT_CHARS;
            return ble_att_find_chars(&g->att, g->range_start,
                                      g->range_end) == 0 ? 0 : -1;
        }
        g->service_index++;
    }
}

static int begin_services(ble_gatt_t *g)
{
    g->range_start = 0x0001;
    g->range_end = 0xFFFF;
    g->last_end = 0;
    g->state = BLE_GATT_WAIT_SERVICES;
    return ble_att_find_services(&g->att, g->range_start, g->range_end) == 0
               ? 0 : -1;
}

int ble_gatt_start(ble_gatt_t *g, cmi_t *cmi, uint16_t conn_handle)
{
    if (g == NULL)
        return -1;
    memset(g, 0, sizeof(*g));
    if (ble_att_attach(&g->att, cmi, conn_handle) != 0)
        return -1;
    g->state = BLE_GATT_WAIT_MTU;
    if (ble_att_exchange_mtu(&g->att, BLE_ATT_MTU_REQUEST) != 0) {
        g->state = BLE_GATT_ERROR;
        return -1;
    }
    return 0;
}

int ble_gatt_poll(ble_gatt_t *g)
{
    const ble_att_msg_t *m;
    int rc;

    if (g == NULL)
        return -1;
    if (g->state == BLE_GATT_DONE)
        return 1;
    if (g->state == BLE_GATT_ERROR)
        return -1;

    rc = ble_att_poll(&g->att);
    if (rc < 0) {
        g->state = BLE_GATT_ERROR;
        return -1;
    }
    if (rc == 0)
        return 0;

    m = &g->att.msg;
    if (m->opcode == BLE_ATT_OP_NOTIFY)
        return 0;
    if (m->opcode == BLE_ATT_OP_INDICATE) {
        if (ble_att_confirm(&g->att) != 0) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        return 0;
    }

    switch (g->state) {
    case BLE_GATT_WAIT_MTU:
        if (m->opcode == BLE_ATT_OP_MTU_RSP && m->len >= 2) {
            uint16_t mtu = get16(m->data);
            if (mtu < BLE_ATT_MTU_DEFAULT)
                mtu = BLE_ATT_MTU_DEFAULT;
            if (mtu > BLE_ATT_MTU_MAX)
                mtu = BLE_ATT_MTU_MAX;
            g->att.mtu = mtu;
        } else if (ble_att_error_code(m) < 0) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        /* A rejected exchange keeps the 23-byte default. */
        if (begin_services(g) != 0) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        return 0;

    case BLE_GATT_WAIT_SERVICES:
        if (m->opcode == BLE_ATT_OP_READ_BY_GROUP_RSP) {
            if (gatt_add_services(g) != 0) {
                g->state = BLE_GATT_ERROR;
                return -1;
            }
            /* A response that filled the MTU may have been truncated:
             * msg.len excludes the opcode, so the full PDU is mtu-1 bytes,
             * i.e. mtu-2 bytes of data. */
            if (m->len == (uint16_t)(g->att.mtu - 2u) &&
                g->last_end < g->range_end) {
                g->range_start = (uint16_t)(g->last_end + 1u);
                if (ble_att_find_services(&g->att, g->range_start,
                                          g->range_end) != 0) {
                    g->state = BLE_GATT_ERROR;
                    return -1;
                }
                return 0;
            }
            g->service_index = 0;
        } else if (ble_att_error_code(m) != BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        if (begin_chars(g) != 0) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        return 0;

    case BLE_GATT_WAIT_CHARS:
        if (m->opcode == BLE_ATT_OP_READ_BY_TYPE_RSP) {
            if (gatt_add_chars(g) != 0) {
                g->state = BLE_GATT_ERROR;
                return -1;
            }
            if (m->len == (uint16_t)(g->att.mtu - 2u) &&
                g->last_end < g->range_end) {
                g->range_start = (uint16_t)(g->last_end + 1u);
                if (ble_att_find_chars(&g->att, g->range_start,
                                       g->range_end) != 0) {
                    g->state = BLE_GATT_ERROR;
                    return -1;
                }
                return 0;
            }
        } else if (ble_att_error_code(m) != BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        g->service_index++;
        if (begin_chars(g) != 0) {
            g->state = BLE_GATT_ERROR;
            return -1;
        }
        return 0;

    default:
        g->state = BLE_GATT_ERROR;
        return -1;
    }
}

int ble_gatt_done(const ble_gatt_t *g)
{
    return g != NULL && g->state == BLE_GATT_DONE;
}
