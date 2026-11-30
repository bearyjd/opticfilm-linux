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
        Path(output).write_text(json.dumps({"cases": cases, "warnings": fixture.warnings}))


if __name__ == "__main__":
    main()
