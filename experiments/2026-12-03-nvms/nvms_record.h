/*
 * nvms_record.h - MIT reader for the stock "ble_platform" config records.
 *
 * The CMAC host reads its calibration records through payload 0xdf3fc:
 * `record_len(handle,id)` must equal `n+1`, the byte at index n is a flag
 * that must be zero, and the first n bytes are the value.  The platform
 * side of that contract is a flat record map, not a scanned log.
 *
 * Evidence from the official 1.0.6.20 payload:
 *   0xe864c  compares the name with "ble_platform" and opens NVMS id 2;
 *            it wraps the handle with a pointer to 0x217bdc.
 *   0x217bdc { char *name; uint32_t id; ...; entry *map; uint32_t count; }
 *            -> name 0x2176d4 "ble_platform", id 2, map 0x217b94, count 9.
 *   0x217b94 nine 8-byte entries { u8 id; u8 flags; u16 len; u32 offset }.
 *   0xe8680  reads exactly `len` bytes at `offset`; flags bit 0 means the
 *            record begins with its own u16 length (none of the entries
 *            below use that form).
 *
 * Partition 2 is a raw 4 KB region at flash 0x1FFF000 (table at payload
 * 0x217ad8, entry `id 0x02`), so `offset` is simply added to the partition
 * base.  The map is a property of the shipped firmware; a real read-only
 * dump is still needed to confirm the record *values*.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef NVMS_RECORD_H
#define NVMS_RECORD_H

#include <stddef.h>
#include <stdint.h>

#define NVMS_BLE_PLATFORM_ID   0x02u
#define NVMS_BLE_PLATFORM_BASE 0x001FF000u
#define NVMS_BLE_PLATFORM_SIZE 0x00001000u

enum {
    NVMS_OK = 0,
    NVMS_ERR_ARG = -1,
    NVMS_ERR_IO = -2,
    NVMS_ERR_MISSING = -3,
    NVMS_ERR_SIZE = -4,
};

/* `read` returns 0 and fills dst for a partition-relative offset. */
struct nvms_store {
    void *ctx;
    int (*read)(void *ctx, uint32_t offset, void *dst, size_t len);
    uint32_t size;
};

struct nvms_record_entry {
    uint8_t id;
    uint8_t flags;
    uint16_t len;       /* stored bytes, including the trailing flag */
    uint32_t offset;    /* partition-relative byte offset */
};

/* Map recovered from the firmware table at payload 0x217b94. */
extern const struct nvms_record_entry nvms_ble_platform_map[];
extern const unsigned nvms_ble_platform_count;

/* Look up a stock record.  Returns the entry, or NULL when the id is not
 * in the map or uses an unsupported variable-length form. */
const struct nvms_record_entry *nvms_record_find(uint8_t id);

/* Read the whole stored record (data + trailing flag) for `id`.  `len`
 * receives the stored length; it may exceed `cap`, in which case
 * NVMS_ERR_SIZE is returned and nothing is copied. */
int nvms_record_read(const struct nvms_store *store, uint8_t id,
                     void *dst, uint16_t cap, uint16_t *len);

#endif /* NVMS_RECORD_H */
