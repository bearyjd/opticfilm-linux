"""Through the controller: a slide turned and put back while another renders still exports."""

import dataclasses
import os
import threading
from pathlib import Path

import pytest

from controller_helpers import make_controller, scan_when_ready, wait_until
from opticfilm_linux.batch import export as exports

SETTLED = ("held", "failed", "blocked")  # "verified" passes on its way to "held"


@pytest.fixture
def gated(sweep600_dir, tmp_path, monkeypatch):
    """An auto-export batch whose renders each wait for the test to let them go."""
    real = exports.enhance_slide
    started = [threading.Event() for _ in range(40)]
    release = [threading.Event() for _ in range(40)]
    count = []

    def render(*args, **kwargs):
        count.append(True)
        index = len(count) - 1
        started[index].set()
        assert release[index].wait(60)
        return real(*args, **kwargs)

    monkeypatch.setattr(exports, "enhance_slide", render)
    controller = make_controller(sweep600_dir)
    album = tmp_path / "album"
    controller.new_batch(
        tmp_path / "batch", "Test", "", None, 600, auto_export=True, export_dir=str(album)
    )
    wait_until(controller, lambda: controller.state().batch_name == "Test")
    scan_when_ready(controller)
    wait_until(controller, started[0].is_set)  # slide 1 renders unturned
    yield controller, started, release, album
    for event in release:
        event.set()
    controller.shutdown()


def _tray(controller):
    return controller._session.store.snapshot().trays[0]


def _slide(controller, position):
    return next(s for s in _tray(controller).slides if s.position == position)


def _shown(controller, position, rotation):
    """The slide has this rotation and its preview is drawn again."""
    slide = _slide(controller, position)
    return slide.settings.rotation == rotation and not slide.preview_stale


def _turn_to(controller, position, rotation):
    settings = dataclasses.replace(_slide(controller, position).settings, rotation=rotation)
    controller.edit_slide(1, position, settings)
    wait_until(controller, lambda: _shown(controller, position, rotation))


def _settle(controller, release, album):
    for event in release:
        event.set()
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)
    tray = _tray(controller)
    assert tray.auto == "held", tray.auto_error  # waits for the first tray's removal approval
    assert all(s.exported for s in tray.slides)
    receipted = {Path(r.export_path).name for s in tray.slides for r in s.exports}
    assert set(os.listdir(album)) == receipted


def test_turned_and_turned_back_while_another_slide_renders(gated):
    controller, started, release, album = gated
    _turn_to(controller, 1, 180)
    release[0].set()
    wait_until(controller, started[1].is_set)  # slide 2 renders; slide 1 was refused
    _turn_to(controller, 1, 0)
    _settle(controller, release, album)


def test_turned_then_undone_while_another_slide_renders(gated):
    controller, started, release, album = gated
    controller.select_slide(1, 1)
    controller.rotate_selection(2)
    wait_until(controller, lambda: _shown(controller, 1, 180))
    release[0].set()
    wait_until(controller, started[1].is_set)
    controller.undo()
    wait_until(controller, lambda: _shown(controller, 1, 0))
    _settle(controller, release, album)
