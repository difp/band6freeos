/*
 * Host tests for the MIT NVMS record reader.
 *
 * Build: cc -std=c99 -O2 -Wall -Wextra -Werror nvms_record.c \
 *            nvms_record_test.c -o nvms_record_test
 * SPDX-License-Identifier: MIT
 */
#include "nvms_record.h"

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

static uint8_t g_store[0x100];
static int g_fail_offset = -1;

static int store_read(void *ctx, uint32_t offset, void *dst, size_t len)
{
    (void)ctx;
    if (g_fail_offset >= 0 && (int)offset == g_fail_offset)
        return -1;
    if (offset > sizeof(g_store) || len > sizeof(g_store) - offset)
        return -1;
    memcpy(dst, g_store + offset, len);
    return 0;
}

static void reset_store(void)
{
    memset(g_store, 0xFF, sizeof(g_store));
    g_fail_offset = -1;
}

static void put_record(uint8_t id, const uint8_t *raw, uint16_t len)
{
    const struct nvms_record_entry *e = nvms_record_find(id);

    if (e == NULL || len != e->len || e->offset + len > sizeof(g_store))
        return;
    memcpy(g_store + e->offset, raw, len);
}

static void test_map(void)
{
    static const struct nvms_record_entry expect[] = {
        { 0x01u, 0u, 0x07u, 0x00u },
        { 0x07u, 0u, 0x03u, 0x07u },
        { 0x11u, 0u, 0x02u, 0x13u },
        { 0x40u, 0u, 0x03u, 0x17u },
        { 0x41u, 0u, 0x02u, 0x1Au },
        { 0x42u, 0u, 0x02u, 0x1Cu },
        { 0x43u, 0u, 0x03u, 0x1Eu },
        { 0x44u, 0u, 0x03u, 0x21u },
        { 0x80u, 0u, 0x11u, 0x24u },
    };
    unsigned i;

    CHECK(nvms_ble_platform_count ==
          sizeof(expect) / sizeof(expect[0]));
    for (i = 0; i < nvms_ble_platform_count; i++) {
        const struct nvms_record_entry *e = &nvms_ble_platform_map[i];

        CHECK(e->id == expect[i].id);
        CHECK(e->flags == expect[i].flags);
        CHECK(e->len == expect[i].len);
        CHECK(e->offset == expect[i].offset);
    }
    CHECK(nvms_record_find(0x07u) != NULL);
    CHECK(nvms_record_find(0x08u) == NULL);
    CHECK(nvms_record_find(0x80u)->len == 0x11u);
}

static void test_read_healthy(void)
{
    struct nvms_store st = { NULL, store_read, sizeof(g_store) };
    static const uint8_t cal07[] = { 0x34, 0x12, 0x00 };
    static const uint8_t cal40[] = { 0x78, 0x56, 0x00 };
    static const uint8_t cal41[] = { 0x9A, 0x00 };
    static const uint8_t cal43[] = { 0xF0, 0xDE, 0x00 };
    static const uint8_t cal11[] = { 0x01, 0x00 };
    uint8_t out[8];
    uint16_t len = 0;

    reset_store();
    put_record(0x07u, cal07, sizeof(cal07));
    put_record(0x40u, cal40, sizeof(cal40));
    put_record(0x41u, cal41, sizeof(cal41));
    put_record(0x43u, cal43, sizeof(cal43));
    put_record(0x11u, cal11, sizeof(cal11));

    CHECK(nvms_record_read(&st, 0x07u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 3u && memcmp(out, cal07, 3) == 0);
    CHECK(nvms_record_read(&st, 0x40u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 3u && memcmp(out, cal40, 3) == 0);
    CHECK(nvms_record_read(&st, 0x41u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 2u && memcmp(out, cal41, 2) == 0);
    CHECK(nvms_record_read(&st, 0x43u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 3u && memcmp(out, cal43, 3) == 0);
    CHECK(nvms_record_read(&st, 0x11u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 2u && memcmp(out, cal11, 2) == 0);
}

static void test_missing_and_sizes(void)
{
    struct nvms_store st = { NULL, store_read, sizeof(g_store) };
    static const uint8_t cal07[] = { 0x34, 0x12, 0x00 };
    uint8_t out[8];
    uint8_t before[8];
    uint16_t len = 0;

    reset_store();
    CHECK(nvms_record_read(&st, 0x08u, out, sizeof(out), &len) ==
          NVMS_ERR_MISSING);
    CHECK(nvms_record_read(&st, 0x0Fu, out, sizeof(out), &len) ==
          NVMS_ERR_MISSING);

    put_record(0x07u, cal07, sizeof(cal07));
    memset(out, 0xA5, sizeof(out));
    memcpy(before, out, sizeof(before));
    CHECK(nvms_record_read(&st, 0x07u, out, 2, &len) == NVMS_ERR_SIZE);
    CHECK(len == 0u);
    CHECK(memcmp(out, before, sizeof(before)) == 0);
}

static void test_erased_and_flagged(void)
{
    struct nvms_store st = { NULL, store_read, sizeof(g_store) };
    uint8_t out[8];
    uint16_t len = 0;

    /* An erased partition still returns bytes; the record flag is 0xFF, so
     * the CMAC layer rejects it and keeps its defaults. */
    reset_store();
    CHECK(nvms_record_read(&st, 0x07u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 3u);
    CHECK(out[0] == 0xFF && out[1] == 0xFF && out[2] == 0xFF);

    /* A non-zero flag is equally uncommitted. */
    reset_store();
    g_store[0x07] = 0x34;
    g_store[0x08] = 0x12;
    g_store[0x09] = 0x01;
    CHECK(nvms_record_read(&st, 0x07u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 3u && out[2] == 0x01);
}

static void test_errors(void)
{
    struct nvms_store st = { NULL, store_read, sizeof(g_store) };
    static const uint8_t cal42[] = { 0xBC, 0x00 };
    uint8_t out[8];
    uint16_t len = 0;

    reset_store();
    CHECK(nvms_record_read(NULL, 0x07u, out, sizeof(out), &len) ==
          NVMS_ERR_ARG);
    CHECK(nvms_record_read(&st, 0x07u, NULL, sizeof(out), &len) ==
          NVMS_ERR_ARG);
    CHECK(nvms_record_read(&st, 0x07u, out, sizeof(out), NULL) ==
          NVMS_ERR_ARG);

    put_record(0x42u, cal42, sizeof(cal42));
    g_fail_offset = 0x1C;
    CHECK(nvms_record_read(&st, 0x42u, out, sizeof(out), &len) ==
          NVMS_ERR_IO);
    g_fail_offset = -1;

    /* A store that ends before the record is a configuration error. */
    st.size = 0x1C;
    CHECK(nvms_record_read(&st, 0x42u, out, sizeof(out), &len) ==
          NVMS_ERR_ARG);
}

static void test_large_record(void)
{
    struct nvms_store st = { NULL, store_read, sizeof(g_store) };
    uint8_t out[0x11];
    uint16_t len = 0;
    unsigned i;

    reset_store();
    for (i = 0; i < 0x11; i++)
        g_store[0x24 + i] = (uint8_t)(i + 1);
    CHECK(nvms_record_read(&st, 0x80u, out, sizeof(out), &len) == NVMS_OK);
    CHECK(len == 0x11u);
    for (i = 0; i < 0x11; i++)
        CHECK(out[i] == (uint8_t)(i + 1));
}

int main(void)
{
    test_map();
    test_read_healthy();
    test_missing_and_sizes();
    test_erased_and_flagged();
    test_errors();
    test_large_record();

    if (failures) {
        printf("%d of %d checks FAILED\n", failures, checks);
        return 1;
    }
    printf("all %d NVMS record checks passed\n", checks);
    return 0;
}
