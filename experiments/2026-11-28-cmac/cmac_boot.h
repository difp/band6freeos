/*
 * cmac_boot.h - clean-room MIT loader for the DA14697 CMAC.
 *
 * The controller image (91,672 bytes, CMAC v1.0.0) is read from the stock
 * slot and copied into SRAM.  This module reproduces the *behaviour* of the
 * stock loader at payload 0x1408e4, recovered by static analysis; no vendor
 * source is used.  All hardware access goes through cmac_hal_t so the logic
 * can be tested on a PC and ported to RebbleOS.
 *
 * Sequence (addresses from the datasheet and the stock binary):
 *   1. clear every BUSY field in BUSY_RESET_REG (0x50050078);
 *   2. enable the CMAC/RF clock in CLK_RADIO_REG (0x50000010);
 *   3. program CMI_CODE_BASE/DATA_BASE/SHARED_BASE/END
 *      (0x50050020..0x5005002c);
 *   4. copy the image to 0x00835400;
 *   5. set the image parameter flag at 0x0084a5bc;
 *   6. release CMAC synchronous reset and wait for DATA_BASE/SHARED_BASE;
 *   7. patch the 40-byte parameter block from board calibration;
 *   8. write the TRNG seed to the shared control block (0x008503f8);
 *   9. publish the two CMI queue words at shared+0x20/+0x24 and the record
 *      0x11 host flag at shared+0x00 (stock 0xe5eb0/0xdf544/0xdf5a4),
 *      then run the optional OS hook and clear the parameter flag.
 */
#ifndef CMAC_BOOT_H
#define CMAC_BOOT_H

#include <stddef.h>
#include <stdint.h>

#define CMAC_IMAGE_SIZE       0x16618u
#define CMAC_RECORD_SIZE      0x1Cu

#define CMAC_CODE_BASE        0x00835400u
#define CMAC_CODE_ALIAS       (CMAC_CODE_BASE | 0x800000u)
#define CMAC_DATA_BASE        (CMAC_CODE_BASE + 0x16508u)
#define CMAC_IMG_PARAM_OFF    0x151BCu
#define CMAC_IMG_PARAM_ADDR   (CMAC_CODE_BASE + CMAC_IMG_PARAM_OFF)
#define CMAC_IMG_PARAM_SIZE   0x28u
#define CMAC_CAL_MAX          8u     /* longest record data the host reads */

#define CMAC_S2C_ADDR         (CMAC_CODE_BASE + 0x1ABE8u)
#define CMAC_C2S_ADDR         (CMAC_CODE_BASE + 0x1ADE8u)
#define CMAC_CTRL_ADDR        (CMAC_CODE_BASE + 0x1AFE8u)
#define CMAC_SHARED_ADDR      (CMAC_CTRL_ADDR + 0x18u)   /* 0x00850400 */
#define CMAC_SHARED_QUEUES    0x20u                       /* +0x20/+0x24 */

#define CMAC_REG_CLK_RADIO       0x50000010u
#define CMAC_REG_CMI_CODE_BASE   0x50050020u
#define CMAC_REG_CMI_DATA_BASE   0x50050024u
#define CMAC_REG_CMI_SHARED_BASE 0x50050028u
#define CMAC_REG_CMI_END         0x5005002Cu
#define CMAC_REG_BUSY_RESET      0x50050078u

#define CMAC_CLK_RADIO_MASK  0x0Bu     /* CMAC_DIV(1:0) | CMAC_CLK_SEL(3) */
#define CMAC_CLK_RADIO_SET   0x24u     /* CMAC_CLK_ENABLE(2) | RFCU_ENABLE(5) */
#define CMAC_CLK_SYNC_RESET  0x10u     /* CMAC_SYNCH_RESET(4) */
#define CMAC_BUSY_RESET_ALL  0xFFFFFFFFu
#define CMAC_WAIT_SPIN       1000000u

/* Calibration records read by the stock host, payload 0xe5f1a..0xe5fc4.
 * Each site is 0xdf3fc(dst, len, record); the store that follows fixes the
 * field:
 *
 *   record 0x07, 2 bytes -> param+0x0a (u16)   0xe5f24
 *   record 0x40, 2 bytes -> param+0x12 (u16)   0xe5f3e
 *   record 0x41, 1 byte  -> param+0x14 (u8)    0xe5f54
 *   record 0x42, 1 byte  -> param+0x15 (i8)    0xe5f6c  (ldrsb: signed)
 *   record 0x43, 2 bytes -> param+0x16 (u16)   0xe5f84
 *   record 0x44, 2 bytes -> param+0x18 (u16)   0xe5f9a
 *   record 0x11, 1 byte  -> status flag, not param: raw byte to
 *                           *0x20007d4c, inverse to 0x20005298+0x2a
 *                           (0xe5fb2, consumer 0xdf5a4)
 *
 * If record 0x07 cannot be read the stock writes 0x32 (50) to param+0x0a. */
#define CMAC_CAL_ID_0  0x07u
#define CMAC_CAL_ID_1  0x40u
#define CMAC_CAL_ID_2  0x41u
#define CMAC_CAL_ID_3  0x42u
#define CMAC_CAL_ID_4  0x43u
#define CMAC_CAL_ID_5  0x44u

typedef struct cmac_hal {
    void *ctx;
    void (*write32)(void *ctx, uint32_t addr, uint32_t val);
    uint32_t (*read32)(void *ctx, uint32_t addr);
    void (*write_mem)(void *ctx, uint32_t addr, const void *src, uint32_t len);
    void (*copy)(void *ctx, uint32_t dst, const void *src, uint32_t len);
    /* Read `len` raw record bytes (data followed by the stock flag byte).
     * Stock 0xdf3fc requires the stored length to be data+1 and the flag to
     * be zero; `cmac_cal_field()` enforces that.  Return 0 on success. */
    int (*cal_read)(void *ctx, uint8_t id, void *dst, uint8_t len);
    /* Two queue words written to the CMAC shared block +0x20/+0x24, stock
     * 0xdf544.  Return 0 on success. */
    int (*ring_info)(void *ctx, uint32_t info[2]);
    /* Optional: stock 0xdf5a4(record_0x11 ^ 1). */
    void (*flag_notify)(void *ctx, uint8_t value);
    /* 32-bit TRNG seed for the controller PRNG. */
    uint32_t (*seed)(void *ctx);
    /* Protocol step equivalent to stock 0xe5eb0; may be NULL. */
    int (*post_boot)(void *ctx);
} cmac_hal_t;

/* 0 on success, negative on bad arguments or a boot timeout. */
int cmac_boot(const cmac_hal_t *hal, const uint8_t *image, size_t len);

/* Build the 40-byte parameter block; exposed for tests. */
void cmac_build_param(const cmac_hal_t *hal, uint8_t out[CMAC_IMG_PARAM_SIZE]);

/* Stock 0xdf3fc semantics: ask for len+1 raw bytes, require the trailing
 * flag byte to be zero, copy the len data bytes.  Returns 0 on success. */
int cmac_cal_field(const cmac_hal_t *hal, uint8_t id, void *dst, uint8_t len);

/* The part of stock 0xe5eb0 that is not parameter patching: publish the two
 * queue words at shared+0x20/+0x24 and the record 0x11 flag at shared+0x00.
 * Returns 0 when the rings were published, -1 otherwise. */
int cmac_post_boot(const cmac_hal_t *hal);

#endif /* CMAC_BOOT_H */
