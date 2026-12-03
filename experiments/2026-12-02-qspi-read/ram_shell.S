/*
 * Stage-1 read-only SRAM dump gate for the Mi Band 6 (DA14697, V1.0.6.20).
 *
 * Same install mechanism as dump_shell.S: it becomes the fake [0] entry of
 * the command vtable at CH+0x120 and is called by the dispatcher with
 * r0 = frame value.  The only difference is the copy source: this shell
 * reads the absolute address directly (SRAM 0x20000000..0x20080000) instead
 * of the QSPI alias 0x36000000.
 *
 * This is needed for the QSPIC context table that dump_shell cannot reach:
 * the stock driver keeps it at RAM 0x20004AE8, and the lower 2 KiB of SRAM
 * contains the helpers 0x20000644/0x678/0x6a0/0x5fc.
 *
 * Payload (9 bytes, one MTU-23 chunk):
 *   'M' '6' 'R' <addr u32 LE> <len u16 LE>   dump SRAM
 *   'M' '6' 'S'                              restore the real vtable
 *
 * Only reads inside SRAM are accepted; requests are clamped to 0x20080000.
 * The response body is "M6R1" + addr + data, sent through the stock response
 * builder 0x516e0.  Nothing is written to flash.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o ram_shell.o ram_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text ram_shell.o ram_shell.bin
 */

    .syntax unified
    .thumb
    .section .text
    .global _start
_start:
    mov     r12, sp                 @ dispatcher frame base
    push    {r4-r11, lr}
    sub     sp, #4                  @ 8-byte align for the calls below

    mov     r8, r12                 @ parsed-frame base
    mov     r9, r0                  @ value
    mov     r10, r7                 @ connection handle
    mov     r11, r6                 @ CH

    ldrb    r0, [r8, #40]           @ parsed type
    cmp     r0, #3
    bne     real_gate
    ldrb    r0, [r8, #44]           @ flags
    lsls    r0, r0, #31             @ first/single chunk has bit 0
    beq     real_gate

    ldr     r4, [r8, #64]           @ data pointer (struct+24)
    ldr     r5, [r8, #68]           @ data length  (struct+28)
    cmp     r5, #9
    blo     real_gate
    @ the data pointer must be in SRAM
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
    cmp     r0, #0x53               @ 'S' -> restore the real vtable
    beq     restore_vt
    cmp     r0, #0x52               @ 'R' -> dump SRAM
    bne     real_gate

    @ addr = LE u32 at payload+3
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

    @ len = LE u16 at payload+7
    ldrb    r7, [r4, #7]
    ldrb    r0, [r4, #8]
    lsls    r0, r0, #8
    orr     r7, r0

    @ clamp to 1016 bytes (1024-byte stack buffer minus the 8-byte header);
    @ a zero length means "full chunk".
    movw    r3, #0x3f8
    cmp     r7, r3
    bls     1f
    mov     r7, r3
1:
    cbnz    r7, 2f
    mov     r7, r3
2:
    @ accept only SRAM 0x20000000..0x20080000
    movw    r3, #0x0000
    movt    r3, #0x2000
    cmp     r6, r3
    blo     real_gate
    movw    r3, #0x0000
    movt    r3, #0x2008
    cmp     r6, r3
    bhs     real_gate

    @ clamp the request to the end of SRAM
    add     r0, r6, r7
    cmp     r0, r3
    bls     3f
    sub     r7, r3, r6
    cbnz    r7, 3f
    b       real_gate
3:
    sub     sp, #1024               @ response staging buffer

    @ header: "M6R1" + addr
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    movs    r0, #0x52
    strb    r0, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    str     r6, [sp, #4]

    @ memcpy(sp + 8, addr, len)
    mov     r1, r6
    add     r0, sp, #8
    mov     r2, r7
    movw    r3, #0x96d3
    movt    r3, #0x0014
    blx     r3

    @ 0x516e0(handle, value, 0x32, sp, 8 + len, 0, 0)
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

    add     sp, #1024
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
