/*
 * cmac_boot.c - clean-room MIT loader for the DA14697 CMAC.
 * See cmac_boot.h for the recovered sequence and the evidence pointers.
 */
#include "cmac_boot.h"

#include <string.h>

static const uint8_t param_default[CMAC_IMG_PARAM_SIZE] = {
    0x00, 0x08, 0x23, 0x45, 0x67, 0x89, 0x00, 0x02,
    0x00, 0x00, 0xF4, 0x01, 0x06, 0x01, 0x06, 0x01,
    0x01, 0x00, 0xF4, 0x01, 0x08, 0xC4, 0x14, 0x00,
    0x0A, 0x00, 0x08, 0x06, 0x08, 0x11, 0x0A, 0x01,
    0x01, 0x01, 0x32, 0x3C, 0xE8, 0x03, 0x00, 0x00,
};

typedef struct {
    uint8_t off;
    uint8_t width;
    int16_t cal;        /* -1 = literal, else calibration id */
    uint32_t value;
} param_write_t;

/* Host writes recovered from stock 0xe5eb0. */
static const param_write_t param_writes[] = {
    { 0x00, 1, -1, 0x01 },
    { 0x08, 1, -1, 0x00 },
    { 0x0A, 2, CMAC_CAL_ID_0, 0 },
    { 0x0C, 2, -1, 0x0106 },
    { 0x0E, 2, -1, 0x0106 },
    { 0x10, 1, -1, 0x00 },
    { 0x12, 2, CMAC_CAL_ID_1, 0 },
    { 0x14, 1, CMAC_CAL_ID_2, 0 },
    { 0x15, 1, CMAC_CAL_ID_3, 0 },
    { 0x16, 2, CMAC_CAL_ID_4, 0 },
    { 0x18, 2, CMAC_CAL_ID_5, 0 },
    { 0x1A, 2, -1, 0x0000 },
    { 0x1C, 1, -1, 0x00 },
    { 0x1D, 1, -1, 0x0A },
    { 0x1E, 1, -1, 0x0A },
    { 0x20, 1, -1, 0x01 },
    { 0x21, 1, -1, 0x01 },
};

static void put_le(uint8_t *p, uint32_t v, unsigned width)
{
    unsigned i;

    for (i = 0; i < width; i++)
        p[i] = (uint8_t)(v >> (8 * i));
}

void cmac_build_param(const cmac_hal_t *hal, uint8_t out[CMAC_IMG_PARAM_SIZE])
{
    size_t i;

    memcpy(out, param_default, CMAC_IMG_PARAM_SIZE);
    for (i = 0; i < sizeof(param_writes) / sizeof(param_writes[0]); i++) {
        const param_write_t *w = &param_writes[i];
        uint32_t value = w->value;

        if (w->cal >= 0) {
            uint8_t tmp[2] = { 0, 0 };

            if (cmac_cal_field(hal, (uint8_t)w->cal, tmp, w->width) != 0) {
                /* Stock 0xe5fcc jumps to the store with r2 = 0x32 when
                 * record 0x07 cannot be read; other records keep the
                 * image default. */
                if (w->cal == CMAC_CAL_ID_0)
                    put_le(out + w->off, 0x32u, w->width);
                continue;
            }
            value = (uint32_t)tmp[0] | ((uint32_t)tmp[1] << 8);
        }
        put_le(out + w->off, value, w->width);
    }
}

int cmac_cal_field(const cmac_hal_t *hal, uint8_t id, void *dst, uint8_t len)
{
    uint8_t raw[CMAC_CAL_MAX + 1];

    if (hal == NULL || hal->cal_read == NULL || dst == NULL ||
        len > CMAC_CAL_MAX || len == 0)
        return -1;
    memset(raw, 0, sizeof(raw));
    if (hal->cal_read(hal->ctx, id, raw, (uint8_t)(len + 1)) != 0)
        return -1;
    /* The stock record is `data[len] | flag`; a non-zero flag means the
     * record is not committed and must not be used. */
    if (raw[len] != 0)
        return -1;
    memcpy(dst, raw, len);
    return 0;
}

int cmac_post_boot(const cmac_hal_t *hal)
{
    uint32_t info[2];
    uint8_t flag = 0;

    if (hal == NULL || hal->ring_info == NULL || hal->write32 == NULL ||
        hal->write_mem == NULL)
        return -1;
    if (hal->ring_info(hal->ctx, info) != 0)
        return -1;

    /* Stock 0xe5f0c writes the two queue words with PRIMASK set; the caller
     * is expected to run this with interrupts masked during boot. */
    hal->write32(hal->ctx, CMAC_SHARED_ADDR + CMAC_SHARED_QUEUES, info[0]);
    hal->write32(hal->ctx, CMAC_SHARED_ADDR + CMAC_SHARED_QUEUES + 4u,
                 info[1]);

    /* Record 0x11 gates the host stack; stock writes it to shared+0x00 and
     * calls 0xdf5a4(flag ^ 1). */
    if (cmac_cal_field(hal, 0x11u, &flag, 1) == 0) {
        hal->write_mem(hal->ctx, CMAC_SHARED_ADDR, &flag, 1);
        if (hal->flag_notify != NULL)
            hal->flag_notify(hal->ctx, (uint8_t)(flag ^ 1u));
    }
    return 0;
}

static int wait_ne(const cmac_hal_t *hal, uint32_t addr, uint32_t value)
{
    uint32_t i;

    for (i = 0; i < CMAC_WAIT_SPIN; i++) {
        if (hal->read32(hal->ctx, addr) != value)
            return 0;
    }
    return -2;
}

static int wait_eq(const cmac_hal_t *hal, uint32_t addr, uint32_t value)
{
    uint32_t i;

    for (i = 0; i < CMAC_WAIT_SPIN; i++) {
        if (hal->read32(hal->ctx, addr) == value)
            return 0;
    }
    return -3;
}

int cmac_boot(const cmac_hal_t *hal, const uint8_t *image, size_t len)
{
    uint8_t flag = 1;
    uint8_t param[CMAC_IMG_PARAM_SIZE];
    uint32_t v;
    uint32_t sp;
    uint32_t reset;

    if (hal == NULL || image == NULL || hal->write32 == NULL ||
        hal->read32 == NULL || hal->write_mem == NULL || hal->copy == NULL)
        return -1;
    if (len != CMAC_IMAGE_SIZE)
        return -1;

    /* Sanity: M0+ vector table of CMAC v1.0.0 (SP, Thumb reset). */
    sp = (uint32_t)image[0] | ((uint32_t)image[1] << 8) |
         ((uint32_t)image[2] << 16) | ((uint32_t)image[3] << 24);
    reset = (uint32_t)image[4] | ((uint32_t)image[5] << 8) |
            ((uint32_t)image[6] << 16) | ((uint32_t)image[7] << 24);
    if (sp != 0x200046E0u || (reset & 1u) == 0)
        return -1;

    /* 1. Release every peripheral claimed through the CMAC BUSY fields. */
    hal->write32(hal->ctx, CMAC_REG_BUSY_RESET, CMAC_BUSY_RESET_ALL);

    /* 2. Enable CMAC and RF control clocks (DIVN, divide by 1). */
    v = hal->read32(hal->ctx, CMAC_REG_CLK_RADIO);
    v = (v & ~(uint32_t)CMAC_CLK_RADIO_MASK) | CMAC_CLK_RADIO_SET;
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO, v);

    /* 3. CMI window: image at 0x20035400, end at 0x20050bff. */
    hal->write32(hal->ctx, CMAC_REG_CMI_CODE_BASE, 0x20035400u);
    hal->write32(hal->ctx, CMAC_REG_CMI_DATA_BASE, 0u);
    hal->write32(hal->ctx, CMAC_REG_CMI_SHARED_BASE, 0u);
    hal->write32(hal->ctx, CMAC_REG_CMI_END, 0x20050BFFu);

    /* 4. Copy the controller image into SYSRAM. */
    hal->copy(hal->ctx, CMAC_CODE_ALIAS, image, (uint32_t)len);

    /* 5. Mark the image parameter block as being configured. */
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, &flag, 1);

    /* 6. Release synchronous reset and wait for the CMAC startup code. */
    v = hal->read32(hal->ctx, CMAC_REG_CLK_RADIO);
    v &= ~(uint32_t)CMAC_CLK_SYNC_RESET;
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO, v);

    hal->write32(hal->ctx, CMAC_REG_CMI_DATA_BASE, 0x20035400u & 0x7FFFCu);
    if (wait_ne(hal, CMAC_REG_CMI_DATA_BASE, 0x20035400u & 0x7FFFCu) != 0)
        return -2;
    if (wait_eq(hal, CMAC_REG_CMI_SHARED_BASE, 0x20050BFFu & 0xFFFFFC00u) != 0)
        return -3;

    /* 7. Patch board calibration into the image parameter block. */
    cmac_build_param(hal, param);
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, param, sizeof(param));

    /* 8. Feed the controller PRNG with a fresh TRNG word. */
    if (hal->seed != NULL)
        hal->write32(hal->ctx, CMAC_CTRL_ADDR + 0x10, hal->seed(hal->ctx));

    /* 9. Publish CMI queues and record 0x11, then run the optional OS hook;
     * stock calls 0xe5eb0 here. */
    if (cmac_post_boot(hal) != 0)
        return -5;
    if (hal->post_boot != NULL && hal->post_boot(hal->ctx) != 0)
        return -4;

    flag = 0;
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, &flag, 1);
    return 0;
}
