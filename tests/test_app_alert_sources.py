"""What the controller publishes so the window can call the owner at the right moment.

With automatic eject on, a good scan is published only once the eject has ended, with how it
ended. A Load & scan that stopped after the press was accepted is published with why, so the
window calls for a load that failed or a scan refused after the load, and stays quiet for a
close request or a press refused at once. Nothing is published once the window is closing.
"""

import threading
import time

import pytest

from controller_helpers import open_new, wait_until
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.scanner.base import ScanError, ScannerNotReady, ScannerStatus
from opticfilm_linux.scanner.driver import ScannerInUse
from test_app_auto_eject import EjectRecorder
from test_app_load_and_scan import LoadScanner, released

SHORT = 5.0


@pytest.fixture
def make(sweep600_dir, tmp_path, monkeypatch):
    """make(scanner_class, **controller_options) -> (controller, scanner)."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    made = []

    def build(kind, scanner_options=None, **options):
        scanner = kind(sweep600_dir, **(scanner_options or {}))
        controller = Controller(lambda _dpi: scanner, **options)
        made.append(controller)
        return controller, scanner

    yield build
    for controller in made:
        controller.shutdown()


def _scan(controller):
    wait_until(controller, lambda: controller.state().can_scan)
    controller.scan()
    wait_until(controller, lambda: controller.state().scan_end is not None)
    return controller.state().scan_end


# -- automatic eject ------------------------------------------------------------------------


def test_with_automatic_eject_the_end_waits_for_the_eject(make, tmp_path):
    seen = []
    controller, _ = make(
        EjectRecorder,
        {"on_eject": lambda: seen.append(controller.state().scan_end)},
        auto_eject=True,
    )
    open_new(controller, tmp_path / "b")
    end = _scan(controller)
    assert seen == [None]  # not yet published while the eject ran
    assert end.ok and end.ejected is True


def test_a_failed_automatic_eject_is_published_as_not_ejected(make, tmp_path):
    def jam():
        raise ScanError("the holder is stuck")

    controller, scanner = make(EjectRecorder, {"on_eject": jam}, auto_eject=True)
    open_new(controller, tmp_path / "b")
    end = _scan(controller)
    assert scanner.ejects == 1
    assert end.ok and end.ejected is False


def test_an_automatic_eject_that_did_not_run_is_published_as_not_ejected(make, tmp_path):
    controller, _ = make(EjectRecorder, {"outcome": "no magazine"}, auto_eject=True)
    open_new(controller, tmp_path / "b")
    assert _scan(controller).ejected is False


def test_without_automatic_eject_nothing_is_said_about_an_eject(make, tmp_path):
    controller, scanner = make(EjectRecorder, auto_eject=False)
    open_new(controller, tmp_path / "b")
    assert _scan(controller).ejected is None and scanner.ejects == 0


def test_a_failed_scan_with_automatic_eject_is_published_at_once(make, tmp_path):
    def fail():
        raise ScanError("the scanner stopped answering")

    controller, scanner = make(EjectRecorder, {"before_scan": fail}, auto_eject=True)
    open_new(controller, tmp_path / "b")
    end = _scan(controller)
    assert not end.ok and end.ejected is None and scanner.ejects == 0


# -- the window is closing ------------------------------------------------------------------


def test_nothing_is_published_once_the_window_is_closing(make, tmp_path):
    started, release = threading.Event(), threading.Event()

    def held():
        started.set()
        release.wait(30)

    controller, _ = make(EjectRecorder, {"before_scan": held})
    open_new(controller, tmp_path / "b")
    wait_until(controller, lambda: controller.state().can_scan)
    controller.scan()
    assert started.wait(SHORT)
    controller._closing.set()  # what closing the window sets first
    release.set()
    assert controller._session.runner.wait_scans_idle(SHORT)
    controller._drain_events()
    assert controller._scan_end is None


# -- Load & scan ----------------------------------------------------------------------------


def _load_and_scan(make, tmp_path, prepare=None):
    controller, scanner = make(LoadScanner, next_strip=True, load_and_scan=True)
    released(controller, scanner, tmp_path)
    if prepare is not None:
        prepare(controller, scanner)
    controller.load_and_scan()
    return controller, scanner


def _stop_reason(controller):
    wait_until(controller, lambda: controller.state().load_scan_stop is not None, SHORT)
    stop = controller.state().load_scan_stop
    assert stop.batch_session == controller.state().batch_session
    return stop.reason


def test_a_failed_load_is_published_as_a_load_stop(make, tmp_path):
    def jam(_controller, scanner):
        scanner.load_error = ScanError("the holder did not move")

    controller, _ = _load_and_scan(make, tmp_path, jam)
    assert _stop_reason(controller) == "load"


def test_no_fresh_ready_after_the_load_is_a_load_stop(make, tmp_path):
    def stays_not_ready(_controller, scanner):
        scanner.after_load = ScannerStatus.ERROR

    controller, _ = _load_and_scan(make, tmp_path, stays_not_ready)
    assert _stop_reason(controller) == "load"


def test_another_program_holding_the_scanner_is_a_refusal(make, tmp_path):
    def in_use(_controller, scanner):
        scanner.load_error = ScannerInUse("another program has it")

    controller, _ = _load_and_scan(make, tmp_path, in_use)
    assert _stop_reason(controller) == "refused"


def test_closing_the_batch_during_the_load_is_a_close(make, tmp_path):
    def never_ready(_controller, scanner):
        scanner.after_load = ScannerStatus.NOT_READY

    controller, _ = _load_and_scan(make, tmp_path, never_ready)
    wait_until(controller, lambda: controller.state().load_scan_phase == "waiting_ready", SHORT)
    controller.close_batch()  # refused while the holder job runs, but it stops the chain
    assert _stop_reason(controller) == "closing"


def test_a_scan_refused_after_the_load_is_a_scan_stop(make, tmp_path):
    def refuse_the_scan(controller, _scanner):
        def not_ready():
            raise ScannerNotReady("the scanner went away")

        controller._session.runner._require_ready = not_ready

    controller, scanner = _load_and_scan(make, tmp_path, refuse_the_scan)
    assert _stop_reason(controller) == "scan"
    assert scanner.calls == ["load"] and scanner.scans == 0


def test_a_good_load_and_scan_publishes_no_stop(make, tmp_path):
    controller, _ = _load_and_scan(make, tmp_path)
    wait_until(controller, lambda: controller.state().scan_end is not None, SHORT)
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        controller.tick()
    assert controller.state().load_scan_stop is None
