"""FirmwareUpdateController on its own: no MainViewModel, no Qt window."""

from __future__ import annotations

from dataclasses import replace

import pytest

from controller_config.firmware_update import FirmwareUpdateState, FirmwareUpdateTransaction
from controller_config.protocol.bootstrap import COMMAND_DROPPED, BootstrapError, BootstrapKind
from controller_config.firmware_release import load_local_firmware_package
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.viewmodels.firmware_update_controller import FirmwareUpdateController
from test_firmware_release import trust_test_signing_key  # noqa: F401  (autouse signing key)
from test_firmware_transaction import _booted_status, _package, _status


class Harness:
    def __init__(self, contract, tmp_path) -> None:
        self.commands: list[str] = []
        self.poll_intervals: list[int] = []
        self.snapshot = _power_v2_snapshot(contract, read_only=False)
        self.controller = FirmwareUpdateController(
            lambda command: self.commands.append(command.name),
            self.poll_intervals.append,
            lambda: self.snapshot,
        )
        self.events: list[tuple] = []
        self.controller.transaction_changed.connect(lambda t: self.events.append(("changed", t.state)))
        self.controller.finished.connect(lambda state: self.events.append(("finished", state)))
        self.controller.rescan_requested.connect(lambda: self.events.append(("rescan",)))
        self.package = load_local_firmware_package(_package(tmp_path, contract), contract)

    @property
    def state(self) -> FirmwareUpdateState:
        return self.controller.transaction.state

    def started(self):
        self.controller.prepare(self.package)
        self.controller.start(self.snapshot)
        return self


@pytest.fixture
def harness(qtbot, contract, tmp_path):
    harness = Harness(contract, tmp_path)
    yield harness
    harness.controller.shutdown()


def test_start_binds_serial_slows_status_poll_and_reads_fw_status(harness):
    harness.started()
    assert harness.state is FirmwareUpdateState.CHECKING
    assert harness.controller.transaction.serial == harness.snapshot.identity["serial"]
    assert harness.poll_intervals == [60_000]
    assert harness.commands == ["FW_STATUS"]
    assert ("changed", FirmwareUpdateState.PACKAGE_READY) in harness.events


def test_only_fw_commands_are_claimed(harness):
    harness.started()
    error = BootstrapError(BootstrapKind.READ_FAILED, "x", "x", error_name="VALIDATION_FAILED")
    assert harness.controller.handle_completed("SET_CONFIG", {}) is False
    assert harness.controller.handle_failed("SET_CONFIG", error) is False
    assert harness.controller.handle_failed("CALIBRATION_START", error) is False
    assert harness.state is FirmwareUpdateState.CHECKING


def test_dropped_fw_command_is_claimed_but_changes_nothing(harness):
    harness.started()
    before = harness.controller.transaction
    dropped = BootstrapError(BootstrapKind.READ_FAILED, "dropped", "", error_name=COMMAND_DROPPED)
    assert harness.controller.handle_failed("FW_STATUS", dropped) is True
    assert harness.controller.transaction == before


def test_full_transfer_finalize_and_verified_reboot(harness):
    harness.started()
    package = harness.package
    harness.controller.handle_completed("FW_STATUS", _status(package, "IDLE"))
    assert harness.commands[-1] == "FW_BEGIN"
    harness.controller.handle_completed("FW_BEGIN", {"result": {
        "state": "RECEIVING", "offset": 0, "chunk_bytes": 4096, "target_partition": "ota_1"}})
    assert harness.commands[-1] == "FW_DATA"
    harness.controller.handle_completed("FW_DATA", {"result": {
        "state": "RECEIVING", "received_size": package.size}})
    assert harness.commands[-1] == "FW_END"
    harness.controller.handle_completed("FW_END", {"result": {
        "state": "READY_TO_REBOOT", "version": package.version}})
    assert harness.state is FirmwareUpdateState.WAITING_RECONNECT
    assert harness.controller.deadline.isActive()

    harness.controller.on_disconnected("reboot")
    harness.snapshot = replace(harness.snapshot, versions={
        **harness.snapshot.versions, "firmware": package.version, "build_id": package.build_id})
    harness.controller.reconcile_snapshot(harness.snapshot)
    assert harness.state is FirmwareUpdateState.VERIFYING
    harness.controller.handle_completed("FW_STATUS", _booted_status(package))
    assert harness.state is FirmwareUpdateState.COMPLETED
    assert harness.events[-1] == ("finished", FirmwareUpdateState.COMPLETED)
    assert harness.poll_intervals[-1] == 500
    assert not harness.controller.deadline.isActive()


def test_rollback_pending_keeps_polling_within_deadline(harness):
    harness.started()
    package = harness.package
    harness.controller.set_transaction(replace(
        harness.controller.transaction, state=FirmwareUpdateState.VERIFYING, target_partition="ota_1"))
    harness.snapshot = replace(harness.snapshot, versions={
        **harness.snapshot.versions, "firmware": package.version, "build_id": package.build_id})
    harness.controller.handle_completed("FW_STATUS", _booted_status(package, rollback_pending=True))
    assert harness.state is FirmwareUpdateState.VERIFYING
    assert "回滚" in harness.controller.transaction.message
    assert harness.controller.status_timer.isActive()
    harness.controller.poll_status()
    assert harness.commands[-1] == "FW_STATUS"


def test_deadline_waiting_reconnect_requests_rescan_then_fails(harness):
    harness.started()
    harness.controller.set_transaction(replace(
        harness.controller.transaction, state=FirmwareUpdateState.WAITING_RECONNECT))
    harness.controller.on_deadline()
    assert harness.state is FirmwareUpdateState.VERIFYING
    assert harness.events[-1] == ("rescan",)
    assert harness.controller.deadline.isActive()
    harness.controller.on_deadline()
    assert harness.state is FirmwareUpdateState.FAILED


def test_fw_end_timeout_verifies_instead_of_restarting(harness):
    harness.started()
    timeout = BootstrapError(BootstrapKind.READ_FAILED, "t", "FW_END timeout", error_name="TRANSPORT_TIMEOUT")
    assert harness.controller.handle_failed("FW_END", timeout)
    assert harness.state is FirmwareUpdateState.VERIFYING
    assert harness.events[-1] == ("rescan",)


def test_data_timeout_reconciles_offset_with_fw_status(harness):
    harness.started()
    timeout = BootstrapError(BootstrapKind.READ_FAILED, "t", "FW_DATA timeout", error_name="TRANSPORT_TIMEOUT")
    harness.controller.handle_failed("FW_DATA", timeout)
    assert harness.state is FirmwareUpdateState.CHECKING
    assert harness.commands[-1] == "FW_STATUS"


def test_disconnect_mid_transfer_pauses_without_deadline(harness):
    harness.started()
    harness.controller.set_transaction(replace(
        harness.controller.transaction, state=FirmwareUpdateState.TRANSFERRING, in_flight_size=256))
    harness.controller.on_disconnected("cable")
    assert harness.state is FirmwareUpdateState.PAUSED
    assert harness.controller.transaction.in_flight_size == 0
    assert not harness.controller.deadline.isActive()


def test_reconnect_of_another_device_stops_update(harness):
    harness.started()
    other = replace(harness.snapshot, identity={**harness.snapshot.identity, "serial": "OTHER"})
    harness.controller.reconcile_snapshot(other)
    assert harness.state is FirmwareUpdateState.FAILED
    assert "另一台设备" in harness.controller.transaction.message


def test_abort_guards_and_waits_for_in_flight_command(harness):
    harness.started()
    with pytest.raises(ValueError, match="重新连接"):
        harness.controller.abort(harness.snapshot, link_usable=False)
    harness.controller.abort(harness.snapshot, link_usable=True)
    assert harness.state is FirmwareUpdateState.ABORTING
    assert harness.commands[-1] == "FW_STATUS"  # abort waits for the in-flight request
    harness.controller.handle_completed("FW_STATUS", _status(harness.package, "IDLE"))
    assert harness.state is FirmwareUpdateState.PACKAGE_READY


def test_dismiss_only_from_resting_states(harness):
    harness.started()
    with pytest.raises(ValueError):
        harness.controller.dismiss()
    harness.controller.finish(FirmwareUpdateState.FAILED, "x")
    harness.controller.dismiss()
    assert harness.controller.transaction == FirmwareUpdateTransaction()
    assert harness.poll_intervals[-1] == 500


# -- every FAILED says why: the page shows 详情 only when technical is set -------

def _verifying(harness):
    harness.started()
    harness.controller.set_transaction(replace(
        harness.controller.transaction, state=FirmwareUpdateState.VERIFYING, target_partition="ota_1",
        received_size=harness.package.size))
    harness.snapshot = replace(harness.snapshot, versions={
        **harness.snapshot.versions, "firmware": harness.package.version, "build_id": harness.package.build_id})


def _fail_by(harness, how: str) -> None:
    c, package = harness.controller, harness.package
    if how == "another device":
        harness.started()
        c.reconcile_snapshot(replace(harness.snapshot, identity={**harness.snapshot.identity, "serial": "OTHER"}))
    elif how == "package context lost":
        harness.started()
        c.replace_silently(replace(c.transaction, package=None))
        c.handle_completed("FW_STATUS", _status(package, "IDLE"))
    elif how == "invalid response":
        harness.started()
        c.handle_completed("FW_STATUS", {"result": {}})
    elif how == "device reports FAILED":
        harness.started()
        c.replace_silently(replace(c.transaction, restart_failed=False))
        c.handle_completed("FW_STATUS", _status(package, "FAILED"))
    elif how == "another image finalizing":
        harness.started()
        payload = _status(package, "FINALIZING")
        payload["result"]["firmware_update"]["expected_version"] = "9.9.9"
        c.handle_completed("FW_STATUS", payload)
    elif how == "bad resume offset":
        harness.started()
        c.handle_completed("FW_STATUS", _status(package, "RECEIVING", package.size + 1))
    elif how == "target partition changed":
        harness.started()
        c.set_transaction(replace(c.transaction, target_partition="ota_0"))
        c.handle_completed("FW_STATUS", _status(package, "RECEIVING", 0))
    elif how == "rejected command":
        harness.started()
        c.handle_failed("FW_BEGIN", BootstrapError(BootstrapKind.READ_FAILED, "x", "", error_name="VALIDATION_FAILED"))
    elif how == "finalize deadline":
        harness.started()
        c.set_transaction(replace(c.transaction, state=FirmwareUpdateState.FINALIZING))
        c.on_deadline()
    elif how == "reconnect deadline twice":
        harness.started()
        c.set_transaction(replace(c.transaction, state=FirmwareUpdateState.WAITING_RECONNECT))
        c.on_deadline()
        c.on_deadline()
    elif how == "rollback never cleared":
        _verifying(harness)
        c.handle_completed("FW_STATUS", _booted_status(package, rollback_pending=True))
        c.on_deadline()
    elif how == "wrong partition after reboot":
        _verifying(harness)
        payload = _booted_status(package)
        payload["result"]["firmware_update"]["running_partition"] = "ota_0"
        c.handle_completed("FW_STATUS", payload)
    elif how == "a caller with no reason":
        harness.started()
        c.finish(FirmwareUpdateState.FAILED, "x")


FAILURES = ["another device", "package context lost", "invalid response", "device reports FAILED",
            "another image finalizing", "bad resume offset", "target partition changed", "rejected command",
            "finalize deadline", "reconnect deadline twice", "rollback never cleared",
            "wrong partition after reboot", "a caller with no reason"]


@pytest.mark.parametrize("how", FAILURES)
def test_every_failure_has_a_technical_reason(harness, how):
    _fail_by(harness, how)
    assert harness.state is FirmwareUpdateState.FAILED, how
    technical = harness.controller.transaction.technical
    assert technical.strip(), how
    # Each path explains itself; finish()'s fallback is only for a caller that did not.
    assert ("→ FAILED" in technical) == (how == "a caller with no reason"), (how, technical)


def test_rollback_wait_after_reboot_gets_the_confirm_window_and_says_what_the_device_waited_for(harness):
    _verifying(harness)
    payload = _booted_status(harness.package, rollback_pending=True)
    payload["result"]["firmware_update"]["confirm_wait"] = {"reason": "usb_not_mounted", "stuck": False}
    harness.controller.handle_completed("FW_STATUS", payload)
    assert harness.controller.deadline.interval() == 60_000
    harness.controller.on_deadline()
    technical = harness.controller.transaction.technical
    assert "60 s" in technical and "rollback_pending=True" in technical and "usb_not_mounted" in technical


def test_reconnect_restarts_the_deadline_instead_of_using_what_the_reboot_left(harness):
    harness.started()
    harness.controller.set_transaction(replace(
        harness.controller.transaction, state=FirmwareUpdateState.WAITING_RECONNECT, target_partition="ota_1"))
    harness.controller.deadline.start(1)        # almost spent by the reboot
    harness.controller.reconcile_snapshot(harness.snapshot)
    assert harness.state is FirmwareUpdateState.VERIFYING
    assert harness.controller.deadline.interval() == 15_000
    assert harness.controller.deadline.remainingTime() > 10_000
