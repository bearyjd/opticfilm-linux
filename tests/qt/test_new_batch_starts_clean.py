"""A new batch never starts from the previous batch's collection or export folder.

The owner's session of 2026-12-25: a new batch with its own folder, name and description was
created with the previous collection's name, export folder and section size, so automatic export
filed its pictures in the old collection's folders without a word. Habits (export format, JPEG
size, resolution) may still be remembered; Switch collection carries what it needs on purpose.
"""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QSettings, QUrl

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.prefs import export_defaults, layout_defaults
from opticfilm_linux.app.qt.app import create_engine, scanner_factory
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.app.qt.images import PreviewProvider
from opticfilm_linux.app.qt.settings import QSettingsPrefs

qapp = smoke.qapp


def url(path):
    return QUrl.fromLocalFile(str(path)).toString()


class App:
    """One run of the app on saved preferences; a second App on the same file is a restart."""

    def __init__(self, sweep600_dir, settings_file):
        self.prefs = QSettingsPrefs(QSettings(str(settings_file), QSettings.Format.IniFormat))
        self.controller = Controller(scanner_factory(sweep600_dir))
        self.bridge = Bridge(self.controller, self.prefs, demo_dpi=600)
        provider = PreviewProvider(lambda n, p, k: self.controller.preview_path(n, p, k))
        self.engine, self.warnings = create_engine(self.bridge, provider, size=(1220, 780))
        assert self.engine.rootObjects(), self.warnings
        self.root = self.engine.rootObjects()[0]

    def wait(self, condition):
        smoke._wait(self.bridge, condition)

    def find(self, name):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        item = self.root.findChild(QObject, name)
        assert item is not None, name
        return item

    def form(self):
        page = self.find("startPage")
        self.wait(lambda: page.property("enabled"))
        return page

    def close(self):
        self.bridge.shutdown()
        self.engine.deleteLater()
        QCoreApplication.processEvents()


@pytest.fixture
def settings_file(tmp_path):
    return tmp_path / "settings.ini"


@pytest.fixture
def app(qapp, sweep600_dir, settings_file):
    running = App(sweep600_dir, settings_file)
    yield running
    running.close()


def make_batch_a(app, tmp_path):
    """Batch A: a collection, its filing fields and an export folder, all remembered."""
    batches = tmp_path / "batches"
    batches.mkdir(exist_ok=True)
    album = tmp_path / "alpine-album"
    album.mkdir()
    app.bridge.newBatch(
        url(batches),
        "Alpine Trip",
        "Hikes",
        "",
        600,
        collection="Alpine Trip",
        box=3,
        section="b",
        section_size=100,
    )
    app.wait(lambda: app.bridge.hasBatch)
    app.bridge.startExport(url(album), "png8", "3600")
    app.wait(lambda: app.bridge.exportFinished)
    app.wait(lambda: layout_defaults(app.prefs).collection == "Alpine Trip")
    assert export_defaults(app.prefs).folder == url(album)  # A's folder is in the preferences
    app.bridge.closeBatch()
    app.wait(lambda: not app.bridge.hasBatch)
    return album


def assert_clean(app):
    page = app.form()
    assert app.find("newBatchCollection").property("text") == ""
    assert app.find("newBatchAlbum").property("text") == ""
    assert app.find("newBatchSection").property("text") == "a"
    assert app.find("newBatchSectionSize").property("value") == 140
    assert app.find("newBatchBox").property("value") == 1
    assert page.property("exportFolder").toString() == ""
    # a habit, not the collection's: the export format is still remembered
    assert app.find("newBatchExportFormat").property("currentValue") == "png8"


def test_batch_b_has_neither_the_collection_nor_the_export_folder_of_batch_a(app, tmp_path):
    make_batch_a(app, tmp_path)
    assert_clean(app)


def test_after_a_restart_batch_b_still_starts_clean(qapp, sweep600_dir, settings_file, tmp_path):
    first = App(sweep600_dir, settings_file)
    try:
        make_batch_a(first, tmp_path)
    finally:
        first.close()
    second = App(sweep600_dir, settings_file)
    try:
        assert layout_defaults(second.prefs).collection == "Alpine Trip"  # still saved...
        assert_clean(second)  # ...but never put on the form
    finally:
        second.close()


def test_batch_b_is_created_with_no_collection_and_no_export_folder(app, tmp_path):
    make_batch_a(app, tmp_path)
    page = app.form()
    page.setProperty("parentFolder", QUrl.fromLocalFile(str(tmp_path / "batches")))
    app.find("newBatchName").setProperty("text", "Lake House")
    app.find("newBatchAutoExport").setProperty("checked", False)
    create = app.find("createBatch")
    app.wait(lambda: create.property("enabled"))
    assert QMetaObject.invokeMethod(create, "click")
    app.wait(lambda: app.bridge.hasBatch and app.bridge.batchName == "Lake House")
    assert app.bridge.batchExportFolder == ""
    manifest = (tmp_path / "batches" / "Lake House" / "batch.json").read_text()
    assert "Alpine" not in manifest


def test_an_export_folder_holding_another_batch_is_named_on_the_form(app, tmp_path):
    album = make_batch_a(app, tmp_path)
    page = app.form()
    note = app.find("exportFolderNote")
    assert not note.property("visible")
    page.setProperty("exportFolder", QUrl.fromLocalFile(str(album)))
    app.wait(lambda: note.property("visible"))
    assert "Alpine Trip" in note.property("text")
    page.setProperty("exportFolder", QUrl.fromLocalFile(str(tmp_path / "fresh-album")))
    app.wait(lambda: not note.property("visible"))
