"""In a work-area batch automatic export still exports and verifies each tray, but frees nothing:
the working scans go only when the owner finishes the collection (batch/finish.py)."""

import dataclasses

from test_app_auto import pipeline
from test_app_auto import store as store  # noqa: F401  (the fixture)


def _work_area(store):
    store.update(lambda m: dataclasses.replace(m, work_area=True, version=2))


def test_each_tray_is_exported_and_verified_but_its_raw_scans_stay(store):
    _work_area(store)
    auto = pipeline(store)
    for number in (1, 2):
        assert auto.arm(number)
        auto.run(number)
    for tray in store.snapshot().trays:
        assert tray.auto == "verified" and tray.auto_error == "" and not tray.raw_removed
        assert store.sweep_dir(tray.number, 1).is_dir()
    assert len(list((store.directory.parent / "album").glob("*.jpg"))) == 6


def test_an_earlier_release_does_not_free_a_work_area_tray(store):
    _work_area(store)
    store.update(lambda m: dataclasses.replace(m, first_tray_released=True))
    auto = pipeline(store)
    assert auto.arm(2)
    auto.run(2)
    assert store.snapshot().trays[1].auto == "verified"
    assert store.sweep_dir(2, 1).is_dir()
