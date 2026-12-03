/*
 * cmac_boot.c - clean-room MIT loader for the DA14697 CMAC.
 * See cmac_boot.h for the recovered sequence and the evidence pointers.
 */
#include "cmac_boot.h"

#include <string.h>

/* Hardware settling delays.  The offline rehearsal runs the same source on
 * an instruction budget, where wall-clock spins only burn the budget. */
#ifdef OS_MODEL
#define CMAC_SPIN(n) do { } while (0)
#else
#define CMAC_SPIN(n) \
    do { for (volatile uint32_t d_ = 0; d_ < (n); d_++) ; } while (0)
#endif

#ifdef OS_RAM_BOOT
/* RAM-rehearsal breadcrumbs in the DA1469x retained 4 KiB.  A failed boot
 * ends in SYSRESETREQ, which wipes SRAM except 0x2007F000..0x20080000, so
 * these words are readable after the stock firmware returns. */
#define CMAC_MARK(off, val) \
    (*(volatile uint32_t *)(uintptr_t)(0x2007F000u + (off)) = \
        (uint32_t)(val))
#else
#define CMAC_MARK(off, val) do { } while (0)
#endif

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

    CMAC_MARK(0x7C, 0x434D0000u);

    /* Sanity: M0+ vector table of CMAC v1.0.0 (SP, Thumb reset). */
    sp = (uint32_t)image[0] | ((uint32_t)image[1] << 8) |
         ((uint32_t)image[2] << 16) | ((uint32_t)image[3] << 24);
    reset = (uint32_t)image[4] | ((uint32_t)image[5] << 8) |
            ((uint32_t)image[6] << 16) | ((uint32_t)image[7] << 24);
    if (sp != 0x200046E0u || (reset & 1u) == 0) {
        CMAC_MARK(0x7C, 0x434DFFF1u);
        return -1;
    }

#ifdef OS_RAM_BOOT
    /* The stock host parks the CMAC so hard that neither clock gating nor a
     * clocked SYNCH_RESET restarts it.  Drop and re-raise the radio LDO so
     * the controller core sees a power-on reset; its code/data SRAM is on
     * LDO_CORE and keeps the image we are about to reload. */
    v = hal->read32(hal->ctx, 0x500000F0u);          /* POWER_CTRL */
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO, 0u);
    hal->write32(hal->ctx, 0x500000F0u, v & ~0x80u);
    CMAC_SPIN(2000000u);
    hal->write32(hal->ctx, 0x500000F0u, v | 0x80u);
    CMAC_SPIN(2000000u);
    CMAC_MARK(0x1CC, hal->read32(hal->ctx, 0x500000F0u));

    /* A CMAC left by the stock host may be parked in PDC sleep.  Arm the
     * MAC_TIMER -> CMAC entry and raise it before touching clock or reset,
     * so the core is awake and clocked when the reset is asserted. */
    for (uint32_t i = 0; i < 16u; i++) {
        uint32_t e = hal->read32(hal->ctx, 0x50000200u + 4u * i);
        if ((e & 0x101Au) == 0x101Au) {
            hal->write32(hal->ctx, 0x50000200u + 4u * i, e | 0x80u);
            hal->write32(hal->ctx, 0x50000294u, i);
            CMAC_MARK(0x1C0, i | 0x50440000u);
            break;
        }
    }
    CMAC_SPIN(200000u);
#endif

    /* 1. Release every peripheral claimed through the CMAC BUSY fields. */
    CMAC_MARK(0x1B4, hal->read32(hal->ctx, CMAC_REG_CLK_RADIO));
    CMAC_MARK(0x80, 0x434D0001u);
    hal->write32(hal->ctx, CMAC_REG_BUSY_RESET, CMAC_BUSY_RESET_ALL);
    CMAC_MARK(0x84, 0x434D0002u);

    /* 2. Enable CMAC and RF control clocks (DIVN, divide by 1) and hold the
     * controller in synchronous reset.  A cold boot leaves the reset bit set
     * already, but a warm handoff from the stock application does not: the
     * CMAC is still running, and only a real reset makes its startup code
     * re-run the DATA_BASE/SHARED_BASE handshake below. */
#ifdef OS_RAM_BOOT
    /* Assert the synchronous reset while the clock is running.  Cutting the
     * clock of a live core can leave it unable to see the reset edge. */
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO,
                 CMAC_CLK_RADIO_SET | CMAC_CLK_SYNC_RESET);
    v = hal->read32(hal->ctx, 0x500000F0u);          /* POWER_CTRL */
    hal->write32(hal->ctx, 0x500000F0u, v | 0x80u);  /* LDO_RADIO_ENABLE */
    CMAC_SPIN(200000u);
    CMAC_MARK(0x1C4, hal->read32(hal->ctx, CMAC_REG_CLK_RADIO));
    v = (hal->read32(hal->ctx, CMAC_REG_CLK_RADIO) &
         ~(uint32_t)CMAC_CLK_RADIO_MASK) | CMAC_CLK_RADIO_SET |
        CMAC_CLK_SYNC_RESET;
#else
    v = hal->read32(hal->ctx, CMAC_REG_CLK_RADIO);
    v = (v & ~(uint32_t)CMAC_CLK_RADIO_MASK) | CMAC_CLK_RADIO_SET |
        CMAC_CLK_SYNC_RESET;
#endif
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO, v);
    CMAC_MARK(0x88, 0x434D0003u);
    CMAC_MARK(0x1C8, v);
    CMAC_MARK(0x180, hal->read32(hal->ctx, CMAC_REG_CLK_RADIO));

    /* 3. CMI window: image at 0x20035400, end at 0x20050bff. */
    hal->write32(hal->ctx, CMAC_REG_CMI_CODE_BASE, 0x20035400u);
    hal->write32(hal->ctx, CMAC_REG_CMI_DATA_BASE, 0u);
    hal->write32(hal->ctx, CMAC_REG_CMI_SHARED_BASE, 0u);
    hal->write32(hal->ctx, CMAC_REG_CMI_END, 0x20050BFFu);
    CMAC_MARK(0x8C, 0x434D0004u);
    CMAC_MARK(0x184, hal->read32(hal->ctx, CMAC_REG_CMI_CODE_BASE));
    CMAC_MARK(0x188, hal->read32(hal->ctx, CMAC_REG_CMI_DATA_BASE));
    CMAC_MARK(0x18C, hal->read32(hal->ctx, CMAC_REG_CMI_SHARED_BASE));
    CMAC_MARK(0x190, hal->read32(hal->ctx, CMAC_REG_CMI_END));

    /* 4. Copy the controller image into SYSRAM. */
    hal->copy(hal->ctx, CMAC_CODE_ALIAS, image, (uint32_t)len);
    CMAC_MARK(0x90, 0x434D0005u);

    /* 5. Mark the image parameter block as being configured.  The blob ships
     * with the two publication-table counters at 0x1a/0x1b/0x1c set to 6/8;
     * the controller faults when they are not below their limits, so clear
     * them before the startup code reads the block (the stock host does the
     * same before releasing reset). */
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, &flag, 1);
    {
        static const uint8_t zero_counters[3] = { 0u, 0u, 0u };
        hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR + 0x1Au,
                       zero_counters, sizeof(zero_counters));
    }
    CMAC_MARK(0x94, 0x434D0006u);

#ifdef OS_RAM_BOOT
    /* Probe: the CMAC logical .data/.bss window (0x20000000..) is mapped to
     * physical CMI_DATA_BASE + offset, i.e. 0x2004b908.. Start of .data and
     * a spot just below __bss_end (0x20003c8c) are overwritten by the
     * startup's copy/clear.  If the sentinels survive, the core never ran. */
    hal->write32(hal->ctx, 0x2004B908u, 0xDEADBEEFu);
    hal->write32(hal->ctx, 0x2004E908u, 0xDEADBEEFu);
    hal->write32(hal->ctx, 0x2004F588u, 0xDEADBEEFu);
#endif

    /* 6. Release synchronous reset and wait for the CMAC startup code. */
#ifdef OS_RAM_BOOT
    /* Keep the wake entry pending across the release so a parked core is
     * still clocked when the reset edge arrives. */
    for (uint32_t i = 0; i < 16u; i++) {
        uint32_t e = hal->read32(hal->ctx, 0x50000200u + 4u * i);
        if ((e & 0x101Au) == 0x101Au) {
            hal->write32(hal->ctx, 0x50000294u, i);
            break;
        }
    }
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO,
                 CMAC_CLK_RADIO_SET | CMAC_CLK_SYNC_RESET);
    CMAC_SPIN(200000u);
    CMAC_MARK(0x1E0, hal->read32(hal->ctx, 0x50000284u));
    CMAC_MARK(0x1E4, hal->read32(hal->ctx, 0x50000290u));
    v = hal->read32(hal->ctx, CMAC_REG_CLK_RADIO) &
        ~(uint32_t)CMAC_CLK_SYNC_RESET;
#else
    v = hal->read32(hal->ctx, CMAC_REG_CLK_RADIO);
    v &= ~(uint32_t)CMAC_CLK_SYNC_RESET;
#endif
    hal->write32(hal->ctx, CMAC_REG_CLK_RADIO, v);
    CMAC_MARK(0x98, 0x434D0007u);
    CMAC_MARK(0x194, hal->read32(hal->ctx, CMAC_REG_CLK_RADIO));
    CMAC_MARK(0x198,
              (uint32_t)image[0] | ((uint32_t)image[1] << 8) |
              ((uint32_t)image[2] << 16) | ((uint32_t)image[3] << 24));
    CMAC_MARK(0x19C,
              (uint32_t)image[4] | ((uint32_t)image[5] << 8) |
              ((uint32_t)image[6] << 16) | ((uint32_t)image[7] << 24));
    CMAC_MARK(0x1A0, hal->read32(hal->ctx, 0x500000F0u)); /* POWER_CTRL */
    CMAC_MARK(0x1A4, hal->read32(hal->ctx, 0x50000028u)); /* SYS_STAT */
    CMAC_MARK(0x1A8, hal->read32(hal->ctx, 0x50040308u)); /* GPREG_DEBUG */

    hal->write32(hal->ctx, CMAC_REG_CMI_DATA_BASE, 0x20035400u & 0x7FFFCu);
    CMAC_MARK(0x9C, 0x434D0008u);
    {
        int timed_out =
            wait_ne(hal, CMAC_REG_CMI_DATA_BASE, 0x20035400u & 0x7FFFCu);
#ifdef OS_RAM_BOOT
        if (timed_out != 0) {
            /* Rehearsal: the warm controller may be parked in a PDC sleep
             * state.  Find the CMAC PDC entry the stock loader uses and
             * raise it, then wait once more. */
            for (uint32_t i = 0; i < 16u; i++) {
                uint32_t e =
                    hal->read32(hal->ctx, 0x50000200u + 4u * i);
                if ((e & 0x101Au) == 0x101Au) {
                    CMAC_MARK(0x1B8, i | 0x50440000u);
                    hal->write32(hal->ctx, 0x50000294u, i);
                    CMAC_SPIN(20000u);
                    break;
                }
            }
            timed_out = wait_ne(hal, CMAC_REG_CMI_DATA_BASE,
                                0x20035400u & 0x7FFFCu);
            CMAC_MARK(0x1BC, timed_out == 0 ? 0x50440001u
                                            : 0x50440000u);
        }
#endif
        if (timed_out != 0) {
            CMAC_MARK(0x1AC, hal->read32(hal->ctx, CMAC_REG_CMI_DATA_BASE));
            CMAC_MARK(0x1B0, hal->read32(hal->ctx, CMAC_REG_CMI_SHARED_BASE));
            CMAC_MARK(0xA0, 0x434DFFF2u);
            return -2;
        }
    }
    CMAC_MARK(0xA4, 0x434D0009u);
    if (wait_eq(hal, CMAC_REG_CMI_SHARED_BASE, 0x20050BFFu & 0xFFFFFC00u) != 0) {
        CMAC_MARK(0xA8, 0x434DFFF3u);
        return -3;
    }
    CMAC_MARK(0xAC, 0x434D000Au);

    /* 7. Patch board calibration into the image parameter block. */
    cmac_build_param(hal, param);
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, param, sizeof(param));
    CMAC_MARK(0xB0, 0x434D000Bu);

    /* 8. Feed the controller PRNG with a fresh TRNG word. */
    if (hal->seed != NULL)
        hal->write32(hal->ctx, CMAC_CTRL_ADDR + 0x10, hal->seed(hal->ctx));
    CMAC_MARK(0xB4, 0x434D000Cu);

    /* 9. Publish CMI queues and record 0x11, then run the optional OS hook;
     * stock calls 0xe5eb0 here. */
    if (cmac_post_boot(hal) != 0) {
        CMAC_MARK(0xB8, 0x434DFFF5u);
        return -5;
    }
    if (hal->post_boot != NULL && hal->post_boot(hal->ctx) != 0) {
        CMAC_MARK(0xBC, 0x434DFFF4u);
        return -4;
    }

    CMAC_MARK(0xC0, 0x434D000Du);
    flag = 0;
    hal->write_mem(hal->ctx, CMAC_IMG_PARAM_ADDR, &flag, 1);
    CMAC_MARK(0xC4, 0x434D000Eu);
    return 0;
}
