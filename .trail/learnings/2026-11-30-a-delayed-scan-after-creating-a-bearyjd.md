---
title: "A delayed scan after creating a batch is a one-shot token on the interface thread, not a background waiter"
author: Bearyjd
date: 2026-11-30
branch: feat/few-click-stage1
cost: { minutes: 93, tokens: 577594 }
id: l-0d3dd333
scope: repo
status: active
replaces: l-1aa3993f
src: agent
touches:
  - src/opticfilm_linux/app/qt/bridge.py
  - src/opticfilm_linux/app/controller.py
  - src/opticfilm_linux/scanner/driver.py
  - docs/superpowers/plans/2026-11-28-few-click-scanning-stage1.md
  - src/opticfilm_linux/app/qml/MainPage.qml
  - src/opticfilm_linux/app/qml/StartPage.qml
  - src/opticfilm_linux/app/qt/destination.py
  - src/opticfilm_linux/app/qt/form_checks.py
  - src/opticfilm_linux/app/qt/start_bridge.py
  - tests/qt/header_worker.py
---

## Decided
When creating a batch should also start a scan, the window keeps a single-use token and calls the ordinary scan action once the new batch says it can scan. Any other owner action drops the token first. The freshness check is then exactly the main Scan button's. The window remembers batches from what the controller says is attached, not from the last open request.
While a Finish box job rewrites the batch, the controller publishes no new window state, but still applies the scanner status to the holder latch. The tray selection is cleared in the same locked step that resumes publishing.

## Tried and ruled out
Waiting for the scanner on the command worker and reserving the scan there: two review rounds kept finding races against a queued Close, the ordinary Scan button, double clicks and cached status answers. Matching on the batch folder lets a close and reopen run an old click.
Clearing the selection before or after the store write only narrowed the window: a refresh reads the new section from the store before the selection changes. A test that checked call order passed with the bug present; a test that forces a refresh inside the window catches it.

## Watch out
Unbounded adversarial review rounds grew new machinery and new findings; a written threat model and a short definition of blocking ended it. Driver logs and timing sidecars are pruned after about ten holders; each tray's scan evidence in the manifest keeps the per-opening times.

In the code: `_apply` in `src/opticfilm_linux/app/qt/bridge.py`; `_run_writer` in `src/opticfilm_linux/app/controller.py` compares folders only; `_prune_logs` in `src/opticfilm_linux/scanner/driver.py`; `docs/superpowers/plans/2026-11-28-few-click-scanning-stage1.md`.
Skipping a whole refresh also skips the latch invalidation on scanner faults. A fault that starts and clears inside one store write can still be missed, as before. Run heavy test suites with TMPDIR on disk: /tmp ran out of inodes during this work.

In the code: `finish_box` in `src/opticfilm_linux/app/commands.py`; `_rebuild` and `_section_closing` in `src/opticfilm_linux/app/controller.py`; `tests/test_app_sections.py`.
