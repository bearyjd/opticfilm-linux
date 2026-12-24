"""What the owner can do in review. Each operation is one atomic manifest update.

Every explicit choice sets ``owner_decided``, which re-enhancement respects: previews and flags
are refreshed but the owner's status and settings are never overwritten.
"""

import dataclasses
from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType

from opticfilm_linux.batch.empty import is_empty_confirmed
from opticfilm_linux.batch.enhance import RawRemoved
from opticfilm_linux.batch.metadata import (
    FIELDS,
    MetaOverride,
    checked_meta,
    checked_override,
)
from opticfilm_linux.batch.model import (
    NO_DELIVERY,
    BatchManifest,
    EmptyConfirmation,
    Mode,
    SlideKey,
    SlideRecord,
    SlideSettings,
    SlideStatus,
    TrayRecord,
    TrayStage,
    advisory_only,
)
from opticfilm_linux.batch.store import BatchError, BatchStore

SETTABLE_STATUSES = (SlideStatus.ACCEPTED, SlideStatus.NEEDS_LOOK)


class NoSuchSlide(LookupError):
    """There is no such tray or slide position in this batch."""


def _find(manifest: BatchManifest, number: int, position: int | None = None):
    tray = next((t for t in manifest.trays if t.number == number), None)
    if tray is None:
        raise NoSuchSlide(f"no tray {number} in this batch")
    if position is None:
        return tray, None
    slide = next((s for s in tray.slides if s.position == position), None)
    if slide is None:
        raise NoSuchSlide(f"tray {number} has no slide {position}")
    return tray, slide


def _replace_slide(
    manifest: BatchManifest, tray: TrayRecord, slide: SlideRecord, **changes
) -> BatchManifest:
    _require_raw(tray)
    if slide.status is SlideStatus.SKIPPED:
        raise BatchError(f"opening {slide.position} of tray {tray.number} was not scanned")
    new_slide = dataclasses.replace(slide, empty_confirmed=None, **changes)
    slides = tuple(new_slide if s.position == slide.position else s for s in tray.slides)
    trays = tuple(
        _reviewed_tray(t, slides) if t.number == tray.number else t for t in manifest.trays
    )
    return dataclasses.replace(manifest, trays=trays)


def _reviewed_tray(tray: TrayRecord, slides, *, render_changed: bool = False) -> TrayRecord:
    changed = render_changed or any(
        a.settings != b.settings or a.preview_stale != b.preview_stale or a.status != b.status
        for a, b in zip(tray.slides, slides, strict=True)
    )
    rearm = changed and tray.auto in ("held", "exported", "verified")
    return dataclasses.replace(
        tray,
        slides=slides,
        stage=TrayStage.REVIEW if changed and tray.stage is TrayStage.EXPORTED else tray.stage,
        auto="pending" if rearm else tray.auto,
        auto_error="" if rearm else tray.auto_error,
        auto_failed=() if rearm else tray.auto_failed,
    )


EDITABLE_STAGES = (TrayStage.REVIEW, TrayStage.ENHANCING, TrayStage.EXPORTED)


def _require_raw(tray: TrayRecord) -> None:
    if tray.raw_removed:
        raise RawRemoved(f"the raw scans of tray {tray.number} were removed")


def _require_editable(tray: TrayRecord) -> None:
    _require_raw(tray)
    if tray.stage not in EDITABLE_STAGES:
        raise BatchError(
            f"tray {tray.number} is {tray.stage}; slides can only be edited while it is in review"
        )


def set_slide_status(store: BatchStore, number: int, position: int, status: SlideStatus) -> None:
    if status not in (*SETTABLE_STATUSES, SlideStatus.BLANK):
        raise BatchError(f"a slide can only be set to accepted, needs_look or blank, not {status}")

    def change(manifest: BatchManifest) -> BatchManifest:
        tray, slide = _find(manifest, number, position)
        return _replace_slide(
            manifest,
            tray,
            slide,
            status=status,
            owner_decided=True,
            auto_accepted=False,
            preview_stale=slide.preview_stale
            or slide.status is SlideStatus.BLANK
            or status is SlideStatus.BLANK,
            blank_fingerprint="" if status is SlideStatus.BLANK else slide.blank_fingerprint,
        )

    store.update(change)


def _pending_empty_fingerprints(tray: TrayRecord) -> dict[int, str]:
    return {
        s.position: s.blank_fingerprint
        for s in tray.slides
        if s.status is SlideStatus.BLANK and not is_empty_confirmed(tray, s)
    }


def confirm_empty_frames(
    store: BatchStore,
    number: int,
    expected_positions: Iterable[int],
    *,
    expected_fingerprints: Mapping[int, str],
    expected_sweep_version: int,
) -> None:
    """Record the owner's explicit inspection of this tray's empty frames."""

    positions = tuple(expected_positions)
    fingerprints = dict(expected_fingerprints)

    def change(manifest: BatchManifest) -> BatchManifest:
        tray, _ = _find(manifest, number)
        _require_raw(tray)
        if tray.stage not in (TrayStage.REVIEW, TrayStage.EXPORTED):
            raise BatchError(f"tray {number} is not ready for empty-frame confirmation")
        current = _pending_empty_fingerprints(tray)
        if (
            not current
            or expected_sweep_version != tray.sweep_version
            or len(set(positions)) != len(positions)
            or set(positions) != set(current)
            or fingerprints != current
            or not all(current.values())
        ):
            raise BatchError("Empty frames changed; inspect the current frames before confirming")
        slides = tuple(
            dataclasses.replace(
                s,
                empty_confirmed=EmptyConfirmation(tray.sweep_version, current[s.position]),
                auto_accepted=False,
            )
            if s.position in current
            else s
            for s in tray.slides
        )
        return dataclasses.replace(
            manifest,
            trays=tuple(
                dataclasses.replace(t, slides=slides) if t.number == number else t
                for t in manifest.trays
            ),
        )

    store.update(change)


def apply_slide_settings(
    store: BatchStore, number: int, position: int, settings: SlideSettings
) -> None:
    def change(manifest: BatchManifest) -> BatchManifest:
        tray, slide = _find(manifest, number, position)
        _require_editable(tray)
        if slide.status is SlideStatus.BLANK:
            raise BatchError(f"slide {position} of tray {number} is blank")
        changed = settings != slide.settings
        return _replace_slide(
            manifest,
            tray,
            slide,
            settings=settings,
            owner_decided=True,
            auto_accepted=False,
            # new settings make the exported file and the preview obsolete
            exported=slide.exported and not changed,
            preview_stale=slide.preview_stale or changed,
        )

    store.update(change)


def accept_all(store: BatchStore) -> None:
    def accepted(slide: SlideRecord) -> SlideRecord:
        if slide.status in NO_DELIVERY or slide.owner_decided:
            return slide
        return dataclasses.replace(
            slide,
            status=SlideStatus.ACCEPTED,
            owner_decided=True,
            auto_accepted=False,
            empty_confirmed=None,
        )

    def change(manifest: BatchManifest) -> BatchManifest:
        for tray in manifest.trays:
            if tray.stage is TrayStage.REVIEW:
                _require_raw(tray)
        trays = tuple(
            dataclasses.replace(t, slides=tuple(accepted(s) for s in t.slides))
            if t.stage is TrayStage.REVIEW
            else t
            for t in manifest.trays
        )
        return dataclasses.replace(manifest, trays=trays)

    store.update(change)


def accept_tray(store: BatchStore, number: int, *, automatic: bool = False) -> None:
    """Accept a tray, preserving owner choices and automatic review classifications."""

    def change(manifest: BatchManifest) -> BatchManifest:
        tray, _ = _find(manifest, number)
        _require_raw(tray)
        if tray.stage not in (TrayStage.REVIEW, TrayStage.EXPORTED):
            raise BatchError(f"tray {number} is not ready for automatic acceptance")
        slides = tuple(
            s
            if s.owner_decided
            or s.status is SlideStatus.SKIPPED
            or (
                automatic
                and (
                    s.status is SlideStatus.BLANK
                    or (s.status is SlideStatus.NEEDS_LOOK and not advisory_only(s.flags))
                )
            )
            else dataclasses.replace(
                s,
                status=SlideStatus.ACCEPTED,
                owner_decided=not automatic,
                auto_accepted=automatic,
                empty_confirmed=None,
            )
            for s in tray.slides
        )
        return dataclasses.replace(
            manifest,
            trays=tuple(
                _reviewed_tray(t, slides) if t.number == number else t for t in manifest.trays
            ),
        )

    store.update(change)


def set_tray_mode(store: BatchStore, number: int, mode: Mode) -> None:
    def change(manifest: BatchManifest) -> BatchManifest:
        tray, _ = _find(manifest, number)
        _require_editable(tray)
        if tray.before_rescan is not None:  # the earlier scan may be needed as it was
            raise BatchError(
                f"tray {number} is being scanned again; change its mode once it is ready to review"
            )
        changed = tray.mode != mode

        def renewed(t: TrayRecord) -> TrayRecord:
            if t.number != number:
                return t
            # files exported in the old mode are obsolete
            slides = (
                tuple(
                    dataclasses.replace(s, exported=False, empty_confirmed=None) for s in t.slides
                )
                if changed
                else t.slides
            )
            return dataclasses.replace(_reviewed_tray(t, slides, render_changed=changed), mode=mode)

        return dataclasses.replace(manifest, trays=tuple(renewed(t) for t in manifest.trays))

    store.update(change)


BUSY_STAGES = (TrayStage.SCANNING, TrayStage.ENHANCING)


def _reoriented(tray: TrayRecord) -> TrayRecord:
    """Every non-blank slide needs a new preview and a new export; owner choices are kept."""
    slides = tuple(
        dataclasses.replace(s, empty_confirmed=None)
        if s.status in NO_DELIVERY
        else dataclasses.replace(s, preview_stale=True, exported=False, empty_confirmed=None)
        for s in tray.slides
    )
    # an exported tray now has slides to export again, so it is back in review
    stage = TrayStage.REVIEW if tray.stage is TrayStage.EXPORTED else tray.stage
    return dataclasses.replace(_reviewed_tray(tray, slides), stage=stage)


def set_batch_orientation(store: BatchStore, rotation: int, mirror: bool) -> tuple[int, ...]:
    """Change how every slide of the batch is turned and flipped (see ``options_for``).

    Every non-blank slide of a tray whose raw scans are kept gets ``preview_stale`` (it must be
    enhanced again) and loses its export mark; an exported tray goes back to review. Trays whose
    raw scans were removed cannot be re-rendered: they are left untouched and their numbers are
    returned (a tray whose raw cleanup has started is marked removed first, so it is skipped
    too). Setting the current value again changes nothing, even while a tray is busy; any
    other change is refused while a tray is scanning or enhancing.
    """
    skipped: tuple[int, ...] = ()

    def change(manifest: BatchManifest) -> BatchManifest:
        nonlocal skipped
        defaults = dataclasses.replace(manifest.defaults, rotation=rotation, mirror=mirror)
        if defaults == manifest.defaults:
            return manifest
        automatic = manifest.defaults.auto_export or any(
            t.auto not in ("", "off") for t in manifest.trays
        )
        if manifest.first_tray_released and automatic:
            raise BatchError("Batch orientation cannot change after releasing the first tray")
        busy = [
            t.number
            for t in manifest.trays
            if t.stage in BUSY_STAGES or t.before_rescan is not None  # its earlier exports count
        ]
        if busy:
            raise BatchError(
                f"tray {busy[0]} is still being scanned or enhanced; change the batch "
                "orientation once it has finished"
            )
        skipped = tuple(t.number for t in manifest.trays if t.raw_removed)
        trays = tuple(t if t.raw_removed else _reoriented(t) for t in manifest.trays)
        return dataclasses.replace(manifest, defaults=defaults, trays=trays)

    store.update(change)
    return skipped


BeforeEdit = tuple[SlideSettings, SlideStatus, bool]


@dataclasses.dataclass(frozen=True)
class BulkEditResult:
    """Skipped keys and immutable inverse snapshots of successfully edited slides."""

    skipped: Mapping[SlideKey, str]
    before: Mapping[SlideKey, BeforeEdit]
    sweeps: Mapping[int, int] = MappingProxyType({})  # each tray's sweep version then

    def __post_init__(self) -> None:
        object.__setattr__(self, "skipped", MappingProxyType(dict(self.skipped)))
        object.__setattr__(self, "before", MappingProxyType(dict(self.before)))
        object.__setattr__(self, "sweeps", MappingProxyType(dict(self.sweeps)))


def _bulk_skip(
    tray: TrayRecord, slide: SlideRecord, sweeps: Mapping[int, int] | None = None
) -> str | None:
    if (sweeps or {}).get(tray.number, tray.sweep_version) != tray.sweep_version:
        return "rescanned"
    if tray.raw_removed:
        return "raw_removed"
    if tray.stage not in (TrayStage.REVIEW, TrayStage.EXPORTED):
        return "not_editable"
    if slide.status is SlideStatus.BLANK:
        return "blank"
    if slide.status is SlideStatus.SKIPPED:
        return "skipped"
    return None


def _bulk_slide(slide: SlideRecord, values: BeforeEdit) -> SlideRecord:
    settings, status, owner_decided = values
    changed = settings != slide.settings
    entering_blank = status is SlideStatus.BLANK and slide.status is not SlideStatus.BLANK
    return dataclasses.replace(
        slide,
        settings=settings,
        status=status,
        owner_decided=owner_decided,
        auto_accepted=False,
        empty_confirmed=None,
        exported=slide.exported and not changed,
        preview_stale=slide.preview_stale or changed or entering_blank,
        blank_fingerprint="" if entering_blank else slide.blank_fingerprint,
    )


def _edit_many(
    store: BatchStore,
    keys: Iterable[SlideKey],
    edit: Callable[[SlideKey, SlideRecord], BeforeEdit],
    *,
    toggle_accepted: bool = False,
    sweeps: Mapping[int, int] | None = None,
) -> BulkEditResult:
    selected = set(keys)
    skipped = dict.fromkeys(selected, "missing")
    before: dict[SlideKey, BeforeEdit] = {}

    def change(manifest: BatchManifest) -> BatchManifest:
        accepted = (
            all(
                slide.status is SlideStatus.ACCEPTED
                for tray in manifest.trays
                for slide in tray.slides
                if (tray.number, slide.position) in selected and _bulk_skip(tray, slide) is None
            )
            if toggle_accepted
            else False
        )
        status = SlideStatus.PENDING if accepted else SlideStatus.ACCEPTED
        trays = []
        for tray in manifest.trays:
            slides = []
            settings_changed = False
            for slide in tray.slides:
                key = (tray.number, slide.position)
                if key in selected:
                    reason = _bulk_skip(tray, slide, sweeps)
                    if reason:
                        skipped[key] = reason
                    else:
                        del skipped[key]
                        before[key] = (slide.settings, slide.status, slide.owner_decided)
                        values = (
                            (slide.settings, status, True) if toggle_accepted else edit(key, slide)
                        )
                        updated = _bulk_slide(slide, values)
                        settings_changed |= updated.settings != slide.settings
                        slide = updated
                slides.append(slide)
            trays.append(_reviewed_tray(tray, tuple(slides), render_changed=settings_changed))
        return dataclasses.replace(manifest, trays=tuple(trays))

    after = store.update(change)
    return BulkEditResult(skipped, before, {t.number: t.sweep_version for t in after.trays})


def set_status_many(
    store: BatchStore,
    keys: Iterable[SlideKey],
    status: SlideStatus,
) -> BulkEditResult:
    """Set an owner decision in one update, skipping unsafe trays and blank slides."""
    if status not in (*SETTABLE_STATUSES, SlideStatus.PENDING):
        raise BatchError(f"a slide cannot be set to {status}")
    return _edit_many(store, keys, lambda key, slide: (slide.settings, status, True))


def apply_settings_many(
    store: BatchStore,
    keys: Iterable[SlideKey] | Mapping[SlideKey, SlideSettings],
    changes: SlideSettings
    | Mapping[str, object]
    | Mapping[SlideKey, SlideSettings]
    | Callable[[SlideSettings], SlideSettings]
    | None = None,
) -> BulkEditResult:
    """Apply common partial/full settings or a per-key settings map atomically.

    A callable derives each slide's new settings from its current settings inside the
    same store update, so there is no read-compute-write gap.

    The two-argument form accepts a map from slide keys to full settings. Partial
    settings preserve every field omitted from the mapping on each selected slide.
    """
    if changes is None:
        if not isinstance(keys, Mapping):
            raise TypeError("provide settings changes or a per-key settings map")
        changes = dict(keys)
    elif isinstance(changes, Mapping):
        changes = dict(changes)

    def edit(key: SlideKey, slide: SlideRecord) -> BeforeEdit:
        if isinstance(changes, SlideSettings):
            settings = changes
        elif callable(changes):
            settings = changes(slide.settings)
        elif key in changes:
            settings = changes[key]
            if not isinstance(settings, SlideSettings):
                raise TypeError("per-key settings must be SlideSettings")
        else:
            settings = dataclasses.replace(slide.settings, **changes)
        return settings, slide.status, True

    return _edit_many(store, keys, edit)


def restore_many(
    store: BatchStore,
    before: Mapping[SlideKey, BeforeEdit],
    sweeps: Mapping[int, int] | None = None,
) -> BulkEditResult:
    """Restore settings, status and owner decisions through the same atomic edit path.

    Changed settings invalidate previews and exports again: undo cannot restore an
    output file that may already have been rendered using the intervening settings.
    A tray no longer on its version in ``sweeps`` shows other pictures and is left alone.
    """
    saved = dict(before)
    return _edit_many(store, saved, lambda key, slide: saved[key], sweeps=sweeps)


META_SCOPES = ("from_now_on", "inheriting")  # a batch change: trays scanned from now on, or all


@dataclasses.dataclass(frozen=True)
class BeforeMeta:
    """What a metadata edit replaced: slide and tray overrides, and the batch values."""

    slides: Mapping[SlideKey, MetaOverride] = MappingProxyType({})
    trays: Mapping[int, MetaOverride] = MappingProxyType({})
    batch: tuple[str, str | None] | None = None  # (description, date) before a batch edit

    def __post_init__(self) -> None:
        object.__setattr__(self, "slides", MappingProxyType(dict(self.slides)))
        object.__setattr__(self, "trays", MappingProxyType(dict(self.trays)))

    @property
    def empty(self) -> bool:
        return not self.slides and not self.trays and self.batch is None


@dataclasses.dataclass(frozen=True)
class MetaEditResult:
    skipped: Mapping[SlideKey, str]  # only keys that no longer exist
    before: BeforeMeta

    def __post_init__(self) -> None:
        object.__setattr__(self, "skipped", MappingProxyType(dict(self.skipped)))


def _checked_change(change: Mapping[str, str | None]) -> dict[str, str | None]:
    return {field: checked_override(field, value) for field, value in change.items()}


def edit_meta_many(
    store: BatchStore, keys: Iterable[SlideKey], change: Mapping[str, str | None]
) -> MetaEditResult:
    """Set slide metadata in one update. Metadata needs no raw data and no render, so only
    missing keys are skipped, and nothing but ``meta`` changes."""
    values = _checked_change(change)
    selected = frozenset(keys)
    result: list[MetaEditResult] = []

    def update(manifest: BatchManifest) -> BatchManifest:
        result.clear()
        new, skipped, before = _slide_metas(
            manifest, selected, lambda key, meta: dataclasses.replace(meta, **values)
        )
        result.append(MetaEditResult(skipped, BeforeMeta(slides=before)))
        return new

    store.update(update)
    return result[0]


def _slide_metas(manifest: BatchManifest, selected, new_meta):
    """Pure: give each selected slide ``new_meta(key, meta)``; return what was replaced."""
    skipped = dict.fromkeys(selected, "missing")
    before: dict[SlideKey, MetaOverride] = {}

    def slide_meta(number: int, slide: SlideRecord) -> SlideRecord:
        key = (number, slide.position)
        if key not in selected:
            return slide
        del skipped[key]
        meta = new_meta(key, slide.meta)
        if meta == slide.meta:
            return slide  # unchanged: nothing to write or undo
        before[key] = slide.meta
        return dataclasses.replace(slide, meta=meta)

    trays = tuple(
        dataclasses.replace(t, slides=tuple(slide_meta(t.number, s) for s in t.slides))
        if any((t.number, s.position) in selected for s in t.slides)
        else t
        for t in manifest.trays
    )
    return dataclasses.replace(manifest, trays=trays), skipped, before


def _with_tray_metas(manifest: BatchManifest, metas: Mapping[int, MetaOverride]):
    trays = tuple(
        dataclasses.replace(t, meta=metas[t.number]) if t.number in metas else t
        for t in manifest.trays
    )
    return dataclasses.replace(manifest, trays=trays)


def edit_tray_meta(
    store: BatchStore, number: int, change: Mapping[str, str | None]
) -> MetaEditResult:
    """Set a tray's own metadata, at any stage, raw data kept or not."""
    values = _checked_change(change)
    result: list[MetaEditResult] = []

    def update(manifest: BatchManifest) -> BatchManifest:
        tray, _ = _find(manifest, number)
        meta = dataclasses.replace(tray.meta, **values)
        changed = {number: tray.meta} if meta != tray.meta else {}
        result[:] = [MetaEditResult({}, BeforeMeta(trays=changed))]
        return _with_tray_metas(manifest, {number: meta}) if changed else manifest

    store.update(update)
    return result[0]


def _batch_value(field: str, value: str | None) -> str | None:
    """The batch has no parent: a blank is stored as ``description=""`` and ``date=None``."""
    if field not in FIELDS:
        raise ValueError(f"metadata field must be one of {', '.join(FIELDS)}, not {field!r}")
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    when, text = checked_meta(value if field == "date" else None, value or "")
    return when if field == "date" else text


def _pin_value(field: str, value: str | None) -> str | None:
    """The batch value a tray keeps as its own, or None when it breaks today's rules (a legacy
    day date, an over-long description): that tray then keeps inheriting."""
    try:
        return checked_override(field, value or "")
    except ValueError:
        return None


def _pinned(manifest: BatchManifest, fields: Iterable[str]) -> dict[int, MetaOverride]:
    """Trays that inherit a changing field keep the batch value it has now."""
    values = {f: _pin_value(f, getattr(manifest, f)) for f in fields}
    pins = {}
    for tray in manifest.trays:
        own = {f: v for f, v in values.items() if v is not None and getattr(tray.meta, f) is None}
        if own:
            pins[tray.number] = dataclasses.replace(tray.meta, **own)
    return pins


def batch_meta_change(
    manifest: BatchManifest, values: Mapping[str, str | None], scope: str
) -> tuple[BatchManifest, BeforeMeta]:
    """Pure: the manifest with the batch default changed (``values`` already checked by
    ``_batch_value``), and what an undo needs. ``from_now_on`` first pins the current values on
    trays that still inherit them."""
    new = {f: v for f, v in values.items() if getattr(manifest, f) != v}
    pins = _pinned(manifest, new) if new and scope == "from_now_on" else {}
    before = BeforeMeta(
        trays={t.number: t.meta for t in manifest.trays if t.number in pins},
        batch=(manifest.description, manifest.date) if new else None,
    )
    changed = dataclasses.replace(_with_tray_metas(manifest, pins), **new) if new else manifest
    return changed, before


def edit_batch_meta(
    store: BatchStore, change: Mapping[str, str | None], *, scope: str = "inheriting"
) -> MetaEditResult:
    """Change the batch default. ``inheriting`` (the default) changes every slide that still
    inherits it, in every tray. ``from_now_on`` first pins the current values on existing
    trays that still inherit them, in the same update, so only later trays get the change.
    A field set to the value it already has changes nothing and pins nothing."""
    if scope not in META_SCOPES:
        raise ValueError(f"scope must be one of {', '.join(META_SCOPES)}, not {scope!r}")
    values = {field: _batch_value(field, value) for field, value in change.items()}
    result: list[MetaEditResult] = []

    def update(manifest: BatchManifest) -> BatchManifest:
        changed, before = batch_meta_change(manifest, values, scope)
        result[:] = [MetaEditResult({}, before)]
        return changed

    store.update(update)
    return result[0]


def restore_meta_many(store: BatchStore, before: BeforeMeta) -> MetaEditResult:
    """Undo a metadata edit exactly, in one update; a vanished tray or slide is skipped."""
    saved = dict(before.slides)
    skipped: dict[SlideKey, str] = {}

    def restore(manifest: BatchManifest) -> BatchManifest:
        known = {t.number for t in manifest.trays}
        manifest = _with_tray_metas(manifest, {n: m for n, m in before.trays.items() if n in known})
        if before.batch is not None:
            description, date = before.batch
            manifest = dataclasses.replace(manifest, description=description, date=date)
        manifest, missing, _ = _slide_metas(manifest, set(saved), lambda key, meta: saved[key])
        skipped.clear()
        skipped.update(missing)
        return manifest

    store.update(restore)
    return MetaEditResult(skipped, before)


def toggle_accepted_many(store: BatchStore, keys: Iterable[SlideKey]) -> BulkEditResult:
    """Toggle acceptance using only editable slides within the atomic update."""
    return _edit_many(
        store,
        keys,
        lambda key, slide: (slide.settings, slide.status, True),
        toggle_accepted=True,
    )
