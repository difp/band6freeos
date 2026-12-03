/*
 * Read-only frame probe: reports exactly what the dispatcher hands to the
 * fake gate.  Used to decide whether multi-frame requests deliver the full
 * payload (and which flags byte the reassembler leaves in the parsed frame).
 *
 *   'M' '6' 'Q' <anything>   -> "M6Q1" + flags + type + len(u16) + data[0..16]
 *   'M' '6' 'S'              -> restore the real vtable
 *
 * No flash access at all.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o probe_shell.o probe_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text probe_shell.o probe_shell.bin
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
    mov     r9, r0
    mov     r10, r7
    mov     r11, r6

    ldrb    r0, [r8, #40]           @ type must be 3
    cmp     r0, #3
    bne     real_gate
    ldr     r4, [r8, #64]           @ data pointer
    ldr     r5, [r8, #68]           @ data length
    cmp     r5, #3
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
    cmp     r0, #0x53               @ 'S' -> restore
    beq     restore_vt
    cmp     r0, #0x51               @ 'Q' -> probe
    bne     real_gate

    @ n = min(len, 16)
    movs    r7, #16
    cmp     r5, r7
    bhi     1f
    mov     r7, r5
1:
    sub     sp, #24
    movs    r0, #0x4d
    strb    r0, [sp]
    movs    r0, #0x36
    strb    r0, [sp, #1]
    movs    r0, #0x51
    strb    r0, [sp, #2]
    movs    r0, #0x31
    strb    r0, [sp, #3]
    ldrb    r0, [r8, #44]           @ parsed flags
    strb    r0, [sp, #4]
    ldrb    r0, [r8, #40]           @ parsed type
    strb    r0, [sp, #5]
    strh    r5, [sp, #6]            @ parsed data length
    add     r0, sp, #8
    mov     r1, r4
    mov     r2, r7
    movw    r3, #0x96d3
    movt    r3, #0x0014
    blx     r3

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
    add     sp, #24
    movs    r0, #1
    b       ret

restore_vt:
    movw    r3, #0xbc14
    movt    r3, #0x2005
    movw    r1, #0xdc38
    movt    r1, #0x2000
    str     r1, [r3]
    movs    r0, #1
    b       ret

real_gate:
    mov     r0, r9
    movw    r3, #0x32a5
    movt    r3, #0x0001
    blx     r3

ret:
    add     sp, #4
    pop     {r4-r11, pc}
