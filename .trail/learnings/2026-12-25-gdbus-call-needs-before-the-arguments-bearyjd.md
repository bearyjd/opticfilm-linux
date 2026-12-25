---
title: gdbus call needs -- before the arguments
author: Bearyjd
date: 2026-12-25
branch: feat/holder-notification
id: l-1dda28c5
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/notify.py
  - src/opticfilm_linux/app/holder_alert.py
  - src/opticfilm_linux/app/controller.py
  - src/opticfilm_linux/app/load_and_scan.py
  - src/opticfilm_linux/app/holder.py
  - tests/fake_dbus.py
  - tests/test_notify_gdbus.py
---

gdbus call reads any argument after --method that starts with a dash as an option, so Notify's last argument -1 (expire_timeout) made every call outside the Flatpak fail with a usage error, while the unit tests passed because they only compared the argument list. The fix is a -- between --method and the arguments; with it gdbus still types -1 as int32 from introspection. Only running the real gdbus catches this, so tests/test_notify_gdbus.py starts its own dbus-daemon (abstract socket, random name, no service activation) and a pure-Python fake server in tests/fake_dbus.py that answers Introspect and records Notify; the venv has no PyGObject, so a gi-based fake server would not run in CI, and the Qt container has no dbus-daemon, so the test lives in the non-Qt suite and skips without gdbus or dbus-daemon. The dbus-daemon config needs allow receive_sender, or the bus drops the replies to Hello.

Review of PR 190 decided: with automatic eject on, ScanEnd is published only after the eject was tried (Controller._end_scan passes a callback through _auto_eject_after to _move_holder's ended hook), with ejected True or False, and a False calls for help; an eject dropped before it started publishes nothing. The 60 s fault window after a scan was removed because it called when the owner switched the scanner off while idle; a fault now calls only while scan_pending or holder_busy (an eject or load running). Load & scan publishes LoadScanStop with a reason: load and scan call, closing and refused do not, since a close request or a press refused at once (another program, ScannerRefused) finds the owner at the window. The reason comes from the banner message via STOP_REASONS in load_and_scan.py, so a new stop message defaults to load and calls. A scan refused after the hand-over is caught by wrapping the whole writer job in _submit_reserved_scan (holder._on_failure), so a queued section change from PR 189 that fails inside that job is reported as reason scan too.
