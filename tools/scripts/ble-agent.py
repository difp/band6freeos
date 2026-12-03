#!/usr/bin/env python3
"""Register a short-lived BlueZ pairing agent for the Mi Band 6.

The band asks for passkey confirmation (SMP "Confirm Passkey", request type
2). A bare ``bluetoothctl pair`` has no agent in batch mode, so bluetoothd
logs ``No agent available for request type 2`` and the band drops the link.

This agent registers ``DisplayYesNo``, prints every passkey it is asked to
confirm, and accepts it. Run it in one terminal, then connect from another.
Confirm that the printed code matches the one shown on the band; if it does
not, stop the connection and delete the bond.

Only pairs with the address given on the command line: the handler ignores
other devices. Nothing is written to the band's flash.
"""

from __future__ import annotations

import argparse
import sys
import time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

AGENT_PATH = "/org/miband6lab/agent"
AGENT_IFACE = "org.bluez.Agent1"
CAPABILITY = "DisplayYesNo"


class Agent(dbus.service.Object):
    def __init__(self, bus, path: str, address: str):
        super().__init__(bus, path)
        self.address = address.upper()
        self.confirmed: list[int] = []

    def _ours(self, device) -> bool:
        try:
            props = dbus.Interface(
                self.connection.get_object("org.bluez", device),
                "org.freedesktop.DBus.Properties",
            )
            return str(props.Get("org.bluez.Device1", "Address")).upper() == self.address
        except Exception:
            return False

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Release(self) -> None:
        print("agent: released", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode) -> None:
        if self._ours(device):
            print(f"agent: band shows PIN {pincode}", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered) -> None:
        if self._ours(device):
            print(f"agent: band shows passkey {int(passkey):06d}", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey) -> None:
        if not self._ours(device):
            raise dbus.exceptions.DBusException(
                "not the target band", name="org.bluez.Error.Rejected")
        code = int(passkey)
        self.confirmed.append(code)
        print(f"agent: confirming passkey {code:06d}", flush=True)
        print("agent: check that the band shows the same code", flush=True)

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="s")
    def RequestPinCode(self, device) -> str:
        if not self._ours(device):
            raise dbus.exceptions.DBusException(
                "not the target band", name="org.bluez.Error.Rejected")
        return "0000"

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        if not self._ours(device):
            raise dbus.exceptions.DBusException(
                "not the target band", name="org.bluez.Error.Rejected")
        return dbus.UInt32(0)

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="")
    def RequestAuthorization(self, device) -> None:
        if not self._ours(device):
            raise dbus.exceptions.DBusException(
                "not the target band", name="org.bluez.Error.Rejected")

    @dbus.service.method(AGENT_IFACE, in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid) -> None:
        if not self._ours(device):
            raise dbus.exceptions.DBusException(
                "not the target band", name="org.bluez.Error.Rejected")

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Cancel(self) -> None:
        print("agent: cancelled", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("address")
    parser.add_argument("--seconds", type=float, default=90.0)
    args = parser.parse_args()

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    agent = Agent(bus, AGENT_PATH, args.address)
    manager = dbus.Interface(
        bus.get_object("org.bluez", "/org/bluez"),
        "org.bluez.AgentManager1",
    )
    manager.RegisterAgent(AGENT_PATH, CAPABILITY)
    manager.RequestDefaultAgent(AGENT_PATH)
    print(f"agent: registered for {args.address} for {args.seconds:.0f}s",
          flush=True)

    loop = GLib.MainLoop()
    GLib.timeout_add_seconds(int(args.seconds), loop.quit)

    def stop(_signum, _frame):
        loop.quit()

    import signal
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    try:
        loop.run()
    finally:
        try:
            manager.UnregisterAgent(AGENT_PATH)
        except Exception:
            pass
        print("agent: stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
