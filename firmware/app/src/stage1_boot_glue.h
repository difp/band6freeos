/*
 * Stage-1 chainloader entry point.  See stage1_boot_glue.c.
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef STAGE1_BOOT_GLUE_H
#define STAGE1_BOOT_GLUE_H

/* Validate the OS and the factory CMAC source, count the attempt, copy the
 * CMAC blob and jump.  Never returns: either the OS runs or the band resets
 * back to the stock slot. */
void stage1_boot_run(void);

#endif /* STAGE1_BOOT_GLUE_H */
