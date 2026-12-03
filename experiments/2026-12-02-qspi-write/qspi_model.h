/*
 * Host model of the DA1469x QSPIC manual mode plus a 32 MiB W25Q256-class
 * NOR array.  It is intentionally small but strict: it accepts the same
 * commands the driver sends, enforces write-enable and page/sector rules and
 * records protocol errors.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef QSPI_MODEL_H
#define QSPI_MODEL_H

#include <stddef.h>
#include <stdint.h>

#include "qspi_hal.h"

struct qspi_model {
	uint8_t *flash;
	size_t size;
	uint32_t ctrlmode;
	uint32_t ctrlbus;
	uint8_t sr1;
	uint8_t sr2;
	uint8_t sr3;
	uint8_t jedec[3];
	unsigned resp_idx;
	int cs;
	int phase;
	uint8_t cmd;
	uint32_t addr;
	unsigned addr_bytes;
	unsigned addr_have;
	uint8_t buf[QSPI_PAGE_SIZE];
	size_t buf_len;
	uint32_t busy;

	/* How long the part stays busy, expressed in status polls.  The default
	 * keeps the historical 3/4 polls; timing tests set realistic values
	 * derived from the datasheet and the compiled poll cost. */
	uint32_t program_busy_reads;
	uint32_t erase_busy_reads;

	unsigned long programs;
	unsigned long erases;
	unsigned long enables;
	unsigned long ignored_enables;
	unsigned long status_reads;
	unsigned long status2_reads;
	unsigned long auto_cleared;
	unsigned long quad_data_phases;
	unsigned long jedec_reads;
	unsigned long errors;
	uint8_t last_cmd;
	uint8_t program_cmd;
	uint8_t erase_cmd;
};

void qspi_model_init(struct qspi_model *model, uint8_t *flash, size_t size);

/* Override how many status reads the part reports BUSY for after a page
 * program and after a sector erase.  Pass 0xFFFFFFFFu to model a part that
 * never becomes ready. */
void qspi_model_set_busy_reads(struct qspi_model *model, uint32_t program,
			       uint32_t erase);

struct qspi_bus qspi_model_bus(struct qspi_model *model);

/* Override the JEDEC identification bytes returned for 0x9F. */
void qspi_model_set_jedec(struct qspi_model *model, uint8_t manufacturer,
			  uint8_t memory_type, uint8_t capacity);

#endif /* QSPI_MODEL_H */
