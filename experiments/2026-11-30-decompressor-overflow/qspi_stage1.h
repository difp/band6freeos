/*
 * Stage-1 boot manager for a persistent BLE install on the Mi Band 6.
 *
 * This is the C counterpart of experiments/2026-11-30-decompressor-overflow/
 * stage1_model.py.  It is deliberately hardware-free: the QSPI read/program/
 * erase primitives are supplied through `struct stage1_ops`, so the logic can
 * be tested on a host and the board glue can be written separately.
 *
 * Invariants enforced here:
 *
 *   1. The stock slot (which carries the factory CMAC image) is never
 *      erased or programmed by this driver.
 *   2. `Pp` is written backup-first and CRC-protected; a power loss leaves
 *      at least one valid copy.
 *   3. Committing `Pp.active = custom` is refused until a callback confirms
 *      that the factory CMAC image has been duplicated off the stock slot.
 *   4. The custom slot's boot counter uses two sectors with sequence numbers
 *      and CRC-16; a torn write falls back to the previous record.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef QSPI_STAGE1_H
#define QSPI_STAGE1_H

#include <stddef.h>
#include <stdint.h>

#define STAGE1_SECTOR        0x1000u
#define STAGE1_SLOT_SIZE     0x2FE000u
#define STAGE1_SLOT_A        0x00002000u
#define STAGE1_SLOT_B        0x00400000u
/* Compile-time test defaults.  The live 1.0.6.20 band boots from slot B
 * (active=0x400000), so a real boot manager must call stage1_resolve_slots()
 * after stage1_init(), or use stage1_init_ex() with the active slot as
 * stock and the other slot as custom. */
#define STAGE1_STOCK_BASE    STAGE1_SLOT_A
#define STAGE1_CUSTOM_BASE   STAGE1_SLOT_B
#define STAGE1_MAX_ATTEMPTS  3u

#define STAGE1_PP_PRIMARY    0x00000000u
#define STAGE1_PP_BACKUP     STAGE1_SECTOR

struct stage1_ops {
    /* Return 0 on success, negative on error. */
    int (*read)(void *ctx, uint32_t address, void *buf, size_t len);
    int (*program)(void *ctx, uint32_t address, const void *buf, size_t len);
    int (*erase_sector)(void *ctx, uint32_t address);
    void *ctx;
};

typedef struct stage1 {
    struct stage1_ops ops;
    uint32_t stock_base;
    uint32_t custom_base;
    uint32_t slot_size;

    /* Must return 1 once the factory CMAC image has been copied somewhere
     * that is not the stock slot.  NULL means "never confirmed". */
    int (*cmac_blob_saved)(void *ctx);
    void *blob_ctx;

    /* Diagnostics: number of rejected writes to the stock slot. */
    uint32_t rejected_stock_writes;
} stage1;

enum stage1_action {
    STAGE1_BOOT_STOCK = 0,   /* ROM boots Pp.active (stock) */
    STAGE1_BOOT_CUSTOM,      /* stage-1 counted the attempt; jump to custom */
    STAGE1_ROLLBACK,         /* update was clamped to active; reboot */
    STAGE1_ROLLBACK_RETRY,   /* rollback write failed; reboot and retry */
};

enum stage1_status {
    STAGE1_OK = 0,
    STAGE1_ERR_ARG = -1,
    STAGE1_ERR_IO = -2,
    STAGE1_ERR_INVALID_PP = -3,
    STAGE1_ERR_NOT_STOCK = -4,
    STAGE1_ERR_NO_BACKUP = -5,
    STAGE1_ERR_UNHEALTHY = -6,
    STAGE1_ERR_STOCK_PROTECTED = -7,
};

/* Initialise with the default Mi Band 6 layout. */
void stage1_init(stage1 *s, const struct stage1_ops *ops,
                 int (*cmac_blob_saved)(void *), void *blob_ctx);

/* Initialise with explicit bases (for tests and other layouts). */
int stage1_init_ex(stage1 *s, const struct stage1_ops *ops,
                   uint32_t stock_base, uint32_t custom_base,
                   uint32_t slot_size,
                   int (*cmac_blob_saved)(void *), void *blob_ctx);

/* Product header (`Pp`) access.  The live DA1469x header carries the flash
 * burst registers and the write-config command; stage1_pp_write() preserves
 * them and refuses to invent a header when neither copy is valid. */
int stage1_pp_read(stage1 *s, uint32_t *active, uint32_t *update);
int stage1_pp_write(stage1 *s, uint32_t active, uint32_t update);

/* Verify that the factory CMAC image is present in the untouched stock
 * slot, at stock_base + Qq payload + 0x15260c.  The MIT image reads the
 * blob from there at runtime; it is never copied into our image or
 * redistributed.  This is a plausibility check (Cortex-M0+ initial SP in
 * SRAM, Thumb reset vector), not a hash of the vendor blob. */
int stage1_cmac_source_check(const stage1 *s);

/* Read Pp and set stock_base = active slot, custom_base = the other slot.
 * On the live band this yields stock=0x400000 and custom=0x2000. */
int stage1_resolve_slots(stage1 *s);

/* Boot counter access.  `stage1_counter_load` never fails: a missing or
 * corrupt counter reads as sequence 0, count 0. */
void stage1_counter_load(stage1 *s, uint32_t *sequence, uint32_t *count);
uint32_t stage1_counter_bump(stage1 *s);
int stage1_counter_reset(stage1 *s);

/* The 0x82 shellcode's install: active = stock, update = custom.  Refused
 * unless the current active slot is the stock slot. */
int stage1_install(stage1 *s);

/* Called by stage-1 on every boot before jumping to the custom image.
 * A crash before `stage1_mark_healthy` consumes one attempt.  The attempt
 * must be persisted before the jump: if the counter write or its read-back
 * fails, the decision is a rollback to stock, never a jump into custom. */
int stage1_boot_decide(stage1 *s, enum stage1_action *action);

/* Called by the custom image once it is known to boot and reach its main
 * loop.  Clears the attempt counter. */
int stage1_mark_healthy(stage1 *s);

/* The persistent commit point: `Pp.active = custom`.  Refused until the
 * CMAC backup callback succeeds and the counter is zero. */
int stage1_commit_custom(stage1 *s);

#endif /* QSPI_STAGE1_H */
