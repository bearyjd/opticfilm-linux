"""The window remembers what the controller says really happened, not what it last asked for."""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QUrl

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.prefs import (
    MemoryPrefs,
    last_writable,
    layout_defaults,
    recent_batches,
    remember_layout,
)
from opticfilm_linux.app.qt.app import create_engine, scanner_factory
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.app.qt.images import PreviewProvider
from opticfilm_linux.batch.store import BatchStore

qapp = smoke.qapp


def _build(sweep600_dir, prefs):
    controller = Controller(scanner_factory(sweep600_dir))
    bridge = Bridge(controller, prefs, demo_dpi=600)
    provider = PreviewProvider(lambda n, p, k: controller.preview_path(n, p, k))
    engine, warnings = create_engine(bridge, provider, size=(1220, 780))
    assert engine.rootObjects(), warnings
    return bridge, engine


@pytest.fixture
def window(qapp, sweep600_dir):
    prefs = MemoryPrefs()
    bridge, engine = _build(sweep600_dir, prefs)
    yield bridge, prefs
    bridge.shutdown()
    engine.deleteLater()


def _stored(directory, **layout):
    BatchStore.create(directory, directory.name, **layout).close()
    return directory


def _drain(bridge):
    """Let the queued commands finish while the window is not polling."""
    bridge._controller._command.submit(lambda: None).result(timeout=60)


def _recent(prefs):
    return [r.path for r in recent_batches(prefs)]


def test_overlapping_opens_remember_what_attached(window, tmp_path):
    bridge, prefs = window
    a, missing = _stored(tmp_path / "A"), tmp_path / "B"
    bridge.openBatch(str(a), False)
    bridge.openBatch(str(missing), False)
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBanner)
    assert _recent(prefs) == [a]
    assert last_writable(prefs) == a

    bridge.forgetBatch(str(a))
    bridge.poll()
    assert _recent(prefs) == [] and last_writable(prefs) is None
    bridge.openBatch(str(a), False)
    smoke._wait(bridge, lambda: _recent(prefs) == [a])
    assert last_writable(prefs) == a


def test_the_locked_banner_opens_the_locked_batch_read_only(window, tmp_path):
    bridge, prefs = window
    locked = _stored(tmp_path / "Locked")
    holder = BatchStore.open(locked)
    try:
        bridge.openBatch(str(locked), False)
        _drain(bridge)
        smoke._wait(bridge, lambda: bridge.bannerLocked)
        assert _recent(prefs) == []
        bridge.openLastReadonly()
        smoke._wait(bridge, lambda: bridge.hasBatch)
        assert bridge.readonly and _recent(prefs) == [locked]
        assert last_writable(prefs) is None
    finally:
        holder.close()


def test_readonly_open_is_not_last_writable(window, tmp_path):
    bridge, prefs = window
    a, b = _stored(tmp_path / "A"), _stored(tmp_path / "B")
    bridge.openBatch(str(a), False)
    bridge.openBatch(str(b), True)
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBatch)
    assert _recent(prefs) == [b, a]
    assert last_writable(prefs) == a


def test_finish_box_then_close_updates_next_box(window, tmp_path):
    bridge, prefs = window
    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    bridge.newBatch(parent, "Boxes", "", "", 600, collection="Fam", box=3)
    _drain(bridge)
    bridge.finishBox(True)
    _drain(bridge)
    bridge.closeBatch()
    _drain(bridge)
    smoke._wait(bridge, lambda: not bridge.hasBatch and bridge.nextBox == 5)
    assert layout_defaults(prefs).next_box == 5
    assert layout_defaults(prefs).collection == "Fam"


def test_collectionless_batch_does_not_rewrite_layout(window, tmp_path):
    bridge, prefs = window
    remember_layout(prefs, "Family", "Maine", "c", 120, 3)
    before = layout_defaults(prefs)
    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    bridge.newBatch(parent, "Plain", "", "", 600)
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBatch)
    assert bridge._state.layout_commit is not None  # the commit arrived and was ignored
    assert _recent(prefs) == [tmp_path / "Plain"]
    assert layout_defaults(prefs) == before


def test_opening_does_not_rewrite_layout(window, tmp_path):
    bridge, prefs = window
    remember_layout(prefs, "Family", "Maine", "c", 120, 3)
    before = layout_defaults(prefs)
    other = _stored(tmp_path / "Other", collection="Trips", box=9)
    bridge.openBatch(str(other), False)
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBatch)
    assert layout_defaults(prefs) == before
