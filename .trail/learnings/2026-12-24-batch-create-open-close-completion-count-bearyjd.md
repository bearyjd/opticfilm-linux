---
title: "Batch create/open/close completion count cannot run ahead, so reviews flagging its callback order are false alarms"
author: Bearyjd
date: 2026-12-24
branch: feat/few-click-stage1
id: l-8f65b3c0
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/lifecycle_commands.py
  - src/opticfilm_linux/app/controller.py
  - src/opticfilm_linux/app/qt/switch_bridge.py
  - src/opticfilm_linux/app/qml/StartPage.qml
---

## Decided
On 2026-12-24 a Codex rerun on the few-click stage 1 branch flagged that batch create/open/close completion callbacks are registered after the state lock is released, and could count out of order. This was checked and rejected; no change. The batch-change jobs run on a single-worker pool, in ticket order, and every caller is a bridge slot on the interface thread. If ticket k has finished, so have all tickets before it. A callback registered late can only make the count lag for a moment, never run ahead, so "finished >= ticket" never fires early.

The same rerun flagged that a late folder prefill could undo a folder the user had cleared. Also rejected: the new-batch form has no way to clear a chosen folder, and the prefill only fills an empty one.

## Watch out
If batch create/open/close jobs ever move to a pool with more than one worker, or are called from a worker thread, the count stops meaning "tickets 1..k finished". Re-examine it then.
Codex reviews of a branch work non-interactively with `codex review --base origin/main` and took about a minute here. The earlier three timeouts were service errors.

In the code:
- src/opticfilm_linux/app/lifecycle_commands.py `_run_lifecycle` / `_lifecycle_finished`
- src/opticfilm_linux/app/controller.py `self._command = ThreadPoolExecutor(max_workers=1)`
- src/opticfilm_linux/app/qt/switch_bridge.py `state.lifecycle_finished >= ticket`
- src/opticfilm_linux/app/qml/StartPage.qml `onPrefillParentChanged`
