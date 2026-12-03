/*
 * cmac_boot_test.c - host tests for the clean-room CMAC loader.
 *
 * Build:
 *   cc -std=c99 -Wall -Wextra -Werror -O2 \
 *      cmac_boot.c cmac_boot_test.c -o cmac_boot_test
 */
#include "cmac_boot.h"

#include <stdio.h>
#include <string.h>

static int checks;
static int failures;

#define CHECK(cond)                                                          \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            failures++;                                                      \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);           \
        }                                                                    \
    } while (0)

typedef struct {
    uint32_t clk_radio;
    int sync_asserted;
    uint32_t data_base;
    uint32_t shared_base;
    uint32_t ctrl_seed;
    int data_base_reads;
    int data_base_stuck;
    int post_calls;
    int post_fail;
    uint8_t *image;          /* window for 0x00835400 */
    uint8_t shared[0x40];    /* window for 0x00850400 */
    int notify_calls;
    uint8_t notified;
} fake_t;

static uint8_t cal11_value = 1;
static uint8_t cal11_flag;
static int cal11_fail;
static uint8_t cal_bad_flag;
static int cal_short;
static int ring_fail;

static void f_write32(void *ctx, uint32_t addr, uint32_t val)
{
    fake_t *f = ctx;

    switch (addr) {
    case CMAC_REG_CLK_RADIO:
        if (val & CMAC_CLK_SYNC_RESET)
            f->sync_asserted = 1;
        f->clk_radio = val;
        break;
    case CMAC_REG_CMI_DATA_BASE:
        f->data_base = val;
        break;
    case CMAC_REG_CMI_SHARED_BASE:
        f->shared_base = val;
        break;
    default:
        if (addr == CMAC_CTRL_ADDR + 0x10) {
            f->ctrl_seed = val;
        } else if (addr >= CMAC_SHARED_ADDR &&
                   addr + 4 <= CMAC_SHARED_ADDR + sizeof(f->shared)) {
            memcpy(f->shared + (addr - CMAC_SHARED_ADDR), &val, 4);
        }
        break;
    }
}

static uint32_t f_read32(void *ctx, uint32_t addr)
{
    fake_t *f = ctx;

    switch (addr) {
    case CMAC_REG_CLK_RADIO:
        return f->clk_radio;
    case CMAC_REG_CMI_DATA_BASE:
        if (f->data_base_stuck)
            return 0x20035400u & 0x7FFFCu;
        return (f->data_base_reads++ == 0) ? (0x20035400u & 0x7FFFCu)
                                           : (CMAC_CODE_BASE + 0x16508u);
    case CMAC_REG_CMI_SHARED_BASE:
        return 0x20050BFFu & 0xFFFFFC00u;
    default:
        return 0;
    }
}

static void f_write_mem(void *ctx, uint32_t addr, const void *src, uint32_t len)
{
    fake_t *f = ctx;

    if (addr >= CMAC_CODE_BASE && addr + len <= CMAC_CODE_BASE + CMAC_IMAGE_SIZE)
        memcpy(f->image + (addr - CMAC_CODE_BASE), src, len);
    else if (addr >= CMAC_SHARED_ADDR &&
             addr + len <= CMAC_SHARED_ADDR + sizeof(f->shared))
        memcpy(f->shared + (addr - CMAC_SHARED_ADDR), src, len);
}

static void f_copy(void *ctx, uint32_t dst, const void *src, uint32_t len)
{
    fake_t *f = ctx;

    if (dst == CMAC_CODE_ALIAS)
        memcpy(f->image, src, len);
}

/* Records requested by cmac_build_param, in call order. */
static uint8_t cal_seen[16];
static int cal_count;
static int cal_fail_07;

/* Raw record layout mirrors stock 0xdf3fc: `data[len-1] | flag`. */
static int f_cal(void *ctx, uint8_t id, void *dst, uint8_t len)
{
    static const struct { uint8_t id; uint16_t value; } cal[] = {
        { 0x07, 0x1234 }, { 0x40, 0x5678 }, { 0x41, 0x009A },
        { 0x42, 0x00BC }, { 0x43, 0xDEF0 }, { 0x44, 0x1122 },
    };
    uint8_t raw[CMAC_CAL_MAX + 1];
    size_t i;
    (void)ctx;

    if (cal_count < (int)(sizeof(cal_seen) / sizeof(cal_seen[0])))
        cal_seen[cal_count++] = id;
    if (cal_short)
        return -1;
    if (cal_fail_07 && id == 0x07)
        return -1;                  /* stock falls back to 0x32 */
    if (len == 0 || len > CMAC_CAL_MAX + 1)
        return -1;

    memset(raw, 0, sizeof(raw));
    if (id == 0x11) {
        if (cal11_fail)
            return -1;
        raw[0] = cal11_value;
        raw[len - 1] = cal11_flag;
        memcpy(dst, raw, len);
        return 0;
    }
    for (i = 0; i < sizeof(cal) / sizeof(cal[0]); i++) {
        if (cal[i].id == id) {
            raw[0] = (uint8_t)cal[i].value;
            raw[1] = (uint8_t)(cal[i].value >> 8);
            raw[len - 1] = cal_bad_flag;
            memcpy(dst, raw, len);
            return 0;
        }
    }
    return -1;
}

static int f_ring(void *ctx, uint32_t info[2])
{
    (void)ctx;
    if (ring_fail)
        return -1;
    info[0] = 0x0084FFE8u;          /* CMAC -> host */
    info[1] = 0x008501E8u;          /* host -> CMAC */
    return 0;
}

static void f_notify(void *ctx, uint8_t value)
{
    fake_t *f = ctx;

    f->notify_calls++;
    f->notified = value;
}

static uint32_t f_seed(void *ctx)
{
    (void)ctx;
    return 0xDEADBEEFu;
}

static int f_post(void *ctx)
{
    fake_t *f = ctx;

    f->post_calls++;
    return f->post_fail ? -1 : 0;
}

static void set_vector(uint8_t *img)
{
    /* SP = 0x200046e0, reset = 0x12639 (CMAC v1.0.0). */
    static const uint8_t vec[8] = { 0xE0, 0x46, 0x00, 0x20,
                                    0x39, 0x26, 0x01, 0x00 };
    memcpy(img, vec, sizeof(vec));
}

static void setup(fake_t *f, cmac_hal_t *hal, uint8_t *image, uint8_t *sram)
{
    memset(f, 0, sizeof(*f));
    cal_count = 0;
    memset(sram, 0, CMAC_IMAGE_SIZE);
    memset(image, 0, CMAC_IMAGE_SIZE);
    set_vector(image);
    f->image = sram;

    hal->ctx = f;
    hal->write32 = f_write32;
    hal->read32 = f_read32;
    hal->write_mem = f_write_mem;
    hal->copy = f_copy;
    hal->cal_read = f_cal;
    hal->seed = f_seed;
    hal->ring_info = f_ring;
    hal->flag_notify = f_notify;
    hal->post_boot = f_post;
}

static void test_boot(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];
    const uint8_t *p;

    setup(&f, &hal, image, sram);
    CHECK(cmac_boot(&hal, image, sizeof(image)) == 0);

    CHECK(f.sync_asserted);
    CHECK(f.clk_radio & 0x04);
    CHECK(f.clk_radio & 0x20);
    CHECK((f.clk_radio & 0x10) == 0);
    CHECK((f.clk_radio & 0x0B) == 0);
    CHECK(f.ctrl_seed == 0xDEADBEEFu);
    CHECK(f.post_calls == 1);

    p = sram + CMAC_IMG_PARAM_OFF;
    CHECK(p[0x00] == 0x00);            /* flag cleared last */
    CHECK(p[0x0A] == 0x34 && p[0x0B] == 0x12);
    CHECK(p[0x0C] == 0x06 && p[0x0D] == 0x01);
    CHECK(p[0x12] == 0x78 && p[0x13] == 0x56);
    CHECK(p[0x14] == 0x9A);
    CHECK(p[0x15] == 0xBC);
    CHECK(p[0x16] == 0xF0 && p[0x17] == 0xDE);
    CHECK(p[0x18] == 0x22 && p[0x19] == 0x11);
    CHECK(p[0x1D] == 0x0A && p[0x1E] == 0x0A);
    CHECK(p[0x20] == 0x01 && p[0x21] == 0x01);

    CHECK(f.shared[0] == 1);           /* record 0x11 */
    CHECK(f.shared[0x20] == 0xE8 && f.shared[0x21] == 0xFF &&
          f.shared[0x22] == 0x84 && f.shared[0x23] == 0x00);
    CHECK(f.shared[0x24] == 0xE8 && f.shared[0x25] == 0x01 &&
          f.shared[0x26] == 0x85 && f.shared[0x27] == 0x00);
    CHECK(f.notify_calls == 1 && f.notified == 0);
}

static void test_cal_semantics(void)
{
    fake_t f;
    cmac_hal_t hal;
    uint8_t out[2];
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    CHECK(cmac_cal_field(&hal, 0x07, out, 2) == 0);
    CHECK(out[0] == 0x34 && out[1] == 0x12);

    cal_bad_flag = 1;
    CHECK(cmac_cal_field(&hal, 0x07, out, 2) == -1);
    cal_bad_flag = 0;

    cal_short = 1;
    CHECK(cmac_cal_field(&hal, 0x07, out, 2) == -1);
    cal_short = 0;

    CHECK(cmac_cal_field(&hal, 0x99, out, 2) == -1);
    CHECK(cmac_cal_field(&hal, 0x07, out, CMAC_CAL_MAX + 1) == -1);
    CHECK(cmac_cal_field(NULL, 0x07, out, 2) == -1);
}

static void test_post_boot(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    memset(f.shared, 0xAA, sizeof(f.shared));
    CHECK(cmac_post_boot(&hal) == 0);
    CHECK(f.shared[0] == 1);
    CHECK(f.shared[0x20] == 0xE8 && f.shared[0x24] == 0xE8);
    CHECK(f.notify_calls == 1 && f.notified == 0);

    /* Missing record 0x11: leave the shared flag alone and do not notify. */
    setup(&f, &hal, image, sram);
    memset(f.shared, 0xAA, sizeof(f.shared));
    cal11_fail = 1;
    CHECK(cmac_post_boot(&hal) == 0);
    CHECK(f.shared[0] == 0xAA);
    CHECK(f.notify_calls == 0);
    cal11_fail = 0;

    /* Uncommitted record 0x11 must not be published either. */
    setup(&f, &hal, image, sram);
    memset(f.shared, 0xAA, sizeof(f.shared));
    cal11_flag = 1;
    CHECK(cmac_post_boot(&hal) == 0);
    CHECK(f.shared[0] == 0xAA);
    CHECK(f.notify_calls == 0);
    cal11_flag = 0;

    /* Flag 0 still publishes and notifies with the inverse. */
    setup(&f, &hal, image, sram);
    cal11_value = 0;
    CHECK(cmac_post_boot(&hal) == 0);
    CHECK(f.shared[0] == 0);
    CHECK(f.notify_calls == 1 && f.notified == 1);
    cal11_value = 1;

    /* Missing ring info is a hard boot failure, like a dead CMI window. */
    setup(&f, &hal, image, sram);
    ring_fail = 1;
    CHECK(cmac_post_boot(&hal) == -1);
    CHECK(cmac_boot(&hal, image, sizeof(image)) == -5);
    ring_fail = 0;
}

static void test_rejects(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    CHECK(cmac_boot(&hal, image, sizeof(image) - 1) == -1);
    CHECK(cmac_boot(NULL, image, sizeof(image)) == -1);

    setup(&f, &hal, image, sram);
    image[4] = 0x38;                   /* clear Thumb bit */
    CHECK(cmac_boot(&hal, image, sizeof(image)) == -1);
}

static void test_timeout(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    f.data_base_stuck = 1;
    CHECK(cmac_boot(&hal, image, sizeof(image)) == -2);
}

static void test_post_failure(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    f.post_fail = 1;
    CHECK(cmac_boot(&hal, image, sizeof(image)) == -4);
}

/* The six record ids must be the ones the stock host asks for at
 * payload 0xe5f1a..0xe5fc4; a wrong id silently reads another field. */
static void test_cal_ids(void)
{
    fake_t f;
    cmac_hal_t hal;
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];
    static const uint8_t want[] = { CMAC_CAL_ID_0, CMAC_CAL_ID_1,
                                    CMAC_CAL_ID_2, CMAC_CAL_ID_3,
                                    CMAC_CAL_ID_4, CMAC_CAL_ID_5 };
    size_t i;
    int hit;

    setup(&f, &hal, image, sram);
    CHECK(cmac_boot(&hal, image, sizeof(image)) == 0);
    /* six calibration records plus the 0x11 host-stack flag */
    CHECK(cal_count == (int)sizeof(want) + 1);
    CHECK(cal_seen[cal_count - 1] == 0x11);

    for (i = 0; i < sizeof(want); i++) {
        hit = 0;
        for (int k = 0; k < cal_count; k++)
            if (cal_seen[k] == want[i])
                hit++;
        CHECK(hit == 1);
    }
    CHECK(CMAC_CAL_ID_0 == 0x07);
}

/* Missing record 0x07 must become 0x32 in +0x0a, like stock 0xe5fcc. */
static void test_cal_fallback(void)
{
    fake_t f;
    cmac_hal_t hal;
    uint8_t p[CMAC_IMG_PARAM_SIZE];
    static uint8_t image[CMAC_IMAGE_SIZE];
    static uint8_t sram[CMAC_IMAGE_SIZE];

    setup(&f, &hal, image, sram);
    cal_fail_07 = 1;
    cmac_build_param(&hal, p);
    cal_fail_07 = 0;

    CHECK(p[0x0A] == 0x32 && p[0x0B] == 0x00);
    CHECK(p[0x12] == 0x78 && p[0x13] == 0x56);
}

static void test_default_param(void)
{
    uint8_t p[CMAC_IMG_PARAM_SIZE];

    cmac_build_param(NULL, p);
    /* No store: record 0x07 is unreadable, so stock writes 0x32. */
    CHECK(p[0x0A] == 0x32 && p[0x0B] == 0x00);
    CHECK(p[0x12] == 0xF4 && p[0x13] == 0x01);
    CHECK(p[0x14] == 0x08 && p[0x15] == 0xC4);
    CHECK(p[0x16] == 0x14 && p[0x17] == 0x00);
    CHECK(p[0x18] == 0x0A && p[0x19] == 0x00);
    CHECK(p[0x1D] == 0x0A && p[0x1E] == 0x0A);
}

int main(void)
{
    test_boot();
    test_rejects();
    test_timeout();
    test_post_failure();
    test_cal_ids();
    test_cal_semantics();
    test_post_boot();
    test_cal_fallback();
    test_default_param();

    if (failures != 0) {
        printf("%d of %d checks FAILED\n", failures, checks);
        return 1;
    }
    printf("all %d CMAC boot checks passed\n", checks);
    return 0;
}
