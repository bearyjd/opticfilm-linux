"""Through the controller: the owner turns every slide of an exported tray, one after another.

The owner's report: turning the four slides of an exported tray restarted automatic export
between turns, ended "not fully exported" and left numbered files with no receipt.
"""

import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from controller_helpers import make_controller, scan_when_ready, wait_until
from opticfilm_linux.app.auto import AUTO_EDIT_QUIET_S, AutoPipeline
from opticfilm_linux.batch import export as exports
from opticfilm_linux.batch.manifest import from_json
from opticfilm_linux.batch.model import SlideSettings, SlideStatus
from opticfilm_linux.batch.store import MANIFEST_FILE
from opticfilm_linux.output import STAGED_PREFIX

SETTLED = ("held", "failed", "blocked")  # "verified" passes on its way to "held"
GAPS = (0.3, 0.8, 1.5, 0.5)  # human pauses between the turns, in seconds


class Gate:
    """Lets renders through while open; while closed each render waits to be let go."""

    def __init__(self, real):
        self.real = real
        self.closed = False
        self.held: list[tuple[int, threading.Event]] = []  # (render number, its release)
        self.count = 0
        self.lock = threading.Lock()

    def __call__(self, *args, **kwargs):
        with self.lock:
            self.count += 1
            release = threading.Event()
            if self.closed:
                self.held.append((self.count, release))
            else:
                release.set()
        assert release.wait(60)
        return self.real(*args, **kwargs)

    def waiting(self) -> int:
        with self.lock:
            return sum(not e.is_set() for _, e in self.held)

    def release(self, before: float = float("inf")) -> None:
        """Let go of the waiting renders that started before render number ``before``."""
        with self.lock:
            for number, event in self.held:
                if number < before:
                    event.set()

    def open(self) -> None:
        with self.lock:
            self.closed = False
        self.release()


class Clock:
    """The quiet period's clock; it moves only when a test moves it."""

    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# Export restarts soon after a turn, so turns land mid-render.
FAST = {"auto_quiet_s": 0.2, "auto_clock": time.monotonic}


@pytest.fixture
def exported(request, sweep600_dir, tmp_path, monkeypatch):
    """An automatic batch whose first tray has exported all four slides (held for approval).
    The quiet period's clock never moves unless the test moves it: the first export of a
    freshly scanned tray does not wait for it."""
    gate = Gate(exports.enhance_slide)
    monkeypatch.setattr(exports, "enhance_slide", gate)
    settings = {"auto_clock": Clock(), **getattr(request, "param", {})}
    controller = make_controller(sweep600_dir, **settings)
    album = tmp_path / "album"
    controller.new_batch(
        tmp_path / "batch", "Test", "", None, 600, auto_export=True, export_dir=str(album)
    )
    wait_until(controller, lambda: controller.state().batch_name == "Test")
    scan_when_ready(controller)
    trays = controller._session.store.snapshot
    wait_until(controller, lambda: any(t.auto in SETTLED for t in trays().trays))
    assert _tray(controller).auto == "held", _tray(controller).auto_error
    assert len(os.listdir(album)) == 4
    gate.closed = True
    yield controller, gate, album
    gate.open()
    controller.shutdown()


def _tray(controller):
    return controller._session.store.snapshot().trays[0]


def _slide(controller, position):
    return next(s for s in _tray(controller).slides if s.position == position)


def _turn(controller, position):
    """The owner turns one slide a quarter turn, as with the keyboard, and sees it drawn."""
    before = _slide(controller, position).settings.rotation
    controller.select_slide(1, position)
    controller.rotate_selection(1)
    wait_until(
        controller,
        lambda: (
            _slide(controller, position).settings.rotation != before
            and not _slide(controller, position).preview_stale
        ),
    )


def _settle(controller, gate):
    gate.open()
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)


def _small(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("L").reduce(8), dtype=float)


def _quarter_turns(first, current) -> int:
    """How many quarter turns of the first export look most like the current one."""
    base, now = _small(first), _small(current)
    scores = {}
    for k in range(4):
        turned = np.rot90(base, k)
        if turned.shape == now.shape:
            scores[k] = float(np.abs(turned - now).mean())
    return min(scores, key=scores.get)


def _assert_clean_album(controller, album):
    """Exported, one current file per slide that shows its final turn, no file without a
    receipt, no file of a superseded render: only the first export and the final one stay."""
    tray = _tray(controller)
    assert tray.auto == "held", tray.auto_error
    receipted = {Path(r.export_path).name for s in tray.slides for r in s.exports}
    assert set(os.listdir(album)) == receipted  # nothing unrecorded, nothing staged
    for slide in tray.slides:
        assert slide.status is SlideStatus.ACCEPTED and slide.exported
        quarters = slide.settings.rotation // 90
        if not quarters:  # never turned: its first export is its only one
            assert len(slide.exports) == 1
            continue
        first, current = slide.exports  # the untouched export stays; numbered, never replaced
        assert Path(current.export_path).name == Path(slide.export_path).name
        assert _quarter_turns(first.export_path, current.export_path) in {quarters, 4 - quarters}
        with Image.open(current.export_path) as image:
            assert image.size == (current.width, current.height)


@pytest.mark.parametrize("exported", [FAST], indirect=True)
def test_owner_turns_each_slide_while_export_reruns_between_turns(exported):
    """Each turn lands while the export started after the previous turn is rendering."""
    controller, gate, album = exported
    for position, gap in zip((1, 2, 3, 4), GAPS, strict=True):
        started = gate.count
        _turn(controller, position)
        gate.release(before=started + 1)  # the render the turn landed in goes on
        wait_until(controller, lambda n=started: gate.count > n)  # export restarts after the turn
        time.sleep(gap)
    _settle(controller, gate)
    _assert_clean_album(controller, album)


@pytest.mark.parametrize("exported", [FAST], indirect=True)
def test_owner_turns_each_slide_upside_down_while_export_reruns(exported):
    """Two presses per slide: the second lands while the first press's export renders it."""
    controller, gate, album = exported
    for position, gap in zip((1, 2, 3, 4), GAPS, strict=True):
        _turn(controller, position)
        wait_until(controller, lambda: gate.waiting() > 0)  # this slide renders again
        time.sleep(gap)
        _turn(controller, position)  # lands mid-render: that render is stale now
        gate.release()
    _settle(controller, gate)
    _assert_clean_album(controller, album)


@pytest.mark.parametrize("exported", [FAST], indirect=True)
def test_turn_between_numbering_and_marking_leaves_no_file(exported, monkeypatch):
    """A turn that lands after the render got its number but before its receipt is saved."""
    controller, gate, album = exported
    real = exports.publish_staged
    turned = threading.Event()

    def publish(staged, spec):
        final = real(staged, spec)
        if not turned.is_set():
            turned.set()
            store = controller._session.store
            controller.select_slide(1, 1)
            controller.rotate_selection(1)
            deadline = time.monotonic() + 30
            while _slide(controller, 1).settings.rotation != 180:  # the turn is saved
                assert time.monotonic() < deadline
                time.sleep(0.01)
            assert store is controller._session.store
        return final

    monkeypatch.setattr(exports, "publish_staged", publish)
    _turn(controller, 1)  # to 90: auto exports slide 1 again; the second turn lands mid-publish
    gate.open()
    wait_until(controller, turned.is_set)
    wait_until(controller, lambda: _slide(controller, 1).settings.rotation == 180)
    _turn(controller, 2)
    _turn(controller, 2)  # slides 2 to 4 end at 180 as well, so every slide is checked alike
    _turn(controller, 3)
    _turn(controller, 3)
    _turn(controller, 4)
    _turn(controller, 4)
    _settle(controller, gate)
    tray = _tray(controller)
    assert tray.auto == "held", tray.auto_error
    receipted = {Path(r.export_path).name for s in tray.slides for r in s.exports}
    assert set(os.listdir(album)) == receipted
    for slide in tray.slides:
        assert slide.exported and slide.settings.rotation == 180
        with Image.open(slide.export_path) as image:
            first = slide.exports[0]
            assert image.size == (first.width, first.height)  # 180: same shape, current file


def _idle(controller, seconds=0.5):
    """Tick like the UI timer for a while, whatever happens."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        controller.tick()
        time.sleep(0.01)


def test_owner_turns_each_slide_upside_down_and_export_waits_for_the_last_turn(
    exported, monkeypatch
):
    """The owner's case with the quiet period: no export between turns, one after the last.
    No job is even queued meanwhile, so the tray never reads as busy with automatic export."""
    controller, gate, album = exported
    clock = controller._auto_clock
    gate.open()  # renders are counted, none held
    rendered = gate.count
    queued = []
    real = controller._queue_auto
    monkeypatch.setattr(
        controller, "_queue_auto", lambda *a, **k: (queued.append(a), real(*a, **k))
    )
    for position, gap in zip((1, 2, 3, 4), GAPS, strict=True):
        _turn(controller, position)
        clock.now += gap
        _turn(controller, position)
        clock.now += gap
        _idle(controller)
        assert gate.count == rendered  # each turn started the wait again
        assert not queued and not controller._auto_active
    assert _tray(controller).auto == "pending"
    clock.now += AUTO_EDIT_QUIET_S - GAPS[-1] - 0.01
    _idle(controller)
    assert gate.count == rendered
    clock.now += 0.02
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)
    assert gate.count == rendered + 4  # each slide once, after the last turn
    _assert_clean_album(controller, album)


def test_an_export_queued_before_an_edit_waits_when_it_starts(exported):
    """A job already queued when an edit is saved checks the quiet period as it starts."""
    controller, gate, album = exported
    clock = controller._auto_clock
    gate.open()
    rendered = gate.count
    _turn(controller, 1)
    _turn(controller, 1)
    clock.now = 10.0
    controller._note_edit((1,))  # an edit saved after the job below was queued
    with controller._lock:
        controller._auto_active.add(1)
    controller._queue_auto(controller._session, 1)
    _idle(controller)
    assert gate.count == rendered
    clock.now += AUTO_EDIT_QUIET_S
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)
    assert gate.count == rendered + 1
    _assert_clean_album(controller, album)


def test_manual_export_and_scanning_never_wait_for_the_quiet_period(exported):
    controller, gate, album = exported
    clock = controller._auto_clock
    gate.open()
    _turn(controller, 1)  # the clock stands still: automatic export of tray 1 keeps waiting
    _idle(controller)
    assert _tray(controller).auto == "pending" and not _slide(controller, 1).exported
    controller.export(album, "jpeg")
    wait_until(controller, lambda: _slide(controller, 1).exported)
    scan_when_ready(controller)
    trays = lambda: controller._session.store.snapshot().trays  # noqa: E731
    wait_until(controller, lambda: len(trays()) == 2 and trays()[1].auto in SETTLED)
    assert all(s.exported for s in trays()[1].slides)  # a fresh tray: exported at once
    assert _tray(controller).auto == "pending"
    clock.now += AUTO_EDIT_QUIET_S
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)
    assert _tray(controller).auto == "held", _tray(controller).auto_error
    receipted = {Path(r.export_path).name for t in trays() for s in t.slides for r in s.exports}
    assert set(os.listdir(album)) == receipted


@pytest.mark.parametrize("exported", [FAST], indirect=True)
def test_closing_mid_export_then_reopening_leaves_no_unrecorded_file(exported, sweep600_dir):
    """The batch is closed while a stale render is on its way; then the app starts again."""
    controller, gate, album = exported
    directory = controller._session.store.directory
    _turn(controller, 1)
    wait_until(controller, lambda: gate.waiting() > 0)  # slide 1 renders again
    _turn(controller, 1)  # that render is stale now
    _turn(controller, 2)
    controller.close_batch()
    wait_until(controller, controller._cancel_auto.is_set)
    gate.release()
    wait_until(controller, lambda: controller._session is None)
    manifest = from_json((directory / MANIFEST_FILE).read_text())
    receipted = {Path(r.export_path).name for s in manifest.trays[0].slides for r in s.exports}
    assert set(os.listdir(album)) == receipted  # the stale render left nothing behind
    leftover = album / f"{STAGED_PREFIX}0123456789abcdef.jpg"  # as if a crash left it long ago
    leftover.write_bytes(b"partial")
    os.utime(leftover, (1, 1))
    gate.open()
    reopened = make_controller(sweep600_dir, auto_quiet_s=0.2, auto_clock=time.monotonic)
    try:
        reopened.open_batch(directory)
        wait_until(reopened, lambda: reopened._session is not None)
        wait_until(reopened, lambda: _tray(reopened).auto in SETTLED)
        assert not leftover.exists()  # cleared by the next export to that folder
        _assert_clean_album(reopened, album)
    finally:
        reopened.shutdown()


def _settled_after(controller, clock):
    """Let the quiet period pass and automatic export settle."""
    clock.now += AUTO_EDIT_QUIET_S
    wait_until(controller, lambda: _tray(controller).auto in SETTLED)
    wait_until(controller, lambda: not any(s.preview_stale for s in _tray(controller).slides))


def _undo_after_a_turn(controller, clock):
    controller.select_slide(1, 1)
    controller.rotate_selection(1)
    wait_until(controller, lambda: _slide(controller, 1).settings.rotation == 90)
    _settled_after(controller, clock)
    return controller.undo


def _selected(action):
    def edit(controller, _clock):
        controller.select_slide(1, 1)
        return lambda: action(controller)

    return edit


TURNED = SlideSettings(rotation=90)

EDITS = {
    "turn": lambda c, _k: lambda: c.edit_slide(1, 1, TURNED),
    "rotate": lambda c, _k: lambda: c.rotate(1, 1, 1),
    "mirror": lambda c, _k: lambda: c.mirror(1, 1),
    "status": lambda c, _k: lambda: c.set_status(1, 1, SlideStatus.NEEDS_LOOK),
    "mode": lambda c, _k: lambda: c.set_tray_mode(1, "negative"),
    "batch orientation": lambda c, _k: lambda: c.set_batch_orientation(180, False),
    "selection status": _selected(lambda c: c.set_selection_status(SlideStatus.NEEDS_LOOK)),
    "selection turn": _selected(lambda c: c.rotate_selection(1)),
    "selection toggle": _selected(lambda c: c.toggle_selection_accepted()),
    "undo": _undo_after_a_turn,
}


@pytest.mark.parametrize("kind", EDITS)
def test_each_kind_of_edit_waits_for_the_quiet_period(exported, monkeypatch, kind):
    controller, gate, _album = exported
    clock = controller._auto_clock
    gate.open()
    runs = []
    real = AutoPipeline.run
    monkeypatch.setattr(AutoPipeline, "run", lambda self, n: (runs.append(n), real(self, n)))
    edit = EDITS[kind](controller, clock)
    before = _tray(controller)
    started = len(runs)
    edit()
    wait_until(controller, lambda: _tray(controller) != before)
    wait_until(controller, lambda: not any(s.preview_stale for s in _tray(controller).slides))
    _idle(controller)
    assert len(runs) == started, "automatic export started during the quiet period"
    _settled_after(controller, clock)
    assert len(runs) > started  # it never waits for good
