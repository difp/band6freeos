/*
 * cmi_driver_test.c - host-side tests for the clean-room CMI driver.
 *
 * These tests run on a normal PC: the shared mailbox is just memory.  They
 * exercise the exact ring rules and the vendor frame that the DA14697
 * firmware uses, so they can run in CI without the band.
 *
 * Build:
 *   cc -std=c99 -Wall -Wextra -Werror -O2 cmac_cmi.c cmi_driver_test.c -o cmi_test
 */
#include "cmac_cmi.h"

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

static cmi_mbox_t s2c;      /* CMAC -> host */
static cmi_mbox_t c2s;      /* host -> CMAC */
static cmi_t host;
static cmi_t cmac;

static int host_cb;
static int cmac_cb;

static void bump(void *arg)
{
    (*(int *)arg)++;
}

static void setup(void)
{
    memset(&s2c, 0, sizeof(s2c));
    memset(&c2s, 0, sizeof(c2s));
    /* Host owns c2s, consumes s2c.  CMAC owns s2c, consumes c2s. */
    cmi_init(&host, &c2s, &s2c);
    cmi_init(&cmac, &s2c, &c2s);
    /* Run each consumer once so it clears the peer's resync flag. */
    cmi_isr(&host);
    cmi_isr(&cmac);
    host_cb = 0;
    cmac_cb = 0;
}

static void test_frame(void)
{
    uint8_t f[64];
    uint8_t want[9] = { 0x05, 0x03, 0x0c, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };
    uint16_t a0, a1, a2, plen;
    const uint8_t *payload;
    size_t n;

    n = cmi_pack(0x0C03, 0, 0, NULL, 0, f, sizeof(f));
    CHECK(n == 9);
    CHECK(memcmp(f, want, 9) == 0);
    CHECK(cmi_unpack(f, n, &a0, &a1, &a2, &payload, &plen) == 0);
    CHECK(a0 == 0x0C03 && a1 == 0 && a2 == 0 && plen == 0);

    n = cmi_pack(0x0C13, 1, 0, (const uint8_t *)"Mi Band", 7, f, sizeof(f));
    CHECK(n == 16);
    CHECK(cmi_frame_len(f) == 16);
    CHECK(cmi_unpack(f, n, &a0, &a1, &a2, &payload, &plen) == 0);
    CHECK(a0 == 0x0C13 && a1 == 1 && a2 == 0 && plen == 7);
    CHECK(memcmp(payload, "Mi Band", 7) == 0);

    /* A vendor opcode and a longer payload. */
    n = cmi_pack(0xFC17, 0, 0x2020, (const uint8_t *)"abcd", 4, f, sizeof(f));
    CHECK(n == 13);
    CHECK(cmi_unpack(f, n, &a0, &a1, &a2, &payload, &plen) == 0);
    CHECK(a0 == 0xFC17 && a2 == 0x2020 && plen == 4);

    /* H:4 must be rejected: this firmware is not raw H:4. */
    f[0] = 0x01;
    CHECK(cmi_unpack(f, n, NULL, NULL, NULL, NULL, NULL) == -1);

    /* Truncated / oversized frames are rejected. */
    CHECK(cmi_unpack(f, 8, NULL, NULL, NULL, NULL, NULL) == -1);
    n = cmi_pack(0x0C03, 0, 0, NULL, 0, f, sizeof(f));
    CHECK(cmi_unpack(f, n - 1, NULL, NULL, NULL, NULL, NULL) == -1);
}

static void test_one_frame(void)
{
    uint8_t f[16];
    uint8_t got[16];
    size_t n;

    setup();
    CHECK(cmi_ready(&host));
    CHECK(cmi_ready(&cmac));

    n = cmi_pack(0x0C03, 0, 0, NULL, 0, f, sizeof(f));
    CHECK(cmi_write(&host, f, (uint16_t)n, bump, &host_cb) == 1);
    CHECK(host_cb == 1);

    cmi_arm_read(&cmac, got, (uint16_t)n, bump, &cmac_cb);
    CHECK(cmac_cb == 1);
    CHECK(memcmp(got, f, n) == 0);
}

static void test_fragmented_read(void)
{
    uint8_t all[9] = { 0x05, 0x03, 0x0c, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };
    uint8_t got[9];

    setup();
    CHECK(cmi_write(&host, all, 4, NULL, NULL) == 1);
    cmi_arm_read(&cmac, got, 9, bump, &cmac_cb);
    CHECK(cmac_cb == 0);
    CHECK(cmi_write(&host, all + 4, 5, NULL, NULL) == 1);
    cmi_isr(&cmac);
    CHECK(cmac_cb == 1);
    CHECK(memcmp(got, all, 9) == 0);
}

static void test_wrap(void)
{
    uint8_t src[200];
    uint8_t dst[200];
    int i;

    setup();
    for (i = 0; i < 200; i++)
        src[i] = (uint8_t)i;

    c2s.wr = 400;
    c2s.rd = 400;
    CHECK(cmi_write(&host, src, 200, NULL, NULL) == 1);
    CHECK(c2s.wr == 96);

    cmi_arm_read(&cmac, dst, 200, NULL, NULL);
    CHECK(memcmp(dst, src, 200) == 0);
    CHECK(c2s.rd == 96);
}

static void test_capacity_and_defer(void)
{
    static uint8_t big[600];
    uint8_t one = 0;

    setup();
    memset(big, 0xAA, sizeof(big));

    CHECK(cmi_write(&host, big, 503, NULL, NULL) == 1);
    CHECK(cmi_write(&host, big, 1, NULL, NULL) == 0);
    CHECK((c2s.flags & CMI_FLAG_TX_PENDING) != 0);

    cmi_arm_read(&cmac, big, 503, NULL, NULL);
    CHECK(c2s.rd == c2s.wr);

    cmi_isr(&host);
    CHECK((c2s.flags & CMI_FLAG_TX_PENDING) == 0);

    cmi_arm_read(&cmac, &one, 1, NULL, NULL);
    CHECK(one == 0xAA);

    /* Bounds: a single write can never fill the whole ring. */
    CHECK(cmi_write(&host, big, 504, NULL, NULL) == -1);
    CHECK(cmi_write(&host, NULL, 1, NULL, NULL) == -1);
}

static void test_resync(void)
{
    uint8_t two[2];

    setup();
    CHECK(cmi_write(&host, (const uint8_t *)"abcdef", 6, NULL, NULL) == 1);
    cmi_arm_read(&cmac, two, 2, NULL, NULL);
    CHECK(c2s.rd == 2);

    c2s.flags |= CMI_FLAG_RESYNC;
    cmi_isr(&cmac);
    CHECK(c2s.rd == c2s.wr);
    CHECK((c2s.flags & CMI_FLAG_RESYNC) == 0);
}

static void test_stream_of_frames(void)
{
    uint8_t stream[64];
    uint8_t out[64];
    size_t total = 0;
    size_t off;
    size_t got;
    int frames = 0;
    int i;

    setup();
    for (i = 0; i < 3; i++) {
        size_t n = cmi_pack((uint16_t)(0x0C03 + i), 0, 0, NULL, 0,
                            stream + total, sizeof(stream) - total);
        CHECK(n == 9);
        total += n;
    }
    CHECK(total == 27);
    CHECK(cmi_write(&host, stream, (uint16_t)total, NULL, NULL) == 1);

    got = 0;
    while (got < total) {
        cmi_arm_read(&cmac, out + got, 3, NULL, NULL);
        got += 3;
    }
    CHECK(got == total);
    CHECK(memcmp(out, stream, total) == 0);

    off = 0;
    while (off < total) {
        size_t fl = cmi_frame_len(out + off);
        CHECK(fl > 0);
        CHECK(off + fl <= total);
        if (fl == 0 || off + fl > total)
            break;
        off += fl;
        frames++;
    }
    CHECK(frames == 3);
    CHECK(off == total);
}

int main(void)
{
    test_frame();
    test_one_frame();
    test_fragmented_read();
    test_wrap();
    test_capacity_and_defer();
    test_resync();
    test_stream_of_frames();

    if (failures != 0) {
        printf("%d of %d checks FAILED\n", failures, checks);
        return 1;
    }
    printf("all %d CMI driver checks passed\n", checks);
    return 0;
}
