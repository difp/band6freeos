/*
 * Mi Band 6 open firmware: first diagnostic image.
 *
 * This is deliberately small. It proves that the toolchain, the vector table,
 * the clock init and the UART work before any panel, touch or BLE code runs.
 *
 * Build for SRAM (no flash write) with MODE=ram, then load it through GDB as
 * described in docs/diagnostics.md. The image prints a boot banner and a
 * heartbeat once per second. If a "heartbeat" LED alias exists it is toggled
 * as well; the band itself has no known user LED.
 *
 * Copyright (c) 2026 Mi Band 6 Open contributors
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

#ifdef MIBAND6_STAGE1_DIAG
#include "stage1_diag.h"
#endif
#ifdef MIBAND6_STAGE1_BOOT
#include "stage1_boot_glue.h"
#endif

#if DT_HAS_ALIAS(heartbeat)
#define HEARTBEAT_NODE DT_ALIAS(heartbeat)
static const struct gpio_dt_spec heartbeat = GPIO_DT_SPEC_GET(HEARTBEAT_NODE, gpios);
#endif

int main(void)
{
	printk("\n");
	printk("miband6-open: diagnostic image\n");
	printk("board:      %s\n", CONFIG_BOARD_TARGET);
	printk("soc:        %s\n", CONFIG_SOC);
	printk("sram:       %u bytes\n", (unsigned int)DT_REG_SIZE(DT_CHOSEN(zephyr_sram)));
	printk("flash:      %u bytes\n", (unsigned int)DT_REG_SIZE(DT_CHOSEN(zephyr_flash)));
	printk("\n");

#ifdef MIBAND6_STAGE1_BOOT
	stage1_boot_run();      /* does not return */
#endif

#ifdef MIBAND6_STAGE1_DIAG
	(void)stage1_diag_report();
	printk("\n");
#endif

#if DT_HAS_ALIAS(heartbeat)
	if (!gpio_is_ready_dt(&heartbeat)) {
		printk("heartbeat GPIO is not ready\n");
	} else if (gpio_pin_configure_dt(&heartbeat, GPIO_OUTPUT_INACTIVE) < 0) {
		printk("heartbeat GPIO configuration failed\n");
	}
#endif

	for (uint32_t tick = 0;; tick++) {
#if DT_HAS_ALIAS(heartbeat)
		(void)gpio_pin_toggle_dt(&heartbeat);
#endif
		printk("alive %u, uptime %lld ms\n", tick, k_uptime_get());
		k_msleep(1000);
	}
}
