/*
 * Portable manual-mode QSPI driver.  See qspi_hal.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_hal.h"

#define CMD_WRITE_ENABLE     0x06u
#define CMD_READ_STATUS1     0x05u
#define CMD_READ_STATUS2     0x35u
#define CMD_READ_JEDEC       0x9Fu
#define CMD_PAGE_PROGRAM_4B  0x34u /* quad input, 4-byte address */
#define CMD_SECTOR_ERASE_4B  0x21u

#define STATUS_BUSY 0x01u
#define STATUS_WEL  0x02u

/*
 * Timeout bounds, derived from the compiled poll loop rather than guessed.
 *
 * One status poll compiles to 63 instructions (measured by
 * timing_budget.py on the Cortex-M33 .ramfunc; qspi_wait_ready() counts
 * (63020-83)/(1000-1) = 63 instructions per iteration).  The worst case is
 * one instruction per cycle at the DA1469x maximum core clock of 96 MHz, so
 * a poll takes at least 63/96e6 = 0.66 us.  Real cores run slower per
 * instruction, which only increases the time covered by a given count.
 *
 * W25Q256 / GD25LQ256 class parts specify 3 ms max for a page program and
 * 400 ms max for a 4 KiB sector erase.  At the absolute minimum poll cost
 * that needs 288000/63 = 4572 program polls and 38400000/63 = 609524 erase
 * polls.  QSPI_READY_POLLS = 2,000,000 covers the erase worst case with a
 * 3.3x margin (a stuck part still returns in about 1.3 s at 96 MHz).  WEL
 * is set within microseconds, so 100,000 polls (~66 ms minimum) is ample.
 *
 * The values can be overridden for a test build, but the shipped build must
 * keep the documented default.  timing_budget.py fails the build if the
 * measured instruction count shrinks enough to eat the margin.
 */
#define WEL_POLLS   QSPI_WEL_POLLS
#define READY_POLLS QSPI_READY_POLLS

static QSPI_RAMFUNC int bus_ok(const struct qspi_bus *bus)
{
	return bus != NULL && bus->reg_read != NULL &&
	       bus->reg_write != NULL && bus->data_write8 != NULL &&
	       bus->data_read8 != NULL;
}

static QSPI_RAMFUNC void cs_on(struct qspi_bus *bus)
{
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_EN_CS);
}

static QSPI_RAMFUNC void cs_off(struct qspi_bus *bus)
{
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_DIS_CS);
}

static QSPI_RAMFUNC void send_addr4(struct qspi_bus *bus, uint32_t address)
{
	bus->data_write8(bus->ctx, (uint8_t)(address >> 24));
	bus->data_write8(bus->ctx, (uint8_t)(address >> 16));
	bus->data_write8(bus->ctx, (uint8_t)(address >> 8));
	bus->data_write8(bus->ctx, (uint8_t)address);
}

int qspi_enter_manual(struct qspi_bus *bus, uint32_t *saved_mode)
{
	uint32_t mode;

	if (!bus_ok(bus)) {
		return QSPI_ERR_ARG;
	}
	mode = bus->reg_read(bus->ctx, QSPIC_REG_CTRLMODE);
	if (saved_mode != NULL) {
		*saved_mode = mode;
	}
	/* Same sequence as the stock driver (0x20000f70) and the SDK's
	 * da1469x_qspi_set_bus_mode(SINGLE): stop auto mode, select single
	 * line, then drive IO2/IO3 high.  Without the 0x3c bits the two extra
	 * data lines float and a quad-wired part may not see the 0xFF. */
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLMODE,
		       mode & ~QSPIC_CTRLMODE_AUTO);
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_SET_SINGLE);
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLMODE,
		       (mode & ~QSPIC_CTRLMODE_AUTO) |
			       QSPIC_CTRLMODE_SINGLE_PINS);
	cs_on(bus);
	/* 0xFF is exit-QPI on Winbond/GD parts and a harmless no-op for the
	 * controller's command phase; two bytes cover continuous-read mode. */
	bus->data_write8(bus->ctx, 0xFF);
	bus->data_write8(bus->ctx, 0xFF);
	cs_off(bus);
	return QSPI_OK;
}

int qspi_leave_manual(struct qspi_bus *bus, uint32_t saved_mode)
{
	uint32_t mode;

	if (!bus_ok(bus)) {
		return QSPI_ERR_ARG;
	}
	/* Stock exit (0x20001018) and the SDK's set_bus_mode(QUAD): select
	 * four data lines, release IO2/IO3, then re-enable auto mode.  The
	 * saved value is informational; the hardware contract is this fixed
	 * sequence, not a verbatim register restore. */
	(void)saved_mode;
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_SET_QUAD);
	mode = bus->reg_read(bus->ctx, QSPIC_REG_CTRLMODE);
	mode &= ~QSPIC_CTRLMODE_QUAD_PINS;
	mode |= QSPIC_CTRLMODE_AUTO;
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLMODE, mode);
	return QSPI_OK;
}

int qspi_read_status(struct qspi_bus *bus, uint8_t *status)
{
	if (!bus_ok(bus) || status == NULL) {
		return QSPI_ERR_ARG;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_READ_STATUS1);
	*status = bus->data_read8(bus->ctx);
	cs_off(bus);
	return QSPI_OK;
}

int qspi_read_status2(struct qspi_bus *bus, uint8_t *status)
{
	if (!bus_ok(bus) || status == NULL) {
		return QSPI_ERR_ARG;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_READ_STATUS2);
	*status = bus->data_read8(bus->ctx);
	cs_off(bus);
	return QSPI_OK;
}

int qspi_read_jedec(struct qspi_bus *bus, uint8_t id[3])
{
	if (!bus_ok(bus) || id == NULL) {
		return QSPI_ERR_ARG;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_READ_JEDEC);
	id[0] = bus->data_read8(bus->ctx);
	id[1] = bus->data_read8(bus->ctx);
	id[2] = bus->data_read8(bus->ctx);
	cs_off(bus);
	return QSPI_OK;
}

int qspi_probe(struct qspi_bus *bus, struct qspi_probe_result *out)
{
	uint8_t id[3] = { 0xFF, 0xFF, 0xFF };
	uint8_t status = 0;
	uint8_t status2 = 0;
	int rc;

	if (!bus_ok(bus) || out == NULL) {
		return QSPI_ERR_ARG;
	}
	out->jedec[0] = out->jedec[1] = out->jedec[2] = 0xFF;
	out->status = 0;
	out->status2 = 0;
	out->ctrlmode = 0;
	out->ctrlbus = 0;
	rc = qspi_read_jedec(bus, id);
	if (rc == QSPI_OK) {
		rc = qspi_read_status(bus, &status);
	}
	if (rc == QSPI_OK) {
		rc = qspi_read_status2(bus, &status2);
	}
	out->jedec[0] = id[0];
	out->jedec[1] = id[1];
	out->jedec[2] = id[2];
	out->status = status;
	out->status2 = status2;
	out->ctrlmode = bus->reg_read(bus->ctx, QSPIC_REG_CTRLMODE);
	out->ctrlbus = bus->reg_read(bus->ctx, QSPIC_REG_CTRLBUS);
	return rc;
}

int qspi_write_enable(struct qspi_bus *bus)
{
	uint8_t status = 0;
	uint32_t i;
	int rc;

	if (!bus_ok(bus)) {
		return QSPI_ERR_ARG;
	}
	/* A busy NOR part ignores WREN, and then WEL would never be set.  Wait
	 * for the previous program/erase first; this is a no-op in the common
	 * case where the caller already waited. */
	rc = qspi_wait_ready(bus);
	if (rc != QSPI_OK) {
		return rc;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_WRITE_ENABLE);
	cs_off(bus);

	for (i = 0; i < WEL_POLLS; i++) {
		if (qspi_read_status(bus, &status) != QSPI_OK) {
			return QSPI_ERR_IO;
		}
		if ((status & STATUS_BUSY) == 0 &&
		    (status & STATUS_WEL) != 0) {
			return QSPI_OK;
		}
	}
	return QSPI_ERR_TIMEOUT;
}

int qspi_wait_ready(struct qspi_bus *bus)
{
	uint8_t status = 0;
	uint32_t i;

	if (!bus_ok(bus)) {
		return QSPI_ERR_ARG;
	}
	for (i = 0; i < READY_POLLS; i++) {
		if (qspi_read_status(bus, &status) != QSPI_OK) {
			return QSPI_ERR_IO;
		}
		if ((status & STATUS_BUSY) == 0) {
			return QSPI_OK;
		}
	}
	return QSPI_ERR_TIMEOUT;
}

int qspi_erase_sector(struct qspi_bus *bus, uint32_t address)
{
	int rc;

	if (!bus_ok(bus) ||
	    (address & (QSPI_SECTOR_SIZE - 1u)) != 0 ||
	    address >= QSPI_FLASH_SIZE) {
		return QSPI_ERR_ARG;
	}
	rc = qspi_write_enable(bus);
	if (rc != QSPI_OK) {
		return rc;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_SECTOR_ERASE_4B);
	send_addr4(bus, address);
	cs_off(bus);
	return qspi_wait_ready(bus);
}

int qspi_program_page(struct qspi_bus *bus, uint32_t address,
		      const uint8_t *data, size_t len)
{
	uint32_t mode;
	size_t i;
	int rc;

	if (!bus_ok(bus) || data == NULL || len == 0 ||
	    len > QSPI_PAGE_SIZE || address >= QSPI_FLASH_SIZE ||
	    len > QSPI_FLASH_SIZE - address ||
	    (address & (QSPI_PAGE_SIZE - 1u)) + len > QSPI_PAGE_SIZE) {
		return QSPI_ERR_ARG;
	}
	rc = qspi_write_enable(bus);
	if (rc != QSPI_OK) {
		return rc;
	}
	cs_on(bus);
	bus->data_write8(bus->ctx, CMD_PAGE_PROGRAM_4B);
	send_addr4(bus, address);
	/* Stock (0x20000c02): command and address on one line, then switch the
	 * data phase to four lines and release IO2/IO3. */
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_SET_QUAD);
	mode = bus->reg_read(bus->ctx, QSPIC_REG_CTRLMODE);
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLMODE,
		       mode & ~QSPIC_CTRLMODE_QUAD_PINS);
	for (i = 0; i < len; i++) {
		bus->data_write8(bus->ctx, data[i]);
	}
	cs_off(bus);
	/* Stock (0x20000bca): return to one line with IO2/IO3 high before the
	 * status poll, otherwise 0x05 would also be shifted out four bits at
	 * a time. */
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_SET_SINGLE);
	mode = bus->reg_read(bus->ctx, QSPIC_REG_CTRLMODE);
	bus->reg_write(bus->ctx, QSPIC_REG_CTRLMODE,
		       mode | QSPIC_CTRLMODE_SINGLE_PINS);
	return qspi_wait_ready(bus);
}

int qspi_program(struct qspi_bus *bus, uint32_t address, const uint8_t *data,
		 size_t len)
{
	int rc;

	if (!bus_ok(bus) || (data == NULL && len != 0) ||
	    address >= QSPI_FLASH_SIZE || len > QSPI_FLASH_SIZE - address) {
		return QSPI_ERR_ARG;
	}
	while (len != 0) {
		size_t chunk = QSPI_PAGE_SIZE -
			       (address & (QSPI_PAGE_SIZE - 1u));
		if (chunk > len) {
			chunk = len;
		}
		rc = qspi_program_page(bus, address, data, chunk);
		if (rc != QSPI_OK) {
			return rc;
		}
		address += chunk;
		data += chunk;
		len -= chunk;
	}
	return QSPI_OK;
}
