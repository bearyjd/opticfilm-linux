---
title: an edit and its undo during automatic export
author: Bearyjd
date: 2026-12-25
branch: fix/auto-export-edit-settle
cost: { minutes: 359, tokens: 2111014 }
id: l-43ad0534
scope: repo
status: active
src: agent
touches:
  - "src/opticfilm_linux/app/auto.py#_export_pending"
  - "src/opticfilm_linux/batch/export.py#_record_export"
  - "src/opticfilm_linux/batch/export.py#_export_tray"
---

Why comparing render inputs before and after the slide loop was not enough: a turn and its undo (or turn and turn back) while another slide renders leaves the inputs equal (A-B-A), yet _mark_exported refused the render made in between, so the slide stayed unexported and verify failed the tray. Fix: export_batch returns ExportResult.refused (slides _record_export refused as stale_slide, and the rest of the tray on stale_tray), and AutoPipeline counts them as edited, so the tray goes back to pending. The same holds for a slide that had a file at the start or got one in the loop and has none at the end: an edit cleared it even if a second edit restored the settings (AutoPipeline._edited). Refusal of a slide no longer accepted does not loop: _unexported counts only accepted slides. In _record_export the file is kept on error only once _mark_exported's on_marking has run (the receipt is in the manifest about to be written); an error before that, such as the store refusing, removes the numbered file. The controller tests must not treat 'verified' as settled: it passes on the way to 'held' and made the undo test flaky.
