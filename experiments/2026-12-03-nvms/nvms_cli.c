/*
 * nvms_cli - read one record from a partition image with the MIT reader.
 *
 *   nvms_cli <image> <id>
 *
 * Prints "OK <len> <hex bytes>" or "ERR <code>".  Used by
 * test_stock_nvms.py to compare the MIT reader with the stock 0xdf3fc /
 * 0xe8680 code under Unicorn.  MIT, no hardware.
 */
#include "nvms_record.h"

#include <stdio.h>
#include <stdlib.h>

static int file_read(void *ctx, uint32_t offset, void *dst, size_t len)
{
    FILE *f = ctx;

    if (fseek(f, (long)offset, SEEK_SET) != 0)
        return -1;
    return fread(dst, 1, len, f) == len ? 0 : -1;
}

int main(int argc, char **argv)
{
    struct nvms_store store;
    unsigned long id;
    uint8_t buf[64];
    uint16_t len = 0;
    FILE *f;
    int rc;

    if (argc != 3) {
        fprintf(stderr, "usage: %s <image> <id>\n", argv[0]);
        return 2;
    }
    id = strtoul(argv[2], NULL, 0);
    if (id > 0xFFu) {
        fprintf(stderr, "id out of range\n");
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (f == NULL) {
        perror(argv[1]);
        return 2;
    }
    store.ctx = f;
    store.read = file_read;
    store.size = NVMS_BLE_PLATFORM_SIZE;

    rc = nvms_record_read(&store, (uint8_t)id, buf, sizeof(buf), &len);
    fclose(f);
    if (rc != NVMS_OK) {
        printf("ERR %d\n", rc);
        return 0;
    }
    printf("OK %u ", (unsigned)len);
    for (unsigned i = 0; i < len; i++)
        printf("%02x", buf[i]);
    printf("\n");
    return 0;
}
