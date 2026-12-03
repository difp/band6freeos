/*
 * Stage-1 diagnostic glue.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef STAGE1_DIAG_H
#define STAGE1_DIAG_H

#include <stdint.h>

#include "qspi_stage1.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Read Pp through the QSPI alias, resolve the slots and report what stage-1
 * would do.  Program and erase are refused unless the optional write build
 * was compiled AND armed at runtime, so by default this function cannot
 * modify flash, Pp or the boot counter. */
int stage1_diag_report(void);

/* 1 only if this build links the QSPI write HAL (MIBAND6_STAGE1_WRITE).
 * Even then every write stays refused until stage1_diag_arm(1). */
int stage1_diag_write_capable(void);

/* Runtime interlock.  Arming a read-only build fails with -1.  main() never
 * arms the diagnostic image; a live install needs a separate, approved
 * procedure. */
int stage1_diag_arm(int enable);

/* Requires the write build and an armed interlock; otherwise returns
 * STAGE1_ERR_IO without touching flash. */
int stage1_diag_install(void);

#ifdef MIBAND6_STAGE1_WRITE
#include "qspi_hal.h"
/* Read-only JEDEC/SR1/SR2 fingerprint through the compiled board HAL.
 * Unlike install(), this needs no arming: it never sets WEL and never
 * sends erase or program.  Returns 0 on success. */
int stage1_diag_qspi_probe(struct qspi_probe_result *out);
#endif

#ifdef MIBAND6_STAGE1_DIAG_HOST
/* Host-test hooks: point the "flash" at a RAM buffer and inspect the number
 * of write attempts.  The image build does not use these. */
extern const uint8_t *stage1_diag_flash;
extern uint32_t stage1_diag_program_attempts;
extern uint32_t stage1_diag_erase_attempts;
stage1 *stage1_diag_state(void);
#endif

#ifdef __cplusplus
}
#endif

#endif /* STAGE1_DIAG_H */
