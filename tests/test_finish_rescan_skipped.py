"""Finishing after a re-scan that skipped an opening: a picture only the earlier scan holds is
named before the go, never removed unsaid (re-review of #183 at 4c72d87).

Real runner and fake scanner, no hardware. Every name here is invented.
"""

import dataclasses
from types import SimpleNamespace

import pytest

from opticfilm_linux.app.finish_text import finish_text
from opticfilm_linux.app.state import FinishView
from opticfilm_linux.batch import export, finish, review
from opticfilm_linux.batch.model import BatchDefaults, SlideStatus
from opticfilm_linux.batch.runner import BatchRunner
from opticfilm_linux.batch.store import BatchStore
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.sweepstore import save_sweep
from synthetic import make_sweep

TIMEOUT = 120


@pytest.fixture(scope="module")
def sweeps(tmp_path_factory):
    four = tmp_path_factory.mktemp("four")
    save_sweep(make_sweep(dpi=600), four)
    three = tmp_path_factory.mktemp("three")
    sweep = dataclasses.replace(
        make_sweep(dpi=600, filled=(True,) * 3, seed=7), positions=(1, 2, 3)
    )
    save_sweep(sweep, three)
    return SimpleNamespace(four=four, three=three)


def _scan(store, sweep_dir, *, rescan=None, skipped=()):
    runner = BatchRunner(store, FakeScanner(sweep_dir))
    try:
        if rescan is None:
            runner.scan_tray(skipped=skipped)
        else:
            runner.rescan_tray(rescan, skipped=skipped)
        assert runner.wait_idle(TIMEOUT)
    finally:
        runner.close()


def _store(tmp_path):
    return BatchStore.create(
        tmp_path / "work" / "lake", name="lake", work_area=True, defaults=BatchDefaults(dpi=600)
    )


def _text(seen):
    view = FinishView(
        (),
        rejected=seen.rejected,
        rescanned=seen.rescanned,
        unlooked=seen.unlooked,
        trays=seen.trays,
        only_earlier=seen.only_earlier,
    )
    return finish_text(SimpleNamespace(finish=view))


def test_a_picture_only_the_earlier_scan_holds_is_named_before_the_go(tmp_path, sweeps):
    with _store(tmp_path) as store:
        _scan(store, sweeps.four)
        review.accept_all(store)  # slide 4 decided, never exported
        _scan(store, sweeps.three, rescan=1, skipped=(4,))
        slide4 = store.snapshot().trays[0].slides[3]
        assert slide4.status is SlideStatus.SKIPPED and not slide4.exports
        review.accept_all(store)
        export.export_batch(store, tmp_path / "library" / "lake", "jpeg")
        seen = finish.shown(store)
        assert seen.only_earlier == ((1, 4),)
        assert "only in the earlier scan" in _text(seen) and "tray 1: slide 4" in _text(seen)
        result = finish.finish_collection(store, approved=dict(seen.rescanned), expected=seen)
        assert result.kept == ()  # named and approved: a warning, not a refusal


def test_an_exported_picture_is_not_named(tmp_path, sweeps):
    """Its export stays, so nothing of it is lost."""
    with _store(tmp_path) as store:
        _scan(store, sweeps.four)
        review.accept_all(store)
        export.export_batch(store, tmp_path / "library" / "lake", "jpeg")
        _scan(store, sweeps.three, rescan=1, skipped=(4,))
        review.accept_all(store)
        export.export_batch(store, tmp_path / "library" / "lake", "jpeg")
        assert finish.shown(store).only_earlier == ()


def test_an_opening_the_earlier_scan_skipped_too_is_not_named(tmp_path, sweeps):
    with _store(tmp_path) as store:
        _scan(store, sweeps.three, skipped=(4,))
        review.accept_all(store)
        _scan(store, sweeps.three, rescan=1, skipped=(4,))
        review.accept_all(store)
        export.export_batch(store, tmp_path / "library" / "lake", "jpeg")
        assert finish.shown(store).only_earlier == ()


def test_a_newly_skipped_picture_at_the_go_is_a_change(tmp_path, sweeps):
    with _store(tmp_path) as store:
        _scan(store, sweeps.four)
        review.accept_all(store)
        before = finish.shown(store)
        _scan(store, sweeps.three, rescan=1, skipped=(4,))
        review.accept_all(store)
        export.export_batch(store, tmp_path / "library" / "lake", "jpeg")
        stale = dataclasses.replace(finish.shown(store), only_earlier=before.only_earlier)
        with pytest.raises(finish.FinishRefused):
            finish.finish_collection(store, approved=dict(stale.rescanned), expected=stale)
        assert any(store.tray_dir(1).glob("sweep-1"))
