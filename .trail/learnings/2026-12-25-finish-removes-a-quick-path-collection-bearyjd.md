---
title: "Finish removes a quick-path collection's whole working-scans folder, keeping one hidden copy of the batch file"
author: Bearyjd
date: 2026-12-25
branch: fix/finish-unlooked-by-slide
id: l-c020d8ae
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/batch/finish.py
  - src/opticfilm_linux/app/finish_commands.py
  - src/opticfilm_linux/app/finish_text.py
---

## Decided
- Owner, 2026-12-25: only the pictures should remain after Finish. A batch counts as a collection's subfolder batch only when work_area is set, its folder is named working-scans and its parent is the export folder (plus the collection with box folders): working_folder.collection_folder. Batches in the old ~/.local/share work area and two-folder batches are finished exactly as before (batch.json kept).
- After the owner's go removes the raw scans with every existing safeguard, and only if nothing was kept, the app queues a lifecycle job that closes the batch (only if it is still the open one) and calls working_folder.remove: it takes the writer lock, checks finished / no keep raw / every tray raw_removed / nothing the app did not make (any link, sweep-*, unused-sweep-*, unknown file) / every export read back against its SHA-256, then writes <collection>/.opticfilm-batch.json (a byte copy of the finished batch.json, fsynced), removes trays/, the markers and lock, batch.json last, then the empty folder. The removed batch is forgotten from recent and last-writable prefs.
- Kept folders are said in a banner with the reason; reopening offers Finish again (finish.sweeps_left includes working_folder.folder_left).

## Tried and ruled out
- Removing the folder from the jobs worker inside the finish go: _detach waits for the jobs worker (_stop_jobs), so it would deadlock; it runs on the command worker via _run_lifecycle instead (tickets stay in queue order: submitted under the lock).
- Renaming the folder to a hidden name before removing it: a crash would leave a hidden folder nothing ever cleans; batch.json-last leaves an openable finished batch instead, or at worst an empty folder.
- Removing set-aside unused-sweep-N folders with the rest: that is an open owner question from #183; they keep the folder, named.

## Watch out
- The hidden record is written but read by nothing yet; it keeps labels, settings and export checksums for a later verify or read-only view.
