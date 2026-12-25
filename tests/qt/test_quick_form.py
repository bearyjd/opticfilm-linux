"""The new-batch form's quick path: a remembered base directory, one description, one click.

Every folder name here is invented. Nothing touches hardware: the scanner is ``switch_rig``'s fake.
Set OPTICFILM_SCREENSHOT_DIR to keep the screenshots the last test takes.
"""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from switch_rig import Form, Rig, saved, url

from opticfilm_linux.app import places, quick_batch, work_area
from opticfilm_linux.app.prefs import (
    EXPORT_FOLDER_KEY,
    LAST_ALBUM_KEY,
    LAST_BOX_KEY,
    LAST_COLLECTION_KEY,
    LAST_SECTION_SIZE_KEY,
)
from opticfilm_linux.scanner.base import ScannerStatus

qapp = smoke.qapp
REAL_PLACE_PROBLEM = work_area.place_problem  # before conftest replaces it for each test
DESCRIPTION = "Summer 1974, Lake Como, Anna and Peter"
FOLDER = "summer-74-lake-como+anna+peter"


@pytest.fixture(autouse=True)
def _pytest_folders_count_as_kept(monkeypatch):
    """pytest's folders may be on tmpfs, which the real check refuses for working scans."""
    monkeypatch.setattr(places, "mounts", lambda: "")


@pytest.fixture
def make(qapp, sweep600_dir, tmp_path):
    rigs = []

    def build(base=None, *, box_folders=False, status=ScannerStatus.READY, prefs=None):
        prefs = prefs or smoke.manual_export_prefs()
        if base is not None:
            quick_batch.remember_places(prefs, base, box_folders=box_folders)
        rigs.append(Rig(sweep600_dir, prefs))
        rigs[-1].status = status
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


@pytest.fixture
def base(tmp_path) -> Path:
    path = tmp_path / "library"
    path.mkdir()
    return path


def describe(rig, text=DESCRIPTION) -> Form:
    form = Form(rig)
    form.set("newBatchKnow", text)
    return form


def click(form) -> None:
    assert QMetaObject.invokeMethod(form.find("createBatch"), "click")


def test_without_a_base_directory_the_full_form_stays(make):
    rig = make()
    form = Form(rig)
    assert form.page.property("quick") is False
    assert form.get("newBatchCollection", "visible") is True
    assert form.get("newBatchBox", "visible") is True
    assert form.get("createBatch") == "Create batch"
    assert form.get("newBatchMoreOptions", "visible") is False


def test_choosing_a_base_directory_is_remembered_and_shortens_the_form(make, base):
    rig = make()
    form = Form(rig)
    rig.bridge.rememberPlaces(url(base), False)
    rig.wait(lambda: form.page.property("quick") is True)
    assert quick_batch.remembered_places(rig.prefs)[0] == base
    assert form.get("newBatchCollection", "visible") is False
    assert form.get("newBatchMoreOptions", "visible") is True
    assert str(base) in form.get("newBatchLibraryPath")


def test_the_description_names_the_folder_and_fills_description_and_date(make, base):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    assert form.get("newBatchDescription") == DESCRIPTION
    assert form.get("newBatchYear") == "1974"
    export = form.get("newBatchExportPath")
    assert export == str(base / FOLDER)
    assert form.get("newBatchWorkPath") == str(base / FOLDER / "working-scans")


def test_a_folder_name_edited_by_hand_no_longer_follows_the_description(make, base):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    form.set("newBatchName", "My Own + Name")
    form.set("newBatchKnow", "Bergen in October 1972")
    rig.settle(0.2)
    assert form.get("newBatchName") == "My Own + Name"  # kept exactly, never normalised
    assert form.get("newBatchExportPath") == str(base / "My Own + Name")


def test_a_corrected_date_renames_the_apps_own_folder_name(make, base):
    """No extra click: the folder name follows the saved date while it is still the app's."""
    rig = make(base)
    form = describe(rig, "Ann born 1950, party 1975")
    rig.wait(lambda: form.get("newBatchName") == "1950-ann-born+party-1975")
    form.set("newBatchYear", "1975")
    rig.wait(lambda: form.get("newBatchName") == "1975-ann-born-1950+party")
    assert form.get("newBatchExportPath") == str(base / "1975-ann-born-1950+party")


def test_a_corrected_date_never_changes_a_typed_folder_name(make, base):
    rig = make(base)
    form = describe(rig, "Ann born 1950, party 1975")
    rig.wait(lambda: form.get("newBatchName") == "1950-ann-born+party-1975")
    form.set("newBatchName", "ann-and-the-party")
    form.set("newBatchYear", "1975")
    rig.settle(0.2)
    assert form.get("newBatchName") == "ann-and-the-party"


def test_a_folder_name_cut_to_fit_says_so_until_the_owner_edits_it(make, base):
    text = "Summer 1974, " + ", ".join(f"Topic number {n}" for n in range(30))
    rig = make(base)
    form = describe(rig, text)
    rig.wait(lambda: "shortened" in form.get("newBatchFolderNote"))
    assert len(form.get("newBatchName")) <= quick_batch.MAX_FOLDER
    form.set("newBatchName", "summer-74-topics")
    rig.wait(lambda: "shortened" not in form.get("newBatchFolderNote"))


def test_a_name_that_fits_is_proposed_whole_without_a_note(make, base):
    text = "Summer 1974, " + ", ".join(f"topic {n}" for n in range(12))
    rig = make(base)
    form = describe(rig, text)
    rig.wait(lambda: form.get("newBatchName").endswith("+topic-11"))
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    assert form.get("newBatchFolderNote") == ""


def test_a_typed_description_is_never_replaced(make, base):
    rig = make(base)
    form = Form(rig)
    form.set("newBatchDescription", "Typed by hand")
    form.set("newBatchKnow", DESCRIPTION)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    assert form.get("newBatchDescription") == "Typed by hand"


def test_an_existing_folder_must_be_confirmed(make, base):
    (base / FOLDER).mkdir()
    (base / FOLDER / "0001.jpg").write_bytes(b"x")
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: "holds 1 file" in form.get("newBatchFolderNote"))
    assert form.get("newBatchUseExisting", "visible") is True
    assert form.get("createBatch", "enabled") is False
    assert QMetaObject.invokeMethod(form.find("newBatchUseExisting"), "click")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    form.set("newBatchName", "oct-72-bergen")  # a different name needs no confirmation
    rig.wait(lambda: form.get("newBatchFolderNote") == "")
    assert form.get("newBatchUseExisting", "visible") is False


def test_a_confirmation_holds_for_one_base_directory_and_name_only(make, base, tmp_path):
    other = tmp_path / "other"
    for root in (base, other):
        (root / FOLDER).mkdir(parents=True)
        (root / FOLDER / "1.jpg").write_bytes(b"x")
        (root / "oct-72-bergen").mkdir()
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchUseExisting", "visible") is True)
    assert QMetaObject.invokeMethod(form.find("newBatchUseExisting"), "click")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    form.set("newBatchName", "oct-72-bergen")  # exists too: asks again, and the tick says so
    rig.wait(lambda: "already exists" in form.get("newBatchFolderNote"))
    assert form.get("newBatchUseExisting", "checked") is False
    assert form.get("createBatch", "enabled") is False
    form.set("newBatchName", FOLDER)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    rig.bridge.rememberPlaces(url(other), False)  # the same name in another base directory
    rig.wait(lambda: form.get("newBatchExportPath") == str(other / FOLDER))
    rig.wait(lambda: "already exists" in form.get("newBatchFolderNote"))
    rig.settle(0.2)
    assert form.get("newBatchUseExisting", "checked") is False
    assert form.get("createBatch", "enabled") is False


def test_the_description_box_has_the_keys_on_a_fresh_form(make, base):
    rig = make(base)
    form = Form(rig)
    rig.wait(lambda: form.get("newBatchKnow", "activeFocus") is True)


def test_a_file_in_the_way_blocks_the_create(make, base):
    (base / FOLDER).write_bytes(b"x")
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchFolderNote").startswith("A file with this name"))
    assert form.get("newBatchUseExisting", "visible") is False
    rig.settle(0.2)
    assert form.get("createBatch", "enabled") is False


def test_an_unreadable_drive_list_blocks_create_and_says_so(make, base, monkeypatch):
    def unreadable():
        raise PermissionError(13, "Permission denied", "/proc/self/mounts")

    monkeypatch.setattr(places, "mounts", unreadable)
    monkeypatch.setattr(work_area, "place_problem", REAL_PLACE_PROBLEM)  # conftest stubs it
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: "could not be checked" in form.get("newBatchFolderNote"))
    rig.settle(0.2)
    assert form.get("createBatch", "enabled") is False


def test_a_folder_check_that_fails_outright_blocks_create_and_says_so(make, base, monkeypatch):
    """Whatever goes wrong in the check, Create stays off with a reason: never a silent yes."""

    def broken(*_inputs):
        raise RuntimeError("the check fell over")

    monkeypatch.setattr(quick_batch, "collection_folder_note", broken)
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: "the check fell over" in form.get("newBatchFolderNote"))
    rig.settle(0.2)
    assert form.get("createBatch", "enabled") is False


def test_there_is_one_folder_choice_and_no_working_scans_place_to_pick(make, base):
    """Owner, 2026-12-25: one folder; the working scans go in its subfolder, never asked for."""
    rig = make(base)
    form = describe(rig)
    form.set("newBatchMoreOptions", True, "checked")
    rig.settle(0.2)
    # the old "Working scans in" row is gone
    assert rig.root.findChild(QObject, "newBatchWorkFolder") is None
    assert form.get("newBatchWorkPath") == str(base / FOLDER / "working-scans")


def test_an_unfinished_batch_in_the_collection_folder_blocks_create(make, base):
    (base / FOLDER / "working-scans").mkdir(parents=True)
    (base / FOLDER / "working-scans" / "batch.json").write_text("{}")
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: "already holds a batch" in form.get("newBatchFolderNote"))
    rig.settle(0.2)
    assert form.get("createBatch", "enabled") is False


def test_one_click_creates_everything_and_scans_once(make, base, tmp_path):
    work = base / FOLDER / "working-scans"
    rig = make(base)
    form = describe(rig)
    assert form.get("createBatch") == "Create and scan"
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.scans == 1 and rig.bridge.trays.rowCount() == 1)
    rig.settle()
    assert rig.scans == 1
    assert rig.bridge._state.batch_dir == work
    manifest = saved(work)
    assert manifest["name"] == FOLDER
    assert manifest["defaults"]["export_dir"] == str(base / FOLDER)
    assert (manifest["description"], manifest["date"]) == (DESCRIPTION, "1974")
    assert manifest["work_area"] is True and manifest["version"] == 2
    assert not manifest["defaults"].get("keep_raw", False)  # cleaned on Finish collection
    assert not (base / FOLDER / "batch.json").exists()  # only in its working-scans subfolder
    assert (work / ".nomedia").exists()
    assert quick_batch.remembered_places(rig.prefs) == (base, False)


def test_box_and_section_folders_file_under_the_collection(make, base, tmp_path):
    work = base / FOLDER / "working-scans"
    rig = make(base, box_folders=True)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchBox", "visible") is True)
    rig.wait(lambda: form.get("newBatchExportPath").startswith(str(base / FOLDER / "box-")))
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.scans == 1)
    manifest = saved(work)
    assert manifest["defaults"]["export_dir"] == str(base)
    assert manifest["collection"] == FOLDER


def test_a_scanner_that_is_not_ready_only_creates(make, base, tmp_path):
    rig = make(base, status=ScannerStatus.NOT_READY)
    form = describe(rig)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: "nothing was scanned" in rig.bridge.bannerMessage)
    rig.settle()
    assert rig.scans == 0
    assert rig.bridge._state.batch_dir == base / FOLDER / "working-scans"


@pytest.mark.parametrize(
    "key, modifiers",
    [
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
    ],
)
def test_enter_never_creates_and_scans(make, base, tmp_path, key, modifiers):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    form.find("createBatch").forceActiveFocus()
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(rig.root, QKeyEvent(kind, key, modifiers, "\r"))
    QTest.qWait(30)
    rig.settle()
    assert rig.scans == 0 and not rig.bridge.hasBatch
    assert not (base / FOLDER / "working-scans").exists()


def test_more_options_shows_the_rest_of_the_form(make, base):
    rig = make(base)
    form = Form(rig)
    assert form.get("newBatchDpi", "visible") is False
    form.set("newBatchMoreOptions", True, "checked")
    rig.wait(lambda: form.get("newBatchDpi", "visible") is True)
    assert form.get("newBatchBoxFolders", "visible") is True
    assert form.get("newBatchKeepRaw", "visible") is True
    assert form.get("newBatchKeepRaw", "checked") is False


def test_screenshots(make, base, tmp_path):
    """Fresh start, filled in, and a folder that exists: rendered offscreen."""
    out = os.environ.get("OPTICFILM_SCREENSHOT_DIR")
    (base / "oct-72-bergen").mkdir()
    (base / "oct-72-bergen" / "0001.jpg").write_bytes(b"x")
    rig = make(base)
    rig.root.resize(1100, 900)
    form = Form(rig)
    shots = {"fresh": None}
    QTest.qWait(200)
    shots["fresh"] = rig.root.grabWindow()
    form.set("newBatchKnow", DESCRIPTION)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    QTest.qWait(200)
    shots["filled"] = rig.root.grabWindow()
    form.set("newBatchKnow", "Bergen in October 1972")
    rig.wait(lambda: "holds 1 file" in form.get("newBatchFolderNote"))
    QTest.qWait(200)
    shots["exists"] = rig.root.grabWindow()
    for name, image in shots.items():
        assert not image.isNull(), name
        if out:
            image.save(str(Path(out) / f"quick-form-{name}.png"))


# --- review of #181 ---


def test_hidden_fields_never_carry_an_earlier_batchs_values(make, base):
    prefs = smoke.manual_export_prefs()
    prefs.set(LAST_ALBUM_KEY, "Old album")
    prefs.set(LAST_BOX_KEY, "7")
    rig = make(base, prefs=prefs)
    form = describe(rig)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch)
    manifest = saved(base / FOLDER / "working-scans")
    assert manifest.get("album", "") == "" and manifest.get("box", 1) == 1


def test_batch_b_files_only_under_its_own_folder_after_batch_a(make, base, tmp_path):
    """The owner's session of 2026-12-25: a new batch was filed under the previous collection.
    On the quick path the collection and export folder follow only from this batch's folder,
    also when the saved preferences still hold the earlier collection's."""
    prefs = smoke.manual_export_prefs()
    rig = make(base, box_folders=True, prefs=prefs)
    form = describe(rig)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch)
    rig.bridge.closeBatch()
    rig.wait(lambda: not rig.bridge.hasBatch)
    for key, value in (
        (LAST_COLLECTION_KEY, FOLDER),
        (EXPORT_FOLDER_KEY, url(base / FOLDER)),
        (LAST_SECTION_SIZE_KEY, "50"),
    ):
        prefs.set(key, value)  # what an earlier version saved, whatever this one does
    second = "Winter 1980, Alpine hut"
    form = describe(rig, second)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    assert form.get("newBatchCollection") == ""
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch and rig.bridge.batchName != FOLDER)
    folder = rig.bridge.batchName
    assert folder.startswith("winter-80")
    manifest = saved(base / folder / "working-scans")
    assert manifest["collection"] == folder
    assert manifest["defaults"]["export_dir"] == str(base)
    assert manifest.get("section_size", 140) == 140
    assert "lake-como" not in (base / folder / "working-scans" / "batch.json").read_text()


def test_a_missing_base_blocks_create_with_a_plain_message(make, tmp_path):
    gone = tmp_path / "drive" / "slides"  # the drive is unplugged
    rig = make(gone)
    form = describe(rig)
    rig.wait(lambda: "is not there" in form.get("newBatchFolderNote"))
    rig.settle(0.2)
    assert form.get("createBatch", "enabled") is False


def test_a_base_gone_after_the_check_is_refused_at_create(make, base, tmp_path):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    base.rename(tmp_path / "unplugged")
    click(form)
    rig.wait(lambda: "is not there" in rig.bridge.bannerMessage)
    assert not (base / FOLDER / "working-scans").exists() and rig.scans == 0


def test_spaces_around_the_name_find_the_existing_folder(make, base):
    (base / FOLDER).mkdir()
    (base / FOLDER / "0001.jpg").write_bytes(b"x")
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    form.set("newBatchName", f"  {FOLDER} ")
    rig.wait(lambda: "holds 1 file" in form.get("newBatchFolderNote"))
    assert form.get("newBatchExportPath") == str(base / FOLDER)


def test_describing_first_and_choosing_the_base_after_fills_everything(make, base):
    rig = make()
    form = describe(rig)
    rig.bridge.rememberPlaces(url(base), False)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    assert form.get("newBatchDescription") == DESCRIPTION
    assert form.get("newBatchYear") == "1974"
    rig.wait(lambda: form.find("newBatchKnow").property("activeFocus") is True)


# --- re-review of #181 ---


def test_the_saved_date_is_shown_beside_the_folder_name_and_follows(make, base):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchName") == FOLDER)
    assert form.get("newBatchYear", "visible") is True  # seen before Create, no extra click
    assert form.get("newBatchYear") == "1974"
    form.set("newBatchKnow", "Bergen in October 1972")
    rig.wait(lambda: form.get("newBatchYear") == "1972")


def test_a_date_the_owner_corrects_is_saved_and_no_longer_follows(make, base, tmp_path):
    rig = make(base)
    form = describe(rig)
    rig.wait(lambda: form.get("newBatchYear") == "1974")
    form.set("newBatchYear", "1975")  # the owner's own fix
    form.set("newBatchKnow", "Summer 1974, Lake Como, Anna and Peter, again")
    rig.settle(0.2)
    assert form.get("newBatchYear") == "1975"
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch)
    assert saved(rig.bridge._state.batch_dir)["date"].startswith("1975")


def test_a_suggestion_used_before_choosing_the_base_keeps_following(make, base):
    """N6: what the app filled in follows the text; only the owner's typing sticks."""
    rig = make()
    form = Form(rig)
    form.set("newBatchKnow", "July 1981, Bergen")
    assert QMetaObject.invokeMethod(form.find("newBatchGuessApply"), "click")
    rig.settle(0.2)
    rig.bridge.rememberPlaces(url(base), False)
    rig.wait(lambda: form.get("newBatchName") != "")
    form.set("newBatchKnow", "August 1982, Oslo")
    expected = rig.bridge.guessBatch("August 1982, Oslo")["description"]
    rig.wait(lambda: form.get("newBatchDescription") == expected)
    assert expected != rig.bridge.guessBatch("July 1981, Bergen")["description"]
    assert form.get("newBatchYear") == "1982"


def test_an_album_typed_under_more_options_is_sent_after_closing_it(make, base):
    """N7: closing the section again does not drop what the owner typed there."""
    work = base / FOLDER / "working-scans"
    rig = make(base)
    form = describe(rig)
    form.set("newBatchMoreOptions", True, "checked")
    form.set("newBatchAlbum", "Trips")
    form.set("newBatchMoreOptions", False, "checked")
    rig.wait(lambda: form.get("createBatch", "enabled") is True)
    click(form)
    rig.wait(lambda: rig.bridge.hasBatch)
    assert saved(work).get("album") == "Trips"


def test_the_quick_forms_own_fields_wear_the_rounded_look(make, base):
    """#194's look for the quick form's new fields: the cards' corners and a visible edge."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor

    rig = make(base)
    form = describe(rig)
    rig.settle()
    image = rig.root.grabWindow().scaled(rig.root.width(), rig.root.height())
    for name in ("newBatchKnow", "newBatchName"):
        field = form.find(name)
        background = field.property("background")
        assert background.property("radius") >= 4, name
        edge = QColor(background.property("edge")).name()

        def at(x, y, field=field):
            point = field.mapToScene(QPointF(x, y))
            return image.pixelColor(int(point.x()), int(point.y())).name()

        assert at(0.5, field.height() / 2) == edge, name  # the edge, half way down
        assert at(0.5, 0.5) != edge, name  # the corner is rounded off
