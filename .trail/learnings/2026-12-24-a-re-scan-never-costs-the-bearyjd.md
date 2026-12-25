---
title: "A re-scan never costs the earlier scan: raw stays until the owner approves the new one"
author: Bearyjd
date: 2026-12-24
branch: feat/rescan-exported-tray
id: l-afe060dd
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/batch/layout.py
  - src/opticfilm_linux/batch/rescan.py
  - src/opticfilm_linux/batch/runner.py
  - tests/test_rescan_keeps_the_old_scan.py
---

## Decided
- Raw scans of a re-scanned tray are deleted only after the owner approves that very sweep. Verifying the new export proves only that it was written, not that the pictures are right (a wrong holder scans and verifies perfectly).
- A failed or interrupted re-scan returns to the earlier scan by itself, with settings, choices and export marks.
- If the earlier raw was already removed, the newly saved raw stays with the tray even when processing fails: it is the only raw there is.

## Tried and ruled out
- Marking the tray "held" after a re-scan: releasing another tray, or reopening the batch, picks held trays up again and deletes them.
- Deciding "is this a re-scan" from sweep folders on disk alone: a freed tray has none, so its only new scan was deleted without approval.

## Watch out
- Batch orientation and film mode must not change while a re-scan is under way: the earlier export marks would then vouch for JPEGs in the old orientation.
- Safe leftovers, on purpose: after a failed re-scan an empty frame may need confirming again, and a failed re-scan of a freed tray withdraws the first-tray release.

In the code: `batch/rescan.py`, `TrayRecord.base_sweep`, `TrayRecord.before_rescan`, `approved_sweep` in `batch/export.py`.
