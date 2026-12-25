"""An edit made while automatic export runs is waited out, never reported as a failure."""

import dataclasses
import os
from pathlib import Path

import numpy as np
from PIL import Image

from opticfilm_linux.app import auto as automatic
from opticfilm_linux.batch import export as exports
from opticfilm_linux.batch.model import SlideSettings, SlideStatus
from opticfilm_linux.batch.review import apply_slide_settings
from test_app_auto import pipeline

pytest_plugins = ("test_app_auto",)


def _album(store) -> Path:
    return Path(store.snapshot().defaults.export_dir)


def _entries(store) -> list[str]:
    album = _album(store)
    return sorted(os.listdir(album)) if album.exists() else []


def _turn(store, number, position):
    slide = next(s for s in store.snapshot().trays[number - 1].slides if s.position == position)
    turned = (slide.settings.rotation + 90) % 360
    apply_slide_settings(store, number, position, SlideSettings(rotation=turned))


def _previews_refreshed(store, number):
    """What the preview worker does once it has drawn the edited slides again."""
    tray = store.snapshot().trays[number - 1]
    slides = tuple(dataclasses.replace(s, preview_stale=False) for s in tray.slides)
    store.update_tray(number, slides=slides)


def _rotating_render(monkeypatch, on_render=None):
    """Render honouring rotation, on a left-bright right-dark frame; ``on_render`` runs inside."""
    renders = []

    def render(slide, options, _dpi):
        renders.append(slide.index + 1)
        if on_render is not None:
            on_render(len(renders), slide.index + 1)
        height, width = slide.rgb.shape[:2]
        ramp = np.linspace(60000, 2000, width, dtype=np.float64)
        rgb = np.repeat(np.repeat(ramp[None, :, None], height, 0), 3, 2).astype(np.uint16)
        return np.rot90(rgb, k=options.rotation // 90).copy()

    monkeypatch.setattr(exports, "enhance_slide", render)
    return renders


def _left_brighter(path: str) -> bool:
    with Image.open(path) as image:
        pixels = np.asarray(image.convert("L"), dtype=np.float64)
    return pixels[:, :3].mean() > pixels[:, -3:].mean()


def _slides(store, number=1):
    return store.snapshot().trays[number - 1].slides


def _receipted(store, number) -> set[str]:
    tray = store.snapshot().trays[number - 1]
    return {Path(r.export_path).name for s in tray.slides for r in s.exports}


def _stay_verified(monkeypatch):
    """Stop after verification so the test sees ``verified``, not the raw-cleanup hold."""
    monkeypatch.setattr(automatic.AutoPipeline, "_finish_verified", lambda *a, **k: None)


def test_rotation_twice_during_auto_export_ends_verified_not_failed(store, monkeypatch):
    def turn_slide_one_twice(count, _position):
        if count in (1, 2):  # the owner turns slide 1 once per slide rendered
            _turn(store, 1, 1)

    _rotating_render(monkeypatch, turn_slide_one_twice)
    _stay_verified(monkeypatch)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "pending", tray.auto_error
    _previews_refreshed(store, 1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "verified", tray.auto_error
    assert tray.slides[0].settings.rotation == 180
    assert all(s.status is SlideStatus.ACCEPTED and s.exported for s in tray.slides)
    entries = _entries(store)
    assert len(entries) == 3 and set(entries) == _receipted(store, 1)
    assert not _left_brighter(tray.slides[0].export_path)  # rendered turned 180
    assert all(_left_brighter(s.export_path) for s in tray.slides[1:])


def test_a_render_gone_stale_leaves_no_file_and_no_temp(store, monkeypatch):
    def turn_while_rendering(count, _position):
        if count == 1:
            _turn(store, 1, 1)

    _rotating_render(monkeypatch, turn_while_rendering)
    accepted = (dataclasses.replace(s, status=SlideStatus.ACCEPTED) for s in _slides(store))
    store.update_tray(1, slides=tuple(accepted))
    exports.export_batch(store, _album(store), "jpeg", keys=frozenset({(1, 1), (1, 2)}))
    tray = store.snapshot().trays[0]
    assert not tray.slides[0].exported and not tray.slides[0].exports
    assert tray.slides[1].exported
    entries = _entries(store)
    assert entries == [Path(tray.slides[1].export_path).name]
    assert not [name for name in entries if name.startswith(".")]


def test_an_edit_between_export_and_verify_goes_back_to_pending_then_verifies(store, monkeypatch):
    _rotating_render(monkeypatch)
    _stay_verified(monkeypatch)
    real_verify = automatic.verify_tray_export
    edits = []

    def edit_then_verify(store_, number):
        if not edits:
            edits.append(True)
            _turn(store, number, 2)
        return real_verify(store_, number)

    monkeypatch.setattr(automatic, "verify_tray_export", edit_then_verify)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert edits and tray.auto == "pending", tray.auto_error
    assert not tray.auto_failed
    _previews_refreshed(store, 1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "verified", tray.auto_error
    assert set(_entries(store)) == _receipted(store, 1)
    assert tray.slides[1].settings.rotation == 90
    assert tray.slides[1].exports[-1].width < tray.slides[1].exports[-1].height


def test_an_edit_seen_before_verify_goes_back_to_pending_not_held(store, monkeypatch):
    _stay_verified(monkeypatch)
    update = store.update_tray_if
    edits = []

    def edit_after_exported(number, condition, **changes):
        applied = update(number, condition, **changes)
        if applied and changes.get("auto") == "exported" and not edits:
            edits.append(True)
            _turn(store, number, 3)
        return applied

    monkeypatch.setattr(store, "update_tray_if", edit_after_exported)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert edits and tray.auto == "pending", tray.auto_error
    _previews_refreshed(store, 1)
    auto.run(1)
    assert auto._tray(1).auto == "verified", auto._tray(1).auto_error


def test_a_failed_render_whose_settings_changed_is_superseded_not_failed(store, monkeypatch):
    real_write = exports.write_slide
    calls = []

    def edit_then_fail(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            _turn(store, 1, 1)
            raise OSError("render interrupted")
        return real_write(*args, **kwargs)

    monkeypatch.setattr(exports, "write_slide", edit_then_fail)
    _stay_verified(monkeypatch)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "pending" and not tray.auto_failed, tray.auto_error
    _previews_refreshed(store, 1)
    auto.run(1)
    assert auto._tray(1).auto == "verified", auto._tray(1).auto_error
    assert set(_entries(store)) == _receipted(store, 1)


def test_a_real_write_failure_is_still_failed(store, monkeypatch):
    real_write = exports.write_slide
    calls = []

    def fail_slide_two(*args, **kwargs):
        calls.append(True)
        if len(calls) == 2:
            raise OSError("disk full")
        return real_write(*args, **kwargs)

    monkeypatch.setattr(exports, "write_slide", fail_slide_two)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "failed" and tray.auto_failed == (2,)
    assert "disk full" in tray.auto_error
    assert set(_entries(store)) == _receipted(store, 1)
    assert store.sweep_dir(1, 1).exists()


def test_a_real_write_failure_beside_an_edit_is_still_failed(store, monkeypatch):
    real_write = exports.write_slide
    calls = []

    def edit_one_fail_two(*args, **kwargs):
        calls.append(True)
        if len(calls) == 1:
            _turn(store, 1, 1)
        if len(calls) == 2:
            raise OSError("disk full")
        return real_write(*args, **kwargs)

    monkeypatch.setattr(exports, "write_slide", edit_one_fail_two)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "failed" and tray.auto_failed == (2,), tray.auto_error


def test_a_changed_export_with_unchanged_settings_is_still_failed(store, monkeypatch):
    real_verify = automatic.verify_tray_export

    def tamper_then_verify(store_, number):
        path = auto._tray(number).slides[1].export_path
        Image.new("RGB", (40, 32), "red").save(path, "JPEG")
        return real_verify(store_, number)

    monkeypatch.setattr(automatic, "verify_tray_export", tamper_then_verify)
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "failed" and tray.auto_failed == (2,), tray.auto_error
    assert "digest" in tray.auto_error
    assert store.sweep_dir(1, 1).exists()


def test_an_edited_slide_awaiting_its_preview_at_verify_goes_pending_not_held(store):
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    assert auto._tray(1).auto == "held"
    first, *rest = _slides(store)
    edited = dataclasses.replace(first, exported=False, preview_stale=True)
    store.update_tray(1, auto="exported", auto_error="", slides=(edited, *rest))
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "pending" and not tray.auto_failed, tray.auto_error
