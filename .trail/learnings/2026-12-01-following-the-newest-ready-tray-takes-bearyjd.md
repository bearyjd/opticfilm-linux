---
title: "Following the newest ready tray takes effect when the screen refreshes, and a short late window is accepted"
author: Bearyjd
date: 2026-12-01
branch: feat/few-click-stage1
cost: { minutes: 1, tokens: 1574 }
id: l-5db5169e
scope: repo
status: active
src: agent
---

## Decided
The automatic switch to a ready tray is only noted when the scan event arrives; the selected tray changes when a refresh publishes it, and it is dropped if the owner started typing, selected something or opened a dialog before then. Moving at event time failed review: a probe showed the view jump after the description field had focus.
A gap of about one poll tick (measured near half a second with the fake scanner) between publish and the window applying it is accepted by design: typing started there does not stop the switch. Only the queue highlight and sheet scroll move; a typed label cannot move to the new tray, because the metadata strip picks its target from scope and selection, never the shown tray.
In the code: _follow_ready_tray and _show_pending_follow (app/selection_commands.py), TICK_MS in app/qt/bridge.py, MetadataStrip.qml target logic. Commits 82852c8, 7ed6cff.

## Tried and ruled out
Following at event drain. Rolling back a published move in the controller (the bridge passing the applied follow revision on setEditing) was proposed and not built: extra state handling for a cosmetic effect.

## Watch out
If anything ever resolves an action target from the shown tray, the late window stops being harmless and needs closing first.
