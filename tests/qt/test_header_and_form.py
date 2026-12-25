"""The batch and box beside Scan, and the new-batch form's folder prefill and taken name."""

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
import test_start_ready as ready
from header_worker import PRIMARY_LABELS
from layout_probe import Rect, named, tree
from PySide6.QtCore import QObject, QUrl
from PySide6.QtTest import QTest
from test_responsive import action_button_rect

from opticfilm_linux.app.prefs import MemoryPrefs, last_writable, remember_writable
from opticfilm_linux.app.qt import form_checks

qapp = smoke.qapp
banner_window = ready.banner_window
_build, _stored = ready._build, ready._stored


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
    assert _above(box.rect, primary.rect)  # no room beside the motor buttons in full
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


def _assert_primary_gets_what_it_can(case):
    """Its full width, or else everything its line has once the others are at their narrowest."""
    primary = Rect(*case["primary"])
    assert Rect(0, 0, *case["size"]).contains(primary), case
    if primary.width >= case["natural"]:
        return
    beside = [Rect(*rect) for rect in case["beside"]]
    assert beside and all(rect.width <= case["floor"] + 2 for rect in beside), case
    assert max(rect.x + rect.width for rect in beside) >= case["row_end"] - 1, case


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
    assert len(result["labelled"]) == len(sizes) * len(PRIMARY_LABELS)
    for case in result["labelled"]:
        _assert_primary_gets_what_it_can(case)


def test_the_header_takes_a_second_row_only_when_one_cannot_hold_it(sweep600_dir, tmp_path):
    sizes = [(480, 320), (560, 540), (720, 540), (800, 600), (1920, 1080)]
    result = _header_probe(sweep600_dir, tmp_path, "1", sizes)
    assert result["warnings"] == []
    for case in result["cases"]:
        _assert_header_usable(case)
        box = Rect(*case["labels"]["batchBox"])
        primary = Rect(*case["buttons"]["primaryActionButton"])
        width, height = case["size"]
        assert (_above if width <= 800 else _beside)(box, primary), case
        middles = {round(y + height_ / 2) for _x, y, _w, height_ in case["buttons"].values()}
        assert len(middles) == 1, case  # the buttons themselves stay on one row
        if height >= 540:  # what the short-window layout tests require of the review
            assert case["sheet_height"] >= 240, case


LONG_COLLECTION = "Grandpa Joe's Kodachrome reels 1968-1975"


@pytest.fixture
def long_batch(qapp, sweep600_dir, tmp_path):
    bridge, engine = _build(sweep600_dir, MemoryPrefs())
    root = engine.rootObjects()[0]
    _open_new(bridge, root, tmp_path, "Long", collection=LONG_COLLECTION, box=3, section="b")
    yield bridge, engine, root
    bridge.shutdown()
    engine.deleteLater()


def _resize(bridge, root, size):
    root.resize(*size)
    smoke._wait(bridge, lambda: smoke._prop(root, "mainPage", "width") == size[0])


def _labelled_header(engine, root, label):
    """The header's nodes once the primary button carries ``label``."""
    _item(root, "primaryActionButton").setProperty("text", label)
    QTest.qWait(100)
    return {node.name: node for node in tree(engine, root) if node.name}


@pytest.mark.parametrize("size", ((600, 540), (720, 540), (800, 600)))
def test_the_batch_name_never_clips_the_primary_button(long_batch, size):
    bridge, engine, root = long_batch
    _resize(bridge, root, size)
    window = Rect(0, 0, *size)
    floor = root.property("gridUnit") * 6
    for label in PRIMARY_LABELS:
        nodes = _labelled_header(engine, root, label)
        identity, primary = nodes["batchIdentity"], nodes["primaryActionButton"]
        natural = primary.prop("implicitWidth")
        seen = (label, primary.rect, natural, identity.rect)
        assert identity.rect.width >= floor and window.contains(identity.rect), seen
        assert primary.rect.width >= natural, seen
        assert window.contains(primary.rect), seen


MOTOR_ROW = ("primaryActionButton", "nextSectionButton", "finishBoxButton")
HEADER_ITEMS = ("batchIdentity", "batchBox", "secondaryActionToolBar") + MOTOR_ROW


@pytest.mark.parametrize("size", ((640, 540), (720, 540), (800, 600)))
def test_the_section_buttons_keep_their_width_beside_every_primary_label(long_batch, size):
    bridge, engine, root = long_batch
    _resize(bridge, root, size)
    window = Rect(0, 0, *size)
    rows = {}
    for label in PRIMARY_LABELS:
        nodes = _labelled_header(engine, root, label)
        for name in MOTOR_ROW:
            button = nodes[name]
            seen = (label, name, button.rect, button.prop("implicitWidth"))
            assert button.rect.width >= button.prop("implicitWidth"), seen
            assert window.contains(button.rect), seen
        more = action_button_rect(
            SimpleNamespace(root=root), 'item.action.tooltip === "More Actions"'
        )
        assert more and window.contains(more), (label, more)
        rows[label] = [round(nodes[n].rect.y + nodes[n].rect.height / 2) for n in HEADER_ITEMS]
    assert len({tuple(middles) for middles in rows.values()}) == 1, rows


def test_the_header_is_sized_for_every_text_the_primary_button_can_carry(long_batch):
    labels = smoke._prop(long_batch[2], "mainPage", "primaryLabels")
    assert sorted(labels.toVariant().values()) == sorted(PRIMARY_LABELS)


def test_a_primary_button_too_wide_for_its_row_gets_all_that_is_left(long_batch):
    bridge, engine, root = long_batch
    _resize(bridge, root, (480, 320))
    nodes = _labelled_header(engine, root, "Holder latched – Load & scan")
    primary = nodes["primaryActionButton"]
    assert primary.rect.width < primary.prop("implicitWidth")  # the premise: it cannot fit
    others = [
        nodes[name].rect
        for name in (
            "nextSectionButton",
            "finishBoxButton",
            "trayDrawerToggle",
            "inspectorDrawerToggle",
            "secondaryActionToolBar",
        )
    ]
    toolbar_floor = smoke._prop(root, "mainPage", "toolbarFloor")
    assert all(rect.width <= toolbar_floor + 1 for rect in others), others
    inset = smoke._prop(root, "mainPage", "headerInset")
    assert primary.rect.x <= inset + 1 and others[-1].x + others[-1].width >= 480 - inset - 1
    assert all(Rect(0, 0, 480, 320).contains(rect) for rect in (primary.rect, *others)), others


def test_the_batch_name_grows_into_the_width_the_buttons_leave(long_batch):
    bridge, engine, root = long_batch
    _resize(bridge, root, (1920, 1080))
    nodes = _labelled_header(engine, root, "Holder latched – Load & scan")
    identity, primary = nodes["batchIdentity"], nodes["primaryActionButton"]
    assert identity.prop("truncated") is False, identity
    assert identity.rect.width >= identity.prop("implicitWidth"), identity
    assert primary.rect.width >= primary.prop("implicitWidth"), primary
    assert identity.rect.x < primary.rect.x  # one row: the name is beside the button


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


@pytest.fixture
def real_window(qapp, sweep600_dir):
    """Not demo mode, so the form offers the last batch's folder; the scanner stays fake."""
    bridge, engine = _build(sweep600_dir, MemoryPrefs(), demo_dpi=None)
    yield bridge, engine.rootObjects()[0]
    bridge.shutdown()
    engine.deleteLater()


def test_demo_mode_offers_no_real_folder(qapp, sweep600_dir, tmp_path):
    prefs = MemoryPrefs()
    remember_writable(prefs, _stored(tmp_path / "Real" / "Last"))
    bridge, engine = _build(sweep600_dir, prefs)
    try:
        root = engine.rootObjects()[0]
        answers = []
        bridge._parent_check.completed.connect(lambda _generation, text: answers.append(text))
        smoke._wait(bridge, lambda: len(answers) == 1)
        assert answers == [""]
        assert bridge.prefillParent == "" and _folder(root) == ""
        assert smoke._prop(root, "newBatchName", "text") == ""
        assert smoke._prop(root, "createBatch", "enabled") is False
    finally:
        bridge.shutdown()
        engine.deleteLater()


def test_start_form_prefills_parent_after_close(real_window, tmp_path):
    bridge, root = real_window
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
    bridge, engine = _build(sweep600_dir, prefs, demo_dpi=None)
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
    bridge, engine = _build(sweep600_dir, prefs, demo_dpi=None)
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


def test_finish_box_moves_on_in_the_batch_and_a_new_batch_still_starts_clean(
    banner_window, tmp_path
):
    """Next box works inside the open batch; a new batch after a close never continues the
    closed batch's collection or box (the owner's session of 2026-12-25)."""
    bridge, root = banner_window
    _open_new(bridge, root, tmp_path, "Reel", collection="Fam", box=3, section="a")
    smoke._wait(bridge, lambda: bridge.canFinishBox)
    bridge.finishBox(True)
    smoke._wait(bridge, lambda: bridge.box == 4)
    _close(bridge, root)
    assert smoke._prop(root, "newBatchBox", "value") == 1
    assert smoke._prop(root, "newBatchCollection", "text") == ""
