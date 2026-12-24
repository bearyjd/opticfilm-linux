# Label while scanning (few-click item 7) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** proposal for the owner's review. Task 1 is built (#177, merged). The questions under "Questions for the owner" change Tasks 2 to 4; do not start those tasks before they are answered.

**Goal:** While the next holder scans, the owner labels the holders already scanned, and the holder being scanned too, without waiting and without the next scan interrupting them. In the owner's words: "something that let me put labels on the previously scanned slides as we are scanning vs the windows workflow where i have to wait until all scanning is complete to starting editing, and tagging". A label usually applies to one holder, "but not always".

**Architecture:** Most of this exists already. Labels are the description and date overrides (`MetaOverride`) at slide, tray and batch level (`batch/metadata.py` `resolve`: slide beats tray beats batch). Every write to a batch goes through `BatchStore.update` under one lock, against the one in-memory manifest, with an atomic, fsynced write (`batch/store.py:155`, `:230`). The scan, enhance and rescan code already keeps the owner's labels: `_merge_slide` re-reads the current slide under the lock, `_restart_rescan` keeps `meta` per opening and ignores a label edit made meanwhile, and `mark_skipped` keeps the label of an opening that is not scanned. The work is:
1. prove all of that with tests at the moments a scan writes (Task 1, no dependency);
2. when nothing is selected, point the label box at the highlighted tray, including one still scanning, instead of the whole batch; make "Entire batch" an explicit mode; label several selected trays, also scanning ones (Task 2);
3. propose a date from the typed label with the existing suggestion helper (Task 3);
4. make it visible which tray a label went to, and save typed text before close and quit (Task 4).

**Tech Stack:** Python 3, PySide6/QML (Kirigami), pytest (`-m qt` for Qt tests), fake scanner (`opticfilm_linux.scanner.fake.FakeScanner`, `tests/controller_helpers.py`).

**Spec:** `docs/superpowers/specs/2026-11-28-few-click-scanning-design.md`, section "Stage 1: start ready", item 7. Roadmap item 3 in `docs/ROADMAP.md`.

## What this plan assumes from #171 (few-click stage 1, tasks 3 to 6; draft, not merged)

| From #171 | Used by | Where in #171 |
|---|---|---|
| The view follows the latest tray that is ready to label; `AppState.follow_revision` | Task 2: the "shown tray" the box labels | `Controller._on_stage`, `app/state.py` |
| `Controller.set_editing` / bridge `setEditing` and `MainPage.ownerEditing`: the view does not move while the owner types, has slides or trays selected, or has a dialog or menu open | Tasks 2 and 4: typing in the box holds the view | `app/selection_commands.py:19`, `qml/MainPage.qml` |
| Enter presses Scan only when no text field has focus; Enter is ignored for about 0.4 s after a field, dialog or menu closes; a held Enter does nothing more | Task 2: Enter in the label box saves and never scans | `qml/MainPage.qml` `handleTrayKey` |
| Enter in the strip saves, then hands the focus back to the page (`reviewFocusRequested`). A focused field stops the view following, and a follow move skipped meanwhile is not replayed | Task 2: Enter returns the focus to the page, never keeps it in the field | `qml/MetadataStrip.qml` `onAccepted`, `MainPage.ownerEditing` |
| A press on the primary button moves the focus to the page, so a field being typed in stores its text before a scan starts | Task 4: typed text before a scan | `qml/MainPage.qml` `primaryAction` |
| File sizes on the branch: `controller.py` 771, `MainPage.qml` 763, `state.py` 711, `qt/bridge.py` 704 | All tasks: new code goes in new files | |

**Task 1 is done** (#177, merged); its two missing tests moved to Task 2. Tasks 2, 3 and 4 wait for #171 to merge. If #171 changes before it merges, re-check this table first. If #171 is dropped, Task 2 needs its own "shown tray" rule and editing hold, and this plan must be revised; do not copy #171's code piecemeal.

## Global Constraints

- No new scanner or driver command, no holder movement change, no timeout lengthened and no guard loosened. Labelling never starts, stops or delays a scan.
- Enter in any label field saves the label. It never scans, loads or ejects, also when Scan is the main button (owner, design item 7: "Enter in the box saves the label; it never starts a scan").
- A label never moves to another tray or slide by itself. It belongs to the tray or slide that was shown when the owner started typing (the strip's recorded `target`), even if the view or selection changes before the field is applied.
- The owner's labels are never lost to a scan, enhance, rescan, failure, cancel, skip, export or crash recovery. Text typed and not yet applied is the only thing a crash may lose (see Question 4).
- Heirloom, the owner's separate organizer, owns standard caption and date fields in exported files; the owner approved writing them only as an opt-in export, off by default (roadmap item 5). This plan changes nothing in what is written to exported files or when. The existing automatic metadata update (`app/commands.py:398`, `batch/meta_sync.py`) carries saved labels to exported JPEGs, as today.
- No file system call is added to a QML property getter, a keystroke handler or the Qt thread.
- Files under 800 lines stay under 800. New logic goes in new modules (`app/label_target.py`, `qml/LabelBox.qml` or similar); new tests go in new files.
- TDD: write each test before its code. Qt tests: `QT_QPA_PLATFORM=offscreen <venv python> -m pytest -m qt ...`. One heavy test job at a time.
- Tests use only the fake scanner and fake driver. Never launch the app on the real scanner and never run `of135i`, `ofscan`, `scanimage` or `lsusb`.
- One PR per task, each branched from up-to-date `origin/main`, each green in CI before the next builds on it. Never commit to main. Stage files by name; `.trail/hook.cjs`, `tests/*.jpg` and `tests/mimi/` stay uncommitted. Run `trail check` before each push.
- Threat model as in stage 1: one owner on one machine doing ordinary things, including double clicks, overlapping actions and a second app window.

## What can be labelled before its image exists

| Moment | Tray label | One slide's label | Why |
|---|---|---|---|
| Tray SCANNING (new tray) | Yes (Task 2) | No | The tray record exists from the click (`BatchRunner.scan_tray`); slide records exist only for skipped openings until enhance merges each slide (`batch/enhance.py` `_merge_slide`). `review.edit_tray_meta` already allows any stage. |
| SCANNED / ENHANCING | Yes | Only slides already merged | `set_slides_meta` refuses keys that are not in the batch yet (`app/selection_commands.py:279`). That stays: no label for a picture the owner has not seen. |
| REVIEW / EXPORTED | Yes | Yes | As today. |
| FAILED, also interrupted | Yes | Slides it still has | The tray is still there; a rescan keeps the labels. |
| Re-scan running (the tray is back at SCANNING) | Yes | Accepted for every opening, including skipped ones | `_restart_rescan` keeps one slide record per opening with its `meta` and `exports` (`batch/runner.py:67`), so `set_slides_meta` finds the keys. The pictures on screen are not the new ones until each slide merges. Task 2's caption says "(re-scanning)", and a slide label belongs to the opening, not to a picture. A skipped opening keeps its record and label (`mark_skipped`). |
| A skipped opening | Through the tray | Not offered | It never delivers a file (`NO_DELIVERY`). Its stored label is kept for a later rescan that scans it (`batch/skipped.py` `_skipped_record`). |

## How labels stay on the right slide

- **Scan fails or is cancelled:** `_fail` changes only `stage` and `error` (`batch/runner.py:568`). Tray and slide labels stay. The tray shows as failed with its label.
- **Crash during a scan:** at the next open, `recover_interrupted` turns SCANNING into FAILED "interrupted" and ENHANCING into SCANNED (`batch/store.py:209`, `:323`). Labels saved before the crash are in the manifest, because every save is an atomic, fsynced write.
- **Re-scan:** `_restart_rescan` builds new slide records with `position`, `exports` and `meta` only, and keeps the tray's `meta` (`batch/runner.py:67`). Labels stay with the holder opening, not with the picture. A label edit between the rescan check and the restart does not refuse the rescan (`without_meta`, test `test_meta_edit_between_rescan_check_and_restart_does_not_refuse`).
- **Skipped opening:** keeps its label (`test_rescan_keeps_slide_meta_also_of_a_skipped_opening`). A later rescan that scans it again shows that label.
- **The owner abandons a failed tray and scans a fresh one:** the fresh tray is a new tray with a new location; the label stays on the failed tray.
- **Saving while the scan job writes the same batch:** each writer passes `BatchStore.update` a change function that runs under the store lock against the current manifest, so a label edit and a stage change cannot overwrite each other. `_merge_slide` uses the current slide record when there is one (`base = current or snapshot`), so a label set on a merged slide while later slides enhance survives. Task 1 proves this at each write the scan path makes, and audits every other writer for a stale snapshot written back whole.

## Review Focus

1. **A label lands on the wrong tray or slide** when the view follows a newly ready tray, the selection changes, a tray fails, or the batch is closed or switched while the owner types. Tasks 2 and 4.
2. **A label is lost** to a write the scan path makes at the same moment: tray created, sweep saved (`SCANNED`), enhance start, each slide merged, `REVIEW`, failure, rescan restart, auto export, raw cleanup, crash recovery. Task 1.
3. **Enter in the box starts a scan**, or the Enter that saved a label also presses Scan right after the field closes. Task 2.
4. **A proposed date is saved without the owner seeing it.** Task 3.

---

### Task 1: Prove labels survive every write a scan makes (PR 1; starts now, from `main`)

Spec item 7: "The existing code allows editing a holder once its pictures are ready, also while another is scanning; this has not been tried on a real run." This task tries it offline.

**Files:**
- Create: `tests/test_labels_during_scan.py` (runner and store level, gated fake scanner).
- Create: `tests/test_app_labels_during_scan.py` (controller level, `tests/controller_helpers.py`).
- Modify only if a test fails: the writer that drops the label. Each fix is a small change function that re-reads the current record under the lock, in its own commit with the failing test.

- [ ] **Step 1: Audit.** List every `store.update(...)`, `update_tray_if` and `update_tray` call in `src/opticfilm_linux/batch/` and `src/opticfilm_linux/app/`. For each, note whether its change function reads the tray or slide from the manifest it is given (safe), or writes back a record taken from an earlier `snapshot()` (can drop a label). Put the list in the PR description.
- [ ] **Step 2: Write failing tests** (gate the fake scanner and enhance step so the label edit lands at each point):
  - `test_tray_label_set_while_scanning_survives_to_review`: label tray 2 while its scan job is held; release; tray 2 reaches REVIEW with the label; every slide resolves to it (`resolve(...).description_level == "tray"`).
  - Parametrized over the write points (after tray create, after sweep saved, after enhance start, between two slide merges, after REVIEW): tray label and, where the slide exists, slide label survive.
  - `test_slide_label_set_between_merges_survives`: slide 1 labelled while slide 2 enhances; both labels present at REVIEW.
  - `test_label_survives_failed_scan`, `test_label_survives_cancelled_scan` (stop requested), `test_label_survives_crash_recovery` (store closed while SCANNING and while ENHANCING, reopened, `recover_interrupted`).
  - `test_rescan_keeps_tray_and_slide_labels_by_opening`, also with a different skip set.
  - `test_a_label_saved_while_tray_2_scans_reaches_tray_1_jpegs_after_that_scan`: tray 1 exported, automatic metadata update on; label tray 1 while tray 2 scans. The JPEGs are not touched while the scan runs (the update waits for scans by design, `app/commands.py` `_resume_metadata_update`), then all carry the label once tray 2 is done.
  - `test_label_edit_during_auto_export_and_cleanup` (extend the pattern of `tests/test_metadata_races.py`).
  - `test_label_edit_never_calls_the_scanner`: a recording scanner sees no call caused by any label edit.
  - Controller: `set_tray_meta` on a SCANNING tray is accepted; `set_slides_meta` on a not yet merged slide is refused with "Some of those slides are no longer in this batch" (today's text; Task 4 may reword it).
- [ ] **Step 3: Run and confirm** which fail. If none fail, the PR is tests only; say so.
- [ ] **Step 4: Fix** each real loss found in Step 1 or Step 2, smallest change first.
- [ ] **Step 5: Run** the new files with `tests/test_metadata_races.py tests/test_batch_metadata_edit.py tests/test_app_metadata_update.py tests/test_app_controller_lifecycle.py`; expect PASS.
- [ ] **Step 6: Commit** `test: labels survive every write a scan makes` (plus `fix:` commits if any).

**Acceptance:** every scan-path write point has a test with a label edit landing at it; the audit list is in the PR; no production change except fixes for failing tests; CI `test` and `qt` green.

---

### Task 2: The label box labels the tray on screen (PR 2; after #171 and Questions 1, 2)

Spec item 7: "The shown holder has one label box that applies to all its slides by default. Clicking one slide labels just that slide. Selecting several holders applies the same label to all of them."

**Rule.**
- **Tray on screen** means the highlighted tray: `Controller._selected`, published as `selectedTray`, which #171's follow and the owner's click set. Scrolling the sheet never changes it, so the label never follows the scroll position.
- Nothing selected and a highlighted tray: the scope is that tray, written with `set_tray_meta`. Today it is the whole batch.
- One or more slides selected: those slides, as today.
- **Trays scope:** one or more trays selected, in any stage. Every selected tray gets the label in one bulk edit and one undo step, including trays that are scanning or re-scanning. Today a ready tray and a scanning tray selected together label only the ready one, silently. A tray that cannot take the label (read-only batch, or a tray removed meanwhile) refuses the whole edit with the existing refusal text and names the tray; nothing is labelled silently in part.
- **Entire batch is an explicit mode**, not "an empty selection". The strip gets a `batchMode` flag, set by the "Apply to" box's "Entire batch", by its shortcut and by the "edit the next tray" link (`focusBatch`). Selecting a slide or tray, or Escape, clears it. `focusBatch()` no longer clears the selection and waits for a batch scope that never comes now that an empty selection means the highlighted tray. It sets `batchMode`, and `pendingBatchFocus` is removed. `test_the_next_tray_edit_link_focuses_the_batch_mode` stays as it is and must pass unchanged.
- **The heading always names what Enter will write.** The "Apply to" choice is not remembered past the edit it was made for: after a save, a change of highlighted tray or a change of selection, it returns to the default for the new target. So a remembered choice never silently overrides the tray named in the heading. The caption comes from `label_scope` and is the only source for both the heading and the write.
- A tray still scanning can be labelled (Question 2). Its slides inherit the label as they appear.
- The target is recorded when the owner starts typing (existing `target`), never re-read at apply.
- **Enter saves, then the focus goes back to the page,** exactly as in #171. The focus never stays in the field after Enter: a focused field stops the view following, and a follow move skipped meanwhile is not replayed, so the next label typed could overwrite the previous tray's.

**Files:**
- Create: `src/opticfilm_linux/app/label_target.py`: `label_scope(manifest, selection, highlighted_tray, batch_mode) -> LabelScope` (pure function: scope kind `batch` / `tray` / `trays` / `slides`, tray numbers, keys, a plain caption such as "Tray 7 (scanning)" or "Trays 6 and 7").
- Modify: `src/opticfilm_linux/app/state.py` `_meta_fields` / `selectionSummary`: use `label_scope`; publish the caption. Keep the change a few lines.
- Modify: `src/opticfilm_linux/app/selection_commands.py` and `src/opticfilm_linux/app/qt/selection.py`: the trays scope writes every selected tray in one bulk edit, whatever its stage.
- Modify: `src/opticfilm_linux/app/qml/MetadataStrip.qml`: tray scope when nothing is selected; `batchMode` replaces `pendingBatchFocus`; the heading shows the caption; `onAccepted` keeps today's apply-then-`reviewFocusRequested` (focus back to the page, no scan). If the file would pass 800 lines, move the tray box to `qml/LabelBox.qml`.
- Test: `tests/test_label_target.py` (new), `tests/qt/test_label_while_scanning.py` (new).

- [ ] **Step 1: Write failing tests**
  - Pure: nothing selected and tray 3 highlighted gives tray 3; slides selected gives slides; trays selected gives trays; no tray highlighted gives batch; `batch_mode` gives batch whatever is highlighted; a SCANNING tray highlighted gives that tray with caption "(scanning)", a re-scanning one "(re-scanning)"; a REVIEW tray and a SCANNING tray selected together give trays scope with both.
  - Qt, gated fake scanner: tray 1 ready and highlighted, tray 2 scanning: type "Maine 1974", Enter: tray 1 has the label, tray 2 has none, no scan call, **the focus is back on the page**, not in the field.
  - Qt: tray 1 ready and tray 2 scanning, both selected: type, Enter: both trays have the label, one undo step removes both.
  - Qt: the sheet scrolled to tray 5 while tray 2 is highlighted: the heading and the write both say tray 2.
  - Qt: "Entire batch" picked, then the follow highlights a new tray: the heading names the new tray and Enter writes to it, not to the batch.
  - `test_the_next_tray_edit_link_focuses_the_batch_mode` passes unchanged.
  - Carried over from Task 1 (#177 left them out): `test_label_edit_never_calls_the_scanner` with a scanner that records **every** call, status and eject included, not only scan and load requests; and `test_label_edit_during_auto_export_and_cleanup`.
  - Enter with Scan as the main button and focus in the box: saves, no scan. A second Enter within the double-click interval after the field closes: no scan (#171 guard). Held Enter: one save, no scan.
  - Tray 2 becomes ready while the owner types for tray 1: view does not move (#171 hold); Enter saves to tray 1; the follow then moves to tray 2, and the next label typed goes to tray 2, never over tray 1's.
  - Tray 2 fails while the owner types for it: Enter saves to tray 2; the failed tray shows the label.
  - Close batch or Switch collection while text is typed: covered in Task 4.
  - Label the scanning tray 2, then its scan finishes: each slide shows the label as inherited ("tray").
  - Click one slide of tray 1, type: only that slide changes; Escape clears the selection and the box returns to the tray.
  - Select trays 1 and 2, type: both trays get it, one undo step.
  - Read-only batch: box disabled, as today.
- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests with `tests/qt/test_metadata_strip.py tests/qt/test_metadata_strip_layout.py tests/qt/test_follow_ui.py tests/qt/test_tray_keys.py tests/test_app_selection_meta_state.py`; expect PASS. Existing tests that assume "nothing selected = batch" are updated here and listed in the commit body.
- [ ] **Step 5: Commit** `feat: the label box labels the tray on screen, also while it scans`

**Acceptance:** the tests above pass; no scanner call from any label action; Enter never scans from the box; files stay under 800 lines; CI green.

---

### Task 3: Propose a date from the label (PR 3; after Task 2 and Question 3)

Spec item 7, designer's call: "the box reuses the existing suggestion helper, so a label such as a month, year and place can fill date and description, shown before it is saved."

**Files:**
- Modify: `src/opticfilm_linux/app/qt/selection.py`: slot `guessLabel(text) -> QVariantMap`, a pure call of `batch.guess.guess_batch` (as `StartBridge.guessBatch` does), on the Qt thread with no file access.
- Modify: the label box (Task 2's file): under the field, a line "Date: July 1974" with the alternatives, updated as the owner types; the date is saved only as Question 3 decides.
- Modify: `src/opticfilm_linux/app/selection_commands.py` (a `apply_meta_edits` that takes the description and date together and pushes **one** undo entry) and `src/opticfilm_linux/app/qt/selection.py` (its slot). Today each field is its own `apply_meta_edit` and its own undo step, so "one undo removes both" needs this change.
- Test: `tests/qt/test_label_suggestion.py` (new); `tests/test_batch_guess.py` unchanged.

- [ ] **Step 1: Write failing tests**: "Maine July 1974" proposes `1974-07`; text with no date proposes nothing and saves only the description; an alternative picked before Enter is the one saved; a tray with its own date keeps it unless the owner picks the proposal; a tray that inherits a more exact batch date (`1974-07`) is not given a vaguer proposal (`1974`) by Enter, only offered it; a refused date shows the existing refusal text and saves nothing; undo restores both fields in one step.
- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** with `tests/qt/test_metadata_strip.py tests/test_batch_guess.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: propose a date from the label as it is typed`

**Acceptance:** nothing is saved that was not on screen when Enter was pressed; CI green.

---

### Task 4: See where labels went; keep typed text at close and quit (PR 4; after Task 2)

**Files:**
- Modify: `qml/TrayQueue.qml` and the sheet's tray header (`qml/SheetView.qml` or `qml/TrayPane.qml`): show each tray's own label, elided, also for scanning and failed trays.
- Modify: the label box: a "Saved to tray 7" note for 2 s after a save; a "Not saved yet" marker while the field holds unapplied text.
- Modify: the close, switch-collection and quit paths in `qml/MainPage.qml` / `qml/Main.qml`, **and the ErrorBanner's "Close batch" button** (`qml/ErrorBanner.qml`, `bannerCloseBatch`): apply the field's unapplied text to its recorded target before the batch closes (as edits are flushed today before `switchCollection`), or ask, as Question 4 decides.
- **Refused text at close:** text the batch refuses (an invalid date, or a target removed meanwhile) is not saved. The close goes ahead, because a refusal must never trap the owner in a batch, and the banner then says in plain words what was not saved and for which tray, for example "Not saved: the date 'summer 197' for tray 7 is not a date." Text in "Add to description" mode that was never confirmed with Enter is treated the same way: it is named in that message, not added silently.
- Test: `tests/qt/test_label_visibility.py` (new).

- [ ] **Step 1: Write failing tests**: queue rows show labels for REVIEW, SCANNING and FAILED trays; the saved note names the right tray; typed text then Close batch: the label is on its tray after reopen; typed text then quit: the same; typed text then Switch collection: saved to the old batch, never the new one; typed text then the ErrorBanner's Close batch: saved, as for Close batch; an invalid date typed, then Close batch: the batch closes and the banner names the text that was not saved; a crash (process killed in a subprocess test) with typed text: earlier saved labels intact after reopen and recovery.
- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** with `tests/qt/test_switch_collection.py tests/qt/test_contact_sheet_ui.py tests/qt/test_responsive.py`; expect PASS.
- [ ] **Step 5: Commit** `feat: show each tray's label and keep typed text at close`

**Acceptance:** the owner can see every tray's label without opening it; no typed text is lost at a normal close, switch or quit; CI green.

---

## Finish (each PR)

- [ ] The tests named in the task, then the full non-Qt suite (`uv run pytest --cov=opticfilm_linux --cov-fail-under=80`, output to a file), then the Qt suite for Tasks 2 to 4; `ruff check` and `ruff format --check`.
- [ ] `wc -l` on every touched file; those under 800 stay under 800.
- [ ] README or user docs that describe the label box are updated (Tasks 2 to 4).
- [ ] Independent review of the diff, `trail check`, PR with a test plan. Hardware note: "no new driver commands; labelling never calls the scanner".
- [ ] After Task 2 merges: one supervised tray run with the owner present to try labelling during a real scan. That run is the owner's call, and it scans only through the existing Scan button.

## Questions for the owner

Only the questions that change code are here. Each has a recommendation.

1. **With nothing selected, should the label box edit the highlighted tray instead of the whole batch?** Today it edits the batch. *Recommendation: the highlighted tray. "Entire batch" becomes an explicit choice in the Apply to box and on its shortcut.*
2. **Can you label the holder that is still scanning, before any picture appears?** *Recommendation: yes, tray label only; one slide's label waits for its picture.*
3. **When the helper finds a date in the label, should Enter save it too?** *Recommendation: Enter saves the label as the description and the proposed date only when the tray has no date of its own and the proposal is not vaguer than the date it inherits (a proposed `1974` never replaces an inherited `1974-07`). The proposal is always visible before Enter, and one undo removes both.*
4. **Text you have typed but not saved: save it automatically at Close, Switch collection and quit, or ask?** After a crash, unsaved text is lost either way; everything saved is kept. *Recommendation: save automatically to the tray it was typed for; text the batch refuses is named in the banner after the close.*

## Not in this plan

- Carrying a failed tray's label over to a fresh tray scanned instead of re-scanning. Today it stays on the failed tray; no task changes that.
- Telling the owner in the re-scan dialog that labels stay with the holder opening. Labels already stay by opening (`_restart_rescan`); a dialog line belongs with the re-scan work (#179).

- Re-scanning one slide (roadmap item 4).
- Writing standard caption and date fields to exported files (roadmap item 5: approved by the owner as an opt-in export, off by default).
- Any change to what heirloom reads or writes.
