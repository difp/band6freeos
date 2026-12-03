/*
 * SRAM upload gate for the Mi Band 6 (DA14697, V1.0.6.20).
 *
 * The 2021 dispatcher hands the vtable gate only the first 9-byte frame, so
 * a multi-frame request is useless.  Like bulk_shell.S this gate keeps a
 * cursor in SRAM and accepts one 9-byte request at a time:
 *
 *   'M' '6' 'B' + offset u32 + pad(2)   arm; cursor = 0x20063800 + offset
 *   'W' + 8 data bytes                  store 8 bytes, advance the cursor
 *   'M' '6' 'S' + pad(6)                restore the real vtable
 *
 * The cursor and arm magic live at BUF+0x288/0x28c.  Writes are confined to
 * the 14 KiB rehearsal window 0x20063800..0x20067000: a live SRAM dump shows
 * this range empty while the stock app runs, whereas 0x20060000..0x20063800
 * holds BLE/heap structures (an earlier upload at 0x20060000 reset the band
 * at 0x200635c8) and the stock firmware keeps writing a flag byte at
 * 0x2006708c (an upload there reads back 0x01 instead of the image).
 * Beyond 0x2006B800 the heap, and above 0x20077800 the stock stack, are
 * live.  A host bug still cannot touch the CMAC image or the stack.  Nothing
 * touches QSPI flash or the product header.  B and W send no reply, exactly
 * like bulk_shell.S; the host verifies with ram_shell.S (M6R).
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o upload_shell.o upload_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text upload_shell.o upload_shell.bin
 *
 * SPDX-License-Identifier: MIT
 */

    .syntax unified
    .thumb
    .section .text
    .global _start

    .equ IMG_START, 0x20063800
    .ifndef IMG_SIZE
    .equ IMG_SIZE,  0x00003800      /* 14 KiB rehearsal window */
    .endif
    .equ IMG_END,   IMG_START + IMG_SIZE

_start:
    mov     r12, sp
    push    {r4-r11, lr}
    sub     sp, #4
    mov     r8, r12
    mov     r9, r0
    mov     r10, r7
    mov     r11, r6

    ldrb    r0, [r8, #40]
    cmp     r0, #3
    bne     real_gate
    ldr     r4, [r8, #64]
    ldr     r5, [r8, #68]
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
    cmp     r0, #0x57               @ 'W' fast path: 8 data bytes
    beq     write_block
    cmp     r0, #0x4d               @ 'M'
    bne     real_gate
    ldrb    r0, [r4, #1]
    cmp     r0, #0x36               @ '6'
    bne     real_gate
    ldrb    r0, [r4, #2]
    cmp     r0, #0x53               @ 'S' -> restore the real vtable
    beq     restore_vt
    cmp     r0, #0x42               @ 'B' -> arm at IMG_START + offset
    beq     begin_image
    b       real_gate

@ state: cursor at BUF+0x288, magic at BUF+0x28c
state_base:
    movw    r11, #0xbad4
    movt    r11, #0x2005
    bx      lr

@ 'B': offset in the payload, 8-byte aligned, inside the window.
begin_image:
    cmp     r5, #9
    blo     real_gate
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
    movw    r3, #:lower16:IMG_SIZE
    movt    r3, #:upper16:IMG_SIZE
    cmp     r6, r3
    bhs     real_gate
    tst     r6, #7
    bne     real_gate
    movw    r3, #:lower16:IMG_START
    movt    r3, #:upper16:IMG_START
    add     r6, r6, r3
    bl      state_base
    str     r6, [r11]
    movw    r3, #0xa5a5
    movt    r3, #0x5a5a
    str     r3, [r11, #4]
    movs    r0, #1
    b       ret

@ 'W': exactly 8 data bytes, armed, inside the window.
write_block:
    cmp     r5, #9
    blo     real_gate
    bl      state_base
    ldr     r6, [r11]
    ldr     r0, [r11, #4]
    movw    r3, #0xa5a5
    movt    r3, #0x5a5a
    cmp     r0, r3
    bne     real_gate
    movw    r3, #:lower16:IMG_START
    movt    r3, #:upper16:IMG_START
    cmp     r6, r3
    blo     real_gate
    movw    r3, #:lower16:IMG_END
    movt    r3, #:upper16:IMG_END
    add     r0, r6, #8
    cmp     r0, r3
    bhi     real_gate

    ldr     r0, [r4, #1]
    str     r0, [r6]
    ldr     r0, [r4, #5]
    str     r0, [r6, #4]
    add     r6, r6, #8
    str     r6, [r11]
    movs    r0, #1
    b       ret

restore_vt:
    movw    r3, #0xbc14
    movt    r3, #0x2005             @ CH + 0x120
    movw    r1, #0xdc38
    movt    r1, #0x2000             @ real vtable
    str     r1, [r3]
    bl      state_base
    movs    r1, #0
    str     r1, [r11, #4]           @ disarm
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
