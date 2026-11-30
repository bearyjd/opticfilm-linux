"""The window remembers what the controller says really happened, not what it last asked for."""

import dataclasses
import fcntl
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from layout_probe import Rect, named, tree
from PySide6.QtCore import QObject, QSettings, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_responsive import action_button_rect

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.prefs import (
    MemoryPrefs,
    last_writable,
    layout_defaults,
    recent_batches,
    remember_layout,
    remember_writable,
)
from opticfilm_linux.app.qt import app as app_module
from opticfilm_linux.app.qt import form_checks
from opticfilm_linux.app.qt import settings as settings_module
from opticfilm_linux.app.qt.app import create_engine, scanner_factory
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.app.qt.images import PreviewProvider
from opticfilm_linux.batch import store as store_module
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


def _reopen(bridge, prefs, directory):
    remember_writable(prefs, directory)
    bridge.reopenLast()
    _drain(bridge)
    smoke._wait(bridge, lambda: bridge.hasBatch or bridge.hasBanner)


def test_reopen_last_opens_writable_and_shows_main_page(qapp, sweep600_dir, tmp_path):
    prefs = MemoryPrefs()
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        root = engine.rootObjects()[0]
        assert root.findChild(QObject, "startPage") is not None
        _reopen(bridge, prefs, _stored(tmp_path / "Last"))
        assert bridge.hasBatch and not bridge.readonly and bridge.batchName == "Last"
        smoke._wait(bridge, lambda: root.findChild(QObject, "mainPage") is not None)
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_reopen_missing_batch_explains(window, tmp_path):
    bridge, prefs = window
    _reopen(bridge, prefs, tmp_path / "Gone")
    assert not bridge.hasBatch and not bridge.bannerLocked
    assert bridge.bannerMessage == (
        "The last batch, Gone, could not be found. Open another or create one."
    )
    assert not (tmp_path / "Gone").exists()  # a reopen never creates anything


def test_reopen_locked_batch_stays_on_start_page(window, tmp_path):
    bridge, prefs = window
    locked = _stored(tmp_path / "Locked")
    holder = BatchStore.open(locked)
    try:
        _reopen(bridge, prefs, locked)
        assert bridge.bannerLocked and not bridge.hasBatch
        assert bridge._state.locked_dir == locked and bridge._state.attached == ()
    finally:
        holder.close()


def test_reopen_unreadable_manifest_stays_on_start_page(window, tmp_path):
    bridge, prefs = window
    broken = _stored(tmp_path / "Broken")
    (broken / "batch.json").write_text("{garbage")
    _reopen(bridge, prefs, broken)
    assert not bridge.hasBatch and bridge.bannerMessage.startswith("Could not open the batch")
    BatchStore.create(tmp_path / "Other", "Other").close()  # nothing else is disturbed
    assert (broken / "batch.json").read_text() == "{garbage"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write in a read-only folder")
def test_reopen_unwritable_batch_stays_on_start_page(window, tmp_path):
    bridge, prefs = window
    fixed = _stored(tmp_path / "Fixed")
    BatchStore.open(fixed).close()  # the lock file exists and stays writable
    fixed.chmod(0o555)
    try:
        _reopen(bridge, prefs, fixed)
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


def test_main_reopens_outside_demo_mode_only(qapp, sweep600_dir, tmp_path, monkeypatch):
    _isolate_main(monkeypatch, tmp_path)
    started, reopened, ran = [], [], []
    start = Bridge.start

    def spy_start(self):
        started.append(self)
        start(self)

    engines = []

    def kept_engine(*args, **kwargs):
        engine, warnings = create_engine(*args, **kwargs)
        engines.append(engine)
        return engine, warnings

    monkeypatch.setattr(app_module, "create_engine", kept_engine)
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


def _url(path):
    return QUrl.fromLocalFile(str(path)).toString()


def _item(root, name):
    smoke._drain_deferred_deletes()  # a replaced page must not answer for the new one
    return root.findChild(QObject, name)


def _form(bridge, root):
    smoke._wait(bridge, lambda: not bridge.hasBatch and _item(root, "startPage") is not None)
    return _item(root, "startPage")


def _folder(root):
    return _item(root, "startPage").property("parentFolder").toLocalFile()


def _open_new(bridge, root, parent, name, **layout):
    args = (_url(parent), name, "", "", 600)
    if layout:
        args += (0, False, [], [], "", "jpeg", "full")
        args += (layout["collection"], layout["box"], layout["section"])
    bridge.newBatch(*args)
    smoke._wait(bridge, lambda: bridge.hasBatch and bridge.batchName == name)
    smoke._wait(bridge, lambda: _item(root, "mainPage") is not None)


def _close(bridge, root):
    bridge.closeBatch()
    return _form(bridge, root)


def test_toolbar_shows_name_and_box(banner_window, tmp_path):
    bridge, root = banner_window
    _open_new(bridge, root, tmp_path, "Reel", collection="Fam", box=3, section="b")
    smoke._wait(bridge, lambda: smoke._prop(root, "batchBox", "text") == "Box 3 · section b")
    assert smoke._prop(root, "batchIdentity", "text") == "Fam"
    assert smoke._prop(root, "batchIdentity", "visible") is True
    assert smoke._prop(root, "batchBox", "visible") is True
    _close(bridge, root)
    _open_new(bridge, root, tmp_path, "Plain")
    smoke._wait(bridge, lambda: smoke._prop(root, "batchBox", "text") == "Box 1")
    assert smoke._prop(root, "batchIdentity", "text") == "Plain"


@pytest.mark.parametrize("size", ((800, 600), (720, 540), (480, 320)))
def test_name_and_box_stay_readable_at_compact_width_with_a_long_name(
    qapp, sweep600_dir, tmp_path, size
):
    bridge, engine = _build(sweep600_dir, MemoryPrefs())
    try:
        root = engine.rootObjects()[0]
        long_name = "MW" * 32  # the longest collection a batch accepts, in wide letters
        _open_new(bridge, root, tmp_path, "Long", collection=long_name, box=999999, section="b")
        root.resize(*size)
        smoke._wait(bridge, lambda: smoke._prop(root, "mainPage", "compact") is True)
        smoke._wait(bridge, lambda: smoke._prop(root, "mainPage", "width") == size[0])
        QTest.qWait(100)
        _assert_toolbar_readable(engine, root)
    finally:
        bridge.shutdown()
        engine.deleteLater()


def _assert_toolbar_readable(engine, root):
    nodes = tree(engine, root)
    window = Rect(0, 0, root.width(), root.height())
    identity, box, primary = (
        named(nodes, name) for name in ("batchIdentity", "batchBox", "primaryActionButton")
    )
    assert identity.rect.width >= root.property("gridUnit") * 6, identity.rect
    assert identity.prop("truncated") is True  # the long name gives way, not the controls
    assert box.rect.width >= box.prop("implicitWidth") and window.contains(box.rect), box.rect
    assert box.prop("truncated") is False
    floor = smoke._prop(root, "mainPage", "toolbarFloor")
    assert primary.rect.width >= floor and window.contains(primary.rect), primary.rect
    assert identity.rect.x < box.rect.x
    assert (
        _beside(box.rect, primary.rect) if root.width() >= 720 else _above(box.rect, primary.rect)
    )
    more = action_button_rect(SimpleNamespace(root=root), 'item.action.tooltip === "More Actions"')
    assert more and window.contains(more), more
    assert named(nodes, "secondaryActionToolBar").rect.contains(more), more


def _beside(label, button):
    """One header row: the label ends before Scan starts, on the same line."""
    middle = label.y + label.height / 2
    return label.x + label.width <= button.x and button.y <= middle <= button.y + button.height


def _above(label, button):
    return label.y + label.height <= button.y


def _header_probe(sweep600_dir, tmp_path, scale, sizes):
    output = tmp_path / "header.json"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    root = Path(__file__).resolve().parents[2]
    env["PYTHONPATH"] = os.pathsep.join(str(root / part) for part in ("src", "tests", "tests/qt"))
    for kind in ("STATE", "CACHE", "CONFIG", "DATA"):
        env[f"XDG_{kind}_HOME"] = str(tmp_path / kind.lower())
    worker = Path(__file__).with_name("header_worker.py")
    command = [sys.executable, str(worker), str(sweep600_dir), str(tmp_path), str(output)]
    done = subprocess.run(
        command + [scale, json.dumps(sizes)], env=env, capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, done.stderr[-4000:]
    return json.loads(output.read_text())


def _assert_header_usable(case):
    window = Rect(0, 0, *case["size"])
    labels = {name: Rect(*rect) for name, rect in case["labels"].items()}
    buttons = {name: Rect(*rect) for name, rect in case["buttons"].items()}
    assert set(labels) == {"batchIdentity", "batchBox"}, case
    assert {"primaryActionButton", "nextSectionButton", "finishBoxButton"} <= set(buttons), case
    assert all(window.contains(item) for item in (*labels.values(), *buttons.values())), case
    assert labels["batchIdentity"].width >= case["gu"] * 6, case
    assert labels["batchBox"].width >= case["box_needs"], case
    primary = buttons["primaryActionButton"]
    assert primary.width >= case["floor"], case
    more, toolbar = Rect(*case["more"]), Rect(*case["toolbar"])
    assert window.contains(more) and toolbar.contains(more), case
    box = labels["batchBox"]
    assert _beside(box, primary) or _above(box, primary), case


@pytest.mark.parametrize(
    ("scale", "sizes"),
    (
        ("1.5", [(480, 320), (720, 540), (800, 600)]),
        ("2", [(480, 320), (800, 600), (1024, 600)]),
        ("2.5", [(480, 320), (720, 540), (800, 600)]),
    ),
)
def test_large_font_header_keeps_the_batch_and_every_button_in_the_window(
    sweep600_dir, tmp_path, scale, sizes
):
    result = _header_probe(sweep600_dir, tmp_path, scale, sizes)
    assert result["warnings"] == []
    for case in result["cases"]:
        _assert_header_usable(case)


def test_the_header_takes_a_second_row_only_when_one_cannot_hold_it(sweep600_dir, tmp_path):
    sizes = [(480, 320), (560, 540), (720, 540), (800, 600), (1920, 1080)]
    result = _header_probe(sweep600_dir, tmp_path, "1", sizes)
    assert result["warnings"] == []
    for case in result["cases"]:
        _assert_header_usable(case)
        box = Rect(*case["labels"]["batchBox"])
        primary = Rect(*case["buttons"]["primaryActionButton"])
        width, height = case["size"]
        assert (_above if width < 600 else _beside)(box, primary), case
        middles = {round(y + height_ / 2) for _x, y, _w, height_ in case["buttons"].values()}
        assert len(middles) == 1, case  # the buttons themselves stay on one row
        if height >= 540:  # what the short-window layout tests require of the review
            assert case["sheet_height"] >= 240, case


def _gated(monkeypatch, attribute, held):
    """Hold ``form_checks.<attribute>`` on its worker for the calls ``held`` picks."""
    real = getattr(form_checks, attribute)
    gate = SimpleNamespace(started=threading.Event(), release=threading.Event(), threads=[])

    def probe(*args):
        gate.threads.append(threading.get_ident())
        if held(*args):
            gate.started.set()
            assert gate.release.wait(10)
        return real(*args)

    monkeypatch.setattr(form_checks, attribute, probe)
    return gate


def test_start_form_prefills_parent_after_close(banner_window, tmp_path):
    bridge, root = banner_window
    parent = tmp_path / "Mimi's reels #2"
    _form(bridge, root)
    assert _folder(root) == ""
    _open_new(bridge, root, parent, "Trip")
    smoke._wait(bridge, lambda: last_writable(bridge._prefs) == parent / "Trip")
    _close(bridge, root)
    smoke._wait(bridge, lambda: _folder(root) == str(parent))
    guessed = bridge.guessBatchName("", parent.name)
    assert guessed and smoke._prop(root, "newBatchName", "text") == guessed


def test_parent_not_offered_without_the_last_batch(qapp, sweep600_dir, tmp_path):
    empty = tmp_path / "drive" / "Last"
    empty.mkdir(parents=True)
    prefs = MemoryPrefs()
    remember_writable(prefs, empty)
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        root = engine.rootObjects()[0]
        answers = []
        bridge._parent_check.completed.connect(lambda _generation, text: answers.append(text))
        smoke._wait(bridge, lambda: answers == [""])
        assert bridge.prefillParent == "" and _folder(root) == ""
        assert smoke._prop(root, "newBatchName", "text") == ""
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_late_prefill_does_not_override_a_chosen_folder(qapp, sweep600_dir, tmp_path, monkeypatch):
    last = _stored(tmp_path / "Earlier" / "Last")
    gate = _gated(monkeypatch, "prefill_parent", lambda _last: True)
    prefs = MemoryPrefs()
    remember_writable(prefs, last)
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        root = engine.rootObjects()[0]
        smoke._wait(bridge, gate.started.is_set)
        chosen = tmp_path / "Chosen"
        _item(root, "startPage").setProperty("parentFolder", QUrl.fromLocalFile(str(chosen)))
        gate.release.set()
        smoke._wait(bridge, lambda: bridge.prefillParent == last.parent.as_uri())
        assert _folder(root) == str(chosen)
        assert threading.get_ident() not in gate.threads
    finally:
        gate.release.set()
        bridge.shutdown()
        engine.deleteLater()


def _type_batch(root, parent, name):
    _item(root, "startPage").setProperty("parentFolder", QUrl.fromLocalFile(str(parent)))
    _item(root, "newBatchName").setProperty("text", name)


def test_obsolete_name_result_is_ignored(qapp, sweep600_dir, tmp_path, monkeypatch):
    _stored(tmp_path / "Taken")
    gate = _gated(monkeypatch, "name_taken", lambda _parent, name: name == "Taken")
    bridge, engine = _build(sweep600_dir, smoke.manual_export_prefs())
    try:
        root = engine.rootObjects()[0]
        seen = []  # (what a probe answered, what the window then showed)
        bridge._name_check.completed.connect(
            lambda _generation, text: seen.append((text, bridge.nameTakenProblem))
        )
        _type_batch(root, tmp_path, "Taken")
        smoke._wait(bridge, gate.started.is_set)
        _item(root, "newBatchName").setProperty("text", "Free")
        gate.release.set()
        smoke._wait(bridge, lambda: len(seen) == 2)
        assert "Taken" in seen[0][0] and seen[1][0] == ""
        assert [shown for _answer, shown in seen] == ["", ""]
        assert smoke._prop(root, "newBatchNameTaken", "visible") is False
        assert smoke._prop(root, "createBatch", "enabled") is True
        assert threading.get_ident() not in gate.threads
    finally:
        gate.release.set()
        bridge.shutdown()
        engine.deleteLater()


def _flagged(bridge, root):
    smoke._wait(bridge, lambda: smoke._prop(root, "newBatchNameTaken", "visible") is True)


def test_taken_name_is_flagged_and_blocks_create(qapp, sweep600_dir, tmp_path):
    _stored(tmp_path / "Taken")
    other = tmp_path / "Other"
    other.mkdir()
    bridge, engine = _build(sweep600_dir, smoke.manual_export_prefs())
    try:
        root = engine.rootObjects()[0]
        _type_batch(root, tmp_path, "Taken")
        _flagged(bridge, root)
        assert smoke._prop(root, "newBatchNameTaken", "text") == (
            "A batch named “Taken” already exists in this folder. Change the name."
        )
        assert smoke._prop(root, "createBatch", "enabled") is False
        QTest.qWait(100)  # the form lays the new row out on the next frame
        below = named(tree(engine, root), "newBatchName").rect
        label = named(tree(engine, root), "newBatchNameTaken").rect
        assert label.y >= below.y + below.height, (below, label)
        _item(root, "newBatchName").setProperty("text", "Free")
        smoke._wait(bridge, lambda: smoke._prop(root, "createBatch", "enabled") is True)
        assert smoke._prop(root, "newBatchNameTaken", "visible") is False
        _type_batch(root, other, "Taken")  # the same name is free in another folder
        QTest.qWait(450)
        assert smoke._prop(root, "createBatch", "enabled") is True
        _item(root, "startPage").setProperty("parentFolder", QUrl.fromLocalFile(str(tmp_path)))
        _flagged(bridge, root)  # changing only the folder checks again
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_a_new_form_does_not_show_the_earlier_taken_name(banner_window, tmp_path):
    bridge, root = banner_window
    _stored(tmp_path / "Taken")
    viewed = _stored(tmp_path / "Viewed")
    _type_batch(root, tmp_path, "Taken")
    _flagged(bridge, root)
    bridge.openBatch(str(viewed), True)  # read-only: nothing is prefilled afterwards
    smoke._wait(bridge, lambda: bridge.hasBatch and _item(root, "mainPage") is not None)
    _close(bridge, root)
    assert bridge.nameTakenProblem == ""
    assert smoke._prop(root, "newBatchNameTaken", "visible") is False


def test_next_box_after_finish_box_reaches_the_form(banner_window, tmp_path):
    bridge, root = banner_window
    _open_new(bridge, root, tmp_path, "Reel", collection="Fam", box=3, section="a")
    smoke._wait(bridge, lambda: bridge.canFinishBox)
    bridge.finishBox(True)
    smoke._wait(bridge, lambda: bridge.box == 4)
    _close(bridge, root)
    assert smoke._prop(root, "newBatchBox", "value") == 5
