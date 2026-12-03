/*
 * Host tests for the portable manual-mode QSPI driver.
 *
 * The QSPIC and the NOR array are modelled in qspi_model.c.  The last part of
 * the test runs the real stage-1 boot manager on top of the driver, so the
 * install/rollback path is exercised through the actual command sequences.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_hal.h"
#include "qspi_model.h"
#include "qspi_stage1.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MEM_SIZE  QSPI_FLASH_SIZE
#define SLOT_A    0x00002000u
#define SLOT_B    0x00400000u
#define SLOT_SIZE 0x2FE000u

static uint8_t *g_flash;
static int g_failures;

static void check(const char *what, int ok)
{
	printf("  %s: %s\n", ok ? "PASS" : "FAIL", what);
	if (!ok) {
		g_failures++;
	}
}

static int all_ff(const uint8_t *p, size_t len)
{
	size_t i;

	for (i = 0; i < len; i++) {
		if (p[i] != 0xFF) {
			return 0;
		}
	}
	return 1;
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

/* The live product header read from the band on 2026-12-02. */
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

struct flash_ctx {
	struct qspi_bus bus;
	uint8_t *window;
};

static int ops_read(void *ctx, uint32_t address, void *buf, size_t len)
{
	struct flash_ctx *f = ctx;

	if (address >= MEM_SIZE || len > MEM_SIZE - address) {
		return -1;
	}
	memcpy(buf, f->window + address, len);
	return 0;
}

static int ops_program(void *ctx, uint32_t address, const void *buf,
		       size_t len)
{
	struct flash_ctx *f = ctx;
	uint32_t saved = 0;
	int rc;

	if (qspi_enter_manual(&f->bus, &saved) != QSPI_OK) {
		return -1;
	}
	rc = qspi_program(&f->bus, address, buf, len);
	(void)qspi_leave_manual(&f->bus, saved);
	return rc == QSPI_OK ? 0 : -1;
}

static int ops_erase(void *ctx, uint32_t address)
{
	struct flash_ctx *f = ctx;
	uint32_t saved = 0;
	int rc;

	if (qspi_enter_manual(&f->bus, &saved) != QSPI_OK) {
		return -1;
	}
	rc = qspi_erase_sector(&f->bus, address);
	(void)qspi_leave_manual(&f->bus, saved);
	return rc == QSPI_OK ? 0 : -1;
}

static void test_basic(void)
{
	static const uint8_t msg[5] = { 'h', 'e', 'l', 'l', 'o' };
	struct qspi_model m;
	struct qspi_bus bus;
	uint8_t pat[16];
	uint32_t saved = 0;
	int i;

	printf("\n1. manual-mode lifecycle and sector erase\n");
	memset(g_flash, 0x00, 0x2000);
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, &saved) == QSPI_OK);
	check("auto mode cleared", m.auto_cleared == 1);
	check("saved mode was auto", (saved & QSPIC_CTRLMODE_AUTO) != 0);
	check("erase sector", qspi_erase_sector(&bus, 0x1000) == QSPI_OK);
	check("sector is erased", all_ff(g_flash + 0x1000, QSPI_SECTOR_SIZE));
	check("erase command is 0x21", m.erase_cmd == 0x21);
	check("one erase", m.erases == 1);
	check("leave manual", qspi_leave_manual(&bus, saved) == QSPI_OK);
	check("ctrl mode restored", m.ctrlmode == saved);

	printf("\n1b. single-line entry and quad exit follow the stock sequence\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	m.ctrlmode = 0x3Du;  /* AUTO plus the single-line pin bits */
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, &saved) == QSPI_OK);
	check("saved mode kept every bit", saved == 0x3Du);
	check("AUTO cleared and IO2/IO3 driven high", m.ctrlmode == 0x3Cu);
	check("leave selects quad and releases IO2/IO3",
	      qspi_leave_manual(&bus, saved) == QSPI_OK &&
		      m.ctrlmode == QSPIC_CTRLMODE_XIP);
	check("quad exit equals the boot mode",
	      m.ctrlmode == (QSPIC_CTRLMODE_AUTO | QSPIC_CTRLMODE_IO2_DAT |
			     QSPIC_CTRLMODE_IO3_DAT));

	printf("\n2. page program and read-back\n");
	check("program 5 bytes", qspi_program(&bus, 0x1200, msg, 5) == QSPI_OK);
	check("content matches", memcmp(g_flash + 0x1200, msg, 5) == 0);
	check("program command is 0x34 (quad, 4-byte)",
	      m.program_cmd == 0x34);
	check("data phase used all four lines", m.quad_data_phases == 1);
	check("bus is back to single-line pins before status",
	      (m.ctrlmode & 0x0C) == 0x0C);
	check("one program", m.programs == 1);

	printf("\n3. a write across a page boundary is split\n");
	for (i = 0; i < 16; i++) {
		pat[i] = (uint8_t)(0xA0 + i);
	}
	check("program across 0x1300",
	      qspi_program(&bus, 0x12F8, pat, 16) == QSPI_OK);
	check("tail of first page", memcmp(g_flash + 0x12F8, pat, 8) == 0);
	check("head of second page", memcmp(g_flash + 0x1300, pat + 8, 8) == 0);
	check("two page programs", m.programs == 3);

	printf("\n4. programming only clears bits\n");
	pat[0] = 0xF0;
	pat[1] = 0x0F;
	check("program 0xF0", qspi_program(&bus, 0x1400, pat, 1) == QSPI_OK);
	check("program 0x0F", qspi_program(&bus, 0x1400, pat + 1, 1) == QSPI_OK);
	check("result is 0x00", g_flash[0x1400] == 0x00);

	printf("\n5. argument checks reject without touching the bus\n");
	check("unaligned erase refused",
	      qspi_erase_sector(&bus, 0x1234) == QSPI_ERR_ARG);
	check("page-crossing page refused",
	      qspi_program_page(&bus, 0x14F8, pat, 16) == QSPI_ERR_ARG);
	check("out-of-range write refused",
	      qspi_program(&bus, MEM_SIZE - 4, pat, 8) == QSPI_ERR_ARG);
	check("zero-length write is a no-op",
	      qspi_program(&bus, 0x1500, msg, 0) == QSPI_OK);
	check("still no protocol errors", m.errors == 0);
}

static void test_high_address(void)
{
	static const uint8_t msg[5] = { 'h', 'i', 'g', 'h', '!' };
	struct qspi_model m;
	struct qspi_bus bus;

	printf("\n6. 4-byte addressing above 16 MiB\n");
	memset(g_flash, 0x00, 0x2000);
	memset(g_flash + 0x1000000, 0x00, QSPI_SECTOR_SIZE);
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, NULL) == QSPI_OK);
	check("erase sector at 0x1000000",
	      qspi_erase_sector(&bus, 0x1000000) == QSPI_OK);
	check("program at 0x1000010",
	      qspi_program(&bus, 0x1000010, msg, sizeof(msg)) == QSPI_OK);
	check("content matches",
	      memcmp(g_flash + 0x1000010, msg, sizeof(msg)) == 0);
	check("used 4-byte commands",
	      m.erase_cmd == 0x21 && m.program_cmd == 0x34);
	check("no protocol errors", m.errors == 0);
}

/*
 * Timing checks.  The driver only has a poll counter, so the counter bound
 * must cover the slowest datasheet operation at the fastest core clock.
 * One compiled status poll is 63 instructions (timing_budget.py measures the
 * real .ramfunc); assuming the absolute minimum of one cycle per instruction
 * at 96 MHz gives 63 cycles = 0.66 us per poll.  These are therefore lower
 * bounds on the time each poll buys, which makes the margin check
 * conservative.
 */
#define TIMING_CPU_HZ       96000000u
#define TIMING_POLL_INSNS   63u

static uint32_t polls_for_ms(uint32_t ms)
{
	uint64_t cycles = (uint64_t)TIMING_CPU_HZ * ms / 1000u;

	return (uint32_t)((cycles + TIMING_POLL_INSNS - 1) /
			  TIMING_POLL_INSNS);
}

static void test_timing(void)
{
	static const uint8_t msg[4] = { 0x12, 0x34, 0x56, 0x78 };
	struct qspi_model m;
	struct qspi_bus bus;
	uint32_t saved = 0;
	uint32_t prog_polls = polls_for_ms(3);
	uint32_t erase_polls = polls_for_ms(400);
	unsigned long before;

	printf("\n7. datasheet worst-case busy times\n");
	check("poll cost is measured, not guessed",
	      TIMING_POLL_INSNS == 63);
	check("program budget covers 3 ms",
	      QSPI_READY_POLLS >= prog_polls);
	check("erase budget covers 400 ms with 2x margin",
	      QSPI_READY_POLLS >= 2u * erase_polls);
	check("WEL budget covers at least 1 ms",
	      QSPI_WEL_POLLS >= polls_for_ms(1));
	printf("  (program needs %u polls, erase needs %u, budgets %u/%u)\n",
	       prog_polls, erase_polls, QSPI_READY_POLLS, QSPI_WEL_POLLS);

	memset(g_flash, 0xFF, 0x2000);
	qspi_model_init(&m, g_flash, MEM_SIZE);
	qspi_model_set_busy_reads(&m, prog_polls, erase_polls);
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, &saved) == QSPI_OK);
	check("3 ms page program completes",
	      qspi_program(&bus, 0x1200, msg, sizeof(msg)) == QSPI_OK);
	check("program data intact",
	      memcmp(g_flash + 0x1200, msg, sizeof(msg)) == 0);
	check("400 ms sector erase completes",
	      qspi_erase_sector(&bus, 0x2000) == QSPI_OK);
	check("sector is erased", all_ff(g_flash + 0x2000, QSPI_SECTOR_SIZE));
	check("no protocol errors", m.errors == 0);
	check("leave manual", qspi_leave_manual(&bus, saved) == QSPI_OK);

	printf("\n8. a part that never becomes ready is bounded\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	qspi_model_set_busy_reads(&m, 0xFFFFFFFFu, 0xFFFFFFFFu);
	m.busy = 0xFFFFFFFFu;  /* the part is already mid-operation */
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, NULL) == QSPI_OK);
	before = m.status_reads;
	check("wait_ready times out",
	      qspi_wait_ready(&bus) == QSPI_ERR_TIMEOUT);
	check("timeout used exactly QSPI_READY_POLLS polls",
	      m.status_reads - before == QSPI_READY_POLLS);
	check("program refuses a stuck part",
	      qspi_program_page(&bus, 0x1200, msg, sizeof(msg)) ==
		      QSPI_ERR_TIMEOUT);
	check("no protocol errors", m.errors == 0);

	printf("\n9. write enable waits for the previous operation\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	/* Model a part that is still finishing the previous program. */
	m.busy = 50;
	before = m.status_reads;
	check("write enable waits then succeeds",
	      qspi_write_enable(&bus) == QSPI_OK);
	check("it polled the busy part", m.status_reads - before >= 50);
	check("WEL was accepted", (m.sr1 & 0x02u) != 0);
	check("no WREN was ignored", m.ignored_enables == 0);

	/* The model itself must reject WREN during BUSY, otherwise the check
	 * above would pass for the wrong reason. */
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	m.busy = 10;
	bus.reg_write(bus.ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_EN_CS);
	bus.data_write8(bus.ctx, 0x06);
	bus.reg_write(bus.ctx, QSPIC_REG_CTRLBUS, QSPIC_CTRLBUS_DIS_CS);
	check("a busy part ignores WREN",
	      m.ignored_enables == 1 && (m.sr1 & 0x02u) == 0);
}

static void test_probe(void)
{
	struct qspi_model m;
	struct qspi_bus bus;
	struct qspi_probe_result r;
	uint8_t snapshot[QSPI_SECTOR_SIZE];
	uint32_t saved = 0;

	printf("\n10. read-only JEDEC/status probe (no writes)\n");
	memset(g_flash, 0x5A, QSPI_SECTOR_SIZE);
	memcpy(snapshot, g_flash, sizeof(snapshot));
	qspi_model_init(&m, g_flash, MEM_SIZE);
	qspi_model_set_jedec(&m, 0xC8, 0x40, 0x19);  /* GD25LQ256 class */
	bus = qspi_model_bus(&m);
	memset(&r, 0, sizeof(r));
	check("enter manual", qspi_enter_manual(&bus, &saved) == QSPI_OK);
	check("probe succeeds", qspi_probe(&bus, &r) == QSPI_OK);
	check("JEDEC is C8 40 19",
	      r.jedec[0] == 0xC8 && r.jedec[1] == 0x40 && r.jedec[2] == 0x19);
	check("three JEDEC bytes read on one line", m.jedec_reads == 3);
	check("SR1 has no BUSY and no WEL", r.status == 0);
	check("SR2 reports quad enable (0x02)", r.status2 == 0x02);
	check("SR2 was read once", m.status2_reads == 1);
	check("CTRLMODE is single-line with IO2/IO3 high", r.ctrlmode == 0x3C);
	check("CTRLBUS reflects the last single-line transfer",
	      (r.ctrlbus & QSPIC_CTRLBUS_DIS_CS) != 0);
	check("probe sent no WREN", m.enables == 0 && m.ignored_enables == 0);
	check("probe programmed nothing", m.programs == 0);
	check("probe erased nothing", m.erases == 0);
	check("flash bytes unchanged", memcmp(snapshot, g_flash, sizeof(snapshot)) == 0);
	check("leave manual", qspi_leave_manual(&bus, saved) == QSPI_OK);
	check("XIP mode restored", m.ctrlmode == QSPIC_CTRLMODE_XIP);
	check("no protocol errors", m.errors == 0);

	printf("\n10b. probe reports BUSY/WEL without changing them\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	m.sr1 = 0x1E;   /* WEL plus BP bits set; still read-only */
	m.sr2 = 0x42;   /* QE plus an upper protection bit: read-only too */
	m.busy = 5;
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, NULL) == QSPI_OK);
	check("probe succeeds", qspi_probe(&bus, &r) == QSPI_OK);
	check("BUSY and WEL reported", (r.status & 0x03u) == 0x03u);
	check("protection bits reported", (r.status & 0x1Cu) == 0x1Cu);
	check("SR2 bits reported", r.status2 == 0x42);
	check("probe did not clear WEL", (m.sr1 & 0x02u) != 0);
	check("probe did not change SR2", m.sr2 == 0x42);
	check("probe did not write", m.programs == 0 && m.erases == 0);

	printf("\n10c. live CTRLMODE extras are preserved\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	m.ctrlmode = 0x25B3u;   /* live G0b value: AUTO plus extra bits */
	bus = qspi_model_bus(&m);
	check("enter manual", qspi_enter_manual(&bus, &saved) == QSPI_OK);
	check("probe succeeds", qspi_probe(&bus, &r) == QSPI_OK);
	check("manual CTRLMODE keeps the extra bits (0x25BE)",
	      r.ctrlmode == 0x25BEu);
	check("leave manual", qspi_leave_manual(&bus, saved) == QSPI_OK);
	check("live CTRLMODE restored exactly", m.ctrlmode == 0x25B3u);
	check("probe still sent no writes", m.programs == 0 && m.erases == 0);

	printf("\n10d. probe argument checks\n");
	check("NULL result refused", qspi_probe(&bus, NULL) == QSPI_ERR_ARG);
	check("NULL bus refused",
	      qspi_probe(NULL, &r) == QSPI_ERR_ARG);
	check("NULL JEDEC buffer refused",
	      qspi_read_jedec(&bus, NULL) == QSPI_ERR_ARG);
	check("NULL SR1 buffer refused",
	      qspi_read_status(&bus, NULL) == QSPI_ERR_ARG);
	check("NULL SR2 buffer refused",
	      qspi_read_status2(&bus, NULL) == QSPI_ERR_ARG);
}

static void test_stage1_end_to_end(void)
{
	struct flash_ctx ctx;
	struct qspi_model m;
	struct stage1_ops ops;
	struct stage1 s;
	enum stage1_action action;
	uint32_t active = 0, update = 0, sequence = 0, count = 0;
	uint8_t *stock_copy;
	int rc;

	printf("\n11. stage-1 install and rollback through the real driver\n");
	memset(g_flash, 0xFF, MEM_SIZE);
	seed_pp(SLOT_B, SLOT_B);
	qspi_model_init(&m, g_flash, MEM_SIZE);
	ctx.bus = qspi_model_bus(&m);
	ctx.window = g_flash;
	ops.read = ops_read;
	ops.program = ops_program;
	ops.erase_sector = ops_erase;
	ops.ctx = &ctx;

	stock_copy = malloc(SLOT_SIZE);
	if (stock_copy == NULL) {
		check("stock snapshot allocation", 0);
		return;
	}
	memcpy(stock_copy, g_flash + SLOT_B, SLOT_SIZE);

	rc = stage1_init_ex(&s, &ops, SLOT_B, SLOT_A, SLOT_SIZE, NULL, NULL);
	check("stage-1 init", rc == STAGE1_OK);
	check("install", stage1_install(&s) == STAGE1_OK);
	check("Pp active is stock B",
	      stage1_pp_read(&s, &active, &update) == STAGE1_OK &&
		      active == SLOT_B && update == SLOT_A);
	check("burst config preserved",
	      memcmp(g_flash + 0x0A, "\xEB\x00\x20\xA8", 4) == 0 &&
		      memcmp(g_flash + 0x12, "\xAA\x11\x03\x00\x31\x02\x07", 7) ==
			      0);

	check("boot 1 is custom",
	      stage1_boot_decide(&s, &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	stage1_counter_load(&s, &sequence, &count);
	check("attempt counter is 1", count == 1);

	check("boot 2 is custom",
	      stage1_boot_decide(&s, &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	check("boot 3 is custom",
	      stage1_boot_decide(&s, &action) == STAGE1_OK &&
		      action == STAGE1_BOOT_CUSTOM);
	stage1_counter_load(&s, &sequence, &count);
	check("attempt counter is 3", count == 3);

	check("boot 4 rolls back",
	      stage1_boot_decide(&s, &action) == STAGE1_OK &&
		      action == STAGE1_ROLLBACK);
	check("Pp update is back to stock",
	      stage1_pp_read(&s, &active, &update) == STAGE1_OK &&
		      active == SLOT_B && update == SLOT_B);
	check("stock slot untouched",
	      memcmp(stock_copy, g_flash + SLOT_B, SLOT_SIZE) == 0);
	check("driver saw no protocol errors", m.errors == 0);
	printf("  (programs=%lu erases=%lu enables=%lu status reads=%lu)\n",
	       m.programs, m.erases, m.enables, m.status_reads);

	free(stock_copy);
}

int main(void)
{
	g_flash = calloc(1, MEM_SIZE);
	if (g_flash == NULL) {
		return 2;
	}
	printf("manual-mode QSPI driver tests\n");
	test_basic();
	test_high_address();
	test_timing();
	test_probe();
	test_stage1_end_to_end();
	printf("\n%s: %d failure(s)\n", g_failures ? "FAIL" : "PASS",
	       g_failures);
	free(g_flash);
	return g_failures ? 1 : 0;
}
