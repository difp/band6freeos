/*
 * G1 write gate: one hard-coded sector of slot A, nothing else.
 *
 *   'M' '6' 'D' <addr u32 LE> <len u16 LE>   alias read (verification)
 *   'M' '6' 'E' <addr u32 LE>                erase 0x002FE000 only
 *   'M' '6' 'P' <addr u32 LE> <byte>         program one byte at addr;
 *                                             addr must lie in the 16-byte
 *                                             test window 0x002FE000..+16
 *   'M' '6' 'S'                              restore the real vtable
 *
 * The address is checked against 0x002FE000 in the shell itself, so a host
 * bug cannot erase or program any other sector.  Program and erase go
 * through the stock updater wrappers (0xd19f0 / 0xd1a22), i.e. the same
 * vendor code the official DFU uses, rather than a re-implemented driver.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o write_shell.o write_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text write_shell.o write_shell.bin
 */

    .syntax unified
    .thumb
    .section .text
    .global _start
_start:
    mov     r12, sp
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

    ldr     r4, [r8, #64]
    ldr     r5, [r8, #68]
    cmp     r5, #7                  @ 'E' is 7 bytes, the rest need 9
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

    @ addr = LE u32 at +3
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

    ldrb    r0, [r4, #2]
    cmp     r0, #0x44               @ 'D' -> alias read
    beq     flash_read
    cmp     r0, #0x45               @ 'E' -> erase
    beq     erase_sector
    cmp     r0, #0x50               @ 'P' -> program
    beq     program_page
    b       real_gate

    @ target sector: 0x002FE000
    .equ TARGET, 0x002FE000

@ ---------------------------------------------------------------------------
@ 'E': erase the one target sector through the stock wrapper 0xd1a22.
@ ---------------------------------------------------------------------------
erase_sector:
    movw    r3, #0xE000
    movt    r3, #0x002F
    cmp     r6, r3
    bne     real_gate
    mov     r0, r6
    movw    r3, #0x1a23
    movt    r3, #0x000d             @ 0xd1a22, thumb
    blx     r3
    mov     r7, r0                  @ raw status
    movs    r1, #0x45               @ 'E'
    b       reply8

@ ---------------------------------------------------------------------------
@ 'P': program 1..16 bytes at the target sector through 0xd19f0.
@ ---------------------------------------------------------------------------
program_page:
    cmp     r5, #8
    blo     real_gate
    @ addr must be inside the 16-byte test window at the target sector
    movw    r3, #0xE000
    movt    r3, #0x002F
    cmp     r6, r3
    blo     real_gate
    add     r0, r3, #16
    cmp     r6, r0
    bhs     real_gate
    @ one byte, data at payload+7
    mov     r0, r6
    add     r1, r4, #7
    movs    r2, #1
    movw    r3, #0x19f1
    movt    r3, #0x000d             @ 0xd19f0, thumb
    blx     r3
    mov     r7, r0                  @ raw status
    movs    r1, #0x50               @ 'P'
    b       reply8

@ reply8: r1 = opcode, r7 = status -> "M6<op>1" + status, 8 bytes.
reply8:
    sub     sp, #8
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    strb    r1, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    str     r7, [sp, #4]
    sub     sp, #16
    movs    r0, #8
    str     r0, [sp]
    movs    r0, #0
    str     r0, [sp, #4]
    str     r0, [sp, #8]
    mov     r0, r10
    mov     r1, r9
    movs    r2, #0x32
    add     r3, sp, #16
    movw    r12, #0x16e1
    movt    r12, #0x0005
    blx     r12
    add     sp, #16
    add     sp, #8
    movs    r0, #1
    b       ret

@ ---------------------------------------------------------------------------
@ 'D': proven uncached-alias read for read-back verification.
@ ---------------------------------------------------------------------------
flash_read:
    cmp     r5, #9
    blo     real_gate
    ldrb    r7, [r4, #7]
    ldrb    r0, [r4, #8]
    lsls    r0, r0, #8
    orr     r7, r0
    movw    r3, #0x03f8
    cmp     r7, r3
    bls     1f
    mov     r7, r3
1:  cbnz    r7, 2f
    mov     r7, r3
2:
    movw    r3, #0x0000
    movt    r3, #0x0200
    cmp     r6, r3
    bhs     real_gate
    add     r0, r6, r7
    cmp     r0, r3
    bls     3f
    sub     r7, r3, r6
    cbnz    r7, 3f
    b       real_gate
3:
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
    movw    r11, #0x0400
    b       send_buf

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
    add     sp, r11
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
