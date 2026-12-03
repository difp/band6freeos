/*
 * Host tests for the stage-1 chainloader contract (qspi_stage1_boot.c).
 *
 * This is logic, not hardware: a 32 MiB array models the QSPI part and the
 * same stage1_ops hooks the boot image uses.  It proves the container and
 * vector validation, the CMAC source/copy, the counter/rollback policy and
 * the handoff contents.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_stage1_boot.h"

#include <stdio.h>
#include <string.h>

#define FLASH_SIZE 0x2000000u
#define SLOT_A STAGE1_SLOT_A
#define SLOT_B STAGE1_SLOT_B
#define SLOT_SIZE STAGE1_SLOT_SIZE
#define OS_BASE (SLOT_A + STAGE1_OS_OFFSET)
#define CMAC_BASE (SLOT_B + 0x400u + STAGE1_CMAC_OFF)
#define ALIAS_OFF 0x16000000u

static uint8_t g_flash[FLASH_SIZE];
static int g_fail_erase = -1;
static int g_fail_read;
static int g_fail_program;
static int g_failures;
static int g_erase_calls;
static int g_program_calls;

static void check(const char *what, int ok)
{
    printf("  %s: %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) {
        g_failures++;
    }
}

static uint16_t crc16(const uint8_t *data, size_t len)
{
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

static void put16(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint32_t crc32(const uint8_t *data, size_t len)
{
    uint32_t crc = 0xFFFFFFFFu;
    size_t i;
    int bit;
    for (i = 0; i < len; i++) {
        crc ^= data[i];
        for (bit = 0; bit < 8; bit++) {
            crc = (crc & 1u) ? ((crc >> 1) ^ 0xEDB88320u) : (crc >> 1);
        }
    }
    return crc ^ 0xFFFFFFFFu;
}

static int fake_read(void *ctx, uint32_t address, void *buf, size_t len)
{
    (void)ctx;
    if (g_fail_read || address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy(buf, g_flash + address, len);
    return 0;
}

static int fake_program(void *ctx, uint32_t address, const void *buf, size_t len)
{
    (void)ctx;
    if (g_fail_program || address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy(g_flash + address, buf, len);
    g_program_calls++;
    return 0;
}

static int fake_erase(void *ctx, uint32_t address)
{
    (void)ctx;
    if (address >= FLASH_SIZE) {
        return -1;
    }
    if (g_fail_erase == (int)address) {
        return -1;
    }
    memset(g_flash + address, 0xFF, STAGE1_SECTOR);
    g_erase_calls++;
    return 0;
}

static const struct stage1_ops g_ops = {
    fake_read, fake_program, fake_erase, NULL
};

static void seed_pp(void)
{
    uint8_t rec[0x1B];
    memset(rec, 0, sizeof(rec));
    memcpy(rec, "Pp", 2);
    put32(rec + 2, SLOT_B);       /* active: stock */
    put32(rec + 6, SLOT_B);       /* update: same until install */
    put32(rec + 0x0A, 0xA82000EBu);
    put32(rec + 0x0E, 0x66u);
    rec[0x12] = 0x12;
    put16(rec + 0x14, 3);
    rec[0x16] = 0x31;
    rec[0x17] = 0x02;
    rec[0x18] = 0x07;
    put16(rec + 0x19, crc16(rec, 0x19));
    memcpy(g_flash + 0, rec, sizeof(rec));
    memcpy(g_flash + STAGE1_SECTOR, rec, sizeof(rec));
}

static void seed_cmac(void)
{
    put32(g_flash + CMAC_BASE, 0x200046E0u);
    put32(g_flash + CMAC_BASE + 4, 0x00012639u);
    for (uint32_t i = 8; i < STAGE1_CMAC_SIZE; i++) {
        g_flash[CMAC_BASE + i] = (uint8_t)(i * 7u + 3u);
    }
}

static void build_os(uint32_t payload, int bad_crc, int bad_reset)
{
    uint8_t *img = g_flash + OS_BASE;
    uint8_t *body = img + 0x400;
    uint32_t crc;

    memset(img, 0, 0x400 + payload);
    img[0] = 'Q';
    img[1] = 'q';
    put32(img + 2, payload);
    for (uint32_t i = 0; i < payload; i++) {
        body[i] = (uint8_t)(i ^ 0x5Au);
    }
    put32(body, 0x2007E000u);
    put32(body + 4, ALIAS_OFF + OS_BASE + 0x400u + 0x101u);
    if (bad_reset) {
        put32(body + 4, ALIAS_OFF + OS_BASE + 0x400u + 0x100u);
    }
    crc = crc32(body, payload);
    put32(img + 6, bad_crc ? crc ^ 1u : crc);
}

static int install_update(stage1 *s)
{
    return stage1_pp_write(s, SLOT_B, SLOT_A);
}

static void reset_flash(void)
{
    memset(g_flash, 0xFF, sizeof(g_flash));
    g_fail_erase = -1;
    g_fail_read = 0;
    g_fail_program = 0;
    seed_pp();
    seed_cmac();
    build_os(4096, 0, 0);
}

static stage1 make_stage1(void)
{
    stage1 s;
    stage1_init_ex(&s, &g_ops, SLOT_B, SLOT_A, SLOT_SIZE, NULL, NULL);
    return s;
}

static void test_valid_plan(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;
    uint32_t sequence, count;

    printf("\n1. valid OS and CMAC: boot plan\n");
    reset_flash();
    check("install points update at A", install_update(&s) == STAGE1_OK);
    check("prepare", stage1_boot_prepare(&s, &plan) == STAGE1_OK);
    check("action is custom", plan.action == STAGE1_BOOT_CUSTOM);
    check("stock is B", s.stock_base == SLOT_B);
    check("custom is A", s.custom_base == SLOT_A);
    check("os base", plan.os.image_base == OS_BASE);
    check("os payload", plan.os.payload_base == OS_BASE + 0x400u);
    check("os size", plan.os.payload_size == 4096u);
    check("os sp", plan.os.sp == 0x2007E000u);
    check("cmac source", plan.cmac.source == CMAC_BASE);
    check("cmac size", plan.cmac.size == STAGE1_CMAC_SIZE);
    check("cmac load", plan.cmac.load == STAGE1_CMAC_LOAD);
    check("handoff magic", plan.handoff.magic == STAGE1_HANDOFF_MAGIC);
    check("handoff vtor", plan.handoff.os_vtor ==
                          ALIAS_OFF + OS_BASE + 0x400u);
    check("handoff attempts", plan.handoff.attempts == 1u);
    check("handoff counter a", plan.handoff.counter_a ==
                               SLOT_A + SLOT_SIZE - STAGE1_SECTOR);
    stage1_counter_load(&s, &sequence, &count);
    check("counter persisted", count == 1u);
}

static void test_bad_os(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;
    uint32_t sequence, count;

    printf("\n2. invalid OS is rejected before the counter moves\n");
    reset_flash();
    g_flash[OS_BASE] = 'X';
    check("bad magic", stage1_boot_prepare(&s, &plan) == STAGE1_ERR_UNHEALTHY);
    stage1_counter_load(&s, &sequence, &count);
    check("counter untouched", count == 0u);

    reset_flash();
    build_os(4096, 1, 0);
    check("bad crc", stage1_boot_prepare(&s, &plan) == STAGE1_ERR_UNHEALTHY);
    stage1_counter_load(&s, &sequence, &count);
    check("counter still untouched", count == 0u);

    reset_flash();
    build_os(4096, 0, 1);
    check("even reset", stage1_boot_prepare(&s, &plan) == STAGE1_ERR_UNHEALTHY);

    reset_flash();
    put32(g_flash + OS_BASE + 0x400u, 0x10000000u);
    check("sp outside SRAM", stage1_boot_prepare(&s, &plan) ==
                             STAGE1_ERR_UNHEALTHY);

    reset_flash();
    put32(g_flash + OS_BASE + 2, STAGE1_OS_MAX_SIZE);
    check("oversized payload", stage1_boot_prepare(&s, &plan) ==
                               STAGE1_ERR_UNHEALTHY);

    reset_flash();
    put32(g_flash + OS_BASE + 0x400u, STAGE1_CMAC_LOAD + 0x1000u);
    check("sp overlapping CMAC RAM rejected",
          stage1_boot_prepare(&s, &plan) == STAGE1_ERR_UNHEALTHY);
}

static void test_bad_cmac(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;

    printf("\n3. missing CMAC source blocks the plan\n");
    reset_flash();
    memset(g_flash + CMAC_BASE, 0xFF, STAGE1_CMAC_SIZE);
    check("erased cmac", stage1_boot_prepare(&s, &plan) ==
                         STAGE1_ERR_UNHEALTHY);
    reset_flash();
    put32(g_flash + CMAC_BASE, 0x10000000u);
    check("sp outside SRAM", stage1_boot_prepare(&s, &plan) ==
                             STAGE1_ERR_UNHEALTHY);
}

static void test_rollback(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;
    uint32_t active, update;

    printf("\n4. three attempts, then rollback to stock\n");
    reset_flash();
    check("install", install_update(&s) == STAGE1_OK);
    check("boot 1", stage1_boot_prepare(&s, &plan) == STAGE1_OK &&
                     plan.action == STAGE1_BOOT_CUSTOM);
    check("boot 2", stage1_boot_prepare(&s, &plan) == STAGE1_OK &&
                     plan.action == STAGE1_BOOT_CUSTOM);
    check("boot 3", stage1_boot_prepare(&s, &plan) == STAGE1_OK &&
                     plan.action == STAGE1_BOOT_CUSTOM);
    check("attempts 3", plan.handoff.attempts == 3u);
    check("boot 4", stage1_boot_prepare(&s, &plan) == STAGE1_OK &&
                     plan.action == STAGE1_ROLLBACK);
    stage1_pp_read(&s, &active, &update);
    check("active still B", active == SLOT_B);
    check("update clamped to B", update == SLOT_B);
    check("boot 5 sees stock", stage1_boot_prepare(&s, &plan) == STAGE1_OK &&
                               plan.action == STAGE1_BOOT_STOCK);
}

static void test_counter_failure(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;
    uint32_t active, update;

    printf("\n5. counter write failure rolls back instead of jumping\n");
    reset_flash();
    check("install", install_update(&s) == STAGE1_OK);
    g_fail_erase = (int)(SLOT_A + SLOT_SIZE - STAGE1_SECTOR);
    check("prepare reports rollback", stage1_boot_prepare(&s, &plan) ==
                                     STAGE1_OK &&
                                     plan.action == STAGE1_ROLLBACK);
    stage1_pp_read(&s, &active, &update);
    check("update clamped to B", update == SLOT_B);
}

static void test_mark_healthy(void)
{
    stage1 s = make_stage1();
    struct stage1_boot_plan plan;
    uint32_t sequence, count;

    printf("\n6. OS mark_healthy resets the counter\n");
    reset_flash();
    check("install", install_update(&s) == STAGE1_OK);
    check("boot 1", stage1_boot_prepare(&s, &plan) == STAGE1_OK);
    check("boot 2", stage1_boot_prepare(&s, &plan) == STAGE1_OK);
    check("attempts 2", plan.handoff.attempts == 2u);
    check("mark healthy", stage1_os_mark_healthy(&plan.handoff, &g_ops) ==
                          STAGE1_OK);
    stage1_counter_load(&s, &sequence, &count);
    check("counter cleared", count == 0u);

    plan.handoff.magic ^= 1u;
    check("bad magic refused",
          stage1_os_mark_healthy(&plan.handoff, &g_ops) == STAGE1_ERR_ARG);
    plan.handoff.magic ^= 1u;
    plan.handoff.counter_b -= STAGE1_SECTOR;
    check("bad counter pair refused",
          stage1_os_mark_healthy(&plan.handoff, &g_ops) == STAGE1_ERR_ARG);
    plan.handoff.counter_b += STAGE1_SECTOR;

    reset_flash();
    check("install again", install_update(&s) == STAGE1_OK);
    check("boot 1", stage1_boot_prepare(&s, &plan) == STAGE1_OK);
    check("boot 2", stage1_boot_prepare(&s, &plan) == STAGE1_OK);
    g_fail_erase = (int)plan.handoff.counter_a;
    check("write failure reported",
          stage1_os_mark_healthy(&plan.handoff, &g_ops) == STAGE1_ERR_IO);
    stage1_counter_load(&s, &sequence, &count);
    check("counter survives the failure", count == 2u);
}

static void test_cmac_copy(void)
{
    stage1 s = make_stage1();
    struct stage1_cmac_info info;
    static uint8_t out[STAGE1_CMAC_SIZE];

    printf("\n7. factory CMAC copy\n");
    reset_flash();
    check("source info", stage1_cmac_source_info(&s, &info) == STAGE1_OK);
    memset(out, 0, sizeof(out));
    check("copy", stage1_cmac_copy(&s, &info, out, sizeof(out)) == STAGE1_OK);
    check("bytes match", memcmp(out, g_flash + CMAC_BASE, sizeof(out)) == 0);
    check("small destination refused",
          stage1_cmac_copy(&s, &info, out, sizeof(out) - 1) ==
          STAGE1_ERR_ARG);
    g_fail_read = 1;
    check("read failure propagates",
          stage1_cmac_copy(&s, &info, out, sizeof(out)) == STAGE1_ERR_IO);
}

static void test_direct_rollback(void)
{
    stage1 s = make_stage1();
    uint32_t active, update;

    printf("\n8. immediate rollback helper\n");
    reset_flash();
    check("put update at custom",
          stage1_pp_write(&s, SLOT_B, SLOT_A) == STAGE1_OK);
    check("rollback", stage1_rollback_to_stock(&s) == STAGE1_OK);
    stage1_pp_read(&s, &active, &update);
    check("active B", active == SLOT_B);
    check("update B", update == SLOT_B);

    g_erase_calls = 0;
    g_program_calls = 0;
    check("second rollback is a no-op",
          stage1_rollback_to_stock(&s) == STAGE1_OK);
    check("no erase when already stock", g_erase_calls == 0);
    check("no program when already stock", g_program_calls == 0);
}

int main(void)
{
    printf("stage-1 chainloader contract tests (host, 32 MiB model)\n");
    test_valid_plan();
    test_bad_os();
    test_bad_cmac();
    test_rollback();
    test_counter_failure();
    test_mark_healthy();
    test_cmac_copy();
    test_direct_rollback();
    printf("\n%s: %d failure(s)\n", g_failures ? "FAIL" : "PASS", g_failures);
    return g_failures ? 1 : 0;
}
