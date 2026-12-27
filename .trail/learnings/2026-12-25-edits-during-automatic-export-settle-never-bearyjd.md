---
title: "edits during automatic export settle, never fail"
author: Bearyjd
date: 2026-12-25
branch: fix/auto-export-edit-settle
cost: { minutes: 116, tokens: 714262 }
id: l-091ec8f5
scope: repo
status: active
src: agent
touches:
  - "src/opticfilm_linux/batch/export.py#_record_export"
  - "src/opticfilm_linux/output.py#publish_staged"
  - "src/opticfilm_linux/app/auto.py#_export_pending"
---

Why auto export ended 'failed' with extra files after the owner turned slides mid-export: _reviewed_tray only re-arms auto from held/exported/verified, so an edit while AutoPipeline._export_pending runs (auto=pending) was not re-armed; the stale render had already been written to its final numbered name and _mark_exported refused it, leaving a receipt-less file, then verify raised. Fix: exports render to a hidden .opticfilm-staged-* file (write_slide staged=True) and _record_export numbers it with publish_staged (os.link, never overwrites) only after a dry-run _mark_exported says the slide is still current; if marking then refuses, the numbered file is deleted. Publishing inside store.update was tried and dropped: the store lock is not reentrant and test_export_syncs_artifact_and_parent_before_marking reads store.snapshot() from inside fsync, which deadlocked. Supersession is judged by comparing per-slide render inputs (sweep_version, mode, render defaults, settings, status) from before and after the slide loop; an unexported slide with unchanged inputs at verify stays a real failure (test_auto_never_free_verification_failure[unmarked]). Replacing old receipted files in place is a separate, undecided owner question; numbered-never-overwritten still holds.
