"""Load & scan in the window: the setting, the control, Enter, the phase text and the close wait.

Run with: QT_QPA_PLATFORM=offscreen pytest -m qt tests/qt/test_load_and_scan_ui.py
"""
# ruff: noqa: F811

import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

from PySide6.QtCore import (  # noqa: E402
    QCoreApplication,
    QEvent,
    QLibraryInfo,
    QObject,
    QPointF,
    Qt,
    QUrl,
)
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from test_follow_ui import overflow_open  # noqa: E402
from test_qt_smoke import _wait, qapp  # noqa: E402, F401

from opticfilm_linux.app import prefs as preferences  # noqa: E402
from opticfilm_linux.app.controller import Controller  # noqa: E402
from opticfilm_linux.app.prefs import MemoryPrefs  # noqa: E402
from opticfilm_linux.app.qt.app import create_engine  # noqa: E402
from opticfilm_linux.app.qt.bridge import Bridge  # noqa: E402
from opticfilm_linux.app.qt.images import PreviewProvider  # noqa: E402
from opticfilm_linux.app.workflow_settings import startup_switches  # noqa: E402
from opticfilm_linux.scanner.base import ScannerStatus  # noqa: E402
from opticfilm_linux.scanner.fake import FakeScanner  # noqa: E402

ENV = "OPTICFILM_LOAD_AND_SCAN"
LABEL = "Holder latched – Load & scan"
THEME = "QT_QPA_PLATFORMTHEME"
ENTERS = (
    (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
    (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
)


class LoadScanner(FakeScanner):
    """READY until ejected, NOT_READY until loaded; a load turns it READY unless held back."""

    def __init__(self, sweep_dir):
        super().__init__(sweep_dir)
        self.usb_address = (1, 2)
        self.calls: list[str] = []
        self.current = ScannerStatus.READY
        self.after_load = ScannerStatus.READY
        self.scans = 0

    def status(self):
        return self.current

    def eject(self):
        self.calls.append("eject")
        self.eject_outcome = "ejected"
        self.current = ScannerStatus.NOT_READY

    def load_next_strip(self):
        self.calls.append("load")
        super().load_next_strip()
        self.current = self.after_load

    def scan_holder(self, settings):
        self.scans += 1
        return super().scan_holder(settings)


@pytest.fixture
def window(qapp, sweep600_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))  # the marker and latch files
    for name in (ENV, "OPTICFILM_NEXT_STRIP", "OPTICFILM_AUTO_EJECT", "OPTICFILM_SKIP_EMPTY"):
        monkeypatch.delenv(name, raising=False)
    made = []

    def build(prefs=None, **env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        prefs = prefs or MemoryPrefs()
        scanner = LoadScanner(sweep600_dir)
        controller = Controller(lambda _dpi: scanner, next_strip=True, **startup_switches(prefs))
        bridge = Bridge(controller, prefs, demo_dpi=600)
        provider = PreviewProvider(lambda n, p, k: controller.preview_path(n, p, k))
        engine, warnings = create_engine(bridge, provider, size=(1220, 780))
        made.append((bridge, engine, warnings))
        batch_dir = tmp_path / f"b{len(made)}"
        batch_dir.mkdir()
        parent = QUrl.fromLocalFile(str(batch_dir)).toString()
        bridge.newBatch(parent, "LS", "", "", 600)
        _wait(bridge, lambda: bridge.hasBatch and bridge.canScan)
        root = engine.rootObjects()[0]
        root.findChild(QQuickItem, "mainPage").forceActiveFocus()
        _wait_out_double_enter()  # a new page ignores Enter for a double-click interval
        return bridge, root, scanner, prefs

    yield build
    for bridge, engine, warnings in made:
        assert warnings == []
        bridge.shutdown()
        engine.deleteLater()


def _item(root, name):
    item = root.findChild(QObject, name)
    assert item is not None, name
    return item


def _visible(root, name):
    item = root.findChild(QObject, name)
    return item is not None and bool(item.property("visible"))


def _enter(root, key=Qt.Key.Key_Return, repeat=False, modifiers=Qt.KeyboardModifier.NoModifier):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(root, QKeyEvent(kind, key, modifiers, "\r", repeat))
    QTest.qWait(30)


def _both_enters(root, repeat=False):
    _enter(root, repeat=repeat)
    _enter(root, Qt.Key.Key_Enter, repeat, Qt.KeyboardModifier.KeypadModifier)


def _focus_page(root):
    root.findChild(QQuickItem, "mainPage").forceActiveFocus()
    QTest.qWait(30)


def _force(bridge, **fields):
    """Pin the state (the poll timer is stopped so nothing overwrites it)."""
    bridge._timer.stop()
    bridge._state = dataclasses.replace(bridge._state, **fields)
    bridge.changed.emit()
    QTest.qWait(30)


def _record(bridge, monkeypatch):
    log: list[str] = []
    controller = bridge._controller
    monkeypatch.setattr(controller, "load_and_scan", lambda: log.append("load_and_scan"))
    monkeypatch.setattr(controller, "scan", lambda: log.append("scan"))
    monkeypatch.setattr(controller, "load_next_holder", lambda: log.append("load"))
    monkeypatch.setattr(controller, "first_load", lambda: log.append("first_load"))
    monkeypatch.setattr(controller, "first_load_done", lambda: log.append("first_load_done"))
    monkeypatch.setattr(controller, "eject_holder", lambda: log.append("eject"))
    monkeypatch.setattr(controller, "finish_box", lambda next_box: log.append("finish"))
    return log


def _released(bridge, scanner):
    """Eject in the app, so the chain may start (RELEASED + a fresh NOT_READY)."""
    bridge.ejectHolder()
    _wait(
        bridge, lambda: scanner.calls == ["eject"] and bridge.holderLatchText.endswith("released")
    )
    scanner.calls.clear()


# -- off by default ---------------------------------------------------------------------------


def test_off_on_a_fresh_profile_hides_the_control_and_enter_does_nothing(window):
    bridge, root, scanner, prefs = window()
    assert bridge.loadAndScanEnabled is False
    assert preferences.read_switch(prefs, preferences.LOAD_AND_SCAN_KEY) is False
    _released(bridge, scanner)
    assert not bridge.canLoadAndScan
    assert not _visible(root, "loadAndScanButton")
    assert _item(root, "primaryActionButton").property("text") != LABEL
    _enter(root)
    _enter(root, Qt.Key.Key_Enter, modifiers=Qt.KeyboardModifier.KeypadModifier)
    QTest.qWait(300)
    assert scanner.calls == []
    assert scanner.load_calls == 0


def test_the_switch_saves_the_setting_and_shows_the_control_live(window):
    bridge, root, scanner, prefs = window()
    _released(bridge, scanner)
    bridge.setLoadAndScan(True)
    assert preferences.read_switch(prefs, preferences.LOAD_AND_SCAN_KEY) is True
    _wait(bridge, lambda: bridge.canLoadAndScan)
    assert _visible(root, "loadAndScanButton")
    assert _item(root, "loadAndScanButton").property("enabled")
    assert _item(root, "primaryActionButton").property("text") == LABEL
    bridge.setLoadAndScan(False)
    assert preferences.read_switch(prefs, preferences.LOAD_AND_SCAN_KEY) is False
    _wait(bridge, lambda: not bridge.canLoadAndScan)
    assert not _visible(root, "loadAndScanButton")


def test_a_saved_setting_is_used_at_the_next_start(window):
    prefs = MemoryPrefs()
    preferences.remember_switch(prefs, preferences.LOAD_AND_SCAN_KEY, True)
    bridge, root, _scanner, _prefs = window(prefs)
    assert bridge.loadAndScanEnabled is True
    assert _visible(root, "loadAndScanButton")
    assert not _item(root, "loadAndScanButton").property("enabled")  # not RELEASED yet


@pytest.mark.parametrize(("value", "on"), [("1", True), ("0", False)])
def test_the_environment_decides_and_locks_the_switch(window, value, on):
    prefs = MemoryPrefs()
    preferences.remember_switch(prefs, preferences.LOAD_AND_SCAN_KEY, not on)
    bridge, root, _scanner, _prefs = window(prefs, OPTICFILM_LOAD_AND_SCAN=value)
    assert bridge.loadAndScanEnabled is on
    assert bridge.loadAndScanLockedBy == ENV
    bridge.setLoadAndScan(not on)
    assert bridge.loadAndScanEnabled is on
    assert preferences.read_switch(prefs, preferences.LOAD_AND_SCAN_KEY) is (not on)  # unchanged
    root.findChild(QObject, "workflowSettingsDialog").open()
    QTest.qWait(100)
    assert not _item(root, "loadAndScanSwitch").property("enabled")
    assert _visible(root, "loadAndScanSettingLocked")


# -- Enter --------------------------------------------------------------------------------------


def test_enter_with_the_setting_off_does_nothing_even_if_the_gate_says_yes(window, monkeypatch):
    bridge, root, _scanner, _prefs = window()
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=False, can_load_and_scan=True)
    _both_enters(root)
    assert log == []


BOTH_ENTERS = pytest.mark.parametrize(
    ("key", "modifiers"),
    [
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
    ],
    ids=["return", "keypad enter"],
)


@pytest.mark.parametrize("switched_on", [False, True])
def test_enter_never_loads_or_first_loads(window, monkeypatch, switched_on):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(switched_on)
    log = _record(bridge, monkeypatch)
    gates = {"can_load_next": True, "can_first_load": True, "can_eject": True}
    _force(bridge, can_scan=False, can_load_and_scan=False, **gates)
    _both_enters(root)
    assert log == []
    _force(bridge, can_scan=True, can_load_and_scan=False, **gates)
    _both_enters(root)
    assert log == ["scan", "scan"]


@BOTH_ENTERS
def test_enter_scans_when_scan_is_the_main_button(window, monkeypatch, key, modifiers):
    bridge, root, _scanner, _prefs = window()
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=True, can_load_and_scan=False, can_load_next=True)
    assert _item(root, "primaryActionButton").property("text") == "Scan"
    assert _item(root, "primaryActionButton").property("enabled")
    _enter(root, key, modifiers=modifiers)
    assert log == ["scan"]


@BOTH_ENTERS
def test_enter_prefers_scan_over_load_and_scan(window, monkeypatch, key, modifiers):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=True, can_load_and_scan=True)
    _enter(root, key, modifiers=modifiers)
    assert log == ["scan"]


@BOTH_ENTERS
def test_enter_load_and_scan_when_it_is_the_main_button(window, monkeypatch, key, modifiers):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=False, can_load_and_scan=True, can_load_next=True)
    _enter(root, key, modifiers=modifiers)
    assert log == ["load_and_scan"]


@pytest.mark.parametrize(
    "fields",
    [{"can_load_and_scan": False}, {"readonly": True}],
    ids=["gate closed", "read-only"],
)
def test_enter_does_nothing_when_refused(window, monkeypatch, fields):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, **{"can_scan": False, "can_load_and_scan": True, **fields})
    _both_enters(root)
    assert log == []
    assert bridge._controller._banner is None  # Enter refuses silently


@pytest.mark.parametrize("can_load_and_scan", [False, True])
def test_enter_readonly_does_nothing(window, monkeypatch, can_load_and_scan):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    gates = {"can_scan": True, "can_load_and_scan": can_load_and_scan}
    _force(bridge, readonly=True, **gates)
    _both_enters(root)
    assert log == []
    _force(bridge, readonly=False, **gates)
    _enter(root)
    assert log == ["scan"]


@pytest.mark.parametrize("can_scan", [True, False])
def test_held_enter_does_not_scan(window, monkeypatch, can_scan):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=can_scan, can_load_and_scan=True)
    _both_enters(root, repeat=True)
    assert log == []
    _enter(root)
    assert log == ["scan" if can_scan else "load_and_scan"]


@pytest.mark.parametrize("can_scan", [True, False])
def test_enter_in_a_text_field_does_not_scan(window, monkeypatch, can_scan):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=can_scan, can_load_and_scan=True)
    field = root.findChild(QQuickItem, "metaDescription")
    assert field is not None
    for typed in ("", "x"):  # an untouched field, and one whose Enter saves what was typed
        for key, modifiers in ENTERS:
            field.forceActiveFocus()
            QTest.qWait(30)
            if typed:
                QTest.keyClick(root, Qt.Key.Key_X)
            _enter(root, key, modifiers=modifiers)
            assert log == []
    _focus_page(root)
    _wait_out_double_enter()
    _enter(root)
    assert log == ["scan" if can_scan else "load_and_scan"]


@pytest.mark.parametrize("name", ["ejectButton", "loadAndScanButton"])
def test_enter_on_eject_or_load_and_scan_with_the_focus_starts_nothing(window, monkeypatch, name):
    """Tab to Eject, then Enter: the key is about that button, never a motor chain."""
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=True, can_load_and_scan=True, can_eject=True)
    _tab_to(root, name)
    _both_enters(root)
    assert log == []


def _tab_to(root, name):
    """Tab until the named control has the focus, as an owner would reach it."""
    target = root.findChild(QQuickItem, name)
    assert target is not None, name
    for _ in range(80):
        if target.hasActiveFocus():
            return
        QTest.keyClick(root, Qt.Key.Key_Tab)
    raise AssertionError(f"Tab never reached {name}")


def _open_finish_dialog(bridge, root):
    dialog = _item(root, "finishBoxDialog")
    dialog.open()
    _wait(bridge, lambda: dialog.property("opened"), label="finish dialog")


def _open_overflow(bridge, root):
    overflow_open(bridge, root)
    page = _item(root, "mainPage")
    _wait(bridge, lambda: page.property("ownerEditing"), label="overflow menu")
    QTest.qWait(300)  # the enter transition


@pytest.mark.parametrize(
    "setup",
    [lambda _bridge, root: _tab_to(root, "ejectButton"), _open_finish_dialog, _open_overflow],
    ids=["eject focused by Tab", "finish box dialog", "overflow menu"],
)
def test_enter_on_focused_button_or_open_dialog_does_not_scan(window, monkeypatch, setup):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=True, can_load_and_scan=True, can_eject=True, can_finish_box=True)
    _enter(root)
    assert log == ["scan"]  # from the review, Enter scans
    log.clear()
    setup(bridge, root)
    _enter(root)
    assert "scan" not in log and "load_and_scan" not in log
    assert "load" not in log and "first_load" not in log


@pytest.mark.parametrize("can_scan", [True, False])
def test_enter_that_answers_a_dialog_starts_nothing(window, monkeypatch, can_scan):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=can_scan, can_load_and_scan=True, can_finish_box=True)
    dialog = _item(root, "finishBoxDialog")
    dialog.open()
    _wait(bridge, lambda: dialog.property("opened"), label="finish dialog")
    QTest.keyClick(root, Qt.Key.Key_Return)  # answers the dialog (its focused Cancel)
    QTest.qWait(100)
    assert not dialog.property("opened")
    assert log == []


def _wait_out_double_enter():
    QTest.qWait(QGuiApplication.styleHints().mouseDoubleClickInterval() + 100)


@pytest.mark.parametrize("can_scan", [True, False])
@pytest.mark.parametrize("typed", ["", "x"])
def test_a_double_enter_in_the_description_does_not_scan(window, monkeypatch, can_scan, typed):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=can_scan, can_load_and_scan=True)
    field = root.findChild(QQuickItem, "metaDescription")
    for key, modifiers in ENTERS:
        field.forceActiveFocus()
        QTest.qWait(30)
        if typed:
            QTest.keyClick(root, Qt.Key.Key_X)
        _enter(root, key, modifiers=modifiers)  # saves and hands the focus back
        assert not field.hasActiveFocus()
        _enter(root, key, modifiers=modifiers)  # the second half of a double press
        assert log == []
        _wait_out_double_enter()
        _enter(root, key, modifiers=modifiers)  # a later, separate press
        assert log == ["scan" if can_scan else "load_and_scan"]
        log.clear()


CONFIRM_DIALOGS = (
    "reexportSelectionDialog",
    "recoverDialog",
    "rescanSelectionDialog",
    "heldReleaseDialog",
    "confirmScannerDialog",
    "finishBoxDialog",
)


@pytest.mark.parametrize("can_scan", [True, False])
@pytest.mark.parametrize("name", CONFIRM_DIALOGS)
def test_a_second_enter_right_after_a_dialog_closes_does_not_scan(
    window, monkeypatch, name, can_scan
):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    _force(bridge, can_scan=can_scan, can_load_and_scan=True, can_finish_box=True)
    dialog = _item(root, name)
    dialog.open()
    _wait(bridge, lambda: dialog.property("opened"), label=name)
    for key, modifiers in ENTERS:
        _enter(root, key, modifiers=modifiers)  # answers the dialog (its focused Cancel)
        _wait(bridge, lambda: not dialog.property("visible"), label=name + " closed")
        _enter(root, key, modifiers=modifiers)  # the second half of a double press
        assert log == []
        _wait_out_double_enter()
        _force(
            bridge, can_scan=can_scan, can_load_and_scan=True, can_finish_box=True
        )  # closing refreshed it
        _enter(root, key, modifiers=modifiers)  # a later, separate press
        assert log == ["scan" if can_scan else "load_and_scan"]
        log.clear()
        dialog.open()
        _wait(bridge, lambda: dialog.property("opened"), label=name)


# -- Enter on a focused button ---------------------------------------------------------------

NO_GATES = {
    "can_scan": False,
    "can_load_and_scan": False,
    "can_load_next": False,
    "can_first_load": False,
    "can_confirm_scanner": False,
}
# what the primary button reads, and what a click on it records (Restart opens a dialog)
PRIMARY = {
    "load next": ({"can_load_next": True}, "Load next holder", ["load"]),
    "first load": ({"can_first_load": True}, "First load…", ["first_load"]),
    "restart": ({"can_confirm_scanner": True}, "Restart scanner…", []),
}
LOAD_BUTTONS = {
    "loadNextButton": ({"can_load_next": True}, "load"),
    "firstLoadButton": ({"can_first_load": True}, "first_load"),
    "firstLoadDoneButton": (
        {"load_phase": "await_reinsert", "holder_busy": True},
        "first_load_done",
    ),
}


def _click(root, name):
    item = root.findChild(QQuickItem, name)
    assert item.isVisible() and item.isEnabled(), name
    centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
    QTest.qWait(30)


def _show_every_status_entry(root, name):
    """A short window shows one status entry; the holder latch note comes first."""
    area = root.findChild(QQuickItem, name)
    while area is not None and area.property("entryKeys") is None:
        area = area.parentItem()
    area.setProperty("expanded", True)
    QTest.qWait(30)


def _primary(window, monkeypatch, state):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    fields, label, clicked = PRIMARY[state]
    _force(bridge, **{**NO_GATES, **fields})
    assert _item(root, "primaryActionButton").property("text") == label
    return bridge, root, log, clicked, _item(root, "confirmScannerDialog")


@pytest.mark.parametrize("reach", ["tab", "click"])
@pytest.mark.parametrize("state", PRIMARY)
def test_enter_on_the_focused_primary_button_never_loads(window, monkeypatch, state, reach):
    bridge, root, log, clicked, dialog = _primary(window, monkeypatch, state)
    if reach == "tab":
        _tab_to(root, "primaryActionButton")
    else:
        _click(root, "primaryActionButton")
        assert log == clicked
        if state == "restart":
            _wait(bridge, lambda: dialog.property("opened"), label="restart dialog")
            QTest.keyClick(root, Qt.Key.Key_Escape)
            _wait(bridge, lambda: not dialog.property("visible"), label="restart dialog closed")
            _force(bridge, **{**NO_GATES, **PRIMARY[state][0]})  # the dialog's close refreshed it
        log.clear()
    _both_enters(root)
    QTest.qWait(100)
    assert log == []
    assert not dialog.property("visible")


@pytest.mark.parametrize("state", PRIMARY)
def test_space_on_the_focused_primary_button_still_activates_it(window, monkeypatch, state):
    bridge, root, log, clicked, dialog = _primary(window, monkeypatch, state)
    _tab_to(root, "primaryActionButton")
    QTest.keyClick(root, Qt.Key.Key_Space)
    QTest.qWait(30)
    assert log == clicked
    if state == "restart":
        _wait(bridge, lambda: dialog.property("opened"), label="restart dialog")


@pytest.mark.parametrize(
    ("setting", "can_scan", "expected"),
    [(True, True, ["scan"]), (True, False, ["load_and_scan"]), (False, False, [])],
    ids=["scan", "load and scan", "setting off"],
)
def test_enter_on_the_focused_primary_button_runs_once_per_press(
    window, monkeypatch, setting, can_scan, expected
):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(setting)
    log = _record(bridge, monkeypatch)
    _force(bridge, **{**NO_GATES, "can_scan": can_scan, "can_load_and_scan": True})
    _tab_to(root, "primaryActionButton")
    for key, modifiers in ENTERS:
        _enter(root, key, modifiers=modifiers)
        for _ in range(5):  # the key is held
            _enter(root, key, True, modifiers)
        assert log == expected
        log.clear()


def test_held_enter_on_a_focused_pill_button_acts_once(window, monkeypatch):
    from opticfilm_linux.app.state import Banner

    bridge, root, _scanner, _prefs = window()
    closed = []
    monkeypatch.setattr(bridge._controller, "close_batch", lambda: closed.append(True))
    banner = Banner("Scanner error. Your accepted slides are saved.", scanner_problem=True)
    _force(bridge, banner=banner, banner_can_close=True)
    for key, modifiers in ENTERS:
        _tab_to(root, "bannerCloseBatch")
        _enter(root, key, modifiers=modifiers)
        for _ in range(5):
            _enter(root, key, True, modifiers)
        assert closed == [True]
        closed.clear()


@pytest.mark.parametrize("reach", ["tab", "click"])
@pytest.mark.parametrize("name", LOAD_BUTTONS)
def test_enter_on_a_focused_load_button_never_loads(window, monkeypatch, name, reach):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    log = _record(bridge, monkeypatch)
    fields, action = LOAD_BUTTONS[name]
    _force(bridge, **{**NO_GATES, **fields})
    _show_every_status_entry(root, name)
    if reach == "click":
        _click(root, name)
        assert log == [action]
        log.clear()
    else:
        _tab_to(root, name)
    _both_enters(root)
    _both_enters(root, repeat=True)
    assert log == []
    _tab_to(root, name)
    QTest.keyClick(root, Qt.Key.Key_Space)  # the button itself still works
    QTest.qWait(30)
    assert log == [action]


# -- a platform theme where Enter clicks any button -------------------------------------------


def test_this_theme_clicks_a_focused_button_on_enter(window, monkeypatch):
    if os.environ.get(THEME) != "gtk3":
        pytest.skip("only in the run under the gtk3 theme")
    bridge, root, _scanner, _prefs = window()
    log = _record(bridge, monkeypatch)
    _force(bridge, can_eject=True)
    _tab_to(root, "ejectButton")
    _enter(root)
    assert log == ["eject"]


def test_enter_rules_hold_where_the_theme_clicks_buttons_on_enter():
    """The offscreen default only clicks on Space; some desktop themes also click on Enter."""
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    if os.environ.get(THEME) == "gtk3" or not (plugins / "platformthemes/libqgtk3.so").exists():
        pytest.skip("no gtk3 platform theme to run under")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("the gtk3 theme needs a display")
    chosen = (
        "this_theme_clicks or focused_primary_button or focused_load_button or focused_pill_button"
    )
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-m", "qt", "-k", chosen, __file__],
        env={**os.environ, THEME: "gtk3"},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert run.returncode == 0, run.stdout[-4000:]
    assert "skipped" not in run.stdout.splitlines()[-1]


# -- phases ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("phase", "pending", "text"),
    [
        ("loading", True, "Loading the holder…"),
        ("waiting_ready", True, "Waiting for the scanner…"),
        ("scanning", True, "Scanning…"),
    ],
)
def test_the_primary_button_shows_the_phase(window, phase, pending, text):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    _force(bridge, load_scan_phase=phase, scan_pending=pending, can_scan=False, holder_busy=True)
    assert _item(root, "primaryActionButton").property("text") == text
    assert not _item(root, "primaryActionButton").property("enabled")
    assert _visible(root, "loadScanPhaseText")


def test_a_failed_chain_says_nothing_was_scanned(window):
    bridge, root, _scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    _force(bridge, load_scan_phase="failed")
    assert "nothing was scanned" in _item(root, "loadScanPhaseText").property("text")


def test_no_phase_text_while_idle_or_switched_off(window):
    bridge, root, _scanner, _prefs = window()
    assert not _visible(root, "loadScanPhaseText")
    _force(bridge, load_scan_phase="failed")  # a left-over phase with the setting off
    assert not _visible(root, "loadScanPhaseText")


# -- on the fake scanner ---------------------------------------------------------------------


@pytest.mark.parametrize("auto_eject", [False, True], ids=["manual", "automatic"])
def test_eject_then_enter_loads_once_and_scans_once(window, auto_eject):
    bridge, root, scanner, _prefs = window()
    if not auto_eject:
        bridge.setAutoEject(False)
    assert bridge.autoEjectEnabled == auto_eject
    bridge.setLoadAndScan(True)
    _released(bridge, scanner)
    _wait(bridge, lambda: bridge.canLoadAndScan)
    _enter(root)
    _wait(bridge, lambda: scanner.scans == 1 and bridge.loadScanPhase == "idle", timeout=20)
    _wait(bridge, lambda: not bridge.scanPending, timeout=20)
    if auto_eject:
        _wait(bridge, lambda: bridge.holderLatchText.endswith("released"))
    else:
        assert not bridge.canLoadAndScan  # no new eject to authorize another load
    assert scanner.calls == (["load", "eject"] if auto_eject else ["load"])
    assert scanner.load_calls == 1
    assert scanner.scans == 1


def test_wait_then_close_during_the_load_wait_does_not_reopen_and_closes_after(window):
    bridge, root, scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    _released(bridge, scanner)
    scanner.after_load = ScannerStatus.NOT_READY  # held in waiting_ready
    _wait(bridge, lambda: bridge.canLoadAndScan)
    bridge.loadAndScan()
    _wait(bridge, lambda: bridge.loadScanPhase == "waiting_ready")
    root.close()
    QTest.qWait(50)
    wait_dialog = _item(root, "waitDialog")
    assert wait_dialog.property("visible")
    root.setProperty("closeWhenIdle", True)  # "Wait, then close"
    wait_dialog.close()
    for _ in range(10):  # several polls during the wait
        bridge.poll()
        QTest.qWait(50)
        assert not wait_dialog.property("visible") or not wait_dialog.property("opened")
    assert root.isVisible()
    assert scanner.scans == 0
    scanner.current = ScannerStatus.READY
    _wait(bridge, lambda: not root.isVisible(), timeout=20)
    assert scanner.scans == 1


def test_close_anyway_closes_the_window_during_a_pending_scan(window, monkeypatch):
    bridge, root, scanner, _prefs = window()
    bridge.setLoadAndScan(True)
    _released(bridge, scanner)
    scanner.after_load = ScannerStatus.NOT_READY  # held in waiting_ready
    _wait(bridge, lambda: bridge.canLoadAndScan)
    bridge.loadAndScan()
    _wait(bridge, lambda: bridge.loadScanPhase == "waiting_ready")
    root.close()
    QTest.qWait(50)
    assert _item(root, "waitDialog").property("visible")
    seen = []
    monkeypatch.setattr(  # the window must still be up when the driver is stopped
        bridge._controller, "close_anyway", lambda: seen.append(root.isVisible())
    )
    action = root.findChild(QObject, "closeAnywayAction")
    assert action is not None
    action.trigger(None)
    _wait(bridge, lambda: not root.isVisible(), timeout=20)
    assert seen == [True]  # stopped first, then closed
    assert not root.property("forceClose")  # used once, not left set
    assert scanner.scans == 0  # nothing was started by closing


def test_a_scanner_problem_banner_offers_close_batch(window, monkeypatch):
    from opticfilm_linux.app.state import Banner

    bridge, root, _scanner, _prefs = window()
    closed = []
    monkeypatch.setattr(bridge._controller, "close_batch", lambda: closed.append(True))
    problem = dataclasses.replace(
        bridge._state,
        banner=Banner("Scanner error. Your accepted slides are saved.", scanner_problem=True),
        banner_can_close=True,
    )
    bridge._apply(problem)
    QTest.qWait(50)
    button = _item(root, "bannerCloseBatch")
    assert button.property("visible")
    button.click()
    assert closed == [True]
    bridge._apply(dataclasses.replace(problem, banner_can_close=False))
    QTest.qWait(50)
    assert not _item(root, "bannerCloseBatch").property("visible")
