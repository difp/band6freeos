/*
 * MIT BLE firmware-transfer service.  See ble_dfu.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_dfu.h"

#include <string.h>

static const uint8_t uuid_service[2] = {
    (uint8_t)(BLE_DFU_SERVICE_UUID & 0xFFu),
    (uint8_t)(BLE_DFU_SERVICE_UUID >> 8)
};
static const uint8_t uuid_control[2] = {
    (uint8_t)(BLE_DFU_CONTROL_UUID & 0xFFu),
    (uint8_t)(BLE_DFU_CONTROL_UUID >> 8)
};
static const uint8_t uuid_data[2] = {
    (uint8_t)(BLE_DFU_DATA_UUID & 0xFFu),
    (uint8_t)(BLE_DFU_DATA_UUID >> 8)
};
static const uint8_t uuid_status[2] = {
    (uint8_t)(BLE_DFU_STATUS_UUID & 0xFFu),
    (uint8_t)(BLE_DFU_STATUS_UUID >> 8)
};

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static uint32_t crc_update(uint32_t crc, const uint8_t *data, uint32_t len)
{
    uint32_t i;

    while (len-- != 0) {
        crc ^= *data++;
        for (i = 0; i < 8u; i++) {
            uint32_t mask = (uint32_t)-(int32_t)(crc & 1u);

            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc;
}

uint32_t ble_dfu_crc32(const uint8_t *data, uint32_t len)
{
    return ~crc_update(0xFFFFFFFFu, data, len);
}

static void set_state(ble_dfu_t *d, uint8_t state, uint8_t error)
{
    if (d->state != state || d->error != error) {
        d->state = state;
        d->error = error;
        d->events++;
        d->status_pending = 1;
    }
}

static void build_status(const ble_dfu_t *d, uint8_t *out)
{
    uint8_t flags = 0;

    if (d->state == BLE_DFU_ST_COMPLETE) {
        flags |= BLE_DFU_FLAG_VERIFIED;
        if (d->stores)
            flags |= BLE_DFU_FLAG_STORED;
    }
    out[0] = d->state;
    out[1] = d->error;
    out[2] = flags;
    out[3] = (uint8_t)(d->dropped > 0xFFu ? 0xFFu : d->dropped);
    put32(out + 4, d->offset);
    put32(out + 8, d->total);
    put32(out + 12, ~d->crc);
}

void ble_dfu_init(ble_dfu_t *d, ble_dfu_sink_t sink, void *sink_ctx,
                  uint32_t capacity, int stores)
{
    if (d == NULL)
        return;
    memset(d, 0, sizeof(*d));
    d->sink = sink;
    d->sink_ctx = sink_ctx;
    d->capacity = capacity;
    d->stores = stores != 0 ? 1u : 0u;
    d->state = BLE_DFU_ST_IDLE;
    d->crc = 0xFFFFFFFFu;
}

const ble_gatts_service_def_t *ble_dfu_service(ble_dfu_t *d)
{
    if (d == NULL)
        return NULL;
    memset(d->chars, 0, sizeof(d->chars));

    d->chars[0].uuid = uuid_control;
    d->chars[0].uuid_len = 2;
    d->chars[0].props = BLE_GATT_PROP_WRITE;
    d->chars[0].ctx = d;
    d->chars[0].write_cb = ble_dfu_control_write;

    d->chars[1].uuid = uuid_data;
    d->chars[1].uuid_len = 2;
    d->chars[1].props = BLE_GATT_PROP_WRITE_NR;
    d->chars[1].ctx = d;
    d->chars[1].write_cb = ble_dfu_data_write;

    d->chars[2].uuid = uuid_status;
    d->chars[2].uuid_len = 2;
    d->chars[2].props = BLE_GATT_PROP_READ | BLE_GATT_PROP_NOTIFY;
    d->chars[2].add_cccd = 1;
    d->chars[2].ctx = d;
    d->chars[2].read_cb = ble_dfu_status_read;

    d->svc.uuid = uuid_service;
    d->svc.uuid_len = 2;
    d->svc.chars = d->chars;
    d->svc.char_count = 3;
    return &d->svc;
}

int ble_dfu_control_write(void *ctx, uint16_t handle, const uint8_t *src,
                          uint16_t len)
{
    ble_dfu_t *d = ctx;

    (void)handle;
    if (d == NULL || src == NULL || len == 0)
        return BLE_ATT_ERR_INVALID_VALUE_LENGTH;

    switch (src[0]) {
    case BLE_DFU_OP_BEGIN: {
        uint32_t total;
        uint32_t expected;

        if (len < 8u)
            return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
        total = get32(src + 1);
        expected = get32(src + 5);
        if (total == 0) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_LENGTH);
            return 0;
        }
        if (d->capacity == 0 || total > d->capacity) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_OVERSIZE);
            return 0;
        }
        if (d->sink == NULL) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_SINK);
            return 0;
        }
        d->total = total;
        d->expected = expected;
        d->offset = 0;
        d->crc = 0xFFFFFFFFu;
        d->dropped = 0;
        set_state(d, BLE_DFU_ST_RECEIVING, BLE_DFU_ERR_NONE);
        return 0;
    }

    case BLE_DFU_OP_END:
        if (d->state != BLE_DFU_ST_RECEIVING) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_STATE);
            return 0;
        }
        if (d->offset != d->total) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_SHORT);
            return 0;
        }
        if ((~d->crc) != d->expected) {
            set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_CRC);
            return 0;
        }
        set_state(d, BLE_DFU_ST_COMPLETE, BLE_DFU_ERR_NONE);
        return 0;

    case BLE_DFU_OP_ABORT:
        set_state(d, BLE_DFU_ST_ABORTED, BLE_DFU_ERR_NONE);
        return 0;

    default:
        set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_OPCODE);
        return 0;
    }
}

int ble_dfu_data_write(void *ctx, uint16_t handle, const uint8_t *src,
                       uint16_t len)
{
    ble_dfu_t *d = ctx;

    (void)handle;
    if (d == NULL)
        return BLE_ATT_ERR_WRITE_NOT_ALLOWED;
    if (len == 0)
        return 0;
    if (src == NULL)
        return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
    if (d->state != BLE_DFU_ST_RECEIVING) {
        if (d->dropped != 0xFFFFu)
            d->dropped++;
        return 0;
    }
    if ((uint32_t)len > d->total - d->offset ||
        (uint32_t)len > d->capacity - d->offset) {
        set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_OVERSIZE);
        return 0;
    }
    if (d->sink == NULL ||
        d->sink(d->sink_ctx, d->offset, src, len) != 0) {
        set_state(d, BLE_DFU_ST_ERROR, BLE_DFU_ERR_SINK);
        return 0;
    }
    d->crc = crc_update(d->crc, src, len);
    d->offset += len;
    d->events++;
    d->status_pending = 1;
    return 0;
}

int ble_dfu_status_read(void *ctx, uint16_t handle, uint8_t *dst,
                        uint16_t max, uint16_t *len)
{
    ble_dfu_t *d = ctx;

    (void)handle;
    if (d == NULL || dst == NULL || len == NULL)
        return -1;
    if (max < BLE_DFU_STATUS_LEN)
        return -1;
    build_status(d, dst);
    *len = BLE_DFU_STATUS_LEN;
    return 0;
}

int ble_dfu_notify(ble_dfu_t *d, ble_gatts_t *g, uint16_t status_handle)
{
    uint8_t status[BLE_DFU_STATUS_LEN];

    if (d == NULL || g == NULL)
        return -1;
    if (!d->status_pending)
        return 1;
    d->status_pending = 0;
    if (status_handle == 0)
        return -1;
    build_status(d, status);
    return ble_gatts_notify(g, status_handle, status,
                            BLE_DFU_STATUS_LEN) == 0 ? 0 : -1;
}

int ble_dfu_ram_sink(void *ctx, uint32_t offset, const uint8_t *data,
                     uint16_t len)
{
    ble_dfu_ram_t *r = ctx;

    if (r == NULL || (len != 0 && (r->buf == NULL || data == NULL)))
        return -1;
    if (offset > r->cap || (uint32_t)len > r->cap - offset)
        return -1;
    if (len != 0)
        memcpy(r->buf + offset, data, len);
    return 0;
}

int ble_dfu_discard_sink(void *ctx, uint32_t offset, const uint8_t *data,
                         uint16_t len)
{
    (void)ctx;
    (void)offset;
    (void)data;
    (void)len;
    return 0;
}
