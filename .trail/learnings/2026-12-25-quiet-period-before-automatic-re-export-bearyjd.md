---
title: quiet period before automatic re-export
author: Bearyjd
date: 2026-12-25
branch: fix/auto-export-edit-settle
cost: { minutes: 23, tokens: 15556 }
id: l-d4d88051
scope: repo
status: active
src: agent
touches:
  - "src/opticfilm_linux/app/commands.py#_note_edit"
  - "src/opticfilm_linux/app/commands.py#_hold_quiet"
  - "src/opticfilm_linux/app/commands.py#_queue_auto"
  - "src/opticfilm_linux/app/controller.py#tick"
---

Why automatic re-export now waits AUTO_EDIT_QUIET_S (3 s) after the last edit on a tray: the owner's live failure ('tray 1 is not fully exported', receipt-less 077.jpg) needed two presses on the same slide (turning it upside down) with auto export restarting between them, so the second press landed mid-render of that slide; one turn per slide never hits the slide being rendered and passed even before #187 (tests/test_app_auto_quiet_controller.py). The wait is held twice: _schedule_auto keeps the tray out of _auto_active (otherwise rescan and set_tray_mode would refuse with 'wait for automatic export'), and _queue_auto checks again as the job starts, for an edit saved after it was queued. Waiting trays go back to _auto_due from tick(), not a timer thread, with an injectable auto_clock like load_clock. Only trays with an export receipt wait: an owner decision on a blocked, never-exported tray must queue at once (test_owner_decision_requeues_automatic_tray). accept_all is not noted: it only changes slides the owner has not decided, and the blocked tray it releases has not exported. No startup sweep exists for a numbered file whose receipt was never saved (the crash window); staged files are swept only by the next export to that folder.
