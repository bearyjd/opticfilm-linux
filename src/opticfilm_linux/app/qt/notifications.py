"""The two ways a holder alert reaches the desktop; both send without waiting.

Inside the Flatpak: the notification portal over QtDBus (its arguments are only strings and a
string map, which QtDBus marshals exactly). Outside: ``gdbus call`` to the host's notification
server, because ``Notify`` needs unsigned and byte arguments that PySide6's QtDBus cannot
produce from Python. Either one failing (no bus, no QtDBus, no gdbus) is reported to the
``Notifier``, which stays silent.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QProcess

from opticfilm_linux.app.notify import (
    Call,
    Fail,
    Notifier,
    Reply,
    gdbus_arguments,
    parse_uint_reply,
)


class QtDbusTransport(QObject):
    """Session-bus calls through QtDBus; each reply arrives on the Qt thread."""

    def call(self, call: Call, reply: Reply, fail: Fail) -> None:
        from PySide6.QtDBus import (  # noqa: PLC0415 - optional module: a missing one is a failure
            QDBusConnection,
            QDBusMessage,
            QDBusPendingCallWatcher,
        )

        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            fail("no session bus")
            return
        message = QDBusMessage.createMethodCall(
            call.service, call.path, call.interface, call.method
        )
        message.setArguments(list(call.args))
        watcher = QDBusPendingCallWatcher(bus.asyncCall(message), self)
        watcher.finished.connect(lambda w: self._finished(w, reply, fail))

    @staticmethod
    def _finished(watcher, reply: Reply, fail: Fail) -> None:
        try:
            if watcher.isError():
                fail(watcher.error().message() or "error reply")
            else:
                reply(tuple(watcher.reply().arguments()))
        finally:
            watcher.deleteLater()


class GdbusTransport(QObject):
    """One ``gdbus call`` process per notification; ``gdbus`` times out by itself."""

    def call(self, call: Call, reply: Reply, fail: Fail) -> None:
        process = QProcess(self)
        done = {"reported": False}

        def report(ok: bool, text: str) -> None:
            if done["reported"]:
                return
            done["reported"] = True
            if ok:
                reply(parse_uint_reply(text))
            else:
                fail(text or "gdbus failed")
            process.deleteLater()

        def finished(code: int, _status) -> None:
            out = bytes(process.readAllStandardOutput().data()).decode(errors="replace")
            err = bytes(process.readAllStandardError().data()).decode(errors="replace")
            report(code == 0, out if code == 0 else err.strip())

        process.finished.connect(finished)
        process.errorOccurred.connect(lambda _e: report(False, process.errorString()))
        process.start("gdbus", gdbus_arguments(call))


def desktop_notifier(parent: QObject | None = None) -> Notifier:
    """The app's real notifier: the portal in a Flatpak, the host's server outside."""
    return Notifier(portal=QtDbusTransport(parent), host=GdbusTransport(parent))
