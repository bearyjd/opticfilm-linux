---
title: "Enter after a click on Eject was swallowed, not pressing Eject; status buttons never take focus from a click"
author: Bearyjd
date: 2026-12-25
branch: feat/few-click-stage1
id: l-f31b7a65
scope: repo
status: active
src: agent
touches:
  - src/opticfilm_linux/app/qml/MainPage.qml
  - src/opticfilm_linux/app/qml/StatusArea.qml
  - src/opticfilm_linux/app/qml/qmldir
  - src/opticfilm_linux/app/qt/bridge.py
  - tests/qt/test_load_and_scan_ui.py
---

## Decided
Buttons in the scanner status area take no keyboard focus from a mouse click (focusPolicy TabFocus, via ScannerButton.qml), and Return/Enter on one reached by Tab never presses it: the page says why ("Enter does not press …"), takes the focus back, and the next deliberate Enter scans. A quick second press is ignored (enterQuiet). An Enter with nothing to start now shows the Scan key's refusal instead of doing nothing silently.

## Tried and ruled out
"The KDE style clicks the focused button on Enter, so Enter after a load pressed Eject": ruled out. The app forces the QQC2 style to Basic (app.py configure_style), and which keys press a focused button comes from the platform theme's ButtonPressKeys hint, not the style. With plasma-integration 6.8.4 installed in the Fedora 46 Qt container, the KDE theme really loads (checked in /proc/self/maps) under offscreen, minimal and xcb on Xvfb, also with XDG_CURRENT_DESKTOP=KDE; a focused Basic or Fusion button presses on Space only, never on Return or Enter. So at 758bd41 that Enter was swallowed without a word.

## Watch out
The dead Enter needs a button that keeps the focus while enabled: Eject stays enabled after an eject, so "click Eject, press L, press Enter" was dead. "Click Eject, click Load, Enter" worked, because Load disables itself after the load and the focus falls back to the status area. To give the focus back, set the button's focus to false before page.forceActiveFocus(): the page is a focus scope and otherwise hands the focus straight back to the button.

In the code: src/opticfilm_linux/app/qml/ScannerButton.qml, StatusArea.qml, MainPage.qml (handleTrayKey, refuseEnter), bridge.refuseKey; tests/qt/test_enter_after_a_click.py. A probe container with the KDE theme: install plasma-integration in localhost/opticfilm-qt:46 and set QT_QPA_PLATFORMTHEME=kde.
