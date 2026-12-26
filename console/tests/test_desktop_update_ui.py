from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QFileDialog, QLabel, QLineEdit, QPushButton, QWidget

from controller_config.app_release_summary import load_app_release_summary
from controller_config.desktop_update import UpdateStatus
from controller_config.build_identity import BuildIdentity
from controller_config.drafts import LocalDraft
from controller_config.firmware_update import FirmwareUpdateState, FirmwareUpdateTransaction
from controller_config.protocol.device_auth import DeviceTrustState
from controller_config.transactions import ConfigTransaction, ConfigTransactionState
from controller_config.update_recovery import UpdateRecoveryStore
from controller_config.viewmodels.main import MainViewModel
from controller_config.views.action_editor import ActionEditor
from controller_config.views.desktop_update import (
    DONE_BANNER, LAUNCH_FAILED_BANNER, NETWORK_REASON, OFFICIAL_DOWNLOAD_PAGE, READY_BANNER,
    UNFINISHED_BANNER, DesktopUpdateUi, _download_percent, friendly_reason,
)
from controller_config.views.ui.progress_ring import ProgressRing
from controller_config.views.ui.status_icon import StatusIcon
from controller_config.views.macro_editor import MacroEditor
from controller_config.views.main_window import MainWindow
from controller_config.views.preferences_editor import PreferencesEditor
from controller_config.views.prompt_library_editor import PromptLibraryEditor
from test_session_recovery import session
from test_write_transaction import FakeWriteGateway
from test_firmware_release import trust_test_signing_key


class FakeUpdater(QObject):
    changed = Signal(object)

    def __init__(self, prepare):
        super().__init__()
        self.status = UpdateStatus(state="idle")
        self.calls = []
        self.prepare = prepare

    def publish(self, state, **values):
        self.status = UpdateStatus(state=state, **values)
        self.changed.emit(self.status)

    def check(self):
        self.calls.append("check")
        self.publish("current")

    def download(self):
        self.calls.append("download")
        self.publish("downloading", version="0.2.0", received=25, total=100)

    def retry(self):
        {"download": self.download, "install": self.install}.get(self.status.retry_action, self.check)()

    def cancel(self):
        if self.status.state not in {'checking', 'downloading', 'ready'}:
            return
        self.calls.append("cancel")
        self.publish(
            "idle" if self.status.state == "ready" else "available",
            version="0.2.0",
        )

    def install(self):
        self.calls.append("install")
        if self.prepare():
            self.publish("installing", version="0.2.0")


@pytest.fixture
def update_session(session, tmp_path, monkeypatch):
    window, vm, gateway, snapshot, prompt_store = session
    capabilities = deepcopy(snapshot.capabilities)
    # These updater recovery cases model older firmware, not name operations.
    # The fake gateway does not answer automatic BLE_NAME_GET requests.
    capabilities.setdefault("features", {})["ble_name"] = False
    # Shortcut recovery exercises ordinary editable keys, not CODEX official controls.
    snapshot = replace(snapshot, capabilities=capabilities,
                       status={**snapshot.status, "operating_mode": "normal"},
                       trust=replace(snapshot.trust, state=DeviceTrustState.AUTHENTICATED))
    gateway.snapshot_ready.emit(snapshot)
    # Automatic artwork reads belong to the artwork flow, not update recovery.
    monkeypatch.setattr(vm, "refresh_screen_icon", lambda: None)
    monkeypatch.setattr(vm, "refresh_screen_glyphs", lambda *args: None)
    store = UpdateRecoveryStore(tmp_path / "recovery.json")
    identity = BuildIdentity("official")
    window._build_identity = identity
    ui = DesktopUpdateUi(window, store=store, build_identity=identity)
    window._desktop_update_ui = ui
    # 重启被拦下 asks in a dialog now: record it, answer 取消.
    import controller_config.views.desktop_update as module
    dialogs = []
    answers = []
    monkeypatch.setattr(module.notice, "choose", lambda _parent, title, text, buttons, **_kw: (
        dialogs.append((title, text, [label for _key, label in buttons])) or (answers.pop(0) if answers else "cancel")))
    monkeypatch.setattr(module.notice, "notify", lambda _parent, title, text, *_a, **_kw: dialogs.append((title, text, [])))
    ui.dialogs, ui.answers = dialogs, answers
    updater = FakeUpdater(ui.prepare_restart)
    ui.attach(updater)
    shutdown = []
    real_shutdown = vm.shutdown
    monkeypatch.setattr(vm, "shutdown", lambda: shutdown.append(True))
    yield window, vm, gateway, snapshot, prompt_store, ui, updater, shutdown
    ui.restart_prepared = True
    window._screen_icon_drafts.clear()
    window._screen_glyph_drafts.clear()
    real_shutdown()


def _restart_destination(source, contract, qtbot, monkeypatch, snapshot=None):
    old_window, _, _, original, prompt_store, old_ui, _, _ = source
    gateway = FakeWriteGateway()
    vm = MainViewModel(gateway, contract, prompt_library_store=prompt_store)
    monkeypatch.setattr(vm, "refresh_screen_icon", lambda: None)
    monkeypatch.setattr(vm, "refresh_screen_glyphs", lambda *args: None)
    gateway.snapshot_ready.emit(snapshot or original)
    identity = BuildIdentity("official")
    window = MainWindow(
        vm,
        language_manager=old_window._language_manager,
        build_identity=identity,
    )
    ui = DesktopUpdateUi(
        window,
        store=old_ui.store,
        build_identity=identity,
    )
    ui.dialogs, ui.answers = old_ui.dialogs, old_ui.answers
    window._desktop_update_ui = ui

    def cleanup(_):
        ui.restart_prepared = True
        vm.shutdown()

    qtbot.addWidget(window, before_close_func=cleanup)
    gateway.commands.clear()
    return window, vm, gateway, ui


def _card(window, vm) -> dict:
    """设置 → 更新, and the "电脑软件" card's parts."""
    window._settings_section = "updates"
    vm.navigate("settings")
    card = window.findChild(QWidget, "desktopUpdateCard")
    return {
        "card": card,
        "action": card.findChild(QPushButton, "checkDesktopUpdate"),
        "message": card.findChild(QLabel, "desktopUpdateInlineMessage"),
        "ring": card.findChild(ProgressRing, "desktopUpdateInlineProgress"),
        "failed": card.findChild(StatusIcon, "desktopUpdateInlineFailed"),
        "snooze": card.findChild(QPushButton, "snoozeDesktopUpdate"),
    }


def test_card_download_progress_cancel_and_restart(update_session):
    window, vm, _, _, _, ui, updater, shutdown = update_session
    ui.show_status(UpdateStatus(state="current"))
    updater.publish("available", version="0.2.0")
    assert window._nav_buttons['settings'].accessibleName() == 'Settings'
    card = _card(window, vm)
    assert card["action"].text() == "下载更新"
    assert card["message"].text() == "有新版本 0.2.0" and not card["message"].isHidden()
    assert not card["snooze"].isHidden()
    card["action"].click()
    assert updater.calls == ["download"]
    assert card["ring"].value() == 25 and not card["ring"].isHidden()
    assert card["action"].text() == "取消下载"
    assert card["action"].property("wallRole") == "plain"
    assert window.isEnabled()
    card["action"].click()
    assert updater.calls[-1] == "cancel"
    updater.publish("ready", version="0.2.0")
    assert card["action"].text() == "重启并更新"
    # The card's pill goes by wallRole: orange primary when ready, plain otherwise.
    assert card["action"].property("wallRole") == "primary"
    card["action"].click()
    assert shutdown == []  # Keep runtime alive until the installer requests quit.
    assert ui.restart_prepared
    assert ui.store.load()["workspace"]["page"] == vm.page
    assert not window.isEnabled()


@pytest.mark.parametrize(
    "choice, expected_close, expected_call",
    [
        ("install", False, "install"),
        ("discard", True, "cancel"),
        ("cancel", False, None),
    ],
)
def test_ready_update_requires_an_explicit_quit_choice(
    update_session, choice, expected_close, expected_call
):
    window, _, _, _, _, ui, updater, _ = update_session
    ui._confirm_ready_update_quit = lambda: choice
    updater.publish("ready", version="0.2.0")

    assert ui.handle_close_request() is expected_close
    if expected_call is None:
        assert updater.calls == []
        assert ui.status.state == "ready"
    else:
        assert updater.calls[-1] == expected_call


def test_main_window_does_not_quit_when_ready_update_choice_is_cancelled(
    update_session,
):
    window, _, _, _, _, ui, updater, shutdown = update_session
    ui._confirm_ready_update_quit = lambda: "cancel"
    updater.publish("ready", version="0.2.0")
    event = QCloseEvent()

    window.closeEvent(event)

    assert not event.isAccepted()
    assert updater.calls == []
    assert shutdown == []


@pytest.mark.parametrize("failure_state", ["failed", "ready"])
def test_installer_launch_failure_reenables_current_app_and_preserves_workspace(update_session, failure_state):
    window, vm, _, _, _, ui, updater, shutdown = update_session
    vm.rename_profile(vm.draft.config["active_profile"], "Still editable")
    before = deepcopy(vm.draft.config)
    assert ui.prepare_restart()
    updater.publish(failure_state, message="installer launch failed")
    assert window.isEnabled()
    assert not ui.restart_prepared
    assert shutdown == []
    assert vm.draft.config == before
    assert ui.store.load()["draft"]["candidate_config"] == before


def test_about_settings_exposes_explicit_check(update_session):
    window, vm, _, _, _, ui, updater, _ = update_session
    window._settings_section = "updates"
    vm.navigate("settings")
    button = window.findChild(QPushButton, "checkDesktopUpdate")
    inline = window.findChild(QLabel, "desktopUpdateInlineMessage")
    assert button is not None
    assert inline is not None and inline.isHidden()
    button.click()
    assert updater.calls == ["check"]
    assert ui.text == "软件：当前已是最新版本"
    assert inline.text() == "软件：当前已是最新版本"
    assert not inline.isHidden()

    window._select_settings_section("device")
    assert not window.findChild(QLabel, "desktopUpdateInlineMessage").isVisible()

    window._select_settings_section("updates")
    inline = window.findChild(QLabel, "desktopUpdateInlineMessage")
    assert inline is not None and not inline.isHidden()
    assert inline.text() == "软件：当前已是最新版本"


@pytest.mark.parametrize("kind", ["mapping", "preferences", "macro", "prompt", "automation", "workflow"])
def test_pending_editor_survives_fresh_window_without_device_write(update_session, contract, qtbot, monkeypatch, kind):
    window, vm, gateway, _, _, ui, _, _ = update_session
    if kind == "mapping":
        window._selected_control_id = "key.8"
        window.render(vm.model)
        editor = window._content.findChild(ActionEditor)
        editor.set_action({"type": "key", "usage": 17, "modifiers": [227]})
        window._content.findChild(QLineEdit, "mappingShortNameEditor").setText("新建任务")
    elif kind == "preferences":
        vm.navigate("lighting")
        window._content.findChild(PreferencesEditor)._haptic_duration.setValue(37)
    elif kind == "macro":
        window._sequences_page.selected_macro_id = vm.create_macro()
        vm.navigate("sequences")
        window._content.findChild(QLineEdit, "macroNameEditor").setText("Pending sequence")
        window._content.findChild(MacroEditor)._add_step("delay")
    elif kind == "workflow":
        from controller_config.views.actions import ActionsPage
        vm.navigate("actions")
        actions = window._content.findChild(ActionsPage)
        actions._new_workspace_workflow()
        editor = actions._workflow_page
        editor._name.setText("尚未保存的办公动作")
        editor._parameter.setText("/tmp/未完成的路径")
        editor._parameter_changed()
        vm.navigate("settings")
    elif kind == "automation":
        from controller_config.views.actions import ActionsPage
        vm.navigate("actions")
        actions = window._content.findChild(ActionsPage)
        actions.show_developer_lane(0)
        editor = actions._developer._automation_page
        editor._name.setText("未保存的脚本")
        editor._script_path.setText("/tmp/office-tool.py")
        editor._timeout.setValue(137)
        vm.navigate("lighting")
    else:
        vm.navigate("prompts")
        editor = window._content.findChild(PromptLibraryEditor)
        editor._select_direction(3)
        editor._name.setText("待保存提示词")
        editor._body.setPlainText("中文草稿\nKeep exact contents")
    pending = ui.capture_workspace()
    assert kind in pending
    gateway.commands.clear()
    assert ui.prepare_restart()
    assert gateway.commands == []
    restored_window, restored_vm, restored_gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    restored.restore_if_ready()
    after = restored.capture_workspace()
    assert after[kind] == pending[kind]
    assert restored_vm.page == vm.page
    assert restored_vm.draft.config == vm.draft.config
    assert restored_gateway.commands == []
    assert not ui.store.path.exists()


def test_mapping_inputs_survive_update_from_system_page(update_session, contract, qtbot, monkeypatch):
    window, vm, gateway, _, _, ui, updater, _ = update_session
    confirmed = deepcopy(vm.draft.config)
    window._selected_control_id = "key.8"
    window.render(vm.model)
    action = {"type": "key", "usage": 17, "modifiers": [227]}
    window._content.findChild(ActionEditor).set_action(action)
    window._content.findChild(QLineEdit, "mappingShortNameEditor").setText("更新验收临时")

    updater.publish("ready", version="0.2.0")
    window._activate_settings_navigation()
    assert vm.page == "settings"
    assert window._settings_section == "updates"
    assert window._current_mapping_card() is None
    gateway.commands.clear()
    ui.card_action()
    assert ui.restart_prepared
    saved = ui.store.load()["workspace"]["mapping"]
    assert saved["short_name"] == "更新验收临时"
    assert saved["action"] == action
    # Leaving Mode keeps the typing in the local draft (not on the device).
    expected = {"control_id": "key.8", "short_name": "更新验收临时", "action": action}
    assert vm.draft.mapping(vm.draft.config["active_profile"], "key.8") == expected
    assert vm.draft.is_dirty and confirmed != vm.draft.config
    assert gateway.commands == []

    window2, vm2, gateway2, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    restored.restore_if_ready()
    assert vm2.page == "settings"
    assert window2._settings_section == "updates"
    vm2.navigate("overview")
    assert window2._selected_control_id == "key.8"
    assert window2._content.findChild(QLineEdit, "mappingShortNameEditor").text() == "更新验收临时"
    assert window2._content.findChild(ActionEditor).action() == action
    # The kept local draft comes back too; still nothing was written to the device.
    assert vm2.draft.mapping(vm2.draft.config["active_profile"], "key.8") == expected
    assert vm2.draft.is_dirty
    assert gateway2.commands == []
    assert not ui.store.path.exists()


def test_update_does_not_capture_mapping_inputs_from_previous_device(update_session):
    window, vm, gateway, snapshot, _, ui, _, _ = update_session
    window._selected_control_id = "key.8"
    window.render(vm.model)
    window._content.findChild(QLineEdit, "mappingShortNameEditor").setText("上一台设备的输入")
    window._activate_settings_navigation()
    assert ui.capture_workspace()["mapping"]["short_name"] == "上一台设备的输入"

    gateway.disconnected.emit("device A unplugged")
    gateway.snapshot_ready.emit(replace(snapshot, identity={**snapshot.identity, "serial": "OTHER-DEVICE"}))
    assert vm.draft.serial == "OTHER-DEVICE"
    assert "mapping" not in ui.capture_workspace()


@pytest.mark.parametrize("blocker", ["writing", "unknown", "image_draft", "maintenance"])
def test_unsafe_restart_is_blocked_without_saving_or_shutting_down(update_session, monkeypatch, blocker):
    window, vm, _, _, _, ui, _, shutdown = update_session
    if blocker in {"writing", "unknown"}:
        vm._write_transaction = ConfigTransaction(
            ConfigTransactionState.WRITING if blocker == "writing" else ConfigTransactionState.UNKNOWN
        )
    elif blocker == "image_draft":
        window._screen_icon_drafts["home"] = SimpleNamespace(is_dirty=True)
    else:
        vm._firmware.replace_silently(FirmwareUpdateTransaction(FirmwareUpdateState.TRANSFERRING))
    assert not ui.prepare_restart()
    assert ui.dialogs[-1][0] == "暂时不能重启更新"
    assert shutdown == []
    assert not ui.store.path.exists()
    assert window.isEnabled()
    vm._firmware.replace_silently(FirmwareUpdateTransaction())
    window._screen_icon_drafts.clear()


def test_failed_draft_save_cancels_restart(update_session, monkeypatch):
    window, _, _, _, _, ui, _, shutdown = update_session
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(ui.store, "save", fail)
    assert not ui.prepare_restart()
    assert shutdown == []
    assert "disk full" in ui.dialogs[-1][1]
    assert window.isEnabled()


@pytest.mark.parametrize("conflict", ["device", "config"])
def test_recovery_conflict_keeps_file_and_current_workspace(update_session, contract, qtbot, monkeypatch, conflict):
    _, vm, _, snapshot, _, ui, _, _ = update_session
    vm.rename_profile(snapshot.active_profile_id, "Recovery draft")
    assert ui.prepare_restart()
    if conflict == "device":
        snapshot = replace(snapshot, identity={**snapshot.identity, "serial": "OTHER-DEVICE"})
    else:
        config = deepcopy(snapshot.config)
        config["profiles"][0]["name"] = "Device changed"
        snapshot = replace(snapshot, config_result={**snapshot.config_result, "config": config})
    window, fresh_vm, gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch, snapshot)
    before = deepcopy(fresh_vm.draft.config)
    restored.restore_if_ready()
    assert fresh_vm.draft.config == before
    assert gateway.commands == []
    assert ui.store.path.exists()
    assert restored._pending


@pytest.mark.parametrize("page", ["lighting", "prompts", "actions"])
def test_recovery_never_overwrites_new_pending_editor_input(update_session, contract, qtbot, monkeypatch, page):
    window, vm, _, _, _, ui, _, _ = update_session
    vm.navigate(page)
    if page == "lighting":
        window._content.findChild(PreferencesEditor)._haptic_duration.setValue(37)
    elif page == "actions":
        from controller_config.views.actions import ActionsPage
        actions = window._content.findChild(ActionsPage)
        actions.show_developer_lane(0)
        actions._developer._automation_page._timeout.setValue(137)
    else:
        window._content.findChild(PromptLibraryEditor)._body.setPlainText("更新前的输入")
    assert ui.prepare_restart()
    window, fresh_vm, _, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    fresh_vm.navigate(page)
    if page == "lighting":
        window._content.findChild(PreferencesEditor)._haptic_duration.setValue(91)
    elif page == "actions":
        actions = window._content.findChild(ActionsPage)
        actions.show_developer_lane(0)
        actions._developer._automation_page._timeout.setValue(91)
    else:
        window._content.findChild(PromptLibraryEditor)._body.setPlainText("重启后刚输入的内容")
    before = restored.capture_workspace()
    restored.restore_if_ready()
    assert restored.capture_workspace() == before
    assert restored.store.path.exists()
    assert restored._pending


@pytest.mark.parametrize("cached_kind", ["other_device", "old_generation"])
def test_cached_inactive_dirty_draft_blocks_update_restart(update_session, contract, cached_kind):
    window, vm, _, snapshot, _, ui, _, shutdown = update_session
    if cached_kind == "other_device":
        old_snapshot = replace(snapshot, identity={**snapshot.identity, "serial": "CACHED-OTHER-DEVICE"})
    else:
        old_snapshot = replace(snapshot, config_result={
            **snapshot.config_result, "generation": snapshot.config_result["generation"] - 1,
        })
    cached = LocalDraft.from_snapshot(old_snapshot, contract)
    cached.rename_profile(old_snapshot.active_profile_id, "Do not lose cached draft")
    vm._drafts[cached.key] = cached
    assert not ui.prepare_restart()
    assert shutdown == []
    assert not ui.store.path.exists()
    assert window.isEnabled()
    assert cached.is_dirty
    assert vm._drafts[cached.key] is cached
    del vm._drafts[cached.key]


def test_current_dirty_draft_in_cache_is_saved_and_allows_restart(update_session):
    _, vm, _, snapshot, _, ui, _, shutdown = update_session
    vm.rename_profile(snapshot.active_profile_id, "Current cached draft")
    assert vm._drafts[vm.draft.key] is vm.draft
    assert vm.draft.is_dirty
    assert ui.prepare_restart()
    assert shutdown == []
    assert ui.store.load()["draft"]["candidate_config"] == vm.draft.config


def test_english_update_card_translates_dynamic_version_progress_and_restart(update_session):
    window, _, _, _, _, ui, updater, _ = update_session
    window._language_manager.set_language("en_US")
    try:
        updater.publish("available", version="0.2.7")
        assert "0.2.7" in ui.text
        assert ui.text.isascii()
        assert "download" in ui.action_text.lower()
        updater.publish("downloading", version="0.2.7", received=21, total=84)
        assert "0.2.7" in ui.text
        assert ui.text.isascii()
        assert _download_percent(ui.status) == 25
        assert "cancel" in ui.action_text.lower()
        updater.publish("ready", version="0.2.7")
        assert ui.text.isascii()
        assert "restart" in ui.action_text.lower()
    finally:
        window._language_manager.set_language("zh_CN")


def _saved_workspace_for_export(update_session, contract, qtbot, monkeypatch, *, malformed=False):
    _, vm, _, snapshot, _, ui, _, _ = update_session
    if malformed:
        ui.store.path.write_bytes(b'{"workspace": "unfinished')
    else:
        vm.rename_profile(snapshot.active_profile_id, "Retained recovery")
        ui.store.save(snapshot, vm.draft, ui.capture_workspace())
    other_device = replace(snapshot, identity={**snapshot.identity, "serial": "EXPORT-OTHER-DEVICE"})
    return _restart_destination(update_session, contract, qtbot, monkeypatch, other_device)


def test_malformed_recovery_is_not_overwritten_by_another_update(update_session, contract, qtbot, monkeypatch):
    window, _, gateway, ui = _saved_workspace_for_export(update_session, contract, qtbot, monkeypatch, malformed=True)
    original = ui.store.path.read_bytes()
    assert ui._recovery_error
    banner = ui._recovery_banner
    assert banner is not None and banner.button("updateWorkspaceMore") is not None
    assert not ui.prepare_restart()
    assert ui.store.path.read_bytes() == original
    assert window.isEnabled()
    assert gateway.commands == []


def test_canceling_recovery_export_retains_pending_workspace(update_session, contract, qtbot, monkeypatch):
    _, _, _, ui = _saved_workspace_for_export(update_session, contract, qtbot, monkeypatch)
    original = ui.store.path.read_bytes()
    pending = deepcopy(ui._pending)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    ui.export_saved_workspace()
    assert ui.store.path.read_bytes() == original
    assert ui._pending == pending
    assert ui.blocked_reason()


@pytest.mark.parametrize("malformed", [False, True])
def test_export_preserves_exact_recovery_bytes_and_releases_auto_restore(update_session, contract, qtbot, monkeypatch, tmp_path, malformed):
    _, _, _, ui = _saved_workspace_for_export(update_session, contract, qtbot, monkeypatch, malformed=malformed)
    original = ui.store.path.read_bytes()
    exported = tmp_path / "manually-retained-workspace.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(exported), "JSON (*.json)"))
    ui.export_saved_workspace()
    assert exported.read_bytes() == original
    assert not ui.store.path.exists()
    assert ui._pending is None
    assert not ui._recovery_error
    assert ui._recovery_banner is None
    assert ui.window._banners.find(DONE_BANNER) is not None
    assert ui.blocked_reason() == ""


def test_failed_recovery_export_retains_original_and_pending_state(update_session, contract, qtbot, monkeypatch, tmp_path):
    _, _, _, ui = _saved_workspace_for_export(update_session, contract, qtbot, monkeypatch)
    original = ui.store.path.read_bytes()
    pending = deepcopy(ui._pending)
    exported = tmp_path / "failed-export.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(exported), "JSON (*.json)"))
    def fail_copy(*args):
        raise OSError("export disk full")
    monkeypatch.setattr("controller_config.views.desktop_update.shutil.copyfile", fail_copy)
    ui.export_saved_workspace()
    assert ui.store.path.read_bytes() == original
    assert ui._pending == pending
    assert ui.blocked_reason()
    assert "export disk full" in ui._recovery_banner.text()


def test_manual_async_current_stays_visible_background_current_is_quiet(update_session, monkeypatch):
    window, _, _, _, _, ui, updater, _ = update_session
    window.show()
    window._select_settings_section('updates')
    updater.publish('current')
    assert window.findChild(QLabel, 'desktopUpdateInlineMessage').isHidden()
    monkeypatch.setattr(updater, 'check', lambda: updater.publish('checking'))
    ui.check()
    updater.publish('current')
    assert ui.text == '软件：当前已是最新版本'
    inline = window.findChild(QLabel, 'desktopUpdateInlineMessage')
    assert inline.text() == '软件：当前已是最新版本'
    assert not inline.isHidden()


def test_manual_current_supersedes_successful_workspace_recovery_message(
        update_session, contract, qtbot, monkeypatch):
    _, vm, _, snapshot, _, ui, _, _ = update_session
    vm.rename_profile(snapshot.active_profile_id, "Recovered draft")
    assert ui.prepare_restart()

    window2, _, gateway, restored = _restart_destination(
        update_session, contract, qtbot, monkeypatch)
    restored.restore_if_ready()
    assert gateway.commands == []
    assert restored._pending is None
    # A green check that goes by itself, and nothing left behind (the old
    # line was never cleared and stayed under every page).
    done = window2._banners.find(DONE_BANNER)
    assert done is not None and done.text() == '已恢复更新前的本地草稿'
    assert done._timeout_ms
    assert restored._recovery_message == ''

    updater = FakeUpdater(restored.prepare_restart)
    restored.attach(updater)
    monkeypatch.setattr(updater, 'check', lambda: updater.publish('checking'))
    restored.check()
    assert restored.text == '正在检查应用更新…'
    updater.publish('current')
    assert restored.text == '软件：当前已是最新版本'


@pytest.mark.parametrize(
    ('state', 'values', 'expected'),
    [
        ('available', {'version': '0.2.0'}, '有新版本 0.2.0'),
        ('failed', {'message': 'network unavailable'}, '更新未完成\n' + NETWORK_REASON),
    ],
)
def test_manual_terminal_result_is_not_masked_by_successful_recovery_message(
        update_session, monkeypatch, state, values, expected):
    _, _, _, _, _, ui, updater, _ = update_session
    ui._recovery_message = '已恢复更新前的本地草稿；尚未写入设备。'
    monkeypatch.setattr(updater, 'check', lambda: updater.publish('checking'))
    ui.check()
    updater.publish(state, **values)
    assert ui.text == expected


@pytest.mark.parametrize('recovery_state', ['pending', 'failed'])
def test_manual_current_keeps_unresolved_recovery_visible_and_actionable(
        update_session, monkeypatch, recovery_state):
    _, _, _, _, _, ui, updater, _ = update_session
    message = '更新前的草稿尚未恢复，请连接原设备。'
    ui._recovery_message = message
    if recovery_state == 'pending':
        ui._pending = {'device': {'serial': 'ORIGINAL-DEVICE'}}
    else:
        ui._recovery_error = True
    ui.show_status(ui.status)
    monkeypatch.setattr(updater, 'check', lambda: updater.publish('checking'))
    ui.check()
    updater.publish('current')
    assert ui.text == '软件：当前已是最新版本'
    banner = ui._recovery_banner
    assert banner is not None and banner.text() == message
    assert banner.button('updateWorkspaceMore') is not None
    assert (banner.button('restoreUpdateWorkspace') is not None) == (recovery_state == 'pending')
    assert ui.blocked_reason()


def test_snooze_and_manual_check_ready_state(update_session, tmp_path, monkeypatch):
    from controller_config.update_reminders import UpdateReminders
    from PySide6.QtCore import QSettings
    window, _, _, _, _, ui, updater, _ = update_session
    window.show()
    assert not ui._reminder_timer.isActive()
    now = [1000.]
    ui.reminders = UpdateReminders(QSettings(str(tmp_path/'pause.ini'), QSettings.IniFormat), clock=lambda: now[0])
    updater.publish('available', version='0.2.0')
    assert ui._snooze_visible
    ui.snooze_update()
    assert not ui._line_visible and not ui._snooze_visible
    assert ui._reminder_timer.isActive()
    updater.publish('available', version='0.2.0')
    assert not ui._line_visible
    monkeypatch.setattr(updater, 'check', lambda: updater.publish('available', version='0.2.0'))
    ui.check()
    assert ui._line_visible
    updater.publish('ready', version='0.2.0')
    assert not ui._reminder_timer.isActive()
    assert ui.action_text == '重启并更新'
    assert window._nav_buttons['settings'].accessibleName() == 'Settings'


def test_update_notifications_never_resize_editor(update_session):
    window, _, _, _, _, ui, updater, _ = update_session
    window.resize(1100, 700)
    window.show()
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    before = window._content.geometry()
    updater.publish('available', version='0.2.0')
    QApplication.processEvents()
    assert window._content.geometry() == before
    updater.publish('current')
    QApplication.processEvents()
    assert window._content.geometry() == before


@pytest.mark.parametrize('result', ['current', 'failed'])
def test_manual_check_joins_inflight_background_request(update_session, result):
    window, _, _, _, _, ui, updater, _ = update_session
    window._select_settings_section('updates')
    updater.publish('checking')
    ui.check()
    updater.publish(result, message='network unavailable' if result == 'failed' else '')
    inline = window.findChild(QLabel, 'desktopUpdateInlineMessage')
    assert inline is not None and not inline.isHidden()
    failed = window.findChild(StatusIcon, 'desktopUpdateInlineFailed')
    if result == 'current':
        assert inline.text() == '软件：当前已是最新版本'
        assert failed.isHidden()
    else:
        # A failure keeps its place in the card: orange triangle, 重新检查 in the corner.
        assert not failed.isHidden()
        assert window.findChild(QPushButton, 'checkDesktopUpdate').text() == '重新检查'
    assert updater.calls == []


def test_cancelled_download_does_not_expose_later_background_error(update_session):
    _, _, _, _, _, ui, updater, _ = update_session
    updater.publish('available', version='0.2.0')
    ui.activate()
    updater.cancel()
    updater.publish('checking')
    updater.publish('failed', message='network unavailable')
    assert not ui._line_visible


def test_snooze_releases_native_offer_and_allows_newer_release(update_session, tmp_path):
    from controller_config.desktop_update_macos import MacDesktopUpdater
    from controller_config.update_reminders import UpdateReminders
    from PySide6.QtCore import QSettings
    _, _, _, _, _, ui, _, _ = update_session
    ui.reminders = UpdateReminders(QSettings(str(tmp_path/'native-pause.ini'), QSettings.IniFormat))
    native = MacDesktopUpdater({}, lambda: True)
    ui.attach(native)
    choices = []
    native._version = '0.2.0'
    native._download_reply = choices.append
    native._publish('available')
    ui.snooze_update()
    assert choices == [2]  # Sparkle DISMISS, never permanent SKIP.
    assert native._download_reply is None
    assert not ui._line_visible
    native._download_reply = choices.append
    native._publish('available')
    assert choices == [2, 2]
    native._version = '0.3.0'
    native._download_reply = choices.append
    native._publish('available')
    assert ui.window._nav_buttons['settings'].accessibleName() == 'Settings'
    assert native._download_reply is not None


@pytest.mark.parametrize('language', ['zh_CN', 'en_US', 'ja_JP'])
def test_both_reminders_fit_small_window_in_all_languages(update_session, qtbot, language, tmp_path):
    from PySide6.QtWidgets import QApplication
    from test_firmware_reminder_ui import offer
    window, vm, gateway, snapshot, store, ui, updater, _ = update_session
    firmware_ui, _ = offer((window, vm, gateway, snapshot, store))
    window._language_manager.set_language(language)
    window.resize(1100, 700)
    window.show()
    updater.publish('available', version='0.2.0')
    QApplication.processEvents()
    button = window._nav_buttons['settings']
    assert button.accessibleName() == 'Settings'
    assert button.property('firmwareUpdateAvailable') is True
    assert not button.firmware_notice_visible()
    assert button.fontMetrics().horizontalAdvance(button.text()) < button.width()
    assert button.parentWidget().rect().contains(button.geometry())
    # The device firmware has no strip of its own any more.
    assert not window.findChildren(QWidget, 'updateNoticeArea') and not hasattr(firmware_ui, 'row')
    # The screenshot stays in the test's own folder, not in the repository.
    assert window.grab().save(str(tmp_path / f'controlled-navigation-{language}.png'))


def test_about_button_dispatches_manual_update_request(update_session, qtbot):
    from PySide6.QtCore import Qt
    window, vm, _, _, _, ui, updater, _ = update_session
    window._settings_section = 'updates'
    vm.navigate('settings')
    window.show()
    button = window.findChild(QPushButton, 'checkDesktopUpdate')
    qtbot.mouseClick(button, Qt.LeftButton)
    assert updater.calls == ['check']
    inline = window.findChild(QLabel, 'desktopUpdateInlineMessage')
    assert inline is not None and not inline.isHidden()
    assert inline.text() == '软件：当前已是最新版本'


def test_check_feedback_updates_both_cached_settings_pages(update_session, qtbot):
    window, _, _, _, _, ui, updater, _ = update_session
    # 检查更新现在只在「更新」这一组；离开再回来，留着的那一页仍然要收到结果。
    window._select_settings_section('updates')
    window._select_settings_section('system')
    window._select_settings_section('updates')
    labels = window.findChildren(QLabel, 'desktopUpdateInlineMessage')
    assert len(labels) == 1
    window.show()
    qtbot.waitUntil(lambda: any(b.isVisible() for b in window.findChildren(QPushButton, 'checkDesktopUpdate')))
    qtbot.mouseClick(next(b for b in window.findChildren(QPushButton, 'checkDesktopUpdate') if b.isVisible()), Qt.LeftButton)
    assert updater.calls == ['check']
    assert all(label.text() == '软件：当前已是最新版本' and not label.isHidden() for label in labels)


@pytest.mark.parametrize('previous', ['idle', 'current'])
def test_deferred_native_check_does_not_settle_on_previous_status(update_session, monkeypatch, previous):
    window, _, _, _, _, ui, updater, _ = update_session
    window._select_settings_section('updates')
    updater.publish(previous)
    # Sparkle checkForUpdates returns before its checking callback is delivered.
    monkeypatch.setattr(updater, 'check', lambda: None)
    ui.check()
    updater.publish('checking')
    updater.publish('current')
    assert ui.text == '软件：当前已是最新版本'
    inline = window.findChild(QLabel, 'desktopUpdateInlineMessage')
    assert inline is not None and not inline.isHidden()
    assert inline.text() == '软件：当前已是最新版本'


@pytest.mark.parametrize('cancelled_state', ['idle', 'available'])
def test_transfer_cancel_clears_user_error_marker_without_check_callback(update_session, cancelled_state):
    _, _, _, _, _, ui, updater, _ = update_session
    updater.publish('available', version='0.2.0')
    ui.activate()
    updater.publish(cancelled_state)
    # Sparkle's scheduled checks need not call its user-initiated checking delegate.
    updater.publish('failed', message='background unavailable')
    assert not ui._line_visible


@pytest.mark.parametrize('state', ['available', 'ready', 'downloading'])
def test_update_navigation_never_downloads_or_installs(update_session, qtbot, state):
    window, vm, _, _, _, ui, updater, _ = update_session
    updater.publish(state, version='0.2.0')
    window._activate_settings_navigation()
    assert vm.page == 'settings'
    assert window._settings_section == 'updates'
    assert updater.calls == []
    updater.publish('ready', version='0.2.0')
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    assert updater.calls == []
    assert window.isEnabled()
    ui.card_action()
    assert updater.calls == ['install']


@pytest.mark.parametrize('action, label', [('check', '重新检查'), ('download', '重试下载'), ('install', '重试安装')])
def test_retry_shows_reason_and_dispatches_correct_stage(update_session, action, label):
    _, _, _, _, _, ui, updater, _ = update_session
    updater.publish('ready' if action == 'install' else 'failed', version='0.2.0',
                    message='Connection interrupted', retry_action=action)
    ui.show_status(updater.status, force=True)
    # Not Sparkle's English: our own sentence.
    assert 'Connection interrupted' not in ui.text and NETWORK_REASON in ui.text
    assert ui.action_text == label
    ui.card_action()
    assert updater.calls == [action]


def test_updater_that_never_starts_says_so_with_retry_and_website(update_session):
    from controller_config import desktop_update_windows
    window, _, _, _, _, ui, updater, shutdown = update_session
    opened = []
    ui._url_opener = opened.append
    assert ui.prepare_restart()
    updater.publish('ready', version='0.3.4', retry_action='install',
                    message=desktop_update_windows.LAUNCH_FAILED_MESSAGE)
    assert window.isEnabled() and shutdown == []
    assert window._banners.find(READY_BANNER) is None
    banner = window._banners.find(LAUNCH_FAILED_BANNER)
    assert banner is not None and banner.text() == '无法启动更新程序'
    # The card keeps the whole sentence, website included (not swapped for the network one).
    assert desktop_update_windows.LAUNCH_FAILED_MESSAGE in ui.text
    assert ui.action_text == '重试安装'
    banner.button('openDesktopUpdateWebsite').click()
    assert [url.toString() for url in opened] == [OFFICIAL_DOWNLOAD_PAGE]
    banner.button('retryDesktopUpdateInstall').click()
    assert updater.calls == ['install']
    assert window._banners.find(LAUNCH_FAILED_BANNER) is None


def test_closed_launch_failure_banner_stays_closed_until_the_next_failure(update_session):
    from controller_config import desktop_update_windows
    window, vm, _, _, _, ui, updater, _ = update_session
    failed = dict(version='0.3.4', retry_action='install', message=desktop_update_windows.LAUNCH_FAILED_MESSAGE)
    updater.publish('ready', **failed)
    ui._launch_failed_banner.dismiss()
    assert ui._launch_failed_banner is None
    vm.navigate('settings')
    ui.refresh_location()
    assert ui._launch_failed_banner is None
    updater.publish('installing', version='0.3.4')
    updater.publish('ready', **failed)
    assert ui._launch_failed_banner is not None


def test_launch_failure_copy_in_english(update_session):
    from controller_config import desktop_update_windows
    window, _, _, _, _, ui, updater, _ = update_session
    window._language_manager.set_language('en_US')
    updater.publish('ready', version='0.3.4', retry_action='install',
                    message=desktop_update_windows.LAUNCH_FAILED_MESSAGE)
    ui.show_status(updater.status, force=True)
    assert "Couldn't start the updater. Try installing again" in ui.text
    banner = window._banners.find(LAUNCH_FAILED_BANNER)
    assert banner.text() == "Couldn't start the updater"
    assert banner.button('openDesktopUpdateWebsite').text() == 'Download from website'


@pytest.mark.parametrize('target', ['0.3.4', ''])
def test_start_after_unfinished_update_points_to_website(update_session, qtbot, target):
    window, _, _, _, _, ui, _, _ = update_session
    opened = []
    second = DesktopUpdateUi(window, store=ui.store, build_identity=ui.build_identity,
                             unfinished_update=lambda: target, url_opener=opened.append)
    qtbot.waitUntil(lambda: True)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    banner = window._banners.find(UNFINISHED_BANNER)
    if not target:
        assert banner is None
        return
    assert banner.text() == '更新没有装上，请从官网下载安装'
    banner.button('openUnfinishedUpdateWebsite').click()
    assert [url.toString() for url in opened] == [OFFICIAL_DOWNLOAD_PAGE]
    second.restart_prepared = True


def test_unfinished_update_check_is_windows_only(update_session, monkeypatch):
    import controller_config.views.desktop_update as module
    window, _, _, _, _, ui, _, _ = update_session
    assert ui._unfinished_update is None  # the tests run on macOS/Linux: no Windows record
    monkeypatch.setattr(module.sys, 'platform', 'win32')
    from controller_config import desktop_update_windows
    windows = DesktopUpdateUi(window, store=ui.store, build_identity=ui.build_identity)
    assert windows._unfinished_update is desktop_update_windows.take_unfinished_update
    windows._unfinished_update = lambda: ''
    windows.restart_prepared = True


@pytest.mark.parametrize('installed', [True, False])
def test_recovery_confirms_actual_running_version(update_session, contract, qtbot, monkeypatch, installed):
    import controller_config.views.desktop_update as module
    _, _, _, _, _, ui, updater, _ = update_session
    updater.publish('ready', version=module.__version__ if installed else '99.0.0')
    assert ui.prepare_restart()
    window2, _, gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    restored.restore_if_ready()
    assert ('更新完成' if installed else '仍在运行原版本') in window2._banners.find(DONE_BANNER).text()
    assert gateway.commands == []
    assert not restored.store.path.exists()


def test_new_workflow_input_prevents_recovery_overwrite(update_session, contract, qtbot, monkeypatch):
    from controller_config.views.actions import ActionsPage
    _, _, _, _, _, ui, _, _ = update_session
    assert ui.prepare_restart()
    window, vm, gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    vm.navigate('actions')
    actions = window._content.findChild(ActionsPage)
    actions._new_workspace_workflow()
    actions._workflow_page._name.setText('重开后新输入')
    restored.restore_if_ready()
    assert actions._workflow_page._name.text() == '重开后新输入'
    assert restored._pending
    assert restored.store.path.exists()
    assert gateway.commands == []


def test_cached_editors_restore_together_from_settings(update_session, contract, qtbot, monkeypatch):
    from controller_config.views.actions import ActionsPage
    window, vm, _, _, _, ui, _, _ = update_session
    vm.navigate('lighting')
    window._content.findChild(PreferencesEditor)._haptic_duration.setValue(37)
    vm.navigate('prompts')
    prompt = window._content.findChild(PromptLibraryEditor)
    prompt._select_direction(3)
    prompt._name.setText('后台页面的草稿')
    prompt._body.setPlainText('保留正文')
    vm.navigate('actions')
    actions = window._content.findChild(ActionsPage)
    actions._new_workspace_workflow()
    actions._workflow_page._name.setText('动作草稿')
    vm.navigate('settings')
    before = ui.capture_workspace()
    assert ui.prepare_restart()
    _, vm2, gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    restored.restore_if_ready()
    after = restored.capture_workspace()
    for kind in ('preferences', 'prompt', 'workflow', 'actions_section'):
        assert after[kind] == before[kind]
    assert vm2.page == 'settings'
    assert gateway.commands == []


@pytest.mark.parametrize('queued', [True, False])
def test_running_or_queued_task_blocks_restart(update_session, monkeypatch, queued):
    from controller_config.views.actions import ActionsPage
    window, vm, _, _, _, ui, _, _ = update_session
    vm.navigate('actions')
    editor = window.findChild(ActionsPage)._workflow_page
    if queued:
        editor._test_timer.start(60000)
    else:
        monkeypatch.setattr(type(vm.host_tasks), 'running', property(lambda _: True))
    assert not ui.prepare_restart()
    title, reason, buttons = ui.dialogs[-1]
    assert '自定义动作' in reason
    assert buttons == ['取消', '去取消试运行' if queued else '去自定义动作']
    assert not ui.store.path.exists()
    assert window.isEnabled()
    editor._test_timer.stop()


@pytest.mark.parametrize('language', ['zh_CN', 'en_US', 'ja_JP'])
def test_update_retry_and_recovery_text_translated(update_session, language):
    window, _, _, _, _, ui, updater, _ = update_session
    window._language_manager.set_language(language)
    updater.publish('failed', message='检查更新失败：Connection closed', retry_action='check')
    assert 'Connection closed' not in ui.text
    if language != 'zh_CN':
        assert '检查更新失败' not in ui.text and '暂时连不上' not in ui.text
        assert ui.action_text != '重新检查'
    ui._pending = {'workspace': {}}
    ui.show_status(updater.status)
    restore = ui._recovery_banner.button('restoreUpdateWorkspace')
    assert restore is not None
    if language != 'zh_CN':
        assert restore.text() != '恢复草稿'
    ui._pending = None
    ui.show_status(updater.status)



def test_recovery_waits_until_connection_transition_finishes(update_session, contract, qtbot, monkeypatch):
    _, _, _, _, _, ui, _, _ = update_session
    assert ui.prepare_restart()
    window, vm, gateway, restored = _restart_destination(update_session, contract, qtbot, monkeypatch)
    window._connection_transition_model = vm.model
    restored.restore_if_ready()
    assert restored._pending
    assert restored.store.path.exists()
    window._connection_transition_model = None
    window._connection_fade.finished.emit()
    qtbot.waitUntil(lambda: restored._pending is None)
    assert not restored.store.path.exists()
    # Background prompt and host-action event polling may run during the fade.
    # Restoring the workspace must not send any device mutation.
    assert all(command.name in {'GET_PROMPT_EVENT', 'GET_HOST_ACTION_EVENT'}
               for command in gateway.commands), [command.name for command in gateway.commands]



def test_missing_install_location_keeps_reason_visible(update_session, monkeypatch):
    _, _, _, _, _, ui, updater, _ = update_session
    updater.publish('ready', version='0.2.0')
    reason = '找不到当前安装位置，请使用 Windows 安装程序重新安装'
    monkeypatch.setattr(updater, 'install', lambda: updater.publish('unconfigured', message=reason))
    ui.activate()
    assert ui.text == reason
    assert ui._line_visible


@pytest.mark.parametrize('language', ['zh_CN', 'en_US', 'ja_JP'])
def test_failure_reason_fits_the_card_in_all_languages(update_session, language):
    from PySide6.QtWidgets import QApplication
    window, vm, _, _, _, ui, updater, _ = update_session
    window._language_manager.set_language(language)
    window.resize(1100, 760)
    window.show()
    updater.publish('failed', version='0.2.0',
                    message='安装包签名验证失败或下载不完整，未执行安装', retry_action='download')
    ui.show_status(updater.status, force=True)
    card = _card(window, vm)
    QApplication.processEvents()
    message, action = card["message"], card["action"]
    assert message.isVisible() and action.isVisible() and card["failed"].isVisible()
    assert card["card"].rect().contains(action.geometry())
    assert message.height() >= message.heightForWidth(message.width())
    if language != 'zh_CN':
        assert '安装包签名验证失败' not in message.text()


# -- design decision A1 + B1~B5: no strip at the bottom; each reminder in its own place ----------

def _bottom_corner_texts(window) -> list[str]:
    """Visible words in the window's bottom 80 px, left or right third."""
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    height, width = window.height(), window.width()
    found = []
    for widget in [*window.findChildren(QLabel), *window.findChildren(QPushButton)]:
        if not widget.isVisible() or not widget.text().strip():
            continue
        rect = widget.rect().translated(widget.mapTo(window, widget.rect().topLeft()))
        corner = rect.right() < width / 3 or rect.left() > width * 2 / 3
        if corner and rect.bottom() > height - 80:
            found.append(widget.text())
    return found


@pytest.mark.parametrize("state, values", [
    ("available", {"version": "0.2.0"}),
    ("downloading", {"version": "0.2.0", "received": 25, "total": 100}),
    ("ready", {"version": "0.2.0"}),
    ("failed", {"message": "The request timed out.", "retry_action": "check"}),
    ("unconfigured", {"message": "请从“应用程序”中的 BORING Console 启动后再检查更新。"}),
])
def test_nothing_appears_in_the_bottom_corners(update_session, state, values):
    window, vm, _, _, _, ui, updater, _ = update_session
    window.resize(1100, 720)
    window.show()
    ui.check()
    updater.publish(state, **values)
    texts = [ui.text, ui.action_text, "稍后提醒", "取消下载"]
    for page in ("overview", "settings"):
        vm.navigate(page)
        corner = _bottom_corner_texts(window)
        assert not [t for t in corner if any(t and t in text or text in t for text in texts)], (page, corner)
    assert not window.findChildren(QWidget, "updateNoticeArea")


def test_ready_slides_a_banner_in_away_from_the_update_card(update_session):
    window, vm, _, _, _, ui, updater, _ = update_session
    window.show()
    vm.navigate("overview")
    updater.publish("ready", version="0.2.0")
    banner = window._banners.find(READY_BANNER)
    assert banner is not None and banner.text() == "更新已准备好"
    restart = banner.button("restartDesktopUpdate")
    assert restart.text() == "重启并更新"
    # On 设置 → 更新 the card itself says it: no banner there.
    _card(window, vm)
    assert window._banners.find(READY_BANNER) is None
    vm.navigate("overview")
    banner = window._banners.find(READY_BANNER)
    banner.button("restartDesktopUpdate").click()
    assert updater.calls == ["install"]


def test_closing_the_ready_banner_keeps_it_closed_until_the_next_update(update_session):
    window, vm, _, _, _, ui, updater, _ = update_session
    window.show()
    vm.navigate("overview")
    updater.publish("ready", version="0.2.0")
    window._banners.find(READY_BANNER).dismiss()
    vm.navigate("lighting")
    assert window._banners.find(READY_BANNER) is None
    updater.publish("idle")
    updater.publish("ready", version="0.2.1")
    assert window._banners.find(READY_BANNER) is not None


def test_a_busy_device_restarts_by_itself_once_it_is_free(update_session, qtbot):
    window, vm, _, _, _, ui, updater, shutdown = update_session
    updater.publish("ready", version="0.2.0")
    vm._write_transaction = ConfigTransaction(ConfigTransactionState.WRITING)
    ui.answers.append("go")
    ui.card_action()
    title, reason, buttons = ui.dialogs[-1]
    assert (title, buttons) == ("暂时不能重启更新", ["取消", "完成后自动重启"])
    assert "设备写入" in reason
    assert updater.calls == ["install"] and not ui.restart_prepared
    vm._write_transaction = ConfigTransaction()
    qtbot.waitUntil(lambda: ui.restart_prepared, timeout=3000)
    assert updater.calls == ["install", "install"]
    assert shutdown == []


def test_a_blocked_restart_offers_the_concrete_step(update_session):
    window, vm, _, _, _, ui, updater, _ = update_session
    window._screen_icon_drafts["home"] = SimpleNamespace(is_dirty=True)
    ui.answers.append("go")
    assert not ui.prepare_restart()
    assert ui.dialogs[-1][2] == ["取消", "去完成素材编辑"]
    assert vm.page == "settings" and window._settings_section == "device"
    window._screen_icon_drafts.clear()


@pytest.mark.parametrize("message, expected", [
    ("The request timed out.", NETWORK_REASON),
    ("检查更新失败：Connection closed", NETWORK_REASON),
    ("更新下载失败：[WinError 10060] timed out", NETWORK_REASON),
    ("无法保存安装包：[Errno 28] No space left on device", "无法保存安装包"),
    ("安装包签名验证失败或下载不完整，未执行安装", "安装包签名验证失败或下载不完整，未执行安装"),
    ("", ""),
])
def test_failure_reasons_are_our_own_chinese(message, expected):
    assert friendly_reason(message) == expected


@pytest.mark.parametrize("language", ["zh_CN", "ja_JP", "en_US"])
@pytest.mark.parametrize("state", ["none", "available", "downloading", "ready", "failed"])
def test_card_messages_do_not_squeeze_the_release_highlights(update_session, qapp, language, state):
    # the 电脑软件 tile has a fixed height; a status line used to
    # squeeze 「本版本更新」 so 3-line items lost their top and bottom lines. Smallest window.
    window, vm, _, _, _, ui, updater, _ = update_session
    window._language_manager.set_language(language)
    window.resize(960, 640)
    window.show()
    if state == "failed":
        ui._user_operation = True
        updater.publish("failed", version="0.3.3", retry_action="install",
                        message="请从“应用程序”中的 BORING Console 启动后再检查更新。")
    elif state != "none":
        updater.publish(state, version="0.3.3", received=25, total=100)
    card = _card(window, vm)["card"]
    qapp.processEvents()
    if state != "none":
        assert not card.findChild(QLabel, "desktopUpdateInlineMessage").isHidden()
    items = card.findChildren(QLabel, "appReleaseHighlight")
    assert len(items) == len(load_app_release_summary(language).highlights)
    for item in items:
        assert item.height() >= item.heightForWidth(item.width()), (item.text(), item.height())
