/*
 * Post-hijack commit payload (Pp only).
 *
 * This is the older variant: it assumes the raw `Qq` image is already at
 * slot offset 0.  The full chain uses `stage.S`, which first copies the
 * image from the staging file's `FW_SRC` to offset 0.  Keep this one for
 * the case where the image is already in place (e.g. after a type-0 write).
 *
 * Runs after the `0x82` overflow.  It deliberately avoids malloc: the
 * overflow corrupts the heap above the decompressor buffer, but the NVMS
 * objects allocated at boot live below it and stay valid, and the flash APIs
 * themselves do not allocate.
 *
 *   1. 0x5512c()                     -> device of the inactive slot
 *   2. ad_nvms_open(0x13)            -> product-header device
 *   3. read the header length at +0x14
 *   4. read 0x18+len header bytes into a fixed scratch buffer
 *   5. write (slot_pointer - 0x36000000) at +6
 *   6. CRC16/XMODEM over the first len-2 bytes, store at the end
 *   7. 0x52628(dev, 0x1000, buf, len) and (dev, 0, buf, len)
 *   8. request a system reset
 *
 * The payload executes from the QSPI slot, more than 16 MB away from the DFU
 * code, so every call goes through a register (`blx`), not a direct `bl`.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o commit.o commit.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text commit.o commit.bin
 */
    .syntax unified
    .thumb
    .section .text

    .macro CALL target
    movw    r12, #(((\target) | 1) & 0xffff)
    movt    r12, #(((\target) >> 16) & 0xffff)
    blx     r12
    .endm

    .global _start
_start:
    sub     sp, #8
    mov     r0, sp
    CALL    0x5512c             @ r0 = inactive-slot device
    add     sp, #8
    mov     r4, r0

    movs    r0, #0x13
    CALL    0xe7aa0             @ product-header device
    mov     r5, r0

    sub     sp, #8
    movs    r1, #0x14
    mov     r2, sp
    movs    r3, #2
    mov     r0, r5
    CALL    0xe7abc             @ read header length
    ldrh    r6, [sp]
    add     sp, #8
    adds    r6, #0x18           @ 0x18 + config length

    movw    r7, #0x4000
    movt    r7, #0x2000         @ scratch buffer, below the heap

    mov     r0, r5
    movs    r1, #0
    mov     r2, r7
    mov     r3, r6
    CALL    0xe7abc             @ read the whole header

    sub     sp, #8
    mov     r0, r4
    movs    r1, #0
    movs    r2, #1
    mov     r3, sp
    CALL    0xe7b02             @ pointer of the inactive slot
    ldr     r0, [sp]
    add     sp, #8
    movw    r1, #0
    movt    r1, #0x3600
    subs    r0, r0, r1          @ flash offset of the inactive slot
    str     r0, [r7, #6]

    mov     r0, r7
    subs    r1, r6, #2
    CALL    0xdcd08             @ CRC16/XMODEM
    add     r1, r7, r6
    strh    r0, [r1, #-2]

    mov     r0, r5
    movw    r1, #0x1000
    mov     r2, r7
    mov     r3, r6
    CALL    0x52628             @ backup copy first
    mov     r0, r5
    movs    r1, #0
    mov     r2, r7
    mov     r3, r6
    CALL    0x52628             @ primary copy

    movw    r0, #0xed0c
    movt    r0, #0xe000
    movw    r1, #0x0004
    movt    r1, #0x05fa
    str     r1, [r0]            @ SYSRESETREQ
1:
    b       1b
