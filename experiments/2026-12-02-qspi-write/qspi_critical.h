/*
 * Portable critical section around the QSPI manual-mode window.
 *
 * While AUTO_MD is cleared the XIP window is dead, so anything the CPU
 * fetches from flash would stall.  PRIMASK masks every IRQ and every
 * configurable fault, but NOT NMI and HardFault: those would still fetch a
 * vector (and then a handler) from flash.  This module therefore also moves
 * VTOR to a RAM-resident vector table for the duration of the window and
 * restores it afterwards.
 *
 * The register access is abstracted so the exact ordering can be tested on a
 * host model.  The board glue supplies the real SCB/QSPIC/CACHE accessors and
 * a RAM exception stub that calls qspi_critical_recover().
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef QSPI_CRITICAL_H
#define QSPI_CRITICAL_H

#include <stdint.h>

#include "qspi_hal.h"

struct qspi_critical_ops {
	uint32_t (*irq_save_disable)(void *ctx);
	void (*irq_restore)(void *ctx, uint32_t key);
	uint32_t (*vtor_read)(void *ctx);
	void (*vtor_write)(void *ctx, uint32_t value);
	void (*cache_flush)(void *ctx);
	void (*barrier)(void *ctx);
	void *ctx;
};

struct qspi_critical {
	uint32_t primask;
	uint32_t vtor;
	uint32_t mode;
};

/* Mask interrupts, point VTOR at ram_ivt (0 keeps the current table) and
 * enter manual mode.  On failure nothing is left masked or relocated. */
QSPI_RAMFUNC int qspi_critical_enter(struct qspi_bus *bus,
				     const struct qspi_critical_ops *ops,
				     uint32_t ram_ivt,
				     struct qspi_critical *st);

/* Restore auto mode, flush the cache, restore VTOR, then unmask interrupts.
 * The order matters: XIP and the flash vector table must be back before any
 * interrupt can be taken again. */
QSPI_RAMFUNC void qspi_critical_recover(struct qspi_bus *bus,
					const struct qspi_critical_ops *ops,
					struct qspi_critical *st);

QSPI_RAMFUNC int qspi_critical_leave(struct qspi_bus *bus,
				     const struct qspi_critical_ops *ops,
				     struct qspi_critical *st);

#endif /* QSPI_CRITICAL_H */
