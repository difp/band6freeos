/*
 * Minimal MIT GATT server.  See ble_gatts.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_gatts.h"

#include <string.h>

#define ATTR_SERVICE 0u
#define ATTR_CHAR    1u
#define ATTR_VALUE   2u
#define ATTR_CCCD    3u

#define ATT_OP_READ_BLOB_REQ  0x0Cu
#define ATT_OP_FIND_BY_TYPE_REQ 0x06u
#define ATT_OP_FIND_BY_TYPE_RSP 0x07u
#define ATT_OP_WRITE_CMD      0x52u
#define ATT_OP_PREPARE_WRITE  0x16u
#define ATT_OP_EXECUTE_WRITE  0x18u

#define UUID_PRIMARY_SERVICE 0x2800u
#define UUID_CHARACTERISTIC  0x2803u
#define UUID_CCCD            0x2902u

static const uint8_t cccd_uuid[2] = {
    (uint8_t)(UUID_CCCD & 0xFFu), (uint8_t)(UUID_CCCD >> 8)
};
static const uint8_t service_uuid[2] = {
    (uint8_t)(UUID_PRIMARY_SERVICE & 0xFFu),
    (uint8_t)(UUID_PRIMARY_SERVICE >> 8)
};
static const uint8_t char_uuid[2] = {
    (uint8_t)(UUID_CHARACTERISTIC & 0xFFu),
    (uint8_t)(UUID_CHARACTERISTIC >> 8)
};

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

static int uuid16_is(const uint8_t *uuid, uint8_t len, uint16_t value)
{
    return len == 2 && get16(uuid) == value;
}

static int uuid_match(const ble_gatts_attr_t *a, const uint8_t *uuid,
                      uint8_t len)
{
    return a->uuid_len == len && memcmp(a->uuid, uuid, len) == 0;
}

static const ble_gatts_attr_t *find_attr(const ble_gatts_t *g,
                                         uint16_t handle)
{
    uint8_t i;

    for (i = 0; i < g->count; i++) {
        if (g->attrs[i].handle == handle)
            return &g->attrs[i];
    }
    return NULL;
}

static int attr_index(const ble_gatts_t *g, uint16_t handle)
{
    uint8_t i;

    for (i = 0; i < g->count; i++) {
        if (g->attrs[i].handle == handle)
            return (int)i;
    }
    return -1;
}

/* Handle that ends the service group starting at attr index `idx`. */
static uint16_t group_end(const ble_gatts_t *g, uint8_t idx)
{
    uint8_t i;

    if (g->count == 0)
        return 0;
    for (i = (uint8_t)(idx + 1u); i < g->count; i++) {
        if (g->attrs[i].kind == ATTR_SERVICE)
            return (uint16_t)(g->attrs[i].handle - 1u);
    }
    return g->attrs[g->count - 1u].handle;
}

/* Materialise the full value of one attribute into `dst` (capacity
 * BLE_GATTS_MAX_VALUE).  Returns 0 and sets *len, or -1 when the value
 * cannot be read. */
static int materialize(const ble_gatts_t *g, uint8_t idx, uint8_t *dst,
                       uint16_t *len)
{
    const ble_gatts_attr_t *a = &g->attrs[idx];
    uint16_t n;

    switch (a->kind) {
    case ATTR_SERVICE:
        memcpy(dst, a->decl_uuid, a->decl_uuid_len);
        *len = a->decl_uuid_len;
        return 0;

    case ATTR_CHAR:
        /* Characteristic declaration: properties, value handle, UUID. */
        if ((uint8_t)(idx + 1u) >= g->count ||
            g->attrs[idx + 1u].kind != ATTR_VALUE)
            return -1;
        dst[0] = a->props;
        put16(dst + 1, g->attrs[idx + 1u].handle);
        memcpy(dst + 3, a->decl_uuid, a->decl_uuid_len);
        *len = (uint16_t)(3u + a->decl_uuid_len);
        return 0;

    case ATTR_CCCD:
        /* The subscription bits live on the characteristic value. */
        if (a->owner >= g->count)
            return -1;
        put16(dst, g->attrs[a->owner].subs);
        *len = 2;
        return 0;

    case ATTR_VALUE:
    default:
        if (a->read_cb != NULL) {
            n = 0;
            if (a->read_cb(a->ctx, a->handle, dst, BLE_GATTS_MAX_VALUE,
                           &n) != 0 || n > BLE_GATTS_MAX_VALUE)
                return -1;
            *len = n;
            return 0;
        }
        n = a->value_len;
        if (n > BLE_GATTS_MAX_VALUE)
            n = BLE_GATTS_MAX_VALUE;
        if (n != 0 && a->value == NULL)
            return -1;
        if (n != 0)
            memcpy(dst, a->value, n);
        *len = n;
        return 0;
    }
}

static int send_pdu(ble_gatts_t *g, const uint8_t *att, uint16_t len)
{
    uint8_t l2[4u + BLE_GATTS_MAX_PDU];
    size_t n;

    if (!g->connected || g->cmi == NULL)
        return -1;
    if (len == 0 || len > BLE_GATTS_MAX_PDU)
        return -1;
    /* cmi_write defers by keeping a pointer to the caller's buffer.  Only
     * one frame can be deferred, and `g->tx` is the only buffer, so refuse
     * to overwrite a pending frame.  cmi_pump() retries it. */
    if (g->cmi->out->flags & CMI_FLAG_TX_PENDING)
        return -1;

    put16(l2, len);
    put16(l2 + 2, BLE_ATT_CID);
    memcpy(l2 + 4, att, len);
    n = cmi_pack(CMI_CLASS_ACL, 0, g->conn_handle, l2,
                 (uint16_t)(4u + len), g->tx, sizeof(g->tx));
    if (n == 0)
        return -1;
    if (cmi_write(g->cmi, g->tx, (uint16_t)n, NULL, NULL) < 0)
        return -1;
    return 0;
}

static int send_error(ble_gatts_t *g, uint8_t req, uint16_t handle,
                      uint8_t error)
{
    uint8_t p[5];

    p[0] = BLE_ATT_OP_ERROR_RSP;
    p[1] = req;
    put16(p + 2, handle);
    p[4] = error;
    return send_pdu(g, p, sizeof(p));
}

static void handle_mtu(ble_gatts_t *g, const uint8_t *d, uint16_t len)
{
    uint8_t rsp[3];
    uint16_t mtu = BLE_GATTS_MTU_DEFAULT;

    if (len >= 2) {
        mtu = get16(d);
        if (mtu < BLE_GATTS_MTU_DEFAULT)
            mtu = BLE_GATTS_MTU_DEFAULT;
        if (mtu > BLE_GATTS_MTU_MAX)
            mtu = BLE_GATTS_MTU_MAX;
    }
    g->mtu = mtu;
    rsp[0] = BLE_ATT_OP_MTU_RSP;
    put16(rsp + 1, mtu);
    (void)send_pdu(g, rsp, sizeof(rsp));
}

static void handle_find_info(ble_gatts_t *g, const uint8_t *d, uint16_t len)
{
    uint8_t rsp[BLE_GATTS_MAX_PDU];
    uint16_t start, end;
    uint16_t pos;
    uint8_t fmt;
    uint8_t i;
    int found = 0;
    uint16_t max_data = (uint16_t)(g->mtu - 1u);   /* whole ATT PDU */

    if (len < 4) {
        (void)send_error(g, BLE_ATT_OP_FIND_INFO_REQ, 0,
                         BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    start = get16(d);
    end = get16(d + 2);
    pos = 2;
    fmt = 0;

    for (i = 0; i < g->count; i++) {
        const ble_gatts_attr_t *a = &g->attrs[i];
        uint8_t entry;

        if (a->handle < start || a->handle > end)
            continue;
        if (!found) {
            fmt = a->uuid_len == 16 ? 0x02u : 0x01u;
            found = 1;
        }
        if ((a->uuid_len == 16 ? 0x02u : 0x01u) != fmt)
            break;
        entry = (uint8_t)(2u + a->uuid_len);
        if ((uint16_t)(pos + entry) > max_data)
            break;
        put16(rsp + pos, a->handle);
        memcpy(rsp + pos + 2, a->uuid, a->uuid_len);
        pos = (uint16_t)(pos + entry);
    }
    if (!found) {
        (void)send_error(g, BLE_ATT_OP_FIND_INFO_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }
    rsp[0] = BLE_ATT_OP_FIND_INFO_RSP;
    rsp[1] = fmt;
    (void)send_pdu(g, rsp, pos);
}

static void handle_find_by_type(ble_gatts_t *g, const uint8_t *d,
                                uint16_t len)
{
    uint8_t rsp[BLE_GATTS_MAX_PDU];
    uint16_t start, end;
    uint16_t type;
    const uint8_t *value;
    uint16_t value_len;
    uint16_t pos = 1;
    uint16_t max_data = (uint16_t)(g->mtu - 1u);
    uint8_t i;
    int found = 0;

    /* start(2) end(2) type(2) value(n) */
    if (len < 6) {
        (void)send_error(g, ATT_OP_FIND_BY_TYPE_REQ, 0,
                         BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    start = get16(d);
    end = get16(d + 2);
    type = get16(d + 4);
    value = d + 6;
    value_len = (uint16_t)(len - 6u);

    if (type != UUID_PRIMARY_SERVICE) {
        (void)send_error(g, ATT_OP_FIND_BY_TYPE_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }

    for (i = 0; i < g->count; i++) {
        const ble_gatts_attr_t *a = &g->attrs[i];
        uint16_t entry;

        if (a->kind != ATTR_SERVICE)
            continue;
        if (a->handle < start || a->handle > end)
            continue;
        if (a->decl_uuid_len != value_len ||
            memcmp(a->decl_uuid, value, value_len) != 0)
            continue;
        entry = (uint16_t)(4u + a->decl_uuid_len);
        if ((uint16_t)(pos + entry) > max_data)
            break;
        put16(rsp + pos, a->handle);
        put16(rsp + pos + 2, group_end(g, i));
        memcpy(rsp + pos + 4, a->decl_uuid, a->decl_uuid_len);
        pos = (uint16_t)(pos + entry);
        found = 1;
    }
    if (!found) {
        (void)send_error(g, ATT_OP_FIND_BY_TYPE_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }
    rsp[0] = ATT_OP_FIND_BY_TYPE_RSP;
    (void)send_pdu(g, rsp, pos);
}

static void handle_read_by_group(ble_gatts_t *g, const uint8_t *d,
                                 uint16_t len)
{
    uint8_t rsp[BLE_GATTS_MAX_PDU];
    uint16_t start, end;
    uint16_t uuid;
    uint16_t pos = 2;
    uint16_t entry_len = 0;
    uint16_t max_data = (uint16_t)(g->mtu - 1u);
    uint8_t i;
    int found = 0;

    if (len < 6) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_GROUP_REQ, 0,
                         BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    start = get16(d);
    end = get16(d + 2);
    uuid = get16(d + 4);
    if (uuid != UUID_PRIMARY_SERVICE) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_GROUP_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }

    for (i = 0; i < g->count; i++) {
        const ble_gatts_attr_t *a = &g->attrs[i];
        uint16_t entry;

        if (a->kind != ATTR_SERVICE)
            continue;
        if (a->handle < start || a->handle > end)
            continue;
        entry = (uint16_t)(4u + a->decl_uuid_len);
        if (!found) {
            entry_len = entry;
            found = 1;
        }
        if (entry != entry_len)
            break;
        if ((uint16_t)(pos + entry) > max_data)
            break;
        put16(rsp + pos, a->handle);
        put16(rsp + pos + 2, group_end(g, i));
        memcpy(rsp + pos + 4, a->decl_uuid, a->decl_uuid_len);
        pos = (uint16_t)(pos + entry);
    }
    if (!found) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_GROUP_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }
    rsp[0] = BLE_ATT_OP_READ_BY_GROUP_RSP;
    rsp[1] = (uint8_t)entry_len;
    (void)send_pdu(g, rsp, pos);
}

static void handle_read_by_type(ble_gatts_t *g, const uint8_t *d,
                                uint16_t len)
{
    uint8_t rsp[BLE_GATTS_MAX_PDU];
    uint8_t value[BLE_GATTS_MAX_VALUE];
    uint16_t start, end;
    uint16_t uuid_len;
    const uint8_t *uuid;
    uint16_t pos = 2;
    uint16_t entry_len = 0;
    uint16_t max_data = (uint16_t)(g->mtu - 1u);
    uint8_t i;
    int found = 0;

    /* start(2) end(2) uuid(2 or 16) */
    if (len < 6) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_TYPE_REQ, 0,
                         BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    start = get16(d);
    end = get16(d + 2);
    uuid = d + 4;
    uuid_len = (uint16_t)(len - 4u);
    if (uuid_len != 2 && uuid_len != 16) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_TYPE_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }

    for (i = 0; i < g->count; i++) {
        const ble_gatts_attr_t *a = &g->attrs[i];
        uint16_t vlen;
        uint16_t entry;

        if (a->handle < start || a->handle > end)
            continue;

        if (uuid_len == 2 && uuid16_is(uuid, 2, UUID_CHARACTERISTIC)) {
            if (a->kind != ATTR_CHAR)
                continue;
            if (materialize(g, i, value, &vlen) != 0)
                continue;
            entry = (uint16_t)(2u + vlen);
        } else {
            if (!uuid_match(a, uuid, (uint8_t)uuid_len))
                continue;
            if (a->kind != ATTR_VALUE && a->kind != ATTR_SERVICE &&
                a->kind != ATTR_CCCD)
                continue;
            if (materialize(g, i, value, &vlen) != 0)
                continue;
            entry = (uint16_t)(2u + vlen);
        }

        if (!found) {
            entry_len = entry;
            found = 1;
        }
        if (entry != entry_len)
            break;
        if ((uint16_t)(pos + entry) > max_data)
            break;
        put16(rsp + pos, a->handle);
        memcpy(rsp + pos + 2, value, entry_len - 2u);
        pos = (uint16_t)(pos + entry);
    }
    if (!found) {
        (void)send_error(g, BLE_ATT_OP_READ_BY_TYPE_REQ, start,
                         BLE_ATT_ERR_ATTRIBUTE_NOT_FOUND);
        return;
    }
    rsp[0] = BLE_ATT_OP_READ_BY_TYPE_RSP;
    rsp[1] = (uint8_t)entry_len;
    (void)send_pdu(g, rsp, pos);
}

static void handle_read(ble_gatts_t *g, const uint8_t *d, uint16_t len,
                        int blob)
{
    uint8_t rsp[BLE_GATTS_MAX_PDU];
    uint8_t value[BLE_GATTS_MAX_VALUE];
    uint16_t handle, offset = 0;
    uint16_t vlen = 0;
    uint16_t n;
    int idx;

    if (len < (blob ? 4u : 2u)) {
        (void)send_error(g, blob ? ATT_OP_READ_BLOB_REQ : BLE_ATT_OP_READ_REQ,
                         0, BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    handle = get16(d);
    if (blob)
        offset = get16(d + 2);
    idx = attr_index(g, handle);
    if (idx < 0) {
        (void)send_error(g, blob ? ATT_OP_READ_BLOB_REQ : BLE_ATT_OP_READ_REQ,
                         handle, BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    if (!g->attrs[idx].readable) {
        (void)send_error(g, blob ? ATT_OP_READ_BLOB_REQ : BLE_ATT_OP_READ_REQ,
                         handle, BLE_ATT_ERR_READ_NOT_ALLOWED);
        return;
    }
    if (materialize(g, (uint8_t)idx, value, &vlen) != 0) {
        (void)send_error(g, blob ? ATT_OP_READ_BLOB_REQ : BLE_ATT_OP_READ_REQ,
                         handle, BLE_ATT_ERR_READ_NOT_ALLOWED);
        return;
    }
    if (blob && offset >= vlen) {
        (void)send_error(g, ATT_OP_READ_BLOB_REQ, handle,
                         BLE_ATT_ERR_INVALID_OFFSET);
        return;
    }

    n = (uint16_t)(vlen - offset);
    if (n > (uint16_t)(g->mtu - 2u))
        n = (uint16_t)(g->mtu - 2u);
    rsp[0] = BLE_ATT_OP_READ_RSP;
    if (n != 0)
        memcpy(rsp + 1, value + offset, n);
    (void)send_pdu(g, rsp, (uint16_t)(1u + n));
}

static int write_attr(ble_gatts_t *g, uint16_t handle, const uint8_t *src,
                      uint16_t len)
{
    int idx = attr_index(g, handle);
    ble_gatts_attr_t *a;

    if (idx < 0)
        return BLE_ATT_ERR_INVALID_HANDLE;
    a = &g->attrs[idx];

    if (a->kind == ATTR_CCCD) {
        if (len != 2)
            return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
        if (a->owner >= g->count)
            return BLE_ATT_ERR_INVALID_HANDLE;
        g->attrs[a->owner].subs = (uint16_t)(get16(src) & 0x0003u);
        return 0;
    }
    if (a->kind != ATTR_VALUE)
        return BLE_ATT_ERR_WRITE_NOT_ALLOWED;
    if (!a->writable)
        return BLE_ATT_ERR_WRITE_NOT_ALLOWED;
    if (a->value_max != 0 && len > a->value_max)
        return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
    if (a->write_cb != NULL) {
        int rc = a->write_cb(a->ctx, a->handle, src, len);

        if (rc != 0)
            return rc;
    }
    if (a->value != NULL && a->value_max != 0) {
        if (len != 0)
            memcpy(a->value, src, len);
        a->value_len = len;
    }
    return 0;
}

static void handle_write(ble_gatts_t *g, const uint8_t *d, uint16_t len,
                         int command)
{
    uint8_t rsp[1];
    uint16_t handle;
    int err;

    if (len < 2) {
        if (!command)
            (void)send_error(g, BLE_ATT_OP_WRITE_REQ, 0,
                             BLE_ATT_ERR_INVALID_HANDLE);
        return;
    }
    handle = get16(d);
    err = write_attr(g, handle, d + 2, (uint16_t)(len - 2u));
    if (command)
        return;
    if (err != 0) {
        (void)send_error(g, BLE_ATT_OP_WRITE_REQ, handle, (uint8_t)err);
        return;
    }
    rsp[0] = BLE_ATT_OP_WRITE_RSP;
    (void)send_pdu(g, rsp, sizeof(rsp));
}

static int handle_pdu(ble_gatts_t *g, const uint8_t *pdu, uint16_t len)
{
    uint8_t opcode;

    if (len == 0)
        return -1;
    opcode = pdu[0];
    g->requests++;

    switch (opcode) {
    case BLE_ATT_OP_MTU_REQ:
        handle_mtu(g, pdu + 1, (uint16_t)(len - 1u));
        return 1;
    case BLE_ATT_OP_FIND_INFO_REQ:
        /* find_info uses d[-1]; copy the opcode in front for the handler. */
        handle_find_info(g, pdu + 1, (uint16_t)(len - 1u));
        return 1;
    case ATT_OP_FIND_BY_TYPE_REQ:
        handle_find_by_type(g, pdu + 1, (uint16_t)(len - 1u));
        return 1;
    case BLE_ATT_OP_READ_BY_TYPE_REQ:
        handle_read_by_type(g, pdu + 1, (uint16_t)(len - 1u));
        return 1;
    case BLE_ATT_OP_READ_BY_GROUP_REQ:
        handle_read_by_group(g, pdu + 1, (uint16_t)(len - 1u));
        return 1;
    case BLE_ATT_OP_READ_REQ:
        handle_read(g, pdu + 1, (uint16_t)(len - 1u), 0);
        return 1;
    case ATT_OP_READ_BLOB_REQ:
        handle_read(g, pdu + 1, (uint16_t)(len - 1u), 1);
        return 1;
    case BLE_ATT_OP_WRITE_REQ:
        handle_write(g, pdu + 1, (uint16_t)(len - 1u), 0);
        return 1;
    case ATT_OP_WRITE_CMD:
        handle_write(g, pdu + 1, (uint16_t)(len - 1u), 1);
        return 0;
    case BLE_ATT_OP_CONFIRM:
        g->indicate_pending = 0;
        return 0;
    case ATT_OP_PREPARE_WRITE:
    case ATT_OP_EXECUTE_WRITE:
        (void)send_error(g, opcode, 0,
                         BLE_ATT_ERR_REQUEST_NOT_SUPPORTED);
        return 1;
    default:
        (void)send_error(g, opcode, 0,
                         BLE_ATT_ERR_REQUEST_NOT_SUPPORTED);
        return 1;
    }
}

int ble_gatts_init(ble_gatts_t *g,
                   const ble_gatts_service_def_t *svcs, uint8_t service_count)
{
    uint8_t s, c;
    uint16_t handle = 1;

    if (g == NULL || (svcs == NULL && service_count != 0))
        return -1;
    memset(g, 0, sizeof(*g));
    g->mtu = BLE_GATTS_MTU_DEFAULT;

    for (s = 0; s < service_count; s++) {
        const ble_gatts_service_def_t *sd = &svcs[s];
        uint16_t service_index;

        if (sd->uuid == NULL || (sd->uuid_len != 2 && sd->uuid_len != 16))
            return -1;
        if (sd->char_count != 0 && sd->chars == NULL)
            return -1;
        if ((uint16_t)(g->count + 1u) > BLE_GATTS_MAX_ATTRS)
            return -1;

        service_index = g->count;
        g->attrs[g->count].handle = handle++;
        g->attrs[g->count].kind = ATTR_SERVICE;
        g->attrs[g->count].uuid = service_uuid;
        g->attrs[g->count].uuid_len = 2;
        g->attrs[g->count].decl_uuid = sd->uuid;
        g->attrs[g->count].decl_uuid_len = sd->uuid_len;
        g->attrs[g->count].readable = 1;
        g->count++;

        for (c = 0; c < sd->char_count; c++) {
            const ble_gatts_char_def_t *cd = &sd->chars[c];
            uint8_t value_index;

            if (cd->uuid == NULL ||
                (cd->uuid_len != 2 && cd->uuid_len != 16))
                return -1;
            if (cd->value_max != 0 && cd->value == NULL)
                return -1;
            if ((uint16_t)(g->count + (cd->add_cccd ? 3u : 2u)) >
                BLE_GATTS_MAX_ATTRS)
                return -1;

            g->attrs[g->count].handle = handle++;
            g->attrs[g->count].kind = ATTR_CHAR;
            g->attrs[g->count].props = cd->props;
            g->attrs[g->count].uuid = char_uuid;
            g->attrs[g->count].uuid_len = 2;
            g->attrs[g->count].decl_uuid = cd->uuid;
            g->attrs[g->count].decl_uuid_len = cd->uuid_len;
            g->attrs[g->count].readable = 1;
            g->attrs[g->count].owner = service_index;
            g->count++;

            value_index = g->count;
            g->attrs[g->count].handle = handle++;
            g->attrs[g->count].kind = ATTR_VALUE;
            g->attrs[g->count].props = cd->props;
            g->attrs[g->count].uuid = cd->uuid;
            g->attrs[g->count].uuid_len = cd->uuid_len;
            g->attrs[g->count].value = cd->value;
            g->attrs[g->count].value_len = cd->value_len;
            g->attrs[g->count].value_max = cd->value_max;
            g->attrs[g->count].ctx = cd->ctx;
            g->attrs[g->count].read_cb = cd->read_cb;
            g->attrs[g->count].write_cb = cd->write_cb;
            g->attrs[g->count].readable =
                (cd->props & BLE_GATT_PROP_READ) != 0 ||
                cd->read_cb != NULL;
            g->attrs[g->count].writable = cd->value_max != 0 ||
                cd->write_cb != NULL;
            g->count++;

            if (cd->add_cccd) {
                g->attrs[g->count].handle = handle++;
                g->attrs[g->count].kind = ATTR_CCCD;
                g->attrs[g->count].uuid_len = 2;
                g->attrs[g->count].uuid = cccd_uuid;
                g->attrs[g->count].readable = 1;
                g->attrs[g->count].writable = 1;
                g->attrs[g->count].owner = value_index;
                g->count++;
            }
        }
    }
    return 0;
}

int ble_gatts_attach(ble_gatts_t *g, cmi_t *cmi, uint16_t conn_handle)
{
    uint8_t i;

    if (g == NULL || cmi == NULL)
        return -1;
    g->cmi = cmi;
    g->conn_handle = conn_handle;
    g->mtu = BLE_GATTS_MTU_DEFAULT;
    g->connected = 1;
    g->indicate_pending = 0;
    g->requests = 0;
    g->notifications = 0;
    g->indications = 0;
    for (i = 0; i < g->count; i++)
        g->attrs[i].subs = 0;
    memset(&g->rx, 0, sizeof(g->rx));
    return 0;
}

void ble_gatts_detach(ble_gatts_t *g)
{
    uint8_t i;

    if (g == NULL)
        return;
    g->connected = 0;
    g->cmi = NULL;
    g->conn_handle = 0;
    g->indicate_pending = 0;
    for (i = 0; i < g->count; i++)
        g->attrs[i].subs = 0;
}

int ble_gatts_rx(ble_gatts_t *g, const uint8_t *pkt, uint16_t len)
{
    cmi_acl_pkt_t pkt_info;
    const uint8_t *pdu;
    uint16_t pdu_len;
    int rc;

    if (g == NULL || pkt == NULL)
        return -1;
    if (!g->connected)
        return 0;
    if (len == 0 || pkt[0] != CMI_H4_ACL)
        return 0;
    if (cmi_acl_parse(pkt, len, &pkt_info) != 0)
        return -1;
    if (pkt_info.handle != g->conn_handle)
        return 0;
    rc = cmi_l2cap_feed(&g->rx, &pkt_info, &pdu, &pdu_len);
    if (rc < 0)
        return -1;
    if (rc == 0)
        return 0;
    if (pdu_len < 5)
        return -1;
    if (get16(pdu + 2) != BLE_ATT_CID)
        return 0;
    (void)handle_pdu(g, pdu + 4, (uint16_t)(pdu_len - 4u));
    return 1;
}

static int send_value(ble_gatts_t *g, uint16_t handle, const uint8_t *value,
                      uint16_t len, uint8_t opcode, uint16_t sub_bit,
                      uint32_t *counter)
{
    uint8_t p[3u + BLE_GATTS_MAX_PDU];
    int idx;

    if (!g->connected || value == NULL)
        return -1;
    idx = attr_index(g, handle);
    if (idx < 0 || g->attrs[idx].kind != ATTR_VALUE)
        return -1;
    if ((g->attrs[idx].props & sub_bit) == 0)
        return -1;
    if ((g->attrs[idx].subs & (sub_bit == BLE_GATT_PROP_NOTIFY ? 1u : 2u)) == 0)
        return -1;
    if (len > (uint16_t)(g->mtu - 3u))
        len = (uint16_t)(g->mtu - 3u);

    p[0] = opcode;
    put16(p + 1, handle);
    if (len != 0)
        memcpy(p + 3, value, len);
    if (send_pdu(g, p, (uint16_t)(3u + len)) != 0)
        return -1;
    (*counter)++;
    return 0;
}

int ble_gatts_notify(ble_gatts_t *g, uint16_t value_handle,
                     const uint8_t *value, uint16_t len)
{
    return send_value(g, value_handle, value, len, BLE_ATT_OP_NOTIFY,
                      BLE_GATT_PROP_NOTIFY, &g->notifications);
}

int ble_gatts_indicate(ble_gatts_t *g, uint16_t value_handle,
                       const uint8_t *value, uint16_t len)
{
    if (g->indicate_pending)
        return -1;
    if (send_value(g, value_handle, value, len, BLE_ATT_OP_INDICATE,
                   BLE_GATT_PROP_INDICATE, &g->indications) != 0)
        return -1;
    g->indicate_pending = 1;
    return 0;
}

int ble_gatts_confirm_pending(const ble_gatts_t *g)
{
    return g != NULL && g->indicate_pending;
}

uint16_t ble_gatts_char_handle(const ble_gatts_t *g, uint8_t service_index,
                               uint8_t char_index)
{
    uint8_t i;
    uint8_t s = 0;
    uint8_t c = 0;
    int active = 0;

    if (g == NULL)
        return 0;
    for (i = 0; i < g->count; i++) {
        if (g->attrs[i].kind == ATTR_SERVICE) {
            if (active)
                break;
            if (s == service_index)
                active = 1;
            s++;
            continue;
        }
        if (!active || g->attrs[i].kind != ATTR_CHAR)
            continue;
        if (c == char_index)
            return (uint8_t)(i + 1u) < g->count
                       ? g->attrs[i + 1u].handle : 0;
        c++;
    }
    return 0;
}

const ble_gatts_attr_t *ble_gatts_attr_at(const ble_gatts_t *g,
                                          uint16_t handle)
{
    if (g == NULL)
        return NULL;
    return find_attr(g, handle);
}
