/*
 * Host tests for the QSPI manual-mode critical section.
 *
 * The SCB/QSPIC/CACHE accesses are modelled, and every callback is logged so
 * the exact ordering can be asserted: interrupts masked before XIP dies,
 * VTOR moved to RAM before the window, and on the way out XIP and the flash
 * vector table restored before interrupts are unmasked.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_critical.h"
#include "qspi_model.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MEM_SIZE    QSPI_FLASH_SIZE
#define FAKE_IVT    0x20001000u
#define FAKE_VTOR   0x00000000u

static uint8_t *g_flash;
static int g_failures;

static void check(const char *what, int ok)
{
	printf("  %s: %s\n", ok ? "PASS" : "FAIL", what);
	if (!ok) {
		g_failures++;
	}
}

struct fake_sc {
	uint32_t primask;
	uint32_t vtor;
	unsigned flushes;
	unsigned barriers;
	char log[64];
	size_t len;
};

static void log_event(struct fake_sc *f, char c)
{
	if (f->len < sizeof(f->log) - 1) {
		f->log[f->len++] = c;
		f->log[f->len] = '\0';
	}
}

static uint32_t sc_irq_save_disable(void *ctx)
{
	struct fake_sc *f = ctx;
	uint32_t old = f->primask;

	log_event(f, 'D');
	f->primask = 1;
	return old;
}

static void sc_irq_restore(void *ctx, uint32_t key)
{
	struct fake_sc *f = ctx;

	log_event(f, 'R');
	f->primask = key;
}

static uint32_t sc_vtor_read(void *ctx)
{
	struct fake_sc *f = ctx;

	log_event(f, 'v');
	return f->vtor;
}

static void sc_vtor_write(void *ctx, uint32_t value)
{
	struct fake_sc *f = ctx;

	log_event(f, 'V');
	f->vtor = value;
}

static void sc_cache_flush(void *ctx)
{
	struct fake_sc *f = ctx;

	log_event(f, 'C');
	f->flushes++;
}

static void sc_barrier(void *ctx)
{
	struct fake_sc *f = ctx;

	log_event(f, 'B');
	f->barriers++;
}

static const struct qspi_critical_ops sc_ops = {
	.irq_save_disable = sc_irq_save_disable,
	.irq_restore = sc_irq_restore,
	.vtor_read = sc_vtor_read,
	.vtor_write = sc_vtor_write,
	.cache_flush = sc_cache_flush,
	.barrier = sc_barrier,
	.ctx = NULL,
};

static void sc_init(struct fake_sc *f, struct qspi_critical_ops *ops)
{
	memset(f, 0, sizeof(*f));
	f->primask = 0;
	f->vtor = FAKE_VTOR;
	*ops = sc_ops;
	ops->ctx = f;
}

static void test_enter_leave(void)
{
	struct qspi_model m;
	struct qspi_bus bus;
	struct fake_sc f;
	struct qspi_critical_ops ops;
	struct qspi_critical st;

	printf("\n1. enter/leave ordering\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	sc_init(&f, &ops);
	memset(&st, 0, sizeof(st));

	check("enter ok",
	      qspi_critical_enter(&bus, &ops, FAKE_IVT, &st) == QSPI_OK);
	check("enter log is D v V B", strcmp(f.log, "DvVB") == 0);
	check("interrupts masked", f.primask == 1);
	check("VTOR moved to RAM table", f.vtor == FAKE_IVT);
	check("saved VTOR is the flash table", st.vtor == FAKE_VTOR);
	check("auto mode cleared", (m.ctrlmode & QSPIC_CTRLMODE_AUTO) == 0);
	check("saved mode had auto", (st.mode & QSPIC_CTRLMODE_AUTO) != 0);

	f.len = 0;
	f.log[0] = '\0';
	check("leave ok",
	      qspi_critical_leave(&bus, &ops, &st) == QSPI_OK);
	check("leave log is C V B R", strcmp(f.log, "CVBR") == 0);
	check("auto mode restored", m.ctrlmode == st.mode);
	check("cache flushed once", f.flushes == 1);
	check("VTOR back to flash", f.vtor == FAKE_VTOR);
	check("interrupts unmasked", f.primask == 0);
	check("no protocol errors", m.errors == 0);
}

static void test_recover(void)
{
	struct qspi_model m;
	struct qspi_bus bus;
	struct fake_sc f;
	struct qspi_critical_ops ops;
	struct qspi_critical st;

	printf("\n2. emergency recover from inside the window\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	sc_init(&f, &ops);
	check("enter ok",
	      qspi_critical_enter(&bus, &ops, FAKE_IVT, &st) == QSPI_OK);
	check("window is open", (m.ctrlmode & QSPIC_CTRLMODE_AUTO) == 0 &&
		      f.vtor == FAKE_IVT && f.primask == 1);

	f.len = 0;
	f.log[0] = '\0';
	/* This is what the RAM exception stub calls before branching to the
	 * original flash handler. */
	qspi_critical_recover(&bus, &ops, &st);
	check("recover log is C V B R", strcmp(f.log, "CVBR") == 0);
	check("XIP back before interrupts", m.ctrlmode == st.mode);
	check("flash vector table back", f.vtor == FAKE_VTOR);
	check("interrupts unmasked last", f.primask == 0);
}

static void test_no_ivt(void)
{
	struct qspi_model m;
	struct qspi_bus bus;
	struct fake_sc f;
	struct qspi_critical_ops ops;
	struct qspi_critical st;

	printf("\n3. ram_ivt = 0 keeps the current vector table\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	sc_init(&f, &ops);
	check("enter ok",
	      qspi_critical_enter(&bus, &ops, 0, &st) == QSPI_OK);
	check("enter log is D v", strcmp(f.log, "Dv") == 0);
	check("VTOR untouched", f.vtor == FAKE_VTOR);
	f.len = 0;
	f.log[0] = '\0';
	check("leave ok",
	      qspi_critical_leave(&bus, &ops, &st) == QSPI_OK);
	check("leave log is C V B R", strcmp(f.log, "CVBR") == 0);
	check("VTOR still the flash table", f.vtor == FAKE_VTOR);
}

static void test_enter_failure(void)
{
	struct qspi_model m;
	struct qspi_bus bus;
	struct fake_sc f;
	struct qspi_critical_ops ops;
	struct qspi_critical st;

	printf("\n4. a failed enter leaves nothing masked or relocated\n");
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	bus.reg_read = NULL;   /* make qspi_enter_manual fail */
	sc_init(&f, &ops);
	check("enter reports ARG",
	      qspi_critical_enter(&bus, &ops, FAKE_IVT, &st) == QSPI_ERR_ARG);
	check("undo log is D v V B V B R",
	      strcmp(f.log, "DvVBVBR") == 0);
	check("interrupts unmasked", f.primask == 0);
	check("VTOR restored", f.vtor == FAKE_VTOR);
	check("auto mode never cleared",
	      (m.ctrlmode & QSPIC_CTRLMODE_AUTO) != 0);
}

static void test_program_through_critical(void)
{
	static const uint8_t msg[8] = { 1, 2, 3, 4, 5, 6, 7, 8 };
	struct qspi_model m;
	struct qspi_bus bus;
	struct fake_sc f;
	struct qspi_critical_ops ops;
	struct qspi_critical st;

	printf("\n5. a real page program inside the critical section\n");
	memset(g_flash, 0xFF, 0x2000);
	qspi_model_init(&m, g_flash, MEM_SIZE);
	bus = qspi_model_bus(&m);
	sc_init(&f, &ops);
	check("enter ok",
	      qspi_critical_enter(&bus, &ops, FAKE_IVT, &st) == QSPI_OK);
	check("program ok",
	      qspi_program(&bus, 0x1100, msg, sizeof(msg)) == QSPI_OK);
	check("leave ok",
	      qspi_critical_leave(&bus, &ops, &st) == QSPI_OK);
	check("content matches",
	      memcmp(g_flash + 0x1100, msg, sizeof(msg)) == 0);
	check("window closed", m.ctrlmode == st.mode && f.vtor == FAKE_VTOR &&
		      f.primask == 0);
	check("no protocol errors", m.errors == 0);
}

int main(void)
{
	g_flash = calloc(1, MEM_SIZE);
	if (g_flash == NULL) {
		return 2;
	}
	printf("QSPI critical-section tests\n");
	test_enter_leave();
	test_recover();
	test_no_ivt();
	test_enter_failure();
	test_program_through_critical();
	printf("\n%s: %d failure(s)\n", g_failures ? "FAIL" : "PASS",
	       g_failures);
	free(g_flash);
	return g_failures ? 1 : 0;
}
