/*
 * nvms_record.c - MIT reader for the stock "ble_platform" config records.
 * See nvms_record.h for the firmware evidence behind the map.
 *
 * SPDX-License-Identifier: MIT
 */
#include "nvms_record.h"

#include <string.h>

/* Payload 0x217b94: nine 8-byte entries.  The lengths include the stock
 * trailing flag byte (e.g. id 0x07 stores 2 data bytes plus the flag). */
const struct nvms_record_entry nvms_ble_platform_map[] = {
    { 0x01u, 0u, 0x07u, 0x00u },
    { 0x07u, 0u, 0x03u, 0x07u },
    { 0x11u, 0u, 0x02u, 0x13u },
    { 0x40u, 0u, 0x03u, 0x17u },
    { 0x41u, 0u, 0x02u, 0x1Au },
    { 0x42u, 0u, 0x02u, 0x1Cu },
    { 0x43u, 0u, 0x03u, 0x1Eu },
    { 0x44u, 0u, 0x03u, 0x21u },
    { 0x80u, 0u, 0x11u, 0x24u },
};

const unsigned nvms_ble_platform_count =
    sizeof(nvms_ble_platform_map) / sizeof(nvms_ble_platform_map[0]);

const struct nvms_record_entry *nvms_record_find(uint8_t id)
{
    unsigned i;

    for (i = 0; i < nvms_ble_platform_count; i++) {
        const struct nvms_record_entry *e = &nvms_ble_platform_map[i];

        /* Only fixed-length records are implemented; a set bit 0 means the
         * record carries its own u16 length, which the stock table does not
         * use for these ids. */
        if (e->id == id && (e->flags & 0x01u) == 0)
            return e;
    }
    return NULL;
}

int nvms_record_read(const struct nvms_store *store, uint8_t id,
                     void *dst, uint16_t cap, uint16_t *len)
{
    const struct nvms_record_entry *e;
    uint8_t *out = dst;

    if (store == NULL || store->read == NULL || dst == NULL || len == NULL)
        return NVMS_ERR_ARG;

    e = nvms_record_find(id);
    if (e == NULL)
        return NVMS_ERR_MISSING;
    if (e->len == 0 || e->len > cap)
        return NVMS_ERR_SIZE;
    if (e->offset > store->size || e->len > store->size - e->offset)
        return NVMS_ERR_ARG;
    if (store->read(store->ctx, e->offset, out, e->len) != 0)
        return NVMS_ERR_IO;
    *len = e->len;
    return NVMS_OK;
}
