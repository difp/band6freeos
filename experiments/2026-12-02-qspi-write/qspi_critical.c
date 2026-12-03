/*
 * Portable critical section around the QSPI manual-mode window.
 * See qspi_critical.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "qspi_critical.h"

static QSPI_RAMFUNC int ops_ok(const struct qspi_critical_ops *ops)
{
	return ops != NULL && ops->irq_save_disable != NULL &&
	       ops->irq_restore != NULL && ops->vtor_read != NULL &&
	       ops->vtor_write != NULL && ops->cache_flush != NULL &&
	       ops->barrier != NULL;
}

QSPI_RAMFUNC int qspi_critical_enter(struct qspi_bus *bus,
				     const struct qspi_critical_ops *ops,
				     uint32_t ram_ivt,
				     struct qspi_critical *st)
{
	int rc;

	if (st == NULL || !ops_ok(ops)) {
		return QSPI_ERR_ARG;
	}
	st->primask = ops->irq_save_disable(ops->ctx);
	st->vtor = ops->vtor_read(ops->ctx);
	st->mode = 0;
	if (ram_ivt != 0) {
		ops->vtor_write(ops->ctx, ram_ivt);
		ops->barrier(ops->ctx);
	}
	rc = qspi_enter_manual(bus, &st->mode);
	if (rc != QSPI_OK) {
		/* Undo in reverse order; XIP was never disabled. */
		if (ram_ivt != 0) {
			ops->vtor_write(ops->ctx, st->vtor);
			ops->barrier(ops->ctx);
		}
		ops->irq_restore(ops->ctx, st->primask);
	}
	return rc;
}

QSPI_RAMFUNC void qspi_critical_recover(struct qspi_bus *bus,
					const struct qspi_critical_ops *ops,
					struct qspi_critical *st)
{
	if (st == NULL || !ops_ok(ops)) {
		return;
	}
	(void)qspi_leave_manual(bus, st->mode);
	ops->cache_flush(ops->ctx);
	ops->vtor_write(ops->ctx, st->vtor);
	ops->barrier(ops->ctx);
	ops->irq_restore(ops->ctx, st->primask);
}

QSPI_RAMFUNC int qspi_critical_leave(struct qspi_bus *bus,
				     const struct qspi_critical_ops *ops,
				     struct qspi_critical *st)
{
	if (st == NULL || !ops_ok(ops)) {
		return QSPI_ERR_ARG;
	}
	qspi_critical_recover(bus, ops, st);
	return QSPI_OK;
}
