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
---

## Decided
Finish box / Next section pressed during a scan, enhancement or export is queued (controller field `_queued_layout`, in memory only) and written by the next new-holder scan job, just before `runner.scan_tray` makes the tray. The scan press takes it under the lock (like the skipped openings), so Cancel works only until that press. A second press replaces the queued change instead of stacking, so a double press never skips a box.

`advance_section(..., for_next_holder=True)` lets the section close while earlier trays are SCANNED or ENHANCING. This is safe because every tray stores its own `TrayLocation` at creation, and export, provenance and enhancement read that location, never `manifest.box`/`section`. SCANNING trays and re-scans not yet back (`before_rescan`) still refuse it. The cost is the existing closed-section rule: an earlier holder whose repair then fails can no longer be re-scanned. That was already true for any tray once Finish box ran.

The queued apply deliberately keeps the selection (the owner is labelling the previous holder), unlike an immediate Finish box, which clears it. It only bumps `_section_revision` so a refresh read before the change is not published.

## Watch out
The apply runs before `sequenced_job`'s try block on purpose: a failed write starts no scan and must not mark the holder latch UNKNOWN. On failure the change is shown as queued again. If the write succeeds but the scan then fails (scanner not ready), the new box stays current. It is already shown in the header.
