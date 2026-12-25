"""Desktop notifications for holder alerts, built without Qt; the transports live in ``app/qt``.

Inside the Flatpak the app has no sound device and no direct access to the notification server,
so it asks the notification portal, which every Flatpak may use. The portal plays a sound only
from interface version 2, and older portals may refuse a key they do not know, so ``sound`` is
sent only to version 2 or later. Outside a Flatpak the host's notification server is called
directly and plays the named sound itself.

Every failure (no session bus, no server, an error reply, a missing tool) is swallowed: the app
goes on silently, with one debug line in the log.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from opticfilm_linux.app.holder_alert import HELP, Alert
from opticfilm_linux.app.sandbox import FLATPAK_INFO

log = logging.getLogger(__name__)

APP_ID = "io.github.bearyjd.OpticFilmLinux"  # the icon name, as installed by the Flatpak
APP_NAME = "OpticFilm Linux"
PORTAL = (
    "org.freedesktop.portal.Desktop",
    "/org/freedesktop/portal/desktop",
    "org.freedesktop.portal.Notification",
)
NOTIFICATIONS = (
    "org.freedesktop.Notifications",
    "/org/freedesktop/Notifications",
    "org.freedesktop.Notifications",
)
PROPERTIES = "org.freedesktop.DBus.Properties"
PORTAL_SOUND_VERSION = 2
SOUNDS = {"done": "complete", HELP: "dialog-warning"}  # freedesktop sound theme names
GDBUS_TIMEOUT_S = 10


@dataclass(frozen=True)
class Byte:
    """A D-Bus byte (``y``), which a plain Python int is not."""

    value: int


@dataclass(frozen=True)
class Call:
    service: str
    path: str
    interface: str
    method: str
    args: tuple


Reply = Callable[[tuple], None]
Fail = Callable[[str], None]


class Transport(Protocol):
    def call(self, call: Call, reply: Reply, fail: Fail) -> None:
        """Send without waiting; later exactly one of ``reply`` or ``fail`` may run."""


def portal_call(alert: Alert, version: int) -> Call:
    body: dict[str, Any] = {
        "title": alert.title,
        "body": alert.body,
        "priority": "high" if alert.kind == HELP else "normal",
    }
    if version >= PORTAL_SOUND_VERSION:
        body["sound"] = "default"
    return Call(*PORTAL, "AddNotification", (f"holder-{alert.kind}", body))


def portal_version_call() -> Call:
    return Call(PORTAL[0], PORTAL[1], PROPERTIES, "Get", (PORTAL[2], "version"))


def notify_call(alert: Alert, replaces_id: int) -> Call:
    hints = {
        "sound-name": SOUNDS.get(alert.kind, "complete"),
        "urgency": Byte(2 if alert.kind == HELP else 1),
    }
    args = (APP_NAME, replaces_id, APP_ID, alert.title, alert.body, [], hints, -1)
    return Call(*NOTIFICATIONS, "Notify", args)


def gvariant_text(value: Any) -> str:
    """One argument in the text form ``gdbus call`` reads (it learns the outer types itself)."""
    if isinstance(value, Byte):
        return f"byte {value.value}"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(value, dict):
        items = ", ".join(f"{gvariant_text(k)}: <{gvariant_text(v)}>" for k, v in value.items())
        return "{" + items + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(gvariant_text, value)) + "]" if value else "@as []"
    raise TypeError(f"cannot send {value!r}")


def gdbus_arguments(call: Call) -> list[str]:
    """``--`` ends the options: without it gdbus reads Notify's last argument, ``-1``, as one."""
    return [
        "call",
        "--session",
        "--timeout",
        str(GDBUS_TIMEOUT_S),
        "--dest",
        call.service,
        "--object-path",
        call.path,
        "--method",
        f"{call.interface}.{call.method}",
        "--",
        *map(gvariant_text, call.args),
    ]


def parse_uint_reply(text: str) -> tuple[int, ...]:
    """``(uint32 42,)`` from gdbus, as ``(42,)``; anything else gives ``()``."""
    return tuple(int(n) for n in re.findall(r"uint32 (\d+)", text))


def _unwrap(value: Any) -> Any:
    """QtDBus hands a property back inside a QDBusVariant."""
    variant = getattr(value, "variant", None)
    return variant() if callable(variant) else value


def _first_int(args: tuple) -> int | None:
    try:
        return int(_unwrap(args[0]))
    except (IndexError, TypeError, ValueError):
        return None


class Notifier:
    """Sends each alert as a desktop notification; a new one replaces the last of its kind."""

    def __init__(
        self,
        *,
        portal: Transport | None,
        host: Transport | None,
        flatpak_info: str = FLATPAK_INFO,
    ) -> None:
        self._sandboxed = Path(flatpak_info).exists()
        self._transport = portal if self._sandboxed else host
        self._version: int | None = None  # the portal's, once known
        self._asking = False
        self._waiting: dict[str, Alert] = {}  # per kind, while the version is asked
        self._ids: dict[str, int] = {}  # per kind: the server's id, to replace it
        self._logged = False
        self._closed = False

    def close(self) -> None:
        self._closed = True

    def send(self, alert: Alert) -> None:
        if self._closed or self._transport is None:
            return
        if not self._sandboxed:
            self._call(notify_call(alert, self._ids.get(alert.kind, 0)), self._noted(alert.kind))
        elif self._version is not None:
            self._call(portal_call(alert, self._version), lambda _args: None)
        else:
            self._waiting[alert.kind] = alert
            if not self._asking:
                self._asking = True
                self._call(portal_version_call(), self._got_version, self._no_version)

    def _noted(self, kind: str) -> Reply:
        def reply(args: tuple) -> None:
            ident = _first_int(args)
            if ident is not None:
                self._ids[kind] = ident

        return reply

    def _got_version(self, args: tuple) -> None:
        self._version = _first_int(args) or 1
        self._flush_waiting()

    def _no_version(self, message: str) -> None:
        self._failed(message)
        self._version = 1  # an old or odd portal: notify without the sound key
        self._flush_waiting()

    def _flush_waiting(self) -> None:
        self._asking = False
        waiting, self._waiting = self._waiting, {}
        for alert in waiting.values():
            self.send(alert)

    def _call(self, call: Call, reply: Reply, fail: Fail | None = None) -> None:
        try:
            self._transport.call(call, self._guarded(reply), fail or self._failed)
        except Exception as exc:  # noqa: BLE001 - a notification must never break the app
            (fail or self._failed)(str(exc))

    def _guarded(self, reply: Reply) -> Reply:
        def run(args: tuple) -> None:
            try:
                reply(args)
            except Exception as exc:  # noqa: BLE001
                self._failed(str(exc))

        return run

    def _failed(self, message: str) -> None:
        if not self._logged:
            self._logged = True
            log.debug("desktop notification not sent: %s", message)
