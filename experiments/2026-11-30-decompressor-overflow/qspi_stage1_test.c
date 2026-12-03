/*
 * Host tests for the stage-1 boot manager.  No hardware is touched: the
 * QSPI calls hit a 7 MiB RAM image with fault injection.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_stage1.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MEM_SIZE 0x700000u

static uint8_t *g_mem;
static int32_t g_fail_program = -1;
static int32_t g_fail_erase = -1;
static int g_checks;

static int fake_read(void *ctx, uint32_t address, void *buf, size_t len) {
    (void)ctx;
    if ((uint64_t)address + len > MEM_SIZE) {
        return -1;
    }
    memcpy(buf, g_mem + address, len);
    return 0;
}

static int fake_program(void *ctx, uint32_t address, const void *buf,
                        size_t len) {
    (void)ctx;
    if ((int32_t)address == g_fail_program) {
        /* A failed program leaves the (already erased) sector at 0xFF. */
        memset(g_mem + (address & ~(STAGE1_SECTOR - 1u)), 0xFF, STAGE1_SECTOR);
        return -1;
    }
    if ((uint64_t)address + len > MEM_SIZE) {
        return -1;
    }
    memcpy(g_mem + address, buf, len);
    return 0;
}

static int fake_erase(void *ctx, uint32_t address) {
    (void)ctx;
    if ((int32_t)address == g_fail_erase) {
        memset(g_mem + address, 0xFF, STAGE1_SECTOR);
        return -1;
    }
    if ((uint64_t)address + STAGE1_SECTOR > MEM_SIZE) {
        return -1;
    }
    memset(g_mem + address, 0xFF, STAGE1_SECTOR);
    return 0;
}

static void check(const char *name, int condition) {
    g_checks++;
    printf("  %s: %s\n", condition ? "PASS" : "FAIL", name);
    if (!condition) {
        exit(1);
    }
}

static int g_blob_saved;
static int blob_cb(void *ctx) {
    return ctx == NULL ? 0 : *(int *)ctx;
}

static stage1 g_s;

static void put16le(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static void put32le(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint16_t test_crc16(const uint8_t *data, size_t len) {
    uint16_t crc = 0xFFFFu;
    size_t i;
    int bit;
    for (i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (bit = 0; bit < 8; bit++) {
            crc = (crc & 0x8000u)
                      ? (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u)
                      : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

/* The live DA1469x Pp record (two copies at 0x0 and 0x1000).  The burst and
 * config bytes are the values dumped from the band on 2026-12-02. */
static void seed_pp(uint32_t active, uint32_t update) {
    uint8_t img[STAGE1_SECTOR];
    memset(img, 0xFF, sizeof(img));
    memcpy(img, "Pp", 2);
    put32le(img + 2, active);
    put32le(img + 6, update);
    put32le(img + 0x0A, 0xA82000EBu);
    put32le(img + 0x0E, 0x00000066u);
    img[0x12] = 0xAA;
    img[0x13] = 0x11;
    put16le(img + 0x14, 3);
    img[0x16] = 0x31;
    img[0x17] = 0x02;
    img[0x18] = 0x07;
    put16le(img + 0x19, test_crc16(img, 0x19));
    memcpy(g_mem, img, STAGE1_SECTOR);
    memcpy(g_mem + STAGE1_SECTOR, img, STAGE1_SECTOR);
}

static void setup(void) {
    struct stage1_ops ops = {fake_read, fake_program, fake_erase, NULL};
    int rc;
    if (g_mem == NULL) {
        g_mem = malloc(MEM_SIZE);
        if (g_mem == NULL) {
            exit(2);
        }
    }
    memset(g_mem, 0xFF, MEM_SIZE);
    g_fail_program = -1;
    g_fail_erase = -1;
    g_blob_saved = 0;
    rc = stage1_init_ex(&g_s, &ops, STAGE1_STOCK_BASE, STAGE1_CUSTOM_BASE,
                        STAGE1_SLOT_SIZE, blob_cb, &g_blob_saved);
    check("init", rc == STAGE1_OK);
    seed_pp(STAGE1_STOCK_BASE, STAGE1_STOCK_BASE);
}

static uint32_t counter_sector(int index) {
    uint32_t tail = STAGE1_CUSTOM_BASE + STAGE1_SLOT_SIZE;
    return index == 0 ? tail - STAGE1_SECTOR : tail - 2u * STAGE1_SECTOR;
}

static void test_healthy(void) {
    uint32_t active, update, seq, count;
    enum stage1_action action;
    printf("\n1. healthy custom image\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    check("pp read", stage1_pp_read(&g_s, &active, &update) == STAGE1_OK);
    check("active is stock", active == STAGE1_STOCK_BASE);
    check("update is custom", update == STAGE1_CUSTOM_BASE);
    check("decide jumps", stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
                          action == STAGE1_BOOT_CUSTOM);
    stage1_counter_load(&g_s, &seq, &count);
    check("attempt counted", count == 1);
    check("mark healthy", stage1_mark_healthy(&g_s) == STAGE1_OK);
    stage1_counter_load(&g_s, &seq, &count);
    check("counter cleared", count == 0);
    check("active is still stock", stage1_pp_read(&g_s, &active, &update) ==
                                   STAGE1_OK && active == STAGE1_STOCK_BASE);
}

static void test_crash(void) {
    uint32_t active, update;
    enum stage1_action action;
    unsigned i;
    printf("\n2. custom image always crashes\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    for (i = 0; i < STAGE1_MAX_ATTEMPTS; i++) {
        check("attempt boots custom",
              stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
              action == STAGE1_BOOT_CUSTOM);
    }
    check("then rolls back", stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
                             action == STAGE1_ROLLBACK);
    check("pp now points stock at stock",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_STOCK_BASE && update == STAGE1_STOCK_BASE);
    check("next boot is stock",
          stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
          action == STAGE1_BOOT_STOCK);
}

static void test_torn_counter(void) {
    uint32_t seq, count, before, active, update;
    enum stage1_action action;
    printf("\n3. power loss during a counter write (must not jump)\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    check("first boot", stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
                        action == STAGE1_BOOT_CUSTOM);
    stage1_counter_load(&g_s, &seq, &count);
    before = count;
    /* install wrote sector 0, the first boot wrote sector 1; the next bump
     * targets sector 0 (the older record). */
    g_fail_program = (int32_t)counter_sector(0);
    check("torn write rolls back instead of jumping",
          stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
          action == STAGE1_ROLLBACK);
    stage1_counter_load(&g_s, &seq, &count);
    check("torn write keeps the old count", count == before);
    check("rollback points stock at stock",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_STOCK_BASE && update == STAGE1_STOCK_BASE);
    check("next boot is stock", stage1_boot_decide(&g_s, &action) ==
                                STAGE1_OK &&
                                action == STAGE1_BOOT_STOCK);
}

static void test_counter_write_fault(void) {
    uint32_t active, update;
    enum stage1_action action;
    printf("\n3b. counter and rollback writes both fail\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    check("first boot", stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
                        action == STAGE1_BOOT_CUSTOM);
    /* The next bump targets counter sector 0; fail it and the backup Pp
     * erase, so the rollback cannot be persisted either. */
    g_fail_program = (int32_t)counter_sector(0);
    g_fail_erase = (int32_t)STAGE1_PP_BACKUP;
    check("no jump and rollback retry",
          stage1_boot_decide(&g_s, &action) == STAGE1_ERR_IO &&
          action == STAGE1_ROLLBACK_RETRY);
    check("primary Pp still names custom",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_STOCK_BASE && update == STAGE1_CUSTOM_BASE);
    g_fail_program = -1;
    g_fail_erase = -1;
    check("recovers after the transient fault",
          stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
          action == STAGE1_BOOT_CUSTOM);
}

static void test_rollback_fault(void) {
    uint32_t active, update;
    enum stage1_action action;
    unsigned i;
    printf("\n4. power loss during the rollback Pp write\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    for (i = 0; i < STAGE1_MAX_ATTEMPTS; i++) {
        (void)stage1_boot_decide(&g_s, &action);
    }
    g_fail_program = (int32_t)STAGE1_PP_PRIMARY;
    check("rollback survives a failed primary write",
          stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
          action == STAGE1_ROLLBACK);
    check("backup says stock",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_STOCK_BASE && update == STAGE1_STOCK_BASE);
    check("next boot is stock",
          stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
          action == STAGE1_BOOT_STOCK);
}

static void test_retry(void) {
    enum stage1_action action;
    unsigned i;
    printf("\n5. retry after rollback\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    for (i = 0; i < STAGE1_MAX_ATTEMPTS; i++) {
        (void)stage1_boot_decide(&g_s, &action);
    }
    (void)stage1_boot_decide(&g_s, &action); /* rollback */
    (void)stage1_boot_decide(&g_s, &action); /* stock */
    check("reinstall", stage1_install(&g_s) == STAGE1_OK);
    check("retry jumps", stage1_boot_decide(&g_s, &action) == STAGE1_OK &&
                          action == STAGE1_BOOT_CUSTOM);
}

static void test_commit_guards(void) {
    enum stage1_action action;
    uint32_t active, update;
    printf("\n6. commit guards\n");
    setup();
    check("install", stage1_install(&g_s) == STAGE1_OK);
    check("commit without CMAC backup is refused",
          stage1_commit_custom(&g_s) == STAGE1_ERR_NO_BACKUP);
    g_blob_saved = 1;
    (void)stage1_boot_decide(&g_s, &action); /* consumes an attempt */
    check("commit with a pending attempt is refused",
          stage1_commit_custom(&g_s) == STAGE1_ERR_UNHEALTHY);
    check("mark healthy", stage1_mark_healthy(&g_s) == STAGE1_OK);
    check("commit after a healthy boot", stage1_commit_custom(&g_s) ==
                                         STAGE1_OK);
    check("pp active is custom",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_CUSTOM_BASE && update == STAGE1_CUSTOM_BASE);
    check("reinstall over a committed image is refused",
          stage1_install(&g_s) == STAGE1_ERR_NOT_STOCK);
}

static void test_pp_guards(void) {
    uint32_t active, update;
    printf("\n7. Pp validation and CRC fallback\n");
    setup();
    check("bad active slot refused",
          stage1_pp_write(&g_s, 0x1234000u, STAGE1_CUSTOM_BASE) ==
          STAGE1_ERR_ARG);
    check("bad update slot refused",
          stage1_pp_write(&g_s, STAGE1_STOCK_BASE, 0x1234000u) ==
          STAGE1_ERR_ARG);
    check("install", stage1_install(&g_s) == STAGE1_OK);
    check("burst A preserved", g_mem[0x0A] == 0xEB && g_mem[0x0D] == 0xA8);
    check("flash config preserved",
          g_mem[0x12] == 0xAA && g_mem[0x13] == 0x11 &&
          g_mem[0x14] == 3 && g_mem[0x16] == 0x31 &&
          g_mem[0x17] == 0x02 && g_mem[0x18] == 0x07);
    /* Corrupt the primary copy: read must fall back to the backup. */
    g_mem[STAGE1_PP_PRIMARY + 2] ^= 0xFF;
    check("CRC corruption falls back to backup",
          stage1_pp_read(&g_s, &active, &update) == STAGE1_OK &&
          active == STAGE1_STOCK_BASE && update == STAGE1_CUSTOM_BASE);
}

static void test_stock_guard(void) {
    struct stage1_ops ops = {fake_read, fake_program, fake_erase, NULL};
    stage1 s;
    uint32_t seq, count;
    printf("\n8. stock-slot write guard\n");
    setup();
    /* Put the custom slot inside the stock slot: every counter write now
     * intersects the protected region. */
    check("init overlapping slots",
          stage1_init_ex(&s, &ops, STAGE1_STOCK_BASE, STAGE1_STOCK_BASE,
                         STAGE1_SLOT_SIZE, blob_cb, &g_blob_saved) ==
          STAGE1_ERR_ARG);
    check("init custom inside stock",
          stage1_init_ex(&s, &ops, STAGE1_STOCK_BASE,
                         STAGE1_STOCK_BASE - STAGE1_SECTOR,
                         STAGE1_SLOT_SIZE, blob_cb, &g_blob_saved) ==
          STAGE1_OK);
    check("counter write is refused",
          stage1_counter_reset(&s) == STAGE1_ERR_STOCK_PROTECTED);
    check("guard counted the refusal", s.rejected_stock_writes > 0);
    stage1_counter_load(&s, &seq, &count);
    check("counter is unchanged", seq == 0 && count == 0);
}

static void test_bad_pp(void) {
    enum stage1_action action;
    printf("\n9. missing product header\n");
    setup();
    memset(g_mem, 0xFF, 2u * STAGE1_SECTOR);
    check("decide reports invalid Pp",
          stage1_boot_decide(&g_s, &action) == STAGE1_ERR_INVALID_PP);
    check("invalid Pp boots stock", action == STAGE1_BOOT_STOCK);
}

static void test_resolve_slots(void) {
    struct stage1_ops ops = {fake_read, fake_program, fake_erase, NULL};
    stage1 s;
    printf("\n10. active slot resolution\n");
    setup();
    seed_pp(STAGE1_SLOT_B, STAGE1_SLOT_B);
    check("init", stage1_init_ex(&s, &ops, STAGE1_SLOT_A, STAGE1_SLOT_B,
                                  STAGE1_SLOT_SIZE, blob_cb,
                                  &g_blob_saved) == STAGE1_OK);
    check("resolve", stage1_resolve_slots(&s) == STAGE1_OK);
    check("stock is active B", s.stock_base == STAGE1_SLOT_B);
    check("custom is A", s.custom_base == STAGE1_SLOT_A);
}

static void test_cmac_source(void) {
    uint32_t base = STAGE1_STOCK_BASE + 0x400u + 0x15260Cu;
    printf("\n11. factory CMAC source in the stock slot\n");
    setup();
    memset(g_mem + base, 0xFF, 64);
    check("missing blob rejected",
          stage1_cmac_source_check(&g_s) == STAGE1_ERR_UNHEALTHY);
    put32le(g_mem + base, 0x200046E0u);
    put32le(g_mem + base + 4, 0x00012639u);
    check("plausible vector table accepted",
          stage1_cmac_source_check(&g_s) == STAGE1_OK);
    put32le(g_mem + base, 0x10000000u);
    check("SP outside SRAM rejected",
          stage1_cmac_source_check(&g_s) == STAGE1_ERR_UNHEALTHY);
    put32le(g_mem + base, 0x200046E0u);
    put32le(g_mem + base + 4, 0x00012638u);
    check("even reset rejected",
          stage1_cmac_source_check(&g_s) == STAGE1_ERR_UNHEALTHY);
    put32le(g_mem + base + 4, 0xFFFFFFFFu);
    check("erased reset rejected",
          stage1_cmac_source_check(&g_s) == STAGE1_ERR_UNHEALTHY);
}

static void test_cmac_source_live_layout(void) {
    struct stage1_ops ops = {fake_read, fake_program, fake_erase, NULL};
    stage1 s;
    uint32_t base = STAGE1_SLOT_B + 0x400u + 0x15260Cu;
    printf("\n12. CMAC source at the live stock-B offset\n");
    setup();
    check("init live layout",
          stage1_init_ex(&s, &ops, STAGE1_SLOT_B, STAGE1_SLOT_A,
                         STAGE1_SLOT_SIZE, blob_cb, &g_blob_saved) ==
          STAGE1_OK);
    put32le(g_mem + base, 0x200046E0u);
    put32le(g_mem + base + 4, 0x00012639u);
    check("live stock B blob accepted",
          stage1_cmac_source_check(&s) == STAGE1_OK);
}

int main(void) {
    printf("stage-1 QSPI boot manager tests\n");
    test_healthy();
    test_crash();
    test_torn_counter();
    test_counter_write_fault();
    test_rollback_fault();
    test_retry();
    test_commit_guards();
    test_pp_guards();
    test_stock_guard();
    test_bad_pp();
    test_resolve_slots();
    test_cmac_source();
    test_cmac_source_live_layout();
    printf("\nall %d stage-1 checks passed\n", g_checks);
    free(g_mem);
    return 0;
}
