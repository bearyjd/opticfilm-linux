"""The one scan a click on the switch form's Scan button may start."""

import shutil
import threading
import time

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QMetaObject
from switch_rig import Form, Rig, stored, url

from opticfilm_linux.batch.model import BatchDefaults
from opticfilm_linux.scanner.base import ScannerStatus

qapp = smoke.qapp
READY = ScannerStatus.READY
NOT_SENT = "nothing was scanned"
TOO_LATE = "took too long"


@pytest.fixture
def make(qapp, sweep600_dir, tmp_path):
    rigs = []

    def build(**settings):
        rigs.append(Rig(sweep600_dir, smoke.manual_export_prefs(), **settings))
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def old_batch(tmp_path):
    defaults = BatchDefaults(dpi=600)
    return stored(tmp_path / "A", "x", defaults=defaults, collection="Fam", box=2)


def ready_form(rig, tmp_path, name="Maine") -> Form:
    rig.open_ready(old_batch(tmp_path))
    form = rig.switch()
    form.set("newBatchCollection", name)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    return form


def click(form) -> None:
    assert QMetaObject.invokeMethod(form.find("createBatch"), "click")


def banner(rig) -> str:
    return rig.bridge.bannerMessage


def test_a_click_on_scan_creates_and_scans_exactly_once(make, tmp_path):
    rig = make()
    form = ready_form(rig, tmp_path)
    assert form.get("createBatch") == "Scan"
    click(form)
    rig.wait(lambda: rig.scans == 1 and rig.bridge.trays.rowCount() == 1)
    rig.settle()
    assert rig.scans == 1 and len(rig.scanners) == 2
    assert rig.bridge._state.batch_dir == tmp_path / "Maine"
    assert rig.scanners[-1].scan_requests and not rig.scanners[0].scan_requests
    assert rig.bridge._state.trays[0].number == 1


def test_a_double_click_creates_once_and_scans_once(make, tmp_path):
    rig = make()
    form = ready_form(rig, tmp_path)
    click(form)
    click(form)
    rig.wait(lambda: rig.scans >= 1 and rig.bridge.trays.rowCount() == 1)
    rig.settle()
    assert rig.scans == 1 and len(rig.scanners) == 2 and rig.bridge.trays.rowCount() == 1


def test_a_form_that_says_create_batch_never_scans(make, tmp_path):
    rig = make()
    rig.status = ScannerStatus.NOT_READY
    rig.bridge.openBatch(str(old_batch(tmp_path)), False)
    rig.wait(lambda: rig.bridge.hasBatch)
    form = rig.switch()
    form.set("newBatchCollection", "Maine")
    assert form.get("createBatch") == "Create batch"
    assert form.get("switchNotReady", "visible") is True
    rig.status = READY  # the scanner becomes ready on the form
    click_when_enabled = form.click_create
    click_when_enabled()
    rig.wait(lambda: rig.bridge.canScan)
    rig.settle()
    assert rig.scans == 0 and form.get("createBatch") == "Create batch"


@pytest.mark.parametrize(
    "answer",
    [
        ScannerStatus.NOT_READY,
        ScannerStatus.ERROR,
        ScannerStatus.INTERRUPTED,
        ScannerStatus.NOT_CONNECTED,
        ScannerStatus.BUSY,
    ],
)
def test_a_new_session_that_is_not_ready_gets_a_banner_and_no_scan(make, tmp_path, answer):
    rig = make()
    form = ready_form(rig, tmp_path)
    rig.status = answer
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.scannerStatus == answer.value)
    rig.wait(lambda: NOT_SENT in banner(rig))
    rig.scanners[-1].now = READY  # later ready: still nothing
    rig.wait(lambda: rig.bridge.scannerStatus == "ready")
    rig.settle()
    assert rig.scans == 0 and rig.bridge.hasBatch


def test_no_answer_before_the_deadline_then_ready_gives_no_scan(make, tmp_path):
    rig = make()
    form = ready_form(rig, tmp_path)
    rig.gate.clear()  # the new session's status stays unanswered
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch and not rig.bridge.hasBanner)
    rig.settle(0.3)
    assert rig.scans == 0 and not rig.bridge.hasBanner  # still waiting, within the deadline
    rig.gate.set()  # READY arrives ...
    rig.wait(
        lambda: (
            rig.controller._session.poller.wait_idle(0)
            and rig.controller._session.poller.current() == READY
        )
    )
    rig.clock.now += 6  # ... but after the deadline, and it is the first state seen then
    rig.wait(lambda: NOT_SENT in banner(rig))
    rig.settle()
    assert rig.scans == 0


def test_an_old_click_gets_no_fresh_timeout_after_a_qt_stall(make, tmp_path):
    rig = make()
    form = ready_form(rig, tmp_path)
    click(form)  # the window does not poll for a while: the worker attaches and the scanner answers
    controller = rig.controller
    end = time.monotonic() + 20
    while time.monotonic() < end and not (
        controller.state().created is not None and controller.state().scanner == READY
    ):
        controller.tick()
        time.sleep(0.01)
    assert controller.state().created is not None and controller.state().can_scan
    rig.clock.now += 6  # the owner's click is older than the deadline when Qt first sees it
    rig.wait(lambda: NOT_SENT in banner(rig))
    rig.settle()
    assert rig.scans == 0


def test_a_failed_create_shows_its_banner_enables_the_button_and_scans_nothing(make, tmp_path):
    rig = make()
    form = ready_form(rig, tmp_path)
    stored(tmp_path / "Maine")  # appears after the form checked the name
    click(form)
    rig.wait(lambda: rig.bridge.hasBanner and not rig.bridge.creating)
    rig.settle()
    assert not rig.bridge.hasBatch and rig.scans == 0
    shutil.rmtree(tmp_path / "Maine")  # the form's own name check would hold the button back
    form.set("newBatchName", "Maine again")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    rig.bridge.newBatch(url(tmp_path), "Plain", "", "", 600)  # a plain create after it
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.canScan)
    rig.settle()
    assert rig.scans == 0


def test_a_failed_create_and_a_reopened_folder_never_borrow_the_click(make, tmp_path):
    """Matching is by ticket and attach, not by folder: a controller-level open of the same
    folder, queued behind a create that then fails, is not the click's batch."""
    rig = make()
    form = ready_form(rig, tmp_path)
    target = tmp_path / "Maine"
    release = _hold_worker(rig)
    click(form)
    stored(target)  # a second window created and closed the same folder
    rig.controller.open_batch(target)  # the owner opens it from recents
    rig.gate.clear()  # polling is held across both
    release()
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge._state.batch_dir == target)
    rig.gate.set()
    rig.wait(lambda: rig.bridge.canScan)
    rig.settle()
    assert rig.scans == 0


def _hold_worker(rig):
    import threading

    gate = threading.Event()
    rig.controller._command.submit(lambda: gate.wait(60))
    return gate.set


def _scan_while_unanswered(bridge, rig):
    bridge.scan()
    rig.drain_commands()  # refused on the worker before the answer is released, not after


STAYING = {
    "scan": (_scan_while_unanswered, 0),  # the scanner has not answered: refused
    "rescan": (lambda b, rig: b.rescan(1), 0),
    "loadAndScan": (lambda b, rig: b.loadAndScan(), 0),
    "loadNextHolder": (lambda b, rig: b.loadNextHolder(), 0),
    "ejectHolder": (lambda b, rig: b.ejectHolder(), 0),
    "firstLoad": (lambda b, rig: b.firstLoad(), 0),
    "finishBox": (lambda b, rig: b.finishBox(False), 0),
    "openLastReadonly": (lambda b, rig: b.openLastReadonly(), 0),
    "reopenLast": (lambda b, rig: b.reopenLast(), 0),
}
CHANGING = {
    "closeBatch": lambda b, rig: b.closeBatch(),
    "switchCollection": lambda b, rig: b.switchCollection(),
    "cancelSwitchCollection": lambda b, rig: b.cancelSwitchCollection(),
    "openBatch": lambda b, rig: b.openBatch(str(rig.old), False),
    "newBatch": lambda b, rig: b.newBatch(url(rig.old.parent), "Plain", "", "", 600),
}


def _pending_click(rig, tmp_path):
    form = ready_form(rig, tmp_path)
    rig.old = tmp_path / "A"
    rig.gate.clear()  # the new session's scanner stays unanswered
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge._state.batch_dir == tmp_path / "Maine")


@pytest.mark.parametrize("name", sorted(STAYING))
def test_an_owner_action_before_the_answer_leaves_no_switch_scan(make, tmp_path, name):
    rig = make()
    _pending_click(rig, tmp_path)
    action, expected = STAYING[name]
    action(rig.bridge, rig)
    rig.gate.set()
    rig.wait(lambda: rig.bridge.scannerStatus == "ready")
    rig.settle()
    assert rig.scans == expected
    if rig.bridge.canScan:
        rig.bridge.scan()
        rig.wait(lambda: rig.scans == expected + 1)
        rig.settle(0.3)
        assert rig.scans == expected + 1


@pytest.mark.parametrize("name", sorted(CHANGING))
def test_an_owner_action_that_changes_the_batch_leaves_no_switch_scan(make, tmp_path, name):
    rig = make()
    _pending_click(rig, tmp_path)
    CHANGING[name](rig.bridge, rig)
    rig.gate.set()
    rig.settle(1.0)
    assert rig.scans == 0


def test_the_scan_follows_auto_eject_exactly_like_a_plain_scan(make, tmp_path):
    rig = make(auto_eject=True)
    form = ready_form(rig, tmp_path)
    click(form)
    rig.wait(lambda: rig.scans == 1 and rig.calls == ["eject"])
    rig.settle()
    assert rig.calls == ["eject"]


def test_no_load_or_eject_without_auto_eject(make, tmp_path):
    rig = make(auto_eject=False)
    form = ready_form(rig, tmp_path)
    click(form)
    rig.wait(lambda: rig.scans == 1 and rig.bridge.trays.rowCount() == 1)
    rig.settle()
    assert rig.calls == []


def test_a_create_held_up_behind_the_old_batch_is_timed_from_the_click(make, tmp_path):
    """The old batch is still finishing a job: the create, and so the motor, waits behind it.

    Its deadline runs from the click, not from the attach, so a scan never starts long after."""
    rig = make()
    rig.open_ready(old_batch(tmp_path))
    runner = rig.controller._session.runner
    stop, held = runner.stop, threading.Event()

    def slow_stop():
        held.wait(30)  # a render still running in the old batch
        stop()

    runner.stop = slow_stop
    form = rig.switch()
    form.set("newBatchCollection", "Maine")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.settle(0.3)
    rig.clock.now += 6  # the click is older than the deadline before the new batch attaches
    held.set()
    rig.wait(lambda: rig.bridge.hasBatch and TOO_LATE in banner(rig))
    rig.settle()
    assert rig.scans == 0 and rig.bridge.canScan  # created; the owner presses Scan when ready
