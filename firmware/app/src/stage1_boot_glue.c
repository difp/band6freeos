/*
 * Stage-1 chainloader board glue.
 *
 * This is the image that the ROM enters from the custom slot before the OS.
 * It reads Pp through the uncached QSPI alias, validates the OS Qq image and
 * the factory CMAC source in the untouched stock slot, counts the boot
 * attempt, copies the CMAC blob into CMAC code RAM and jumps to the OS.
 *
 * This image is deliberately write-capable: the attempt counter and the
 * rollback of Pp.update require flash writes, and that is the whole point of
 * stage-1.  The write path is the clean-room QSPI HAL; it is validated on a
 * model and under Unicorn, not yet on the band.  Building this image does
 * not program anything, and it must not be written to the band until the
 * write driver has been proven live.
 *
 * SPDX-License-Identifier: MIT
 */
#include "stage1_boot_glue.h"

#include "qspi_stage1_boot.h"

#include <zephyr/sys/printk.h>

#include <string.h>

#define SCB_AIRCR (*(volatile uint32_t *)(uintptr_t)0xE000ED0Cu)
#define AIRCR_SYSRESETREQ 0x05FA0004u

extern void stage1_jump(uint32_t handoff, uint32_t vtor, uint32_t sp,
                        uint32_t entry) __attribute__((noreturn));

static stage1 g_stage1;
static struct stage1_handoff g_handoff;

static int boot_program(void *ctx, uint32_t address, const void *buf,
                        size_t len)
{
    extern int qspi_board_program(void *ctx, uint32_t address,
                                  const void *buf, size_t len);
    return qspi_board_program(ctx, address, buf, len);
}

static int boot_erase(void *ctx, uint32_t address)
{
    extern int qspi_board_erase(void *ctx, uint32_t address);
    return qspi_board_erase(ctx, address);
}

static int boot_read(void *ctx, uint32_t address, void *buf, size_t len)
{
    extern int qspi_board_read(void *ctx, uint32_t address, void *buf,
                               size_t len);
    return qspi_board_read(ctx, address, buf, len);
}

static const struct stage1_ops g_ops = {
    boot_read, boot_program, boot_erase, NULL
};

static void reset_now(void)
{
    printk("stage1: reset\n");
    SCB_AIRCR = AIRCR_SYSRESETREQ;
    for (;;) {
        /* Wait for the reset.  If it is blocked, stay here rather than
         * falling through into the heartbeat loop. */
    }
}

static void fail_to_stock(int rc)
{
    int rb;
    printk("stage1: refusing to boot the OS (rc=%d)\n", rc);
    rb = stage1_rollback_to_stock(&g_stage1);
    printk("stage1: rollback %s (%d)\n", rb == STAGE1_OK ? "written" : "failed",
           rb);
    reset_now();
}

void stage1_boot_run(void)
{
    struct stage1_boot_plan plan;
    const uint8_t *cmac;
    int rc;

    printk("\nstage1: chainloader\n");
    stage1_init(&g_stage1, &g_ops, NULL, NULL);
    rc = stage1_boot_prepare(&g_stage1, &plan);
    if (rc != STAGE1_OK) {
        fail_to_stock(rc);
    }

    printk("stage1: stock=0x%08x custom=0x%08x os=0x%08x+0x%x\n",
           g_stage1.stock_base, g_stage1.custom_base, plan.os.image_base,
           plan.os.payload_size);
    printk("stage1: attempts=%u action=%d\n", plan.handoff.attempts,
           (int)plan.action);

    if (plan.action != STAGE1_BOOT_CUSTOM) {
        /* BOOT_STOCK, ROLLBACK or ROLLBACK_RETRY: let the ROM pick the
         * active slot again.  On this band that is the untouched stock. */
        printk("stage1: not entering the OS\n");
        reset_now();
    }

    rc = stage1_cmac_copy(&g_stage1, &plan.cmac, (void *)(uintptr_t)
                          STAGE1_CMAC_LOAD, STAGE1_CMAC_SIZE);
    if (rc != STAGE1_OK) {
        fail_to_stock(rc);
    }
    cmac = (const uint8_t *)(uintptr_t)STAGE1_CMAC_LOAD;
    printk("stage1: cmac copied to 0x%08x, sp=0x%08x reset=0x%08x\n",
           STAGE1_CMAC_LOAD, *(const uint32_t *)cmac,
           *(const uint32_t *)(cmac + 4));

    g_handoff = plan.handoff;
    printk("stage1: jumping to 0x%08x (vtor 0x%08x, sp 0x%08x)\n",
           plan.os.reset, plan.handoff.os_vtor, plan.os.sp);
    stage1_jump((uint32_t)(uintptr_t)&g_handoff, plan.handoff.os_vtor,
                plan.os.sp, plan.os.reset);
}
