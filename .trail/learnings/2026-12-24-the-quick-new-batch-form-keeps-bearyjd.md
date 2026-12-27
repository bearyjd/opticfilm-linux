---
title: The quick new-batch form keeps working scans out of the library and never uses an existing collection folder unasked
author: Bearyjd
date: 2026-12-24
branch: feat/collection-folder
id: l-bd64051e
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/qml/StartPage.qml
  - src/opticfilm_linux/app/qt/start_bridge.py
---

## Decided
- With a remembered base directory, JPEGs go straight into <base>/<folder>; the batch (raw scans, batch.json) goes to a separate remembered place, default <base>-working-scans/<folder>. Working scans inside the base directory (or the base inside them) are refused. Whether to put them inside the collection folder instead is an open owner question, kept to one switch.
- An existing <base>/<folder> needs "Use this folder" ticked for that exact base directory and name; Create is also held while the disk check is still running ("Checking the folder…"), so a fast click can't merge into an existing folder.
- Folder names are derived deterministically (date first, topics joined by "+", words by "-"); a name the owner typed is kept exactly. Names are NFC-normalised for the folders and the existence check only.

## Tried and ruled out
- Keying the confirmation on the name alone: changing the base directory kept the tick and merged into a same-named folder elsewhere.
- `plan: quick ? bridge.planBatch(...) : ({})` in StartPage.qml: labels bound to undefined keys log "Unable to assign [undefined]" and ~140 Qt tests that assert no QML warnings fail. planBatch always returns a full map instead.

## Watch out
- `pytest -m "not qt"` replaces the project's addopts marker filter and runs the hardware and qt_matrix tests too; run plain `pytest` (as CI does) for the non-Qt suite.

In the code: src/opticfilm_linux/app/quick_batch.py (WORK_INSIDE_COLLECTION, plan_batch, collection_folder_note), app/qt/quick_bridge.py (CHECKING), batch/folder_name.py, StartPage.qml (folderKey, confirmedFolder), tests/qt/test_quick_form.py.
