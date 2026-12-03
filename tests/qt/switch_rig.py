"""A window on a scripted fake scanner, for the Switch collection tests.

Each new session gets its own scanner, answering ``rig.status`` unless ``rig.gate`` is cleared,
which holds every status request. Nothing here touches hardware.
"""

import json
import threading
import time

import test_qt_smoke as smoke
from PySide6.QtCore import QMetaObject, QObject, QUrl

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.qt.app import create_engine
from opticfilm_linux.app.qt.bridge import Bridge
from opticfilm_linux.app.qt.images import PreviewProvider
from opticfilm_linux.batch.store import MANIFEST_FILE, BatchStore
from opticfilm_linux.scanner.base import ScannerStatus
from opticfilm_linux.scanner.fake import FakeScanner


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Script(FakeScanner):
    def __init__(self, sweep_dir, status, gate, calls) -> None:
        super().__init__(sweep_dir)
        self.now, self._gate, self._calls = status, gate, calls

    def status(self) -> ScannerStatus:
        assert self._gate.wait(60)
        return self.now

    def eject(self) -> None:
        self._calls.append("eject")

    def load_next_strip(self) -> None:
        self._calls.append("load")


class Rig:
    def __init__(self, sweep_dir, prefs, demo_dpi=None, **settings) -> None:
        self.sweep_dir, self.prefs = sweep_dir, prefs
        self.gate = threading.Event()
        self.gate.set()
        self.status = ScannerStatus.READY  # what the next session's scanner answers
        self.scanners: list[Script] = []
        self.calls: list[str] = []
        self.clock = Clock()
        self.controller = Controller(
            self._build, clock=self.clock, reopen_prefs=lambda: prefs, **settings
        )
        self.bridge = Bridge(self.controller, prefs, clock=self.clock, demo_dpi=demo_dpi)
        provider = PreviewProvider(lambda n, p, k: self.controller.preview_path(n, p, k))
        self.engine, warnings = create_engine(self.bridge, provider, size=(1220, 780))
        assert self.engine.rootObjects(), warnings
        self.root = self.engine.rootObjects()[0]
        self.root.resize(1920, 1000)  # wide enough for the header's Switch collection button

    def _build(self, _dpi) -> Script:
        scanner = Script(self.sweep_dir, self.status, self.gate, self.calls)
        self.scanners.append(scanner)
        return scanner

    @property
    def scans(self) -> int:
        return sum(len(s.scan_requests) for s in self.scanners)

    def close(self) -> None:
        self.gate.set()
        self.bridge.shutdown()
        self.engine.deleteLater()

    def wait(self, condition) -> None:
        smoke._wait(self.bridge, condition)

    def drain_commands(self) -> None:
        """Wait until the command worker has run everything queued so far.

        A click is judged on the worker, against the status cached at that moment: a test that
        releases the scanner's answer straight after a click races the worker for that read."""
        self.controller._command.submit(lambda: None).result(timeout=30)

    def settle(self, seconds=0.6) -> None:
        """Keep polling a moment: whatever would still happen, has."""
        end = time.monotonic() + seconds
        self.wait(lambda: time.monotonic() > end)

    def open_ready(self, directory) -> None:
        self.bridge.openBatch(str(directory), False)
        self.wait(lambda: self.bridge.canScan)

    def switch_page(self) -> "Form":
        """The start page, whatever opened it."""
        return Form(self)

    def switch(self) -> "Form":
        self.bridge.switchCollection()
        self.wait(lambda: not self.bridge.hasBatch and self.bridge.switchCarry != {})
        return Form(self)


class Form:
    def __init__(self, rig: Rig) -> None:
        self.rig = rig
        smoke._drain_deferred_deletes()  # an earlier start page is gone before one is looked for
        self.page = self.find("startPage")
        rig.wait(lambda: self.page.property("formReady"))

    def find(self, name):
        found = []

        def look():
            found[:] = [self.rig.root.findChild(QObject, name)]
            return found[0] is not None

        self.rig.wait(look)
        return found[0]

    def get(self, name, prop="text"):
        return self.find(name).property(prop)

    def set(self, name, value, prop="text"):
        self.find(name).setProperty(prop, value)

    def click_create(self) -> None:
        self.rig.wait(lambda: self.get("createBatch", "enabled") is True)
        assert QMetaObject.invokeMethod(self.find("createBatch"), "click")


def stored(directory, album="", **kwargs):
    layout = {
        k: kwargs.pop(k) for k in ("collection", "box", "section", "section_size") if k in kwargs
    }
    BatchStore.create(
        directory, directory.name, album, None, kwargs.pop("defaults", None), **layout
    ).close()
    return directory


def saved(directory) -> dict:
    return json.loads((directory / MANIFEST_FILE).read_text())


def url(path) -> str:
    return QUrl.fromLocalFile(str(path)).toString()
