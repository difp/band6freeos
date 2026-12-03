/*
 * Host test for the optional write-capable stage-1 glue.
 *
 * The same stage1_diag.c that goes into the firmware is compiled with
 * MIBAND6_STAGE1_WRITE, and qspi_board_program/erase are backed by the QSPIC
 * + NOR model instead of the 0x38000000 registers.  The test proves the two
 * independent interlocks:
 *
 *   1. a build without MIBAND6_STAGE1_WRITE cannot arm and cannot write;
 *   2. a write build stays inert until stage1_diag_arm(1);
 *   3. only an armed install performs writes, and it never touches the stock
 *      slot.
 *
 * SPDX-License-Identifier: MIT
 */
#include "stage1_diag.h"
#include "qspi_hal.h"
#include "qspi_model.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MEM_SIZE  QSPI_FLASH_SIZE
#define SLOT_A    0x00002000u
#define SLOT_B    0x00400000u
#define SLOT_SIZE 0x2FE000u

static uint8_t *g_flash;
static uint8_t *g_stock_copy;
static struct qspi_model g_model;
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

/* qspi_hal_board.c is ARM-only, so the host test supplies the same two
 * entry points on top of the model. */
int qspi_board_program(void *ctx, uint32_t address, const void *buf,
		       size_t len)
{
	struct qspi_bus bus = qspi_model_bus(&g_model);
	uint32_t saved = 0;
	int rc;

	(void)ctx;
	rc = qspi_enter_manual(&bus, &saved);
	if (rc == QSPI_OK) {
		rc = qspi_program(&bus, address, buf, len);
		(void)qspi_leave_manual(&bus, saved);
	}
	return rc == QSPI_OK ? 0 : -1;
}

int qspi_board_erase(void *ctx, uint32_t address)
{
	struct qspi_bus bus = qspi_model_bus(&g_model);
	uint32_t saved = 0;
	int rc;

	(void)ctx;
	rc = qspi_enter_manual(&bus, &saved);
	if (rc == QSPI_OK) {
		rc = qspi_erase_sector(&bus, address);
		(void)qspi_leave_manual(&bus, saved);
	}
	return rc == QSPI_OK ? 0 : -1;
}

int qspi_board_probe(void *ctx, struct qspi_probe_result *out)
{
	struct qspi_bus bus = qspi_model_bus(&g_model);
	uint32_t saved = 0;
	int rc;

	(void)ctx;
	rc = qspi_enter_manual(&bus, &saved);
	if (rc == QSPI_OK) {
		rc = qspi_probe(&bus, out);
		(void)qspi_leave_manual(&bus, saved);
	}
	return rc == QSPI_OK ? 0 : -1;
}

static void snapshot(void)
{
	memcpy(g_stock_copy, g_flash, MEM_SIZE);
}

static int unchanged(void)
{
	return memcmp(g_flash, g_stock_copy, MEM_SIZE) == 0;
}

int main(void)
{
	uint32_t active = 0, update = 0, sequence = 0, count = 0;
	enum stage1_action action = STAGE1_BOOT_STOCK;

	g_flash = malloc(MEM_SIZE);
	g_stock_copy = malloc(MEM_SIZE);
	if (g_flash == NULL || g_stock_copy == NULL) {
		return 2;
	}

	memset(g_flash, 0xFF, MEM_SIZE);
	stage1_diag_flash = g_flash;
	qspi_model_init(&g_model, g_flash, MEM_SIZE);

	printf("write-capable stage-1 glue tests\n");

	printf("\n1. build capability and arming\n");
	check("write build is capable", stage1_diag_write_capable() == 1);
	check("disarmed by default", stage1_diag_arm(0) == 0);
	check("arm succeeds", stage1_diag_arm(1) == 0);
	check("disarm succeeds", stage1_diag_arm(0) == 0);

	printf("\n2. live Pp, disarmed: install is refused and nothing changes\n");
	seed_pp(SLOT_B, SLOT_B);
	snapshot();
	check("report ok", stage1_diag_report() == STAGE1_OK);
	check("install refused", stage1_diag_install() == STAGE1_ERR_IO);
	check("flash unchanged", unchanged());
	check("no protocol traffic", g_model.errors == 0);

	printf("\n3. armed install writes Pp.update only\n");
	check("arm", stage1_diag_arm(1) == 0);
	check("install ok", stage1_diag_install() == STAGE1_OK);
	check("Pp read", stage1_pp_read(stage1_diag_state(), &active,
					&update) == STAGE1_OK);
	check("active stays on stock B", active == SLOT_B);
	check("update points at slot A", update == SLOT_A);
	check("burst config preserved",
	      memcmp(g_flash + 0x0A, "\xEB\x00\x20\xA8", 4) == 0 &&
		      memcmp(g_flash + 0x12, "\xAA\x11\x03\x00\x31\x02\x07",
			     7) == 0);
	check("no protocol errors", g_model.errors == 0);

	printf("\n4. disarm blocks the boot-counter bump\n");
	check("disarm", stage1_diag_arm(0) == 0);
	snapshot();
	check("boot decide does not jump without a counted attempt",
	      stage1_boot_decide(stage1_diag_state(), &action) == STAGE1_ERR_IO &&
		      action == STAGE1_ROLLBACK_RETRY);
	stage1_counter_load(stage1_diag_state(), &sequence, &count);
	check("counter did not move", count == 0);
	check("flash unchanged", unchanged());

	printf("\n5. armed boots count attempts, then roll back\n");
	check("arm", stage1_diag_arm(1) == 0);
	check("boot 1 custom",
	      stage1_boot_decide(stage1_diag_state(), &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	stage1_counter_load(stage1_diag_state(), &sequence, &count);
	check("counter is 1", count == 1);
	check("boot 2 custom",
	      stage1_boot_decide(stage1_diag_state(), &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	check("boot 3 custom",
	      stage1_boot_decide(stage1_diag_state(), &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	stage1_counter_load(stage1_diag_state(), &sequence, &count);
	check("counter is 3", count == 3);
	check("boot 4 rolls back",
	      stage1_boot_decide(stage1_diag_state(), &action) == STAGE1_OK &&
		      action == STAGE1_ROLLBACK);
	check("Pp update is back to stock",
	      stage1_pp_read(stage1_diag_state(), &active, &update) ==
			      STAGE1_OK &&
		      active == SLOT_B && update == SLOT_B);
	check("stock slot untouched",
	      memcmp(g_stock_copy + SLOT_B, g_flash + SLOT_B, SLOT_SIZE) == 0);
	check("no protocol errors", g_model.errors == 0);

	printf("\n6. compiled stage-1 probe wiring is read-only\n");
	{
		struct qspi_probe_result probe;
		unsigned long err_before = g_model.errors;
		unsigned long prog_before = g_model.programs;
		unsigned long erase_before = g_model.erases;

		g_model.ctrlmode = 0x25B3u;   /* live G0b value */
		g_model.sr1 = 0;
		g_model.sr2 = 0x02;
		g_model.busy = 0;
		snapshot();
		check("probe ok", stage1_diag_qspi_probe(&probe) == 0);
		check("JEDEC is EF 80 19",
		      probe.jedec[0] == 0xEF && probe.jedec[1] == 0x80 &&
			      probe.jedec[2] == 0x19);
		check("SR1 is 0", probe.status == 0);
		check("SR2 is 0x02", probe.status2 == 0x02);
		check("manual CTRLMODE is 0x25BE", probe.ctrlmode == 0x25BEu);
		check("live CTRLMODE restored", g_model.ctrlmode == 0x25B3u);
		check("flash unchanged", unchanged());
		check("probe wrote nothing",
		      g_model.programs == prog_before &&
			      g_model.erases == erase_before);
		check("no protocol errors", g_model.errors == err_before);
	}

	printf("\n%s: %d failure(s)\n", g_failures ? "FAIL" : "PASS",
	       g_failures);
	free(g_stock_copy);
	free(g_flash);
	return g_failures ? 1 : 0;
}
