/*
 * cmac_pdc.c - PDC / CMAC2SYS glue for the DA14697 mailbox.  See cmac_pdc.h.
 *
 * SPDX-License-Identifier: MIT
 */
#include "cmac_pdc.h"

#include <string.h>

static uint32_t rd(cmac_pdc_t *p, uint32_t addr) {
    return p->hal.read32(p->hal.ctx, addr);
}

static void wr(cmac_pdc_t *p, uint32_t addr, uint32_t val) {
    p->hal.write32(p->hal.ctx, addr, val);
}

void cmac_pdc_attach(cmac_pdc_t *p, const cmac_pdc_hal_t *hal) {
    if (p == NULL) {
        return;
    }
    memset(p, 0, sizeof(*p));
    if (hal != NULL) {
        p->hal = *hal;
    }
    p->entry = CMAC_PDC_UNSET;
}

int cmac_pdc_find(cmac_pdc_t *p, uint32_t *entry) {
    uint32_t i;
    if (p == NULL || entry == NULL || p->hal.read32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    for (i = 0; i < CMAC_PDC_ENTRY_COUNT; i++) {
        uint32_t word = rd(p, CMAC_PDC_ENTRY_BASE + 4u * i);
        if ((word & CMAC_PDC_ENTRY_MATCH) == CMAC_PDC_ENTRY_MATCH) {
            *entry = i;
            return CMAC_PDC_OK;
        }
    }
    return CMAC_PDC_ERR_NO_ENTRY;
}

int cmac_pdc_bind(cmac_pdc_t *p, uint32_t entry) {
    uint32_t found;
    int rc;
    if (p == NULL || p->hal.read32 == NULL || p->hal.write32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    if (entry == CMAC_PDC_UNSET) {
        rc = cmac_pdc_find(p, &found);
        if (rc != CMAC_PDC_OK) {
            return rc;
        }
        p->entry = found;
        return CMAC_PDC_OK;
    }
    if (entry >= CMAC_PDC_ENTRY_COUNT) {
        return CMAC_PDC_ERR_ARG;
    }
    p->entry = entry;
    return CMAC_PDC_OK;
}

int cmac_pdc_signal(cmac_pdc_t *p) {
    if (p == NULL || p->hal.write32 == NULL || p->hal.read32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    if (p->entry == CMAC_PDC_UNSET) {
        return CMAC_PDC_ERR_UNBOUND;
    }
    wr(p, CMAC_PDC_TRIGGER, p->entry);
    p->signals++;
    return CMAC_PDC_OK;
}

int cmac_pdc_notify(cmac_pdc_t *p) {
    uint32_t spins;
    int rc;
    if (p == NULL || p->hal.write32 == NULL || p->hal.read32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    if (p->entry == CMAC_PDC_UNSET) {
        return CMAC_PDC_ERR_UNBOUND;
    }
    wr(p, CMAC_PDC_TRIGGER, p->entry);
    p->notifies++;
    for (spins = 0; spins < CMAC_PDC_TIMEOUT; spins++) {
        if ((rd(p, CMAC_PDC_ACK) & CMAC_PDC_ACK_BUSY) != 0) {
            return CMAC_PDC_OK;
        }
    }
    p->timeouts++;
    rc = CMAC_PDC_ERR_TIMEOUT;
    return rc;
}

uint32_t cmac_pdc_status(cmac_pdc_t *p) {
    if (p == NULL || p->hal.read32 == NULL) {
        return 0;
    }
    return rd(p, CMAC_PDC_STATUS);
}

int cmac_pdc_clear(cmac_pdc_t *p) {
    if (p == NULL || p->hal.write32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    if (p->entry == CMAC_PDC_UNSET) {
        return CMAC_PDC_ERR_UNBOUND;
    }
    wr(p, CMAC_PDC_CLEAR, p->entry);
    p->clears++;
    return CMAC_PDC_OK;
}

int cmac_pdc_peer_irq(cmac_pdc_t *p, uint32_t entry) {
    uint32_t status;
    int hit;
    if (p == NULL || p->hal.write32 == NULL || p->hal.read32 == NULL) {
        return 0;
    }
    if (entry >= 32u) {
        /* A 32-bit status word cannot express this channel. */
        return 0;
    }
    status = rd(p, CMAC_PDC_STATUS);
    hit = (status & (1u << entry)) != 0;
    if (hit) {
        wr(p, CMAC_PDC_CLEAR, entry);
        p->clears++;
    }
    /* Stock writes this unconditionally, even when the bit was clear. */
    wr(p, CMAC_SYS_SET, CMAC_SYS_SET_BIT);
    if (hit) {
        p->irqs++;
    }
    return hit;
}

int cmac_pdc_irq_pending(cmac_pdc_t *p) {
    if (p == NULL || p->hal.read32 == NULL) {
        return 0;
    }
    return (rd(p, CMAC_SYS_STATUS) & CMAC_SYS_STATUS_MASK) != 0;
}

int cmac_pdc_irq_ack(cmac_pdc_t *p) {
    if (p == NULL || p->hal.write32 == NULL) {
        return CMAC_PDC_ERR_ARG;
    }
    wr(p, CMAC_SYS_STATUS, CMAC_SYS_STATUS_ACK);
    return CMAC_PDC_OK;
}

int cmac_pdc_irq(cmac_pdc_t *p) {
    int pending;
    if (p == NULL) {
        return 0;
    }
    pending = cmac_pdc_irq_pending(p);
    /* The stock ISR acknowledges even when the mask was clear. */
    (void)cmac_pdc_irq_ack(p);
    return pending;
}
