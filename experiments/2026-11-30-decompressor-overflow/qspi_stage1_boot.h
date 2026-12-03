/*
 * Stage-1 chainloader contract for the Mi Band 6.
 *
 * The ROM boots `Pp.update` when it differs from `Pp.active`.  On the live
 * band `Pp.active` stays on the stock slot (0x400000), so the custom slot
 * (0x2000) is the update image and ROM enters stage-1 at offset 0 of that
 * slot.  Stage-1 owns the head of the custom slot and chainloads the OS
 * from a fixed offset inside the same slot:
 *
 *   custom_base + 0x00000 .. +0x1FFFF   stage-1 (this image, ~50 KB)
 *   custom_base + 0x20000 .. tail-8KB   OS image (Qq, payload at +0x400)
 *   custom_base + slot_size - 8KB       A/B boot counter
 *
 * This module is hardware-free: all flash access goes through
 * `struct stage1_ops`, so the contract is tested on the host.  It does not
 * write flash itself; `stage1_boot_decide()` owns the counter/rollback
 * policy.  It never copies the factory CMAC blob into the OS image: the
 * blob stays in the untouched stock slot and is copied to CMAC code RAM
 * only at boot.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef QSPI_STAGE1_BOOT_H
#define QSPI_STAGE1_BOOT_H

#include "qspi_stage1.h"

/* OS image offset inside the custom slot.  Stage-1 reserves the first
 * 128 KiB, which is more than the current ~50 KiB stage-1 image. */
#define STAGE1_OS_OFFSET     0x00020000u
#define STAGE1_QQ_PAYLOAD    0x00000400u
#define STAGE1_QQ_HEADER     0x00000010u

/* The OS must end before the two counter sectors at the slot tail. */
#define STAGE1_OS_MAX_SIZE \
    (STAGE1_SLOT_SIZE - STAGE1_OS_OFFSET - 2u * STAGE1_SECTOR)

/* Factory CMAC image: stock Qq payload + 0x15260c, 91 672 bytes.  The DA1469x
 * maps CMAC code RAM at 0x20035400 (0x00835400 through the code alias). */
#define STAGE1_CMAC_OFF      0x0015260Cu
#define STAGE1_CMAC_SIZE     0x00016618u
#define STAGE1_CMAC_LOAD     0x20035400u

#define STAGE1_HANDOFF_MAGIC 0x48314253u  /* "SB1H" little-endian */
#define STAGE1_HANDOFF_VERSION 1u

struct stage1_os_info {
    uint32_t image_base;    /* Qq container start */
    uint32_t payload_base;  /* image_base + 0x400 */
    uint32_t payload_size;
    uint32_t payload_crc;   /* stored in the Qq header */
    uint32_t sp;
    uint32_t reset;         /* Thumb address */
};

struct stage1_cmac_info {
    uint32_t source;        /* absolute QSPI offset of the blob */
    uint32_t size;
    uint32_t load;          /* CMAC code RAM */
};

struct stage1_handoff {
    uint32_t magic;
    uint32_t version;
    uint32_t stock_base;
    uint32_t custom_base;
    uint32_t os_base;
    uint32_t os_payload;
    uint32_t os_vtor;       /* QSPI alias of os_payload */
    uint32_t os_size;
    uint32_t os_sp;
    uint32_t os_reset;
    uint32_t cmac_src;
    uint32_t cmac_size;
    uint32_t cmac_load;
    uint32_t attempts;
    uint32_t counter_a;
    uint32_t counter_b;
    uint32_t reserved[2];
};

struct stage1_boot_plan {
    enum stage1_action action;
    struct stage1_os_info os;
    struct stage1_cmac_info cmac;
    struct stage1_handoff handoff;
};

/* Validate a Qq OS image at `os_base`: container magic, payload size and
 * CRC-32, Cortex-M SP and Thumb reset vector inside the payload. */
int stage1_os_inspect(const stage1 *s, uint32_t os_base,
                      struct stage1_os_info *info);

/* Locate and validate the factory CMAC image in the stock slot. */
int stage1_cmac_source_info(const stage1 *s, struct stage1_cmac_info *info);

/* Copy the factory CMAC blob to `dst` (normally STAGE1_CMAC_LOAD).  The blob
 * is read from the stock slot; it is not part of any distributable image. */
int stage1_cmac_copy(const stage1 *s, const struct stage1_cmac_info *info,
                     void *dst, size_t dst_size);

/* Resolve slots, validate CMAC + OS, then run the counter/rollback policy.
 * On STAGE1_OK the plan is fully populated; `action` says what to do next.
 * An invalid OS or CMAC is reported as STAGE1_ERR_UNHEALTHY and no counter
 * is consumed, so the caller can roll back immediately. */
int stage1_boot_prepare(stage1 *s, struct stage1_boot_plan *plan);

/* Write `Pp.update = Pp.active` without consuming an attempt. */
int stage1_rollback_to_stock(stage1 *s);

/* Reset the boot counter after the OS reaches its main loop.  The counter
 * addresses come from the handoff; `ops` must be able to erase and program
 * the two tail sectors.  Returns STAGE1_OK only when the count reads back
 * as zero. */
int stage1_os_mark_healthy(const struct stage1_handoff *h,
                           const struct stage1_ops *ops);

#endif /* QSPI_STAGE1_BOOT_H */
