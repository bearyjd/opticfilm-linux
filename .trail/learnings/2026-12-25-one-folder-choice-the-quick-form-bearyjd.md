---
title: "One folder choice: the quick form puts working scans in the collection folder's working-scans subfolder"
author: Bearyjd
date: 2026-12-25
branch: feat/collection-folder-form
id: l-be2f0763
scope: repo
status: active
replaces: l-bd64051e
src: agent
touches:
  - src/opticfilm_linux/app/quick_batch.py
  - src/opticfilm_linux/app/qt/quick_bridge.py
  - src/opticfilm_linux/app/lifecycle_commands.py
  - src/opticfilm_linux/app/qml/StartPage.qml
---

## Decided
- Owner, 2026-12-25: "export should be in the main folder. the rest of the data should just exist during the scan. do it all in a sub-folder and then clean it up". The quick form asks for one folder: JPEGs go in <base>/<folder>/, the batch (raw sweeps, previews, batch.json) in <base>/<folder>/working-scans/ (quick_batch.WORK_SUBFOLDER). The separate remembered working-scans place and its 'Working scans in' row are gone; the old pref quick/work_folder is read by nothing.
- One unfinished batch per collection folder: a working-scans/batch.json already there blocks Create (place_problem) and says to open that batch. A link or file named working-scans blocks too.
- The place checks (lost at restart by file system, writable) now judge the collection folder; the inside-library check went with the separate place.
- The folder note's picture count (quick_batch._count) skips the collection folder's own working-scans (only at its top level), so previews never count as the owner's pictures.
- Photo managers: .nomedia (GNOME LocalSearch, Nextcloud Memories) and .ppignore '*' (PhotoPrism) are written into working-scans at create, before any preview. digiKam and Immich honour no marker; they need 'working-scans' in Ignored directories / '**/working-scans/**' in exclusion patterns.

## Tried and ruled out
- A hidden subfolder name (.working-scans) would be skipped by most photo managers by default, but the owner asked for a plain name and a hidden folder of gigabytes is surprising; kept visible with markers.
- Renaming previews to a format the app cannot read: not done, the app reads them.

## Watch out
- export.py and batch_rules refuse an export folder inside the batch folder; the batch inside its export folder is allowed, which this layout relies on (tests/test_app_quick_create.py exports into it).
- The form's name-taken check (checkBatchName) still looks at <collection>/<folder>; harmless, place_problem is the real check for the subfolder.
