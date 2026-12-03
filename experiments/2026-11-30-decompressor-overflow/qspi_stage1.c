/*
 * Stage-1 boot manager implementation.  See qspi_stage1.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_stage1.h"

#include <string.h>

#define PP_MAGIC        "Pp"
#define PP_ACTIVE_OFF   2u
#define PP_UPDATE_OFF   6u
#define PP_BURST_A_OFF  0x0Au
#define PP_BURST_B_OFF  0x0Eu
#define PP_CONFIG_TYPE  0x12u
#define PP_CONFIG_LEN   0x14u
#define PP_CONFIG       0x16u
#define PP_HEADER_MIN   0x18u

#define COUNTER_MAGIC   "BC01"
#define COUNTER_BODY    12u   /* magic(4) + seq(4) + count(4) */
#define COUNTER_CRC_OFF 12u
#define COUNTER_RECORD  14u

static uint16_t crc16_ccitt_false(const uint8_t *data, size_t len) {
    uint16_t crc = 0xFFFFu;
    size_t i;
    int bit;
    for (i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (bit = 0; bit < 8; bit++) {
            crc = (crc & 0x8000u) ? (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u)
                                  : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

static void put16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}

static uint16_t get16(const uint8_t *p) {
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static uint32_t get32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* The boot manager is single-threaded and every caller reads or builds at
 * most one sector.  A shared scratch buffer keeps 4 KB off the stack, which
 * matters on the 2 KB Zephyr main stack.  Do not call these helpers from two
 * contexts concurrently. */
static uint8_t g_sector[STAGE1_SECTOR];

static int read_exact(const stage1 *s, uint32_t address, void *buf, size_t len) {
    if (s->ops.read == NULL) {
        return STAGE1_ERR_IO;
    }
    return s->ops.read(s->ops.ctx, address, buf, len) == 0 ? 0 : STAGE1_ERR_IO;
}

static int in_range(uint32_t address, size_t len, uint32_t base, uint32_t size) {
    uint32_t end = address + (uint32_t)len;
    return address < base + size && end > base;
}

/* Refuse anything that intersects the stock slot.  The guard is applied to
 * every erase and program, not only to the public Pp/counter helpers. */
static int stock_guard(stage1 *s, uint32_t address, size_t len) {
    if (in_range(address, len, s->stock_base, s->slot_size)) {
        s->rejected_stock_writes++;
        return STAGE1_ERR_STOCK_PROTECTED;
    }
    return STAGE1_OK;
}

static int sector_write(stage1 *s, uint32_t address, const void *data,
                        size_t len) {
    int rc;
    if (len > STAGE1_SECTOR) {
        return STAGE1_ERR_ARG;
    }
    rc = stock_guard(s, address, STAGE1_SECTOR);
    if (rc != STAGE1_OK) {
        return rc;
    }
    if (s->ops.erase_sector == NULL || s->ops.program == NULL) {
        return STAGE1_ERR_IO;
    }
    if (s->ops.erase_sector(s->ops.ctx, address) != 0) {
        return STAGE1_ERR_IO;
    }
    if (len != 0 && s->ops.program(s->ops.ctx, address, data, len) != 0) {
        return STAGE1_ERR_IO;
    }
    return STAGE1_OK;
}

/* ---- product header ---------------------------------------------------- */

/* Real DA1469x Pp header:
 *   0x00 "Pp" | 0x02 active | 0x06 update | 0x0A burstcmda |
 *   0x0E burstcmdb | 0x12 config type | 0x14 config length |
 *   0x16 config bytes | CRC16/XMODEM over 0x00..0x15+length.
 * The previous version treated only the first 10 bytes as the body, which
 * would have dropped the flash burst configuration on a live write. */
static int pp_record_len(const uint8_t *img, size_t *out) {
    uint16_t len;
    if (memcmp(img, PP_MAGIC, 2) != 0) {
        return 0;
    }
    len = get16(img + PP_CONFIG_LEN);
    if ((size_t)len > STAGE1_SECTOR - PP_HEADER_MIN) {
        return 0;
    }
    *out = PP_CONFIG + (size_t)len + 2u;
    return 1;
}

static int pp_decode(const uint8_t *img, uint32_t *active, uint32_t *update) {
    size_t record;
    if (!pp_record_len(img, &record)) {
        return 0;
    }
    if (get16(img + record - 2) != crc16_ccitt_false(img, record - 2)) {
        return 0;
    }
    *active = get32(img + PP_ACTIVE_OFF);
    *update = get32(img + PP_UPDATE_OFF);
    return 1;
}

static int pp_patch(uint8_t *img, uint32_t active, uint32_t update) {
    size_t record;
    if (!pp_record_len(img, &record)) {
        return 0;
    }
    put32(img + PP_ACTIVE_OFF, active);
    put32(img + PP_UPDATE_OFF, update);
    put16(img + record - 2, crc16_ccitt_false(img, record - 2));
    return 1;
}

static int slot_is_valid(const stage1 *s, uint32_t slot) {
    return slot == s->stock_base || slot == s->custom_base;
}

int stage1_pp_read(stage1 *s, uint32_t *active, uint32_t *update) {
    uint8_t *img = g_sector;
    if (s == NULL || active == NULL || update == NULL) {
        return STAGE1_ERR_ARG;
    }
    if (read_exact(s, STAGE1_PP_PRIMARY, img, STAGE1_SECTOR) == 0 &&
        pp_decode(img, active, update)) {
        return STAGE1_OK;
    }
    if (read_exact(s, STAGE1_PP_BACKUP, img, STAGE1_SECTOR) == 0 &&
        pp_decode(img, active, update)) {
        return STAGE1_OK;
    }
    return STAGE1_ERR_INVALID_PP;
}

int stage1_resolve_slots(stage1 *s) {
    uint32_t active, update;
    int rc;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    rc = stage1_pp_read(s, &active, &update);
    if (rc != STAGE1_OK) {
        return rc;
    }
    if (active == STAGE1_SLOT_A) {
        s->stock_base = STAGE1_SLOT_A;
        s->custom_base = STAGE1_SLOT_B;
    } else if (active == STAGE1_SLOT_B) {
        s->stock_base = STAGE1_SLOT_B;
        s->custom_base = STAGE1_SLOT_A;
    } else {
        return STAGE1_ERR_ARG;
    }
    s->slot_size = STAGE1_SLOT_SIZE;
    return STAGE1_OK;
}

int stage1_pp_write(stage1 *s, uint32_t active, uint32_t update) {
    uint8_t *img = g_sector;
    uint32_t a, u;
    int rc;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    if (!slot_is_valid(s, active) || !slot_is_valid(s, update)) {
        return STAGE1_ERR_ARG;
    }
    /* Never invent a header: the live burst/config bytes are device-specific
     * and must be preserved.  Read the primary, fall back to the backup. */
    if (read_exact(s, STAGE1_PP_PRIMARY, img, STAGE1_SECTOR) != 0 ||
        !pp_decode(img, &a, &u)) {
        if (read_exact(s, STAGE1_PP_BACKUP, img, STAGE1_SECTOR) != 0 ||
            !pp_decode(img, &a, &u)) {
            return STAGE1_ERR_INVALID_PP;
        }
    }
    if (!pp_patch(img, active, update)) {
        return STAGE1_ERR_INVALID_PP;
    }

    /* Backup first: a failed primary write is then recoverable.  Program the
     * whole sector so any non-0xFF bytes outside the header survive too. */
    rc = sector_write(s, STAGE1_PP_BACKUP, img, STAGE1_SECTOR);
    if (rc != STAGE1_OK) {
        return rc;
    }
    (void)sector_write(s, STAGE1_PP_PRIMARY, img, STAGE1_SECTOR);

    if (stage1_pp_read(s, &a, &u) == STAGE1_OK && a == active && u == update) {
        return STAGE1_OK;
    }
    return STAGE1_ERR_IO;
}

/* ---- factory CMAC source ----------------------------------------------- */

/* The stock 1.0.6.20 slot is a Qq container: payload at +0x400, and the
 * Cortex-M0+ CMAC image starts 0x15260c bytes into that payload (91 672
 * bytes).  The MIT firmware copies it to CMAC SRAM at boot, exactly like
 * the stock app; the blob stays in the untouched stock slot and is never
 * part of our image.  Only the vector table is inspected here. */
#define STAGE1_QQ_PAYLOAD_OFF 0x400u
#define STAGE1_CMAC_OFF       0x15260Cu
#define STAGE1_CMAC_SIZE      0x16618u
#define STAGE1_SRAM_LO        0x20000000u
#define STAGE1_SRAM_HI        0x20080000u

int stage1_cmac_source_check(const stage1 *s) {
    uint8_t vec[8];
    uint32_t base, sp, reset;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    base = s->stock_base + STAGE1_QQ_PAYLOAD_OFF + STAGE1_CMAC_OFF;
    if (base < s->stock_base ||
        base + STAGE1_CMAC_SIZE > s->stock_base + s->slot_size) {
        return STAGE1_ERR_ARG;
    }
    if (read_exact(s, base, vec, sizeof(vec)) != 0) {
        return STAGE1_ERR_IO;
    }
    sp = get32(vec);
    reset = get32(vec + 4);
    if (sp < STAGE1_SRAM_LO || sp > STAGE1_SRAM_HI || (sp & 7u) != 0u) {
        return STAGE1_ERR_UNHEALTHY;
    }
    if ((reset & 1u) == 0u || reset == 0u || reset == 0xFFFFFFFFu) {
        return STAGE1_ERR_UNHEALTHY;
    }
    return STAGE1_OK;
}

/* ---- boot counter ------------------------------------------------------ */

static uint32_t counter_sector(const stage1 *s, int index) {
    /* Two sectors at the tail of the custom slot. */
    uint32_t tail = s->custom_base + s->slot_size;
    return index == 0 ? tail - 1u * STAGE1_SECTOR
                      : tail - 2u * STAGE1_SECTOR;
}

static void counter_encode(uint8_t *img, uint32_t sequence, uint32_t count) {
    memset(img, 0xFF, STAGE1_SECTOR);
    memcpy(img, COUNTER_MAGIC, 4);
    put32(img + 4, sequence);
    put32(img + 8, count);
    put16(img + COUNTER_CRC_OFF,
          crc16_ccitt_false(img, COUNTER_BODY));
}

static int counter_decode(const uint8_t *img, uint32_t *sequence,
                          uint32_t *count) {
    if (memcmp(img, COUNTER_MAGIC, 4) != 0) {
        return 0;
    }
    if (get16(img + COUNTER_CRC_OFF) !=
        crc16_ccitt_false(img, COUNTER_BODY)) {
        return 0;
    }
    *sequence = get32(img + 4);
    *count = get32(img + 8);
    return 1;
}

static int counter_read_one(stage1 *s, int index, uint32_t *sequence,
                            uint32_t *count) {
    uint8_t *img = g_sector;
    if (read_exact(s, counter_sector(s, index), img, STAGE1_SECTOR) != 0) {
        return 0;
    }
    return counter_decode(img, sequence, count);
}

void stage1_counter_load(stage1 *s, uint32_t *sequence, uint32_t *count) {
    uint32_t s0 = 0, c0 = 0, s1 = 0, c1 = 0;
    int v0, v1;
    if (sequence == NULL || count == NULL) {
        return;
    }
    v0 = counter_read_one(s, 0, &s0, &c0);
    v1 = counter_read_one(s, 1, &s1, &c1);
    if (v0 && v1) {
        if (s0 >= s1) {
            *sequence = s0;
            *count = c0;
        } else {
            *sequence = s1;
            *count = c1;
        }
    } else if (v0) {
        *sequence = s0;
        *count = c0;
    } else if (v1) {
        *sequence = s1;
        *count = c1;
    } else {
        *sequence = 0;
        *count = 0;
    }
}

static int counter_next_index(stage1 *s, uint32_t *seq_out) {
    uint32_t s0 = 0, c0 = 0, s1 = 0, c1 = 0;
    int v0 = counter_read_one(s, 0, &s0, &c0);
    int v1 = counter_read_one(s, 1, &s1, &c1);
    if (!v0) {
        *seq_out = v1 ? s1 : 0;
        return 0;
    }
    if (!v1) {
        *seq_out = s0;
        return 1;
    }
    *seq_out = (s0 <= s1) ? s0 : s1;
    return (s0 <= s1) ? 0 : 1;
}

uint32_t stage1_counter_bump(stage1 *s) {
    uint8_t *img = g_sector;
    uint32_t sequence = 0, count = 0, older = 0;
    uint32_t check_seq = 0, check_count = 0;
    int index;
    if (s == NULL) {
        return 0;
    }
    stage1_counter_load(s, &sequence, &count);
    index = counter_next_index(s, &older);
    counter_encode(img, sequence + 1u, count + 1u);
    if (sector_write(s, counter_sector(s, index), img, COUNTER_RECORD) !=
        STAGE1_OK) {
        return count; /* torn write: the previous record still wins */
    }
    if (!counter_read_one(s, index, &check_seq, &check_count)) {
        return count;
    }
    return check_count;
}

int stage1_counter_reset(stage1 *s) {
    uint8_t *img = g_sector;
    uint32_t sequence = 0, count = 0, older = 0;
    int index;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    stage1_counter_load(s, &sequence, &count);
    index = counter_next_index(s, &older);
    counter_encode(img, sequence + 1u, 0u);
    return sector_write(s, counter_sector(s, index), img, COUNTER_RECORD);
}

/* ---- lifecycle --------------------------------------------------------- */

void stage1_init(stage1 *s, const struct stage1_ops *ops,
                 int (*cmac_blob_saved)(void *), void *blob_ctx) {
    (void)stage1_init_ex(s, ops, STAGE1_STOCK_BASE, STAGE1_CUSTOM_BASE,
                         STAGE1_SLOT_SIZE, cmac_blob_saved, blob_ctx);
}

int stage1_init_ex(stage1 *s, const struct stage1_ops *ops,
                   uint32_t stock_base, uint32_t custom_base,
                   uint32_t slot_size,
                   int (*cmac_blob_saved)(void *), void *blob_ctx) {
    if (s == NULL || ops == NULL || slot_size == 0 ||
        (slot_size % STAGE1_SECTOR) != 0 ||
        stock_base == custom_base ||
        (stock_base % STAGE1_SECTOR) != 0 ||
        (custom_base % STAGE1_SECTOR) != 0) {
        return STAGE1_ERR_ARG;
    }
    memset(s, 0, sizeof(*s));
    s->ops = *ops;
    s->stock_base = stock_base;
    s->custom_base = custom_base;
    s->slot_size = slot_size;
    s->cmac_blob_saved = cmac_blob_saved;
    s->blob_ctx = blob_ctx;
    return STAGE1_OK;
}

int stage1_install(stage1 *s) {
    uint32_t active, update;
    int rc;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    rc = stage1_pp_read(s, &active, &update);
    if (rc != STAGE1_OK) {
        /* Refuse to create a product header from scratch: that loses the
         * device-specific burst registers and flash configuration. */
        return rc;
    }
    if (active != s->stock_base) {
        /* A committed custom slot must not be clobbered by a reinstall. */
        return STAGE1_ERR_NOT_STOCK;
    }
    if (stage1_counter_reset(s) != STAGE1_OK) {
        return STAGE1_ERR_IO;
    }
    return stage1_pp_write(s, s->stock_base, s->custom_base);
}

int stage1_boot_decide(stage1 *s, enum stage1_action *action) {
    uint32_t active, update, sequence, count;
    if (s == NULL || action == NULL) {
        return STAGE1_ERR_ARG;
    }
    if (stage1_pp_read(s, &active, &update) != STAGE1_OK) {
        *action = STAGE1_BOOT_STOCK;
        return STAGE1_ERR_INVALID_PP;
    }
    if (update == active) {
        *action = STAGE1_BOOT_STOCK;
        return STAGE1_OK;
    }
    stage1_counter_load(s, &sequence, &count);
    if (count >= STAGE1_MAX_ATTEMPTS) {
        if (stage1_pp_write(s, active, active) != STAGE1_OK) {
            *action = STAGE1_ROLLBACK_RETRY;
            return STAGE1_ERR_IO;
        }
        *action = STAGE1_ROLLBACK;
        return STAGE1_OK;
    }

    /* Fail safe: the attempt must be durable before the custom image is
     * entered.  If the counter write or its read-back fails, jumping to
     * custom would let a crash loop forever, because the count can never
     * reach STAGE1_MAX_ATTEMPTS.  In that case roll back to stock instead. */
    if (stage1_counter_bump(s) != count + 1u) {
        if (stage1_pp_write(s, active, active) != STAGE1_OK) {
            *action = STAGE1_ROLLBACK_RETRY;
            return STAGE1_ERR_IO;
        }
        *action = STAGE1_ROLLBACK;
        return STAGE1_OK;
    }
    *action = STAGE1_BOOT_CUSTOM;
    return STAGE1_OK;
}

int stage1_mark_healthy(stage1 *s) {
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    return stage1_counter_reset(s);
}

int stage1_commit_custom(stage1 *s) {
    uint32_t sequence, count;
    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    if (s->cmac_blob_saved == NULL || !s->cmac_blob_saved(s->blob_ctx)) {
        return STAGE1_ERR_NO_BACKUP;
    }
    stage1_counter_load(s, &sequence, &count);
    if (count != 0) {
        /* The custom image has not proved it boots; commit would brick the
         * rollback path. */
        return STAGE1_ERR_UNHEALTHY;
    }
    return stage1_pp_write(s, s->custom_base, s->custom_base);
}
