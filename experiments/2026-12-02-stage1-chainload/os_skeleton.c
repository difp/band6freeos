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
#include "ble_dfu.h"
#include "ble_gatts.h"
#include "cmac_boot.h"
#include "cmac_pdc.h"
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

/* Largest image the BLE transfer service accepts.  The first OS images are
 * tens of kilobytes; this is a guard, not a promise that the sink stores
 * that much (the current sink verifies and discards). */
#define OS_DFU_CAPACITY 0x00040000u

#ifdef OS_RAM_BOOT
/* 0x2007F000..0x20080000 is the DA1469x retained 4 KiB: it survives the
 * SYSRESETREQ that a failed rehearsal performs, unlike the rest of SRAM
 * (measured 2026-12-03: only this page kept its contents across a reset). */
#define BREADCRUMB(off, val) \
    (*(volatile uint32_t *)(uintptr_t)(0x2007F000u + (off)) = \
        (uint32_t)(val))

/* Snapshot magic, flags and the wr/rd pair of one mailbox. */
static void snap_ring(uint32_t off, const cmi_mbox_t *m)
{
    BREADCRUMB(off, m->magic);
    BREADCRUMB(off + 4, m->flags);
    BREADCRUMB(off + 8, ((uint32_t)m->wr << 16) | m->rd);
}
#else
#define BREADCRUMB(off, val) do { } while (0)
#define snap_ring(off, m) do { (void)(off); (void)(m); } while (0)
#endif

/* Hardware settling delays; compiled out of the instruction-budget model. */
#ifdef OS_MODEL
#define OS_SPIN(n) do { } while (0)
#else
#define OS_SPIN(n) \
    do { for (volatile uint32_t d_ = 0; d_ < (n); d_++) ; } while (0)
#endif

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
    0x20063800u,                    /* SRAM upload address, no flash copy */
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

#if defined(OS_RAM_BOOT) && defined(OS_DIAG_CMI)
/* Read-only snapshot of the CMAC's own CMI driver (logical 0x20003274) and
 * of both mailboxes.  The CMAC data window maps as
 * physical = 0x2004B908 + (logical - 0x20000000) (docs/cmi-hci-transport.md
 * §2).  Every pointer is range-checked before it is dereferenced; nothing
 * here writes.  Enabled only by live_ramboot.py --diag-cmi. */
#define OS_CMAC_DATA_PHYS 0x2004B908u
#define OS_CMAC_LOG_BASE  0x20000000u
#define OS_CMI_DRV_LOG    0x20003274u

static uint32_t os_cmac_u32(uint32_t log)
{
    return *(volatile uint32_t *)(uintptr_t)
        (OS_CMAC_DATA_PHYS + (log - OS_CMAC_LOG_BASE));
}

static uint32_t os_cmac_value(uint32_t ptr)
{
    if (ptr < OS_CMAC_LOG_BASE || ptr >= 0x2000A000u || (ptr & 1u) != 0u)
        return 0xFFFFFFFFu;
    return *(volatile uint16_t *)(uintptr_t)
        (OS_CMAC_DATA_PHYS + (ptr - OS_CMAC_LOG_BASE));
}

static void os_cmi_diag(uint32_t base)
{
    const cmi_mbox_t *c2s = (const cmi_mbox_t *)os_addr(CMAC_C2S_ADDR);
    const cmi_mbox_t *s2c = (const cmi_mbox_t *)os_addr(CMAC_S2C_ADDR);
    uint32_t p;

    BREADCRUMB(base + 0x00, ((uint32_t)c2s->wr << 16) | c2s->rd);
    BREADCRUMB(base + 0x04, ((uint32_t)s2c->wr << 16) | s2c->rd);

    /* Is the CMAC's parser still armed, and for how many bytes? */
    BREADCRUMB(base + 0x08, os_cmac_u32(OS_CMI_DRV_LOG + 0x28));
    BREADCRUMB(base + 0x0C, os_cmac_u32(OS_CMI_DRV_LOG + 0x48));

    /* The CMAC's private C2S wr/rd pointers and the values behind them. */
    p = os_cmac_u32(OS_CMI_DRV_LOG + 0x34);
    BREADCRUMB(base + 0x10, p);
    BREADCRUMB(base + 0x14, os_cmac_value(p));
    p = os_cmac_u32(OS_CMI_DRV_LOG + 0x38);
    BREADCRUMB(base + 0x18, p);
    BREADCRUMB(base + 0x1C, os_cmac_value(p));

    /* And its private S2C wr/rd, i.e. what it believes it sent. */
    p = os_cmac_u32(OS_CMI_DRV_LOG + 0x10);
    BREADCRUMB(base + 0x20, p);
    BREADCRUMB(base + 0x24, os_cmac_value(p));
    p = os_cmac_u32(OS_CMI_DRV_LOG + 0x14);
    BREADCRUMB(base + 0x28, p);
    BREADCRUMB(base + 0x2C, os_cmac_value(p));
}

/* Second snapshot: the CMAC's internal message queue and its H:4 RX parser
 * (factory image 0x995c, object 0x2000320c).  A node still queued after the
 * host has polled means the parser built a message that the dispatcher never
 * ran; an empty queue with the parser idle means the frame was handled. */
static void os_cmi_diag2(uint32_t base, const ble_hci_t *ble)
{
    uint32_t q;

    q = os_cmac_u32(0x20002CC0u);
    BREADCRUMB(base + 0x00, q);
    if (q >= 0x20000000u && q < 0x2000A000u) {
        BREADCRUMB(base + 0x04, os_cmac_u32(q + 4));
        BREADCRUMB(base + 0x08,
            ((uint32_t)os_cmac_value(q + 8) << 16) |
            os_cmac_value(q + 0xa));
        BREADCRUMB(base + 0x0C,
            ((uint32_t)os_cmac_value(q + 0xc) << 16) |
            os_cmac_value(q + 0xe));
    }

    /* +0x18: {state, ?, channel, ?}; +0x10: {type byte, sync sub-state}. */
    BREADCRUMB(base + 0x10, os_cmac_u32(0x2000320Cu + 0x18));
    BREADCRUMB(base + 0x14, os_cmac_u32(0x2000320Cu + 0x10));
    BREADCRUMB(base + 0x18, os_cmac_u32(0x2000320Cu + 0x0c));
    BREADCRUMB(base + 0x1C, os_cmac_u32(0x2000320Cu + 0x08));
    BREADCRUMB(base + 0x20, os_cmac_u32(0x2000320Cu + 0x04));

    /* Last H:4 packet the host state machine assembled. */
    BREADCRUMB(base + 0x24,
        ((uint32_t)ble->rx.pkt_len << 24) |
        ((uint32_t)ble->rx.type << 16) |
        ((uint32_t)ble->rx.state << 8) |
        (uint32_t)ble->rx.payload_len);
    BREADCRUMB(base + 0x28,
        (uint32_t)ble->rx.pkt[0] |
        ((uint32_t)ble->rx.pkt[1] << 8) |
        ((uint32_t)ble->rx.pkt[2] << 16) |
        ((uint32_t)ble->rx.pkt[3] << 24));
}
#else
#define os_cmi_diag(base) do { (void)(base); } while (0)
#define os_cmi_diag2(base, ble) do { (void)(base); (void)(ble); } while (0)
#endif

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

/* Doorbell between the host-side mailbox write and the CMAC core. */
static cmac_pdc_t os_pdc;
static const cmac_pdc_hal_t os_pdc_hal = {
    NULL, cmac_write32, cmac_read32
};

static void os_pdc_kick(void *arg)
{
    (void)arg;
    /* Stock 0x140bb0 raises the event and waits for the PDC accept bit;
     * signal-only (0x140d7c) is the ISR retry path.  Without the wait a
     * pending entry swallows the next command. */
    (void)cmac_pdc_notify(&os_pdc);
}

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
static ble_dfu_t os_dfu;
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

static ble_gatts_service_def_t os_gatt_services[4] = {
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
            /* Transfer progress/status: level-triggered.  A failed or
             * unsubscribed notification is harmless, the central can always
             * read the status characteristic. */
            if (os_dfu.status_pending) {
                uint16_t h = ble_gatts_char_handle(&os_gatt, 3, 2);
                (void)ble_dfu_notify(&os_dfu, &os_gatt, h);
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
    uint32_t cmi_code = 0, cmi_data = 0, cmi_shared = 0;
    int cmac_warm = 0;
    int pdc_rc = -100;

#ifdef OS_RAM_BOOT
    /* Started from RAM by the BLE shellcode: use the compiled-in handoff. */
    h = &os_ram_handoff;
#endif

    BREADCRUMB(0x10, 0x304D534F);   /* "OSM0" */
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
            /* A real cold boot leaves DATA_BASE/SHARED_BASE at zero and the
             * controller in reset.  A warm handoff from the stock application
             * (the RAM rehearsal) leaves an initialised controller behind;
             * resetting and reloading it does not work there, so attach to
             * the running one and let HCI Reset re-initialise the link. */
            cmi_code = cmac_read32(NULL, CMAC_REG_CMI_CODE_BASE);
            cmi_data = cmac_read32(NULL, CMAC_REG_CMI_DATA_BASE);
            cmi_shared = cmac_read32(NULL, CMAC_REG_CMI_SHARED_BASE);
            cmac_warm = (cmi_code == 0x35400u) && cmi_data != 0 &&
                        cmi_shared != 0;
            BREADCRUMB(0x70, cmi_code);
            BREADCRUMB(0x74, cmi_data);
            BREADCRUMB(0x78, cmi_shared);
            BREADCRUMB(0x6C, cmac_warm ? 0x5741524Du   /* "WARM" */
                                       : 0x434F4C44u); /* "COLD" */

            /* The mailbox is passive; the CMAC only looks at it after the
             * PDC doorbell.  Bind the entry the stock loader configures. */
            cmac_pdc_attach(&os_pdc, &os_pdc_hal);
            pdc_rc = cmac_pdc_bind(&os_pdc, CMAC_PDC_UNSET);
            BREADCRUMB(0x50, 0x50444300u | (pdc_rc == 0 ? 1u : 0u));
            BREADCRUMB(0x54, os_pdc.entry);
            BREADCRUMB(0x1C0, *(volatile uint32_t *)(uintptr_t)0x200037C8u);
            snap_ring(0xC0, (const cmi_mbox_t *)os_addr(CMAC_C2S_ADDR));

            /* The CMAC owns the S2C block and writes its magic itself; the
             * host owns C2S.  A cold controller is reloaded and reset; a warm
             * one cannot be restarted from the host (measured 2026-12-03:
             * SYNCH_RESET, a pending PDC wake and an LDO_RADIO cycle all
             * leave its .data/.bss untouched), so the rehearsal attaches to
             * the stock instance instead. */
            cmi_ring_init((cmi_mbox_t *)os_addr(CMAC_C2S_ADDR));
            int skip_cmac = 0;
#ifdef OS_WARM_ATTACH
            skip_cmac = cmac_warm;
#endif
            if (skip_cmac) {
                rc_cmac = 0;
                BREADCRUMB(0x1DC, 0x57415441);  /* "WATA" */
            } else {
#ifdef OS_CMAC_FROM_FLASH
                /* Warm handoff on hardware: the stock app has already patched
                 * its RAM copy (parameter block, publication tables), so reload
                 * the pristine blob from the stock slot.  The offline model
                 * keeps using the RAM fixture instead. */
                rc_cmac = cmac_boot(&cmac_hal,
                                    (const uint8_t *)(uintptr_t)(0x16000000u +
                                                                 h->cmac_src),
                                    h->cmac_size);
#else
                /* Cold boot or model: the blob is already at the load address
                 * (stage-1 copied it, or the test mapped it); reloading from it
                 * is an identity copy. */
                rc_cmac = cmac_boot(&cmac_hal,
                                    (const uint8_t *)(uintptr_t)h->cmac_load,
                                    h->cmac_size);
#endif
            }
            /* Probes planted by cmac_boot() in the mapped .data/.bss window
             * (physical 0x2004b908 + logical offset).  Surviving sentinels
             * mean the controller never executed its startup copy/clear. */
            BREADCRUMB(0x1D0,
                *(volatile uint32_t *)(uintptr_t)0x2004B908u);
            BREADCRUMB(0x1D4,
                *(volatile uint32_t *)(uintptr_t)0x2004E908u);
            BREADCRUMB(0x1D8,
                *(volatile uint32_t *)(uintptr_t)0x2004F588u);
            /* cmi_ring_init() sets the RESYNC flag; the CMAC clears it
             * (and snaps rd := wr) only after the PDC doorbell.  Without
             * this first kick the first host frame stays deferred. */
            if (pdc_rc == 0) {
                for (int attempt = 0; attempt < 2; attempt++) {
                    (void)cmac_pdc_signal(&os_pdc);
                    for (unsigned i = 0; i < 200000u; i++) {
                        cmi_mbox_t *c2s =
                            (cmi_mbox_t *)os_addr(CMAC_C2S_ADDR);
                        if ((c2s->flags & CMI_FLAG_RESYNC) == 0)
                            break;
                    }
                    if ((((cmi_mbox_t *)os_addr(CMAC_C2S_ADDR))->flags &
                         CMI_FLAG_RESYNC) == 0)
                        break;
                }
            }
            BREADCRUMB(0x58, ((cmi_mbox_t *)os_addr(CMAC_C2S_ADDR))->flags);
            BREADCRUMB(0x5C, os_pdc.signals);
            /* Give a sleeping controller a moment to wake and refill its
             * state before the first HCI command is judged.  200k cycles is
             * ~6 ms at 32 MHz and keeps the offline rehearsal inside its
             * instruction budget. */
            OS_SPIN(200000u);
            /* The stock ISR acks CMAC2SYS on every entry; a stale pending
             * bit may otherwise hold the controller's TX path. */
            (void)cmac_pdc_irq(&os_pdc);
            BREADCRUMB(0x20, 0x3043534F);       /* "OSC0" */
            BREADCRUMB(0x24, rc_cmac);
            if (rc_cmac == 0) {
                /* BLE is mandatory: the image is only healthy once the
                 * controller advertises.  The real CMAC image (dumped
                 * 2026-12-03) does implement Reset, Read Version, Read
                 * BD_ADDR and the advertising commands, but in a warm
                 * handoff it services only one command per attach.  Adopt
                 * a static address and go straight to advertising. */
                int rc_ble = -1;
                int gatt_ok;

                /* BLE transfer service: receive an image and verify its
                 * CRC into a sink.  No QSPI write driver is proven yet, so
                 * the OS uses the discard sink: chunks are checked end to
                 * end but never stored and never reach flash, Pp or a boot
                 * counter.  Replacing the sink with the inactive-slot
                 * writer is the only change once that HAL is live. */
                ble_dfu_init(&os_dfu, ble_dfu_discard_sink, NULL,
                             OS_DFU_CAPACITY, 0);
                os_gatt_services[3] = *ble_dfu_service(&os_dfu);
                gatt_ok = ble_gatts_init(&os_gatt, os_gatt_services, 4) == 0;
                if (!gatt_ok) {
                    rc_ble = -1;
                } else if (ble_hci_attach(&os_ble,
                        (cmi_mbox_t *)os_addr(CMAC_C2S_ADDR),
                        (cmi_mbox_t *)os_addr(CMAC_S2C_ADDR)) != 0) {
                    rc_ble = -1;
                } else {
#ifndef OS_DIAG_H4
                    static const uint8_t warm_addr[6] = {
                        0xA3, 0xA5, 0xA3, 0x93, 0xF2, 0xFF
                    };
#endif
                    cmi_set_kick(&os_ble.cmi, os_pdc_kick, &os_pdc);
                    ble_hci_set_acl_handler(&os_ble, os_acl_rx, &os_gatt);
                    os_ble.max_polls = 2000000u;
#ifdef OS_DIAG_CMI
                    /* Attach-time S2C state, before the first command: tells
                     * whether the ring was already empty (drained by stock)
                     * or held a stale event that we then mistook for a
                     * response. */
                    {
                        const cmi_mbox_t *s2c =
                            (const cmi_mbox_t *)os_addr(CMAC_S2C_ADDR);
                        BREADCRUMB(0x2A0,
                            ((uint32_t)s2c->wr << 16) | s2c->rd);
                        BREADCRUMB(0x2A4, s2c->flags);
                    }
#endif
#ifdef OS_DIAG_H4
                    /* H:4 bring-up.  The CMAC mailbox parser is the factory
                     * HCI parser at image 0x995c: it takes the type byte as
                     * the channel, reads opcode/plen, and length-checks the
                     * opcode against its table.  Send Reset first so its
                     * resync state (which hunts for 01 03 0c 00) is
                     * satisfied, then let the normal state machine run. */
                    rc_ble = ble_hci_start(&os_ble) == 0 ? 1 : -1;
                    if (rc_ble == 1) {
                        rc_ble = 0;
                        for (unsigned i = 0;
                             i < 2000000u && rc_ble == 0; i++) {
                            (void)cmac_pdc_irq(&os_pdc);
                            rc_ble = ble_hci_poll(&os_ble);
                        }
                    }
#else
                    rc_ble = ble_hci_warm_ready(&os_ble, warm_addr) == 0
                                 ? 1 : -1;
#endif
                }
                BREADCRUMB(0x30, 0x3048534F);   /* "OSH0" */
                BREADCRUMB(0x34, rc_ble);
                /* Advertising is part of the health gate: a controller that
                 * answers the bring-up commands but cannot enable advertising
                 * must not burn the A/B counter. */
                if (rc_ble == 1 && ble_hci_ready(&os_ble)) {
                    if (ble_hci_advertise(&os_ble, os_adv_data,
                                          sizeof(os_adv_data),
                                          NULL, 0) == 0) {
                        rc_ble = 0;
                        for (unsigned i = 0; i < 1000000u && rc_ble == 0; i++) {
                            (void)cmac_pdc_irq(&os_pdc);
                            rc_ble = ble_hci_poll(&os_ble);
                        }
                    } else {
                        rc_ble = -1;
                    }
                }
                /* Final state: whether the CMAC consumed command 2 and
                 * whether it still had a response to hand us. */
                os_cmi_diag(0x2C0);
                os_cmi_diag2(0x300, &os_ble);
#ifndef OS_DIAG_CMI
                /* The compact CMI snapshot above replaces these in a
                 * --diag-cmi build; the region is only 14 KiB. */
                BREADCRUMB(0x294,
                    ((uint32_t)os_ble.rx.pkt_len << 24) |
                    ((uint32_t)os_ble.rx.type << 16) |
                    ((uint32_t)os_ble.rx.state << 8) |
                    (uint32_t)os_ble.rx.payload_len);
                BREADCRUMB(0x298,
                    (uint32_t)os_ble.rx.pkt[0] |
                    ((uint32_t)os_ble.rx.pkt[1] << 8) |
                    ((uint32_t)os_ble.rx.pkt[2] << 16) |
                    ((uint32_t)os_ble.rx.pkt[3] << 24));
#endif
                BREADCRUMB(0x40, 0x3041534F);   /* "OSA0" */
                BREADCRUMB(0x44, rc_ble);
                BREADCRUMB(0x48, os_ble.state);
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
    BREADCRUMB(0x60, 0x304C534F);       /* "OSL0" */
    BREADCRUMB(0x64, rc);
    /* Serve GATT while advertising; a link error leaves the loop and lets
     * the watchdog reset the band. */
    os_loop();
}
