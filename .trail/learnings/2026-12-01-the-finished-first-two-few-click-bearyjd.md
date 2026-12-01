---
title: The finished first two few-click tasks ship as their own pull request while the rest of the stage stays in draft
author: Bearyjd
date: 2026-12-01
branch: feat/few-click-1-2
cost: { minutes: 65, tokens: 85173 }
id: l-6089c9d5
scope: repo
status: active
src: agent
touches:
  - docs/superpowers/plans/2026-11-28-few-click-scanning-stage1.md
  - src/opticfilm_linux/app/controller.py
  - src/opticfilm_linux/app/qt/bridge.py
  - src/opticfilm_linux/app/holder.py
  - src/opticfilm_linux/app/status.py
  - src/opticfilm_linux/app/lifecycle_commands.py
  - src/opticfilm_linux/app/prefs.py
  - src/opticfilm_linux/app/qt/app.py
  - src/opticfilm_linux/app/qt/start_bridge.py
  - src/opticfilm_linux/batch/store.py
---

## Decided
On 2026-11-30 the owner chose to open a separate pull request for the two done and reviewed tasks of few-click scanning stage 1, review it adversarially and merge it on green CI, with a second session taking those tasks over. The draft stage pull request keeps the remaining tasks. The pending CI action update was chosen for the same treatment.
A manual Eject or Load next holder re-reads the poller's latest answer under the controller lock and refuses only FAULT_STATUSES (interrupted, error, not connected). The shown buttons can be older than that answer, for example after Finish box, which publishes no refresh. It reads through StatusPoller.peek(), which takes no lock, because the poller's report path holds its own lock and then takes the controller lock; calling current() or snapshot() under the controller lock would invert that order.
The app reopens the last batch for writing at start only when the resolved folder still has the on-disk identity (device and inode) saved in the app's settings after the last writable open; otherwise the owner opens it by hand. The store resolves the folder before taking the writer lock and keeps using that path. After a scanner fault, manual holder moves are refused until a ready or not-ready answer arrives; busy and unknown never clear it.

## Tried and ruled out
Offered and not picked: adding the third task after its one open layout fix, and opening a pull request for the older unpushed commit that skips openings past a section's end. The owner gave no reason.
Refusing every status outside BUTTON_STATUSES, busy included: two tests in tests/test_app_scan_openings.py failed, because a status request made during the app's own eject answers busy and that answer is still cached when the next Load next holder click arrives. The driver's hardware lock already keeps two movements apart.
Resolving a folder link after the batch was attached: it could be retargeted between lock and attach. Refusing only on the latest status reading: a busy answer hid a fault that still needed a power cycle. A unique id in the batch file: no existing field identifies a batch, and the owner had not approved changing their batch files.

## Watch out
An earlier handoff said not to merge the stage until every task and the branch review were done; this split covers only the finished part. Once it merges, the stage branch needs main merged in before more work.
In the code: `docs/superpowers/plans/2026-11-28-few-click-scanning-stage1.md`, `src/opticfilm_linux/app/controller.py`, `src/opticfilm_linux/app/qt/bridge.py`; branches feat/few-click-1-2 (PR #172) and feat/few-click-stage1 (PR #171); PR #169; unpushed branch feat/skip-openings-past-section-end.
Automatic eject does not run this check: it fires right after a scan, when the last answer can still be busy.
Each narrow patch of a review finding here produced a new blocking finding; changing the approach ended it. A folder swapped in the instant between the identity check and the lock, or a reused inode, is not covered. A restored backup will not reopen by itself.
In the code: `src/opticfilm_linux/batch/store.py` (open, check_identity), `src/opticfilm_linux/app/prefs.py` (last_writable_record), `src/opticfilm_linux/app/holder.py`, `src/opticfilm_linux/app/controller.py`.
