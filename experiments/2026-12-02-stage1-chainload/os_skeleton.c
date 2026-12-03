/*
 * Minimal C OS skeleton for the stage-1 contract.
 *
 * It is linked at 0x16022400, receives the handoff in r0, boots the factory
 * CMAC image that stage-1 copied to CMAC code RAM, and only then resets the
 * A/B boot counter through stage1_os_mark_healthy().  Failing to bring the
 * controller up leaves the counter intact, so stage-1 rolls back to stock
 * after the attempt limit instead of marking a dead image healthy.
 *
 * The flash ops below use the uncached QSPI alias; under Unicorn that alias
 * is a modelled 4 MiB flash.  A real OS replaces them with its own QSPI
 * driver.
 *
 * SPDX-License-Identifier: MIT
 */
#include "ble_hci.h"
#include "ble_gatts.h"
#include "cmac_boot.h"
#include "nvms_record.h"
#include "qspi_stage1_boot.h"

#include <stdint.h>
#include <string.h>

#define QSPI_ALIAS 0x36000000u
#define FLASH_SIZE 0x2000000u
#define CODE_ALIAS 0x00800000u
#define SRAM_BASE  0x20000000u
#define RESULT ((volatile uint32_t *)(uintptr_t)0x2007F200u)
#define RESULT_MAGIC 0x600DC0DEu
#define RESULT_FAIL  0xDEADBEEFu
#define RESULT_WORDS 14u
#define OS_SEED 0xDEADBEEFu

/* RAM rehearsal: the image is started by a small BLE shellcode, either from
 * the slot-A XIP alias or from the BLE-uploaded SRAM copy (OS_RAM_LINK),
 * without stage-1 and without touching Pp or flash.  The handoff is
 * compiled in, and no counter is written (mark_healthy is skipped). */
#ifdef OS_RAM_BOOT
static const struct stage1_handoff os_ram_handoff = {
    STAGE1_HANDOFF_MAGIC, STAGE1_HANDOFF_VERSION,
    0x00400000u,                    /* stock slot B */
    0x00002000u,                    /* custom slot A */
    0x00022000u,                    /* OS container in slot A */
    0x00022400u,                    /* OS payload */
#ifdef OS_RAM_LINK
    0x20060000u,                    /* SRAM upload address, no flash copy */
#else
    0x16022400u,                    /* XIP alias of the payload */
#endif
    0x00000000u,                    /* os_size: not used by the OS */
    0x2007E000u,                    /* initial SP */
    0x16022501u,                    /* reset, Thumb */
    0x00552A0Cu,                    /* stock CMAC blob (informational) */
    STAGE1_CMAC_SIZE,
    0x20035400u,                    /* CMAC image already loaded by stock */
    0u,                             /* attempts */
    0x002FF000u, 0x002FE000u,
    { 0u, 0u }
};
#endif

/* NVMS partition "ble_platform" = id 2, table entry 14: start sector
 * 0x1fff, one 4 KB sector.  Stock 0xdf4d0 opens it through 0xe864c, which
 * calls ad_nvms_open(2).  The record offsets come from the stock map at
 * payload 0x217b94 (see nvms_record.h); the values still need a read-only
 * dump to be confirmed. */
#define OS_NVMS_BASE NVMS_BLE_PLATFORM_BASE
#define OS_NVMS_SIZE NVMS_BLE_PLATFORM_SIZE

#ifndef OS_RAM_BOOT
static int os_read(void *ctx, uint32_t address, void *buf, size_t len)
{
    (void)ctx;
    if (address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy(buf, (const void *)(uintptr_t)(QSPI_ALIAS + address), len);
    return 0;
}

static int os_program(void *ctx, uint32_t address, const void *buf,
                      size_t len)
{
    (void)ctx;
    if (address > FLASH_SIZE || len > FLASH_SIZE - address) {
        return -1;
    }
    memcpy((void *)(uintptr_t)(QSPI_ALIAS + address), buf, len);
    return 0;
}

static int os_erase(void *ctx, uint32_t address)
{
    (void)ctx;
    if (address >= FLASH_SIZE) {
        return -1;
    }
    memset((void *)(uintptr_t)(QSPI_ALIAS + address), 0xFF, STAGE1_SECTOR);
    return 0;
}

static const struct stage1_ops os_ops = {
    os_read, os_program, os_erase, NULL
};
#endif

/* The DA1469x maps SRAM at 0x00800000 for code and at 0x20000000 for data.
 * The CMAC CMI registers point into the 0x2000_0000 view while the loader
 * uses the code alias, so translate before touching memory. */
static uintptr_t os_addr(uint32_t address)
{
    if (address >= CODE_ALIAS && address < CODE_ALIAS + 0x00200000u) {
        return (uintptr_t)(address - CODE_ALIAS + SRAM_BASE);
    }
    return (uintptr_t)address;
}

static void cmac_write32(void *ctx, uint32_t addr, uint32_t val)
{
    (void)ctx;
    *(volatile uint32_t *)os_addr(addr) = val;
}

static uint32_t cmac_read32(void *ctx, uint32_t addr)
{
    (void)ctx;
    return *(volatile uint32_t *)os_addr(addr);
}

static void cmac_write_mem(void *ctx, uint32_t addr, const void *src,
                           uint32_t len)
{
    (void)ctx;
    memcpy((void *)os_addr(addr), src, len);
}

static void cmac_copy(void *ctx, uint32_t dst, const void *src, uint32_t len)
{
    (void)ctx;
    memmove((void *)os_addr(dst), src, len);
}

static int os_nvms_read(void *ctx, uint32_t offset, void *dst, size_t len)
{
    (void)ctx;
    if (offset > OS_NVMS_SIZE || len > OS_NVMS_SIZE - offset) {
        return -1;
    }
    memcpy(dst, (const void *)(uintptr_t)(QSPI_ALIAS + OS_NVMS_BASE + offset),
           len);
    return 0;
}

static const struct nvms_store os_nvms = {
    NULL, os_nvms_read, OS_NVMS_SIZE
};

/* The record payload includes the stock trailing flag byte; cmac_cal_field()
 * checks it. */
static int cmac_cal_read(void *ctx, uint8_t id, void *dst, uint8_t len)
{
    uint16_t got = 0;

    (void)ctx;
    if (dst == NULL || len == 0 || len > CMAC_CAL_MAX + 1u) {
        return -1;
    }
    if (nvms_record_read(&os_nvms, id, dst, len, &got) != NVMS_OK ||
        got != len) {
        return -1;
    }
    return 0;
}

/* Stock 0xdf544 reads the two CMI queue words; the shared block expects the
 * CMAC->host ring first and the host->CMAC ring second. */
static int cmac_ring_info(void *ctx, uint32_t info[2])
{
    (void)ctx;
    info[0] = CMAC_S2C_ADDR;
    info[1] = CMAC_C2S_ADDR;
    return 0;
}

static void cmac_flag_notify(void *ctx, uint8_t value)
{
    (void)ctx;
    RESULT[11] = 0x100u | value;
}

static uint32_t cmac_seed(void *ctx)
{
    (void)ctx;
    return OS_SEED;
}

static const cmac_hal_t cmac_hal = {
    NULL, cmac_write32, cmac_read32, cmac_write_mem, cmac_copy,
    cmac_cal_read, cmac_ring_info, cmac_flag_notify, cmac_seed, NULL
};

/* Kept out of the stack: the reassembler alone is >512 bytes. */
static ble_hci_t os_ble;

/* ---- GATT services ---------------------------------------------------- */

/* A small, self-describing peripheral: GAP + Device Information + one
 * vendor service with a write/read control point and a notifying telemetry
 * characteristic.  Pairing/encryption is a later step, so the attributes
 * are open to any connected central. */
static uint8_t os_device_name[] = "Mi Band 6 OS";
static uint8_t os_appearance[2] = { 0xC1, 0x00 };      /* sports watch */
static uint8_t os_manufacturer[] = "OpenBand";
static uint8_t os_model[] = "Mi Band 6";
static uint8_t os_control[32];
static uint8_t os_telemetry[] = "idle";

static const uint8_t os_uuid_gap[2]   = { 0x00, 0x18 };
static const uint8_t os_uuid_dis[2]   = { 0x0A, 0x18 };
static const uint8_t os_uuid_custom[2] = { 0x34, 0x12 };
static const uint8_t os_uuid_name[2]  = { 0x00, 0x2A };
static const uint8_t os_uuid_app[2]   = { 0x01, 0x2A };
static const uint8_t os_uuid_man[2]   = { 0x29, 0x2A };
static const uint8_t os_uuid_model[2] = { 0x24, 0x2A };
static const uint8_t os_uuid_fw[2]    = { 0x26, 0x2A };
static const uint8_t os_uuid_ctl[2]   = { 0x01, 0x40 };
static const uint8_t os_uuid_tel[2]   = { 0x02, 0x40 };

static ble_gatts_t os_gatt;
static uint8_t os_echo[32];
static uint16_t os_echo_len;
static volatile uint8_t os_echo_pending;

static int os_fw_read(void *ctx, uint16_t handle, uint8_t *dst, uint16_t max,
                      uint16_t *len)
{
    static const char fw[] = "0.1.0";

    (void)ctx;
    (void)handle;
    if (max < sizeof(fw) - 1u)
        return -1;
    memcpy(dst, fw, sizeof(fw) - 1u);
    *len = (uint16_t)(sizeof(fw) - 1u);
    return 0;
}

/* Read the last control command back to the central and, once the write
 * response is out, mirror it as a telemetry notification. */
static int os_control_write(void *ctx, uint16_t handle, const uint8_t *src,
                            uint16_t len)
{
    (void)ctx;
    (void)handle;
    if (len > sizeof(os_echo))
        return BLE_ATT_ERR_INVALID_VALUE_LENGTH;
    if (len != 0)
        memcpy(os_echo, src, len);
    os_echo_len = len;
    os_echo_pending = 1;
    return 0;
}

static const ble_gatts_char_def_t os_gap_chars[] = {
    { os_uuid_name, 2, BLE_GATT_PROP_READ, os_device_name,
      (uint16_t)(sizeof(os_device_name) - 1u), 0, 0, NULL, NULL, NULL },
    { os_uuid_app, 2, BLE_GATT_PROP_READ, os_appearance, 2, 0, 0,
      NULL, NULL, NULL }
};

static const ble_gatts_char_def_t os_dis_chars[] = {
    { os_uuid_man, 2, BLE_GATT_PROP_READ, os_manufacturer,
      (uint16_t)(sizeof(os_manufacturer) - 1u), 0, 0, NULL, NULL, NULL },
    { os_uuid_model, 2, BLE_GATT_PROP_READ, os_model,
      (uint16_t)(sizeof(os_model) - 1u), 0, 0, NULL, NULL, NULL },
    { os_uuid_fw, 2, BLE_GATT_PROP_READ, NULL, 0, 0, 0,
      NULL, os_fw_read, NULL }
};

static const ble_gatts_char_def_t os_custom_chars[] = {
    { os_uuid_ctl, 2, BLE_GATT_PROP_READ | BLE_GATT_PROP_WRITE, os_control,
      0, sizeof(os_control), 0, NULL, NULL, os_control_write },
    { os_uuid_tel, 2, BLE_GATT_PROP_READ | BLE_GATT_PROP_NOTIFY |
                      BLE_GATT_PROP_INDICATE, os_telemetry,
      (uint16_t)(sizeof(os_telemetry) - 1u), 0, 1, NULL, NULL, NULL }
};

static const ble_gatts_service_def_t os_gatt_services[] = {
    { os_uuid_gap, 2, os_gap_chars, 2 },
    { os_uuid_dis, 2, os_dis_chars, 3 },
    { os_uuid_custom, 2, os_custom_chars, 2 }
};

/* Route controller ACL packets from the single H:4 stream into the server. */
static int os_acl_rx(void *arg, const uint8_t *pkt, uint16_t len)
{
    return ble_gatts_rx((ble_gatts_t *)arg, pkt, len) < 0 ? -1 : 0;
}

/* Placeholder legacy advertising data: flags + complete local name.  The
 * real product name and service UUIDs are a later product decision. */
static const uint8_t os_adv_data[] = {
    0x02, 0x01, 0x06,             /* LE general discoverable, no BR/EDR */
    0x0C, 0x09,                   /* complete local name, 11 bytes */
    'M', 'i', 'B', 'a', 'n', 'd', '6', '-', 'O', 'S', 'S'
};

/* Restart advertising after a disconnect. */
static int os_advertise(void)
{
    return ble_hci_advertise(&os_ble, os_adv_data, sizeof(os_adv_data),
                             NULL, 0);
}

/* Drain the link and serve GATT until something fails.  A real OS would
 * sleep on the CMAC interrupt here; the polling loop keeps the first image
 * simple and is bounded only by the watchdog. */
static void os_loop(void)
{
    int gatt_up = 0;

    for (;;) {
        int rc = ble_hci_poll(&os_ble);

        if (rc < 0)
            return;                    /* watchdog / reset decides */
        if (ble_hci_connected(&os_ble)) {
            if (!gatt_up) {
                if (ble_gatts_attach(&os_gatt, &os_ble.cmi,
                                     os_ble.conn_handle) != 0)
                    return;
                gatt_up = 1;
            }
            if (os_echo_pending && os_echo_len != 0) {
                uint16_t h = ble_gatts_char_handle(&os_gatt, 2, 1);
                os_echo_pending = 0;
                if (h != 0)
                    (void)ble_gatts_notify(&os_gatt, h, os_echo,
                                           os_echo_len);
            }
        } else if (gatt_up) {
            ble_gatts_detach(&os_gatt);
            gatt_up = 0;
            if (ble_hci_ready(&os_ble))
                (void)os_advertise();
        }
    }
}

void os_main(const struct stage1_handoff *h)
{
    int rc = -100;
    int rc_cmac = -100;
    uint32_t magic = 0, vtor = 0, attempts = 0, cmac_size = 0, cmac_word = 0;

#ifdef OS_RAM_BOOT
    /* Started from RAM by the BLE shellcode: use the compiled-in handoff. */
    h = &os_ram_handoff;
#endif

    for (unsigned i = 0; i < RESULT_WORDS; i++) {
        RESULT[i] = 0;
    }
    if (h != NULL) {
        magic = h->magic;
        vtor = h->os_vtor;
        attempts = h->attempts;
        cmac_size = h->cmac_size;
        cmac_word = *(const uint32_t *)(uintptr_t)h->cmac_load;
        RESULT[7] = (uint32_t)(uintptr_t)h;
        if (h->magic == STAGE1_HANDOFF_MAGIC &&
            h->version == STAGE1_HANDOFF_VERSION) {
            /* BLE is mandatory: bring the controller up first, then declare
             * the image healthy so a dead radio cannot burn the counter. */
            /* The CMAC owns the S2C block and writes its magic itself; the
             * host owns C2S, so initialise it *before* releasing the CMAC.
             * Otherwise the controller may start with an unowned input ring.
             * ble_hci_attach() below then keeps it as-is. */
            cmi_ring_init((cmi_mbox_t *)os_addr(CMAC_C2S_ADDR));
            rc_cmac = cmac_boot(&cmac_hal,
                                (const uint8_t *)(uintptr_t)h->cmac_load,
                                h->cmac_size);
            if (rc_cmac == 0) {
                /* BLE is mandatory: the OS only declares the image healthy
                 * after the factory controller answers Reset, Read Local
                 * Version and Read BD_ADDR.  The rings were initialised
                 * before the CMAC was released; attach() keeps them. */
                int rc_ble = -1;

                (void)ble_gatts_init(&os_gatt, os_gatt_services, 3);
                if (ble_hci_attach(&os_ble,
                        (cmi_mbox_t *)os_addr(CMAC_C2S_ADDR),
                        (cmi_mbox_t *)os_addr(CMAC_S2C_ADDR)) == 0) {
                    ble_hci_set_acl_handler(&os_ble, os_acl_rx, &os_gatt);
                    if (ble_hci_start(&os_ble) == 0) {
                        rc_ble = 0;
                        for (unsigned i = 0; i < 100000u && rc_ble == 0; i++) {
                            rc_ble = ble_hci_poll(&os_ble);
                        }
                    }
                }
                /* Advertising is part of the health gate: a controller that
                 * answers the bring-up commands but cannot enable advertising
                 * must not burn the A/B counter. */
                if (rc_ble == 1 && ble_hci_ready(&os_ble)) {
                    if (ble_hci_advertise(&os_ble, os_adv_data,
                                          sizeof(os_adv_data),
                                          NULL, 0) == 0) {
                        rc_ble = 0;
                        for (unsigned i = 0; i < 100000u && rc_ble == 0; i++) {
                            rc_ble = ble_hci_poll(&os_ble);
                        }
                    } else {
                        rc_ble = -1;
                    }
                }
                RESULT[12] = (uint32_t)os_ble.state;
                RESULT[13] = os_ble.last_status;
                if (rc_ble == 1 && ble_hci_active(&os_ble)) {
#ifdef OS_RAM_BOOT
                    /* Rehearsal only: never write a counter or Pp here. */
                    rc = STAGE1_OK;
#else
                    rc = stage1_os_mark_healthy(h, &os_ops);
#endif
                }
            }
        }
    }
    RESULT[0] = magic;
    RESULT[1] = vtor;
    RESULT[2] = attempts;
    RESULT[3] = cmac_size;
    RESULT[4] = cmac_word;
    RESULT[5] = (uint32_t)rc;
    RESULT[6] = (magic == STAGE1_HANDOFF_MAGIC && rc == STAGE1_OK &&
                 rc_cmac == 0) ? RESULT_MAGIC : RESULT_FAIL;
    RESULT[8] = (uint32_t)rc_cmac;
    RESULT[9] = *(const uint32_t *)os_addr(CMAC_IMG_PARAM_ADDR);
    RESULT[10] = *(const uint32_t *)os_addr(CMAC_CTRL_ADDR + 0x10u);
    /* Serve GATT while advertising; a link error leaves the loop and lets
     * the watchdog reset the band. */
    os_loop();
}
