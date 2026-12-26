"""A real update's reboot, on a simulated device and clock.

the firmware owner updated a device with the package: the device came back on the
new build and confirmed it, yet the firmware page said 固件更新没做成, with no
详情 and a 重新尝试安装… button. The device only confirms a new image (clears
rollback_pending) after it has been USB-mounted and healthy for 10 s
(FIRMWARE_HEALTH_DWELL_MS, firmware stability item 4); the Console gave the
whole reboot 15 s from READY_TO_REBOOT. With the 5 s re-enumeration the firmware owner's log
shows, the dwell ends after that deadline, and the deadline's FAILED carried
no technical reason.

The device and both firmware timers run on one simulated clock here, so the
timings are exact and the test is fast.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from controller_config.firmware_update import FirmwareUpdateState
from controller_config.protocol.bootstrap import COMMAND_DROPPED, BootstrapError, BootstrapKind
from controller_config.firmware_release import RemoteFirmwareCheck, RemoteFirmwareState
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.viewmodels.main import MainViewModel
from test_firmware_release import trust_test_signing_key  # noqa: F401  (autouse signing key)
from test_firmware_transaction import FirmwareGateway, _booted_status, _package, _status

ENXIO = "[Errno 6] Device not configured"
DWELL_MS = 10_000           # FIRMWARE_HEALTH_DWELL_MS
REBOOT_GRACE_MS = 1_500     # RESTART_ACK_GRACE_US: READY_TO_REBOOT -> esp_restart
REPLY_MS = 40               # one FW_STATUS round trip


class SimTimer:
    """QTimer stand-in on the simulated clock (single shot)."""

    def __init__(self, sim, interval: int, callback) -> None:
        self._sim, self._interval, self._callback = sim, interval, callback
        self.due: int | None = None

    def start(self, msec: int | None = None) -> None:
        if msec is not None:
            self._interval = msec
        self.due = self._sim.now + self._interval

    def stop(self) -> None:
        self.due = None

    def isActive(self) -> bool:
        return self.due is not None

    def interval(self) -> int:
        return self._interval

    def setInterval(self, msec: int) -> None:
        self._interval = msec

    def remainingTime(self) -> int:
        return -1 if self.due is None else max(0, self.due - self._sim.now)

    def fire_if_due(self) -> bool:
        if self.due is None or self.due > self._sim.now:
            return False
        self.due = None
        self._callback()
        return True


class Device:
    """What the board does after READY_TO_REBOOT, on the simulated clock."""

    def __init__(self, package, *, reenumerate_ms: int, bootstrap_ms: int, confirms: bool = True,
                 boots_partition: str = "ota_1", boots_version: str | None = None) -> None:
        self.package = package
        self.reboot_at = REBOOT_GRACE_MS
        self.mounted_at = self.reboot_at + reenumerate_ms     # the firmware owner's log: 5 s
        self.snapshot_at = self.mounted_at + bootstrap_ms
        self.confirms = confirms
        self.partition = boots_partition
        self.version = boots_version or package.version

    def online(self, now: int) -> bool:
        return now < self.reboot_at or now >= self.mounted_at

    def status(self, now: int) -> dict:
        if now < self.reboot_at:
            return _status(self.package, "READY_TO_REBOOT", self.package.size)
        pending = not self.confirms or now < self.mounted_at + DWELL_MS
        payload = _booted_status(self.package, rollback_pending=pending)
        payload["result"]["firmware_update"].update(running_partition=self.partition, running_version=self.version)
        payload["result"]["firmware_update"]["confirm_wait"] = {
            "reason": "health_dwell" if pending else "none", "approved": True,
            "ready_in_ms": max(0, self.mounted_at + DWELL_MS - now) if pending else 0, "stuck": False,
        }
        return payload


class Sim:
    def __init__(self, contract, tmp_path, monkeypatch, **device) -> None:
        self.now = 0
        self.gateway = FirmwareGateway()
        self.vm = MainViewModel(self.gateway, contract)
        self.snapshot = _power_v2_snapshot(contract, read_only=False)
        self.gateway.snapshot_ready.emit(self.snapshot)
        self.package = self.vm.load_firmware_package(_package(tmp_path, contract))
        firmware = self.vm._firmware
        firmware.deadline.stop()
        firmware.status_timer.stop()
        firmware.deadline = SimTimer(self, firmware.deadline.interval(), firmware.on_deadline)
        firmware.status_timer = SimTimer(self, firmware.status_timer.interval(), firmware.poll_status)
        self.replies: list[tuple[int, str]] = []
        self.sent: list[tuple[int, str]] = []
        original = self.gateway.execute_command

        def execute(command) -> None:
            original(command)
            self.sent.append((self.now, command.name, self.vm._firmware.transaction.state.name))
            if command.name == "FW_STATUS":
                self.replies.append((self.now + REPLY_MS, command.name))

        self.gateway.execute_command = execute
        firmware._execute = execute
        self.device = Device(self.package, **device)
        self.timeline: list[tuple[int, str, str]] = []
        firmware.transaction_changed.connect(
            lambda t: self.timeline.append((self.now, t.state.name, t.technical)))

    @property
    def transaction(self):
        return self.vm.firmware_update

    def transfer_until_ready_to_reboot(self) -> None:
        gateway, package = self.gateway, self.package
        self.vm.start_firmware_update()
        gateway.command_completed.emit("FW_STATUS", _status(package, "IDLE"))
        gateway.command_completed.emit("FW_BEGIN", {"command": "FW_BEGIN", "result": {
            "state": "RECEIVING", "offset": 0, "chunk_bytes": 4096, "target_partition": "ota_1"}})
        gateway.command_completed.emit("FW_DATA", {"command": "FW_DATA", "result": {
            "state": "RECEIVING", "received_size": package.size, "expected_size": package.size}})
        gateway.command_completed.emit("FW_END", {"command": "FW_END", "result": {
            "state": "FINALIZING", "version": package.version, "reboot_scheduled": False}})
        self.replies.clear()
        gateway.command_completed.emit("FW_STATUS", _status(package, "READY_TO_REBOOT", package.size))
        assert self.transaction.state is FirmwareUpdateState.WAITING_RECONNECT

    def run(self, *, until_ms: int = 180_000, disconnect_as: str = "failure") -> None:
        device, firmware, gateway = self.device, self.vm._firmware, self.gateway
        disconnected = reconnected = False
        while self.now <= until_ms:
            if not disconnected and self.now >= device.reboot_at:
                disconnected = True
                if disconnect_as == "failure":
                    gateway.failure.emit(BootstrapKind.READ_FAILED, "读取设备失败", ENXIO)
                else:
                    gateway.disconnected.emit(ENXIO)
            if not reconnected and self.now >= device.snapshot_at:
                reconnected = True
                versions = {**self.snapshot.versions, "firmware": device.version,
                            "build_id": self.package.build_id if device.version == self.package.version else "old"}
                gateway.snapshot_ready.emit(replace(self.snapshot, versions=versions))
            for due, name in [r for r in self.replies if r[0] <= self.now]:
                self.replies.remove((due, name))
                if device.online(due) and (due >= device.snapshot_at or due < device.reboot_at):
                    gateway.command_completed.emit(name, device.status(due))
                else:
                    gateway.command_failed.emit(name, BootstrapError(
                        BootstrapKind.READ_FAILED, "dropped", ENXIO, error_name=COMMAND_DROPPED))
            firmware.deadline.fire_if_due()
            firmware.status_timer.fire_if_due()
            if not self.transaction.is_busy and reconnected:
                return
            self.now += 10


@pytest.fixture
def sim(qtbot, contract, tmp_path, monkeypatch):
    made = []

    def make(**device):
        device.setdefault("reenumerate_ms", 5_000)
        device.setdefault("bootstrap_ms", 1_000)
        made.append(Sim(contract, tmp_path, monkeypatch, **device))
        return made[-1]

    yield make
    for each in made:
        each.vm.shutdown()


@pytest.mark.parametrize("disconnect_as", ["failure", "disconnected"])
@pytest.mark.parametrize("reenumerate_ms,bootstrap_ms", [(5_000, 1_000), (5_000, 7_000), (2_000, 500), (9_000, 4_000)])
def test_a_reboot_that_confirms_after_the_10_s_dwell_is_a_success(sim, disconnect_as, reenumerate_ms, bootstrap_ms):
    run = sim(reenumerate_ms=reenumerate_ms, bootstrap_ms=bootstrap_ms)
    run.transfer_until_ready_to_reboot()
    run.run(disconnect_as=disconnect_as)
    assert run.transaction.state is FirmwareUpdateState.COMPLETED, run.timeline
    # Only the device's own confirmation ends it: not before the dwell is over.
    assert run.now >= run.device.mounted_at + DWELL_MS


def test_success_after_an_online_download_shows_current_and_no_retry(sim):
    run = sim()
    vm = run.vm
    run.transfer_until_ready_to_reboot()
    vm._set_remote_firmware(RemoteFirmwareCheck(state=RemoteFirmwareState.DOWNLOADED, message="已下载"))
    run.run()
    assert run.transaction.state is FirmwareUpdateState.COMPLETED
    assert vm.remote_firmware.state is RemoteFirmwareState.CURRENT
    vm.dismiss_firmware_update()
    assert vm.firmware_update.package is None


def test_autosave_does_not_write_during_the_update(sim, qtbot, monkeypatch):
    import controller_config.autosave as autosave_module
    monkeypatch.setattr(autosave_module, "DEBOUNCE_MS", 20)
    monkeypatch.setattr(autosave_module, "RECONNECT_SETTLE_MS", 20)   # the wait after a reconnect
    run = sim()
    run.vm.autosave._timer.setInterval(20)
    run.vm.rename_profile(run.snapshot.active_profile_id, "更新前改的")   # countdown running
    run.transfer_until_ready_to_reboot()
    qtbot.wait(80)       # the countdown runs out while the update is busy
    run.run()
    assert run.transaction.state is FirmwareUpdateState.COMPLETED
    during = [(name, state) for _at, name, state in run.sent if state != "COMPLETED"]
    assert during and all(name.startswith("FW_") for name, _state in during), sorted(set(during))
    # ... and the edit goes out once the update is over
    qtbot.waitUntil(lambda: any(command.name == "VALIDATE_CONFIG" for command in run.gateway.commands),
                    timeout=1000)


@pytest.mark.parametrize("case,device,expect", [
    ("rolled back to the old partition", {"boots_partition": "ota_0"}, "运行分区"),
    ("old version came back", {"boots_version": "0.2.9"}, "版本"),
    ("never confirms", {"confirms": False}, "rollback_pending"),
])
def test_genuine_failures_stay_failures_and_say_why(sim, case, device, expect):
    run = sim(**device)
    run.transfer_until_ready_to_reboot()
    run.run()
    assert run.transaction.state is FirmwareUpdateState.FAILED, case
    assert expect in run.transaction.technical, (case, run.transaction.technical)


# -- a run that already ended FAILED (what the firmware owner's Console was left showing) ------------------

def _failed_after_reboot(run):
    """The old outcome: the dwell outlasted the deadline, FAILED kept the package."""
    run.transfer_until_ready_to_reboot()
    run.vm._set_remote_firmware(RemoteFirmwareCheck(state=RemoteFirmwareState.DOWNLOADED, message="已下载"))
    run.vm._firmware.finish(FirmwareUpdateState.FAILED, "未在期限内确认新固件的运行分区和回滚状态；更新结果尚未确认")
    assert run.transaction.package is not None


def _back_on(run, version: str, build_id: str):
    versions = {**run.snapshot.versions, "firmware": version, "build_id": build_id}
    run.gateway.snapshot_ready.emit(replace(run.snapshot, versions=versions))


def test_a_failed_run_whose_device_comes_back_on_the_new_build_is_checked_again(sim):
    run = sim()
    _failed_after_reboot(run)
    _back_on(run, run.package.version, run.package.build_id)
    assert run.transaction.state is FirmwareUpdateState.VERIFYING
    assert run.gateway.commands[-1].name == "FW_STATUS"
    run.gateway.command_completed.emit("FW_STATUS", _booted_status(run.package))
    assert run.transaction.state is FirmwareUpdateState.COMPLETED
    assert run.vm.remote_firmware.state is RemoteFirmwareState.CURRENT
    run.vm.dismiss_firmware_update()
    assert run.vm.firmware_update.package is None


def test_the_second_look_waits_for_the_devices_own_confirmation(sim):
    run = sim()
    _failed_after_reboot(run)
    _back_on(run, run.package.version, run.package.build_id)
    run.gateway.command_completed.emit("FW_STATUS", _booted_status(run.package, rollback_pending=True))
    assert run.transaction.state is FirmwareUpdateState.VERIFYING
    assert run.vm._firmware.deadline.interval() == 60_000


def test_the_second_look_happens_once_and_a_real_mismatch_stays_failed(sim):
    run = sim()
    _failed_after_reboot(run)
    _back_on(run, run.package.version, run.package.build_id)
    payload = _booted_status(run.package)
    payload["result"]["firmware_update"]["running_partition"] = "ota_0"
    run.gateway.command_completed.emit("FW_STATUS", payload)
    assert run.transaction.state is FirmwareUpdateState.FAILED
    assert "运行分区 ota_0" in run.transaction.technical
    sent = len(run.gateway.commands)
    _back_on(run, run.package.version, run.package.build_id)
    assert run.transaction.state is FirmwareUpdateState.FAILED
    assert [c.name for c in run.gateway.commands[sent:]].count("FW_STATUS") == 0


@pytest.mark.parametrize("case", ["old version", "other build", "stopped mid transfer"])
def test_no_second_look_unless_the_device_runs_exactly_this_build(sim, case):
    run = sim()
    if case == "stopped mid transfer":
        run.vm.start_firmware_update()
        run.vm._firmware.finish(FirmwareUpdateState.FAILED, "传输失败", "FW_DATA: x")
        version, build = run.package.version, run.package.build_id
    else:
        _failed_after_reboot(run)
        version, build = ("0.2.9", run.package.build_id) if case == "old version" else (run.package.version, "old")
    sent = len(run.gateway.commands)
    _back_on(run, version, build)
    assert run.transaction.state is FirmwareUpdateState.FAILED
    assert "FW_STATUS" not in [c.name for c in run.gateway.commands[sent:]]


def test_stopping_the_wait_says_why_in_details(sim):
    run = sim()
    run.transfer_until_ready_to_reboot()
    run.vm._firmware.set_transaction(replace(run.transaction, state=FirmwareUpdateState.PAUSED))
    run.gateway.disconnected.emit(ENXIO)
    run.vm.stop_firmware_wait()
    assert run.transaction.state is FirmwareUpdateState.FAILED
    assert ENXIO in run.transaction.technical
