"""Fresh-process probe: the main page header of a batch with a collection, at one font scale."""

import json
import os
import sys
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from layout_fixture import create_layout, pump
from layout_probe import named, tree
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from test_responsive import action_button_rect, collapse_status, evaluate

MORE = 'item.action.tooltip === "More Actions"'
LABELS = ("batchIdentity", "batchBox")
BUTTONS = (
    "primaryActionButton",
    "nextSectionButton",
    "finishBoxButton",
    "trayDrawerToggle",
    "inspectorDrawerToggle",
)
# Every text the primary button can carry; several of them name a motor action.
PRIMARY_LABELS = (
    "Scan",
    "Holder latched – Load & scan",
    "Load next holder",
    "First load…",
    "Restart scanner…",
    "Loading the holder…",
    "Waiting for the scanner…",
    "Scanning…",
)


def _rect(rect):
    return [rect.x, rect.y, rect.width, rect.height] if rect else None


def probe(fixture, size):
    fixture.apply(size=size)
    pump(250)
    nodes = tree(fixture.engine, fixture.root)
    shown = {node.name: node for node in nodes if node.name in LABELS + BUTTONS}
    case = {
        "size": [fixture.root.width(), fixture.root.height()],
        "gu": fixture.root.property("gridUnit"),
        "floor": evaluate(fixture, "mainPage", "toolbarFloor"),
        "labels": {name: _rect(shown[name].rect) for name in LABELS if name in shown},
        "buttons": {name: _rect(shown[name].rect) for name in BUTTONS if name in shown},
        "box_needs": shown["batchBox"].prop("implicitWidth") if "batchBox" in shown else None,
        "more": _rect(action_button_rect(fixture, MORE)),
        "toolbar": _rect(named(nodes, "secondaryActionToolBar").rect),
    }
    fixture.apply("worst-stack", size)
    collapse_status(fixture)
    case["sheet_height"] = named(tree(fixture.engine, fixture.root), "sheetView").rect.height
    return case


def probe_labels(fixture, size):
    """The primary button and what shares its line, for each text it can carry.

    Setting the text drops its binding, so this runs after every other measurement."""
    fixture.apply(size=size)
    pump(250)
    button = fixture.root.findChild(QObject, "primaryActionButton")
    inset = evaluate(fixture, "mainPage", "headerInset")
    cases = []
    for label in PRIMARY_LABELS:
        button.setProperty("text", label)
        pump(100)
        nodes = tree(fixture.engine, fixture.root)
        primary = named(nodes, "primaryActionButton")
        others = [n for n in nodes if n.name in BUTTONS[1:] + ("secondaryActionToolBar",)]
        top, bottom = primary.rect.y, primary.rect.y + primary.rect.height
        cases.append(
            {
                "size": [fixture.root.width(), fixture.root.height()],
                "label": label,
                "floor": evaluate(fixture, "mainPage", "toolbarFloor"),
                "row_end": fixture.root.width() - inset,
                "natural": primary.prop("implicitWidth"),
                "primary": _rect(primary.rect),
                "beside": [
                    _rect(n.rect) for n in others if top <= n.rect.y + n.rect.height / 2 <= bottom
                ],
            }
        )
    return cases


def main():
    sweep, directory, output, scale, sizes = sys.argv[1:6]
    app = QApplication(["header"])
    font = app.font()
    font.setPointSizeF(font.pointSizeF() * float(scale))
    app.setFont(font)  # Must precede construction of the QML engine and Kirigami Units.
    with create_layout(app, Path(sweep), Path(directory)) as plain:
        state = replace(plain.main, collection="Family slides", box=999999, section="b")
        fixture = replace(plain, main=state)
        cases = [probe(fixture, tuple(size)) for size in json.loads(sizes)]
        labelled = [case for size in json.loads(sizes) for case in probe_labels(fixture, size)]
        result = {"cases": cases, "labelled": labelled, "warnings": fixture.warnings}
        Path(output).write_text(json.dumps(result))


if __name__ == "__main__":
    main()
