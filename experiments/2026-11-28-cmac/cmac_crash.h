/*
 * cmac_crash.h - read the CMAC crash record from shared SRAM.
 *
 * The factory CMAC image writes a crash record at CMAC logical 0x20003d3c,
 * which is host physical 0x0084f644 (0x84b908 + 0x3d3c).  Writer: cmac
 * offset 0x4fae.  It sits directly after the two {dst,value} publication
 * tables at 0x20003ccc / 0x20003cfc (see PDC-GLUE.md 5); it is not a
 * fourth "shared structure".
 *
 * Layout recovered from the writer (every store is explicit, no guessing):
 *
 *   +0x00  magic 0xdeadbeef
 *   +0x04  *(0x40000330)
 *   +0x08  *(0x40000334)
 *   +0x0c  pointer to the saved exception frame
 *   +0x10  16 words copied from the frame
 *   +0x50   8 words copied from the frame when bit 2 of *(0x40000010) is set
 *   +0x70  CFSR   (0xe000ed28)
 *   +0x74  CFSR[7:0]    MMFSR
 *   +0x78  CFSR[15:8]   BFSR
 *   +0x7c  CFSR[23:16]  UFSR
 *   +0x80  HFSR   (0xe000ed2c)
 *   +0x84  DFSR   (0xe000ed30)
 *   +0x88  AFSR   (0xe000ed3c)
 *   +0x8c  BFAR   (0xe000ed38)
 *   +0x90  MMFAR  (0xe000ed34)
 *   +0x94  *(0x40000900)
 *   +0x98  snapshot of *(0x40000010)  (CMAC2SYS)
 *   +0x9c  *(0x40000120)
 *   +0xa0  *(0x40000128)
 *
 * SPDX-License-Identifier: MIT
 */
#ifndef CMAC_CRASH_H
#define CMAC_CRASH_H

#include <stddef.h>
#include <stdint.h>

#include "cmac_boot.h"

#define CMAC_CRASH_ADDR   0x0084F644u
#define CMAC_CRASH_MAGIC  0xDEADBEEFu
#define CMAC_CRASH_SIZE   0xA4u

typedef struct {
    uint32_t magic;      /* +0x00 */
    uint32_t status_a;   /* +0x04 */
    uint32_t status_b;   /* +0x08 */
    uint32_t frame_ptr;  /* +0x0c */
    uint32_t frame[16];  /* +0x10 */
    uint32_t ext[8];     /* +0x50 */
    uint32_t cfsr;       /* +0x70 */
    uint32_t mmfsr;      /* +0x74 */
    uint32_t bfsr;       /* +0x78 */
    uint32_t ufsr;       /* +0x7c */
    uint32_t hfsr;       /* +0x80 */
    uint32_t dfsr;       /* +0x84 */
    uint32_t afsr;       /* +0x88 */
    uint32_t bfar;       /* +0x8c */
    uint32_t mmfar;      /* +0x90 */
    uint32_t reg_900;    /* +0x94 */
    uint32_t cmac2sys;   /* +0x98 */
    uint32_t reg_120;    /* +0x9c */
    uint32_t reg_128;    /* +0xa0 */
} cmac_crash_t;

/* 1 when the magic is present, 0 when it is not, negative on HAL error. */
int cmac_crash_present(const cmac_hal_t *hal);

/* 0 when a record was read, 1 when there is no record (out is zeroed),
 * negative on a HAL error. */
int cmac_crash_read(const cmac_hal_t *hal, cmac_crash_t *out);

#endif /* CMAC_CRASH_H */
