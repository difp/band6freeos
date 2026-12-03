/*
 * Read-only QSPI fingerprint probe for the Mi Band 6 (DA14697, V1.0.6.20).
 *
 * Installed through the same proven overflow that makes this shell the fake
 * [0] entry of the command vtable at CH+0x120.
 *
 * Self-contained on purpose: it does not call the stock RAM helpers at
 * 0x20000xxx (whose residency is not part of the documented contract).
 * It drives the QSPIC registers directly with the exact vendor sequence:
 *
 *   enter  CTRLMODE &= ~AUTO, CTRLBUS=1, CTRLMODE |= 0x3C, FF FF
 *          (stock 0x20000f70 + 0x20000644, live descriptor +0x10=+0x12=1)
 *   exit   CTRLBUS=4, CTRLMODE &= ~0x0C, CTRLMODE |= AUTO
 *          (stock 0x20001018)
 *
 * Request (3 bytes, one MTU-23 chunk):
 *   'M' '6' 'P'      probe
 *   'M' '6' 'S'      restore the real vtable
 *
 * Response, sent through the stock builder 0x516e0:
 *   "M6P2"
 *   +4  JEDEC manufacturer, memory type, capacity (0x9F)
 *   +7  SR1                              (0x05)
 *   +8  SR2                              (0x35)
 *   +9  PRIMASK at entry
 *   +12 CTRLMODE before
 *   +16 CTRLMODE in manual mode
 *   +20 CTRLMODE after exit
 *   = 24 bytes
 *
 * CTRLBUS (+0x00) is write-only on this part: reads return 0 or a stale
 * data pattern, and the vendor code never reads it.  The probe therefore
 * reports only CTRLMODE, which is readable and proves enter/exit.
 *
 * No WREN, erase or program is ever issued.  Interrupts are masked for the
 * ~microseconds of the window and PRIMASK is restored afterwards.  The only
 * possible bad outcome is a hang until reset; flash contents cannot change.
 *
 * Build:
 *   arm-zephyr-eabi-as -mcpu=cortex-m33 -mthumb -o qspi_probe_shell.o qspi_probe_shell.S
 *   arm-zephyr-eabi-objcopy -O binary -j .text qspi_probe_shell.o qspi_probe_shell.bin
 */

    .syntax unified
    .thumb
    .section .text
    .global _start
_start:
    mov     r12, sp                 @ dispatcher frame base
    push    {r4-r11, lr}
    sub     sp, #4                  @ 8-byte alignment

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
    cmp     r5, #3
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
    cmp     r0, #0x50               @ 'P' -> probe
    bne     real_gate

    sub     sp, #64                 @ response staging buffer
    mov     r4, sp

    movw    r6, #0x0000
    movt    r6, #0x3800             @ QSPIC base

    @ snapshot before the window (CTRLBUS is write-only; only mode is read)
    ldr     r1, [r6, #4]
    str     r1, [r4, #12]           @ CTRLMODE before

    @ mask interrupts for the manual window
    mrs     r5, PRIMASK
    strb    r5, [r4, #9]
    movs    r0, #1
    msr     PRIMASK, r0

    @ enter manual mode (stock 0x20000f70 + 0x20000644)
    ldr     r1, [r6, #4]
    bic     r1, r1, #0x01           @ AUTO off
    str     r1, [r6, #4]
    movs    r1, #0x01
    str     r1, [r6, #0]            @ single line
    ldr     r1, [r6, #4]
    orr     r1, r1, #0x3c           @ IO2/IO3 OEN + high
    str     r1, [r6, #4]
    movs    r1, #0x08
    str     r1, [r6, #0]            @ CS on
    movs    r1, #0xff
    strb    r1, [r6, #24]
    strb    r1, [r6, #24]           @ FF FF: end QPI / continuous read
    movs    r1, #0x10
    str     r1, [r6, #0]            @ CS off

    @ snapshot inside the window
    ldr     r1, [r6, #4]
    str     r1, [r4, #16]           @ CTRLMODE in manual mode

    @ SR1 (0x05)
    movs    r1, #0x08
    str     r1, [r6, #0]
    movs    r1, #0x05
    strb    r1, [r6, #24]
    ldrb    r0, [r6, #28]
    strb    r0, [r4, #7]
    movs    r1, #0x10
    str     r1, [r6, #0]

    @ JEDEC (0x9F), 3 bytes
    movs    r1, #0x08
    str     r1, [r6, #0]
    movs    r1, #0x9f
    strb    r1, [r6, #24]
    ldrb    r0, [r6, #28]
    strb    r0, [r4, #4]
    ldrb    r0, [r6, #28]
    strb    r0, [r4, #5]
    ldrb    r0, [r6, #28]
    strb    r0, [r4, #6]
    movs    r1, #0x10
    str     r1, [r6, #0]

    @ SR2 (0x35)
    movs    r1, #0x08
    str     r1, [r6, #0]
    movs    r1, #0x35
    strb    r1, [r6, #24]
    ldrb    r0, [r6, #28]
    strb    r0, [r4, #8]
    movs    r1, #0x10
    str     r1, [r6, #0]

    @ exit manual mode (stock 0x20001018)
    movs    r0, #0x04
    str     r0, [r6, #0]            @ quad
    ldr     r1, [r6, #4]
    bic     r1, r1, #0x0c           @ release IO2/IO3 OEN
    orr     r1, r1, #0x01           @ AUTO on
    str     r1, [r6, #4]

    @ snapshot after exit
    ldr     r1, [r6, #4]
    str     r1, [r4, #20]           @ CTRLMODE after

    @ restore the interrupt state
    msr     PRIMASK, r5

    @ response header
    movs    r0, #0x4d
    strb    r0, [r4]
    movs    r0, #0x36
    strb    r0, [r4, #1]
    movs    r0, #0x50
    strb    r0, [r4, #2]
    movs    r0, #0x32
    strb    r0, [r4, #3]
    movs    r0, #0
    strb    r0, [r4, #10]
    strb    r0, [r4, #11]

    @ 0x516e0(handle, value, 0x32, buf, 24, 0, 0)
    sub     sp, #16
    movs    r1, #24
    str     r1, [sp]
    movs    r1, #0
    str     r1, [sp, #4]
    str     r1, [sp, #8]
    mov     r0, r10
    mov     r1, r9
    movs    r2, #0x32
    add     r3, r4, #0
    movw    r12, #0x16e1
    movt    r12, #0x0005
    blx     r12
    add     sp, #16

    add     sp, #64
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
