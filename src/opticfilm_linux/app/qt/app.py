"""``opticfilm``: start the desktop app (``--fake SWEEP_DIR`` runs it on the fake scanner)."""

import argparse
import logging
import os
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

from opticfilm_linux.app.controller import Controller
from opticfilm_linux.app.eject_watch import EjectWatch
from opticfilm_linux.app.messages import load_command, runner_note
from opticfilm_linux.app.provenance import ProvenanceScanner
from opticfilm_linux.app.qt.window_geometry import (
    initial_geometry,
    override_geometry,
    resolve_override,
)
from opticfilm_linux.app.sandbox import in_flatpak
from opticfilm_linux.app.workflow_settings import startup_switches
from opticfilm_linux.scanner.base import Scanner
from opticfilm_linux.scanner.driver import (
    DRIVER_ENV,
    DriverConfig,
    DriverScanner,
    install_signal_cleanup,
)
from opticfilm_linux.scanner.fake import FakeScanner
from opticfilm_linux.scanner.select import eject_button_enabled, next_strip_enabled
from opticfilm_linux.sweepstore import SweepFormatError, sweep_dpi

EXIT_MISSING_QT = 3
EXIT_BAD_ARGS = 2
APP_ID = "io.github.bearyjd.OpticFilmLinux"
APP_NAME = "opticfilm"
DISPLAY_NAME = "OpticFilm Linux"
STYLE = "Basic"
LOGGER = logging.getLogger(__name__)
WINDOW_SIZE_ENV = "OPTICFILM_WINDOW_SIZE"
LOAD_COMMAND_ENV = "OPTICFILM_LOAD_COMMAND"  # replaces the shown first-load terminal command
FLATPAK_RUNNER_NOTE = (
    "This app runs in a Flatpak sandbox, which cannot run distrobox. Run this command in a "
    "host terminal, with the driver folder from your own checkout of opticfilm135i-linux "
    f"(or set {LOAD_COMMAND_ENV} to the command you use)."
)
MISSING_QT_MESSAGE = (
    "opticfilm: the desktop app needs the distribution's PySide6 and Kirigami (the PyPI PySide6 "
    "wheel bundles its own Qt and cannot load Kirigami).\n"
    "On Fedora: sudo dnf install python3-pyside6 kf6-kirigami\n"
    "`ofscan` needs neither."
)


def qml_main() -> Path:
    return Path(str(files("opticfilm_linux.app") / "qml" / "Main.qml"))


def scanner_factory(fake_sweep: Path | None):
    """Builds the scanner for a batch; demo mode replays a stored sweep."""

    def build(_dpi: int) -> Scanner:
        if fake_sweep is not None:
            return FakeScanner(fake_sweep)
        config = DriverConfig.from_env()
        return ProvenanceScanner(
            DriverScanner(config), log_dir=config.log_dir, driver_dir=config.driver_dir
        )

    return build


def load_command_text() -> str:
    """The first-load command the help dialog shows; set ``OPTICFILM_LOAD_COMMAND`` to fix it."""
    custom = os.environ.get(LOAD_COMMAND_ENV, "").strip()
    if custom:
        return custom
    if in_flatpak():  # the sandbox has no distrobox, and its driver folder is not on the host
        return load_command(None, runner="host")
    directory = os.environ.get(DRIVER_ENV)
    return load_command(Path(directory) if directory else None)


def load_runner_note() -> str:
    """The help dialog's line on which runner the shown command assumes."""
    if os.environ.get(LOAD_COMMAND_ENV, "").strip():
        return f"This is the command set in {LOAD_COMMAND_ENV}."
    if in_flatpak():
        return FLATPAK_RUNNER_NOTE
    return runner_note()


def create_engine(
    bridge: Any, provider: Any, size: tuple[int, int] | None = None
) -> tuple[Any, list[str]]:
    """The QML engine with the window loaded, and the list its warnings are collected in."""
    from PySide6.QtCore import QUrl  # noqa: PLC0415 - Qt is imported only when it runs
    from PySide6.QtQml import QQmlApplicationEngine  # noqa: PLC0415

    configure_style()
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda items: warnings.extend(item.toString() for item in items))
    engine.addImageProvider("preview", provider)
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(qml_main())))
    if engine.rootObjects():
        _show_window(engine.rootObjects()[0], size)
    return engine, warnings


def _show_window(window: Any, size: object) -> None:
    """Apply geometry before showing; any failure falls back to the default size."""
    maximized = False
    try:
        maximized = _apply_geometry(window, size)
    except Exception as exc:  # noqa: BLE001 - the window must always become visible
        LOGGER.warning("Window geometry failed (%s); using the default size", exc)
    finally:
        if maximized:
            window.showMaximized()
        else:
            window.show()


def _apply_geometry(window: Any, size: object) -> bool:
    """Resize the window; returns whether it should start maximized."""
    from opticfilm_linux.app.qt.settings import QSettingsPrefs  # noqa: PLC0415

    override = resolve_override(size, os.environ.get(WINDOW_SIZE_ENV, ""))
    screen = window.screen()
    if screen is None:
        from PySide6.QtGui import QGuiApplication  # noqa: PLC0415

        screen = QGuiApplication.primaryScreen()
    available = screen.availableGeometry()
    grid_unit = window.property("gridUnit")
    maximized = False
    if override is not None:
        width, height, min_w, min_h = override_geometry(
            override, available.width(), available.height(), grid_unit
        )
    else:
        prefs = QSettingsPrefs()
        width, height, maximized, min_w, min_h = initial_geometry(
            available.width(), available.height(), grid_unit, prefs.window_geometry()
        )
        # A closure keeps `prefs` alive; Qt would not own a bound method's instance.
        window.saveWindowGeometry.connect(
            lambda saved_w, saved_h, is_max: prefs.save_window_geometry(saved_w, saved_h, is_max)
        )
    window.setMinimumWidth(min_w)
    window.setMinimumHeight(min_h)
    window.resize(width, height)
    window.setProperty("windowedWidth", width)
    window.setProperty("windowedHeight", height)
    return maximized


def configure_style() -> None:
    """Force the palette-aware style before any QML controls are loaded."""
    from PySide6.QtQuickControls2 import QQuickStyle  # noqa: PLC0415

    if QQuickStyle.name() != STYLE:
        QQuickStyle.setStyle(STYLE)


def start_bridge(bridge: Any, args: argparse.Namespace) -> None:
    """Start polling; outside demo mode, also reopen the batch last opened for writing."""
    bridge.start()
    if args.fake is None:
        bridge.reopenLast()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Scan and review film slides.")
    parser.add_argument("--fake", type=Path, metavar="SWEEP_DIR", help="demo mode: replay a sweep")
    return parser.parse_args(argv)


def _desktop_notifier(app: Any):
    """Imported late, like the rest of the Qt side: ``opticfilm`` must start without PySide6."""
    from opticfilm_linux.app.qt.notifications import desktop_notifier  # noqa: PLC0415

    return desktop_notifier(app)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        demo_dpi = sweep_dpi(args.fake) if args.fake is not None else None
    except SweepFormatError as exc:
        print(f"error: {exc}", file=sys.stderr)  # noqa: T201
        return EXIT_BAD_ARGS
    try:
        from PySide6.QtGui import QGuiApplication  # noqa: PLC0415
        from PySide6.QtWidgets import QApplication  # noqa: PLC0415
    except ImportError:
        print(MISSING_QT_MESSAGE, file=sys.stderr)  # noqa: T201
        return EXIT_MISSING_QT
    from opticfilm_linux.app.qt.bridge import Bridge  # noqa: PLC0415
    from opticfilm_linux.app.qt.images import PreviewProvider  # noqa: PLC0415
    from opticfilm_linux.app.qt.settings import QSettingsPrefs  # noqa: PLC0415

    app = QApplication.instance() or QApplication(sys.argv[:1])
    QGuiApplication.setApplicationName(APP_NAME)
    QGuiApplication.setOrganizationName("bearyjd")
    QGuiApplication.setApplicationDisplayName(DISPLAY_NAME)
    QGuiApplication.setDesktopFileName(APP_ID)
    configure_style()
    install_signal_cleanup()  # the driver runs in its own session: stop it if the app is killed
    prefs = QSettingsPrefs()
    controller = Controller(
        scanner_factory(args.fake),
        next_strip=next_strip_enabled(),
        eject_button=eject_button_enabled(),
        **startup_switches(prefs),
        eject_watch=None if args.fake is not None else EjectWatch(),  # demo mode: no scanner
        reopen_prefs=QSettingsPrefs if args.fake is None else None,
    )
    bridge = Bridge(
        controller,
        prefs,
        demo_dpi,
        load_command_text=load_command_text(),
        load_runner_note=load_runner_note(),
        notifier=_desktop_notifier(app),
    )
    provider = PreviewProvider(lambda n, p, kind: controller.preview_path(n, p, kind))
    engine, warnings = create_engine(bridge, provider)
    if not engine.rootObjects():
        print("opticfilm: could not load the window:\n" + "\n".join(warnings), file=sys.stderr)  # noqa: T201
        return 1
    app.aboutToQuit.connect(bridge.shutdown)
    start_bridge(bridge, args)
    return app.exec()
