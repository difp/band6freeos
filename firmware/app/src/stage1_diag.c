/*
 * Stage-1 diagnostic glue.
 *
 * The boot manager (qspi_stage1.c) is hardware-free; this file supplies the
 * board glue for the diagnostic image.  The read callback uses the uncached
 * QSPI alias 0x36000000, the same window the stock firmware reads.
 *
 * By default the program and erase callbacks are refused by construction:
 * the image can read Pp and the slots, report what stage-1 would do, but
 * cannot modify flash, the product header or the boot counter.
 *
 * MIBAND6_STAGE1_WRITE links the QSPI HAL, but that alone does not enable
 * writes: stage1_diag_arm(1) must be called first, and main() never calls
 * it.  The armed path exists only for a separately approved live procedure.
 *
 * Build as part of the firmware with -DMIBAND6_STAGE1_DIAG=ON (MODE=stage1,
 * plus STAGE1_WRITE=1 for the write-capable variant), or on the host with
 * -DMIBAND6_STAGE1_DIAG_HOST for the safety tests.
 *
 * SPDX-License-Identifier: MIT
 */
#include "stage1_diag.h"

#include <string.h>

#ifdef MIBAND6_STAGE1_WRITE
#include "qspi_hal.h"
#endif

#ifdef MIBAND6_STAGE1_DIAG_HOST
#include <stdio.h>
#define DIAG_PRINT(...) printf(__VA_ARGS__)
/* The host test points this at a RAM image before calling report(). */
const uint8_t *stage1_diag_flash;
#else
#include <zephyr/sys/printk.h>
#define DIAG_PRINT(...) printk(__VA_ARGS__)
/* Uncached QSPI alias.  No register-level driver is involved. */
#define stage1_diag_flash ((const uint8_t *)(uintptr_t)0x36000000u)
#endif

#define DIAG_FLASH_SIZE 0x2000000u   /* 32 MiB part */

uint32_t stage1_diag_program_attempts;
uint32_t stage1_diag_erase_attempts;

static stage1 g_state;

/* Runtime interlock for the optional write image.  Even when the board HAL is
 * linked in, program/erase stay refused until stage1_diag_arm(1) is called.
 * The diagnostic main() never arms it, so a write-capable build still boots
 * inert.  A live install must arm it explicitly, after owner approval. */
static int g_write_armed;

int stage1_diag_write_capable(void)
{
#ifdef MIBAND6_STAGE1_WRITE
	return 1;
#else
	return 0;
#endif
}

int stage1_diag_arm(int enable)
{
	if (enable && !stage1_diag_write_capable()) {
		return -1;   /* read-only build: arming is impossible */
	}
	g_write_armed = enable ? 1 : 0;
	return 0;
}

static int write_allowed(void)
{
	return stage1_diag_write_capable() && g_write_armed;
}

static int diag_read(void *ctx, uint32_t address, void *buf, size_t len)
{
	(void)ctx;
	if (len > DIAG_FLASH_SIZE || address > DIAG_FLASH_SIZE - len) {
		return -1;
	}
	memcpy(buf, stage1_diag_flash + address, len);
	return 0;
}

static int diag_program(void *ctx, uint32_t address, const void *buf,
			size_t len)
{
	(void)ctx;
	if (write_allowed()) {
#ifdef MIBAND6_STAGE1_WRITE
		return qspi_board_program(NULL, address, buf, len);
#endif
	}
	(void)buf;
	(void)len;
	(void)address;
	stage1_diag_program_attempts++;
	return -1;   /* disarmed or read-only image: no flash write path */
}

static int diag_erase(void *ctx, uint32_t address)
{
	(void)ctx;
	if (write_allowed()) {
#ifdef MIBAND6_STAGE1_WRITE
		return qspi_board_erase(NULL, address);
#endif
	}
	(void)address;
	stage1_diag_erase_attempts++;
	return -1;
}

static int diag_no_cmac(void *ctx)
{
	(void)ctx;
	return 0;    /* the factory CMAC blob has not been duplicated */
}

static const char *action_name(enum stage1_action action)
{
	switch (action) {
	case STAGE1_BOOT_STOCK:
		return "stock";
	case STAGE1_BOOT_CUSTOM:
		return "custom";
	case STAGE1_ROLLBACK:
		return "rollback";
	case STAGE1_ROLLBACK_RETRY:
		return "rollback-retry";
	default:
		return "?";
	}
}

int stage1_diag_report(void)
{
	static const struct stage1_ops ops = {
		diag_read, diag_program, diag_erase, NULL
	};
	uint32_t active = 0, update = 0;
	enum stage1_action action = STAGE1_BOOT_STOCK;
	int rc;

	stage1_init(&g_state, &ops, diag_no_cmac, NULL);
	rc = stage1_resolve_slots(&g_state);
	if (rc != STAGE1_OK) {
		DIAG_PRINT("stage1: cannot read Pp (%d); staying on stock\n",
			   rc);
		return rc;
	}

	rc = stage1_pp_read(&g_state, &active, &update);
	if (rc != STAGE1_OK) {
		DIAG_PRINT("stage1: Pp read failed (%d)\n", rc);
		return rc;
	}

	rc = stage1_boot_decide(&g_state, &action);
	DIAG_PRINT("stage1: stock=0x%08x custom=0x%08x\n",
		   g_state.stock_base, g_state.custom_base);
	DIAG_PRINT("stage1: Pp active=0x%08x update=0x%08x -> %s (rc=%d)\n",
		   active, update, action_name(action), rc);
	DIAG_PRINT("stage1: writes %s, %u program / %u erase refused\n",
		   g_write_armed ? "ARMED" : "disarmed",
		   stage1_diag_program_attempts, stage1_diag_erase_attempts);
	return rc;
}

#ifdef MIBAND6_STAGE1_WRITE
/* Keep the entry point in the image even though main() does not call it:
 * the offline replay loads this symbol from the ELF, and a future approved
 * live procedure may call it through a diagnostic command. */
#if defined(__GNUC__) && !defined(__clang__) && __GNUC__ >= 11
#define DIAG_KEEP __attribute__((used, retain))
#else
#define DIAG_KEEP __attribute__((used))
#endif

/* Read-only: no interlock is needed because nothing can be written.  This is
 * the stage-1 entry point the offline replay exercises against the same
 * QSPIC/NOR model as the live G0b shell. */
DIAG_KEEP int stage1_diag_qspi_probe(struct qspi_probe_result *out)
{
	return qspi_board_probe(NULL, out);
}
#endif

/* Arm and install are separate: the image never installs on its own.  This
 * is the single function a future approved live procedure would call after
 * stage1_diag_arm(1). */
int stage1_diag_install(void)
{
	if (!write_allowed() || !g_state.stock_base) {
		return STAGE1_ERR_IO;
	}
	return stage1_install(&g_state);
}

#ifdef MIBAND6_STAGE1_DIAG_HOST
stage1 *stage1_diag_state(void)
{
	return &g_state;
}
#endif
