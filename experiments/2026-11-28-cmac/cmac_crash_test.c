/*
 * cmac_crash_test.c - layout and presence tests for the CMAC crash record.
 *
 * The fake record is filled so that the word at offset k has the value
 * 0x1000 + k.  Every field must then come back at its documented offset;
 * this is what catches a wrong struct layout.  The address decoder rejects
 * anything outside the 0xa4-byte window at 0x0084f644.
 *
 * SPDX-License-Identifier: MIT
 */
#include "cmac_crash.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t g_rec[CMAC_CRASH_SIZE];
static int g_checks;
static int g_stray;

static uint32_t fake_read32(void *ctx, uint32_t addr) {
    uint32_t v;
    (void)ctx;
    if (addr < CMAC_CRASH_ADDR || addr + 4u > CMAC_CRASH_ADDR + CMAC_CRASH_SIZE ||
        (addr & 3u) != 0) {
        g_stray = 1;
        return 0;
    }
    memcpy(&v, g_rec + (addr - CMAC_CRASH_ADDR), 4);
    return v;
}

static void check(const char *name, int condition) {
    g_checks++;
    printf("  %s: %s\n", condition ? "PASS" : "FAIL", name);
    if (!condition) {
        exit(1);
    }
}

static void fill_record(uint32_t magic) {
    uint32_t k;
    memset(g_rec, 0, sizeof(g_rec));
    for (k = 0; k < CMAC_CRASH_SIZE / 4u; k++) {
        uint32_t v = 0x1000u + k;
        memcpy(g_rec + 4u * k, &v, 4);
    }
    memcpy(g_rec, &magic, 4);
}

int main(void) {
    cmac_hal_t hal;
    cmac_crash_t c;
    int rc;

    memset(&hal, 0, sizeof(hal));
    hal.read32 = fake_read32;

    printf("CMAC crash record tests\n\n1. struct size\n");
    check("record is 0xa4 bytes", CMAC_CRASH_SIZE == 0xA4u);
    check("struct matches the record",
          sizeof(cmac_crash_t) == CMAC_CRASH_SIZE);

    printf("\n2. presence\n");
    g_stray = 0;
    fill_record(0u);
    check("no record reports 0", cmac_crash_present(&hal) == 0);
    fill_record(CMAC_CRASH_MAGIC);
    check("record reports 1", cmac_crash_present(&hal) == 1);

    printf("\n3. field offsets\n");
    g_stray = 0;
    fill_record(CMAC_CRASH_MAGIC);
    rc = cmac_crash_read(&hal, &c);
    check("read returns 0", rc == 0);
    check("magic", c.magic == CMAC_CRASH_MAGIC);
    check("+0x04 status_a", c.status_a == 0x1001u);
    check("+0x08 status_b", c.status_b == 0x1002u);
    check("+0x0c frame_ptr", c.frame_ptr == 0x1003u);
    check("+0x10 frame[0]", c.frame[0] == 0x1004u);
    check("+0x4c frame[15]", c.frame[15] == 0x1013u);
    check("+0x50 ext[0]", c.ext[0] == 0x1014u);
    check("+0x6c ext[7]", c.ext[7] == 0x101Bu);
    check("+0x70 cfsr", c.cfsr == 0x101Cu);
    check("+0x74 mmfsr", c.mmfsr == 0x101Du);
    check("+0x78 bfsr", c.bfsr == 0x101Eu);
    check("+0x7c ufsr", c.ufsr == 0x101Fu);
    check("+0x80 hfsr", c.hfsr == 0x1020u);
    check("+0x84 dfsr", c.dfsr == 0x1021u);
    check("+0x88 afsr", c.afsr == 0x1022u);
    check("+0x8c bfar", c.bfar == 0x1023u);
    check("+0x90 mmfar", c.mmfar == 0x1024u);
    check("+0x94 reg_900", c.reg_900 == 0x1025u);
    check("+0x98 cmac2sys", c.cmac2sys == 0x1026u);
    check("+0x9c reg_120", c.reg_120 == 0x1027u);
    check("+0xa0 reg_128", c.reg_128 == 0x1028u);
    check("only the record window was read", g_stray == 0);

    printf("\n4. missing record\n");
    fill_record(0u);
    memset(&c, 0xAA, sizeof(c));
    rc = cmac_crash_read(&hal, &c);
    check("returns 1", rc == 1);
    check("output is zeroed", c.magic == 0 && c.cfsr == 0 && c.mmfar == 0);

    printf("\n5. argument guards\n");
    check("present(null)", cmac_crash_present(NULL) == -1);
    check("read(null hal)", cmac_crash_read(NULL, &c) == -1);
    check("read(null out)", cmac_crash_read(&hal, NULL) == -1);

    printf("\nall %d crash-record checks passed\n", g_checks);
    return 0;
}
