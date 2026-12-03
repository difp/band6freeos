/*
 * Minimal freestanding string routines for the C OS skeleton.  The stage-1
 * modules use memcpy/memset/memcmp; the OS is linked without libc.
 *
 * SPDX-License-Identifier: MIT
 */
#include <stddef.h>

void *memcpy(void *dst, const void *src, size_t len)
{
    unsigned char *d = dst;
    const unsigned char *s = src;
    while (len--) {
        *d++ = *s++;
    }
    return dst;
}

void *memset(void *dst, int value, size_t len)
{
    unsigned char *d = dst;
    while (len--) {
        *d++ = (unsigned char)value;
    }
    return dst;
}

int memcmp(const void *a, const void *b, size_t len)
{
    const unsigned char *pa = a;
    const unsigned char *pb = b;
    while (len--) {
        if (*pa != *pb) {
            return (int)*pa - (int)*pb;
        }
        pa++;
        pb++;
    }
    return 0;
}

void *memmove(void *dst, const void *src, size_t len)
{
    unsigned char *d = dst;
    const unsigned char *s = src;
    if (d < s) {
        while (len--) {
            *d++ = *s++;
        }
    } else if (d > s) {
        d += len;
        s += len;
        while (len--) {
            *--d = *--s;
        }
    }
    return dst;
}
