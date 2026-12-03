.. zephyr:board:: miband6

Xiaomi Mi Band 6
################

Overview
********

The Xiaomi Mi Band 6 (model ``XMSH15HM``) is a fitness band built around the
Dialog/Renesas **DA14697** SmartBond SoC: a Cortex-M33 application core, a
Cortex-M0+ BLE controller (CMAC), 512 KB SRAM, an external 32 MB QSPI NOR flash,
an AMOLED panel with a parallel/SPI LCD controller, and a set of I2C/SPI sensors.

.. warning::

   This board port is a **pre-hardware skeleton**. The test pads, pin mapping,
   display driver IC, touch controller address and flash image layout have not
   been verified on a real band. Do not flash a band until the procedure in
   ``docs/diagnostics.md`` has been completed and a full dump is backed up.

The DA1469x boots from the external QSPI flash through the internal boot ROM,
which validates a product header and, if enabled in OTP, an Ed25519 signature.
The OTP may also permanently disable the M33 debugger. Read the OTP before
planning any flash write.

Hardware
********

Known from public teardowns:

- Dialog/Renesas DA14697, Cortex-M33 + CMAC, 512 KB SRAM, 4 KB OTP.
- Winbond W25Q256JW, 32 MB QSPI NOR flash.
- Visionox 1.56" AMOLED, 152 x 486, with Parade TMA525 touch.
- ST LSM6DSOWTR 6-axis IMU.
- Maxim MAX86170B optical AFE.

Supported Features
==================

.. zephyr:board-supported-hw::

At this stage only the SoC peripherals are described. GPIO, the watchdog, the
RTC and the UART are enabled. I2C, SPI, the LCDC and the BLE HCI node are
disabled until the corresponding pins and the controller blob are validated.

System Clock
============

The dev kit uses a 32 MHz crystal and a 32.768 kHz sleep crystal. The band may
use the internal RC oscillators, a crystal, or both. The skeleton keeps the
SoC defaults (RC32M/RCX). Measure the board before switching ``sys_clk`` and
``lp_clk``; BLE needs an accurate 32 MHz clock.

Connections and IOs
===================

Unknown. Fill in the table in ``docs/hardware.md`` after opening the band.
The UART is expected to be available on a test pad at 115200 8N1.

Programming and Debugging
*************************

Prerequisites
=============

The Bluetooth controller needs a Renesas binary blob:

.. code-block:: console

   west blobs fetch hal_renesas

The blob is only needed once BLE is enabled. The first RAM-boot image does not
use it.

Building
========

Build the application with the out-of-tree board root:

.. code-block:: console

   west build -b miband6 -d build/miband6 firmware/app -- \
       -DBOARD_ROOT=$PWD/firmware

The repository script wraps this:

.. code-block:: console

   ./scripts/bootstrap-zephyr.sh
   ./scripts/build-firmware.sh                 # XIP image
   MODE=ram ./scripts/build-firmware.sh        # SRAM image for RAM boot

Debugging and RAM boot
======================

Flashing is intentionally not wired to a runner. Use J-Link for read-only work
and load the SRAM image through GDB:

.. code-block:: console

   JLinkGDBServer -device DA14697 -if SWD -speed 4000
   arm-zephyr-eabi-gdb build/miband6-ram/zephyr/zephyr.elf
   (gdb) source scripts/jlink/ramboot.gdb

See ``docs/diagnostics.md`` for the full sequence, the OTP decision tree and the
stop conditions.

References
**********

- `DA1469x datasheet`_
- `ezFlashCLI`_ (flash image tool, not used yet)
- `Mi Band 6 teardown (52audio)`_

.. _DA1469x datasheet: https://www.renesas.com/eu/en/document/dst/da1469x-datasheet
.. _ezFlashCLI: https://github.com/ezflash/ezFlashCLI/
.. _Mi Band 6 teardown (52audio): https://www.52audio.com/archives/81334.html
