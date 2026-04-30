"""Tests for the platform abstraction layer."""

import sys
import pytest
from platforms import get_source, WorkspaceSource


class TestGetSource:
    def test_linux_returns_gnome_source(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        # This will try to import dbus_next which may not be installed,
        # but we can at least verify the import path is correct
        try:
            source = get_source()
            assert isinstance(source, WorkspaceSource)
        except ImportError:
            pytest.skip("dbus-next not installed")

    def test_darwin_raises_not_implemented(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        with pytest.raises(NotImplementedError):
            get_source()

    def test_unknown_platform_raises(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        with pytest.raises(RuntimeError, match="Unsupported platform"):
            get_source()
