"""A quiet, device-scoped reminder that the device firmware has a newer release.

There is no strip of its own at the bottom of the window any more: the Settings tab keeps
its dot, and the 设备固件 card on 设置 · 更新 says what was found and carries the
buttons (`offer()` tells it what to show).
"""
from PySide6.QtCore import QObject, QTimer
from controller_config.firmware_release import RemoteFirmwareState, FirmwareReleaseError, release_is_newer
from controller_config.update_reminders import UpdateReminders
from controller_config.models import AppState


class FirmwareReminderUi(QObject):
    def __init__(self, window, *, reminders=None):
        super().__init__(window)
        self.window = window
        self.vm = window._view_model
        self.reminders = reminders if reminders is not None else UpdateReminders()
        self._manual_scope = None
        self._acknowledged: set[tuple[str, str]] = set()
        self.vm.changed.connect(self.refresh)
        self._timer = QTimer(self)
        self._timer.setInterval(60000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def context(self):
        identity = self.vm.remote_firmware_device
        snapshot = self.vm.model.snapshot
        if identity is None or snapshot is None or self.vm.firmware_origin != "official" or self.vm.remote_firmware.restoration:
            return None
        scope = 'firmware:' + ':'.join(identity)
        self.reminders.clear_target(scope, f"{snapshot.versions.get('firmware')}|{snapshot.versions.get('build_id')}")
        release = self.vm.remote_firmware.release
        if release is None:
            return None
        try:
            if not release_is_newer(release, snapshot):
                return None
        except FirmwareReleaseError:
            return None
        return scope, f'{release.version}|{release.build_id}'

    def offer(self) -> str | None:
        """"available" / "downloaded" while a newer official release waits for this
        device and nothing is being installed; None otherwise."""
        if self.context() is None or self.vm.firmware_update.is_busy:
            return None
        return {
            RemoteFirmwareState.AVAILABLE: "available",
            RemoteFirmwareState.DOWNLOADED: "downloaded",
        }.get(self.vm.remote_firmware.state)

    def can_snooze(self) -> bool:
        """稍后提醒 only means something while the dot is still up for a found release."""
        context = self.context()
        return (self.offer() == "available" and context not in self._acknowledged
                and (self._manual_scope == context[0] or not self.reminders.is_snoozed(*context)))

    def refresh(self, *_):
        context = self.context()
        if context is None:
            self.window._nav_buttons['settings'].set_update_notice(firmware=False)
            snapshot = self.vm.model.snapshot
            current_scope = ('firmware:' + ':'.join(str(snapshot.identity[k])
                             for k in ('serial', 'product_id', 'hardware_id'))
                             if snapshot is not None and self.vm.model.state is AppState.READY else None)
            if current_scope != self._manual_scope:
                self._manual_scope = None
            return
        scope, target = context
        remote = self.vm.remote_firmware
        # Progress and failures remain in their existing transaction view.
        visible = remote.state in {RemoteFirmwareState.AVAILABLE, RemoteFirmwareState.DOWNLOADED}
        visible = visible and not self.vm.firmware_update.is_busy
        visible = visible and context not in self._acknowledged
        if remote.state == RemoteFirmwareState.AVAILABLE:
            visible = visible and (self._manual_scope == scope or not self.reminders.is_snoozed(scope, target))
        self.window._nav_buttons['settings'].set_update_notice(firmware=bool(visible))

    def reveal(self):
        context = self.context()
        if context:
            self._manual_scope = context[0]
        else:
            snapshot = self.vm.model.snapshot
            if snapshot is not None:
                identity = tuple(str(snapshot.identity[k]) for k in ('serial', 'product_id', 'hardware_id'))
                self._manual_scope = 'firmware:' + ':'.join(identity)
        self.refresh()

    def snooze_update(self):
        context = self.context()
        if context and self.vm.remote_firmware.state == RemoteFirmwareState.AVAILABLE:
            self.reminders.snooze(*context)
            self._manual_scope = None
            self.refresh()

    def open_update(self):
        context = self.context()
        if context is None or self.vm.firmware_update.is_busy:
            return
        self._acknowledged.add(context)
        self._manual_scope = None
        self.refresh()
        self.window._navigate('firmware')
