---
title: "Desktop notifications: portal in the Flatpak, gdbus outside"
author: Bearyjd
date: 2026-12-25
branch: feat/holder-notification
cost: { minutes: 40 }
id: l-e1d9ab61
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/notify.py
  - src/opticfilm_linux/app/qt/notifications.py
  - src/opticfilm_linux/app/holder_alert.py
---

The Flatpak has no pulseaudio socket and no talk-name for org.freedesktop.Notifications, so the app cannot play a sound itself; inside the sandbox it calls the notification portal (org.freedesktop.portal.Notification.AddNotification) over QtDBus, and adds the sound key only when the portal's version property is 2 or more, because older portals may refuse unknown keys. Outside the sandbox it runs gdbus call to org.freedesktop.Notifications.Notify instead of QtDBus: PySide6 6.12's QDBusArgument has no add() and its << only takes a Python int, so QtDBus from Python cannot send the u (replaces_id) and y (urgency) arguments Notify needs, and GLib and Qt notification servers reject a mismatched signature. gdbus reads the method's types by introspection, so plain text arguments are enough; only the byte inside the hints variant must be written as 'byte N'. The decision in holder_alert.py reads the published AppState only, never banners, so a refusal of the owner's own click cannot call anyone; ScanEnd in the state comes from the runner's ScanFinished event because tray stages alone cannot tell a failed re-scan, which falls back to its earlier stage, from a good one.
