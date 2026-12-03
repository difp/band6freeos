/*
 * cmac_pdc_test.c - host tests for the PDC / CMAC2SYS glue.
 *
 * A small register-file fake stands in for the DA14697.  It models the two
 * behaviours that matter: a PDC trigger sets the ack bit, and a write of `2`
 * to the CMAC2SYS status register clears the 0x1c00 mask.
 *
 * SPDX-License-Identifier: MIT
 */
#include "cmac_pdc.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct fake {
    uint32_t entries[CMAC_PDC_ENTRY_COUNT];
    uint32_t status;      /* 0x50000290 */
    uint32_t ack;         /* 0x50000028 */
    uint32_t sys_status;  /* 0x40002000 */
    uint32_t sys_set;     /* 0x40000010 */
    uint32_t trigger_val; /* last value written to 0x50000294 */
    uint32_t clear_val;   /* last value written to 0x50000280 */
    int trigger_count;
    int clear_count;
    int auto_ack;
};

static struct fake g;
static int g_checks;

static uint32_t fake_read32(void *ctx, uint32_t addr) {
    (void)ctx;
    if (addr >= CMAC_PDC_ENTRY_BASE &&
        addr < CMAC_PDC_ENTRY_BASE + 4u * CMAC_PDC_ENTRY_COUNT) {
        return g.entries[(addr - CMAC_PDC_ENTRY_BASE) / 4u];
    }
    switch (addr) {
    case CMAC_PDC_STATUS: return g.status;
    case CMAC_PDC_ACK:    return g.ack;
    case CMAC_SYS_STATUS: return g.sys_status;
    case CMAC_SYS_SET:    return g.sys_set;
    default:              return 0;
    }
}

static void fake_write32(void *ctx, uint32_t addr, uint32_t val) {
    (void)ctx;
    if (addr >= CMAC_PDC_ENTRY_BASE &&
        addr < CMAC_PDC_ENTRY_BASE + 4u * CMAC_PDC_ENTRY_COUNT) {
        g.entries[(addr - CMAC_PDC_ENTRY_BASE) / 4u] = val;
        return;
    }
    switch (addr) {
    case CMAC_PDC_TRIGGER:
        g.trigger_val = val;
        g.trigger_count++;
        if (g.auto_ack) {
            g.ack |= CMAC_PDC_ACK_BUSY;
        }
        return;
    case CMAC_PDC_CLEAR:
        g.clear_val = val;
        g.clear_count++;
        if (val < 32u) {
            g.status &= ~(1u << val);
        }
        return;
    case CMAC_PDC_ACK:
        g.ack = val;
        return;
    case CMAC_SYS_STATUS:
        g.sys_status = val;
        return;
    case CMAC_SYS_SET:
        g.sys_set = val;
        return;
    default:
        return;
    }
}

static void check(const char *name, int condition) {
    g_checks++;
    printf("  %s: %s\n", condition ? "PASS" : "FAIL", name);
    if (!condition) {
        exit(1);
    }
}

static cmac_pdc_t g_pdc;

static void setup(int auto_ack) {
    cmac_pdc_hal_t hal = {NULL, fake_write32, fake_read32};
    memset(&g, 0, sizeof(g));
    g.auto_ack = auto_ack;
    cmac_pdc_attach(&g_pdc, &hal);
}

static void test_find(void) {
    uint32_t entry = 0;
    printf("\n1. entry scan\n");
    setup(1);
    g.entries[5] = CMAC_PDC_ENTRY_MATCH | 0x00008000u;
    check("finds entry 5",
          cmac_pdc_find(&g_pdc, &entry) == CMAC_PDC_OK && entry == 5);
    /* A near miss must not match: 0x101a needs all four bits. */
    setup(1);
    g.entries[2] = CMAC_PDC_ENTRY_MATCH & ~0x0008u;
    entry = 99;
    check("partial match rejected",
          cmac_pdc_find(&g_pdc, &entry) == CMAC_PDC_ERR_NO_ENTRY &&
          entry == 99);
    setup(1);
    check("empty table reports no entry",
          cmac_pdc_find(&g_pdc, &entry) == CMAC_PDC_ERR_NO_ENTRY);
}

static void test_bind(void) {
    printf("\n2. binding\n");
    setup(1);
    g.entries[7] = CMAC_PDC_ENTRY_MATCH;
    check("bind scans", cmac_pdc_bind(&g_pdc, CMAC_PDC_UNSET) == CMAC_PDC_OK);
    check("bound entry is 7", g_pdc.entry == 7);
    check("bind explicit", cmac_pdc_bind(&g_pdc, 3) == CMAC_PDC_OK &&
                            g_pdc.entry == 3);
    check("bind out of range rejected",
          cmac_pdc_bind(&g_pdc, CMAC_PDC_ENTRY_COUNT) == CMAC_PDC_ERR_ARG);
    setup(1);
    check("bind with no entry fails",
          cmac_pdc_bind(&g_pdc, CMAC_PDC_UNSET) == CMAC_PDC_ERR_NO_ENTRY);
}

static void test_notify(void) {
    printf("\n3. host -> CMAC notify\n");
    setup(1);
    check("unbound notify refused",
          cmac_pdc_notify(&g_pdc) == CMAC_PDC_ERR_UNBOUND);
    setup(1);
    g.entries[4] = CMAC_PDC_ENTRY_MATCH;
    (void)cmac_pdc_bind(&g_pdc, CMAC_PDC_UNSET);
    check("notify ok", cmac_pdc_notify(&g_pdc) == CMAC_PDC_OK);
    check("trigger carries the index", g.trigger_val == 4);
    check("notify counted", g_pdc.notifies == 1);
    check("no timeout", g_pdc.timeouts == 0);

    setup(0); /* the ack bit never appears */
    g.entries[4] = CMAC_PDC_ENTRY_MATCH;
    (void)cmac_pdc_bind(&g_pdc, 4);
    check("missing ack times out",
          cmac_pdc_notify(&g_pdc) == CMAC_PDC_ERR_TIMEOUT);
    check("timeout counted", g_pdc.timeouts == 1);

    setup(1);
    (void)cmac_pdc_bind(&g_pdc, 9);
    check("signal raises without waiting", cmac_pdc_signal(&g_pdc) == CMAC_PDC_OK);
    check("signal used index 9", g.trigger_val == 9);
    check("signal is not a notify", g_pdc.notifies == 0 && g_pdc.signals == 1);
}

static void test_status_clear(void) {
    printf("\n4. status and clear\n");
    setup(1);
    (void)cmac_pdc_bind(&g_pdc, 6);
    g.status = 0x00010040u;
    check("status reads 0x50000290", cmac_pdc_status(&g_pdc) == 0x00010040u);
    check("clear ok", cmac_pdc_clear(&g_pdc) == CMAC_PDC_OK);
    check("clear used index 6", g.clear_val == 6);
    check("bit 6 dropped", (g.status & (1u << 6)) == 0);
    check("other bits kept", (g.status & 0x00010000u) != 0);
}

static void test_peer_irq(void) {
    printf("\n5. CMAC side IRQ12\n");
    setup(1);
    g.status = 1u << 5;
    check("pending bit reports 1", cmac_pdc_peer_irq(&g_pdc, 5) == 1);
    check("clear used the index", g.clear_val == 5);
    check("CMAC2SYS written", g.sys_set == CMAC_SYS_SET_BIT);
    check("peer irq counted", g_pdc.irqs == 1);

    setup(1);
    g.status = 0;
    check("idle bit reports 0", cmac_pdc_peer_irq(&g_pdc, 5) == 0);
    check("CMAC2SYS still written", g.sys_set == CMAC_SYS_SET_BIT);
    check("nothing cleared", g.clear_count == 0);
}

static void test_host_irq(void) {
    printf("\n6. host interrupt\n");
    setup(1);
    g.sys_status = CMAC_SYS_STATUS_MASK;
    check("mask is pending", cmac_pdc_irq_pending(&g_pdc) == 1);
    check("irq returns pending", cmac_pdc_irq(&g_pdc) == 1);
    check("ack wrote 2", g.sys_status == CMAC_SYS_STATUS_ACK);

    setup(1);
    g.sys_status = 0x00000200u; /* bit 9, just below 0x1c00 */
    check("outside mask is not pending", cmac_pdc_irq_pending(&g_pdc) == 0);
    check("irq returns 0", cmac_pdc_irq(&g_pdc) == 0);
    check("ack still written", g.sys_status == CMAC_SYS_STATUS_ACK);
}

static void test_null(void) {
    printf("\n7. argument guards\n");
    cmac_pdc_attach(NULL, NULL);
    check("attach null is safe", 1);
    check("notify null", cmac_pdc_notify(NULL) == CMAC_PDC_ERR_ARG);
    check("find null", cmac_pdc_find(NULL, NULL) == CMAC_PDC_ERR_ARG);
    check("status null", cmac_pdc_status(NULL) == 0);
    check("peer irq null", cmac_pdc_peer_irq(NULL, 1) == 0);
    check("irq null", cmac_pdc_irq(NULL) == 0);
}

int main(void) {
    printf("CMAC PDC / CMAC2SYS glue tests\n");
    test_find();
    test_bind();
    test_notify();
    test_status_clear();
    test_peer_irq();
    test_host_irq();
    test_null();
    printf("\nall %d PDC checks passed\n", g_checks);
    return 0;
}
