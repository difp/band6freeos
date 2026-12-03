"""BLE transport for the Huami 2020 DFU protocol.

The Mi Band 6 authenticates over the chunked-transfer characteristic
(``00000016`` / ``00000017``) using sect163r2 ECDH and a 16-byte pairing
key.  After authentication, firmware commands go to ``00001531`` and raw
image packets to ``00001532``.

Only run a write against a band you own.  The DFU path updates the product
header and reboots; a bad image can leave the band unbootable.
"""

from __future__ import annotations

import asyncio

from .. import dfu
from . import auth
from . import auth_legacy
from . import chunked


UUID_FIRMWARE_CONTROL = "00001531-0000-3512-2118-0009af100700"
UUID_FIRMWARE_DATA = "00001532-0000-3512-2118-0009af100700"


class DfuError(Exception):
    pass


async def _negotiated_mtu(client) -> int:
    """Return the real ATT MTU when the backend can report it.

    Bleak's BlueZ backend only fills ``mtu_size`` after ``_acquire_mtu()``
    (it calls BlueZ's ``AcquireWrite``/``AcquireNotify``).  Without this the
    client silently uses 23 and the 2.3 MB firmware takes far longer than it
    needs to.  The helper is backend-agnostic: other backends either expose a
    usable ``mtu_size`` directly or fall back to 23.
    """

    acquire = getattr(client, "_acquire_mtu", None)
    if acquire is not None:
        try:
            await acquire()
        except Exception:
            pass
    size = getattr(client, "mtu_size", 0) or 0
    return size if 23 <= size <= 517 else 23


def _has_characteristic(collection, uuid: str) -> bool:
    """True if the discovered GATT tree contains ``uuid``."""

    wanted = uuid.lower()
    inner = getattr(collection, "services", None)
    if isinstance(inner, dict):
        services = list(inner.values())
    elif inner is not None:
        services = list(inner)
    else:
        services = list(collection or [])
    for service in services:
        for char in getattr(service, "characteristics", []) or []:
            if str(getattr(char, "uuid", char)).lower() == wanted:
                return True
    return False


def ble_target(address: str, bluez_path: str | None = None):
    """Return what ``BleakClient`` should connect to.

    A paired band stops advertising while it is connected to a phone or to
    BlueZ, so ``BleakScanner.find_device_by_address`` cannot see it even
    though BlueZ still has a ``Device1`` object.  Passing that object path
    explicitly skips the scan; with no path we keep the normal address form.
    """

    if not bluez_path:
        return address
    from bleak.backends.device import BLEDevice

    return BLEDevice(address, None, {"path": bluez_path})


class DfuClient:
    """Authenticated BLE client with the 2020 firmware-update flow."""

    def __init__(self, address: str, pairing_key: bytes, mtu: int = 0,
                 timeout: float = 30.0, auth_mode: str = "auto",
                 bluez_path: str | None = None):
        if len(pairing_key) != 16:
            raise ValueError("pairing key must be 16 bytes (32 hex characters)")
        if auth_mode not in ("new", "old", "auto"):
            raise ValueError("auth_mode must be 'new', 'old' or 'auto'")
        self.address = address
        self.bluez_path = bluez_path
        self.pairing_key = pairing_key
        self.auth_mode = auth_mode
        self.resolved_auth_mode = auth_mode
        self.auto_mtu = mtu in (0, None)
        self.mtu = mtu or 23
        self.timeout = timeout
        self.client = None
        self.session_key: bytes | None = None
        self.chunked_ready = False
        self.frames: list[bytes] = []
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()

    # ---- notifications -------------------------------------------------
    def _on_chunked(self, _char, data) -> None:
        raw = bytes(data)
        self.frames.append(raw)
        # The band may set flags bit 0x04 on a chunked frame and wait for a
        # five-byte ack on the read characteristic before it continues.
        if len(raw) >= 5 and raw[0] == 0x03 and (raw[1] & 0x04):
            try:
                asyncio.create_task(self._send_chunked_ack(raw[3], raw[4]))
            except RuntimeError:
                pass

    async def _send_chunked_ack(self, handle: int, count: int) -> None:
        if self.client is None:
            return
        try:
            await self.client.write_gatt_char(
                chunked.UUID_CHUNKED_READ,
                bytes([0x04, 0x00, handle, 0x01, count]),
                response=False,
            )
        except Exception:
            pass

    def _on_control(self, _char, data) -> None:
        self.queue.put_nowait(bytes(data))

    async def _wait_for(self, predicate, timeout: float | None = None):
        limit = self.timeout if timeout is None else timeout
        loop = asyncio.get_running_loop()
        deadline = loop.time() + limit
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise DfuError("timed out waiting for a DFU notification")
            raw = await asyncio.wait_for(self.queue.get(), remaining)
            note = dfu.parse_notification(raw)
            if note is not None and predicate(note):
                return note

    # ---- connection ----------------------------------------------------
    async def connect(self) -> "DfuClient":
        from bleak import BleakClient

        self.client = BleakClient(ble_target(self.address, self.bluez_path),
                                  timeout=self.timeout)
        await self.client.connect()
        if self.auto_mtu:
            self.mtu = await _negotiated_mtu(self.client)
            if not getattr(self.client, "is_connected", True):
                raise DfuError(
                    "the link dropped while probing the MTU; retry with "
                    "--mtu 23 to skip the probe"
                )
        self.chunked_ready = False
        if _has_characteristic(self.client.services, chunked.UUID_CHUNKED_READ):
            await self.client.start_notify(
                chunked.UUID_CHUNKED_READ, self._on_chunked)
            self.chunked_ready = True
        elif self.auth_mode == "new":
            raise DfuError(
                "the band has no 0x0017 chunked characteristic for the new "
                "auth protocol; try --auth old")
        await asyncio.sleep(0.4)
        return self

    async def authenticate(self) -> bytes | None:
        if self.client is None:
            raise DfuError("not connected")
        mode = self.auth_mode
        if mode == "auto":
            mode = ("old" if _has_characteristic(
                self.client.services, auth_legacy.UUID_AUTH) else "new")
        self.resolved_auth_mode = mode
        if mode == "old":
            await auth_legacy.authenticate(
                self.client, self.pairing_key, timeout=self.timeout)
            self.session_key = None
        else:
            if not self.chunked_ready:
                raise DfuError(
                    "new auth needs the 0x0017 chunked characteristic; "
                    "use --auth old")
            self.session_key = await auth.authenticate(
                self.client, self.pairing_key, self, xh_start=1)
        await self.client.start_notify(UUID_FIRMWARE_CONTROL, self._on_control)
        return self.session_key

    async def disconnect(self) -> None:
        if self.client is not None:
            await self.client.disconnect()
            self.client = None

    # ---- writes --------------------------------------------------------
    async def _write_control(self, payload: bytes) -> None:
        if self.client is None:
            raise DfuError("not connected")
        await self.client.write_gatt_char(UUID_FIRMWARE_CONTROL, payload, response=True)

    async def _write_data(self, payload: bytes) -> None:
        if self.client is None:
            raise DfuError("not connected")
        try:
            await self.client.write_gatt_char(UUID_FIRMWARE_DATA, payload, response=False)
        except Exception:
            await self.client.write_gatt_char(UUID_FIRMWARE_DATA, payload, response=True)
        await asyncio.sleep(0.004)

    # ---- update --------------------------------------------------------
    async def update(self, firmware: bytes, *, skip_validate: bool = False,
                     validate_only: bool = False,
                     fw_type: int = dfu.FW_TYPE_FIRMWARE,
                     mtu: int | None = None, progress=None) -> dfu.DfuNotification:
        """Upload ``firmware`` and optionally finalize it.

        The wire sequence is always ``D5`` (complete) then ``D6`` (finalize):
        on 1.0.6.20 the D6 handler only runs in state 3, and D5 is what moves
        the updater into that state.  Sending D6 without D5 is silently
        ignored (verified on hardware, 2026-11-28).

        ``skip_validate`` is therefore a *host-side* policy flag only: it
        does not change the bytes on the wire.  The band's own ``D5`` handler
        verifies the Huami signature (ECDSA with an embedded key) and only
        then allows ``D6``, so an unsigned image is expected to be rejected
        there.  The flag exists so the host gate can be relaxed deliberately
        with ``--accept-brick-risk``.

        ``validate_only`` stops after a successful ``D5`` and does **not**
        send ``D6`` or reboot.  The image has already been written to the
        inactive slot, but the product header is untouched, so the active
        firmware still boots.  This is the safe way to test whether the band
        accepts an unsigned image.
        """

        if not firmware:
            raise ValueError("firmware is empty")
        packet_size = max(20, (mtu or self.mtu) - 3)

        await self._write_control(dfu.build_request_parameters())
        note = await self._wait_for(
            lambda n: n.command == dfu.CMD_REQUEST_PARAMETERS)
        if not note.success:
            raise DfuError(f"parameter request failed: {note.describe()}")
        chunk_size = note.chunk_size or 0x1000
        if chunk_size <= 0:
            raise DfuError("band reported an invalid chunk size")

        crc = dfu.firmware_crc32(firmware)
        await self._write_control(dfu.build_firmware_info(
            size=len(firmware), crc32_value=crc, chunk_size=chunk_size,
            fw_type=fw_type))
        note = await self._wait_for(
            lambda n: n.command == dfu.CMD_SEND_FIRMWARE_INFO)
        if not note.success:
            raise DfuError(f"firmware info rejected: {note.describe()}")

        await self._write_control(dfu.build_start_transfer())
        note = await self._wait_for(
            lambda n: n.command == dfu.CMD_START_TRANSFER)
        if not note.success:
            raise DfuError(f"start transfer rejected: {note.describe()}")

        pump = dfu.DataPump(firmware, chunk_size, packet_size)
        offset = 0
        while offset < len(firmware):
            block = pump.block(offset)
            if block is None:
                break
            for packet in block.packets:
                await self._write_data(packet)
            if progress is not None:
                progress(block.end, len(firmware))
            while True:
                note = await self._wait_for(
                    lambda n: n.is_progress or n.is_checksum_request)
                if note.is_checksum_request:
                    await self._write_control(dfu.build_checksum(firmware))
                    continue
                offset = note.offset if note.offset is not None else block.end
                break

        await self._write_control(dfu.build_complete_transfer())
        note = await self._wait_for(
            lambda n: n.command == dfu.CMD_COMPLETE_TRANSFER)
        if not note.success:
            raise DfuError(f"D5 (validate) rejected: {note.describe()}")
        if validate_only:
            return note
        await self._write_control(dfu.build_finalize_update())
        note = await self._wait_for(
            lambda n: n.command == dfu.CMD_FINALIZE_UPDATE)

        if not note.success:
            raise DfuError(f"finalize rejected: {note.describe()}")
        await self._write_control(dfu.build_reboot())
        return note
