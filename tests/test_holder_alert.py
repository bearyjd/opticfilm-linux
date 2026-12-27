"""When the scanner calls the owner: one alert per new condition, never for the owner's own clicks.

The decision is Qt-free: ``HolderAlerts.observe`` compares each published state with the one
before it and returns at most one alert.
"""

import dataclasses

import pytest

from opticfilm_linux.app.holder_alert import DONE, HELP, HolderAlerts
from opticfilm_linux.app.state import EMPTY_STATE, Banner, LoadScanStop, ScanEnd, TrayRow
from opticfilm_linux.batch.model import TrayStage
from opticfilm_linux.scanner.base import ScannerStatus

SESSION = 4


def _row(number: int, auto: str = "", stage: TrayStage = TrayStage.REVIEW) -> TrayRow:
    return TrayRow(number, stage, "", None, None, None, 0, False, auto=auto)


def _state(**changes):
    base = {"batch_session": SESSION, "batch_name": "B", "scanner": ScannerStatus.READY}
    return dataclasses.replace(EMPTY_STATE, **{**base, **changes})


def _end(count: int, number: int = 3, ok: bool = True, driver_exit: int = 0, session=SESSION):
    return ScanEnd(count, session, number, ok, driver_exit)


def _stop(count: int, reason: str, session=SESSION) -> LoadScanStop:
    return LoadScanStop(count, session, reason)


@pytest.fixture
def alerts():
    made = HolderAlerts()
    made.observe(_state())  # the batch is open: the baseline
    return made


def _scan(alerts, end, **after):
    """A scan starts, then ends with ``end``; returns what the end produced."""
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.BUSY)) is None
    return alerts.observe(_state(scan_end=end, **after))


# -- triggers -------------------------------------------------------------------------------


def test_a_good_scan_says_the_holder_is_done(alerts):
    alert = _scan(alerts, _end(1, number=3))
    assert alert is not None and alert.kind == DONE
    assert "Holder 3" in alert.body
    assert "next one" in alert.body


def test_a_failed_scan_asks_for_help(alerts):
    alert = _scan(alerts, _end(1, number=2, ok=False))
    assert alert is not None and alert.kind == HELP
    assert "holder 2" in alert.body.lower()


def test_a_good_scan_with_a_driver_error_asks_for_help(alerts):
    alert = _scan(alerts, _end(1, driver_exit=5))
    assert alert is not None and alert.kind == HELP


def test_a_good_scan_ending_in_a_fault_asks_for_help(alerts):
    alert = _scan(alerts, _end(1), scanner=ScannerStatus.INTERRUPTED)
    assert alert is not None and alert.kind == HELP


@pytest.mark.parametrize(
    "fault", [ScannerStatus.INTERRUPTED, ScannerStatus.ERROR, ScannerStatus.NOT_CONNECTED]
)
def test_a_fault_while_scanning_asks_for_help(alerts, fault):
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.BUSY)) is None
    alert = alerts.observe(_state(scan_pending=True, scanner=fault))
    assert alert is not None and alert.kind == HELP


def test_a_fault_during_the_automatic_eject_asks_for_help(alerts):
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.BUSY)) is None
    assert alerts.observe(_state(holder_busy=True, scanner=ScannerStatus.BUSY)) is None
    alert = alerts.observe(_state(holder_busy=True, scanner=ScannerStatus.ERROR))
    assert alert is not None and alert.kind == HELP


def test_after_the_automatic_eject_the_holder_is_done(alerts):
    alert = _scan(alerts, dataclasses.replace(_end(1, number=4), ejected=True))
    assert alert is not None and alert.kind == DONE and "Holder 4" in alert.body


def test_a_failed_automatic_eject_asks_for_help(alerts):
    alert = _scan(alerts, dataclasses.replace(_end(1, number=4), ejected=False))
    assert alert is not None and alert.kind == HELP
    assert "holder 4" in alert.body.lower() and "eject" in alert.body.lower()


def test_a_failed_automatic_export_asks_for_help(alerts):
    alerts.observe(_state(trays=(_row(1, auto="pending"),)))
    alert = alerts.observe(_state(trays=(_row(1, auto="failed"),)))
    assert alert is not None and alert.kind == HELP
    assert "holder 1" in alert.body.lower()
    assert "export" in alert.body.lower()


def test_a_failed_load_and_scan_asks_for_help(alerts):
    alerts.observe(_state(holder_busy=True, load_scan_phase="loading"))
    alert = alerts.observe(_state(load_scan_phase="failed", load_scan_stop=_stop(1, "load")))
    assert alert is not None and alert.kind == HELP
    assert "load" in alert.body.lower()


def test_a_scan_refused_after_load_and_scan_loaded_the_holder_asks_for_help(alerts):
    alerts.observe(_state(scan_pending=True, load_scan_phase="scanning"))
    alert = alerts.observe(_state(load_scan_stop=_stop(1, "scan")))
    assert alert is not None and alert.kind == HELP
    assert "loaded" in alert.body and "scan" in alert.body


def test_each_failed_load_and_scan_press_calls(alerts):
    """A second press that fails again is a new episode, though no scan ran between them."""
    previous = None
    for count in (1, 2):
        assert alerts.observe(_state(load_scan_stop=previous, load_scan_phase="loading")) is None
        previous = _stop(count, "load")
        stopped = _state(load_scan_stop=previous, load_scan_phase="failed")
        assert alerts.observe(stopped).kind == HELP


def test_every_alert_has_a_title_and_plain_body(alerts):
    alert = _scan(alerts, _end(1))
    assert alert.title and alert.body.endswith(".")


# -- never ----------------------------------------------------------------------------------


def test_a_refused_click_says_nothing(alerts):
    """The owner's own Scan press, refused: a banner and no scan end."""
    assert alerts.observe(_state(scan_pending=True)) is None
    assert alerts.observe(_state(banner=Banner("The scanner is not ready."))) is None


def test_opening_a_batch_says_nothing():
    alerts = HolderAlerts()
    assert alerts.observe(EMPTY_STATE) is None
    opened = _state(
        scan_end=_end(7),
        trays=(_row(1, auto="failed"),),
        scanner=ScannerStatus.NOT_CONNECTED,
        load_scan_phase="failed",
        load_scan_stop=_stop(3, "load"),
    )
    assert alerts.observe(opened) is None


def test_switching_to_another_batch_says_nothing(alerts):
    other = _state(
        batch_session=SESSION + 1,
        scan_end=_end(2, session=SESSION + 1),
        trays=(_row(1, auto="failed"),),
    )
    assert alerts.observe(other) is None


def test_a_scan_end_of_another_batch_says_nothing(alerts):
    assert alerts.observe(_state(scan_end=_end(1, session=SESSION - 1))) is None


def test_the_same_state_again_says_nothing(alerts):
    done = _state(scan_end=_end(1))
    assert _scan(alerts, _end(1)) is not None
    assert alerts.observe(done) is None
    assert alerts.observe(done) is None


def test_a_lasting_fault_is_said_once(alerts):
    alerts.observe(_state(scan_pending=True))
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.ERROR)) is not None
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.ERROR)) is None


def test_a_fault_then_the_failed_scan_is_one_call_for_help(alerts):
    alerts.observe(_state(scan_pending=True))
    assert alerts.observe(_state(scan_pending=True, scanner=ScannerStatus.ERROR)).kind == HELP
    assert alerts.observe(_state(scan_end=_end(1, ok=False), scanner=ScannerStatus.ERROR)) is None


def test_the_next_scan_may_call_again(alerts):
    assert _scan(alerts, _end(1, ok=False)).kind == HELP
    assert _scan(alerts, _end(2, ok=False)).kind == HELP


@pytest.mark.parametrize("fault", [ScannerStatus.NOT_CONNECTED, ScannerStatus.ERROR])
def test_a_scanner_switched_off_after_the_scan_while_idle_says_nothing(alerts, fault):
    """The holder is done and nothing runs: switching the scanner off is the owner's doing."""
    assert _scan(alerts, _end(1)).kind == DONE
    assert alerts.observe(_state(scan_end=_end(1), scanner=fault)) is None


@pytest.mark.parametrize("reason", ["closing", "refused"])
def test_a_load_and_scan_stopped_by_a_close_or_refused_at_once_says_nothing(alerts, reason):
    """Closing the batch during the load, or another program holding the scanner when the
    owner pressed: the owner is at the window."""
    alerts.observe(_state(holder_busy=True, load_scan_phase="loading"))
    stopped = _state(load_scan_phase="failed", load_scan_stop=_stop(1, reason))
    assert alerts.observe(stopped) is None


def test_a_load_and_scan_phase_without_a_stop_says_nothing(alerts):
    alerts.observe(_state(holder_busy=True, load_scan_phase="loading"))
    assert alerts.observe(_state(load_scan_phase="failed")) is None


def test_a_load_and_scan_stop_of_another_batch_says_nothing(alerts):
    assert alerts.observe(_state(load_scan_stop=_stop(1, "load", session=SESSION - 1))) is None


def test_a_fault_with_no_scan_says_nothing(alerts):
    """Unplugging the scanner while reviewing is the owner's business."""
    assert alerts.observe(_state(scanner=ScannerStatus.NOT_CONNECTED)) is None


def test_an_export_still_failed_says_nothing_again(alerts):
    alerts.observe(_state(trays=(_row(1, auto="pending"),)))
    assert alerts.observe(_state(trays=(_row(1, auto="failed"),))) is not None
    assert alerts.observe(_state(trays=(_row(1, auto="failed"), _row(2)))) is None


def test_nothing_once_closing(alerts):
    alerts.observe(_state(scan_pending=True))
    alerts.close()
    assert alerts.observe(_state(scan_end=_end(1, ok=False))) is None
    assert alerts.observe(_state(scanner=ScannerStatus.ERROR)) is None


def test_closing_the_batch_says_nothing(alerts):
    alerts.observe(_state(scan_pending=True))
    assert alerts.observe(EMPTY_STATE) is None
