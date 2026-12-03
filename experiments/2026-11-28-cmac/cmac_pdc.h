/*
 * cmac_pdc.h - clean-room MIT glue for the DA14697 CMAC mailbox interrupt.
 *
 * The CMI rings in cmac_cmi.c are passive memory; something has to tell the
 * other side that a ring changed.  That "something" is the PDC (programmable
 * event controller) plus the CMAC2SYS interrupt.  This module reproduces the
 * exact register accesses found in the stock payload and the factory CMAC
 * image; no vendor source was copied.
 *
 * Evidence (file offsets into payload.bin / cmac_v1.0.0.bin):
 *
 *   host -> CMAC trigger   payload 0x140bb0, 0x140d7c
 *       r2 = *0x200037c8            ; PDC entry index found by the loader
 *       *0x50000294 = r2            ; raise the PDC event
 *       while ((*0x50000028 & 2) == 0) ; wait for the ack bit
 *
 *   loader entry scan      payload 0x1408e4
 *       0x200037c8 starts as 0xffffffff; for i in 0..15 the loader reads
 *       *(0x50000200 + 4*i) and accepts the entry when
 *       (entry & 0x101a) == 0x101a.
 *
 *   CMAC -> host signal    cmac 0xc56c (IRQ12)
 *       status = *0x50000290
 *       if (status & (1 << bit)) *0x50000280 = bit   ; clear the event
 *       *0x40000010 = 0x400000                       ; CMAC2SYS, unconditional
 *       bit comes from shared memory: cmac logical 0x20000014.
 *
 *   host interrupt         payload 0x141070
 *       status = *0x40002000
 *       if (status & 0x1c00) notify();
 *       *0x40002000 = 2                              ; ack, unconditional
 *       then the ring drain runs.
 *
 * The module is hardware-free: every access goes through cmac_pdc_hal_t.
 */
#ifndef CMAC_PDC_H
#define CMAC_PDC_H

#include <stddef.h>
#include <stdint.h>

/* PDC side.  One 4-byte entry per channel at 0x50000200. */
#define CMAC_PDC_ENTRY_BASE   0x50000200u
#define CMAC_PDC_ENTRY_COUNT  16u
#define CMAC_PDC_ENTRY_MATCH  0x0000101Au   /* bits 1,3,4,12 from 0x1408e4 */
#define CMAC_PDC_STATUS       0x50000290u   /* read: pending channels */
#define CMAC_PDC_TRIGGER      0x50000294u   /* write: entry index to raise */
#define CMAC_PDC_CLEAR        0x50000280u   /* write: entry index to clear */
#define CMAC_PDC_ACK          0x50000028u   /* bit 1 = trigger accepted */
#define CMAC_PDC_ACK_BUSY     0x00000002u
#define CMAC_PDC_UNSET        0xFFFFFFFFu

/* Host side.  CMAC2SYS interrupt. */
#define CMAC_SYS_STATUS       0x40002000u
#define CMAC_SYS_STATUS_MASK  0x00001C00u
#define CMAC_SYS_STATUS_ACK   0x00000002u
#define CMAC_SYS_SET          0x40000010u
#define CMAC_SYS_SET_BIT      0x00400000u

#define CMAC_PDC_TIMEOUT      1000000u      /* poll bound for the ack bit */

enum {
    CMAC_PDC_OK = 0,
    CMAC_PDC_ERR_ARG = -1,
    CMAC_PDC_ERR_UNBOUND = -2,
    CMAC_PDC_ERR_NO_ENTRY = -3,
    CMAC_PDC_ERR_TIMEOUT = -4
};

typedef struct cmac_pdc_hal {
    void *ctx;
    void (*write32)(void *ctx, uint32_t addr, uint32_t val);
    uint32_t (*read32)(void *ctx, uint32_t addr);
} cmac_pdc_hal_t;

typedef struct {
    cmac_pdc_hal_t hal;
    uint32_t entry;       /* bound PDC entry index, CMAC_PDC_UNSET if none */

    /* Diagnostics. */
    uint32_t notifies;
    uint32_t signals;
    uint32_t timeouts;
    uint32_t clears;
    uint32_t irqs;
} cmac_pdc_t;

void cmac_pdc_attach(cmac_pdc_t *p, const cmac_pdc_hal_t *hal);

/* Scan 0x50000200..0x5000023c for the CMAC entry.  Returns CMAC_PDC_OK and
 * writes the index, or CMAC_PDC_ERR_NO_ENTRY. */
int cmac_pdc_find(cmac_pdc_t *p, uint32_t *entry);

/* Bind an entry index, or CMAC_PDC_UNSET to scan. */
int cmac_pdc_bind(cmac_pdc_t *p, uint32_t entry);

/* Host -> CMAC: raise the event and wait for the ack bit. */
int cmac_pdc_notify(cmac_pdc_t *p);

/* Host -> CMAC: raise the event without waiting (stock ISR tail 0x140d7c). */
int cmac_pdc_signal(cmac_pdc_t *p);

/* Raw PDC status (bit per channel). */
uint32_t cmac_pdc_status(cmac_pdc_t *p);

/* Clear the bound entry in 0x50000280. */
int cmac_pdc_clear(cmac_pdc_t *p);

/* CMAC side, IRQ12 (cmac 0xc56c).  `entry` is the channel index the CMAC
 * reads from shared memory (cmac logical 0x20000014).  Returns 1 when the
 * event was pending, 0 otherwise.  The CMAC2SYS write happens either way,
 * matching the stock ISR. */
int cmac_pdc_peer_irq(cmac_pdc_t *p, uint32_t entry);

/* Host side, payload 0x141070.  Returns 1 when the ring should be drained. */
int cmac_pdc_irq_pending(cmac_pdc_t *p);
int cmac_pdc_irq_ack(cmac_pdc_t *p);
int cmac_pdc_irq(cmac_pdc_t *p);

#endif /* CMAC_PDC_H */
