"""The real ``gdbus`` reads the arguments the app builds, on a private bus with a fake server.

Outside the Flatpak the app runs ``gdbus call``. These tests run that same command against a
``dbus-daemon`` of their own (``fake_dbus.private_bus``): no desktop notification is shown, no
sound plays and the desktop's session bus is never used. The address is given to the child only.
Skipped where ``gdbus`` or ``dbus-daemon`` is not installed.
"""

import os
import shutil
import subprocess

import pytest

from fake_dbus import FakeNotifications, private_bus
from opticfilm_linux.app.holder_alert import HELP, Alert, done_alert
from opticfilm_linux.app.notify import (
    APP_ID,
    APP_NAME,
    Notifier,
    gdbus_arguments,
    notify_call,
    parse_uint_reply,
)

pytestmark = pytest.mark.skipif(
    shutil.which("gdbus") is None or shutil.which("dbus-daemon") is None,
    reason="needs gdbus and dbus-daemon",
)


@pytest.fixture
def bus(tmp_path):
    """(address, server): a private bus and the fake notification server on it."""
    with private_bus(tmp_path) as address:
        server = FakeNotifications(address)
        try:
            yield address, server
        finally:
            server.close()


def _gdbus(address: str, args: list[str], home) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home)}
    env["DBUS_SESSION_BUS_ADDRESS"] = address  # the private bus, for the child only
    return subprocess.run(["gdbus", *args], env=env, capture_output=True, text=True, timeout=30)


def test_a_done_alert_reaches_the_server_with_every_argument(bus, tmp_path):
    address, server = bus
    sent = _gdbus(address, gdbus_arguments(notify_call(done_alert(3), 0)), tmp_path)
    assert sent.returncode == 0, sent.stderr
    assert parse_uint_reply(sent.stdout) == (41,)
    alert = done_alert(3)
    hints = {"sound-name": ("s", "complete"), "urgency": ("y", 1)}
    assert server.calls == [(APP_NAME, 0, APP_ID, alert.title, alert.body, [], hints, -1)]


def test_a_help_alert_with_quotes_replaces_and_is_critical(bus, tmp_path):
    address, server = bus
    alert = Alert(HELP, "It's \\ a 'test'", "Line one.\nLine two.")
    sent = _gdbus(address, gdbus_arguments(notify_call(alert, 41)), tmp_path)
    assert sent.returncode == 0, sent.stderr
    (call,) = server.calls
    assert call[1] == 41 and call[3:5] == (alert.title, alert.body)
    assert call[6] == {"sound-name": ("s", "dialog-warning"), "urgency": ("y", 2)}


class SubprocessTransport:
    """``GdbusTransport`` without Qt: runs gdbus and waits."""

    def __init__(self, address: str, home) -> None:
        self.address, self.home = address, home

    def call(self, call, reply, fail) -> None:
        sent = _gdbus(self.address, gdbus_arguments(call), self.home)
        if sent.returncode == 0:
            reply(parse_uint_reply(sent.stdout))
        else:
            fail(sent.stderr)


def test_the_notifier_replaces_its_last_notification_through_gdbus(bus, tmp_path):
    address, server = bus
    notifier = Notifier(
        portal=None,
        host=SubprocessTransport(address, tmp_path),
        flatpak_info=str(tmp_path / "no-flatpak-info"),
    )
    notifier.send(done_alert(1))
    notifier.send(done_alert(2))
    assert [call[1] for call in server.calls] == [0, 41]
