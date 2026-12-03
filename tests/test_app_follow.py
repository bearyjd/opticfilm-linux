"""The view follows the latest tray that is ready to label, and never while the owner is busy."""

import dataclasses

import pytest

from controller_helpers import (
    gate_enhancement,
    make_controller,
    open_new,
    scan_when_ready,
    wait_until,
)
from opticfilm_linux.app import commands
from opticfilm_linux.batch.events import TrayStageChanged
from opticfilm_linux.batch.model import SlideRecord, TrayRecord, TrayStage
from opticfilm_linux.batch.runner import BatchRunner


@pytest.fixture
def enhance_gate(monkeypatch):
    """Every enhancement waits for the test, which releases it with ``set()``."""
    release = gate_enhancement(monkeypatch)
    release.clear()
    yield release
    release.set()


@pytest.fixture
def controller(sweep600_dir):
    c = make_controller(sweep600_dir)
    yield c
    c.shutdown()


def _seed(c, *numbers):
    trays = tuple(
        TrayRecord(number, TrayStage.REVIEW, slides=(SlideRecord(1), SlideRecord(2)))
        for number in numbers
    )
    c._session.store.update(lambda m: dataclasses.replace(m, trays=trays))


def _publish(c):
    """Apply queued events as the UI timer does, then rebuild on this thread."""
    c.tick()
    c._refresher.submit(lambda: None).result(30)
    c._rebuild()
    return c.state()


def _stage(c, number, stage=TrayStage.REVIEW):
    c._session.runner.events.put(TrayStageChanged(number, stage))
    return _publish(c)


@pytest.fixture
def batch(controller, tmp_path, monkeypatch):
    """An open batch with four trays on disk and none shown; stages are reported by hand."""
    monkeypatch.setattr(BatchRunner, "_queue_stale_previews", lambda self: None)
    open_new(controller, tmp_path / "b")
    _seed(controller, 1, 2, 3, 4)
    assert _publish(controller).selected is None
    return controller


def _stage_of(c, number):
    return next((t.stage for t in c.state().trays if t.number == number), None)


def test_first_tray_is_shown_only_once_ready(controller, tmp_path, enhance_gate):
    open_new(controller, tmp_path / "b")
    scan_when_ready(controller)
    wait_until(controller, lambda: _stage_of(controller, 1) is TrayStage.ENHANCING)
    assert controller.state().selected is None and controller.state().follow_revision == 0
    enhance_gate.set()
    wait_until(controller, lambda: controller.state().selected == 1)
    assert controller.state().follow_revision == 1 and len(controller.state().slides) == 4


@pytest.mark.parametrize("busy", ["editing", "selecting"])
def test_first_tray_not_shown_when_editing_or_selecting(controller, tmp_path, enhance_gate, busy):
    """After Finish box nothing is shown; the new section's first tray waits for a free owner."""
    c = controller
    c.new_batch(tmp_path / "b", "Family", "", None, 600, collection="family")
    wait_until(c, lambda: c.state().batch_name == "Family" and c.state().can_scan)
    enhance_gate.set()
    scan_when_ready(c)
    wait_until(c, lambda: c.state().selected == 1 and c.state().can_finish_box)
    c.select_slide(1, 1)
    c.finish_box(False)
    wait_until(c, lambda: c.state().section == "b" and c.state().can_scan)
    assert c.state().selected is None and c.state().selection == {(1, 1)}
    if busy == "editing":
        c.clear_selection()
        c.set_editing(True)
    enhance_gate.clear()
    scan_when_ready(c)
    wait_until(c, lambda: _stage_of(c, 2) is TrayStage.ENHANCING)
    enhance_gate.set()
    wait_until(c, lambda: _stage_of(c, 2) is TrayStage.REVIEW)
    state = _publish(c)
    assert state.selected is None and state.follow_revision == 1


def _select_slides(c):
    c.select_slide(1, 1)


def _select_trays(c):
    c._session.store.update_tray(1, slides=())  # a tray without selectable slides
    _publish(c)
    c.select_tray_slides(1)


@pytest.mark.parametrize(
    "occupy,release",
    [
        (_select_slides, lambda c: c.clear_selection()),
        (_select_trays, lambda c: c.clear_selection()),
        (lambda c: c.set_editing(True), lambda c: c.set_editing(False)),
    ],
    ids=["slides selected", "trays selected", "editing"],
)
def test_a_busy_owner_blocks_the_follow_without_replay(batch, occupy, release):
    c = batch
    assert _stage(c, 1).selected == 1
    occupy(c)
    before = _publish(c)
    after = _stage(c, 2)
    assert (after.selected, after.selection) == (before.selected, before.selection)
    assert after.selection_summary.trays == before.selection_summary.trays
    assert after.follow_revision == before.follow_revision
    release(c)
    assert _publish(c).selected == 1  # the blocked move is not replayed
    state = _stage(c, 3)
    assert state.selected == 3 and state.follow_revision == before.follow_revision + 1


@pytest.mark.parametrize(
    "stage",
    [s for s in TrayStage if s is not TrayStage.REVIEW],
    ids=str,
)
@pytest.mark.parametrize("shown", [None, 1], ids=["nothing shown", "tray shown"])
def test_only_a_tray_ready_for_review_moves_the_view(batch, stage, shown):
    c = batch
    c.select_tray(shown)
    state = _stage(c, 2, stage)
    assert state.selected == shown and state.follow_revision == 0


def test_older_tray_becoming_ready_never_moves_the_view_back(batch):
    c = batch
    assert _stage(c, 3).selected == 3
    for stage in (TrayStage.SCANNING, TrayStage.ENHANCING, TrayStage.REVIEW):
        state = _stage(c, 1, stage)
        assert state.selected == 3 and state.follow_revision == 1
    c.select_tray(2)
    assert _stage(c, 4).selected == 4  # forward from the owner's own choice


def test_follow_revision_increments_only_on_a_real_move(batch):
    c = batch
    assert _stage(c, 2).follow_revision == 1
    assert _stage(c, 2).follow_revision == 1  # already shown
    assert _stage(c, 1).follow_revision == 1  # older
    c.select_tray(3)  # the owner's own move
    assert _publish(c).follow_revision == 1
    c.select_slide(1, 1)  # a gesture publishes at once
    assert c.state().follow_revision == 1
    c.clear_selection()
    state = _stage(c, 4)
    assert state.selected == 4 and state.follow_revision == 2


def _ready_but_not_shown(c, number):
    """Tray 1 is shown; tray ``number`` is ready and drained, with no refresh published since."""
    if c.state().selected != 1:
        assert _stage(c, 1).selected == 1
    c._session.runner.events.put(TrayStageChanged(number, TrayStage.REVIEW))
    c._drain_events()


def _shown(c):
    state = c.state()
    return state.selected, state.follow_revision


@pytest.mark.parametrize(
    "occupy,release",
    [
        (lambda c: c.set_editing(True), lambda c: c.set_editing(False)),
        (lambda c: c.set_editing(True), lambda c: None),
        (lambda c: [c.set_editing(True), c.set_editing(False)], lambda c: None),
        (_select_slides, lambda c: c.clear_selection()),
        (_select_slides, lambda c: None),
        (lambda c: [_select_slides(c), c.clear_selection()], lambda c: None),
        (lambda c: c.select_tray(1), lambda c: None),
    ],
    ids=[
        "typing",
        "still typing",
        "typed and left",
        "slide clicked",
        "slide still selected",
        "slide clicked off",
        "shown tray chosen",
    ],
)
def test_a_follow_not_yet_shown_is_dropped_when_the_owner_acts(batch, occupy, release):
    c = batch
    _ready_but_not_shown(c, 2)
    occupy(c)
    _publish(c)
    assert _shown(c) == (1, 1)
    release(c)
    _publish(c)
    assert _shown(c) == (1, 1)  # not replayed
    c.set_editing(False)
    c.clear_selection()
    assert _stage(c, 3).follow_revision == 2  # the next ready tray follows a free owner


def test_the_owners_tray_choice_wins_over_a_follow_not_yet_shown(batch):
    c = batch
    _ready_but_not_shown(c, 3)
    c.select_tray(2)  # behind the ready tray: forward-only alone would still move on to it
    _publish(c)
    assert _shown(c) == (2, 1)


def test_an_older_tray_never_overtakes_a_follow_not_yet_shown(batch):
    c = batch
    _ready_but_not_shown(c, 3)
    _ready_but_not_shown(c, 2)
    _publish(c)
    assert _shown(c) == (3, 2)


def test_a_follow_is_published_whole_or_not_at_all(batch):
    """A gesture that patches the state before the refresh must not show half of the move."""
    c = batch
    _ready_but_not_shown(c, 2)
    assert _shown(c) == (1, 1)
    c.clear_selection()
    assert _shown(c) == (1, 1)


def test_a_tray_ready_during_a_refresh_waits_for_the_next_one(batch, monkeypatch):
    """The manifest that refresh read may be older than the event."""
    c = batch
    assert _stage(c, 1).selected == 1
    store = c._session.store
    read = store.snapshot

    def ready_while_reading():
        manifest = read()
        monkeypatch.setattr(store, "snapshot", read)
        c._session.runner.events.put(TrayStageChanged(2, TrayStage.REVIEW))
        c._drain_events()
        return manifest

    c._refresher.submit(lambda: None).result(30)
    monkeypatch.setattr(store, "snapshot", ready_while_reading)
    c._rebuild()
    assert _shown(c) == (1, 1)
    c._rebuild()
    assert _shown(c) == (2, 2)


def test_closing_the_batch_drops_a_follow_not_yet_shown(batch):
    c = batch
    _ready_but_not_shown(c, 2)
    c._detach()  # on this thread, so no refresh can publish the move before the batch is gone
    c._rebuild()
    assert _shown(c) == (None, 1)


def test_finishing_the_box_drops_a_follow_not_yet_shown(controller, tmp_path, monkeypatch):
    c = controller
    c.new_batch(tmp_path / "b", "Family", "", None, 600, collection="family")
    wait_until(c, lambda: c.state().batch_name == "Family" and c.state().can_scan)
    scan_when_ready(c)
    wait_until(c, lambda: c.state().selected == 1 and c.state().can_finish_box)
    advance = commands.advance_section

    def ready_while_closing(store, **kwargs):
        c._session.runner.events.put(TrayStageChanged(2, TrayStage.REVIEW))
        c._drain_events()
        return advance(store, **kwargs)

    monkeypatch.setattr(commands, "advance_section", ready_while_closing)
    c.finish_box(False)
    wait_until(c, lambda: c.state().section == "b" and c.state().can_scan)
    state = _publish(c)
    assert (state.selected, state.follow_revision) == (None, 1)


def test_editing_flag_resets_with_the_batch(batch, tmp_path):
    c = batch
    c.set_editing(True)
    c.close_batch()
    wait_until(c, lambda: c.state().batch_name is None)
    open_new(c, tmp_path / "other")
    _seed(c, 1)
    assert _stage(c, 1).selected == 1


def test_follow_revision_starts_again_with_the_batch(batch, tmp_path):
    """A new page must not read an earlier batch's moves as a move of its own."""
    c = batch
    assert _stage(c, 2).follow_revision == 1
    c.close_batch()
    wait_until(c, lambda: c.state().batch_name is None)
    c.open_batch(tmp_path / "b")
    wait_until(c, lambda: c.state().selected == 1)
    assert c.state().follow_revision == 0


def test_reopened_batch_follows_new_trays(batch, tmp_path):
    c = batch
    c.close_batch()
    wait_until(c, lambda: c.state().batch_name is None)
    c.open_batch(tmp_path / "b")
    wait_until(c, lambda: c.state().selected == 1 and c.state().can_scan)
    scan_when_ready(c)
    wait_until(c, lambda: c.state().selected == 5)
