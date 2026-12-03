/*
 * Host helper for the full stage-1 boot-path test.
 *
 * Builds a 32 MiB flash model with the live layout (Pp active=B, update=A,
 * factory CMAC in B), loads a Qq OS image into slot A + 0x20000, runs the
 * real stage-1 plan/counter logic and dumps the handoff plus the copied CMAC
 * blob.  It does not touch hardware.
 *
 * Usage: plan_tool <os.fw> <handoff.bin> <cmac.bin>
 * SPDX-License-Identifier: MIT
 */
#include "qspi_stage1_boot.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define FLASH_SIZE 0x2000000u
#define SLOT_A STAGE1_SLOT_A
#define SLOT_B STAGE1_SLOT_B
#define SLOT_SIZE STAGE1_SLOT_SIZE
#define OS_BASE (SLOT_A + STAGE1_OS_OFFSET)
#define CMAC_BASE (SLOT_B + 0x400u + STAGE1_CMAC_OFF)

static uint8_t g_flash[FLASH_SIZE];
static uint8_t g_cmac[STAGE1_CMAC_SIZE];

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

static int fake_read(void *ctx, uint32_t address, void *buf, size_t len)
{
    (void)ctx;
    if (address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy(buf, g_flash + address, len);
    return 0;
}

static int fake_program(void *ctx, uint32_t address, const void *buf, size_t len)
{
    (void)ctx;
    if (address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy(g_flash + address, buf, len);
    return 0;
}

static int fake_erase(void *ctx, uint32_t address)
{
    (void)ctx;
    if (address >= FLASH_SIZE) {
        return -1;
    }
    memset(g_flash + address, 0xFF, STAGE1_SECTOR);
    return 0;
}

static void seed_pp(void)
{
    uint8_t rec[0x1B];
    memset(rec, 0, sizeof(rec));
    memcpy(rec, "Pp", 2);
    put32(rec + 2, SLOT_B);       /* active: stock */
    put32(rec + 6, SLOT_A);       /* update: stage-1 / OS slot */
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
        g_flash[CMAC_BASE + i] = (uint8_t)(i * 13u + 5u);
    }
}

static uint8_t *read_file(const char *path, size_t *size)
{
    FILE *f = fopen(path, "rb");
    uint8_t *data;
    long len;
    if (f == NULL) {
        return NULL;
    }
    if (fseek(f, 0, SEEK_END) != 0 || (len = ftell(f)) < 0 ||
        fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        return NULL;
    }
    data = malloc((size_t)len);
    if (data == NULL || fread(data, 1, (size_t)len, f) != (size_t)len) {
        free(data);
        fclose(f);
        return NULL;
    }
    fclose(f);
    *size = (size_t)len;
    return data;
}

static int write_file(const char *path, const void *data, size_t len)
{
    FILE *f = fopen(path, "wb");
    if (f == NULL) {
        return -1;
    }
    if (fwrite(data, 1, len, f) != len) {
        fclose(f);
        return -1;
    }
    return fclose(f);
}

int main(int argc, char **argv)
{
    static const struct stage1_ops ops = {
        fake_read, fake_program, fake_erase, NULL
    };
    struct stage1_boot_plan plan;
    stage1 s;
    uint8_t *os;
    size_t os_size;
    int rc;

    if (argc != 4) {
        fprintf(stderr, "usage: %s <os.fw> <handoff.bin> <cmac.bin>\n",
                argv[0]);
        return 2;
    }
    os = read_file(argv[1], &os_size);
    if (os == NULL || os_size > STAGE1_OS_MAX_SIZE + 0x400u) {
        fprintf(stderr, "cannot read OS image or it is too large\n");
        return 2;
    }

    memset(g_flash, 0xFF, sizeof(g_flash));
    seed_pp();
    seed_cmac();
    memcpy(g_flash + OS_BASE, os, os_size);
    free(os);

    stage1_init_ex(&s, &ops, SLOT_B, SLOT_A, SLOT_SIZE, NULL, NULL);
    rc = stage1_boot_prepare(&s, &plan);
    if (rc != STAGE1_OK) {
        fprintf(stderr, "stage1_boot_prepare failed: %d\n", rc);
        return 1;
    }
    if (plan.action != STAGE1_BOOT_CUSTOM) {
        fprintf(stderr, "unexpected action %d\n", (int)plan.action);
        return 1;
    }
    if (stage1_cmac_copy(&s, &plan.cmac, g_cmac, sizeof(g_cmac)) !=
        STAGE1_OK) {
        fprintf(stderr, "CMAC copy failed\n");
        return 1;
    }
    if (write_file(argv[2], &plan.handoff, sizeof(plan.handoff)) != 0 ||
        write_file(argv[3], g_cmac, sizeof(g_cmac)) != 0) {
        fprintf(stderr, "cannot write output files\n");
        return 1;
    }

    printf("action=%d attempts=%u os=0x%08x reset=0x%08x vtor=0x%08x\n",
           (int)plan.action, plan.handoff.attempts, plan.handoff.os_base,
           plan.handoff.os_reset, plan.handoff.os_vtor);
    printf("cmac src=0x%08x size=0x%x load=0x%08x\n",
           plan.handoff.cmac_src, plan.handoff.cmac_size,
           plan.handoff.cmac_load);
    return 0;
}
