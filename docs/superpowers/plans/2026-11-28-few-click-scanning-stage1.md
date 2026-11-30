# Few-click scanning, Stage 1 ("start ready") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the owner carries on with the last batch, the app opens on the main page with nothing to set up. Enter presses Scan. The view follows the latest tray that is ready to label. Switch collection opens a start form where one typed name is enough.

**Architecture:** The app remembers the last batch opened for writing. `app.main()` calls an explicit bridge slot, so tests opt in, and that slot reopens the batch through the existing `Controller.open_batch` path. New bridge slots go in `qt/start_bridge.py`. The tray-follow rule lives in `Controller._on_stage` with a flag the page pushes while the owner is typing or editing. "Scan" on the switch form creates the batch, waits for one fresh status answer, and then uses the existing reserved-scan path.

**Tech Stack:** Python 3, PySide6/QML (Kirigami), pytest (`-m qt` for Qt tests), fake scanner (`opticfilm_linux.scanner.fake.FakeScanner`, `tests/controller_helpers.py`).

**Spec:** `docs/superpowers/specs/2026-11-28-few-click-scanning-design.md`, section "Stage 1: start ready", items 1 to 6. Item 7 ("Label while scanning") is **not** in this plan; it gets its own plan.

## Global Constraints

- Stage 1 adds no holder movement and no new driver command. Load and eject behaviour do not change. The only new way a scan starts is the Switch collection form's **Scan** button, which is a click and goes through the existing scan path.
- "Never create a batch by itself, and never move the scanner as part of reopening."
- A reopen never falls back to read-only by itself. `openLastReadonly` stays a choice the owner makes from the locked banner.
- Enter "still never runs a plain load or first load". "No auto-repeat, and text fields and dialogs take Enter first."
- The view "does not jump to a holder that is still scanning, and it never moves while the owner is typing, has slides selected or has an editor open."
- Switch collection: "every other setting stays exactly as it was, including folders, resolution, orientation, per-slot orientations and export choices".
- No timeout is lengthened and no guard is loosened.
- Files stay under 800 lines. `controller.py` is at 721, `commands.py` at 722, `qt/bridge.py` at 670, `state.py` at 658: add to them sparingly.
- TDD: write each test before its code. Qt tests: `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m pytest -m qt ...`. Other tests: `/usr/bin/python3 -m pytest ...`. Run one heavy test job at a time (the host is short of memory).
- Tests use only the fake scanner. Never launch the app and never run `of135i`, `ofscan`, `scanimage` or `lsusb`.
- Branch `feat/few-click-stage1` from `origin/main` (the design is merged). One PR for Stage 1. Never commit to main. Stage files by name; `.trail/hook.cjs`, `tests/*.jpg` and `tests/mimi/` stay uncommitted.
- Commit messages use `feat:`, `test:` and similar prefixes, with the repository's configured identity.

## Review Focus

1. **Switch form "Scan" when the scanner is no longer ready** (holder ejected or removed while the form is open, status error, interrupted, or no answer). The batch is created, nothing is scanned, and a banner says so. Task 6: `test_switch_scan_not_ready_creates_batch_without_scanning`.
2. **Switch form "Scan" when Create fails** (taken name, bad export folder). No scan is sent, then or later from a left-over flag. Task 6: `test_failed_create_never_scans`.
3. **Switch collection refused because a holder move is running.** The batch stays open with today's banner, and a later plain Close batch shows the normal prefill, not the switch form. Task 6: `test_switch_refused_while_holder_busy_leaves_no_switch_mode`.
4. **Enter while the Eject button has keyboard focus, or while a dialog is open.** Enter belongs to the button or the dialog and never scans. Task 5.
5. **A tray becomes ready while the owner has slides selected, is typing, or has an editor open.** The view, the selection and the focus stay where they are, including after the page is left and entered again. Task 4.

---

### Task 1: Remember the last writable batch, its folder, and the box after Finish box

Spec item 1 (which batch counts) and item 3 (parent folder; the next box reflects Finish box).

**Files:**
- Modify: `src/opticfilm_linux/app/prefs.py`: `LAST_WRITABLE_KEY = "last_writable_batch"`, the functions below; `forget_batch` also clears it when the path matches.
- Modify: `src/opticfilm_linux/app/state.py`: add `album: str = ""` to `AppState`, filled from `manifest.album` next to `"collection"`.
- Modify: `src/opticfilm_linux/app/qt/bridge.py`: `_apply` and `__init__` (`self._open_path`).
- Modify: `src/opticfilm_linux/app/qt/start_bridge.py`: property `lastParentFolder`.
- Test: `tests/test_app_prefs.py`, `tests/test_app_state.py`, `tests/qt/test_start_ready.py` (new, built with the `_build` pattern of `tests/qt/test_start_page_prefill.py`).

**Interfaces:**
- Produces: `remember_writable(prefs: Prefs, path: Path) -> None`, `last_writable(prefs: Prefs) -> Path | None`, `last_parent_folder(prefs: Prefs) -> Path | None` (the last writable batch's `.parent`).
- Produces: `AppState.album: str`.
- Produces: bridge field `self._open_path: Path | None` (folder of the open batch; `None` with no batch) and property `lastParentFolder: str`: the file URL of `last_parent_folder`, or `""` when there is none **or it is not an existing directory** (an unmounted drive must not be prefilled, because creating a batch would make the folders on the wrong disk).

- [ ] **Step 1: Write failing prefs tests**

```python
def test_last_writable_round_trip_and_parent():
    p = MemoryPrefs(); remember_writable(p, Path("/s/fam/box1"))
    assert last_writable(p) == Path("/s/fam/box1") and last_parent_folder(p) == Path("/s/fam")

def test_last_writable_empty_or_garbage_is_none():
    p = MemoryPrefs(); assert last_writable(p) is None
    p.set(LAST_WRITABLE_KEY, "  "); assert last_writable(p) is None

def test_forget_batch_clears_last_writable_when_same():
    p = MemoryPrefs(); remember_writable(p, Path("/a")); forget_batch(p, Path("/a"))
    assert last_writable(p) is None
```

- [ ] **Step 2: Write failing state and bridge tests**

`test_state_carries_album` (in `test_app_state.py`).

`test_writable_open_is_remembered_with_parent`: after `bridge.openBatch(path, False)` finishes, `last_writable(prefs) == path` and `lastParentFolder == QUrl.fromLocalFile(str(path.parent)).toString()`.

`test_readonly_open_is_not_last_writable`: writable open of A, then read-only open of B: `last_writable(prefs) == A`, and B heads `recent_batches`.

`test_failed_open_is_not_remembered`: opening a folder whose `batch.json` is `"{"` leaves `last_writable` unchanged.

`test_missing_parent_folder_is_not_offered`: remembered path whose parent does not exist gives `lastParentFolder == ""`.

`test_finish_box_updates_next_box_proposal`: batch with collection "Fam", box 3; after `bridge.finishBox(True)` takes effect, `layout_defaults(prefs).next_box == 5` and `.collection == "Fam"`.

`test_readonly_or_collectionless_batch_does_not_rewrite_layout`.

- [ ] **Step 3: Run the tests and confirm they fail** (ImportError on `remember_writable`; no attribute `album`).

- [ ] **Step 4: Implement.** Prefs store a plain string, blank is `None`. In `_apply`, where `_opening` is consumed, set `_open_path` and, when `not state.readonly`, call `remember_writable`. Set `_open_path = None` when `state.batch_name is None`. Layout: when the batch session equals the previous state's, the batch is writable, `state.collection != ""`, and `(collection, section, section_size, box)` differs from the previous state, call `remember_layout(prefs, state.collection, state.album, state.section, state.section_size, state.box)`. On a change only, never on open.

- [ ] **Step 5: Run** the new tests plus `tests/test_app_prefs.py tests/test_app_state.py tests/qt/test_start_page_prefill.py`; expect PASS.

- [ ] **Step 6: Commit** `feat: remember the last writable batch, its folder, and the box after Finish box`

---

### Task 2: Reopen the last writable batch at start

Spec item 1.

**Files:**
- Modify: `src/opticfilm_linux/app/qt/start_bridge.py`: slot `reopenLast()`, property `startNotice`.
- Modify: `src/opticfilm_linux/app/qt/app.py` `main()`: call `bridge.reopenLast()` after `bridge.start()`, only when `args.fake is None` (demo mode must never write into a real batch).
- Modify: `src/opticfilm_linux/app/qml/StartPage.qml`: a `QQC2.Label` objectName `startNotice` under the `ErrorBanner`, visible when `bridge.startNotice !== ""`.
- Test: `tests/qt/test_start_ready.py`; `tests/test_app_controller_lifecycle.py` (fake driver).

**Interfaces:**
- Consumes: `last_writable(prefs)`, `Bridge.openBatch(path: str, readonly: bool)`.
- Produces: slot `reopenLast() -> None`; property `startNotice: str` (notify `changed`), cleared by any later `openBatch` or `newBatch`.

- [ ] **Step 1: Write failing tests**

`test_reopen_last_opens_writable_and_shows_main_page`: fresh bridge, same prefs; `reopenLast()` gives `hasBatch`, `not readonly`, a `mainPage` object.

`test_reopen_missing_batch_explains`: remembered path without `batch.json`: `hasBatch` false, `controller.open_batch` never called, `startNotice` contains the folder name and "could not be found".

`test_reopen_locked_batch_stays_on_start_page`: batch held by a second writer: `hasBatch` false, `bannerLocked` true, `readonly` never true.

`test_reopen_unreadable_manifest_stays_on_start_page`: `batch.json` is `"{"`: `hasBatch` false, `hasBanner` true.

`test_reopen_unwritable_batch_stays_on_start_page`: batch folder made non-writable (skip when running as root): `hasBatch` false, `hasBanner` true.

`test_reopen_with_nothing_remembered_does_nothing`: no open call, `startNotice == ""`.

`test_main_reopens_only_outside_demo_mode`: the condition in `main()` is a small function (`should_reopen(args) -> bool`) tested for `--fake` set and unset.

`test_reopen_sends_no_holder_commands` (`test_app_controller_lifecycle.py`): reopen a batch with an interrupted tray through a recording scanner: no load, eject or scan call, and the same tray stage and banner as a manual `open_batch`.

- [ ] **Step 2: Run and confirm failure** (`AttributeError: reopenLast`).

- [ ] **Step 3: Implement.** `None` remembered: return. If `(path / MANIFEST_FILE)` (from `opticfilm_linux.batch.store`) does not exist, set `startNotice` to `"The last batch, {name}, could not be found. Open another or create one."`, emit `changed`, return. An `OSError` from that check falls through to the open. Otherwise `self.openBatch(str(path), False)`; lock and read failures already become banners.

- [ ] **Step 4: Run** the new tests and `tests/qt/test_qt_smoke.py`; expect PASS.

- [ ] **Step 5: Commit** `feat: reopen the last batch opened for writing at start`

---

### Task 3: Batch name and box beside Scan; the start form prefills the folder and flags a taken name

Spec items 2 and 3.

**Files:**
- Modify: `src/opticfilm_linux/app/qml/MainPage.qml`: in the header `RowLayout`, before `primaryActionButton`, a `QQC2.Label` objectName `batchIdentity`: `page.title` when there is a collection, else `qsTr("%1 — Box %2").arg(bridge.batchName).arg(bridge.box)`; elide right, `Layout.maximumWidth: implicitWidth`, `Layout.minimumWidth: page.toolbarFloor`. (`page.title` itself is never shown: `globalToolBar.style` is `None`.)
- Modify: `src/opticfilm_linux/app/qml/StartPage.qml`: in `Component.onCompleted`, set `parentFolder = bridge.lastParentFolder` when non-empty, and call `fillName()` **after** `formReady = true`. A `QQC2.Label` objectName `newBatchNameTaken` below `newBatchName`: `qsTr("A batch named “%1” already exists in this folder. Change the name.")`; while it shows, `createBatch.enabled` is false.
- Modify: `src/opticfilm_linux/app/qt/start_bridge.py`: slot `batchNameTaken(parent_url: str, name: str) -> bool` = `(batch_subfolder(Path(QUrl(parent_url).toLocalFile()), name) / MANIFEST_FILE).exists()`; `False` for a non-local URL, a blank name or an `OSError`.
- Test: `tests/qt/test_start_page_prefill.py`, `tests/qt/test_start_ready.py`, and the file that already checks the header at compact width (`tests/qt/test_responsive.py` or `test_status_polish.py`).

**Interfaces:**
- Consumes: `lastParentFolder` (Task 1). Produces: `batchNameTaken(str, str) -> bool`.

- [ ] **Step 1: Write failing tests**

`test_main_page_shows_name_and_box_in_the_toolbar`: collection "Fam", box 3, section "b": `batchIdentity` visible, text contains the batch name, "Box 3", "section b"; without a collection it contains "Box 1".

`test_batch_identity_fits_compact_header`: at the existing compact width, `primaryActionButton` is visible with width ≥ `toolbarFloor`.

`test_start_form_prefills_parent_folder_after_close`: open writable `tmp/parent/b1`, `closeBatch()`: `startPage.parentFolder` is `tmp/parent` and `newBatchName` holds the guessed name.

`test_taken_name_is_flagged_and_blocks_create`: guessed name equals an existing batch folder: label visible, `createBatch.enabled` false; typing a new name hides it and enables Create.

`test_next_box_after_finish_box_reaches_the_form`: Finish box from box 3, Close: `newBatchBox.value == 5`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement as in the Files block.**
- [ ] **Step 4: Run** these with `tests/qt/test_start_page_guess.py tests/qt/test_responsive.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: show batch and box beside Scan; prefill the folder and flag a taken name`

---

### Task 4: The view follows the latest tray that is ready to label

Spec item 4. This replaces "select a tray when it appears".

**Rule (in `_on_stage`):**
- `SCANNING`: unchanged: only when nothing is shown (`self._selected is None`, i.e. the first tray of a new batch or box) is the scanning tray shown. Nothing is being jumped away from.
- `REVIEW`: show tray `number` only when `(self._selected is None or number > self._selected)` and `not self._selection.keys and not self._selection.trays and not self._editing`.
- Forward only: an older tray reaching `REVIEW` (rescan, mode change, resume) never pulls the view back.
- A follow that was blocked is not replayed later; the next tray that becomes ready follows if the owner is free then.

**Files:**
- Modify: `src/opticfilm_linux/app/controller.py` `_on_stage`; `__init__` field `self._editing = False`.
- Modify: `src/opticfilm_linux/app/selection_commands.py`: `set_editing`.
- Modify: `src/opticfilm_linux/app/lifecycle_commands.py` `_detach` (or `controller._attach_session`): reset `_editing`.
- Modify: `src/opticfilm_linux/app/qt/selection.py`: slot `setEditing(bool)`.
- Modify: `src/opticfilm_linux/app/qml/MainPage.qml`: `readonly property bool ownerEditing: page.textHasFocus() || metaStrip.descriptionDirty || metaStrip.dateDirty || trayMetaDialog.opened || orientationDialog.opened || emptyFramesDialog.opened` (written so that it re-evaluates when the window's `activeFocusItem` changes: read `page.Window.window.activeFocusItem` in the binding), pushed with `bridge.setEditing(ownerEditing)` on change and on `Component.onCompleted`.
- Modify: `src/opticfilm_linux/app/qml/SheetView.qml`: in the existing `Connections.onChanged`, when `bridge.selectedTray` changed and `bridge.selectionFocus` is empty, `positionViewAtIndex(bridge.sheet.indexOfTray(bridge.selectedTray), ListView.Contain)`. Without this the followed tray is only highlighted in the queue and stays off screen.
- Test: `tests/test_app_controller_core.py`, `tests/qt/test_selection_hooks.py`, `tests/qt/test_contact_sheet_ui.py`.

**Interfaces:**
- Produces: `Controller.set_editing(busy: bool) -> None`; bridge slot `setEditing(bool)`.

- [ ] **Step 1: Rewrite the existing test and write the new tests**

Replace `test_first_tray_is_selected_automatically_but_a_later_choice_is_kept` with `test_view_follows_each_tray_once_it_is_ready`: scan tray 1 → `selected == 1`; scan tray 2 with the enhance step held: `selected == 1` while tray 2 is scanning and enhancing; release: `selected == 2` once tray 2 is in review.

`test_first_tray_is_shown_while_scanning_when_nothing_is_shown`.

`test_ready_tray_does_not_take_slide_selection_away`: `select_slide(1, 2)`, scan tray 2 to review: `selected == 1`, `selection == {(1, 2)}`.

`test_ready_tray_does_not_move_with_trays_selected` (an entry in `selection.trays`).

`test_ready_tray_not_shown_while_editing_and_not_replayed`: `set_editing(True)`, tray 2 to review: `selected == 1`; `set_editing(False)`: still 1; tray 3 to review: `selected == 3`.

`test_older_tray_becoming_ready_never_moves_the_view_back`: shown tray 2, drive `_on_stage(1, TrayStage.REVIEW)`: `selected == 2`.

`test_editing_flag_resets_with_the_batch`: `set_editing(True)`, close, open: follow works.

`test_reopened_batch_follows_new_trays`: reopen a batch with two trays (oldest shown), scan to review: `selected == 3`.

Qt `test_typing_marks_editing`: focusing the strip's description field calls `setEditing(True)`, focusing the review `setEditing(False)`; a dirty strip without focus stays `True`; opening and closing `trayMetaDialog` calls `True` then `False`.

Qt `test_followed_tray_scrolls_into_view`: enough trays to overflow the sheet, no selection, follow to the last: its row is within the visible content area.

- [ ] **Step 2: Run and confirm failure.** Then run `tests/test_app_selection_commands.py tests/test_app_sections.py`; any test assuming the old rule is updated here, noted in the commit body.
- [ ] **Step 3: Implement as in the Rule and Interfaces blocks.**
- [ ] **Step 4: Run** `tests/test_app_controller_*.py tests/test_app_selection*.py tests/qt/test_selection_hooks.py tests/qt/test_contact_sheet_ui.py tests/qt/test_metadata_strip.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: follow the latest tray that is ready to label`

---

### Task 5: Enter presses Scan when Scan is the main button

Spec item 5.

**Files:**
- Modify: `src/opticfilm_linux/app/qml/MainPage.qml` `handleTrayKey`, `shortcutText`, the primary button tooltip.
- Test: `tests/qt/test_load_and_scan_ui.py`, `tests/qt/test_tray_keys.py`.

**Interfaces:** none new. Enter's Scan branch uses `bridge.keyAllowed("S", repeat, typing)`, the same gate as the S key.

- [ ] **Step 1: Rewrite the existing test and write the new tests**

Rewrite `test_enter_never_scans_or_loads_on_its_own` as `test_enter_never_loads_or_first_loads`: `can_scan=False, can_load_and_scan=False, can_load_next=True, can_first_load=True`; `log == []`.

`test_enter_scans_when_scan_is_the_main_button`: Load & scan off, `can_scan=True`: Return and keypad Enter each log `["scan"]` once.

`test_enter_prefers_scan_over_load_and_scan`: setting on, both true: `["scan"]` (the order of `primaryAction()`).

`test_held_enter_does_not_scan`; `test_enter_in_a_text_field_does_not_scan`; `test_enter_on_focused_button_or_open_dialog_does_not_scan` (Eject focused by Tab; `finishBoxDialog` open; the header overflow menu open); `test_enter_readonly_does_nothing`. In `test_tray_keys.py`, add Enter to the parameters of `test_keys_do_nothing_while_a_modal_dialog_is_open`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.** In the Enter branch, after the focused-button guard: `if (bridge.canScan) { if (bridge.keyAllowed("S", repeat, typing)) bridge.scan(); } else if (bridge.loadAndScanEnabled && bridge.canLoadAndScan) bridge.loadAndScan();`. The comment above `handleTrayKey` says Enter is Scan or Load & scan, never a plain load or first load. In `shortcutText`, "Enter load & scan (when switched on)" becomes "Enter scan (or load & scan when switched on)". Scan tooltip: `qsTr("Scan (S or Enter)")`.
- [ ] **Step 4: Run** the whole of both files; expect PASS.
- [ ] **Step 5: Commit** `feat: Enter presses Scan when Scan is the main button`

---

### Task 6: Switch collection

Spec item 6.

**What the switch form holds**
- Cleared: collection, album (cursor in collection), notes, description, date, name.
- From the beginning: box 1, section "a".
- Name: follows the collection field until the owner types a different name. Nothing is guessed from notes, folder names or earlier batches.
- Kept exactly: parent folder, export folder, format, JPEG size, automatic export, keep raw, resolution, orientation, mirror, per-slot orientations, slides per section, and every batch default the form does not show (the whole `BatchDefaults`: infrared, film mode, empty-frame skipping, dust removal, colour, grain, sharpening).
- Main button: "Scan" when the scanner was ready with a loaded holder at the moment of switching (`state.can_scan`); otherwise "Create batch" with a note that nothing will be scanned.

**Files:**
- Modify: `src/opticfilm_linux/app/state.py`: `AppState.defaults: BatchDefaults | None = None`, from `manifest.defaults`; move the `can_scan` expression of `_scanner_fields` into `scan_ready(...)` with the same inputs, used by both places.
- Modify: `src/opticfilm_linux/app/lifecycle_commands.py` `new_batch`: keyword arguments `base: BatchDefaults | None = None` (the form's values are applied over it with `dataclasses.replace`; `None` means `BatchDefaults()` as today) and `scan_when_ready: bool = False`.
- Create: `src/opticfilm_linux/app/new_batch_scan.py`: mixin `NewBatchScan` with `_scan_new_batch()` (keeps `controller.py` and `commands.py` small).
- Modify: `src/opticfilm_linux/app/controller.py`: add the mixin.
- Modify: `src/opticfilm_linux/app/qt/start_bridge.py`: slots `switchCollection()`, `cancelSwitchCollection()`, property `switchCarry` (`QVariantMap`, empty when not switching); `newBatch` passes `base` and `scan_when_ready` while switching.
- Modify: `src/opticfilm_linux/app/qt/bridge.py`: `__init__` (`self._switch_from = None`); `closeBatch` sets `_switch_from = None`; `_apply` clears it when a batch is open again (`batch_name` not `None` and the session changed).
- Modify: `src/opticfilm_linux/app/qml/MainPage.qml`: header `QQC2.Button` objectName `switchCollectionButton`, text `qsTr("Switch collection…")`, beside `finishBoxButton` with the same `Layout` sizing; a `Kirigami.Action` objectName `switchCollectionAction` beside `closeBatchAction`. Gated no more than Close batch.
- Modify: `src/opticfilm_linux/app/qml/StartPage.qml` and `SlotRow.qml` (`function apply(rotation, mirrored)`): when `bridge.switchCarry.path` is set, `onCompleted` skips `prefillFromLastBatch()`, applies the carried values, checks `slotOrientationsToggle` when any slot differs from the default, and focuses `collectionField`; `fillName()` uses the collection text instead of the guess. `createBatch.text` is "Scan" or "Create batch" as above; a label objectName `switchNotReady` (`qsTr("Creates the batch. The scanner is not ready, so nothing is scanned.")`) shows in switch mode when not ready; a button objectName `switchCollectionCancel`, text `qsTr("Back to %1").arg(name)`, visible only in switch mode.
- If `StartPage.qml` would reach 800 lines, move the carry logic into a new `SwitchCarry.qml`.
- Test: `tests/qt/test_switch_collection.py` (new), `tests/test_app_new_batch_scan.py` (new).

**Interfaces:**
- Consumes: `_open_path`, `lastParentFolder` (Task 1), `Bridge.openBatch`.
- `switchCollection()`: flush pending edits. If there is no open path, or `state.holder_busy`, only call `closeBatch()` (today's refusal banner) and do not arm. Otherwise set `_switch_from = {path, name, scanReady: state.can_scan, parentFolder, exportFolder, exportFormat, jpegSize, autoExport, keepRaw, dpi, rotation, mirror, slotRotations (4 ints), slotMirrors (4 bools), sectionSize}`, keep `state.defaults` in `_switch_defaults`, and call `controller.close_batch()` directly (not `closeBatch`, which disarms).
- `cancelSwitchCollection()`: take `path`, clear `_switch_from`, `openBatch(path, False)`. A locked or missing batch shows today's banner.
- `_scan_new_batch()`: runs on the command worker at the end of the `new_batch` job, only when `scan_when_ready` and the batch was created and attached writable. It does nothing if a close has been requested or another batch change is queued (`self._lifecycle_pending > 1`). It asks the new session's poller for a status (`poll()`, then `wait_idle(STATUS_TIMEOUT_S)`), applies it with `_update_holder_status`, and calls `self.scan()` only if the answer arrived and `scan_ready(...)` is true. Otherwise banner: `"Batch created. The scanner is not ready, so nothing was scanned. Press Scan when it is."` The intent lives only in this call: no stored flag can fire later.

- [ ] **Step 1: Write failing controller tests** (`tests/test_app_new_batch_scan.py`, recording fake scanner)

`test_new_batch_scan_when_ready_scans_once`: exactly one scan call, tray 1 in the new batch.
`test_switch_scan_not_ready_creates_batch_without_scanning` for each of NOT_READY, ERROR, INTERRUPTED, NOT_CONNECTED, BUSY: batch open, no scan call, banner text above; after the status later becomes READY and several ticks, still no scan call.
`test_status_that_does_not_answer_never_scans` (gated status call, short injected timeout through the existing constant being monkeypatched): no scan, also after the call finally answers READY.
`test_failed_create_never_scans`: existing folder; missing export folder with auto export; then a following plain `new_batch` sends no scan.
`test_close_requested_during_create_never_scans`.
`test_scan_when_ready_sends_no_load_or_eject`.
`test_new_batch_keeps_base_defaults`: `base` with `infrared=False, mode="negative", grain_strength=0.7` and form dpi 600: manifest has those three and dpi 600.
`test_new_batch_default_scan_when_ready_is_false`.

- [ ] **Step 2: Write failing Qt tests** (`tests/qt/test_switch_collection.py`)

`test_switch_collection_button_is_visible_on_main_page`.
`test_name_follows_collection_until_owner_types_another`: type "Maine" in collection: name is "Maine"; "Maine 2": follows; edit name to "Special", change collection: name stays "Special".
`test_switch_opens_a_fresh_collection_form`: batch with collection "Fam", album "Maine", box 4, section "c", dpi 600, rotation 90, slot 2 turned 180 and mirrored, export folder E, PNG, keep raw: after switching `hasBatch` false; collection, album, description, name empty; box 1; section "a"; dpi 600; rotation 90; slot 2 values; E; PNG; keep raw; old parent folder; collection field focused.
`test_create_after_switch_keeps_slot_orientations_and_hidden_defaults`.
`test_switch_form_button_says_scan_when_ready_and_create_otherwise`.
`test_switch_form_scan_click_creates_then_scans`.
`test_switch_keeps_old_batch_on_disk_and_in_recent`.
`test_create_after_switch_becomes_last_writable`.
`test_cancel_switch_reopens_previous_batch`: old name, box 4, not readonly; then a plain Close shows the normal prefill (collection "Fam", button "Create batch").
`test_switch_refused_while_holder_busy_leaves_no_switch_mode`: forced `holder_busy` (the `_force` pattern of `test_load_and_scan_ui.py`) and, separately, controller refusal while the state still says not busy: batch stays open; a later plain Close gives the normal prefill.
`test_switch_and_cancel_send_no_holder_commands`.
`test_plain_new_batch_never_scans`: not switching, scanner ready: Create sends no scan.

- [ ] **Step 3: Run and confirm failure.**
- [ ] **Step 4: Implement as in the Files and Interfaces blocks.**
- [ ] **Step 5: Run** the full non-Qt suite, then the full Qt suite; expect PASS.
- [ ] **Step 6: Commit** `feat: Switch collection closes the batch and opens a fresh-collection form`

---

## Finish

- [ ] Full suites: `/usr/bin/python3 -m pytest -q`, then `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m pytest -m qt -q`; `ruff check` and `ruff format --check`.
- [ ] `wc -l` on every touched source file; those that were under 800 stay under 800.
- [ ] README or user docs that describe Enter, the start page or tray selection are updated.
- [ ] Independent review of the branch diff, `trail check`, then one PR with a test plan. Hardware note: "no new driver commands; reopen and switch go through the existing open path; the switch form's Scan uses the existing scan path".

## Open points (designer's calls the owner may revisit)

- Demo mode (`--fake`) does not reopen at start.
- After Finish box and then Close, the proposed box is the new, still empty box plus one (after Finish box from 3 the proposal is 5). The spec says only that it must reflect Finish box.
- The first tray of a new batch or box is shown while still scanning, because nothing else is shown.
- Browsing the sheet by scrolling alone, with nothing selected, does not block following.
- Clicking a tray selects its slides, so the view stays there until the selection is cleared (Escape).
- Switch collection clears notes, description and date along with the fields the owner named.
- The switch form's button label reflects readiness at the moment of switching; the scan itself is gated on a fresh answer.
- Switch collection can be pressed during a scan, as Close batch can.
