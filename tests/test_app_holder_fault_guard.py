"""A manual holder move checks the scanner's latest answer, not only the buttons shown."""
# ruff: noqa: F811

import threading
import time

import pytest

from controller_helpers import wait_until
from opticfilm_linux.app import commands
from opticfilm_linux.app.status import StatusPoller
from opticfilm_linux.scanner.base import ScanError, ScannerStatus
from test_app_holder_latch import build, load  # noqa: F401 - build is a fixture


def _finish_box_with_status(controller, scanner, monkeypatch, status):
    """Finish box while the scanner answers ``status``, with one refresh during the write and no
    tick, so the window still shows the buttons it had before."""
    wait_until(controller, lambda: controller.state().can_eject, timeout=5)
    entered, release = threading.Event(), threading.Event()
    advance = commands.advance_section

    def gated(store, *, next_box):
        entered.set()
        assert release.wait(20)
        advance(store, next_box=next_box)

    monkeypatch.setattr(commands, "advance_section", gated)
    controller._refresher.submit(lambda: None).result(10)  # none publishes the reservation
    try:
        controller.finish_box(False)
        assert entered.wait(10)
        scanner.current_status = status
        poller = controller._session.poller
        deadline = time.monotonic() + 5
        while poller.current() is not status:
            assert time.monotonic() < deadline
            poller.poll()
            time.sleep(0.01)
        controller._rebuild()
    finally:
        release.set()
    controller._command.submit(lambda: None).result(10)


def _click(controller, action):
    getattr(controller, action)()
    controller._holder_pool.submit(lambda: None).result(10)  # the move, if any, has ended


def _new_collection(controller, directory):
    controller.new_batch(directory, "Test", "", None, 600, collection="family")
    wait_until(controller, lambda: controller.state().batch_name == "Test")
    load(controller)


@pytest.mark.parametrize("action", ["eject_holder", "load_next_holder"])
@pytest.mark.parametrize("fault", [ScannerStatus.ERROR, ScannerStatus.NOT_CONNECTED])
def test_a_fault_still_active_after_finish_box_refuses_a_manual_move(
    build, tmp_path, monkeypatch, fault, action
):
    controller, scanner = build()
    _new_collection(controller, tmp_path / "batch")
    wait_until(controller, lambda: controller.state().can_load_next, timeout=5)
    _finish_box_with_status(controller, scanner, monkeypatch, fault)
    assert controller.state().can_eject and controller.state().can_load_next  # stale buttons
    scanner.calls.clear()
    _click(controller, action)
    assert scanner.calls == []
    assert not controller._holder_busy
    assert "Nothing moved" in controller._banner.message


def test_ready_eject_and_load_next_work_right_after_finish_box(build, tmp_path, monkeypatch):
    controller, scanner = build()
    scanner.current_status = ScannerStatus.READY
    _new_collection(controller, tmp_path / "batch")
    _finish_box_with_status(controller, scanner, monkeypatch, ScannerStatus.READY)
    scanner.calls.clear()
    _click(controller, "eject_holder")
    _click(controller, "load_next_holder")
    assert scanner.calls == ["eject", "load"]
    assert controller._banner is None


ACTIONS = ["eject_holder", "load_next_holder"]


def _answer(controller, scanner, status):
    """One finished poll that read ``status``; no tick, so no refresh samples it."""
    scanner.current_status = status
    poller = controller._session.poller
    assert poller.wait_idle(5)
    poller.poll()
    assert poller.wait_idle(5)
    assert poller.current() is status


def _refused(controller, scanner, action):
    scanner.calls.clear()
    _click(controller, action)
    assert scanner.calls == []
    assert not controller._holder_busy
    assert "Nothing moved" in controller._banner.message or "confirm" in controller._banner.message


def _allowed(controller, scanner, action):
    scanner.calls.clear()
    _click(controller, action)
    assert scanner.calls == [action.split("_")[0]]


def _idle_batch(build, tmp_path):
    controller, scanner = build()
    _new_collection(controller, tmp_path / "batch")
    wait_until(controller, lambda: controller.state().can_load_next, timeout=5)
    controller._refresher.submit(lambda: None).result(10)
    return controller, scanner


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("hiding", [ScannerStatus.BUSY, ScannerStatus.UNKNOWN])
@pytest.mark.parametrize("fault", [ScannerStatus.ERROR, ScannerStatus.NOT_CONNECTED])
def test_busy_or_unknown_after_a_fault_still_refuses_a_manual_move(
    build, tmp_path, monkeypatch, fault, hiding, action
):
    controller, scanner = build()
    _new_collection(controller, tmp_path / "batch")
    wait_until(controller, lambda: controller.state().can_load_next, timeout=5)
    _finish_box_with_status(controller, scanner, monkeypatch, fault)
    _answer(controller, scanner, hiding)
    _refused(controller, scanner, action)


@pytest.mark.parametrize("action", ACTIONS)
def test_a_fault_no_refresh_ever_sampled_is_not_hidden(build, tmp_path, action):
    controller, scanner = _idle_batch(build, tmp_path)
    _answer(controller, scanner, ScannerStatus.ERROR)
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, action)


@pytest.mark.parametrize("action", ACTIONS)
def test_a_failed_move_is_a_fault_even_if_only_busy_is_read_after_it(build, tmp_path, action):
    controller, scanner = _idle_batch(build, tmp_path)
    scanner.fail = ScanError("move failed")
    scanner.current_status = ScannerStatus.BUSY
    _click(controller, "eject_holder")
    scanner.fail = None
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, action)


def _failing_load(scanner):
    def load(*_args):
        scanner.current_status = ScannerStatus.BUSY  # nothing but BUSY is read afterwards
        raise ScanError("load failed (exit code 1)")

    return load


@pytest.mark.parametrize("chain", ["first_load", "load_and_scan"])
def test_a_failed_first_load_or_load_and_scan_is_a_fault(build, tmp_path, chain):
    controller, scanner = _idle_batch(build, tmp_path)
    if chain == "first_load":
        scanner.load_interactive = _failing_load(scanner)
    else:
        controller.set_load_and_scan(True)
        controller.eject_holder()
        wait_until(controller, lambda: controller.state().can_load_and_scan, timeout=5)
        scanner.load_next_strip = _failing_load(scanner)
    getattr(controller, chain)()
    controller._holder_pool.submit(lambda: None).result(10)
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, "eject_holder")


def test_an_answer_asked_before_a_failed_move_does_not_clear_its_fault(
    build, tmp_path, monkeypatch
):
    controller, scanner = _idle_batch(build, tmp_path)
    entered, release = threading.Event(), threading.Event()
    reading = scanner.status_reading

    def slow():
        entered.set()
        assert release.wait(20)
        return reading()

    monkeypatch.setattr(scanner, "status_reading", slow)
    controller._session.poller.poll()
    assert entered.wait(10)
    scanner.fail = ScanError("move failed")
    _click(controller, "eject_holder")  # fails while that request is still out
    scanner.fail = None
    monkeypatch.setattr(scanner, "status_reading", reading)
    release.set()
    assert controller._session.poller.wait_idle(5)
    _refused(controller, scanner, "eject_holder")
    _answer(controller, scanner, ScannerStatus.NOT_READY)  # asked after the failure
    _allowed(controller, scanner, "eject_holder")


@pytest.mark.parametrize("action", ACTIONS)
def test_a_busy_left_over_from_our_own_eject_does_not_refuse(build, tmp_path, action):
    controller, scanner = _idle_batch(build, tmp_path)
    _allowed(controller, scanner, "eject_holder")
    _answer(controller, scanner, ScannerStatus.BUSY)
    _allowed(controller, scanner, action)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("recovered", [ScannerStatus.READY, ScannerStatus.NOT_READY])
def test_a_ready_or_not_ready_answer_after_a_fault_allows_a_move(
    build, tmp_path, recovered, action
):
    controller, scanner = _idle_batch(build, tmp_path)
    _answer(controller, scanner, ScannerStatus.NOT_CONNECTED)  # unplugged
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, action)
    _answer(controller, scanner, recovered)  # plugged in again
    _answer(controller, scanner, ScannerStatus.BUSY)
    _allowed(controller, scanner, action)


def test_confirm_scanner_reset_then_a_ready_answer_allows_a_move(build, tmp_path):
    controller, scanner = _idle_batch(build, tmp_path)
    _answer(controller, scanner, ScannerStatus.INTERRUPTED)
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, "eject_holder")
    assert "Confirm scanner reset" in controller._banner.message
    controller.confirm_scanner_reset()
    controller._holder_pool.submit(lambda: None).result(10)
    _answer(controller, scanner, ScannerStatus.NOT_READY)
    _allowed(controller, scanner, "eject_holder")


def test_reopening_the_batch_keeps_the_fault_until_the_scanner_answers(build, tmp_path):
    controller, scanner = _idle_batch(build, tmp_path)
    _answer(controller, scanner, ScannerStatus.ERROR)
    scanner.current_status = ScannerStatus.BUSY
    controller.open_batch(tmp_path / "batch")
    controller._command.submit(lambda: None).result(10)
    _answer(controller, scanner, ScannerStatus.BUSY)
    _refused(controller, scanner, "eject_holder")
    _answer(controller, scanner, ScannerStatus.NOT_READY)
    _allowed(controller, scanner, "eject_holder")


@pytest.mark.parametrize(
    "late, told",
    [(ScannerStatus.BUSY, ScannerStatus.ERROR), (ScannerStatus.READY, ScannerStatus.READY)],
)
def test_an_overdue_answer_counts_as_a_fault_unless_it_is_usable(late, told):
    now, readings = [0.0], []

    class Slow:
        def status(self):
            now[0] = 100.0  # answers long after the limit
            return late

    poller = StatusPoller(
        Slow(), lambda: now[0], 5.0, lambda *_: None, on_reading=lambda s, _n: readings.append(s)
    )
    poller.poll()
    assert poller.wait_idle(5)
    assert readings == [told]
