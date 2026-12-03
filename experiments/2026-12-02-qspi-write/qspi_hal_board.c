/*
 * DA1469x board glue for the portable manual-mode QSPI driver.
 *
 * Linked only into the write-capable stage-1 build (MIBAND6_STAGE1_WRITE),
 * and even there every write stays refused until stage1_diag_arm(1).
 *
 * Everything that runs while XIP is off lives in .ramfunc: the register
 * accessors, the critical section, the bus/ops tables and the emergency
 * exception stub.  Read-only tables are placed in .ramfunc too, because
 * flash rodata would be unreadable during the window.
 *
 * The vector table is the subtle part.  In this image VTOR is 0 and the IVT
 * sits in flash; PRIMASK masks IRQs and configurable faults but not NMI or
 * HardFault, and those would fetch a vector and a handler from flash with
 * XIP off.  So the window also switches VTOR to a const RAM table whose
 * exception entries point at a RAM stub.  The stub restores auto mode, the
 * cache, VTOR and PRIMASK, then branches to the original flash handler
 * through the restored table.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_hal.h"
#include "qspi_critical.h"
#include "qspi_stage1.h"

#include <string.h>

#define QSPIC_BASE   0x38000000u
#define XIP_WINDOW   0x36000000u
#define CACHE_CTRL1  (*(volatile uint32_t *)(uintptr_t)0x100C0000u)
#define SCB_VTOR     (*(volatile uint32_t *)(uintptr_t)0xE000ED08u)

#if defined(__arm__) || defined(__thumb__)
static QSPI_RAMFUNC uint32_t board_irq_save_disable(void *ctx)
{
	uint32_t value;

	(void)ctx;
	__asm volatile("mrs %0, primask" : "=r"(value));
	__asm volatile("cpsid i" ::: "memory");
	return value;
}

static QSPI_RAMFUNC void board_irq_restore(void *ctx, uint32_t key)
{
	(void)ctx;
	__asm volatile("msr primask, %0" ::"r"(key) : "memory");
}

static QSPI_RAMFUNC void board_barrier(void *ctx)
{
	(void)ctx;
	__asm volatile("dsb sy" ::: "memory");
	__asm volatile("isb sy" ::: "memory");
}
#else
/* Host compile check only: interrupts and barriers are irrelevant. */
static QSPI_RAMFUNC uint32_t board_irq_save_disable(void *ctx)
{
	(void)ctx;
	return 0;
}

static QSPI_RAMFUNC void board_irq_restore(void *ctx, uint32_t key)
{
	(void)ctx;
	(void)key;
}

static QSPI_RAMFUNC void board_barrier(void *ctx)
{
	(void)ctx;
}
#endif

static QSPI_RAMFUNC uint32_t board_reg_read(void *ctx, uint32_t offset)
{
	(void)ctx;
	return *(volatile uint32_t *)(uintptr_t)(QSPIC_BASE + offset);
}

static QSPI_RAMFUNC void board_reg_write(void *ctx, uint32_t offset,
					 uint32_t value)
{
	(void)ctx;
	*(volatile uint32_t *)(uintptr_t)(QSPIC_BASE + offset) = value;
}

static QSPI_RAMFUNC void board_data_write8(void *ctx, uint8_t value)
{
	(void)ctx;
	*(volatile uint8_t *)(uintptr_t)(QSPIC_BASE + QSPIC_REG_WRITEDATA) =
		value;
}

static QSPI_RAMFUNC uint8_t board_data_read8(void *ctx)
{
	(void)ctx;
	return *(volatile uint8_t *)(uintptr_t)(QSPIC_BASE +
						 QSPIC_REG_READDATA);
}

static QSPI_RAMFUNC uint32_t board_vtor_read(void *ctx)
{
	(void)ctx;
	return SCB_VTOR;
}

static QSPI_RAMFUNC void board_vtor_write(void *ctx, uint32_t value)
{
	(void)ctx;
	SCB_VTOR = value;
}

static QSPI_RAMFUNC void board_cache_flush(void *ctx)
{
	(void)ctx;
	CACHE_CTRL1 |= 0x1u;
}

/* The bus/ops tables are built on the stack inside the RAM functions: the
 * stack is RAM, and a data read there is fine even though XIP is off.  Static
 * const tables would land in flash rodata and be unreadable in the window. */
static QSPI_RAMFUNC void board_make(struct qspi_bus *bus,
				    struct qspi_critical_ops *ops)
{
	bus->reg_read = board_reg_read;
	bus->reg_write = board_reg_write;
	bus->data_write8 = board_data_write8;
	bus->data_read8 = board_data_read8;
	bus->ctx = NULL;
	ops->irq_save_disable = board_irq_save_disable;
	ops->irq_restore = board_irq_restore;
	ops->vtor_read = board_vtor_read;
	ops->vtor_write = board_vtor_write;
	ops->cache_flush = board_cache_flush;
	ops->barrier = board_barrier;
	ops->ctx = NULL;
}

/* Writable state for the emergency stub; BSS is RAM and only read as data. */
static struct qspi_critical g_crit;

#ifdef __ZEPHYR__
extern char z_main_stack[];
extern void z_arm_reset(void);

static QSPI_RAMFUNC void qspi_emergency_stub(void);

/* 56 vectors = 16 exceptions + 40 DA1469x IRQs, matching rom_start (0xE0).
 * Only NMI and HardFault can actually fire while PRIMASK is set; the rest
 * are filled with the stub so a stray fetch can never land in flash. */
#define QSPI_STUB ((uint32_t)qspi_emergency_stub)
#define QSPI_S4   QSPI_STUB, QSPI_STUB, QSPI_STUB, QSPI_STUB
#define QSPI_S16  QSPI_S4, QSPI_S4, QSPI_S4, QSPI_S4
#define QSPI_S40  QSPI_S16, QSPI_S16, QSPI_S4, QSPI_S4

static const uint32_t qspi_ram_ivt[56]
	__attribute__((section(".ramfunc.ivt"), aligned(256))) = {
	(uint32_t)(z_main_stack + CONFIG_MAIN_STACK_SIZE),
	(uint32_t)z_arm_reset,
	QSPI_STUB, QSPI_STUB, QSPI_STUB, QSPI_STUB, QSPI_STUB, /* 2..6 */
	0, 0, 0, 0,                                            /* 7..10 */
	QSPI_STUB,                                             /* 11 SVC */
	0, 0,                                                  /* 12..13 */
	QSPI_STUB, QSPI_STUB,                                  /* 14..15 */
	QSPI_S40,                                              /* 16..55 */
};

#define QSPI_RAM_IVT_ADDR ((uint32_t)qspi_ram_ivt)

/* Referenced only from the naked stub's assembly, so GCC must be told to
 * emit it. */
__attribute__((used)) static QSPI_RAMFUNC void qspi_emergency_recover(void)
{
	struct qspi_bus bus;
	struct qspi_critical_ops ops;

	board_make(&bus, &ops);
	qspi_critical_recover(&bus, &ops, &g_crit);
}

/* Entered as an exception handler.  Restore XIP/cache/VTOR/PRIMASK, then
 * tail-branch to the original handler via the restored flash table.  LR
 * still holds EXC_RETURN and the hardware stack frame is untouched, so the
 * original handler returns normally. */
__attribute__((naked)) static QSPI_RAMFUNC void qspi_emergency_stub(void)
{
	__asm volatile(
		"push {r0, r1, r2, r3, lr}\n"
		"bl qspi_emergency_recover\n"
		"pop {r0, r1, r2, r3, lr}\n"
		"mrs r0, ipsr\n"
		"ldr r1, =0xE000ED08\n"
		"ldr r1, [r1]\n"
		"ldr r0, [r1, r0, lsl #2]\n"
		"bx r0\n"
	);
}
#else
/* Standalone object check: no Zephyr symbols, so no RAM vector table. */
#define QSPI_RAM_IVT_ADDR 0u
#endif

struct qspi_bus qspi_board_bus(void)
{
	struct qspi_bus bus;
	struct qspi_critical_ops ops;

	board_make(&bus, &ops);
	return bus;
}

/* XIP reads through the uncached alias; no register access is involved. */
int qspi_board_read(void *ctx, uint32_t address, void *buf, size_t len)
{
	(void)ctx;
	if (address >= QSPI_FLASH_SIZE || len > QSPI_FLASH_SIZE - address) {
		return -1;
	}
	memcpy(buf, (const void *)(uintptr_t)(XIP_WINDOW + address), len);
	return 0;
}

QSPI_RAMFUNC int qspi_board_program(void *ctx, uint32_t address,
				    const void *buf, size_t len)
{
	struct qspi_bus bus;
	struct qspi_critical_ops ops;
	int rc;

	(void)ctx;
	board_make(&bus, &ops);
	rc = qspi_critical_enter(&bus, &ops, QSPI_RAM_IVT_ADDR, &g_crit);
	if (rc == QSPI_OK) {
		rc = qspi_program(&bus, address, buf, len);
		(void)qspi_critical_leave(&bus, &ops, &g_crit);
	}
	return rc == QSPI_OK ? 0 : -1;
}

QSPI_RAMFUNC int qspi_board_erase(void *ctx, uint32_t address)
{
	struct qspi_bus bus;
	struct qspi_critical_ops ops;
	int rc;

	(void)ctx;
	board_make(&bus, &ops);
	rc = qspi_critical_enter(&bus, &ops, QSPI_RAM_IVT_ADDR, &g_crit);
	if (rc == QSPI_OK) {
		rc = qspi_erase_sector(&bus, address);
		(void)qspi_critical_leave(&bus, &ops, &g_crit);
	}
	return rc == QSPI_OK ? 0 : -1;
}

QSPI_RAMFUNC int qspi_board_probe(void *ctx, struct qspi_probe_result *out)
{
	struct qspi_bus bus;
	struct qspi_critical_ops ops;
	int rc;

	(void)ctx;
	if (out == NULL) {
		return -1;
	}
	board_make(&bus, &ops);
	rc = qspi_critical_enter(&bus, &ops, QSPI_RAM_IVT_ADDR, &g_crit);
	if (rc == QSPI_OK) {
		rc = qspi_probe(&bus, out);
		(void)qspi_critical_leave(&bus, &ops, &g_crit);
	}
	return rc == QSPI_OK ? 0 : -1;
}

struct stage1_ops qspi_board_stage1_ops(void)
{
	struct stage1_ops ops = {
		.read = qspi_board_read,
		.program = qspi_board_program,
		.erase_sector = qspi_board_erase,
		.ctx = NULL,
	};

	return ops;
}
