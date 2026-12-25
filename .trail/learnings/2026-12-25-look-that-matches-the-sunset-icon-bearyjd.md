---
title: Look that matches the sunset icon
author: Bearyjd
date: 2026-12-25
branch: feat/sunset-look
id: l-aef42e6e
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/qml/Theme.qml
  - src/opticfilm_linux/app/qml/DialogTitleFont.qml
  - src/opticfilm_linux/app/qml/StartHeader.qml
---

The app takes its colours and display font from the owner's chosen sunset icon, but the surfaces beside photos stay almost neutral: a plum tint next to a slide would mislead the eye when judging its colours, so do not make the dark theme more purple. The pink and orange bars are decoration for the start page only, never near photos.
Righteous is only for titles, headings and pill buttons. Fields, paths and very small labels keep the system font, because the face is hard to read at small sizes. It has one weight, so use Theme.displayWeight with it, never DemiBold, which Qt would fake.
Ruled out: Kirigami.Icon isMask on pill icons, which changed nothing when rendered without KDE's icon engine. Kirigami has no property for a dialog title's font, so DialogTitleFont looks the heading up; the test in test_display_font.py fails if a newer Kirigami moves it.
