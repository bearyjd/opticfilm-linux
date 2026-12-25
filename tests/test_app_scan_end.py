"""The controller publishes each scan that fully ended, so the window can call the owner."""

import pytest

from controller_helpers import make_controller, open_new, wait_until
from opticfilm_linux.app.state import ScanEnd
from opticfilm_linux.scanner.base import ScanError


@pytest.fixture
def built(sweep600_dir):
    made = []

    def build(**kwargs):
        controller = make_controller(sweep600_dir, **kwargs)
        made.append(controller)
        return controller

    yield build
    for controller in made:
        controller.shutdown()


def _scan(controller):
    wait_until(controller, lambda: controller.state().can_scan)
    controller.scan()
    wait_until(controller, lambda: controller.state().scan_end is not None)
    return controller.state()


def test_no_scan_end_before_any_scan(built, tmp_path):
    controller = built()
    open_new(controller, tmp_path / "b")
    assert controller.state().scan_end is None


def test_a_good_scan_is_published_once_with_its_batch(built, tmp_path):
    controller = built()
    open_new(controller, tmp_path / "b")
    state = _scan(controller)
    assert state.scan_end == ScanEnd(1, state.batch_session, 1, True, 0)
    controller.tick()
    assert controller.state().scan_end.count == 1


def test_a_failed_scan_is_published_as_not_ok(built, tmp_path):
    def fail():
        raise ScanError("the scanner stopped answering")

    controller = built(before_scan=fail)
    open_new(controller, tmp_path / "b")
    end = _scan(controller).scan_end
    assert end.ok is False and end.number == 1


def test_the_count_grows_with_each_scan(built, tmp_path):
    controller = built()
    open_new(controller, tmp_path / "b")
    first = _scan(controller).scan_end
    wait_until(controller, lambda: controller.state().can_scan)
    controller.scan()
    wait_until(controller, lambda: controller.state().scan_end.count == first.count + 1)
    assert controller.state().scan_end.number == 2
