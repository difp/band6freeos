/*
 * G1 audit gate: read-only RAM/flash inspection for the first write test.
 *
 * Installed exactly like dump_shell (fake [0] entry of the command vtable at
 * CH+0x120).  It adds, on top of the proven alias dump:
 *
 *   'M' '6' 'A' <addr u32 LE> <len u16 LE>   raw SRAM read (0x20000000..)
 *   'M' '6' 'R' <addr u32 LE> <len u16 LE>   read through the stock wrapper
 *                                            0xd1a58 (same ABI family as the
 *                                            write wrappers 0xd19f0/0xd1a22)
 *   'M' '6' 'D' <addr u32 LE> <len u16 LE>   alias read (as before)
 *   'M' '6' 'S'                              restore the real vtable
 *
 * No write path is present in this shell.  The RAM read exists to dump the
 * stock QSPI retained routines at 0x200009d5/0x20001155/0x20001181/0x20001205
 * so they can be disassembled before anything is erased.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o audit_shell.o audit_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text audit_shell.o audit_shell.bin
 */

    .syntax unified
    .thumb
    .section .text
    .global _start
_start:
    mov     r12, sp                 @ dispatcher frame base
    push    {r4-r11, lr}
    sub     sp, #4

    mov     r8, r12
    mov     r9, r0                  @ value
    mov     r10, r7                 @ connection handle
    mov     r11, r6                 @ CH

    ldrb    r0, [r8, #40]
    cmp     r0, #3
    bne     real_gate
    ldrb    r0, [r8, #44]
    lsls    r0, r0, #31
    beq     real_gate

    ldr     r4, [r8, #64]           @ data pointer
    ldr     r5, [r8, #68]           @ data length
    cmp     r5, #9
    blo     real_gate
    movw    r0, #0x0000
    movt    r0, #0x2000
    cmp     r4, r0
    blo     real_gate
    movw    r0, #0x0000
    movt    r0, #0x2008
    cmp     r4, r0
    bhs     real_gate

    ldrb    r0, [r4]
    cmp     r0, #0x4d               @ 'M'
    bne     real_gate
    ldrb    r0, [r4, #1]
    cmp     r0, #0x36               @ '6'
    bne     real_gate
    ldrb    r0, [r4, #2]
    cmp     r0, #0x53               @ 'S'
    beq     restore_vt

    @ addr = LE u32 at +3, len = LE u16 at +7
    ldrb    r6, [r4, #3]
    ldrb    r0, [r4, #4]
    lsls    r0, r0, #8
    orr     r6, r0
    ldrb    r0, [r4, #5]
    lsls    r0, r0, #16
    orr     r6, r0
    ldrb    r0, [r4, #6]
    lsls    r0, r0, #24
    orr     r6, r0
    ldrb    r7, [r4, #7]
    ldrb    r0, [r4, #8]
    lsls    r0, r0, #8
    orr     r7, r0

    ldrb    r0, [r4, #2]
    cmp     r0, #0x41               @ 'A' -> raw SRAM
    beq     ram_read
    cmp     r0, #0x52               @ 'R' -> stock read wrapper
    beq     stock_read
    cmp     r0, #0x44               @ 'D' -> alias read
    beq     flash_read
    b       real_gate

@ ---------------------------------------------------------------------------
@ 'A': raw SRAM read.  len is clamped to 256 (0 means 256).
@ ---------------------------------------------------------------------------
ram_read:
    movw    r3, #0x0100
    cmp     r7, r3
    bls     1f
    mov     r7, r3
1:  cbnz    r7, 2f
    mov     r7, r3
2:
    movw    r3, #0x0000
    movt    r3, #0x2000
    cmp     r6, r3
    blo     real_gate
    movw    r3, #0x0000
    movt    r3, #0x2008
    add     r0, r6, r7
    cmp     r0, r3
    bhi     real_gate

    sub     sp, #264
    @ header "M6A1" + addr
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    movs    r0, #0x41
    strb    r0, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    str     r6, [sp, #4]
    @ memcpy(sp+8, addr, len)
    add     r0, sp, #8
    mov     r1, r6
    mov     r2, r7
    movw    r3, #0x96d3
    movt    r3, #0x0014
    blx     r3
    movw    r11, #0x0108            @ 264-byte buffer to release
    b       send_buf

@ ---------------------------------------------------------------------------
@ 'R': read through the stock wrapper 0xd1a58(addr, dst, len).
@ ---------------------------------------------------------------------------
stock_read:
    movw    r3, #0x0100
    cmp     r7, r3
    bls     3f
    mov     r7, r3
3:  cbnz    r7, 4f
    mov     r7, r3
4:
    movw    r3, #0x0000
    movt    r3, #0x0200
    cmp     r6, r3
    bhs     real_gate
    add     r0, r6, r7
    cmp     r0, r3
    bls     5f
    sub     r7, r3, r6
    cbnz    r7, 5f
    b       real_gate
5:
    sub     sp, #264
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    movs    r0, #0x52
    strb    r0, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    str     r6, [sp, #4]
    mov     r0, r6
    add     r1, sp, #8
    mov     r2, r7
    movw    r3, #0x1a59
    movt    r3, #0x000d             @ 0xd1a58, thumb
    blx     r3
    movw    r11, #0x0108            @ 264-byte buffer to release
    b       send_buf

@ ---------------------------------------------------------------------------
@ 'D': proven uncached-alias read (0x36000000 + addr).
@ ---------------------------------------------------------------------------
flash_read:
    movw    r3, #0x03f8
    cmp     r7, r3
    bls     6f
    mov     r7, r3
6:  cbnz    r7, 7f
    mov     r7, r3
7:
    movw    r3, #0x0000
    movt    r3, #0x0200
    cmp     r6, r3
    bhs     real_gate
    add     r0, r6, r7
    cmp     r0, r3
    bls     8f
    sub     r7, r3, r6
    cbnz    r7, 8f
    b       real_gate
8:
    sub     sp, #1024
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    movs    r0, #0x44
    strb    r0, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    str     r6, [sp, #4]
    movw    r1, #0x0000
    movt    r1, #0x3600
    add     r1, r1, r6
    add     r0, sp, #8
    mov     r2, r7
    movw    r3, #0x96d3
    movt    r3, #0x0014
    blx     r3
    movw    r11, #0x0400            @ 1024-byte buffer to release
    @ fall through to send_buf

@ send_buf: buffer at sp, length 8 + r7, then release the buffer afterwards.
send_buf:
    sub     sp, #16
    add     r1, r7, #8
    str     r1, [sp]
    movs    r1, #0
    str     r1, [sp, #4]
    str     r1, [sp, #8]
    mov     r0, r10
    mov     r1, r9
    movs    r2, #0x32
    add     r3, sp, #16
    movw    r12, #0x16e1
    movt    r12, #0x0005
    blx     r12
    add     sp, #16
    add     sp, r11                 @ release the per-op read buffer
    movs    r0, #1
    b       ret

restore_vt:
    movw    r3, #0xbc14
    movt    r3, #0x2005             @ CH + 0x120
    movw    r1, #0xdc38
    movt    r1, #0x2000             @ real vtable
    str     r1, [r3]
    movs    r0, #1
    b       ret

real_gate:
    mov     r0, r9
    movw    r3, #0x32a5
    movt    r3, #0x0001             @ 0x132a4
    blx     r3

ret:
    add     sp, #4
    pop     {r4-r11, pc}
