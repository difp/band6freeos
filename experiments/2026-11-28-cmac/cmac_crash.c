/*
 * cmac_crash.c - see cmac_crash.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "cmac_crash.h"

#include <string.h>

static uint32_t rd(const cmac_hal_t *hal, uint32_t addr) {
    return hal->read32(hal->ctx, addr);
}

int cmac_crash_present(const cmac_hal_t *hal) {
    if (hal == NULL || hal->read32 == NULL) {
        return -1;
    }
    return rd(hal, CMAC_CRASH_ADDR) == CMAC_CRASH_MAGIC ? 1 : 0;
}

int cmac_crash_read(const cmac_hal_t *hal, cmac_crash_t *out) {
    uint32_t i;
    if (hal == NULL || hal->read32 == NULL || out == NULL) {
        return -1;
    }
    memset(out, 0, sizeof(*out));
    if (rd(hal, CMAC_CRASH_ADDR) != CMAC_CRASH_MAGIC) {
        return 1;
    }
    for (i = 0; i < (uint32_t)(sizeof(*out) / 4u); i++) {
        ((uint32_t *)out)[i] = rd(hal, CMAC_CRASH_ADDR + 4u * i);
    }
    return 0;
}
