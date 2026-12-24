# Label while scanning (few-click item 7) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** proposal for the owner's review. Nothing here is built. The questions under "Questions for the owner" change Tasks 2 to 4; do not start those tasks before they are answered.

**Goal:** While the next holder scans, the owner labels the holders already scanned, and the holder being scanned too, without waiting and without the next scan interrupting them. In the owner's words: "something that let me put labels on the previously scanned slides as we are scanning vs the windows workflow where i have to wait until all scanning is complete to starting editing, and tagging". A label usually applies to one holder, "but not always".

**Architecture:** Most of this exists already. Labels are the description and date overrides (`MetaOverride`) at slide, tray and batch level (`batch/metadata.py` `resolve`: slide beats tray beats batch). Every write to a batch goes through `BatchStore.update` under one lock, against the one in-memory manifest, with an atomic, fsynced write (`batch/store.py:155`, `:230`). The scan, enhance and rescan code already keeps the owner's labels: `_merge_slide` re-reads the current slide under the lock, `_restart_rescan` keeps `meta` per opening and ignores a label edit made meanwhile, and `mark_skipped` keeps the label of an opening that is not scanned. The work is:
1. prove all of that with tests at the moments a scan writes (Task 1, no dependency);
2. when nothing is selected, point the label box at the tray on screen, including one still scanning, instead of the whole batch (Task 2);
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
| File sizes on the branch: `controller.py` 771, `MainPage.qml` 763, `state.py` 711, `qt/bridge.py` 704 | All tasks: new code goes in new files | |

**Task 1 can start now from `main`.** Tasks 2, 3 and 4 wait for #171 to merge. If #171 changes before it merges, re-check this table first. If #171 is dropped, Task 2 needs its own "shown tray" rule and editing hold, and this plan must be revised; do not copy #171's code piecemeal.

## Global Constraints

- No new scanner or driver command, no holder movement change, no timeout lengthened and no guard loosened. Labelling never starts, stops or delays a scan.
- Enter in any label field saves the label. It never scans, loads or ejects, also when Scan is the main button (owner, design item 7: "Enter in the box saves the label; it never starts a scan").
- A label never moves to another tray or slide by itself. It belongs to the tray or slide that was shown when the owner started typing (the strip's recorded `target`), even if the view or selection changes before the field is applied.
- The owner's labels are never lost to a scan, enhance, rescan, failure, cancel, skip, export or crash recovery. Text typed and not yet applied is the only thing a crash may lose (see Question 6).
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
| A skipped opening | Through the tray | Not offered | It never delivers a file (`NO_DELIVERY`). Its stored label is kept for a later rescan that scans it (`batch/skipped.py` `_skipped_record`). |

## How labels stay on the right slide

- **Scan fails or is cancelled:** `_fail` changes only `stage` and `error` (`batch/runner.py:568`). Tray and slide labels stay. The tray shows as failed with its label.
- **Crash during a scan:** at the next open, `recover_interrupted` turns SCANNING into FAILED "interrupted" and ENHANCING into SCANNED (`batch/store.py:209`, `:323`). Labels saved before the crash are in the manifest, because every save is an atomic, fsynced write.
- **Re-scan:** `_restart_rescan` builds new slide records with `position`, `exports` and `meta` only, and keeps the tray's `meta` (`batch/runner.py:67`). Labels stay with the holder opening, not with the picture (see Question 4). A label edit between the rescan check and the restart does not refuse the rescan (`without_meta`, test `test_meta_edit_between_rescan_check_and_restart_does_not_refuse`).
- **Skipped opening:** keeps its label (`test_rescan_keeps_slide_meta_also_of_a_skipped_opening`). A later rescan that scans it again shows that label.
- **The owner abandons a failed tray and scans a fresh one:** the fresh tray is a new tray with a new location; the label stays on the failed tray (see Question 3).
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
- Nothing selected and a tray on screen (`Controller._selected` from #171's follow, or the tray the owner scrolled to and clicked last): the strip's scope is that tray, written with `set_tray_meta`. Today it is the whole batch.
- One or more slides selected: those slides, as today. Several trays selected: those trays, with the existing bulk edit, as today.
- The whole batch stays one choice away: the "Apply to" box ("Entire batch") and the existing batch shortcut (`MetadataStrip.focusBatch`).
- A tray still scanning can be labelled (Question 2). Its slides inherit the label as they appear.
- The target is recorded when the owner starts typing (existing `target`), never re-read at apply.

**Files:**
- Create: `src/opticfilm_linux/app/label_target.py`: `label_scope(manifest, selection, shown_tray) -> LabelScope` (pure function: scope kind, tray number, keys, a plain caption such as "Tray 7 (scanning)").
- Modify: `src/opticfilm_linux/app/state.py` `_meta_fields` / `selectionSummary`: use `label_scope`; publish the caption. Keep the change a few lines.
- Modify: `src/opticfilm_linux/app/qml/MetadataStrip.qml`: tray scope when nothing is selected and a tray is shown; heading shows the caption; `onAccepted` applies and returns focus to the field (no scan). If the file would pass 800 lines, move the tray box to `qml/LabelBox.qml`.
- Test: `tests/test_label_target.py` (new), `tests/qt/test_label_while_scanning.py` (new).

- [ ] **Step 1: Write failing tests**
  - Pure: nothing selected and tray 3 shown gives tray 3; slides selected gives slides; trays selected gives trays; no tray shown gives batch; a SCANNING tray shown gives that tray with caption "(scanning)".
  - Qt, gated fake scanner: tray 1 ready and shown, tray 2 scanning: type "Maine 1974", Enter: tray 1 has the label, tray 2 has none, no scan call, focus stays in the field.
  - Enter with Scan as the main button and focus in the box: saves, no scan. A second Enter within the double-click interval after the field closes: no scan (#171 guard). Held Enter: one save, no scan.
  - Tray 2 becomes ready while the owner types for tray 1: view does not move (#171 hold); Enter saves to tray 1.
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

### Task 3: Propose a date from the label (PR 3; after Task 2 and Question 5)

Spec item 7, designer's call: "the box reuses the existing suggestion helper, so a label such as a month, year and place can fill date and description, shown before it is saved."

**Files:**
- Modify: `src/opticfilm_linux/app/qt/selection.py`: slot `guessLabel(text) -> QVariantMap`, a pure call of `batch.guess.guess_batch` (as `StartBridge.guessBatch` does), on the Qt thread with no file access.
- Modify: the label box (Task 2's file): under the field, a line "Date: July 1974" with the alternatives, updated as the owner types; the date is saved only as Question 5 decides.
- Test: `tests/qt/test_label_suggestion.py` (new); `tests/test_batch_guess.py` unchanged.

- [ ] **Step 1: Write failing tests**: "Maine July 1974" proposes `1974-07`; text with no date proposes nothing and saves only the description; an alternative picked before Enter is the one saved; a tray with its own date keeps it unless the owner picks the proposal; a refused date shows the existing refusal text and saves nothing; undo restores both fields in one step.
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
- Modify: the close, switch-collection and quit paths in `qml/MainPage.qml` / `qml/Main.qml`: apply the field's unapplied text to its recorded target before the batch closes (as edits are flushed today before `switchCollection`), or ask, as Question 6 decides.
- Test: `tests/qt/test_label_visibility.py` (new).

- [ ] **Step 1: Write failing tests**: queue rows show labels for REVIEW, SCANNING and FAILED trays; the saved note names the right tray; typed text then Close batch: the label is on its tray after reopen; typed text then quit: the same; typed text then Switch collection: saved to the old batch, never the new one; a crash (process killed in a subprocess test) with typed text: earlier saved labels intact after reopen and recovery.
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

1. **With nothing selected, should the label box edit the tray on screen instead of the whole batch?** Today, with nothing selected, it edits the batch ("hands-free scanning"). The design says the shown holder has one box. *Recommendation: the tray on screen; "Entire batch" stays in the Apply to box and on its shortcut.*
2. **Can you label the holder that is still scanning, before any picture appears?** You know what is in the holder before its pictures appear. *Recommendation: yes, tray label only; one slide's label waits for its picture.*
3. **If a scan fails and you scan the slides again as a fresh tray instead of re-scanning, should the label carry over?** *Recommendation: no automatic carry-over. The label stays on the failed tray, and the fresh tray's box offers it as a suggestion you accept with Enter.*
4. **After a re-scan, labels stay with the holder opening (slot 1 keeps slot 1's label), even if you re-seated the slides in another order. Is that right?** *Recommendation: yes, and the re-scan dialog says so.*
5. **When the helper finds a date in the label, should Enter save it too?** *Recommendation: Enter saves the label as the description, and the proposed date only when the tray has no date of its own; the proposal is always visible before Enter, and one undo removes both.*
6. **Text you have typed but not saved: save it automatically at Close, Switch collection and quit, or ask?** After a crash, unsaved text is lost either way; everything saved is kept. *Recommendation: save automatically to the tray it was typed for; no save on every keystroke.*

## Not in this plan

- Re-scanning one slide (roadmap item 4).
- Writing standard caption and date fields to exported files (roadmap item 5: approved by the owner as an opt-in export, off by default).
- Any change to what heirloom reads or writes.
