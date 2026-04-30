"""GNOME/Wayland workspace source via D-Bus.

Talks to the workspace-time-tracker GNOME Shell extension, which emits
WorkspaceSwitched(old_index, new_index, timestamp_ms) signals and exposes
a GetActiveWorkspace() method.
"""

from dbus_next.aio import MessageBus
from dbus_next import BusType, Message, MessageType
from . import WorkspaceSource

BUS_NAME = "com.workspacetracker.Extension"
OBJECT_PATH = "/com/workspacetracker/Extension"
INTERFACE = "com.workspacetracker.Extension"


class GnomeSource(WorkspaceSource):

    def __init__(self):
        self._bus = None
        # Mutable state so the message handler can survive the extension
        # restarting (which gives the well-known bus name a new unique owner).
        self._owner = None

    async def get_active_workspace(self) -> int:
        bus = await self._get_bus()
        reply = await bus.call(Message(
            destination=BUS_NAME,
            path=OBJECT_PATH,
            interface=INTERFACE,
            member="GetActiveWorkspace",
        ))
        if reply.message_type == MessageType.ERROR:
            raise ConnectionError(
                "GNOME extension not responding. Is it installed and enabled?"
            )
        return reply.body[0]

    async def subscribe(self, on_switch) -> None:
        bus = await self._get_bus()

        # Strict ordering for correctness:
        #   1) Register handler first, so it can dispatch any incoming
        #      message (including signals queued before later awaits).
        #   2) Install NameOwnerChanged match BEFORE resolving the owner.
        #      Any owner change observed during resolution will be
        #      delivered to the handler, which is the authoritative
        #      writer for self._owner.
        #   3) Resolve current owner. Only assign to self._owner if the
        #      handler hasn't already updated it (e.g. via a concurrent
        #      NameOwnerChanged signal) — otherwise we'd clobber the
        #      newer value with a stale one.
        #   4) Install WorkspaceSwitched match LAST. By this point
        #      self._owner is either set (extension up) or None
        #      (extension absent; will be set by the next
        #      NameOwnerChanged signal). Either way, no switch signal
        #      can arrive in a window where self._owner is unknowably
        #      stale.
        def handler(msg):
            if msg.message_type != MessageType.SIGNAL:
                return
            # Refresh the unique owner whenever the extension's well-known
            # name changes hands (extension disabled/re-enabled, Shell restart).
            if (msg.member == "NameOwnerChanged"
                    and msg.interface == "org.freedesktop.DBus"
                    and msg.sender == "org.freedesktop.DBus"):
                name, _old_owner, new_owner = msg.body
                if name == BUS_NAME:
                    self._owner = new_owner if new_owner else None
                return
            if (msg.member == "WorkspaceSwitched"
                    and msg.interface == INTERFACE
                    and msg.path == OBJECT_PATH
                    and self._owner is not None
                    and msg.sender == self._owner):
                old_idx, new_idx, timestamp_ms = msg.body
                on_switch(int(old_idx), int(new_idx), float(timestamp_ms))

        bus.add_message_handler(handler)
        self._handler = handler

        await bus.call(Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[
                f"type='signal',"
                f"sender='org.freedesktop.DBus',"
                f"interface='org.freedesktop.DBus',"
                f"member='NameOwnerChanged',"
                f"path='/org/freedesktop/DBus',"
                f"arg0='{BUS_NAME}'"
            ],
        ))

        # Best-effort initial owner resolution. We only assign self._owner
        # if the handler hasn't already observed a NameOwnerChanged during
        # this await — otherwise the handler's value is fresher.
        try:
            resolved = await self._resolve_owner(bus)
            if self._owner is None:
                self._owner = resolved
        except ConnectionError:
            # Extension not running. self._owner stays whatever the handler
            # set (None if no NameOwnerChanged has arrived yet).
            pass

        await bus.call(Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[
                f"type='signal',"
                f"interface='{INTERFACE}',"
                f"member='WorkspaceSwitched',"
                f"path='{OBJECT_PATH}'"
            ],
        ))

    async def stop(self) -> None:
        if self._bus:
            self._bus.disconnect()
            self._bus = None

    async def _get_bus(self):
        if self._bus is None:
            self._bus = await MessageBus(bus_type=BusType.SESSION).connect()
        return self._bus

    async def _resolve_owner(self, bus):
        """Look up the unique connection name currently owning BUS_NAME."""
        reply = await bus.call(Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="GetNameOwner",
            signature="s",
            body=[BUS_NAME],
        ))
        if reply.message_type == MessageType.ERROR:
            raise ConnectionError(
                "GNOME extension not running. Is it installed and enabled?"
            )
        return reply.body[0]
