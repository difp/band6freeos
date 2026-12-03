/*
 * Host test for the read-only stage-1 diagnostic glue.
 *
 * The glue is the same file that goes into the firmware image.  Here its
 * "flash" is a RAM buffer, so the test can prove that even when the boot
 * manager wants to write (counter bump, install, rollback), the program and
 * erase callbacks refuse and not a byte changes.
 *
 * SPDX-License-Identifier: MIT
 */
#include "stage1_diag.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MEM_SIZE 0x700000u
#define SLOT_A   0x00002000u
#define SLOT_B   0x00400000u

static uint8_t g_flash[MEM_SIZE];
static uint8_t *g_copy;
static int g_failures;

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
			crc = (crc & 0x8000u)
				      ? (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u)
				      : (uint16_t)(crc << 1);
		}
	}
	return crc;
}

static void put16le(uint8_t *p, uint16_t v)
{
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
}

static void put32le(uint8_t *p, uint32_t v)
{
	p[0] = (uint8_t)v;
	p[1] = (uint8_t)(v >> 8);
	p[2] = (uint8_t)(v >> 16);
	p[3] = (uint8_t)(v >> 24);
}

/* The live Pp record read from the band on 2026-12-02. */
static void seed_pp(uint32_t active, uint32_t update)
{
	uint8_t rec[27];

	memset(rec, 0xFF, sizeof(rec));
	memcpy(rec, "Pp", 2);
	put32le(rec + 0x02, active);
	put32le(rec + 0x06, update);
	put32le(rec + 0x0A, 0xA82000EBu);
	put32le(rec + 0x0E, 0x00000066u);
	rec[0x12] = 0xAA;
	rec[0x13] = 0x11;
	put16le(rec + 0x14, 3);
	rec[0x16] = 0x31;
	rec[0x17] = 0x02;
	rec[0x18] = 0x07;
	put16le(rec + 0x19, crc16(rec, 0x19));

	memcpy(g_flash, rec, sizeof(rec));
	memcpy(g_flash + 0x1000, rec, sizeof(rec));
}

static void snapshot(void)
{
	memcpy(g_copy, g_flash, MEM_SIZE);
}

static int unchanged(void)
{
	return memcmp(g_flash, g_copy, MEM_SIZE) == 0;
}

int main(void)
{
	uint32_t erase_before, program_before;

	g_copy = malloc(MEM_SIZE);
	if (g_copy == NULL) {
		return 2;
	}

	memset(g_flash, 0xFF, sizeof(g_flash));
	stage1_diag_flash = g_flash;

	printf("read-only stage-1 glue tests\n");

	printf("\n1. live Pp: active = update = slot B\n");
	seed_pp(SLOT_B, SLOT_B);
	snapshot();
	erase_before = stage1_diag_erase_attempts;
	program_before = stage1_diag_program_attempts;
	check("report ok", stage1_diag_report() == STAGE1_OK);
	check("stock is B", stage1_diag_state()->stock_base == SLOT_B);
	check("custom is A", stage1_diag_state()->custom_base == SLOT_A);
	check("no write or erase attempt",
	      stage1_diag_erase_attempts == erase_before &&
		      stage1_diag_program_attempts == program_before);
	check("flash unchanged", unchanged());

	printf("\n2. pending update: the attempt cannot be counted -> rollback\n");
	seed_pp(SLOT_B, SLOT_A);
	snapshot();
	erase_before = stage1_diag_erase_attempts;
	program_before = stage1_diag_program_attempts;
	check("report reports the failed rollback",
	      stage1_diag_report() == STAGE1_ERR_IO);
	check("counter and Pp-backup erase attempted",
	      stage1_diag_erase_attempts == erase_before + 2);
	check("program not reached",
	      stage1_diag_program_attempts == program_before);
	check("flash unchanged", unchanged());

	printf("\n3. install is refused without a write path\n");
	erase_before = stage1_diag_erase_attempts;
	check("install returns IO",
	      stage1_install(stage1_diag_state()) == STAGE1_ERR_IO);
	check("counter sector erase attempted",
	      stage1_diag_erase_attempts == erase_before + 1);
	check("flash unchanged", unchanged());

	printf("\n4. commit is refused without the CMAC backup\n");
	check("commit returns NO_BACKUP",
	      stage1_commit_custom(stage1_diag_state()) ==
		      STAGE1_ERR_NO_BACKUP);
	check("flash unchanged", unchanged());

	printf("\n5. invalid Pp falls back to stock\n");
	memset(g_flash, 0xFF, 0x2000);
	snapshot();
	check("report reports invalid Pp",
	      stage1_diag_report() == STAGE1_ERR_INVALID_PP);
	check("flash unchanged", unchanged());

	printf("\n6. read-only build cannot be armed\n");
	check("write path not compiled", stage1_diag_write_capable() == 0);
	check("arming is refused", stage1_diag_arm(1) == -1);
	check("install still refused", stage1_diag_install() == STAGE1_ERR_IO);
	check("flash unchanged", unchanged());

	printf("\n%s: %d failure(s)\n", g_failures ? "FAIL" : "PASS",
	       g_failures);
	free(g_copy);
	return g_failures ? 1 : 0;
}
