"""Saved workflow switches for QML: auto-eject, skip-empty, Load & scan, the new-batch
auto-export default, and the sound and notification when a holder is done or needs help.

A switch an environment variable decides is shown as locked and refuses changes; the others
are saved in the preferences and applied to the running controller at once.
"""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import Property, Signal, Slot

from opticfilm_linux.app.holder_alert import HolderAlerts
from opticfilm_linux.app.prefs import (
    AUTO_EJECT_KEY,
    AUTO_EXPORT_KEY,
    HOLDER_ALERTS_KEY,
    LOAD_AND_SCAN_KEY,
    SKIP_EMPTY_KEY,
    SKIP_GAPS_KEY,
    UPDATE_METADATA_KEY,
    read_switch,
    remember_switch,
)
from opticfilm_linux.app.qt.start_bridge import StartBridge
from opticfilm_linux.app.workflow_settings import ENV_NAMES


class Sender(Protocol):
    def send(self, alert) -> None: ...

    def close(self) -> None: ...


class WorkflowBridge(StartBridge):
    workflowSettingsChanged = Signal()  # noqa: N815

    def _init_holder_alerts(self, notifier: Sender | None) -> None:
        """None: no desktop notifications at all (the tests); the app passes the real one."""
        self._notifier = notifier
        self._holder_alerts = HolderAlerts()

    def _call_owner(self, state) -> None:
        """Each published state: one sound and notification for a new reason, if switched on."""
        alert = self._holder_alerts.observe(state)
        if alert is not None and self._notifier is not None:
            if read_switch(self._prefs, HOLDER_ALERTS_KEY):
                self._notifier.send(alert)

    def _stop_holder_alerts(self) -> None:
        """The window is closing: a scan stopped now must not call anyone."""
        self._holder_alerts.close()
        if self._notifier is not None:
            self._notifier.close()

    def _env_name(self, switch: str) -> str:
        return ENV_NAMES[switch] if switch in self._controller.env_locked else ""

    autoEjectEnabled = Property(  # noqa: N815
        bool, lambda self: self._controller.auto_eject_enabled, notify=workflowSettingsChanged
    )
    autoEjectLockedBy = Property(  # noqa: N815
        str, lambda self: self._env_name("auto_eject"), notify=workflowSettingsChanged
    )
    skipEmptyEnabled = Property(  # noqa: N815
        bool, lambda self: self._controller.skip_empty_enabled, notify=workflowSettingsChanged
    )
    skipEmptyLockedBy = Property(  # noqa: N815
        str, lambda self: self._env_name("skip_empty"), notify=workflowSettingsChanged
    )
    skipGapsEnabled = Property(  # noqa: N815
        bool, lambda self: self._controller.skip_gaps_enabled, notify=workflowSettingsChanged
    )
    skipGapsLockedBy = Property(  # noqa: N815
        str, lambda self: self._env_name("skip_gaps"), notify=workflowSettingsChanged
    )
    loadAndScanEnabled = Property(  # noqa: N815
        bool, lambda self: self._controller.load_and_scan_enabled, notify=workflowSettingsChanged
    )
    loadAndScanLockedBy = Property(  # noqa: N815
        str, lambda self: self._env_name("load_and_scan"), notify=workflowSettingsChanged
    )
    updateMetadataEnabled = Property(  # noqa: N815
        bool,
        lambda self: self._controller.update_metadata_enabled,
        notify=workflowSettingsChanged,
    )
    updateMetadataLockedBy = Property(  # noqa: N815
        str,
        lambda self: self._env_name("update_exported_metadata_automatically"),
        notify=workflowSettingsChanged,
    )
    holderAlertsEnabled = Property(  # noqa: N815
        bool,
        lambda self: read_switch(self._prefs, HOLDER_ALERTS_KEY),
        notify=workflowSettingsChanged,
    )
    autoExportDefault = Property(  # noqa: N815
        bool,
        lambda self: read_switch(self._prefs, AUTO_EXPORT_KEY),
        notify=workflowSettingsChanged,
    )

    @Slot(bool)
    def setAutoEject(self, on: bool) -> None:  # noqa: N802
        if self._controller.set_auto_eject(on):
            remember_switch(self._prefs, AUTO_EJECT_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setSkipEmpty(self, on: bool) -> None:  # noqa: N802
        if self._controller.set_skip_empty(on):
            remember_switch(self._prefs, SKIP_EMPTY_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setSkipGaps(self, on: bool) -> None:  # noqa: N802
        if self._controller.set_skip_gaps(on):
            remember_switch(self._prefs, SKIP_GAPS_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setLoadAndScan(self, on: bool) -> None:  # noqa: N802
        if self._controller.set_load_and_scan(on):
            remember_switch(self._prefs, LOAD_AND_SCAN_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setUpdateMetadata(self, on: bool) -> None:  # noqa: N802
        if self._controller.set_update_metadata(on):
            remember_switch(self._prefs, UPDATE_METADATA_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setHolderAlerts(self, on: bool) -> None:  # noqa: N802
        """Off: nothing is sent, from the next alert on."""
        remember_switch(self._prefs, HOLDER_ALERTS_KEY, on)
        self.workflowSettingsChanged.emit()

    @Slot(bool)
    def setAutoExportDefault(self, on: bool) -> None:  # noqa: N802
        """Only the starting choice of new batches; an open or old batch keeps its own value."""
        remember_switch(self._prefs, AUTO_EXPORT_KEY, on)
        self.workflowSettingsChanged.emit()
