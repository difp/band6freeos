/*
 * Post-hijack staging payload.
 *
 * Why this exists: the `0x82` decompressor reads its input from the inactive
 * firmware slot but writes the *decompressed* output to NVMS partition 8
 * ("res part"), not back to the slot.  `D3` therefore leaves the staging
 * *stream* (9-byte headers + payloads) at slot offset 0, which is not a
 * bootable image.  This payload copies the raw `Qq` image that the staging
 * file carries at `FW_SRC` down to slot offset 0, then patches `Pp`.
 *
 * Layout inside the compressed overflow block (`stage82.py --mode bss-ram`,
 * the current chain; see the README for the old `--mode slot` layout):
 *
 *   block+0x0000  compressed payload of resource block 1
 *   block+0x1400  out chunk header (kept allocated)
 *   block+0x2408  tail free chunk header (kept free)
 *   block+0x3000  fake NVMS handle, +0x3100 its vtable
 *   block+0x3200  this shellcode, executed from SRAM
 *   block+0x61E0  u32 fake-handle pointer -> *0x2007ad60
 *   FW_SRC        raw `Qq` image, FW_LEN bytes, still in the block
 *
 * The decompressor ignores the compressed block's declared length and stops
 * after 0x1000 output bytes, but the read itself is as long as the block.
 * The first two blocks are the real `PANGU_L_59.res` blocks, so partition 8
 * sectors 0 and 1 are rewritten before the hijack.  The image sits above the
 * shellcode and the copy destination, so the forward 0x1000-byte copy never
 * erases unread input.
 *
 * Failure policy: reads, the erase result and the header length are checked.
 * After the copy the whole rounded image is read back from the destination
 * and compared with the source (the same read-back + memcmp the stock
 * `Pp` writer `0x53e60` performs), because the stock `0x52628` ignores the
 * return value of `0xe7d7e`.  On any mismatch the payload jumps straight to
 * the reset request without touching `Pp`, so the band keeps booting the
 * active slot.
 *
 * The product header is read onto this shellcode's stack, its existing CRC
 * is verified, then each of the two copies is written with the same
 * read-back + memcmp and five retries that the stock `Pp` writer and the
 * Renesas DA1469x SUOTA helper use.  A silent program failure therefore
 * cannot leave `Pp` pointing at a broken image.
 *
 * The copy and the product-header write deliberately avoid malloc: the
 * overflow corrupts the heap above the decompressor buffer, but the NVMS
 * objects allocated at boot sit below it and stay valid.  `0x5512c`
 * recomputes the inactive-slot device from the product header instead of
 * relying on the (overwritten) DFU globals.
 *
 * Build (stage82.py does this with the right constants):
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb \
 *       --defsym FW_SRC=0x57000 --defsym FW_LEN=47540 -o stage.o stage.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text stage.o stage.bin
 *
 * SCRATCH defaults to the old slot layout (0x20004000, below the heap).  The
 * RAM variant passes 0x20020F80, inside the decompressor's own heap chunk.
 * Only the 0x2000-byte image copy uses SCRATCH; the product header lives on
 * the shellcode's stack.
 */
    .syntax unified
    .thumb
    .section .text

    .ifndef SCRATCH
    .equ SCRATCH, 0x20004000
    .endif

    .macro CALL target
    movw    r12, #(((\target) | 1) & 0xffff)
    movt    r12, #(((\target) >> 16) & 0xffff)
    blx     r12
    .endm

    @ Conditional branches are short-range; jump to the far reset label
    @ through a wide unconditional branch.
    .macro CHECK_ZERO reg
    cmp     \reg, #0
    bne     8f
    b.w     reset
8:
    .endm

    .macro CHECK_EQ a, b
    cmp     \a, \b
    beq     9f
    b.w     reset
9:
    .endm

    @ memcmp-style result: zero means equal, non-zero means mismatch.
    .macro CHECK_NONZERO reg
    cmp     \reg, #0
    beq     6f
    b.w     reset
6:
    .endm

    .global _start
_start:
    @ The dispatch path (finish -> 0x526c8 -> 0xe7ad6 -> push {r4}) reaches
    @ this point with SP = 0x20010448 in the full boot emulation, i.e. already
    @ 8-byte aligned.  Keep the defensive align anyway: AAPCS wants 8-byte
    @ alignment at every call, and LDRD/STRD to the stack fault on a
    @ 4-byte-aligned SP if the caller's frame changes.
    mov     r12, sp
    bic     r12, r12, #7
    mov     sp, r12

    @ ---- 1. inactive-slot device ------------------------------------
    sub     sp, #8
    mov     r0, sp
    CALL    0x5512c             @ r0 = inactive-slot device, 0 on failure
    add     sp, #8
    CHECK_ZERO r0
    mov     r8, r0

    @ ---- 2. copy FW_LEN bytes from slot+FW_SRC down to slot+0 --------
    movs    r4, #0              @ destination offset
    movw    r5, #(FW_SRC & 0xffff)
    movt    r5, #((FW_SRC >> 16) & 0xffff)
    movw    r6, #(FW_LEN & 0xffff)
    movt    r6, #((FW_LEN >> 16) & 0xffff)
    movw    r7, #(SCRATCH & 0xffff)
    movt    r7, #((SCRATCH >> 16) & 0xffff)
1:
    cmp     r4, r6
    bhs     2f
    mov     r0, r8
    add     r1, r5, r4
    mov     r2, r7
    movw    r3, #0x1000
    CALL    0x52708             @ read 0x1000 from slot+FW_SRC+dst
    CHECK_ZERO r0
    mov     r0, r8
    mov     r1, r4
    mov     r2, r7
    movw    r3, #0x1000
    CALL    0x52628             @ erase+program slot+dst
    CHECK_ZERO r0
    add     r4, #0x1000
    b       1b

    @ ---- 2b. read the copy back and compare with the source --------
    @ 0x52628 ignores the return of 0xe7d7e, so a silent program failure
    @ would otherwise leave Pp pointing at a corrupt image.  The stock
    @ product-header writer (0x53e60) does the same read-back + memcmp.
    @ Compare the rounded length because the copy writes whole 0x1000
    @ blocks; the tail beyond FW_LEN is copied too.
2:
    mov     r9, r6
    add     r9, #0xFFF
    lsr     r9, r9, #12
    lsl     r9, r9, #12         @ round up to a 0x1000 multiple
    movs    r4, #0
3:
    cmp     r4, r9
    bhs     4f

    mov     r0, r8
    mov     r1, r4
    mov     r2, r7
    movw    r3, #0x1000
    CALL    0x52708             @ destination -> SCRATCH
    CHECK_ZERO r0

    mov     r0, r8
    add     r1, r5, r4
    movw    r2, #((SCRATCH + 0x1000) & 0xffff)
    movt    r2, #(((SCRATCH + 0x1000) >> 16) & 0xffff)
    movw    r3, #0x1000
    CALL    0x52708             @ source -> SCRATCH + 0x1000
    CHECK_ZERO r0

    mov     r0, r7
    movw    r1, #((SCRATCH + 0x1000) & 0xffff)
    movt    r1, #(((SCRATCH + 0x1000) >> 16) & 0xffff)
    movw    r2, #0x1000
    CALL    0x1496b4            @ memcmp; 0 == equal
    CHECK_NONZERO r0

    add     r4, #0x1000
    b       3b

    @ ---- 3. patch Pp: update address = inactive slot, fix CRC16 -------
    @ The Renesas DA1469x SUOTA helper does the same field and CRC updates
    @ (`PH_STATIC_DATA_SIZE=22`, `PH_UPDATE_FW_ADDRESS_OFFSET=6`,
    @ backup at sector 0x1000, primary at 0, CRC16 over all but the last
    @ two bytes).  It also writes each copy with up to five retries and a
    @ read-back + memcmp, because `0x52628` ignores program errors.  Do the
    @ same here.  The header is kept on this shellcode's stack (below the
    @ decompressor buffer), so no concurrent malloc can reuse it.
4:
    mov     r4, r8              @ slot device

    movs    r0, #0x13           @ NVMS_PRODUCT_HEADER_PART (id 19)
    CALL    0xe7aa0             @ product-header device
    CHECK_ZERO r0
    mov     r5, r0

    sub     sp, #8
    movs    r1, #0x14
    mov     r2, sp
    movs    r3, #2
    mov     r0, r5
    CALL    0xe7abc             @ read config length (fcs_size)
    CHECK_EQ r0, #2
    ldrh    r6, [sp]
    add     sp, #8
    adds    r6, #0x18           @ 0x18 + config length

    @ Two 0x80-byte stack buffers: header at sp, read-back at sp+0x80.
    @ The stock header is 0x1B bytes; reject anything that would not fit
    @ rather than writing past the buffers.
    cmp     r6, #0x80
    bhi     reset
    sub     sp, #0x100
    mov     r7, sp              @ header buffer
    add     r9, sp, #0x80       @ read-back buffer

    mov     r0, r5
    movs    r1, #0
    mov     r2, r7
    mov     r3, r6
    CALL    0xe7abc             @ read the whole header
    CHECK_EQ r0, r6

    @ Refuse to patch a header whose existing CRC is already bad.
    mov     r0, r7
    subs    r1, r6, #2
    CALL    0xdcd08             @ CRC16/XMODEM over header - CRC
    add     r1, r7, r6
    ldrh    r1, [r1, #-2]
    cmp     r0, r1
    bne     reset

    sub     sp, #8
    mov     r0, r4
    movs    r1, #0
    movs    r2, #1
    mov     r3, sp
    CALL    0xe7b02             @ pointer of the inactive slot
    CHECK_ZERO r0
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

    @ Write one copy, read it back, compare; retry up to five times.
    .macro PP_WRITE_VERIFY off
    movs    r10, #0
.Lpp_retry\@:
    mov     r0, r5
    movw    r1, #((\off) & 0xffff)
    movt    r1, #(((\off) >> 16) & 0xffff)
    mov     r2, r7
    mov     r3, r6
    CALL    0x52628
    CHECK_ZERO r0
    mov     r0, r5
    movw    r1, #((\off) & 0xffff)
    movt    r1, #(((\off) >> 16) & 0xffff)
    mov     r2, r9
    mov     r3, r6
    CALL    0xe7abc
    cmp     r0, r6
    bne     .Lpp_bad\@
    mov     r0, r7
    mov     r1, r9
    mov     r2, r6
    CALL    0x1496b4            @ memcmp; 0 == equal
    cmp     r0, #0
    beq     .Lpp_ok\@
.Lpp_bad\@:
    add     r10, #1
    cmp     r10, #5
    blo     .Lpp_retry\@
    b.w     reset
.Lpp_ok\@:
    .endm

    PP_WRITE_VERIFY 0x1000      @ backup copy first
    PP_WRITE_VERIFY 0           @ primary copy last

reset:
    movw    r0, #0xed0c
    movt    r0, #0xe000
    movw    r1, #0x0004
    movt    r1, #0x05fa
    str     r1, [r0]            @ SYSRESETREQ
3:
    b       3b
