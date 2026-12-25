"""First load is offered only on a scanner that was just switched on; the quick load otherwise.

On 2026-12-24 five of eight reloads went through First load on a warm scanner: an extra take-out,
put-in and Done each time. The driver's report already says whether the scanner is cold (register
0x01 reads 0x00 right after power-on). When the report cannot say, both loads stay offered.
"""

import pytest

from controller_helpers import open_new, wait_until
from opticfilm_linux.app import first_load as first_load_module
from opticfilm_linux.app import holder as holder_module
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.status import StatusPoller
from opticfilm_linux.scanner.base import ScanError, ScannerStatus, StatusReading
from opticfilm_linux.scanner.driver import DriverScanner, parse_doctor_cold
from opticfilm_linux.scanner.fake import FakeScanner

COLD = "reg 0x01 = 0x00 (cold-never-homed)\nstatus word: 0x4855\npresent: True\n"
WARM_EMPTY = "reg 0x01 = 0x22 (idle-homed)\nstatus word: 0x2200\npresent: False\n"


@pytest.mark.parametrize(
    ("text", "cold"),
    [
        (COLD, True),
        (WARM_EMPTY, False),
        ("reg 0x01 = 0x22\n", False),
        ("no such device\n", None),
        ("", None),
    ],
)
def test_the_report_says_whether_the_scanner_is_cold(text, cold):
    assert parse_doctor_cold(text) is cold


def _driver(monkeypatch, output):
    scanner = DriverScanner()

    class _Result:
        returncode = 0

    result = _Result()
    result.output = output
    monkeypatch.setattr(scanner, "_require_driver", lambda: None)
    monkeypatch.setattr(scanner, "_run", lambda *_a, **_k: result)
    return scanner


def test_the_driver_passes_on_a_cold_scanner(monkeypatch):
    reading = _driver(monkeypatch, COLD).status_reading()
    assert reading.status is ScannerStatus.NOT_READY and reading.cold is True


def test_the_driver_passes_on_a_warm_scanner(monkeypatch):
    reading = _driver(monkeypatch, WARM_EMPTY).status_reading()
    assert reading.status is ScannerStatus.NOT_READY and reading.cold is False


def test_cold_is_not_part_of_a_readings_identity():
    """Readings compare by status and button as before; warmth is extra information."""
    assert StatusReading(ScannerStatus.READY, True, cold=False) == StatusReading(
        ScannerStatus.READY, True
    )


class _Scanner(FakeScanner):
    """A scanner without a holder that reports whether it is cold, and can do a first load."""

    def __init__(self, sweep, cold):
        super().__init__(sweep, (ScannerStatus.NOT_READY,))
        self.cold = cold
        self.calls = []

    def status_reading(self):
        if self.cold == "raise":
            raise ScanError("no answer")
        return StatusReading(self.status(), False, cold=self.cold)

    def load_interactive(self, on_prompt, done, cancel):
        self.calls.append("first load")
        on_prompt()
        while not done.wait(0.01):
            if cancel.is_set():
                raise ScanError("cancelled, exit code 130")
        return 0


@pytest.fixture
def make(sweep600_dir):
    controllers = []

    def build(cold, next_strip=True):
        scanner = _Scanner(sweep600_dir, cold)
        controller = Controller(lambda _dpi: scanner, next_strip=next_strip)
        controllers.append(controller)
        return controller, scanner

    yield build
    for controller in controllers:
        controller.shutdown()


def _settled(c, tmp_path):
    open_new(c, tmp_path / "batch")
    wait_until(c, lambda: c.state().scanner is ScannerStatus.NOT_READY)
    wait_until(c, lambda: True)  # one more tick: the state built from that reading
    return c.state()


def test_a_cold_scanner_offers_only_first_load(make, tmp_path):
    c, _ = make(cold=True)
    state = _settled(c, tmp_path)
    assert state.can_first_load and not state.can_load_next


def test_a_warm_scanner_offers_only_the_quick_load(make, tmp_path):
    c, _ = make(cold=False)
    state = _settled(c, tmp_path)
    assert state.can_load_next and not state.can_first_load


def test_an_unreadable_warmth_offers_both_as_before(make, tmp_path):
    c, _ = make(cold=None)
    state = _settled(c, tmp_path)
    assert state.can_first_load and state.can_load_next


def test_with_the_quick_load_switched_off_first_load_stays_the_way_in(make, tmp_path):
    c, _ = make(cold=False, next_strip=False)
    state = _settled(c, tmp_path)
    assert state.can_first_load and not state.can_load_next


def test_first_load_on_a_warm_scanner_is_refused_and_says_what_to_press(make, tmp_path):
    c, scanner = make(cold=False)
    _settled(c, tmp_path)
    c.first_load()
    wait_until(c, lambda: c.state().banner is not None)
    assert c.state().banner.message == first_load_module.WARM
    assert scanner.calls == [] and not c.state().holder_busy


def test_the_quick_load_on_a_cold_scanner_is_refused_and_says_what_to_press(make, tmp_path):
    c, scanner = make(cold=True)
    _settled(c, tmp_path)
    c.load_next_holder()
    wait_until(c, lambda: c.state().banner is not None)
    assert c.state().banner.message == holder_module.COLD
    assert scanner.load_calls == 0


def test_a_cold_scanner_still_gets_its_first_load(make, tmp_path):
    c, scanner = make(cold=True)
    _settled(c, tmp_path)
    c.first_load()
    wait_until(c, lambda: c.state().load_phase == "await_reinsert")
    c.first_load_done()
    wait_until(c, lambda: c.state().load_phase == "done" and not c.state().holder_busy)
    assert scanner.calls == ["first load"]


def test_the_poller_keeps_the_last_warmth_and_forgets_it_on_a_failed_read(sweep600_dir):
    scanner = _Scanner(sweep600_dir, cold=True)
    poller = StatusPoller(scanner, lambda: 0.0, 5.0, lambda *_: None)

    def poll():
        poller.poll()
        assert poller.wait_idle(2.0)

    poll()
    assert poller.peek_cold() is True
    scanner.cold = False
    poll()
    assert poller.peek_cold() is False
    scanner.cold = "raise"
    poll()
    assert poller.peek_cold() is None
