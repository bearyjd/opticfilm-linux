---
title: "Finish box queued for the next holder: why the section may close while earlier holders are repaired"
author: Bearyjd
date: 2026-12-25
branch: feat/queue-finish-box
id: l-833733bb
scope: repo
status: active
src: agent
touches:
  - "src/opticfilm_linux/batch/layout.py#advance_section"
  - "src/opticfilm_linux/app/holder.py#_submit_reserved_scan"
  - "src/opticfilm_linux/app/queued_layout.py#_queue_layout"
  - "src/opticfilm_linux/batch/model.py#BatchManifest"
---

## Decided
Finish box / Next section pressed during a scan, enhancement or export is queued (controller field `_queued_layout`, also kept in batch.json as `queued_layout`: "box" or "section") and written by the next new-holder scan job, just before `runner.scan_tray` makes the tray. The scan press takes it under the lock (like the skipped openings), so Cancel works only until that press. A second press replaces the queued change instead of stacking, so a double press never skips a box.

`advance_section(..., for_next_holder=True)` lets the section close while earlier trays are SCANNED or ENHANCING. This is safe because every tray stores its own `TrayLocation` at creation, and export, provenance and enhancement read that location, never `manifest.box`/`section`. SCANNING trays and re-scans not yet back (`before_rescan`) still refuse it. The cost is the existing closed-section rule: an earlier holder whose repair then fails can no longer be re-scanned. That was already true for any tray once Finish box ran.

The queued apply deliberately keeps the selection (the owner is labelling the previous holder), unlike an immediate Finish box, which clears it. It only bumps `_section_revision` so a refresh read before the change is not published.

Kept in the batch file (review of #189): a queue held only in memory was lost on quit or close, and the next holder was then filed in the old box without a word. The press writes the field on the command writer (never dropped on quit; a failed write is a banner at once, saying closing would lose it), Cancel clears it, and `advance_section` clears it in the same write that changes the place. Opening the batch reads it back and shows "Next holder → Box 2" with Cancel. The field is written only while a change is queued, so older files load unchanged and an older app ignores it (but drops it if it writes the file). The CLI scan ignores it.

A press is checked against `_queue_place`, the place the batch file is at (set on attach and in `_commit_layout`), not the header, which can still show the old section after a queued change was written. While a scan press has taken a change that is not written yet (`_layout_in_flight`) a press is refused ("Wait for the section change to finish"): the next place is not known. A change that still cannot be placed shows as "next box"/"next section" so its Cancel never hides. Load & scan checks the queued change (`section_change_refusal`, on the last refreshed manifest at `_queue_place`) before the holder moves; the scan job still checks again after the load.

## Tried and ruled out
Reading `store.snapshot()` in `finish_box` to validate the press: it waits for the store lock while a manifest write is in progress, and tests/test_app_sections.py::test_transition_write_keeps_ui_responsive caught the window freezing. The controller-side `_queue_place` needs no storage.

## Watch out
The apply runs before `sequenced_job`'s try block on purpose: a failed write starts no scan and must not mark the holder latch UNKNOWN. On failure the change is shown as queued again. If the write succeeds but the scan then fails (scanner not ready), the new box stays current. It is already shown in the header.
