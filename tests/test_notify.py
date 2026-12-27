"""The desktop notification for a holder alert: what is sent, and where, with a fake bus.

Nothing here reaches a real session bus: every transport is a recorder.
"""

import logging

import pytest

from opticfilm_linux.app.holder_alert import DONE, HELP, Alert
from opticfilm_linux.app.notify import (
    NOTIFICATIONS,
    PORTAL,
    Byte,
    Call,
    Notifier,
    gdbus_arguments,
    gvariant_text,
    notify_call,
    parse_uint_reply,
    portal_call,
    portal_version_call,
)

DONE_ALERT = Alert(DONE, "Holder 3 is done", "Holder 3 is scanned. Take it out.")
HELP_ALERT = Alert(HELP, "The scanner needs you", "The scan of holder 3 did not finish.")


class Recorder:
    """A transport that answers only when the test says so."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[Call, object, object]] = []
        self.error = error

    def call(self, call, reply, fail) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append((call, reply, fail))

    def methods(self) -> list[str]:
        return [c.method for c, _r, _f in self.calls]


@pytest.fixture
def flatpak_info(tmp_path):
    path = tmp_path / ".flatpak-info"
    path.write_text("[Application]\nname=io.github.bearyjd.OpticFilmLinux\n")
    return path


def _notifier(info, portal=None, host=None):
    portal = portal or Recorder()
    host = host or Recorder()
    return Notifier(portal=portal, host=host, flatpak_info=str(info)), portal, host


# -- message construction --------------------------------------------------------------------


def test_portal_v1_has_no_sound_key():
    call = portal_call(DONE_ALERT, version=1)
    assert (call.service, call.path, call.interface) == PORTAL
    assert call.method == "AddNotification"
    ident, body = call.args
    assert ident == "holder-done"
    assert body == {"title": DONE_ALERT.title, "body": DONE_ALERT.body, "priority": "normal"}


def test_portal_v2_asks_for_the_default_sound():
    _ident, body = portal_call(DONE_ALERT, version=2).args
    assert body["sound"] == "default"


def test_portal_help_is_high_priority_with_its_own_id():
    ident, body = portal_call(HELP_ALERT, version=2).args
    assert ident == "holder-help" and body["priority"] == "high"


def test_portal_version_is_read_from_the_properties_interface():
    call = portal_version_call()
    assert (call.service, call.path) == PORTAL[:2]
    assert call.interface == "org.freedesktop.DBus.Properties" and call.method == "Get"
    assert call.args == (PORTAL[2], "version")


def test_freedesktop_done_plays_complete_at_normal_urgency():
    call = notify_call(DONE_ALERT, replaces_id=0)
    assert (call.service, call.path, call.interface) == NOTIFICATIONS
    assert call.method == "Notify"
    app, replaces, icon, title, body, actions, hints, timeout = call.args
    assert app == "OpticFilm Linux" and replaces == 0 and icon
    assert (title, body, actions, timeout) == (DONE_ALERT.title, DONE_ALERT.body, [], -1)
    assert hints == {"sound-name": "complete", "urgency": Byte(1)}


def test_freedesktop_help_warns_and_is_critical():
    hints = notify_call(HELP_ALERT, replaces_id=9).args[6]
    assert hints == {"sound-name": "dialog-warning", "urgency": Byte(2)}
    assert notify_call(HELP_ALERT, replaces_id=9).args[1] == 9


def test_gvariant_text_quotes_and_types():
    assert gvariant_text("it's") == "'it\\'s'"
    assert gvariant_text("a\\b") == "'a\\\\b'"
    assert gvariant_text(7) == "7"
    assert gvariant_text(-1) == "-1"
    assert gvariant_text([]) == "@as []"
    assert gvariant_text(Byte(2)) == "byte 2"
    assert gvariant_text({"sound-name": "complete", "urgency": Byte(1)}) == (
        "{'sound-name': <'complete'>, 'urgency': <byte 1>}"
    )


def test_gdbus_arguments_name_the_method_and_time_out():
    args = gdbus_arguments(notify_call(DONE_ALERT, replaces_id=0))
    assert args[:2] == ["call", "--session"]
    assert args[args.index("--dest") + 1] == "org.freedesktop.Notifications"
    assert args[args.index("--method") + 1] == "org.freedesktop.Notifications.Notify"
    assert "--timeout" in args
    assert args[-1] == "-1" and args[-3] == "@as []"


@pytest.mark.parametrize(
    ("text", "expected"), [("(uint32 42,)\n", (42,)), ("", ()), ("garbage", ())]
)
def test_parse_uint_reply(text, expected):
    assert parse_uint_reply(text) == expected


# -- where it goes ---------------------------------------------------------------------------


def test_outside_a_flatpak_the_host_server_is_called(tmp_path):
    notifier, portal, host = _notifier(tmp_path / "absent")
    notifier.send(DONE_ALERT)
    assert portal.calls == [] and host.methods() == ["Notify"]


def test_the_same_kind_replaces_the_previous_notification(tmp_path):
    notifier, _portal, host = _notifier(tmp_path / "absent")
    notifier.send(DONE_ALERT)
    _call, reply, _fail = host.calls[0]
    reply((17,))
    notifier.send(DONE_ALERT)
    notifier.send(HELP_ALERT)
    assert host.calls[1][0].args[1] == 17
    assert host.calls[2][0].args[1] == 0  # another kind is its own notification


def test_inside_a_flatpak_the_version_is_asked_once_then_v1_has_no_sound(flatpak_info):
    notifier, portal, host = _notifier(flatpak_info)
    notifier.send(DONE_ALERT)
    assert host.calls == [] and portal.methods() == ["Get"]
    portal.calls[0][1]((1,))
    assert portal.methods() == ["Get", "AddNotification"]
    assert "sound" not in portal.calls[1][0].args[1]
    notifier.send(HELP_ALERT)
    assert portal.methods() == ["Get", "AddNotification", "AddNotification"]


def test_inside_a_flatpak_v2_plays_the_sound(flatpak_info):
    notifier, portal, _host = _notifier(flatpak_info)
    notifier.send(DONE_ALERT)

    class Wrapped:  # QtDBus hands a property back inside a variant
        def variant(self):
            return 2

    portal.calls[0][1]((Wrapped(),))
    assert portal.calls[1][0].args[1]["sound"] == "default"


def test_alerts_while_the_version_is_asked_send_only_the_latest_of_each_kind(flatpak_info):
    notifier, portal, _host = _notifier(flatpak_info)
    notifier.send(DONE_ALERT)
    notifier.send(Alert(DONE, "Holder 4 is done", "Holder 4 is scanned."))
    assert portal.methods() == ["Get"]
    portal.calls[0][1]((2,))
    sent = [c.args[1]["title"] for c, _r, _f in portal.calls[1:]]
    assert sent == ["Holder 4 is done"]


def test_an_unreadable_version_still_notifies_without_sound(flatpak_info):
    notifier, portal, _host = _notifier(flatpak_info)
    notifier.send(DONE_ALERT)
    portal.calls[0][2]("No such interface")
    assert portal.methods() == ["Get", "AddNotification"]
    assert "sound" not in portal.calls[1][0].args[1]


# -- failures are silent ---------------------------------------------------------------------


def test_an_error_reply_is_swallowed_and_logged_once(tmp_path, caplog):
    notifier, _portal, host = _notifier(tmp_path / "absent")
    caplog.set_level(logging.DEBUG, logger="opticfilm_linux.app.notify")
    for _ in range(3):
        notifier.send(DONE_ALERT)
        host.calls[-1][2]("org.freedesktop.DBus.Error.ServiceUnknown")
    assert sum("notification" in r.getMessage().lower() for r in caplog.records) == 1
    assert all(r.levelno <= logging.DEBUG for r in caplog.records)


def test_a_transport_that_raises_is_swallowed(tmp_path):
    notifier, _p, _h = _notifier(tmp_path / "absent", host=Recorder(RuntimeError("no bus")))
    notifier.send(DONE_ALERT)  # no exception


def test_a_garbled_reply_is_swallowed(tmp_path):
    notifier, _portal, host = _notifier(tmp_path / "absent")
    notifier.send(DONE_ALERT)
    host.calls[0][1](("not a number",))
    notifier.send(DONE_ALERT)
    assert host.calls[1][0].args[1] == 0


def test_no_transport_at_all_sends_nothing(tmp_path):
    notifier = Notifier(portal=None, host=None, flatpak_info=str(tmp_path / "absent"))
    notifier.send(DONE_ALERT)  # no exception


def test_after_close_nothing_is_sent(tmp_path):
    notifier, _portal, host = _notifier(tmp_path / "absent")
    notifier.close()
    notifier.send(HELP_ALERT)
    assert host.calls == []
