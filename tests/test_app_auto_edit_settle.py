"""An edit made while automatic export runs is waited out, never reported as a failure."""

import dataclasses
import errno
import hashlib
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from opticfilm_linux import output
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


# --- review of the fix ---


def test_a_drive_without_hard_links_still_gets_its_exports(store, monkeypatch):
    """FAT and exFAT USB drives refuse hard links: the numbered file is claimed and copied."""

    def refuse(*_args, **_kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(output.os, "link", refuse)
    _rotating_render(monkeypatch)
    accepted = (dataclasses.replace(s, status=SlideStatus.ACCEPTED) for s in _slides(store))
    store.update_tray(1, slides=tuple(accepted))
    exports.export_batch(store, _album(store), "jpeg", keys=frozenset({(1, 1), (1, 2)}))
    tray = store.snapshot().trays[0]
    assert tray.slides[0].exported and tray.slides[1].exported
    assert set(_entries(store)) == _receipted(store, 1)  # no staged file left behind
    for slide in tray.slides[:2]:  # the copies are the very bytes the receipts describe
        assert (
            hashlib.sha256(Path(slide.export_path).read_bytes()).hexdigest() == slide.export_sha256
        )


def test_a_drive_without_hard_links_never_overwrites_a_taken_name(store, monkeypatch, tmp_path):
    monkeypatch.setattr(output.os, "link", _no_links)
    staged_dir = tmp_path / "album"
    staged_dir.mkdir()
    (staged_dir / "0001.jpg").write_bytes(b"someone else's file")
    staged = staged_dir / f"{output.STAGED_PREFIX}abcdef.jpg"
    staged.write_bytes(b"our render")
    spec = output.OutputSpec(staged_dir, "jpeg", require_directory_sync=False)
    published = output.publish_staged(staged, spec)
    assert published.name == "0002.jpg" and published.read_bytes() == b"our render"
    assert (staged_dir / "0001.jpg").read_bytes() == b"someone else's file"
    assert not staged.exists()


def _no_links(*_args, **_kwargs):
    raise OSError(errno.EOPNOTSUPP, "Operation not supported")


def test_a_receipt_that_may_be_on_disk_keeps_its_file(store, monkeypatch):
    """Marking raised after numbering: the receipt may already be saved, so the file stays."""
    real = exports._mark_exported

    def mark(*args, **kwargs):
        if kwargs.get("record") is not None:
            real(*args, **kwargs)
            raise OSError(errno.EIO, "the folder could not be synced")
        return real(*args, **kwargs)

    monkeypatch.setattr(exports, "_mark_exported", mark)
    _rotating_render(monkeypatch)
    accepted = (dataclasses.replace(s, status=SlideStatus.ACCEPTED) for s in _slides(store))
    store.update_tray(1, slides=tuple(accepted))
    try:
        exports.export_batch(store, _album(store), "jpeg", keys=frozenset({(1, 1)}))
    except Exception:  # noqa: BLE001 - the failure is what is under test
        pass
    named = [n for n in _entries(store) if not n.startswith(".")]
    assert len(named) == 1  # an extra file is better than a receipt with no file


def test_staged_files_left_by_a_crash_are_cleared_by_the_next_export(store, monkeypatch):
    album = _album(store)
    album.mkdir(parents=True, exist_ok=True)
    old = album / f"{output.STAGED_PREFIX}0123456789abcdef.jpg"
    old.write_bytes(b"left by a crash")
    os.utime(old, (1, 1))
    fresh = album / f"{output.STAGED_PREFIX}fedcba9876543210.jpg"
    fresh.write_bytes(b"another export, still writing")
    _rotating_render(monkeypatch)
    accepted = (dataclasses.replace(s, status=SlideStatus.ACCEPTED) for s in _slides(store))
    store.update_tray(1, slides=tuple(accepted))
    exports.export_batch(store, album, "jpeg", keys=frozenset({(1, 1)}))
    assert not old.exists() and fresh.exists()


def test_discarding_refuses_a_file_it_did_not_make(tmp_path):
    (tmp_path / "0001.jpg").write_bytes(b"an export")
    spec = output.OutputSpec(tmp_path, "jpeg", require_directory_sync=False)
    with pytest.raises(ValueError):
        output.discard_export(tmp_path / "0001.jpg", spec)
    assert (tmp_path / "0001.jpg").exists()


def test_a_tray_waiting_for_edits_says_why(store):
    auto = pipeline(store)
    auto.arm(1)
    auto.run(1)
    first, *rest = _slides(store)
    edited = dataclasses.replace(first, exported=False, preview_stale=True)
    store.update_tray(1, auto="exported", auto_error="", slides=(edited, *rest))
    auto.run(1)
    tray = auto._tray(1)
    assert tray.auto == "pending" and tray.auto_error == automatic.WAITING_FOR_PREVIEWS
