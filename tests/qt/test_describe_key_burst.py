"""Keys arriving back to back in "Describe the collection" never bring the app down.

Review of #191 at 5c62788: a burst of keys on the quick form crashed the app (a segmentation
fault). The suggestion block was hidden there, but its Repeaters stayed alive under a hidden
layout. It is now not created at all where it is not shown. A crash ends the whole test process,
so these tests fail by crashing. Every name here is invented; the scanner is the fake.
"""

import pytest

pytestmark = pytest.mark.qt
pytest.importorskip("PySide6")

import test_qt_smoke as smoke
from PySide6.QtCore import QObject
from PySide6.QtTest import QTest
from switch_rig import Form, Rig

from opticfilm_linux.app import places, quick_batch

qapp = smoke.qapp
# a description with a second year: the suggestion's notes and date chips change as it is typed
TEXT = "Beach house 1972, developed 1973, Anna and Peter at the harbor with Otto"


@pytest.fixture(autouse=True)
def _pytest_folders_count_as_kept(monkeypatch):
    monkeypatch.setattr(places, "mounts", lambda: "")


@pytest.fixture
def make(qapp, sweep600_dir, tmp_path):
    rigs = []

    def build(quick: bool):
        prefs = smoke.manual_export_prefs()
        if quick:
            base = tmp_path / "library"
            base.mkdir(exist_ok=True)
            quick_batch.remember_places(prefs, base, tmp_path / "scans", box_folders=False)
        rigs.append(Rig(sweep600_dir, prefs))
        return rigs[-1]

    yield build
    for rig in rigs:
        rig.close()


def _burst(rig, form):
    """The whole description typed key after key with no pause, on a fresh form."""
    know = form.find("newBatchKnow")
    know.forceActiveFocus()
    rig.settle(0.05)
    for ch in TEXT:
        QTest.keyClick(rig.root, ch)
    rig.settle(0.1)
    return know


# The crash came about once in 30 fresh forms, so many fresh forms are typed into; the test
# below that checks the block is not created at all fails every time without the fix.
@pytest.mark.parametrize("attempt", range(24))
def test_keys_back_to_back_never_crash_the_quick_form(make, attempt):
    rig = make(True)
    form = Form(rig)
    assert form.page.property("quick") is True
    assert _burst(rig, form).property("text") == TEXT


@pytest.mark.parametrize("attempt", range(6))
def test_keys_back_to_back_never_crash_the_full_form(make, attempt):
    rig = make(False)
    form = Form(rig)
    assert _burst(rig, form).property("text") == TEXT


def test_the_suggestion_block_is_not_created_on_the_quick_form(make):
    rig = make(True)
    form = Form(rig)
    _burst(rig, form)
    assert rig.root.findChild(QObject, "newBatchGuess") is None
    assert rig.root.findChild(QObject, "newBatchGuessNote") is None


def test_the_hidden_suggestion_block_on_the_full_form_has_no_live_delegates(make):
    rig = make(False)
    form = Form(rig)
    assert form.get("newBatchGuess", "visible") is False  # nothing typed: nothing to show
    assert rig.root.findChild(QObject, "newBatchGuessNote") is None
    assert form.get("newBatchGuessRepeater", "count") == 0
    _burst(rig, form)
    rig.wait(lambda: form.get("newBatchGuess", "visible") is True)
