/*
 * Host model of the DA1469x QSPIC manual mode and a W25Q256-class NOR array.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_model.h"

#include <string.h>

#define CMD_WRITE_ENABLE     0x06u
#define CMD_READ_STATUS1     0x05u
#define CMD_READ_STATUS2     0x35u
#define CMD_READ_STATUS3     0x15u
#define CMD_READ_JEDEC       0x9Fu
#define CMD_PAGE_PROGRAM_4B_QUAD 0x34u
#define CMD_PAGE_PROGRAM_4B  0x12u
#define CMD_SECTOR_ERASE_4B  0x21u
#define CMD_PAGE_PROGRAM_3B  0x02u
#define CMD_SECTOR_ERASE_3B  0x20u
#define CMD_EXIT_QPI         0xFFu

enum {
	PHASE_IDLE = 0,
	PHASE_CMD,
	PHASE_ADDR,
	PHASE_DATA,
	PHASE_RESP
};

static void model_finish(struct qspi_model *m)
{
	size_t i;

	if (m->phase == PHASE_IDLE) {
		return;
	}
	switch (m->cmd) {
	case CMD_WRITE_ENABLE:
		/* A real NOR part ignores WREN while it is busy. */
		if (m->busy > 0) {
			m->ignored_enables++;
			break;
		}
		m->sr1 |= 0x02u;
		m->enables++;
		break;
	case CMD_READ_STATUS1:
	case CMD_READ_STATUS2:
	case CMD_READ_STATUS3:
	case CMD_READ_JEDEC:
		break;
	case CMD_EXIT_QPI:
		break;
	case CMD_PAGE_PROGRAM_4B_QUAD:
	case CMD_PAGE_PROGRAM_4B:
	case CMD_PAGE_PROGRAM_3B:
		if ((m->sr1 & 0x02u) == 0 || m->buf_len == 0 ||
		    m->addr >= m->size || m->buf_len > m->size - m->addr ||
		    (m->addr & (QSPI_PAGE_SIZE - 1u)) + m->buf_len >
			    QSPI_PAGE_SIZE) {
			m->errors++;
			break;
		}
		for (i = 0; i < m->buf_len; i++) {
			/* NOR programming can only clear bits. */
			m->flash[m->addr + i] &= m->buf[i];
		}
		m->sr1 &= (uint8_t)~0x02u;
		m->busy = m->program_busy_reads;
		m->programs++;
		m->program_cmd = m->cmd;
		break;
	case CMD_SECTOR_ERASE_4B:
	case CMD_SECTOR_ERASE_3B:
		if ((m->sr1 & 0x02u) == 0 ||
		    (m->addr & (QSPI_SECTOR_SIZE - 1u)) != 0 ||
		    m->addr >= m->size ||
		    QSPI_SECTOR_SIZE > m->size - m->addr) {
			m->errors++;
			break;
		}
		memset(m->flash + m->addr, 0xFF, QSPI_SECTOR_SIZE);
		m->sr1 &= (uint8_t)~0x02u;
		m->busy = m->erase_busy_reads;
		m->erases++;
		m->erase_cmd = m->cmd;
		break;
	default:
		m->errors++;
		break;
	}
}

static uint32_t model_reg_read(void *ctx, uint32_t offset)
{
	struct qspi_model *m = ctx;

	if (offset == QSPIC_REG_CTRLMODE) {
		return m->ctrlmode;
	}
	if (offset == QSPIC_REG_CTRLBUS) {
		return m->ctrlbus;
	}
	return 0;
}

static void model_reg_write(void *ctx, uint32_t offset, uint32_t value)
{
	struct qspi_model *m = ctx;

	switch (offset) {
	case QSPIC_REG_CTRLMODE:
		if ((m->ctrlmode & QSPIC_CTRLMODE_AUTO) != 0 &&
		    (value & QSPIC_CTRLMODE_AUTO) == 0) {
			m->auto_cleared++;
		}
		m->ctrlmode = value;
		break;
	case QSPIC_REG_CTRLBUS:
		m->ctrlbus = value;
		if ((value & QSPIC_CTRLBUS_SET_QUAD) != 0 && m->cs &&
		    m->cmd == CMD_PAGE_PROGRAM_4B_QUAD) {
			m->quad_data_phases++;
		}
		if ((value & QSPIC_CTRLBUS_EN_CS) != 0) {
			if (m->cs) {
				m->errors++;
			}
			m->cs = 1;
			m->phase = PHASE_CMD;
			m->cmd = 0;
			m->addr = 0;
			m->addr_have = 0;
			m->buf_len = 0;
			m->resp_idx = 0;
		} else if ((value & QSPIC_CTRLBUS_DIS_CS) != 0) {
			if (!m->cs) {
				m->errors++;
			} else {
				model_finish(m);
			}
			m->cs = 0;
			m->phase = PHASE_IDLE;
		}
		break;
	default:
		break;
	}
}

static void model_data_write8(void *ctx, uint8_t value)
{
	struct qspi_model *m = ctx;

	if (!m->cs) {
		m->errors++;
		return;
	}
	if (m->phase == PHASE_CMD) {
		m->cmd = value;
		m->last_cmd = value;
		m->addr = 0;
		m->addr_have = 0;
		m->buf_len = 0;
		switch (value) {
		case CMD_PAGE_PROGRAM_4B_QUAD:
		case CMD_PAGE_PROGRAM_4B:
		case CMD_SECTOR_ERASE_4B:
			m->addr_bytes = 4;
			m->phase = PHASE_ADDR;
			break;
		case CMD_PAGE_PROGRAM_3B:
		case CMD_SECTOR_ERASE_3B:
			m->addr_bytes = 3;
			m->phase = PHASE_ADDR;
			break;
		case CMD_WRITE_ENABLE:
		case CMD_READ_STATUS1:
		case CMD_READ_STATUS2:
		case CMD_READ_STATUS3:
		case CMD_READ_JEDEC:
		case CMD_EXIT_QPI:
			m->addr_bytes = 0;
			m->phase = PHASE_RESP;
			break;
		default:
			m->errors++;
			m->addr_bytes = 0;
			m->phase = PHASE_RESP;
			break;
		}
		return;
	}
	if (m->phase == PHASE_ADDR) {
		m->addr = (m->addr << 8) | value;
		m->addr_have++;
		if (m->addr_have == m->addr_bytes) {
			m->phase = (m->cmd == CMD_PAGE_PROGRAM_4B_QUAD ||
				    m->cmd == CMD_PAGE_PROGRAM_4B ||
				    m->cmd == CMD_PAGE_PROGRAM_3B)
					   ? PHASE_DATA
					   : PHASE_RESP;
		}
		return;
	}
	if (m->phase == PHASE_DATA) {
		if (m->buf_len < sizeof(m->buf)) {
			m->buf[m->buf_len++] = value;
		} else {
			m->errors++;
		}
		return;
	}
	/* Extra bytes in the response phase (the second 0xFF) are ignored. */
}

static uint8_t model_data_read8(void *ctx)
{
	struct qspi_model *m = ctx;
	uint8_t value;

	if (!m->cs) {
		m->errors++;
		return 0xFF;
	}
	if (m->cmd == CMD_READ_STATUS1) {
		m->status_reads++;
		value = m->sr1;
		if (m->busy > 0) {
			value |= 0x01u;
			m->busy--;
		}
		return value;
	}
	if (m->cmd == CMD_READ_STATUS2) {
		m->status2_reads++;
		return m->sr2;
	}
	if (m->cmd == CMD_READ_STATUS3) {
		m->status_reads++;
		return m->sr3;
	}
	if (m->cmd == CMD_READ_JEDEC) {
		m->jedec_reads++;
		if (m->resp_idx < sizeof(m->jedec)) {
			return m->jedec[m->resp_idx++];
		}
		return 0xFF;
	}
	return 0xFF;
}

void qspi_model_init(struct qspi_model *m, uint8_t *flash, size_t size)
{
	memset(m, 0, sizeof(*m));
	m->flash = flash;
	m->size = size;
	m->ctrlmode = QSPIC_CTRLMODE_XIP;
	m->ctrlbus = QSPIC_CTRLBUS_SET_QUAD;
	/* W25Q256: Winbond, 3 V/1.8 V SPI NOR, 32 MiB.  Tests override it. */
	m->jedec[0] = 0xEF;
	m->jedec[1] = 0x80;   /* W25Q256JW, 1.8 V (live G0b) */
	m->jedec[2] = 0x19;
	m->sr2 = 0x02;        /* quad enable, as on the live band */
	m->program_busy_reads = 3;
	m->erase_busy_reads = 4;
}

void qspi_model_set_jedec(struct qspi_model *m, uint8_t manufacturer,
			  uint8_t memory_type, uint8_t capacity)
{
	m->jedec[0] = manufacturer;
	m->jedec[1] = memory_type;
	m->jedec[2] = capacity;
}

void qspi_model_set_busy_reads(struct qspi_model *m, uint32_t program,
			       uint32_t erase)
{
	m->program_busy_reads = program;
	m->erase_busy_reads = erase;
}

struct qspi_bus qspi_model_bus(struct qspi_model *m)
{
	struct qspi_bus bus = {
		.reg_read = model_reg_read,
		.reg_write = model_reg_write,
		.data_write8 = model_data_write8,
		.data_read8 = model_data_read8,
		.ctx = m,
	};

	return bus;
}
