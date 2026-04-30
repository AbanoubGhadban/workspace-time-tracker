"""Platform abstraction for workspace event detection.

Each platform implements WorkspaceSource:
  - gnome.py: GNOME/Wayland via D-Bus (talks to our Shell extension)
  - (future) macos.py: macOS Spaces via PyObjC + CoreGraphics

To add a new platform:
  1. Create a new module (e.g., macos.py)
  2. Implement WorkspaceSource
  3. Add the platform to get_source() below
"""

import sys
from abc import ABC, abstractmethod


class WorkspaceSource(ABC):
    """Abstract interface for detecting workspace switches."""

    @abstractmethod
    async def get_active_workspace(self) -> int:
        """Return the current workspace index (0-based)."""

    @abstractmethod
    async def subscribe(self, on_switch) -> None:
        """Subscribe to workspace switch events.

        on_switch(old_index: int, new_index: int, timestamp_ms: float | None)
        is called on every switch. timestamp_ms is the platform-reported time
        of the switch in milliseconds since epoch (or None if unavailable).
        """

    @abstractmethod
    async def stop(self) -> None:
        """Disconnect and clean up."""


def get_source() -> WorkspaceSource:
    """Return the appropriate WorkspaceSource for the current platform."""
    if sys.platform == "linux":
        from .gnome import GnomeSource
        return GnomeSource()
    elif sys.platform == "darwin":
        raise NotImplementedError(
            "macOS support not yet implemented. "
            "See: https://github.com/AbanoubGhadban/workspace-time-tracker/issues/2"
        )
    else:
        raise RuntimeError(f"Unsupported platform: {sys.platform}")
