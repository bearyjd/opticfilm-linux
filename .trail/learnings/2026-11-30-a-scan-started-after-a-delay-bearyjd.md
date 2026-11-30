---
title: "A scan started after a delay must be tied to the session the click meant, and the screen must remember what really opened"
author: Bearyjd
date: 2026-11-30
branch: feat/few-click-stage1
cost: { minutes: 21, tokens: 429920 }
id: l-1aa3993f
scope: repo
status: active
src: agent
touches:
  - docs/superpowers/plans/2026-11-28-few-click-scanning-stage1.md
  - docs/superpowers/plans/2026-11-29-per-holder-timeline.md
  - src/opticfilm_linux/app/qml/StartPage.qml
---

## Decided
A scan that waits for the scanner before starting is bound to the exact batch session its click created, waits for an answer that session asked for, and reserves the scan in one locked step. The window remembers batches from what the controller says is attached, not from the last open request.

## Tried and ruled out
An independent plan review rejected the first draft: matching on the batch folder lets a close and reopen run an old click; "the status poller is idle" is not proof of a fresh answer; remembering the last requested folder records a batch that never opened when two requests cross.

## Watch out
The existing writer guard compares folders only. Driver logs and timing sidecars are pruned after about ten holders, so long sessions cannot be reconstructed from them; each tray's scan evidence in the manifest keeps the per-opening times.

In the code: controller writer guard and the load-and-scan handover in the app package; _prune_logs and KEEP_LOGS in the driver adapter; ScanEvidence diagnostics; plans under docs/superpowers/plans (2026-11-28 stage 1, 2026-11-29 timeline).
