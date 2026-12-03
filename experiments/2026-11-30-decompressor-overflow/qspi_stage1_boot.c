/*
 * Stage-1 chainloader contract.  See qspi_stage1_boot.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_stage1_boot.h"

#include <string.h>

#define BOOT_CHUNK 1024u
#define QQ_PAYLOAD_OFF 0x400u
#define QQ_HEADER_MIN  16u

/* QSPI execution window: absolute flash offset X is mapped at 0x16000000+X
 * when the DA1469x booter remaps the active image.  The OS is linked there,
 * so its reset vector is an alias address, not a flash offset. */
#define STAGE1_ALIAS_BASE 0x16000000u

#define SRAM_LO 0x20000000u
#define SRAM_HI 0x20080000u

static uint8_t g_read_buf[BOOT_CHUNK];

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int boot_read(const stage1 *s, uint32_t address, void *buf, size_t len)
{
    if (s == NULL || s->ops.read == NULL) {
        return STAGE1_ERR_IO;
    }
    return s->ops.read(s->ops.ctx, address, buf, len) == 0 ? 0
                                                           : STAGE1_ERR_IO;
}

/* CRC-32 (ISO-HDLC / zlib), matching the Qq container and the vendor tool. */
static uint32_t crc32_update(uint32_t crc, const uint8_t *data, size_t len)
{
    size_t i;
    int bit;
    for (i = 0; i < len; i++) {
        crc ^= data[i];
        for (bit = 0; bit < 8; bit++) {
            crc = (crc & 1u) ? ((crc >> 1) ^ 0xEDB88320u) : (crc >> 1);
        }
    }
    return crc;
}

static int payload_crc32(const stage1 *s, uint32_t address, uint32_t len,
                         uint32_t *out)
{
    uint32_t crc = 0xFFFFFFFFu;
    while (len != 0) {
        size_t take = len > sizeof(g_read_buf) ? sizeof(g_read_buf) : len;
        int rc = boot_read(s, address, g_read_buf, take);
        if (rc != 0) {
            return rc;
        }
        crc = crc32_update(crc, g_read_buf, take);
        address += (uint32_t)take;
        len -= (uint32_t)take;
    }
    *out = crc ^ 0xFFFFFFFFu;
    return STAGE1_OK;
}

int stage1_os_inspect(const stage1 *s, uint32_t os_base,
                      struct stage1_os_info *info)
{
    uint8_t header[QQ_HEADER_MIN];
    uint8_t vec[8];
    uint32_t payload, stored_crc, slot_end, alias;
    int rc;

    if (s == NULL || info == NULL) {
        return STAGE1_ERR_ARG;
    }
    memset(info, 0, sizeof(*info));
    if (os_base < s->custom_base || (os_base & 3u) != 0u) {
        return STAGE1_ERR_ARG;
    }
    if (os_base > s->custom_base + s->slot_size ||
        QQ_PAYLOAD_OFF > s->custom_base + s->slot_size - os_base) {
        return STAGE1_ERR_ARG;
    }
    slot_end = s->custom_base + s->slot_size - 2u * STAGE1_SECTOR;
    if (os_base > slot_end || QQ_PAYLOAD_OFF > slot_end - os_base) {
        return STAGE1_ERR_ARG;
    }

    if (boot_read(s, os_base, header, sizeof(header)) != 0) {
        return STAGE1_ERR_IO;
    }
    if (header[0] != 'Q' || header[1] != 'q') {
        return STAGE1_ERR_UNHEALTHY;
    }
    payload = get32(header + 2);
    stored_crc = get32(header + 6);
    if (payload < 8u || payload > STAGE1_OS_MAX_SIZE - QQ_PAYLOAD_OFF) {
        return STAGE1_ERR_UNHEALTHY;
    }
    if (payload > slot_end - os_base - QQ_PAYLOAD_OFF) {
        return STAGE1_ERR_UNHEALTHY;
    }

    if (boot_read(s, os_base + QQ_PAYLOAD_OFF, vec, sizeof(vec)) != 0) {
        return STAGE1_ERR_IO;
    }
    if (get32(vec) < SRAM_LO || get32(vec) > SRAM_HI ||
        (get32(vec) & 7u) != 0u ||
        (get32(vec) >= STAGE1_CMAC_LOAD &&
         get32(vec) < STAGE1_CMAC_LOAD + STAGE1_CMAC_SIZE)) {
        return STAGE1_ERR_UNHEALTHY;
    }
    alias = STAGE1_ALIAS_BASE + os_base + QQ_PAYLOAD_OFF;
    if ((get32(vec + 4) & 1u) == 0u || get32(vec + 4) < alias ||
        get32(vec + 4) >= alias + payload) {
        return STAGE1_ERR_UNHEALTHY;
    }

    rc = payload_crc32(s, os_base + QQ_PAYLOAD_OFF, payload, &info->payload_crc);
    if (rc != STAGE1_OK) {
        return rc;
    }
    if (info->payload_crc != stored_crc) {
        return STAGE1_ERR_UNHEALTHY;
    }

    info->image_base = os_base;
    info->payload_base = os_base + QQ_PAYLOAD_OFF;
    info->payload_size = payload;
    info->sp = get32(vec);
    info->reset = get32(vec + 4);
    return STAGE1_OK;
}

int stage1_cmac_source_info(const stage1 *s, struct stage1_cmac_info *info)
{
    uint8_t vec[8];
    uint32_t base, sp, reset;

    if (s == NULL || info == NULL) {
        return STAGE1_ERR_ARG;
    }
    memset(info, 0, sizeof(*info));
    base = s->stock_base + QQ_PAYLOAD_OFF + STAGE1_CMAC_OFF;
    if (base < s->stock_base ||
        base + STAGE1_CMAC_SIZE > s->stock_base + s->slot_size) {
        return STAGE1_ERR_ARG;
    }
    if (boot_read(s, base, vec, sizeof(vec)) != 0) {
        return STAGE1_ERR_IO;
    }
    sp = get32(vec);
    reset = get32(vec + 4);
    if (sp < SRAM_LO || sp > SRAM_HI || (sp & 7u) != 0u) {
        return STAGE1_ERR_UNHEALTHY;
    }
    if ((reset & 1u) == 0u || reset == 0u || reset == 0xFFFFFFFFu) {
        return STAGE1_ERR_UNHEALTHY;
    }
    info->source = base;
    info->size = STAGE1_CMAC_SIZE;
    info->load = STAGE1_CMAC_LOAD;
    return STAGE1_OK;
}

int stage1_cmac_copy(const stage1 *s, const struct stage1_cmac_info *info,
                     void *dst, size_t dst_size)
{
    uint8_t *out = dst;
    uint32_t address, left;

    if (s == NULL || info == NULL || dst == NULL ||
        info->size == 0 || dst_size < info->size) {
        return STAGE1_ERR_ARG;
    }
    address = info->source;
    left = info->size;
    while (left != 0) {
        size_t take = left > sizeof(g_read_buf) ? sizeof(g_read_buf) : left;
        int rc = boot_read(s, address, g_read_buf, take);
        if (rc != STAGE1_OK) {
            return rc;
        }
        memcpy(out, g_read_buf, take);
        out += take;
        address += (uint32_t)take;
        left -= (uint32_t)take;
    }
    return STAGE1_OK;
}

int stage1_rollback_to_stock(stage1 *s)
{
    uint32_t active, update;

    if (s == NULL) {
        return STAGE1_ERR_ARG;
    }
    if (stage1_pp_read(s, &active, &update) != STAGE1_OK) {
        return STAGE1_ERR_INVALID_PP;
    }
    if (update == active) {
        return STAGE1_OK;   /* nothing pending: do not rewrite Pp */
    }
    return stage1_pp_write(s, active, active);
}

int stage1_os_mark_healthy(const struct stage1_handoff *h,
                           const struct stage1_ops *ops)
{
    stage1 s;
    uint32_t slot_size, sequence, count;

    if (h == NULL || ops == NULL || h->magic != STAGE1_HANDOFF_MAGIC ||
        h->version != STAGE1_HANDOFF_VERSION) {
        return STAGE1_ERR_ARG;
    }
    if (h->counter_a <= h->custom_base + 2u * STAGE1_SECTOR ||
        h->counter_b != h->counter_a - STAGE1_SECTOR) {
        return STAGE1_ERR_ARG;
    }
    slot_size = h->counter_a + STAGE1_SECTOR - h->custom_base;
    if ((slot_size % STAGE1_SECTOR) != 0 || slot_size < 3u * STAGE1_SECTOR ||
        stage1_init_ex(&s, ops, h->stock_base, h->custom_base, slot_size,
                       NULL, NULL) != STAGE1_OK) {
        return STAGE1_ERR_ARG;
    }
    if (stage1_counter_reset(&s) != STAGE1_OK) {
        return STAGE1_ERR_IO;
    }
    stage1_counter_load(&s, &sequence, &count);
    return count == 0 ? STAGE1_OK : STAGE1_ERR_IO;
}

int stage1_boot_prepare(stage1 *s, struct stage1_boot_plan *plan)
{
    uint32_t sequence, count;
    int rc;

    if (s == NULL || plan == NULL) {
        return STAGE1_ERR_ARG;
    }
    memset(plan, 0, sizeof(*plan));

    rc = stage1_resolve_slots(s);
    if (rc != STAGE1_OK) {
        return rc;
    }
    rc = stage1_cmac_source_info(s, &plan->cmac);
    if (rc != STAGE1_OK) {
        return rc;
    }
    rc = stage1_os_inspect(s, s->custom_base + STAGE1_OS_OFFSET, &plan->os);
    if (rc != STAGE1_OK) {
        return rc;
    }

    rc = stage1_boot_decide(s, &plan->action);
    stage1_counter_load(s, &sequence, &count);

    plan->handoff.magic = STAGE1_HANDOFF_MAGIC;
    plan->handoff.version = STAGE1_HANDOFF_VERSION;
    plan->handoff.stock_base = s->stock_base;
    plan->handoff.custom_base = s->custom_base;
    plan->handoff.os_base = plan->os.image_base;
    plan->handoff.os_payload = plan->os.payload_base;
    plan->handoff.os_vtor = STAGE1_ALIAS_BASE + plan->os.payload_base;
    plan->handoff.os_size = plan->os.payload_size;
    plan->handoff.os_sp = plan->os.sp;
    plan->handoff.os_reset = plan->os.reset;
    plan->handoff.cmac_src = plan->cmac.source;
    plan->handoff.cmac_size = plan->cmac.size;
    plan->handoff.cmac_load = plan->cmac.load;
    plan->handoff.attempts = count;
    plan->handoff.counter_a = s->custom_base + s->slot_size - STAGE1_SECTOR;
    plan->handoff.counter_b = s->custom_base + s->slot_size -
                              2u * STAGE1_SECTOR;
    return rc;
}
