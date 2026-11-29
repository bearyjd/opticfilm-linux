---
title: "Fewest clicks by default: load a holder when it is inserted, then wait for one Scan click"
author: Bearyjd
date: 2026-11-28
branch: docs/few-click-scanning-design
cost: { minutes: 19, tokens: 106798 }
id: l-1ce7a0b0
scope: repo
status: active
src: agent
touches:
  - docs/superpowers/specs/2026-11-28-few-click-scanning-design.md
---

## Decided
On 2026-11-28 the owner asked for the app to work like the vendor's Windows app in workflow, not looks: keep every option, but make the defaults need as few clicks as possible. Chosen: load on insertion and wait for one Scan click. Enter starts a scan, a load may overlap the previous tray's export, and load-on-insertion becomes the default only after at least 20 loads with no miss.
In the code: docs/superpowers/specs/2026-11-28-few-click-scanning-design.md

## Tried and ruled out
Loading and scanning by itself (zero clicks): it can start on a holder that is not ready and removes the chance to pick openings. Better defaults alone: one click per holder, but the click comes before the load, unlike the vendor app. The recorded vendor session reused the first tray's calibration for later trays; that is a speed question and was left out of this design.

## Watch out
The holder sensor reports present, not seated. Load & scan refuses while an export runs, although Load next holder does not, so turning it on by default is not enough for one click.
