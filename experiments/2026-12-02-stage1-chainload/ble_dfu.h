/*
 * MIT BLE firmware-transfer service for the MIT OS.
 *
 * Three characteristics on one 16-bit service:
 *
 *   0xFEE0  service
 *   0xFEE1  control   write          BEGIN / END / ABORT
 *   0xFEE2  data      write-no-rsp   sequential image bytes
 *   0xFEE3  status    read + notify  state, offset, total, CRC
 *
 * BEGIN carries `total(4 LE) | crc32(4 LE)` where the CRC is the standard
 * reflected CRC-32 (polynomial 0xEDB88320, init 0xFFFFFFFF, final xor
 * 0xFFFFFFFF) of the complete image.  DATA appends to the transfer in
 * arrival order; END checks the length and the CRC.
 *
 * The transfer core never touches flash.  It hands every chunk to a sink:
 * the offline tests store into RAM, the OS uses a verify-only sink until a
 * QSPI write driver has been proven on hardware.  That keeps `Pp`, the boot
 * counters and both code slots out of scope for this module.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef BLE_DFU_H
#define BLE_DFU_H

#include "ble_gatts.h"

#include <stdint.h>

#define BLE_DFU_SERVICE_UUID 0xFEE0u
#define BLE_DFU_CONTROL_UUID 0xFEE1u
#define BLE_DFU_DATA_UUID    0xFEE2u
#define BLE_DFU_STATUS_UUID  0xFEE3u

/* Control-point opcodes. */
#define BLE_DFU_OP_BEGIN 0x01u
#define BLE_DFU_OP_END   0x03u
#define BLE_DFU_OP_ABORT 0x04u

/* Transfer states, also reported in status[0]. */
#define BLE_DFU_ST_IDLE      0u
#define BLE_DFU_ST_RECEIVING 1u
#define BLE_DFU_ST_COMPLETE  2u
#define BLE_DFU_ST_ERROR     3u
#define BLE_DFU_ST_ABORTED   4u

/* Status[1] error codes. */
#define BLE_DFU_ERR_NONE     0u
#define BLE_DFU_ERR_LENGTH   1u
#define BLE_DFU_ERR_STATE    2u
#define BLE_DFU_ERR_OVERSIZE 3u
#define BLE_DFU_ERR_CRC      4u
#define BLE_DFU_ERR_SHORT    5u
#define BLE_DFU_ERR_SINK     6u
#define BLE_DFU_ERR_OPCODE   7u

/* Status[2] flags. */
#define BLE_DFU_FLAG_STORED   0x01u
#define BLE_DFU_FLAG_VERIFIED 0x02u

#define BLE_DFU_STATUS_LEN 16u

/* Receives one sequential chunk.  Returns 0 on success, non-zero to abort
 * the transfer with BLE_DFU_ERR_SINK.  Implementations must not write flash
 * unless the caller has explicitly proven that path. */
typedef int (*ble_dfu_sink_t)(void *ctx, uint32_t offset,
                              const uint8_t *data, uint16_t len);

typedef struct {
    ble_dfu_sink_t sink;
    void *sink_ctx;
    uint32_t capacity;      /* largest accepted total */
    uint8_t  stores;        /* sink keeps the image (status flag) */

    uint8_t  state;
    uint8_t  error;
    uint16_t dropped;       /* DATA written outside RECEIVING */
    uint32_t total;
    uint32_t offset;
    uint32_t crc;           /* raw running CRC (pre-final-xor) */
    uint32_t expected;      /* CRC announced by BEGIN */
    uint32_t events;        /* state/offset changes, for diagnostics */
    volatile uint8_t status_pending;

    ble_gatts_char_def_t chars[3];
    ble_gatts_service_def_t svc;
} ble_dfu_t;

/* Reset the transfer.  `sink` may be NULL only when `capacity` is zero. */
void ble_dfu_init(ble_dfu_t *d, ble_dfu_sink_t sink, void *sink_ctx,
                  uint32_t capacity, int stores);

/* Fill d->chars/d->svc and return a service definition ready for
 * ble_gatts_init().  The returned pointers stay valid for the life of *d. */
const ble_gatts_service_def_t *ble_dfu_service(ble_dfu_t *d);

/* Characteristic callbacks (exposed for tests and for manual routing). */
int ble_dfu_control_write(void *ctx, uint16_t handle, const uint8_t *src,
                          uint16_t len);
int ble_dfu_data_write(void *ctx, uint16_t handle, const uint8_t *src,
                       uint16_t len);
int ble_dfu_status_read(void *ctx, uint16_t handle, uint8_t *dst,
                        uint16_t max, uint16_t *len);

/* Send a status notification if one is pending and the peer subscribed.
 * Returns 0 when sent, 1 when nothing was pending, -1 when the notification
 * could not be sent. */
int ble_dfu_notify(ble_dfu_t *d, ble_gatts_t *g, uint16_t status_handle);

/* Standard CRC-32 (IEEE 802.3). */
uint32_t ble_dfu_crc32(const uint8_t *data, uint32_t len);

/* Sinks.  `ble_dfu_ram_sink` needs a `ble_dfu_ram_t`; the discard sink only
 * accounts for the bytes so a full image can be verified without storing it
 * and without touching flash. */
typedef struct {
    uint8_t *buf;
    uint32_t cap;
} ble_dfu_ram_t;

int ble_dfu_ram_sink(void *ctx, uint32_t offset, const uint8_t *data,
                     uint16_t len);
int ble_dfu_discard_sink(void *ctx, uint32_t offset, const uint8_t *data,
                         uint16_t len);

#endif /* BLE_DFU_H */
