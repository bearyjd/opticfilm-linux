"""The window remembers what the controller says really happened, not what it last asked for."""

import dataclasses
import fcntl
import os
import threading

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QObject, QSettings, Qt, QUrl
from PySide6.QtWidgets import QApplication

from opticfilm_linux.app import commands
from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.prefs import (
    MemoryPrefs,
    last_writable,
    last_writable_record,
    layout_defaults,
    recent_batches,
    remember_layout,
    remember_writable,
)
from opticfilm_linux.app.qt import app as app_module
from opticfilm_linux.app.qt import settings as settings_module
from opticfilm_linux.app.qt.app import create_engine, scanner_factory
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.app.qt.images import PreviewProvider
from opticfilm_linux.batch import store as store_module
from opticfilm_linux.batch.model import TrayRecord, TrayStage
from opticfilm_linux.batch.store import BatchStore

qapp = smoke.qapp


def _build(sweep600_dir, prefs, demo_dpi=600):
    controller = Controller(scanner_factory(sweep600_dir), reopen_prefs=lambda: prefs)
    bridge = Bridge(controller, prefs, demo_dpi=demo_dpi)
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
    _drain(bridge)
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


@pytest.fixture
def banner_window(qapp, sweep600_dir):
    bridge, engine = _build(sweep600_dir, MemoryPrefs())
    yield bridge, engine.rootObjects()[0]
    bridge.shutdown()
    engine.deleteLater()


def _locked_banner(bridge, root, action, folder):
    """Run ``action``, wait for the locked banner about ``folder``, and for its button."""
    action()
    _drain(bridge)
    smoke._wait(bridge, lambda: str(folder) in bridge.bannerDetail and bridge.bannerLocked)
    smoke._wait(bridge, lambda: smoke._prop(root, "bannerReadonly", "visible") is True)


def _opens_read_only(bridge, root, folder):
    smoke._click(root, "bannerReadonly")
    smoke._wait(bridge, lambda: bridge.hasBatch)
    assert bridge.readonly and bridge._state.batch_dir == folder


def test_the_locked_button_still_works_after_a_close(banner_window, tmp_path):
    bridge, root = banner_window
    locked = _stored(tmp_path / "Locked")
    holder = BatchStore.open(locked)
    try:
        _locked_banner(bridge, root, lambda: bridge.openBatch(str(locked), False), locked)
        bridge.closeBatch()  # the banner stays, so its button must keep working
        _drain(bridge)
        bridge.poll()
        assert bridge.bannerLocked
        _opens_read_only(bridge, root, locked)
    finally:
        holder.close()


def test_a_locked_create_offers_its_own_folder(banner_window, tmp_path, monkeypatch):
    bridge, root = banner_window
    earlier, raced = _stored(tmp_path / "Earlier"), tmp_path / "Raced"
    holders = [BatchStore.open(earlier)]
    acquire = store_module._acquire_lock

    def another_creator_first(folder):
        monkeypatch.setattr(store_module, "_acquire_lock", acquire)
        holders.append(BatchStore.create(folder, folder.name))  # and keeps it open
        return acquire(folder)

    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    try:
        _locked_banner(bridge, root, lambda: bridge.openBatch(str(earlier), False), earlier)
        monkeypatch.setattr(store_module, "_acquire_lock", another_creator_first)
        _locked_banner(bridge, root, lambda: bridge.newBatch(parent, "Raced", "", "", 600), raced)
        assert bridge._state.locked_dir == raced  # never the folder of the earlier banner
        _opens_read_only(bridge, root, raced)
    finally:
        for holder in holders:
            holder.close()


def test_a_create_in_a_held_empty_folder_offers_no_button(banner_window, tmp_path):
    bridge, root = banner_window
    held = tmp_path / "Held"
    held.mkdir()
    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    with open(held / "batch.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        bridge.newBatch(parent, "Held", "", "", 600)
        _drain(bridge)
        smoke._wait(bridge, lambda: bridge.bannerLocked)
        assert bridge._state.locked_dir is None  # there is no batch to read yet
        assert smoke._prop(root, "bannerReadonly", "visible") is False


def test_the_read_only_button_is_hidden_without_a_folder(banner_window, tmp_path):
    bridge, root = banner_window
    locked = _stored(tmp_path / "Locked")
    holder = BatchStore.open(locked)
    try:
        _locked_banner(bridge, root, lambda: bridge.openBatch(str(locked), False), locked)
        bridge._apply(dataclasses.replace(bridge._state, locked_dir=None))
        assert bridge.bannerLocked and not bridge.canOpenLastReadonly
        assert smoke._prop(root, "bannerReadonly", "visible") is False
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


def test_writable_attach_is_remembered_before_polling(qapp, sweep600_dir, tmp_path):
    writes = []

    class RecordingPrefs(MemoryPrefs):
        def set(self, key, value):
            writes.append(threading.get_ident())
            super().set(key, value)

    prefs = RecordingPrefs()
    bridge, engine = _build(sweep600_dir, prefs)
    directory = _stored(tmp_path / "Last")
    try:
        writes.clear()
        bridge.openBatch(str(directory), False)
        _drain(bridge)
        assert not bridge.hasBatch  # the bridge has not consumed the attach yet
        info = directory.stat()
        assert last_writable_record(prefs) == (directory, (info.st_dev, info.st_ino))
        assert writes and threading.get_ident() not in writes
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_finish_box_then_close_updates_next_box(window, tmp_path):
    bridge, prefs = window
    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    bridge.newBatch(parent, "Boxes", "", "", 600, collection="Fam", box=3)
    _drain(bridge)
    bridge.finishBox(True)
    _drain(bridge)
    bridge.closeBatch()
    _drain(bridge)
    smoke._wait(bridge, lambda: not bridge.hasBatch and layout_defaults(prefs).next_box == 5)
    assert layout_defaults(prefs).next_box == 5
    assert layout_defaults(prefs).collection == "Fam"


@pytest.mark.parametrize(
    "modifiers",
    [0, Qt.KeyboardModifier.ControlModifier.value, Qt.KeyboardModifier.ShiftModifier.value],
    ids=["click", "control", "shift"],
)
@pytest.mark.parametrize("moment", ["queued", "closing"])
def test_a_late_tray_row_gesture_during_finish_box_selects_nothing(
    window, tmp_path, monkeypatch, moment, modifiers
):
    bridge, _ = window
    controller = bridge._controller
    parent = QUrl.fromLocalFile(str(tmp_path)).toString()
    bridge.newBatch(parent, "Late", "", "", 600, collection="Fam")
    smoke._wait(bridge, lambda: bridge.canScan)
    bridge.scan()
    smoke._wait(bridge, lambda: len(controller._selection_order) == 4 and bridge.canFinishBox)
    bridge.selectSlide(1, 2, 0)  # chosen before the gesture: it stays
    before = controller._selection
    assert before.keys == {(1, 2)}
    entered, release = threading.Event(), threading.Event()
    advance = commands.advance_section

    def gated(store, *, next_box):
        entered.set()
        assert release.wait(20)
        advance(store, next_box=next_box)

    monkeypatch.setattr(commands, "advance_section", gated)
    try:
        if moment == "queued":  # clicked, but the command worker has not started it
            controller._command.submit(release.wait, 20)
        bridge.finishBox(False)
        if moment == "closing":
            assert entered.wait(10)
        bridge.selectTray(1, modifiers)
        during = controller._selection
    finally:
        release.set()
    _drain(bridge)
    assert during == before and controller._selection == before
    assert controller._selected is None
    smoke._wait(bridge, lambda: bridge._state.section == "b")
    bridge.selectTray(1, 0)  # once Finish box has ended the row works again
    assert controller._selection.keys == {(1, position) for position in range(1, 5)}


@pytest.mark.parametrize("second", ["nextSectionButton", "primaryActionButton"])
def test_after_a_poll_during_the_write_no_second_click_acts_on_the_unseen_section(
    banner_window, tmp_path, monkeypatch, second
):
    bridge, root = banner_window
    controller = bridge._controller
    folder = _stored(tmp_path / "Fam", collection="Fam")
    bridge.openBatch(str(folder), False)
    smoke._wait(
        bridge,
        lambda: bridge.canScan and smoke._prop(root, "nextSectionButton", "enabled") is True,
    )
    entered, release = threading.Event(), threading.Event()
    advance = commands.advance_section

    def gated(store, *, next_box):
        entered.set()
        assert release.wait(20)
        advance(store, next_box=next_box)

    monkeypatch.setattr(commands, "advance_section", gated)
    try:
        smoke._click(root, "nextSectionButton")
        assert entered.wait(10)
        controller._refresher.submit(lambda: None).result(10)
        bridge.poll()  # the window polls while the section is being written
    finally:
        release.set()
    _drain(bridge)
    smoke._click(root, second)  # before the next poll: the old section is still shown
    _drain(bridge)
    assert controller._scans_queued == 0 and not controller._session.runner.scan_pending()
    manifest = controller._session.store.snapshot()
    assert (manifest.section, manifest.trays) == ("b", ())
    smoke._wait(bridge, lambda: smoke._prop(root, "nextSectionButton", "enabled") is True)
    assert bridge._state.section == "b"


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


def _reopen(bridge):
    bridge.reopenLast()
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBatch or bridge.hasBanner)


def test_reopen_last_opens_writable_and_shows_main_page(qapp, sweep600_dir, tmp_path):
    prefs = MemoryPrefs()
    _record_writable_attach(sweep600_dir, prefs, _stored(tmp_path / "Last"))
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        root = engine.rootObjects()[0]
        assert root.findChild(QObject, "startPage") is not None
        _reopen(bridge)
        assert bridge.hasBatch and not bridge.readonly and bridge.batchName == "Last"
        smoke._wait(bridge, lambda: root.findChild(QObject, "mainPage") is not None)
    finally:
        bridge.shutdown()
        engine.deleteLater()


def _record_writable_attach(sweep_dir, prefs, directory):
    bridge, engine = _build(sweep_dir, prefs)
    try:
        bridge.openBatch(str(directory), False)
        smoke._wait(bridge, lambda: bridge.hasBatch)
        assert last_writable(prefs) == directory
    finally:
        bridge.shutdown()
        engine.deleteLater()


@pytest.mark.parametrize("legacy", [False, True], ids=["replaced-directory", "legacy-path-only"])
def test_unverified_startup_batch_prompts_to_reopen_without_writes(
    qapp, sweep600_dir, tmp_path, monkeypatch, legacy
):
    prefs = MemoryPrefs()
    path = _stored(tmp_path / "Last")
    if legacy:
        prefs.set("last_writable_batch", str(path))
    else:
        _record_writable_attach(sweep600_dir, prefs, path)
        path.rename(tmp_path / "Moved")
        _stored(path)
    with BatchStore.open(path) as store:
        interrupted = TrayRecord(number=1, stage=TrayStage.SCANNING)
        store.update(lambda manifest: dataclasses.replace(manifest, trays=(interrupted,)))
    (path / "batch.lock").unlink()
    before = path.stat().st_mtime_ns, (path / "batch.json").read_bytes()
    writes = []

    def observe_write(method):
        def observe(*args, **kwargs):
            writes.append(method.__name__)
            return method(*args, **kwargs)

        return observe

    for name in ("_acquire_lock", "_check_writable"):
        monkeypatch.setattr(store_module, name, observe_write(getattr(store_module, name)))
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        _reopen(bridge)
        assert writes == []
        assert list(path.iterdir()) == [path / "batch.json"]
        assert (path.stat().st_mtime_ns, (path / "batch.json").read_bytes()) == before
        assert not bridge.hasBatch and not bridge.bannerLocked and bridge.hasBanner
        assert "Open the batch manually." in bridge.bannerMessage and "Last" in bridge.bannerMessage
        root = engine.rootObjects()[0]
        assert root.findChild(QObject, "startPage") is not None
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_reopen_missing_batch_explains(window, sweep600_dir, tmp_path):
    bridge, prefs = window
    directory = _stored(tmp_path / "Gone")
    _record_writable_attach(sweep600_dir, prefs, directory)
    directory.rename(tmp_path / "Moved")
    _reopen(bridge)
    assert not bridge.hasBatch and not bridge.bannerLocked
    assert bridge.bannerMessage == (
        "The last batch, Gone, could not be found. Open another or create one."
    )
    assert not (tmp_path / "Gone").exists()  # a reopen never creates anything


def test_reopen_locked_batch_stays_on_start_page(banner_window, sweep600_dir, tmp_path):
    bridge, root = banner_window
    locked = _stored(tmp_path / "Locked")
    _record_writable_attach(sweep600_dir, bridge._prefs, locked)
    holder = BatchStore.open(locked)
    try:
        _locked_banner(bridge, root, bridge.reopenLast, locked)
        assert bridge.bannerLocked and not bridge.hasBatch
        assert bridge._state.locked_dir == locked and bridge._state.attached == ()
        _opens_read_only(bridge, root, locked)
    finally:
        holder.close()


def test_reopen_unreadable_manifest_stays_on_start_page(window, sweep600_dir, tmp_path):
    bridge, prefs = window
    broken = _stored(tmp_path / "Broken")
    _record_writable_attach(sweep600_dir, prefs, broken)
    (broken / "batch.json").write_text("{garbage")
    _reopen(bridge)
    assert not bridge.hasBatch and bridge.bannerMessage.startswith("Could not open the batch")
    BatchStore.create(tmp_path / "Other", "Other").close()  # nothing else is disturbed
    assert (broken / "batch.json").read_text() == "{garbage"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write in a read-only folder")
def test_reopen_unwritable_batch_stays_on_start_page(window, sweep600_dir, tmp_path):
    bridge, prefs = window
    fixed = _stored(tmp_path / "Fixed")
    _record_writable_attach(sweep600_dir, prefs, fixed)
    fixed.chmod(0o555)
    try:
        _reopen(bridge)
        assert not bridge.hasBatch and not bridge.bannerLocked
        assert "cannot write in the batch folder" in bridge.bannerMessage
    finally:
        fixed.chmod(0o755)


def test_reopen_with_nothing_remembered_does_nothing(window):
    bridge, _prefs = window
    bridge.reopenLast()
    _drain(bridge)
    bridge.poll()
    assert not bridge.hasBatch and not bridge.hasBanner
    assert bridge._controller._lifecycle_pending == 0


APP_NAMES = ("applicationName", "organizationName", "applicationDisplayName", "desktopFileName")


def _isolate_main(monkeypatch, tmp_path):
    """``main()`` must reach no real preference, systemd unit, signal handler or scanner."""
    ini = str(tmp_path / "settings.ini")
    stored = settings_module.QSettingsPrefs

    def no_scanner(_dpi):
        raise AssertionError("no scanner may be opened")

    monkeypatch.setattr(
        settings_module,
        "QSettingsPrefs",
        lambda: stored(QSettings(ini, QSettings.Format.IniFormat)),
    )
    monkeypatch.setattr(app_module, "scanner_factory", lambda _fake: no_scanner)
    monkeypatch.setattr(app_module, "EjectWatch", lambda: None)
    monkeypatch.setattr(app_module, "install_signal_cleanup", lambda: None)
    monkeypatch.setenv(app_module.WINDOW_SIZE_ENV, "1220x780")


def _keep_created_engines(monkeypatch):
    engines = []

    def kept_engine(*args, **kwargs):
        engine, warnings = create_engine(*args, **kwargs)
        engines.append(engine)
        return engine, warnings

    monkeypatch.setattr(app_module, "create_engine", kept_engine)
    return engines


def test_main_reopens_outside_demo_mode_only(qapp, sweep600_dir, tmp_path, monkeypatch):
    _isolate_main(monkeypatch, tmp_path)
    started, reopened, ran = [], [], []
    start = Bridge.start

    def spy_start(self):
        started.append(self)
        start(self)

    engines = _keep_created_engines(monkeypatch)
    monkeypatch.setattr(Bridge, "start", spy_start)
    monkeypatch.setattr(Bridge, "reopenLast", lambda self: reopened.append(self))
    monkeypatch.setattr(type(QApplication.instance()), "exec", lambda *_: ran.append(1) or 0)
    names = {name: getattr(qapp, name)() for name in APP_NAMES}
    try:
        assert app_module.main(["--fake", str(sweep600_dir)]) == 0
        assert len(started) == 1 and reopened == []
        assert app_module.main([]) == 0
        assert len(started) == 2 and reopened == [started[1]] and len(ran) == 2
    finally:
        for bridge in started:
            bridge._timer.stop()
            bridge.shutdown()
        for engine in engines:
            engine.deleteLater()
        # one application serves every test: its names decide which settings file Qt uses
        for name, value in names.items():
            getattr(qapp, "set" + name[0].upper() + name[1:])(value)


def test_a_demo_attach_leaves_what_the_next_normal_launch_reopens(
    qapp, sweep600_dir, tmp_path, monkeypatch
):
    demo_factory = app_module.scanner_factory
    _isolate_main(monkeypatch, tmp_path)
    no_scanner = app_module.scanner_factory
    monkeypatch.setattr(
        app_module, "scanner_factory", lambda fake: demo_factory(fake) if fake else no_scanner(fake)
    )
    real, demo = _stored(tmp_path / "Real"), _stored(tmp_path / "Demo")
    info = real.stat()
    identity = (info.st_dev, info.st_ino)
    remember_writable(settings_module.QSettingsPrefs(), real, identity)
    bridges, reopened = [], []
    start = Bridge.start

    def spy_start(self):
        bridges.append(self)
        start(self)

    def session(*_):
        bridge = bridges[-1]
        if len(bridges) == 1:  # the demo session opens a batch for writing
            bridge.openBatch(str(demo), False)
            _drain(bridge)
            smoke._wait(bridge, lambda: bridge.hasBatch and not bridge.readonly)
        bridge._timer.stop()
        bridge.shutdown()
        return 0

    engines = _keep_created_engines(monkeypatch)
    monkeypatch.setattr(Bridge, "start", spy_start)
    monkeypatch.setattr(
        Controller, "reopen_batch", lambda _self, path, identity: reopened.append((path, identity))
    )
    monkeypatch.setattr(type(QApplication.instance()), "exec", session)
    names = {name: getattr(qapp, name)() for name in APP_NAMES}
    try:
        assert app_module.main(["--fake", str(sweep600_dir)]) == 0
        prefs = settings_module.QSettingsPrefs()
        assert _recent(prefs) == [demo]  # the demo attach was seen and listed
        assert app_module.main([]) == 0
        assert reopened == [(real, identity)] and last_writable(prefs) == real
    finally:
        for engine in engines:
            engine.deleteLater()
        for name, value in names.items():  # one application serves every test
            getattr(qapp, "set" + name[0].upper() + name[1:])(value)
