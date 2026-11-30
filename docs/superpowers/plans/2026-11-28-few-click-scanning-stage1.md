# Few-click scanning, Stage 1 ("start ready") Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the owner carries on with the last batch, the app opens on the main page with nothing to set up. Enter presses Scan. The view follows the latest tray that is ready to label. Switch collection opens a start form where one typed name is enough.

**Architecture:** The controller publishes what actually happened (the attached batch folder, the last folder attached for writing, the last committed filing layout, and each view follow), and the bridge reacts to those facts instead of to its own requests. `app.main()` reopens the last batch through an explicit `Controller.reopen_batch`. Folder checks run on a worker. The tray-follow rule lives in `Controller._on_stage` with a flag the page pushes while the owner is typing or editing. "Scan" on the switch form creates the batch, waits for an answer from that new session, and then reserves the scan for that session only.

**Tech Stack:** Python 3, PySide6/QML (Kirigami), pytest (`-m qt` for Qt tests), fake scanner (`opticfilm_linux.scanner.fake.FakeScanner`, `tests/controller_helpers.py`).

**Spec:** `docs/superpowers/specs/2026-11-28-few-click-scanning-design.md`, section "Stage 1: start ready", items 1 to 6. Item 7 ("Label while scanning") is **not** in this plan; it gets its own plan.

## Global Constraints

- Stage 1 adds no holder movement and no new driver command. Load and eject behaviour do not change, including automatic eject after a scan. The only new way a scan starts is the Switch collection form's **Scan** button, which is a click and uses the existing scan path.
- "Never create a batch by itself, and never move the scanner as part of reopening."
- A reopen never falls back to read-only by itself. `openLastReadonly` stays a choice the owner makes from the locked banner.
- Enter "still never runs a plain load or first load". "No auto-repeat, and text fields and dialogs take Enter first."
- The view "does not jump to a holder that is still scanning, and it never moves while the owner is typing, has slides selected or has an editor open."
- Switch collection: "every other setting stays exactly as it was, including folders, resolution, orientation, per-slot orientations and export choices".
- No timeout is lengthened and no guard is loosened.
- No file system call is added to a QML property getter, a keystroke handler or the Qt thread.
- Files under 800 lines stay under 800. `controller.py` 721, `commands.py` 722, `qt/bridge.py` 670, `state.py` 658, `tests/qt/test_responsive.py` 776: add sparingly; new tests go in new files.
- TDD: write each test before its code. Qt tests: `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m pytest -m qt ...`. Other tests: `/usr/bin/python3 -m pytest ...`. One heavy test job at a time (the host is short of memory).
- Tests use only the fake scanner and fake driver. Never launch the app on the real scanner and never run `of135i`, `ofscan`, `scanimage` or `lsusb`.
- Branch `feat/few-click-stage1` from `origin/main` (the design is merged). One PR for Stage 1. Never commit to main. Stage files by name; `.trail/hook.cjs`, `tests/*.jpg` and `tests/mimi/` stay uncommitted.
- Commit messages use `feat:`, `test:` and similar prefixes, with the repository's configured identity.

## Review Focus

1. **The switch form's Scan runs somewhere the click did not mean**: the new batch is closed, reopened or replaced while waiting, or the owner presses Scan or Eject meanwhile. Nothing is scanned twice and nothing scans in another session. Task 6.
2. **The switch form's Scan when the scanner is not ready** (ejected or removed while the form is open, error, interrupted, busy, no answer, late answer). The batch exists, nothing is scanned then or later, a banner says so. Task 6.
3. **Requests and results crossing**: a second open before the first finishes, a failed open, a refused close. Only a batch that really attached is remembered, and the switch form appears only after a close that was accepted. Tasks 1 and 6.
4. **Cancel after switching from a read-only batch** reopens it read-only. Task 6.
5. **A tray becomes ready while the owner has slides selected, is typing, or has any dialog or menu open.** View, selection and focus stay put. Task 4.

---

### Task 1: Publish what happened; remember the last writable batch and the committed filing layout

Spec items 1 (which batch counts) and 3 (parent folder; the next box reflects Finish box).

**Files:**
- Modify: `src/opticfilm_linux/app/state.py`: `AppState.batch_dir: Path | None = None`, `last_writable_dir: Path | None = None`, `layout_commit: LayoutCommit | None = None`; `@dataclass(frozen=True) class LayoutCommit(revision: int, collection: str, album: str, section: str, section_size: int, box: int)`.
- Modify: `src/opticfilm_linux/app/controller.py`: fields `_last_writable_dir`, `_layout_commit`; set `_last_writable_dir` in `_attach_session` when `session.runner is not None`; include all three fields in every published state, **including `_banner_only`** (no batch open).
- Modify: `src/opticfilm_linux/app/lifecycle_commands.py` `new_batch` job and `src/opticfilm_linux/app/commands.py` `finish_box` job: after the store change succeeds, `self._commit_layout(store)` (new small method beside `new_batch`) sets `_layout_commit` with `revision + 1`.
- Modify: `src/opticfilm_linux/app/prefs.py`: `LAST_WRITABLE_KEY = "last_writable_batch"`, `remember_writable`, `last_writable`; `forget_batch` also clears it when the path matches.
- Modify: `src/opticfilm_linux/app/qt/bridge.py` `_apply`: when `batch_session` changes and `batch_dir` is set, `remember_batch(prefs, state.batch_dir)`; when `last_writable_dir` changes, `remember_writable`; when `layout_commit` changes and `collection != ""`, `remember_layout`. Remove `_opening` and `_pending_layout` (keep `_last_attempt` for the locked banner).
- Test: `tests/test_app_prefs.py`, `tests/test_app_remembered.py` (new, controller), `tests/qt/test_start_ready.py` (new, `_build` pattern of `tests/qt/test_start_page_prefill.py`).

**Interfaces:**
- Produces: `remember_writable(prefs: Prefs, path: Path) -> None`, `last_writable(prefs: Prefs) -> Path | None`, the three state fields.

- [ ] **Step 1: Write failing tests**

Prefs: round trip; blank is `None`; `forget_batch` clears it.

Controller: `batch_dir` and `last_writable_dir` after a writable open; a read-only open changes `batch_dir` only; a failed open changes neither; `last_writable_dir` and `layout_commit` are still published after `close_batch`; `finish_box` followed at once by `close_batch` (no state read between) still publishes the commit with the new box; a failed create and a refused Finish box publish no new commit.

Bridge: `test_overlapping_opens_remember_what_attached` (open A, open B where B fails, with a gated factory): recent and last writable are A only. `test_readonly_open_is_not_last_writable` (B still heads recents). `test_finish_box_then_close_updates_next_box`: from box 3, `layout_defaults(prefs).next_box == 5`, collection "Fam". `test_collectionless_batch_does_not_rewrite_layout`. `test_opening_does_not_rewrite_layout`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement as in the Files block.**
- [ ] **Step 4: Run** the new tests, `tests/test_app_*.py` and `tests/qt/test_start_page_prefill.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: remember what really opened, and the box after Finish box`

---

### Task 2: Reopen the last writable batch at start

Spec item 1.

**Files:**
- Modify: `src/opticfilm_linux/batch/store.py` `BatchStore.open`, writable only: after taking the lock, create and delete a temporary file in the batch folder (`tempfile.mkstemp(dir=directory, prefix=".write-check-")`); on `OSError` release the lock and raise `BatchError(f"cannot write in the batch folder {directory}")`. A batch that cannot be saved must not open as writable.
- Modify: `src/opticfilm_linux/app/lifecycle_commands.py`: `reopen_batch(directory: Path) -> None`: a lifecycle job that, if `directory / MANIFEST_FILE` is not a file, sets banner `f"The last batch, {directory.name}, could not be found. Open another or create one."` and does nothing else; otherwise opens it writable as `open_batch` does. All file checks run on the command worker.
- Modify: `src/opticfilm_linux/app/qt/start_bridge.py`: slot `reopenLast()`: nothing remembered, return; else set `_last_attempt` and call `controller.reopen_batch`.
- Modify: `src/opticfilm_linux/app/qt/app.py`: `start_bridge(bridge, args) -> None` calls `bridge.start()` and, only when `args.fake is None`, `bridge.reopenLast()`; `main()` uses it.
- Test: `tests/test_store.py`, `tests/qt/test_start_ready.py`, `tests/test_app_controller_lifecycle.py`.

- [ ] **Step 1: Write failing tests**

`test_open_refuses_folder_that_cannot_be_written`: a clean batch with an existing, writable lock file in a folder made read-only (skip as root): writable open raises `BatchError`, lock released, read-only open still works; no `.write-check-*` file is left after a good open.
`test_reopen_last_opens_writable_and_shows_main_page`.
`test_reopen_missing_batch_explains`: `hasBatch` false, banner text names the folder and "could not be found".
`test_reopen_locked_batch_stays_on_start_page`: `bannerLocked` true, never read-only.
`test_reopen_unreadable_manifest_stays_on_start_page`; `test_reopen_unwritable_batch_stays_on_start_page`.
`test_reopen_with_nothing_remembered_does_nothing`.
`test_main_reopens_outside_demo_mode_only`: run `app.main([...])` with `exec` patched to return and spies on `Bridge.reopenLast`: called once without `--fake`, never with it.
`test_reopen_sends_no_holder_commands`: a batch with an interrupted tray, recording scanner: no load, eject or scan call; same tray stage and banner as `open_batch`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** these plus `tests/qt/test_qt_smoke.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: reopen the last batch opened for writing at start`

---

### Task 3: Batch name and box beside Scan; the start form prefills the folder and flags a taken name

Spec items 2 and 3.

**Files:**
- Modify: `src/opticfilm_linux/app/qml/MainPage.qml`: before `primaryActionButton`, two labels: `batchIdentity` (batch name, or the collection; elides right; may shrink to zero) and `batchBox` (`qsTr("Box %1")`, plus `qsTr(" · section %1")` with a collection; never elided, never narrower than its text).
- Create: `src/opticfilm_linux/app/qt/form_checks.py`: the parent prefill and the name probe, run on a worker with a generation check, reusing `DestinationCheck` (give its `__init__` the probe function and pending text as optional arguments).
  - `prefill_parent(last: Path | None) -> str`: the file URL of `last.parent` only if `last / MANIFEST_FILE` is a file, else `""`. The batch itself is the witness that the same disk is there; an empty mount point is not offered.
  - `name_taken(parent: str, name: str) -> str`: the label text if `batch_subfolder(parent, name) / MANIFEST_FILE` exists, else `""` (also on `OSError`, blank name).
- Modify: `qt/start_bridge.py` and `qt/bridge.py`: slots `requestParentPrefill()`, `checkBatchName(parent_url, name)`; properties `prefillParent`, `nameTakenProblem` with their signals (declared on the class that declares the property).
- Modify: `lifecycle_commands.new_batch`: keyword `witness: Path | None = None`; the job raises `BatchError("The folder is no longer available. Choose it again.")` when `witness` is given and is not a file. The bridge passes the witness only while the form's parent is the prefilled one.
- Modify: `qml/StartPage.qml`: on completion call `requestParentPrefill()`; when it answers and `parentFolder` is still empty, set it (which runs `fillName`). Check the name when parent or name changes. Label `newBatchNameTaken` below `newBatchName`; `createBatch` is disabled while it shows. Text: `qsTr("A batch named “%1” already exists in this folder. Change the name.")`.
- Test: `tests/qt/test_start_ready.py`, `tests/test_form_checks.py` (new).

- [ ] **Step 1: Write failing tests**

`test_toolbar_shows_name_and_box`: collection "Fam", box 3, section "b"; without a collection, "Box 1".
`test_box_stays_readable_at_compact_width_with_a_long_name`: `batchBox` visible, width ≥ its implicit width, inside the window; `primaryActionButton` visible with width ≥ `toolbarFloor`; the overflow button reachable.
`test_start_form_prefills_parent_after_close` (and the guessed name).
`test_parent_not_offered_without_the_last_batch` (empty existing folder).
`test_late_prefill_does_not_override_a_chosen_folder`; `test_obsolete_name_result_is_ignored` (gated probe).
`test_taken_name_is_flagged_and_blocks_create`.
`test_create_refused_when_prefilled_folder_disappeared`: remove the witness after prefill: no folder is created, banner shown.
`test_next_box_after_finish_box_reaches_the_form`: Finish box from 3, Close: `newBatchBox.value == 5`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** these with `tests/qt/test_start_page_*.py tests/qt/test_responsive.py tests/qt/test_destination_validation.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: show batch and box beside Scan; prefill the folder and flag a taken name`

---

### Task 4: The view follows the latest tray that is ready to label

Spec item 4. This replaces "select a tray when it appears".

**Rule (in `_on_stage`).** `free` = no selected slide keys, no selected trays, and not `self._editing`.
- `SCANNING`: show the tray only when `free` and nothing is shown (`self._selected is None`: the first tray of a new batch or box).
- `REVIEW`: show tray `number` only when `free` and (`self._selected is None` or `number > self._selected`).
- Forward only: an older tray reaching `REVIEW` (rescan, mode change, resume) never pulls the view back.
- A blocked follow is not replayed; the next tray that becomes ready follows if the owner is free then.
- Each move made by this rule increments `AppState.follow_revision`.

**Files:**
- Modify: `app/controller.py` (`_on_stage`; fields `_editing`, `_follow_revision`), `app/state.py` (`follow_revision: int = 0`), `app/selection_commands.py` (`set_editing`).
- Modify: `app/controller.py` `_attach_session`: reset `_editing`.
- Modify: `app/qt/selection.py`: slot `setEditing(bool)`.
- Modify: `qml/MainPage.qml`: `readonly property bool ownerEditing`: text focus (`typeof activeFocusItem.cursorPosition === "number"` or focus inside `metaStrip`, written so the binding reads `page.Window.window.activeFocusItem`), or `metaStrip.descriptionDirty || metaStrip.dateDirty`, or **any** dialog of the page `opened` (re-export, recover, re-scan, held release, confirm scanner, finish box, export, empty frames, free space, orientation, load help, workflow settings, tray metadata), or the sheet's context menu open. Push `bridge.setEditing(ownerEditing)` on change and on completion.
- Modify: `qml/SheetView.qml`: when `bridge.followRevision` changes, `positionViewAtIndex(bridge.sheet.indexOfTray(bridge.selectedTray), ListView.Contain)` (the sheet lists the newest tray first).
- Test: `tests/test_app_follow.py` (new), `tests/test_app_controller_core.py`, `tests/qt/test_follow_ui.py` (new).

**Interfaces:** `Controller.set_editing(busy: bool) -> None`; bridge slot `setEditing(bool)`; property `followRevision`.

- [ ] **Step 1: Rewrite the existing test and write the new tests**

Replace `test_first_tray_is_selected_automatically_but_a_later_choice_is_kept` with `test_view_follows_each_tray_once_it_is_ready` (enhance step gated: tray 2 scanning and enhancing leaves `selected == 1`; ready gives 2).
`test_first_tray_is_shown_while_scanning_when_nothing_is_shown`; `test_first_tray_not_shown_when_editing_or_selecting` (Finish box with a slide still selected).
Slides selected, trays selected, editing: view and selection unchanged; after `set_editing(False)` no replay; the next ready tray follows.
`test_older_tray_becoming_ready_never_moves_the_view_back`; `test_editing_flag_resets_with_the_batch`; `test_reopened_batch_follows_new_trays`; `follow_revision` increments only on a real move.
Qt `test_typing_marks_editing` (strip focus, dirty without focus, each dialog opened and closed, parametrized).
Qt `test_followed_tray_scrolls_into_view`: scroll the sheet to the bottom while the new tray is enhancing and assert its row is off screen; after it is ready the row is on screen. Also after Ctrl-clicking the last selected slide off (keyboard focus remains).

- [ ] **Step 2: Run and confirm failure.** Then run `tests/test_app_selection_commands.py tests/test_app_sections.py`; a test assuming the old rule is updated here, noted in the commit body.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/test_app_*.py tests/qt/test_selection_hooks.py tests/qt/test_contact_sheet_ui.py tests/qt/test_metadata_strip.py tests/qt/test_follow_ui.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: follow the latest tray that is ready to label`

---

### Task 5: Enter presses Scan when Scan is the main button

Spec item 5.

**Files:**
- Modify: `qml/MainPage.qml` `handleTrayKey`, `shortcutText`, the primary button tooltip.
- Test: `tests/qt/test_load_and_scan_ui.py` (`_record` must also spy `first_load`), `tests/qt/test_tray_keys.py` (add Return and keypad Enter to its key helper and to `test_keys_do_nothing_while_a_modal_dialog_is_open`), `tests/qt/test_contact_sheet_ui.py` (`test_bare_enter_does_not_dispatch_hardware_actions` now contradicts the spec: rewrite it as "bare Enter dispatches only Scan").

**Interfaces:** none new. Enter's Scan branch uses `bridge.keyAllowed("S", repeat, typing)`.

- [ ] **Step 1: Write the tests.** Every case sets `can_scan` **and** `can_load_and_scan` explicitly and records scan, load and scan, load next, first load and eject. Use full press and release.

`test_enter_never_loads_or_first_loads`; `test_enter_scans_when_scan_is_the_main_button` (both keys, once); `test_enter_prefers_scan_over_load_and_scan`; `test_enter_load_and_scan_when_it_is_the_main_button`; `test_held_enter_does_not_scan`; `test_enter_in_a_text_field_does_not_scan`; `test_enter_on_focused_button_or_open_dialog_does_not_scan` (Eject focused by Tab; `finishBoxDialog` open; header overflow menu open); `test_enter_readonly_does_nothing`.

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.** After the focused-button guard: `if (bridge.canScan) { if (bridge.keyAllowed("S", repeat, typing)) bridge.scan(); } else if (bridge.loadAndScanEnabled && bridge.canLoadAndScan) bridge.loadAndScan();`. Update the comment above `handleTrayKey`; `shortcutText` "Enter load & scan (when switched on)" becomes "Enter scan (or load & scan when switched on)"; Scan tooltip `qsTr("Scan (S or Enter)")`.
- [ ] **Step 4: Run** the three files; expect PASS.
- [ ] **Step 5: Commit** `feat: Enter presses Scan when Scan is the main button`

---

### Task 6: Switch collection

Spec item 6.

**What the switch form holds**
- Cleared: collection, album (cursor in collection), notes, description, date, name.
- From the beginning: box 1, section "a".
- Name: follows the collection field until the owner types a different name. Nothing is guessed from notes, folder names or earlier batches.
- Kept exactly: the batch's parent folder, export folder, format, JPEG size, automatic export, keep raw, resolution, orientation, mirror, per-slot orientations, slides per section, and every batch default the form does not show. All come from one source, the batch's `BatchDefaults`, never from preferences.
- A value the form cannot show survives unless the owner edits that control: a resolution outside the five choices is added to the combo; slots above 4 are always kept; if the four slot rows are unedited, `base.slots` is used as is. Slot rows are turns on top of the batch orientation (neutral `0°`, not mirrored).
- Main button: "Scan" when the scanner was ready with a loaded holder at the moment of switching (`state.can_scan`), otherwise "Create batch" with a note. The label is from that moment (no scanner session exists on the start page); the scan itself needs an answer from the new session. Only a click on a button labelled "Scan" carries a scan.

**Files:**
- Modify: `app/state.py`: `AppState.defaults: BatchDefaults | None`; move the `can_scan` expression of `_scanner_fields` into `scan_ready(manifest_open, scanner, latch, scan_pending, holder_busy, readonly) -> bool`, used by both.
- Modify: `app/lifecycle_commands.py`: `close_batch() -> bool` and `_run_lifecycle(...) -> bool` (`False` when refused for a running holder move); `new_batch(..., base: BatchDefaults | None = None, scan_when_ready: bool = False)`, the form's values applied over `base` with `dataclasses.replace`.
- Create: `app/new_batch_scan.py`: mixin `NewBatchScan._scan_new_batch(session) -> None`; add it to `Controller`.
- Create: `app/qt/switch_bridge.py` (or in `start_bridge.py` if it stays small): slots `switchCollection()`, `cancelSwitchCollection()`, property `switchCarry` (`QVariantMap`, empty when not switching) with its own signal; `newBatch` passes `base` and `scan_when_ready` while switching.
- Modify: `qt/bridge.py`: `closeBatch` disarms; `_apply` disarms when a batch attaches (`batch_session` changed and `batch_dir` set).
- Modify: `qml/MainPage.qml`: header button `switchCollectionButton`, `qsTr("Switch collection…")`, beside `finishBoxButton`; action `switchCollectionAction` beside `closeBatchAction`. Gated no more than Close batch.
- Modify: `qml/StartPage.qml`, `qml/SlotRow.qml` (initial rotation and mirror properties): each control takes its starting value from `bridge.switchCarry` when switching and from today's source otherwise, in its own completion handler (child completion order is not relied on); `fillName()` uses the collection text; button text "Scan"/"Create batch"; label `switchNotReady` (`qsTr("Creates the batch. The scanner is not ready, so nothing is scanned.")`); button `switchCollectionCancel`, `qsTr("Back to %1")`. If the file would reach 800 lines, move the carry logic to `SwitchCarry.qml`.
- Test: `tests/test_app_new_batch_scan.py`, `tests/qt/test_switch_collection.py` (new).

**Behaviour**
- `switchCollection()`: flush pending edits; take the carry from the current state (`batch_dir`, parent = `batch_dir.parent`, witness = its manifest, `readonly`, `scanReady = can_scan`, `defaults`, section size); call `controller.close_batch()` and arm only if it returned `True`.
- `cancelSwitchCollection()`: disarm, then open the carried folder with the **carried access mode**. A locked or missing batch shows today's banner.
- `_scan_new_batch(session)` runs on the command worker at the end of the create job, with the session that job attached (writable only):
  1. `mark` = next latch sequence. Until the session's poller answers with a sequence greater than `mark`: stop silently if closing, `self._session is not session`, or another batch change is queued (`_lifecycle_pending > 1`); stop with the banner after `STATUS_TIMEOUT_S` on `_load_clock`; else `poller.poll()` and wait `READY_POLL_S` on the closing event. The poller is read outside the controller lock. No timeout changes.
  2. In one critical section: repeat the three checks; apply the status (`_update_holder_status`); if a scan is already queued or pending, stop silently; if a holder move is reserved or `scan_ready(...)` is false, stop with the banner; otherwise reserve exactly as `_hand_over_to_scan` does (`_scans_queued += 1`, snapshot auto eject, take scan openings).
  3. Submit with `_submit_reserved_scan`; the job returns without scanning unless the runner it gets is `session.runner` (a close and reopen of the same folder must not run an old click).
  - Banner: `"Batch created. The scanner is not ready, so nothing was scanned. Press Scan when it is."` No flag is stored, so nothing can fire later.

- [ ] **Step 1: Write failing controller tests** (recording fake scanner, barriers for races)

Ready: exactly one scan, tray 1 in the new batch.
NOT_READY, ERROR, INTERRUPTED, NOT_CONNECTED, BUSY, UNKNOWN: batch open, no scan, banner; later READY and ticks: still none.
An earlier READY followed by the new session's NOT_READY: none; the reverse order: judged by the first answer after the mark.
Status gated past the deadline, then READY: no scan.
Close during the wait: none. Close and reopen of the same folder between reservation and the runner: none. Close during create: none.
Owner presses Scan during the wait: exactly one scan. Eject and Load during the wait are refused as for any batch change.
Failed create (folder already holding a manifest; auto export into a folder inside the batch): no scan, and a following plain create sends none.
No load or eject call with auto eject off; with auto eject on, the same eject as an ordinary scan.
`base` with `infrared=False, mode="negative", grain_strength=0.7` and form dpi 600: all four in the manifest. Default `scan_when_ready` is false.
`close_batch` returns `False` while a holder move is reserved, `True` otherwise.

- [ ] **Step 2: Write failing Qt tests**

Button visible; the fresh form (batch with album, box 4, section "c", dpi 600, rotation 90, slot 2 turned 90 and mirrored, export folder E, PNG, keep raw, **preferences deliberately different**): cleared and kept fields as above, collection focused.
Name follows collection ("Maine", "Maine 2"), stops after the owner edits it.
Create keeps: custom dpi 2400, a slot 5 entry, a slot rotation equal to the batch rotation, hidden defaults, export preferences different from the batch. Editing slot 2 keeps slot 5.
Button "Scan" when ready and a click creates then scans; "Create batch" when not ready, and no scan even if the scanner becomes ready on the form.
Old batch on disk and in recents; the new one becomes last writable.
Cancel reopens the old batch; from a read-only batch it stays read-only, with the other writer's lock held and released; a plain Close afterwards shows the normal prefill and "Create batch".
Refusal: controller refuses while the state still says not busy: batch stays open, a later plain Close gives the normal prefill.
Switch and Cancel send no holder commands. Plain new batch never scans.

- [ ] **Step 3: Run and confirm failure.**
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run** the full non-Qt suite, then the full Qt suite; expect PASS.
- [ ] **Step 6: Commit** `feat: Switch collection closes the batch and opens a fresh-collection form`

---

## Finish

- [ ] Full suites: `/usr/bin/python3 -m pytest -q`, then `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m pytest -m qt -q`; `ruff check` and `ruff format --check`.
- [ ] `wc -l` on every touched file; those under 800 stay under 800.
- [ ] README or user docs that describe Enter, the start page or tray selection are updated.
- [ ] Independent review of the branch diff, the repository's pre-PR check, then one PR with a test plan. Hardware note: "no new driver commands; reopen and switch go through the existing open path; the switch form's Scan uses the existing scan path".

## Open points (designer's calls the owner may revisit)

- Demo mode (`--fake`) does not reopen at start.
- After Finish box and then Close, the proposed box is the new, still empty box plus one (after Finish box from 3 the proposal is 5).
- The first tray of a new batch or box is shown while still scanning, because nothing else is shown.
- Browsing the sheet by scrolling alone, with nothing selected, does not block following.
- Clicking a tray selects its slides, so the view stays there until the selection is cleared (Escape).
- The parent folder is not prefilled if the last batch itself was moved or deleted.
- Switch collection clears notes, description and date along with the fields the owner named.
- The switch form's button label reflects readiness at the moment of switching.
- Switch collection can be pressed during a scan, as Close batch can.
