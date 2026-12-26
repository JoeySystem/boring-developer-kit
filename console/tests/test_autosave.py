"""Autosave (design decision four rules B; ticket design ticket).

No 保存到设备: the draft goes to the device 2 s after the last edit. These
drive `MainViewModel` with the fake gateway and a short debounce.
"""
from __future__ import annotations

import copy
from dataclasses import replace

import pytest

import controller_config.autosave as autosave_module
from controller_config.autosave import AutosaveState
from controller_config.protocol.bootstrap import BootstrapError, BootstrapKind
from controller_config.transactions import ConfigTransactionState
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.viewmodels.main import MainViewModel
from test_normal_agent import GET, SET, device, readback
from test_write_transaction import FakeWriteGateway, _ack, _active_status

DEBOUNCE = 40


@pytest.fixture(autouse=True)
def short_debounce(monkeypatch):
    monkeypatch.setattr(autosave_module, "DEBOUNCE_MS", DEBOUNCE)
    monkeypatch.setattr(autosave_module, "RECONNECT_SETTLE_MS", DEBOUNCE)


@pytest.fixture
def connected(qtbot, contract):
    gateway = FakeWriteGateway()
    vm = MainViewModel(gateway, contract)
    snapshot = _power_v2_snapshot(contract, read_only=False)
    gateway.snapshot_ready.emit(snapshot)
    yield vm, gateway, snapshot
    vm.shutdown()


def names(gateway) -> list[str]:
    return [command.name for command in gateway.commands]


def rename(vm, snapshot, name: str) -> None:
    vm.rename_profile(snapshot.active_profile_id, name)


def wait_debounce(qtbot) -> None:
    qtbot.wait(DEBOUNCE * 3)


def finish_write(vm, gateway, snapshot, *, readback_config=None):
    """VALIDATE ok -> SET ack -> ACTIVE -> GET_CONFIG read back."""
    assert gateway.commands[-1].name == "VALIDATE_CONFIG"
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    finish_from_set(vm, gateway, readback_config=readback_config)


def finish_from_set(vm, gateway, *, readback_config=None):
    """SET_CONFIG was sent: ack it, activate, read back."""
    set_command = [command for command in gateway.commands if command.name == "SET_CONFIG"][-1]
    gateway.command_completed.emit("SET_CONFIG", _ack("SET_CONFIG"))
    digest = set_command.payload["digest"]
    generation = set_command.payload["base_generation"] + 1
    current = vm.model.snapshot
    gateway.status_updated.emit(_active_status(current, digest, generation))
    assert gateway.commands[-1].name == "GET_CONFIG"
    config = readback_config if readback_config is not None else copy.deepcopy(set_command.payload["config"])
    gateway.command_completed.emit("GET_CONFIG", _ack(
        "GET_CONFIG", {"generation": generation, "digest": digest, "config": config}))


def test_writes_once_two_seconds_after_the_last_edit(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    for index in range(5):
        rename(vm, snapshot, f"Name {index}")
        assert vm.autosave.status.state is AutosaveState.PENDING
        assert vm.autosave.status.reason == "debounce"
    assert "VALIDATE_CONFIG" not in names(gateway)
    assert vm.autosave.counting_down

    wait_debounce(qtbot)

    assert names(gateway).count("VALIDATE_CONFIG") == 1
    assert gateway.commands[-1].payload["config"]["profiles"][0]["name"] == "Name 4"
    assert vm.autosave.status.state is AutosaveState.WRITING
    finish_write(vm, gateway, snapshot)
    assert vm.autosave.status.state is AutosaveState.WRITTEN
    assert not vm.draft.is_dirty


def test_nothing_is_written_when_the_edit_was_undone(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    original = vm.draft.profile(snapshot.active_profile_id)["name"]
    rename(vm, snapshot, "Changed")
    rename(vm, snapshot, original)

    assert vm.autosave.status.state is AutosaveState.IDLE
    wait_debounce(qtbot)
    assert "VALIDATE_CONFIG" not in names(gateway)


def test_edits_while_writing_are_kept_and_go_out_as_one_more_copy(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    draft = vm.draft
    rename(vm, snapshot, "First")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    assert vm.write_transaction.state is ConfigTransactionState.WRITING
    for index in range(3):   # the page is not locked
        rename(vm, snapshot, f"Later {index}")
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 1   # one write at a time
    assert vm.autosave.status.state is AutosaveState.WRITING

    finish_from_set(vm, gateway)
    generation = vm.model.snapshot.config_result["generation"]

    # The first copy is in; the newer edits stay, on the new base, and go out next.
    assert vm.draft is draft
    assert vm.draft.base_generation == generation
    assert vm.draft.profile(snapshot.active_profile_id)["name"] == "Later 2"
    assert vm.autosave.status.state is not AutosaveState.WRITTEN
    assert names(gateway).count("VALIDATE_CONFIG") == 2
    assert gateway.commands[-1].payload["config"]["profiles"][0]["name"] == "Later 2"
    finish_write(vm, gateway, snapshot)
    assert vm.autosave.status.state is AutosaveState.WRITTEN
    assert names(gateway).count("SET_CONFIG") == 2


def test_written_only_when_the_readback_matches(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Candidate")
    vm.autosave.flush()
    wrong = copy.deepcopy(snapshot.config)
    finish_write(vm, gateway, snapshot, readback_config=wrong)

    assert vm.write_transaction.state is not ConfigTransactionState.ACTIVE
    assert vm.autosave.status.state is AutosaveState.FAILED
    assert vm.draft.is_dirty


def test_generation_conflict_reads_again_and_never_overwrites(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Mine")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    gateway.command_failed.emit("SET_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "generation", "GENERATION_CONFLICT",
        error_name="GENERATION_CONFLICT", details={"current_generation": 99}))

    assert vm.write_transaction.state is ConfigTransactionState.CONFLICT
    assert vm.autosave.status.state is AutosaveState.FAILED
    assert vm.autosave.status.reason == "conflict"
    assert gateway.commands[-1].name == "GET_CONFIG"   # read the device again
    assert vm.draft.is_dirty and vm.draft.profile(snapshot.active_profile_id)["name"] == "Mine"
    rename(vm, snapshot, "Mine, again")
    wait_debounce(qtbot)
    assert names(gateway).count("SET_CONFIG") == 1     # not overwritten by itself


def test_old_base_conflicts_before_anything_is_sent(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Mine")
    newer = replace(snapshot, config_result={**snapshot.config_result,
                                             "generation": snapshot.config_result["generation"] + 5})
    vm._model = replace(vm.model, snapshot=newer)   # the device moved on elsewhere
    vm.autosave.flush()

    assert vm.write_transaction.state is ConfigTransactionState.CONFLICT
    assert "VALIDATE_CONFIG" not in names(gateway)
    assert vm.autosave.status.reason == "conflict"


def test_failed_write_keeps_the_edits_and_retries_only_when_asked(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Will fail")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    gateway.command_failed.emit("SET_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "storage", "STORAGE_FAILURE", error_name="STORAGE_FAILURE"))

    assert vm.write_transaction.state is ConfigTransactionState.FAILED
    assert vm.autosave.status.state is AutosaveState.FAILED
    assert vm.autosave.status.reason == "failed"
    assert vm.draft.is_dirty
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 1   # the same content: not by itself

    vm.autosave.retry()   # 重试
    assert names(gateway).count("VALIDATE_CONFIG") == 2
    gateway.command_failed.emit("VALIDATE_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "rejected", "VALIDATION_FAILED", error_name="VALIDATION_FAILED"))
    assert vm.autosave.status.state is AutosaveState.FAILED

    rename(vm, snapshot, "Changed again")   # a new edit tries again by itself
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 3


def test_reconnecting_after_a_failure_tries_once_more(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Will fail")
    vm.autosave.flush()
    gateway.command_failed.emit("VALIDATE_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "timeout", "timeout", error_name="TRANSPORT_TIMEOUT"))
    assert vm.autosave.status.state is AutosaveState.FAILED

    gateway.disconnected.emit("gone")
    gateway.snapshot_ready.emit(snapshot)
    wait_debounce(qtbot)   # after the reconnect has settled

    assert names(gateway).count("VALIDATE_CONFIG") == 2


def test_offline_edits_wait_and_go_out_on_reconnect(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    gateway.disconnected.emit("gone")
    rename(vm, snapshot, "Offline edit")
    wait_debounce(qtbot)

    assert vm.autosave.status.state is AutosaveState.PENDING
    assert vm.autosave.status.reason == "offline"
    assert "VALIDATE_CONFIG" not in names(gateway)

    gateway.snapshot_ready.emit(snapshot)
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 1


def test_a_held_key_shows_as_writing_while_the_device_waits(qtbot, connected) -> None:
    """Bluetooth writes take 1-3 s, and a held key keeps the device from activating."""
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Slow")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    set_command = gateway.commands[-1]
    qtbot.wait(DEBOUNCE)   # no ACK yet: still writing
    assert vm.autosave.status.state is AutosaveState.WRITING
    gateway.command_completed.emit("SET_CONFIG", _ack("SET_CONFIG"))
    generation = set_command.payload["base_generation"] + 1
    gateway.status_updated.emit({
        **snapshot.status, "state": "PENDING_ACTIVATION", "inputs_neutral": False,
        "pending": {"generation": generation, "digest": set_command.payload["digest"]}})

    assert vm.autosave.status.state is AutosaveState.WRITING
    assert vm.autosave.status.reason == "waiting_release"
    qtbot.wait(DEBOUNCE * 2)
    assert vm.autosave.status.state is AutosaveState.WRITING
    assert names(gateway).count("SET_CONFIG") == 1


def test_unwritten_edits_are_reported_for_closing(qtbot, connected) -> None:
    vm, _gateway, snapshot = connected
    assert not vm.autosave.has_unwritten
    rename(vm, snapshot, "Before closing")
    assert vm.autosave.has_unwritten and vm.autosave.counting_down


def test_editor_hook_moves_the_open_editor_into_the_draft_first(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    calls = []

    def hook() -> bool:
        calls.append(True)
        vm.rename_profile(snapshot.active_profile_id, "From the editor")
        return True

    vm.autosave.set_editor_hook(hook)
    vm.autosave.note_edit(editor=True)
    wait_debounce(qtbot)

    assert calls == [True]
    assert names(gateway).count("VALIDATE_CONFIG") == 1   # no second 2 s for the hook's own change
    assert gateway.commands[-1].payload["config"]["profiles"][0]["name"] == "From the editor"


def test_editor_not_ready_waits_for_the_next_edit(qtbot, connected) -> None:
    vm, gateway, _snapshot = connected
    vm.autosave.set_editor_hook(lambda: False)   # recording a shortcut
    vm.autosave.note_edit(editor=True)
    wait_debounce(qtbot)
    assert "VALIDATE_CONFIG" not in names(gateway)
    assert vm.autosave.status.state is AutosaveState.PENDING


def test_status_light_keys_save_by_themselves(qtbot, contract) -> None:
    gateway = FakeWriteGateway()
    vm = MainViewModel(gateway, contract)
    snapshot = device(contract)
    gateway.normal_status = snapshot.status
    gateway.snapshot_ready.emit(snapshot)
    try:
        readback(gateway, "status_only")
        vm.normal_agent.edit("open_conversation")
        vm.autosave.note_edit()
        assert vm.autosave.status.state is AutosaveState.PENDING
        assert SET not in names(gateway)
        wait_debounce(qtbot)
        assert names(gateway).count(SET) == 1
        assert vm.autosave.status.state is AutosaveState.WRITING
        gets = names(gateway).count(GET)
        gateway.command_completed.emit(SET, _ack(SET, {}))
        assert names(gateway).count(GET) == gets + 1   # read back
        readback(gateway, "open_conversation")
        assert not vm.normal_agent.dirty
        assert vm.autosave.status.state in {AutosaveState.WRITING, AutosaveState.WRITTEN}
    finally:
        vm.shutdown()


def test_guides_write_after_the_copy_in_flight(qtbot, connected) -> None:
    vm, gateway, snapshot = connected
    rename(vm, snapshot, "Autosaved")
    vm.autosave.flush()
    rename(vm, snapshot, "From a guide")
    vm.write_now()   # does not raise while the first copy is written
    assert names(gateway).count("VALIDATE_CONFIG") == 1
    finish_write(vm, gateway, snapshot)

    assert names(gateway).count("VALIDATE_CONFIG") == 2   # right after, no 2 s
    assert gateway.commands[-1].payload["config"]["profiles"][0]["name"] == "From a guide"


# -- 写到一半拔线 ------------------

def _unplug_mid_countdown(vm, gateway, snapshot, qtbot):
    rename(vm, snapshot, "Unplugged edit")
    gateway.failure.emit(BootstrapKind.READ_FAILED, "读取设备失败", "[Errno 6] Device not configured")
    wait_debounce(qtbot)
    assert vm.autosave.status.reason == "offline"
    assert "连上后自动写入" in vm.autosave.status.message
    assert "VALIDATE_CONFIG" not in names(gateway)


def test_an_edit_unplugged_within_two_seconds_goes_out_after_the_reconnect_settles(qtbot, connected):
    vm, gateway, snapshot = connected
    _unplug_mid_countdown(vm, gateway, snapshot, qtbot)
    gateway.snapshot_ready.emit(snapshot)
    # The reconnect's own reads go first; the edit waits, it has not failed.
    assert "VALIDATE_CONFIG" not in names(gateway)
    assert vm.autosave.status.state is AutosaveState.PENDING
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 1
    finish_write(vm, gateway, snapshot)
    assert vm.autosave.status.state is AutosaveState.WRITTEN


def test_a_failed_write_after_a_reconnect_is_tried_once_more_by_itself(qtbot, connected):
    vm, gateway, snapshot = connected
    _unplug_mid_countdown(vm, gateway, snapshot, qtbot)
    gateway.snapshot_ready.emit(snapshot)
    wait_debounce(qtbot)
    timeout = BootstrapError(BootstrapKind.READ_FAILED, "timeout", "timeout", error_name="TRANSPORT_TIMEOUT")
    gateway.command_failed.emit("VALIDATE_CONFIG", timeout)
    assert vm.autosave.status.state is not AutosaveState.FAILED   # not 没保存上 yet
    wait_debounce(qtbot)
    assert names(gateway).count("VALIDATE_CONFIG") == 2
    gateway.command_failed.emit("VALIDATE_CONFIG", timeout)
    wait_debounce(qtbot)
    # Twice is enough: now the banner asks, and nothing more goes out by itself.
    assert vm.autosave.status.state is AutosaveState.FAILED
    assert names(gateway).count("VALIDATE_CONFIG") == 2
