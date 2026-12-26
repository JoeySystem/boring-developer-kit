"""Autosave in the window (ticket design ticket; design decision B).

No 保存到设备: what is typed goes to the device 2 s later; closing waits for
it; a failed write shows the "没保存上" banner; writing never locks the page.
`vm.autosave.flush()` stands for "the user stopped for 2 s".
"""
from __future__ import annotations

import copy

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox, QPushButton

from controller_config.autosave import AutosaveState
from controller_config.protocol.bootstrap import BootstrapError, BootstrapKind
from controller_config.transactions import ConfigTransactionState
from controller_config.views.mode_page import ModeStage
from notice_helpers import answer_warnings, pick
from test_session_recovery import session  # noqa: F401 - fixture
from test_write_transaction import _ack, _active_status


def _stage(window) -> ModeStage:
    return next(stage for stage in window.findChildren(ModeStage) if stage.isVisible())


def names(gateway) -> list[str]:
    return [command.name for command in gateway.commands]


def finish_write(vm, gateway):
    """VALIDATE ok -> SET ack -> ACTIVE -> read back the same."""
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    set_command = gateway.commands[-1]
    assert set_command.name == "SET_CONFIG"
    gateway.command_completed.emit("SET_CONFIG", _ack("SET_CONFIG"))
    generation = set_command.payload["base_generation"] + 1
    digest = set_command.payload["digest"]
    gateway.status_updated.emit(_active_status(vm.model.snapshot, digest, generation))
    gateway.command_completed.emit("GET_CONFIG", _ack("GET_CONFIG", {
        "generation": generation, "digest": digest, "config": copy.deepcopy(set_command.payload["config"])}))


def fail_validation(gateway):
    gateway.command_failed.emit("VALIDATE_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "设备命令执行失败", "VALIDATION_FAILED", error_name="VALIDATION_FAILED"))


def test_typing_in_a_key_is_written_by_itself(session):
    window, vm, gateway, *_ = session
    window._select_physical_control("key.9")
    assert not any(b.objectName() in {"modeBarSave", "modeBarPending"}
                   for b in _stage(window).bar.findChildren(QPushButton))
    window.findChild(QLineEdit, "mappingShortNameEditor").setText("自动写入")
    assert vm.autosave.status.state is AutosaveState.PENDING
    assert window._device_status.save_ring.isVisible()
    vm.autosave.flush()
    assert gateway.commands[-1].name == "VALIDATE_CONFIG"
    sent = gateway.commands[-1].payload["config"]
    assert any(m["short_name"] == "自动写入" for p in sent["profiles"] for m in p["mappings"]
               if m["control_id"] == "key.9")
    finish_write(vm, gateway)
    assert vm.autosave.status.state is AutosaveState.WRITTEN
    assert window._device_status.save_check.isVisible()


def test_a_shortcut_being_recorded_is_not_written_half_way(session):
    window, vm, gateway, *_ = session
    window._select_physical_control("key.9")
    window.findChild(QLineEdit, "mappingShortNameEditor").setText("录制中")
    window.findChild(QPushButton, "shortcutRecordButton").click()   # recording
    vm.autosave.flush()
    assert "VALIDATE_CONFIG" not in names(gateway)
    assert vm.autosave.status.state is AutosaveState.PENDING


def test_writing_never_locks_the_page(session):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "写入中")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    assert vm.write_transaction.state is ConfigTransactionState.WRITING
    window.render(vm.model)
    bar = _stage(window).bar
    assert bar.profile.isEnabled() and bar.state().right == "writing" and not bar.state().dimmed
    _stage(window).device.choose("key.9")   # choosing a key while writing
    name = window.findChild(QLineEdit, "mappingShortNameEditor")
    assert name is not None and name.isEnabled()
    name.setText("写入期间改的")
    assert vm.autosave.has_unwritten


def test_a_failed_write_shows_the_banner_and_retry_writes_again(session):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "会失败")
    vm.autosave.flush()
    fail_validation(gateway)
    banner = window._save_banner
    assert banner.is_shown() and banner.kind().value == "failed"
    assert window._device_status.save_ring.state() == "failed"
    assert vm.draft.is_dirty   # the edit is still here
    banner.button("retryAutosave").click()
    assert names(gateway).count("VALIDATE_CONFIG") == 2
    finish_write(vm, gateway)
    assert not banner.is_shown()


def test_a_conflict_is_read_again_and_my_changes_win_only_when_chosen(session, monkeypatch):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "我的改动")
    vm.autosave.flush()
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    gateway.command_failed.emit("SET_CONFIG", BootstrapError(
        BootstrapKind.READ_FAILED, "generation", "GENERATION_CONFLICT",
        error_name="GENERATION_CONFLICT", details={"current_generation": 9}))
    assert gateway.commands[-1].name == "GET_CONFIG"   # read the device again
    elsewhere = copy.deepcopy(snapshot.config)
    generation = snapshot.config_result["generation"] + 3
    device = {"generation": generation, "digest": "e" * 64}
    gateway.status_updated.emit({**vm.model.snapshot.status, "active": device, "pending": None})
    gateway.command_completed.emit("GET_CONFIG", _ack("GET_CONFIG", {**device, "config": elsewhere}))
    assert vm.write_transaction.state is ConfigTransactionState.CONFLICT
    assert window._save_banner.kind().value == "conflict"
    assert names(gateway).count("SET_CONFIG") == 1     # nothing overwritten by itself

    answer_warnings(monkeypatch, lambda *_args, **_kwargs: QMessageBox.Yes)
    window._save_banner.button("configurationWriteDetails").click()
    dialog = window.findChild(QDialog, "saveDetailsDialog")
    mine = next(b for b in dialog.findChildren(QPushButton) if b.text() == "用我的改动")
    mine.click()
    assert gateway.commands[-1].name == "VALIDATE_CONFIG"
    assert gateway.commands[-1].payload["config"]["profiles"][0]["name"] == "我的改动"
    assert vm.draft.base_generation == generation


def test_closing_within_two_seconds_writes_first_then_closes(session, monkeypatch, qtbot):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "关窗前")
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert window.findChild(QDialog, "autosaveCloseWait") is not None
    assert gateway.commands[-1].name == "VALIDATE_CONFIG"   # written now, without the 2 s
    closed = []
    monkeypatch.setattr(window, "close", lambda: closed.append(True))
    finish_write(vm, gateway)
    qtbot.waitUntil(lambda: closed == [True], timeout=1000)
    assert not vm.draft.is_dirty


def test_giving_up_on_the_wait_asks_to_export_or_discard(session, monkeypatch, qtbot):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "不等了")
    asked = []
    pick(monkeypatch, lambda title, _text, keys: asked.append(title) or "cancel")
    window.closeEvent(QCloseEvent())
    wait = window.findChild(QDialog, "autosaveCloseWait")
    wait.findChild(QPushButton, "autosaveCloseGiveUp").click()
    qtbot.waitUntil(lambda: bool(asked), timeout=1000)   # the close comes again and asks
    assert asked == ["本地草稿尚未导出"]
    assert vm.draft.is_dirty


def test_a_failure_while_waiting_to_close_asks_instead_of_losing_the_edit(session, monkeypatch, qtbot):
    window, vm, gateway, snapshot, _ = session
    vm.rename_profile(snapshot.active_profile_id, "关窗时失败")
    asked = []
    pick(monkeypatch, lambda title, _text, keys: asked.append(title) or "cancel")
    window.closeEvent(QCloseEvent())
    fail_validation(gateway)
    qtbot.waitUntil(lambda: bool(asked), timeout=1000)
    assert asked == ["本地草稿尚未导出"]
    assert vm.draft.is_dirty


def test_offline_the_capsule_ring_is_grey_and_still(session):
    window, vm, gateway, snapshot, _ = session
    gateway.disconnected.emit("unplugged")
    vm.rename_profile(snapshot.active_profile_id, "离线")
    vm.autosave.flush()
    assert vm.autosave.status.reason == "offline"
    ring = window._device_status.save_ring
    assert ring.isVisible() and ring.state() == "paused"
    assert not window._save_banner.is_shown()   # not a failure


def test_no_save_entries_are_left(session):
    window, vm, *_ = session
    for page in ("overview", "lighting"):
        vm.navigate(page)
        for name in ("modeBarSave", "modeBarPending", "savePreferencesToDevice",
                     "confirmConfigurationWrite", "savePreferencesDraft"):
            assert window.findChild(QPushButton, name) is None, (page, name)


def test_the_key_card_keeps_focus_and_cursor_when_it_is_committed(session, qtbot):
    window, vm, gateway, *_ = session
    window.resize(1280, 800)
    window.show()
    window._select_physical_control("key.9")
    name = window.findChild(QLineEdit, "mappingShortNameEditor")
    name.setFocus()
    qtbot.waitUntil(name.hasFocus, timeout=1000)
    name.setText("停手两秒")
    name.setCursorPosition(2)
    vm.autosave.flush()   # the 2 s are up: the card goes into the draft, then to the device
    assert gateway.commands[-1].name == "VALIDATE_CONFIG"
    name = window.findChild(QLineEdit, "mappingShortNameEditor")
    assert name.text() == "停手两秒"
    assert name.hasFocus() and name.cursorPosition() == 2


def test_a_write_in_flight_does_not_rebuild_the_card_or_stop_a_recording(session):
    window, vm, gateway, snapshot, _ = session
    window._select_physical_control("key.9")
    vm.rename_profile(snapshot.active_profile_id, "另一处改动")
    vm.autosave.flush()
    name = window.findChild(QLineEdit, "mappingShortNameEditor")
    record = window.findChild(QPushButton, "shortcutRecordButton")
    record.click()
    assert record.is_recording
    gateway.command_completed.emit("VALIDATE_CONFIG", _ack("VALIDATE_CONFIG"))
    gateway.command_completed.emit("SET_CONFIG", _ack("SET_CONFIG"))
    assert vm.write_transaction.state is ConfigTransactionState.PENDING
    assert window.findChild(QLineEdit, "mappingShortNameEditor") is name
    assert record.is_recording
    record.cancel_recording()
