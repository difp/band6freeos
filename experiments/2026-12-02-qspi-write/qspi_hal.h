/*
 * Portable manual-mode QSPI driver for the DA1469x QSPIC and a 32 MiB
 * W25Q256-class NOR part.
 *
 * The register access is abstracted through struct qspi_bus so the exact
 * command sequence can be exercised on a host with a QSPIC/NOR model.  The
 * board glue (qspi_hal_board.c) maps the callbacks to 0x38000000.
 *
 * Manual mode stops XIP: every function below must execute from RAM and the
 * caller must mask interrupts for the duration of enter_manual() ..
 * leave_manual().  The caller must also flush the cache after leave_manual()
 * because the XIP window contains stale lines.
 *
 * Addressing: the part is 32 MiB, so the driver uses the dedicated 4-byte
 * address opcodes.  Page program is 0x34 (quad input, 4-byte address) and
 * sector erase is 0x21, exactly the pair the stock driver uses on this
 * device (0x20000b10 / 0x20000c48).  The stock descriptor byte +0x16 is 0,
 * which selects that quad-program path, so mirroring it is safer than
 * guessing whether the part accepts single-line 0x12.  The program data
 * phase runs with all four lines enabled, like the stock code.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef QSPI_HAL_H
#define QSPI_HAL_H

#include <stddef.h>
#include <stdint.h>

/* DA1469x QSPIC register offsets (DA1469xAB.h). */
#define QSPIC_REG_CTRLBUS   0x00u
#define QSPIC_REG_CTRLMODE  0x04u
#define QSPIC_REG_WRITEDATA 0x18u
#define QSPIC_REG_READDATA  0x1Cu

#define QSPIC_CTRLBUS_SET_SINGLE 0x01u
#define QSPIC_CTRLBUS_SET_DUAL   0x02u
#define QSPIC_CTRLBUS_SET_QUAD   0x04u
#define QSPIC_CTRLBUS_EN_CS      0x08u
#define QSPIC_CTRLBUS_DIS_CS     0x10u

/* CTRLMODE bits from DA1469xAB.h.  Bits 2..5 are the IO2/IO3 output enables
 * and data levels; a single-line command needs both pins driven high, while
 * the quad read path that resumes after the window must release them. */
#define QSPIC_CTRLMODE_AUTO      0x01u
#define QSPIC_CTRLMODE_IO2_OEN   0x04u
#define QSPIC_CTRLMODE_IO3_OEN   0x08u
#define QSPIC_CTRLMODE_IO2_DAT   0x10u
#define QSPIC_CTRLMODE_IO3_DAT   0x20u
#define QSPIC_CTRLMODE_SINGLE_PINS  (QSPIC_CTRLMODE_IO2_OEN | \
				     QSPIC_CTRLMODE_IO3_OEN | \
				     QSPIC_CTRLMODE_IO2_DAT | \
				     QSPIC_CTRLMODE_IO3_DAT)
#define QSPIC_CTRLMODE_QUAD_PINS    (QSPIC_CTRLMODE_IO2_OEN | \
				     QSPIC_CTRLMODE_IO3_OEN)
/* Normal boot state on this platform: AUTO with IO2/IO3 held high. */
#define QSPIC_CTRLMODE_XIP (QSPIC_CTRLMODE_AUTO | QSPIC_CTRLMODE_IO2_DAT | \
			    QSPIC_CTRLMODE_IO3_DAT)

#define QSPI_PAGE_SIZE   256u
#define QSPI_SECTOR_SIZE 4096u
#define QSPI_FLASH_SIZE  0x2000000u

#define QSPI_OK          0
#define QSPI_ERR_ARG    (-1)
#define QSPI_ERR_IO     (-2)
#define QSPI_ERR_TIMEOUT (-3)

/*
 * Status-poll bounds used as timeouts.  The derivation is in qspi_hal.c;
 * timing_budget.py checks them against the compiled poll cost and the
 * datasheet worst cases (3 ms page program, 400 ms sector erase).  They are
 * overridable only so that a test build can shrink the loop.
 */
#ifndef QSPI_WEL_POLLS
#define QSPI_WEL_POLLS 100000u
#endif
#ifndef QSPI_READY_POLLS
#define QSPI_READY_POLLS 2000000u
#endif

/* Board builds define this to __ramfunc (or an equivalent section
 * attribute).  The host build leaves it empty.  Zephyr's __ramfunc is a
 * macro, so its definition must be visible before the prototypes below; the
 * firmware build sets -DQSPI_RAMFUNC=__ramfunc on the command line. */
#ifdef __ZEPHYR__
#include <zephyr/toolchain.h>
#endif
#ifndef QSPI_RAMFUNC
#define QSPI_RAMFUNC
#endif

/* Read-only data that must stay reachable while XIP is off (bus/ops tables,
 * the RAM vector table).  Board builds place it in .ramfunc as well. */
#ifndef QSPI_RAMDATA
#if defined(__ZEPHYR__)
#define QSPI_RAMDATA __attribute__((section(".ramfunc")))
#else
#define QSPI_RAMDATA
#endif
#endif

struct qspi_bus {
	uint32_t (*reg_read)(void *ctx, uint32_t offset);
	void (*reg_write)(void *ctx, uint32_t offset, uint32_t value);
	void (*data_write8)(void *ctx, uint8_t value);
	uint8_t (*data_read8)(void *ctx);
	void *ctx;
};

/* Enter manual mode: clear AUTO_MD, select single-line mode and send the
 * 0xFF/0xFF sequence that ends QPI and continuous-read modes.  XIP is dead
 * after this returns. */
QSPI_RAMFUNC int qspi_enter_manual(struct qspi_bus *bus,
				   uint32_t *saved_mode);

/* Restore the saved CTRLMODE value.  The caller must flush the cache. */
QSPI_RAMFUNC int qspi_leave_manual(struct qspi_bus *bus, uint32_t saved_mode);

QSPI_RAMFUNC int qspi_read_status(struct qspi_bus *bus, uint8_t *status);
/* SR2 (command 0x35).  On the W25Q256JW bit 1 is the quad-enable bit. */
QSPI_RAMFUNC int qspi_read_status2(struct qspi_bus *bus, uint8_t *status);
QSPI_RAMFUNC int qspi_write_enable(struct qspi_bus *bus);
QSPI_RAMFUNC int qspi_wait_ready(struct qspi_bus *bus);

/* Read the three JEDEC identification bytes (command 0x9F) on one line.
 * Read-only: no write enable, no state change.  Must be called with manual
 * mode already entered. */
QSPI_RAMFUNC int qspi_read_jedec(struct qspi_bus *bus, uint8_t id[3]);

/* Result of the read-only fingerprint probe.  All fields are captured while
 * manual mode is active; the caller flushes the cache after leaving it. */
struct qspi_probe_result {
	uint8_t jedec[3];   /* 0x9F: manufacturer, memory type, capacity */
	uint8_t status;     /* SR1: BUSY/WEL and the protection bits */
	uint8_t status2;    /* SR2: QE and the upper protection bits */
	uint32_t ctrlmode;  /* QSPIC CTRLMODE seen during the window */
	/* Raw read of QSPIC +0x00.  On the W25Q256JW this register is
	 * write-only: the live G0b probe returned 0/stale data, and the
	 * vendor code never reads it.  Do not use it as a state check. */
	uint32_t ctrlbus;
};

/* Read JEDEC + SR1 + SR2 and sample the controller registers.  This is the
 * smallest hardware check that still exercises the whole manual-mode path:
 * it does not set WEL, erase or program anything, so a failure can only cost
 * a reset.  The caller must have entered manual mode. */
QSPI_RAMFUNC int qspi_probe(struct qspi_bus *bus,
			    struct qspi_probe_result *out);

/* Both take offsets below QSPI_FLASH_SIZE; erase requires 4 KiB alignment. */
QSPI_RAMFUNC int qspi_erase_sector(struct qspi_bus *bus, uint32_t address);

/* One page at most, and the range must not cross a 256-byte page. */
QSPI_RAMFUNC int qspi_program_page(struct qspi_bus *bus, uint32_t address,
				   const uint8_t *data, size_t len);

/* Split into page-aligned chunks, write-enable before each page. */
QSPI_RAMFUNC int qspi_program(struct qspi_bus *bus, uint32_t address,
			      const uint8_t *data, size_t len);

/* Board glue (qspi_hal_board.c): 0 on success, -1 on error.  program/erase
 * mask interrupts and flush the cache around the manual-mode window. */
int qspi_board_read(void *ctx, uint32_t address, void *buf, size_t len);
int qspi_board_program(void *ctx, uint32_t address, const void *buf,
		       size_t len);
int qspi_board_erase(void *ctx, uint32_t address);

/* Read-only fingerprint inside a full critical window (manual mode, RAM
 * vectors, interrupts masked, cache flushed on exit).  Returns 0 on
 * success. */
int qspi_board_probe(void *ctx, struct qspi_probe_result *out);

#endif /* QSPI_HAL_H */
