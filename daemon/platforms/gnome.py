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
        self._handler = None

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
        await bus.call(Message(
            destination="org.freedesktop.DBus",
            path="/org/freedesktop/DBus",
            interface="org.freedesktop.DBus",
            member="AddMatch",
            signature="s",
            body=[
                f"type='signal',"
                f"interface='{INTERFACE}',"
                f"member='WorkspaceSwitched'"
            ],
        ))

        def handler(msg):
            if (msg.message_type == MessageType.SIGNAL
                    and msg.member == "WorkspaceSwitched"):
                old_idx, new_idx, _timestamp = msg.body
                on_switch(int(old_idx), int(new_idx))

        bus.add_message_handler(handler)
        self._handler = handler

    async def stop(self) -> None:
        if self._bus:
            self._bus.disconnect()
            self._bus = None

    async def _get_bus(self):
        if self._bus is None:
            self._bus = await MessageBus(bus_type=BusType.SESSION).connect()
        return self._bus
