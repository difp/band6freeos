/*
 * RAM-boot shellcode: leave the stock application and start the MIT OS
 * image.  Used by the 2021-channel span (BUF is executable SRAM), so it is
 * position-independent and only uses r0-r3.
 *
 * RAMBOOT_ADDR defaults to the QSPI alias of slot A's OS payload
 * (0x16022400).  Assemble with --defsym RAMBOOT_ADDR=0x20060000 for the
 * SRAM upload rehearsal, where the image was delivered over BLE and no
 * flash copy exists.
 *
 * It does not touch flash, Pp or the boot counters.  If the OS faults, its
 * own vector table sends SYSRESETREQ; if it hangs, the stock watchdog
 * resets the band into the untouched stock slot.
 *
 * SPDX-License-Identifier: MIT
 */
    .syntax unified
    .thumb

    .ifndef RAMBOOT_ADDR
    .set    RAMBOOT_ADDR, 0x16022400
    .endif

    .section .text, "ax", %progbits
    .global ramboot_entry
    .type ramboot_entry, %function
    .thumb_func
ramboot_entry:
    cpsid   i                       @ no exception between the switches

    ldr     r0, =0xE000E010         @ SysTick CTRL
    movs    r1, #0
    str     r1, [r0]

    ldr     r0, =0xE000ED94         @ MPU_CTRL
    str     r1, [r0]
    dsb
    isb

    ldr     r0, =0xE000E180         @ NVIC_ICER0..7
    movs    r2, #8
1:  str     r1, [r0], #4
    subs    r2, #1
    bne     1b
    ldr     r0, =0xE000E280         @ NVIC_ICPR0..7
    movs    r2, #8
2:  str     r1, [r0], #4
    subs    r2, #1
    bne     2b

    ldr     r0, =0xE000ED08         @ VTOR
    ldr     r1, =RAMBOOT_ADDR
    str     r1, [r0]
    dsb
    isb

    ldr     r0, =RAMBOOT_ADDR
    ldr     r1, [r0]                @ initial SP from the OS vector table
    msr     msp, r1
    ldr     r0, =RAMBOOT_ADDR + 4
    ldr     r1, [r0]                @ reset vector (Thumb)
    movs    r0, #0                  @ OS_RAM_BOOT uses its built-in handoff
    bx      r1
    .ltorg
    .size ramboot_entry, . - ramboot_entry
