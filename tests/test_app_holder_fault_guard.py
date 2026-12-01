"""A manual holder move checks the scanner's latest answer, not only the buttons shown."""
# ruff: noqa: F811

import threading
import time

import pytest

from controller_helpers import wait_until
from opticfilm_linux.app import commands
from opticfilm_linux.scanner.base import ScannerStatus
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
