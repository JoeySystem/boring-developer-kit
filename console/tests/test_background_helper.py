from __future__ import annotations

import json
import pathlib
import plistlib
import sys
from datetime import datetime
from uuid import uuid4

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QWidget

import controller_config.background_helper as background_helper
from controller_config.appearance import MACOS_GLASS_MENU_STYLE
from controller_config.background_helper import (
    ApplicationInstanceCoordinator,
    BACKGROUND_ENABLED_KEY,
    _CodexQuotaProgress,
    _configure_translucent_tray_menu,
    MacLaunchAgent,
    PromptBackgroundController,
    _MacTextStatusItem,
    _menu_bar_reset_time,
    _menu_bar_usage_label,
    _provider_menu_bar_usage_label,
)
from controller_config.codex_usage import (
    CodexQuotaBucket,
    CodexQuotaWindow,
    CodexUsageSnapshot,
    CodexUsageStatus,
)
from controller_config.i18n import ENGLISH, JAPANESE, SIMPLIFIED_CHINESE, LanguageManager
from controller_config.views.ui import ProgressRing


def test_mac_launch_agent_contains_only_background_configurator_command(tmp_path) -> None:
    launch_agent = MacLaunchAgent(
        ("/Applications/BORING.app/Contents/MacOS/BORING", "--background"),
        directory=tmp_path,
    )

    launch_agent.set_enabled(True)

    value = plistlib.loads(launch_agent.path.read_bytes())
    assert value == {
        "Label": "com.boring.controller-config.prompt-helper",
        "ProgramArguments": [
            "/Applications/BORING.app/Contents/MacOS/BORING",
            "--background",
        ],
        "RunAtLoad": True,
    }
    assert launch_agent.enabled

    launch_agent.set_enabled(False)
    assert not launch_agent.path.exists()


def test_diy_launch_agent_does_not_remove_official_login_item(tmp_path) -> None:
    official = MacLaunchAgent(
        ("/Applications/BORING Console.app/Contents/MacOS/BORING", "--background"),
        directory=tmp_path,
        label="com.boring.controller-config.prompt-helper",
        other_labels=("com.boring.controller-config.diy.prompt-helper",),
    )
    diy = MacLaunchAgent(
        ("/Applications/BORING Console DIY.app/Contents/MacOS/BORING", "--background"),
        directory=tmp_path,
        label="com.boring.controller-config.diy.prompt-helper",
        other_labels=("com.boring.controller-config.prompt-helper",),
    )

    official.set_enabled(True)
    with pytest.raises(ValueError, match="另一版本"):
        diy.set_enabled(True)
    assert official.path.exists()
    assert not diy.path.exists()

    diy.set_enabled(False)
    assert official.path.exists()


def test_diy_background_menu_and_status_item_keep_diy_identity(
    qapp, tmp_path, monkeypatch
) -> None:
    class FakeStatusItem:
        def __init__(self, _on_click) -> None:
            self.title = ""
            self.tooltip = ""

        def set_title(self, value) -> None:
            self.title = value

        def set_tooltip(self, value) -> None:
            self.tooltip = value

        def hide(self) -> None:
            pass

    monkeypatch.setattr(
        background_helper.QSystemTrayIcon,
        "isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", FakeStatusItem)
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=QSettings(
            str(tmp_path / "diy-background.ini"), QSettings.Format.IniFormat
        ),
        build_origin="custom",
        platform="darwin",
    )

    assert controller._native_status_item.title.endswith(" · DIY")
    assert "DIY" in controller._native_status_item.tooltip
    assert controller._tray_show_console.text() == "打开 BORING 控制台 DIY"
    assert controller._tray_quit_helper.text() == "退出 BORING DIY 主机自动化助手"


def test_cross_origin_instance_request_reports_existing_host_without_activation() -> None:
    coordinator = ApplicationInstanceCoordinator("unused", origin="official")
    activations = []
    coordinator.activate_requested.connect(lambda: activations.append(True))

    response, activate = coordinator.handle_request(
        b'{"action":"show","origin":"custom"}'
    )

    assert not activate
    assert b'"status":"occupied"' in response
    assert b'"origin":"official"' in response
    assert activations == []


def test_same_origin_and_legacy_instance_requests_activate_existing_host() -> None:
    coordinator = ApplicationInstanceCoordinator("unused", origin="custom")
    activations = []
    coordinator.activate_requested.connect(lambda: activations.append(True))

    response, activate = coordinator.handle_request(
        b'{"action":"show","origin":"custom"}'
    )
    legacy_response, legacy_activate = coordinator.handle_request(b"show")

    assert activate
    assert b'"status":"activated"' in response
    assert legacy_activate
    assert legacy_response == b""
    assert activations == [True, True]


def test_instance_without_identity_response_is_treated_as_other_console(
    tmp_path, monkeypatch
) -> None:
    name = f"bct-{uuid4().hex[:8]}"
    primary = ApplicationInstanceCoordinator(name)
    try:
        try:
            assert primary.acquire(activate_existing=False)
        except RuntimeError as exc:
            pytest.skip(f"当前测试沙箱不允许创建本地 IPC socket：{exc}")

        class LegacySocket:
            def __init__(self, _parent) -> None:
                self.written = b""

            def connectToServer(self, _name) -> None:
                pass

            def waitForConnected(self, _timeout) -> bool:
                return True

            def write(self, payload) -> None:
                self.written = bytes(payload)

            def waitForBytesWritten(self, _timeout) -> bool:
                return True

            def waitForReadyRead(self, _timeout) -> bool:
                return False

            def disconnectFromServer(self) -> None:
                pass

        monkeypatch.setattr(background_helper, "QLocalSocket", LegacySocket)
        secondary = ApplicationInstanceCoordinator(name, origin="custom")
        assert not secondary.acquire(activate_existing=True)
        assert "另一份 BORING 控制台" in secondary.conflict_message
    finally:
        primary.close()


def test_primary_instance_replies_without_blocking_gui_thread(qapp) -> None:
    coordinator = ApplicationInstanceCoordinator(
        f"bct-{uuid4().hex[:8]}", origin="official"
    )

    class Socket:
        def __init__(self) -> None:
            self.written = b""
            self.disconnected = False

        @staticmethod
        def readAll():
            return b'{"action":"background","origin":"custom"}'

        def write(self, payload) -> None:
            self.written = bytes(payload)

        def disconnectFromServer(self) -> None:
            self.disconnected = True

    socket = Socket()
    coordinator._consume(socket)

    assert json.loads(socket.written) == {
        "status": "occupied",
        "origin": "official",
    }
    assert socket.disconnected


def test_background_program_arguments_use_python_module_for_source(monkeypatch) -> None:
    monkeypatch.setattr(sys, "executable", "/development/venv/bin/python")
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(background_helper, "__compiled__", raising=False)

    assert background_helper.background_program_arguments() == (
        "/development/venv/bin/python",
        "-m",
        "controller_config.app",
        "--background",
    )


@pytest.mark.parametrize("runtime", ("frozen", "nuitka"))
def test_native_background_launch_agent_arguments_are_accepted_by_app(
    tmp_path, monkeypatch, runtime
) -> None:
    from controller_config.app import build_parser

    # Packaged builds: sys.executable names Nuitka's missing "python"; the
    # LaunchAgent must start the real binary (task C3).
    macos = tmp_path / "BORING Console.app/Contents/MacOS"
    macos.mkdir(parents=True)
    executable = str(macos / "console_entry")
    pathlib.Path(executable).write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(macos / "python"))
    monkeypatch.setattr(sys, "argv", [executable])
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delattr(background_helper, "__compiled__", raising=False)
    if runtime == "frozen":
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    else:
        monkeypatch.setattr(background_helper, "__compiled__", object(), raising=False)
    launch_agent = MacLaunchAgent(
        background_helper.background_program_arguments(), directory=tmp_path / "LaunchAgents"
    )

    launch_agent.set_enabled(True)

    arguments = plistlib.loads(launch_agent.path.read_bytes())["ProgramArguments"]
    assert arguments == [executable, "--background"]
    assert build_parser().parse_args(arguments[1:]).background


def test_background_preference_does_not_claim_tray_on_unsupported_platform(
    qapp, tmp_path
) -> None:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue(BACKGROUND_ENABLED_KEY, True)
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=settings,
        platform="linux",
    )

    assert not controller.background_enabled
    assert not controller.hide_window()
    assert "关闭控制台窗口会退出助手" in controller.runtime_message


def test_second_configurator_instance_activates_existing_process(qtbot) -> None:
    name = f"bct-{uuid4().hex[:8]}"
    primary = ApplicationInstanceCoordinator(name)
    secondary = ApplicationInstanceCoordinator(name)
    activations = []
    primary.activate_requested.connect(lambda: activations.append(True))

    try:
        try:
            assert primary.acquire(activate_existing=False)
        except RuntimeError as exc:
            pytest.skip(f"当前测试沙箱不允许创建本地 IPC socket：{exc}")
        assert not secondary.acquire(activate_existing=True)
        qtbot.waitUntil(lambda: activations == [True], timeout=1000)
    finally:
        secondary.close()
        primary.close()


@pytest.mark.allow_stray_windows   # a bare QWidget stands in for the Console window
def test_macos_activation_restores_hidden_console(qapp, qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(background_helper.QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    monkeypatch.setattr(PromptBackgroundController, "background_enabled", property(lambda self: True))
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, platform="darwin",
        settings=QSettings(str(tmp_path / "reopen.ini"), QSettings.IniFormat),
    )
    window = QWidget()
    qtbot.addWidget(window)
    controller.attach_window(window)
    try:
        qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
        assert window.isHidden()
        # Login startup with --background must stay hidden.
        qapp.applicationStateChanged.emit(Qt.ApplicationActive)
        assert window.isHidden()
        window.show()
        assert controller.hide_window()
        qapp.applicationStateChanged.emit(Qt.ApplicationActive)
        assert window.isVisible()
        assert controller.hide_window()
        # Finder/Dock sends active again even when the app was already active.
        qapp.applicationStateChanged.emit(Qt.ApplicationActive)
        assert window.isVisible()
        assert controller.hide_window()
        controller._quitting = True
        qapp.applicationStateChanged.emit(Qt.ApplicationActive)
        assert window.isHidden()
    finally:
        controller.deleteLater()


def test_macos_native_reopen_restores_hidden_console(qapp, qtbot, tmp_path, monkeypatch, native_watchdog):
    if sys.platform != "darwin" or qapp.platformName() != "cocoa":
        pytest.skip("Requires Cocoa's real reopen event delivery")
    import AppKit
    monkeypatch.setattr(background_helper.QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    monkeypatch.setattr(PromptBackgroundController, "background_enabled", property(lambda self: True))
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, platform="darwin",
        settings=QSettings(str(tmp_path / "native-reopen.ini"), QSettings.IniFormat),
    )
    window = QWidget()
    qtbot.addWidget(window)
    controller.attach_window(window)
    try:
        window.show()
        qtbot.waitExposed(window)
        for _ in range(2):
            assert controller.hide_window()
            qtbot.wait(30)
            AppKit.NSApp.delegate().applicationShouldHandleReopen_hasVisibleWindows_(AppKit.NSApp, False)
            qtbot.waitUntil(window.isVisible, timeout=1000)
    finally:
        controller.deleteLater()


@pytest.mark.parametrize("popup_kind", ["menu", "submenu", "combo"])
def test_macos_app_deactivation_dismisses_popups(qapp, qtbot, tmp_path, monkeypatch, popup_kind):
    from PySide6.QtWidgets import QComboBox
    monkeypatch.setattr(background_helper.QSystemTrayIcon, "isSystemTrayAvailable", lambda: False)
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, platform="darwin",
        settings=QSettings(str(tmp_path / "popup.ini"), QSettings.IniFormat),
    )
    window = QWidget()
    qtbot.addWidget(window)
    window.resize(600, 400)
    controller.attach_window(window)
    window.show()
    qtbot.waitExposed(window)
    try:
        if sys.platform == "darwin" and qapp.platformName() == "cocoa":
            import AppKit
            AppKit.NSApp.delegate().applicationDidBecomeActive_(None)
            qtbot.waitUntil(lambda: qapp.applicationState() == Qt.ApplicationActive)
        root_menu = None
        if popup_kind == "menu":
            popup = QMenu(window)
            popup.addAction("配置方案")
            popup.popup(window.mapToGlobal(QPoint(30, 60)))
        elif popup_kind == "submenu":
            root_menu = QMenu(window)
            popup = root_menu.addMenu("常用 AI")
            popup.addAction("Codex")
            root_menu.popup(window.mapToGlobal(QPoint(30, 60)))
            popup.popup(window.mapToGlobal(QPoint(160, 60)))
        else:
            combo = QComboBox(window)
            combo.addItems(["键盘按键", "鼠标按键"])
            combo.show()
            combo.showPopup()
            popup = combo.view().window()
        assert popup.isVisible()
        if sys.platform == "darwin" and qapp.platformName() == "cocoa":
            import AppKit
            AppKit.NSApp.delegate().applicationDidResignActive_(None)
            qtbot.waitUntil(lambda: not popup.isVisible(), timeout=1000)
        else:
            qapp.applicationStateChanged.emit(Qt.ApplicationInactive)
            assert not popup.isVisible()
        assert window.isVisible()
        if root_menu is not None:
            assert not root_menu.isVisible()
    finally:
        controller.deleteLater()


def test_menu_bar_usage_shows_primary_and_weekly_remaining_quota() -> None:
    snapshot = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex",
                limit_name=None,
                plan_type="pro",
                primary=CodexQuotaWindow(12, 300, None),
                secondary=CodexQuotaWindow(34, 10_080, None),
            ),
        ),
        source="app_server",
    )

    assert _menu_bar_usage_label(snapshot) == "Codex  5H 88%  ·  7D 66%"


def test_menu_bar_usage_keeps_last_values_while_refreshing() -> None:
    previous = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex",
                limit_name=None,
                plan_type="pro",
                primary=CodexQuotaWindow(1.5, 300, None),
                secondary=None,
            ),
        ),
        source="app_server",
    )
    refreshing = CodexUsageSnapshot.loading(previous)

    assert _menu_bar_usage_label(refreshing) == "Codex  5H 98.5%"


def test_menu_bar_usage_has_clear_empty_state() -> None:
    snapshot = CodexUsageSnapshot.unavailable()

    assert _menu_bar_usage_label(snapshot) == "Codex —"


def test_menu_bar_usage_supports_claude_code_windows() -> None:
    snapshot = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="claude",
                limit_name="Claude Code",
                plan_type="max",
                primary=CodexQuotaWindow(28, 300, None),
                secondary=CodexQuotaWindow(41, 10_080, None),
            ),
        ),
        source="claude_oauth",
    )

    assert _provider_menu_bar_usage_label(
        snapshot,
        provider_name="Claude",
        limit_id="claude",
    ) == "Claude  5H 72%  ·  7D 59%"


def test_menu_bar_title_does_not_mislabel_a_specialized_bucket_as_codex() -> None:
    snapshot = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex_bengalfox",
                limit_name="GPT-5.3-Codex-Spark",
                plan_type="pro",
                primary=CodexQuotaWindow(4, 300, None),
                secondary=None,
            ),
        ),
        source="app_server",
    )

    assert _menu_bar_usage_label(snapshot) == "Codex —"


def test_menu_bar_quota_row_is_a_small_ring_short_name_and_reset_time(
    qapp,
) -> None:
    # 进度条点阵样式 定稿 v1: small ring (36) with what is left, "5h" or
    # "week usage", the reset time on the right; orange when nearly used up.
    primary = _CodexQuotaProgress("primary")
    secondary = _CodexQuotaProgress("secondary")
    now = 1_800_000_000

    primary.set_window(CodexQuotaWindow(12, 300, now + 3_600))
    secondary.set_window(CodexQuotaWindow(85, 10_080, now + 3 * 86_400))

    assert primary.progress.ring_size() == 36
    assert primary.progress.is_quota()
    assert primary.progress.value() == 88
    assert primary.progress.number_text() == "88"
    assert not primary.progress.is_low()
    assert secondary.progress.number_text() == "15"
    assert secondary.progress.is_low()
    assert primary.label.text() == "5h"
    assert secondary.label.text() == "week usage"
    window = CodexQuotaWindow(12, 300, now + 3_600)
    assert _menu_bar_reset_time(window, now=now) == datetime.fromtimestamp(now + 3_600).strftime("%H:%M")
    far = CodexQuotaWindow(85, 10_080, now + 3 * 86_400)
    assert _menu_bar_reset_time(far, now=now) == datetime.fromtimestamp(now + 3 * 86_400).strftime("%m-%d %H:%M")
    assert primary.reset.alignment() & Qt.AlignmentFlag.AlignRight

    primary.set_window(None)
    assert primary.isHidden()


def test_tray_menu_uses_readable_v4_opaque_fallback(qapp) -> None:
    menu = QMenu()

    _configure_translucent_tray_menu(menu)

    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert menu.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint
    # The opaque fallback is the shared glass-menu style, whatever its values are.
    assert menu.styleSheet() == MACOS_GLASS_MENU_STYLE


def test_background_menu_keeps_top_numbers_and_updates_both_quota_bars(
    qapp, tmp_path, monkeypatch
) -> None:
    class FakeSignal:
        def connect(self, _callback) -> None:
            pass

    class FakeUsageMonitor:
        def __init__(self) -> None:
            self.snapshot = CodexUsageSnapshot.unavailable()
            self.changed = FakeSignal()
            self.refresh_calls = 0

        def refresh(self) -> None:
            self.refresh_calls += 1

    class FakeStatusItem:
        def __init__(self, _on_click) -> None:
            self.title = ""
            self.tooltip = ""

        def set_title(self, title: str) -> None:
            self.title = title

        def set_tooltip(self, tooltip: str) -> None:
            self.tooltip = tooltip

        def hide(self) -> None:
            pass

    monkeypatch.setattr(
        background_helper.QSystemTrayIcon,
        "isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", FakeStatusItem)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monitor = FakeUsageMonitor()
    claude_monitor = FakeUsageMonitor()
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=settings,
        codex_usage_monitor=monitor,
        claude_usage_monitor=claude_monitor,
        platform="darwin",
    )
    snapshot = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex",
                limit_name=None,
                plan_type="pro",
                primary=CodexQuotaWindow(12, 300, None),
                secondary=CodexQuotaWindow(34, 10_080, None),
            ),
            CodexQuotaBucket(
                limit_id="codex_bengalfox",
                limit_name="GPT-5.3-Codex-Spark",
                plan_type="pro",
                primary=CodexQuotaWindow(4, 300, 1_800_000_000),
                secondary=None,
            ),
        ),
        source="app_server",
        updated_at=1_799_999_000,
    )

    controller.set_codex_usage_snapshot(snapshot)
    controller.set_claude_usage_snapshot(
        CodexUsageSnapshot(
            status=CodexUsageStatus.AVAILABLE,
            buckets=(
                CodexQuotaBucket(
                    limit_id="claude",
                    limit_name="Claude Code",
                    plan_type="max",
                    primary=CodexQuotaWindow(28, 300, None),
                    secondary=CodexQuotaWindow(41, 10_080, None),
                ),
            ),
            source="claude_oauth",
            updated_at=1_799_999_000,
        )
    )

    assert controller._native_status_item.title == "Codex  5H 88%  ·  7D 66%"
    assert controller._native_claude_status_item.title == "Claude  5H 72%  ·  7D 59%"
    assert controller._native_status_item.tooltip.startswith("Codex  5H 88%")
    assert "Codex Codex" not in controller._native_status_item.tooltip
    panel = controller._tray_usage_panel
    assert panel is not None
    assert [
        label.text()
        for label in panel.findChildren(QLabel, "menuBarQuotaBucketName")
    ] == ["Codex", "GPT-5.3-Codex-Spark", "Claude Code"]
    assert [
        progress.value()
        for progress in panel.findChildren(ProgressRing, "menuBarQuotaProgress")
    ] == [88, 66, 96, 72, 59]
    # Live data: the per-group status line goes, "更新于" is written once at the bottom.
    assert "实时数据" in panel.codex.source.text()
    assert "更新于" in panel.codex.source.text()
    assert panel.codex.source.isHidden()
    assert "Claude Code 额度" in panel.claude.source.text()
    assert "实时数据" in panel.claude.source.text()
    assert panel.claude.source.isHidden()
    assert not panel.updated.isHidden()
    assert panel.updated.text().startswith("更新于 ")
    spark_line = next(
        label
        for label in panel.findChildren(QLabel, "menuBarQuotaWindowLabel")
        if label.property("limitId") == "codex_bengalfox"
    )
    assert spark_line.text() == "5h"
    assert controller._tray_usage_panel_action is not None
    assert controller._tray_usage_panel_action.isVisible()
    assert controller._tray_refresh_usage is not None
    controller._tray_refresh_usage.click()
    assert monitor.refresh_calls == 1
    assert claude_monitor.refresh_calls == 1

    first_bucket = panel.codex._bucket_widgets[0]
    initial_source = panel.codex.source.text()
    controller.set_codex_usage_snapshot(CodexUsageSnapshot.loading(snapshot))
    assert panel.codex._bucket_widgets[0] is first_bucket
    assert "正在更新" in panel.codex.source.text()
    assert not panel.codex.source.isHidden()  # no drawing for this state yet: kept as before
    assert controller._tray_refresh_usage.isEnabled()
    controller._tray_refresh_usage.click()
    assert monitor.refresh_calls == 1
    assert claude_monitor.refresh_calls == 2
    controller.set_claude_usage_snapshot(CodexUsageSnapshot.loading(snapshot))
    assert not controller._tray_refresh_usage.isEnabled()

    updated = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex",
                limit_name=None,
                plan_type="pro",
                primary=CodexQuotaWindow(20, 300, None),
                secondary=CodexQuotaWindow(34, 10_080, None),
            ),
            snapshot.buckets[1],
        ),
        source="app_server",
        updated_at=1_800_000_000,
    )
    controller.set_codex_usage_snapshot(updated)
    assert panel.codex._bucket_widgets[0] is first_bucket
    assert (
        panel.codex._bucket_widgets[0]
        .findChild(ProgressRing, "menuBarQuotaProgress")
        .value()
        == 80
    )
    assert panel.codex.source.text() != initial_source
    assert controller._tray_refresh_usage.isEnabled()


def test_refresh_usage_keeps_menu_open_without_showing_console(
    qapp, qtbot, tmp_path, monkeypatch
) -> None:
    class FakeSignal:
        def connect(self, _callback) -> None:
            pass

    class FakeUsageMonitor:
        def __init__(self) -> None:
            self.snapshot = CodexUsageSnapshot.unavailable()
            self.changed = FakeSignal()
            self.refresh_calls = 0

        def refresh(self) -> None:
            self.refresh_calls += 1

    class FakeStatusItem:
        def __init__(self, _on_click) -> None:
            pass

        def set_title(self, _title: str) -> None:
            pass

        def set_tooltip(self, _tooltip: str) -> None:
            pass

        def hide(self) -> None:
            pass

    monkeypatch.setattr(
        background_helper.QSystemTrayIcon,
        "isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", FakeStatusItem)
    monitor = FakeUsageMonitor()
    claude_monitor = FakeUsageMonitor()
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=QSettings(
            str(tmp_path / "persistent-menu-settings.ini"),
            QSettings.Format.IniFormat,
        ),
        codex_usage_monitor=monitor,
        claude_usage_monitor=claude_monitor,
        platform="darwin",
    )
    window = QWidget()
    controller.attach_window(window)
    controller.set_codex_usage_snapshot(
        CodexUsageSnapshot(
            status=CodexUsageStatus.AVAILABLE,
            buckets=(
                CodexQuotaBucket(
                    limit_id="codex",
                    limit_name=None,
                    plan_type="pro",
                    primary=CodexQuotaWindow(25, 10_080, None),
                    secondary=None,
                ),
            ),
            source="app_server",
            updated_at=1_799_999_000,
        )
    )
    menu = controller._tray_menu
    refresh = controller._tray_refresh_usage
    assert menu is not None
    assert refresh is not None

    menu.popup(QPoint(40, 40))
    qtbot.waitUntil(menu.isVisible, timeout=1000)
    assert isinstance(refresh, QPushButton)
    qtbot.mouseClick(refresh, Qt.MouseButton.LeftButton)

    assert monitor.refresh_calls == 1
    assert claude_monitor.refresh_calls == 1
    assert menu.isVisible()
    assert window.isHidden()

    controller.set_codex_usage_snapshot(
        CodexUsageSnapshot(
            status=CodexUsageStatus.AVAILABLE,
            buckets=(
                CodexQuotaBucket(
                    limit_id="codex",
                    limit_name=None,
                    plan_type="pro",
                    primary=CodexQuotaWindow(21, 10_080, None),
                    secondary=None,
                ),
            ),
            source="app_server",
            updated_at=1_800_000_000,
        )
    )
    panel = controller._tray_usage_panel
    assert panel is not None
    assert panel.findChild(ProgressRing, "menuBarQuotaProgress").value() == 79
    assert menu.isVisible()
    assert window.isHidden()


def test_background_menu_surfaces_quota_read_failure(qapp, tmp_path, monkeypatch) -> None:
    class FakeStatusItem:
        def __init__(self, _on_click) -> None:
            self.title = ""

        def set_title(self, title: str) -> None:
            self.title = title

        def set_tooltip(self, _tooltip: str) -> None:
            pass

        def hide(self) -> None:
            pass

    monkeypatch.setattr(
        background_helper.QSystemTrayIcon,
        "isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", FakeStatusItem)
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=QSettings(
            str(tmp_path / "error-settings.ini"),
            QSettings.Format.IniFormat,
        ),
        platform="darwin",
    )

    controller.set_codex_usage_snapshot(
        CodexUsageSnapshot(
            status=CodexUsageStatus.ERROR,
            message="Codex 本地服务无响应",
        )
    )

    panel = controller._tray_usage_panel
    assert panel is not None
    assert "读取失败" in panel.codex.source.text()
    assert not panel.codex.message.isHidden()
    assert panel.codex.message.text() == "Codex 本地服务无响应"

    controller.set_codex_usage_snapshot(
        CodexUsageSnapshot(
            status=CodexUsageStatus.AVAILABLE,
            buckets=(
                CodexQuotaBucket(
                    limit_id="codex",
                    limit_name=None,
                    plan_type="pro",
                    primary=CodexQuotaWindow(18, 300, None),
                    secondary=None,
                ),
            ),
            source="session_log",
            updated_at=1_799_999_000,
            message="来自 Codex 本地会话日志，可能滞后",
        )
    )
    assert "本地日志 · 可能滞后" in panel.codex.source.text()
    assert panel.findChild(ProgressRing, "menuBarQuotaProgress").value() == 82


def test_background_quota_panel_retranslates_without_reopening(
    qapp, tmp_path, monkeypatch
) -> None:
    class FakeStatusItem:
        def __init__(self, _on_click) -> None:
            self.title = ""

        def set_title(self, title: str) -> None:
            self.title = title

        def set_tooltip(self, _tooltip: str) -> None:
            pass

        def hide(self) -> None:
            pass

    monkeypatch.setattr(
        background_helper.QSystemTrayIcon,
        "isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", FakeStatusItem)
    manager = LanguageManager(
        qapp,
        settings=QSettings(
            str(tmp_path / "language-settings.ini"),
            QSettings.Format.IniFormat,
        ),
        initial_language=ENGLISH,
        persist=False,
    )
    controller = PromptBackgroundController(
        qapp,
        shutdown=lambda: None,
        settings=QSettings(
            str(tmp_path / "background-settings.ini"),
            QSettings.Format.IniFormat,
        ),
        codex_usage_monitor=background_helper.CodexUsageMonitor(),
        language_manager=manager,
        platform="darwin",
    )
    snapshot = CodexUsageSnapshot(
        status=CodexUsageStatus.AVAILABLE,
        buckets=(
            CodexQuotaBucket(
                limit_id="codex",
                limit_name=None,
                plan_type="plus",
                primary=CodexQuotaWindow(25, 300, 1_800_000_000),
                secondary=None,
            ),
        ),
        source="app_server",
        updated_at=1_799_999_000,
    )

    try:
        controller.set_codex_usage_snapshot(snapshot)
        panel = controller._tray_usage_panel
        assert panel is not None
        line = panel.findChild(QLabel, "menuBarQuotaWindowLabel")
        assert line is not None
        # the designer's short names are the same in every language (定稿 v1).
        assert line.text() == "5h"
        assert panel.findChild(ProgressRing, "menuBarQuotaProgress").number_text() == "75"
        assert panel.updated.text().startswith("Updated ")
        assert "Codex Usage · Live data · Updated" in panel.codex.source.text()
        assert controller._tray_refresh_usage is not None
        assert controller._tray_refresh_usage.text() == "Refresh Usage"
        assert controller._tray_show_console is not None
        assert controller._tray_show_console.text() == "Open BORING Console"
        assert controller._tray_status is not None
        assert controller._tray_status.text() == (
            "Helper Offline · waiting for a device connection"
        )

        manager.set_language(SIMPLIFIED_CHINESE)
        translated_line = panel.codex._bucket_widgets[0].findChild(
            QLabel, "menuBarQuotaWindowLabel"
        )
        assert translated_line is not None
        assert translated_line.text() == "5h"
        assert panel.updated.text().startswith("更新于 ")
        assert "Codex 额度 · 实时数据 · 更新于" in panel.codex.source.text()
        assert controller._tray_refresh_usage.text() == "刷新额度"
        assert controller._tray_status.text() == "助手离线 · 等待设备连接"
    finally:
        if manager.language != SIMPLIFIED_CHINESE:
            manager.set_language(SIMPLIFIED_CHINESE)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS native menu bar only")
def test_native_menu_bar_item_keeps_quota_as_readable_text(qapp, native_watchdog) -> None:
    activations = []
    item = _MacTextStatusItem(lambda: activations.append(True))
    try:
        item.set_title("Codex  5H 88%  ·  7D 66%")
        item.set_tooltip("Codex 剩余额度")

        assert item._button.title() == "Codex  5H 88%  ·  7D 66%"
        assert item._button.toolTip() == "Codex 剩余额度"
        item._button.performClick_(None)
        assert activations == [True]
    finally:
        item.hide()


def test_menu_bar_display_choice_persists_and_keeps_usage_details(qapp, tmp_path, monkeypatch):
    import controller_config.background_helper as background_helper

    class FakeStatusItem:
        def __init__(self, _on_click):
            self.title = ''
            self.tooltip = ''
            self.hidden = False

        def set_title(self, value):
            self.title = value

        def set_tooltip(self, value):
            self.tooltip = value

        def hide(self):
            self.hidden = True

    monkeypatch.setattr(background_helper.QSystemTrayIcon, 'isSystemTrayAvailable', staticmethod(lambda: True))
    monkeypatch.setattr(background_helper, '_MacTextStatusItem', FakeStatusItem)
    settings = QSettings(str(tmp_path / 'display.ini'), QSettings.Format.IniFormat)
    controller = PromptBackgroundController(qapp, shutdown=lambda: None, settings=settings, platform='darwin')
    second = controller._native_claude_status_item
    controller.set_menu_bar_display('compact')
    assert controller._native_status_item.title == 'BORING'
    assert second.hidden
    assert controller._native_claude_status_item is None
    assert controller._tray_usage_panel is not None
    assert len(controller._menu_bar_display_actions.actions()) == 4
    controller.set_menu_bar_display('claude')
    assert controller._native_status_item.title.startswith('Claude')
    restored = PromptBackgroundController(qapp, shutdown=lambda: None, settings=settings, platform='darwin')
    assert restored.menu_bar_display == 'claude'
    assert restored._native_claude_status_item is None
    assert restored._native_status_item.title.startswith('Claude')
    restored.set_menu_bar_display('both')
    assert restored._native_claude_status_item.title.startswith('Claude')


def test_windows_tray_keeps_the_close_to_tray_switch(qapp, tmp_path, monkeypatch) -> None:
    # the console window shows no menu bar on Windows, so the one helper
    # switch that works there (no login start on Windows) moves into the tray.
    monkeypatch.setattr(
        background_helper.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
    )
    settings = QSettings(str(tmp_path / "win-tray.ini"), QSettings.Format.IniFormat)
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, settings=settings, platform="win32",
    )
    try:
        switch = controller._tray_menu.findChild(QAction, "trayBackgroundAction")
        assert switch is controller._tray_background
        assert switch in controller._tray_menu.actions()
        assert switch.isCheckable() and switch.isChecked()
        assert switch.text() == background_helper.translate_ui_text("关闭窗口后在菜单栏运行")
        switch.setChecked(False)
        assert settings.value(BACKGROUND_ENABLED_KEY) in (False, "false")
        assert not controller.background_enabled
    finally:
        if controller._tray is not None:
            controller._tray.hide()


def test_macos_tray_leaves_the_switch_to_the_menu_bar(qapp, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        background_helper.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
    )
    monkeypatch.setattr(background_helper, "_MacTextStatusItem", lambda *_args: (_ for _ in ()).throw(RuntimeError()))
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, platform="darwin",
        settings=QSettings(str(tmp_path / "mac-tray.ini"), QSettings.Format.IniFormat),
    )
    try:
        assert controller._tray_background is None
    finally:
        if controller._tray is not None:
            controller._tray.hide()


# -- Windows tray: the Console's own icon and name (the firmware owner, 0.3.2 Windows 真机) --------

def _windows_tray(qapp, tmp_path, monkeypatch, *, language=SIMPLIFIED_CHINESE, **kwargs):
    monkeypatch.setattr(
        background_helper.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
    )
    manager = LanguageManager(
        qapp, settings=QSettings(str(tmp_path / "tray-language.ini"), QSettings.Format.IniFormat),
        initial_language=language, persist=False,
    )
    controller = PromptBackgroundController(
        qapp, shutdown=lambda: None, platform="win32", language_manager=manager,
        settings=QSettings(str(tmp_path / "tray.ini"), QSettings.Format.IniFormat), **kwargs,
    )
    return manager, controller


@pytest.mark.parametrize(("language", "official", "diy"), [
    (SIMPLIFIED_CHINESE, "BORING 控制台", "BORING Console Community"),
    (ENGLISH, "BORING Console", "BORING Console Community"),
    (JAPANESE, "BORING Console", "BORING Console Community"),
])
@pytest.mark.parametrize("origin", ["official", "custom"])
def test_windows_tray_hover_text_starts_with_the_console_name(
        qapp, tmp_path, monkeypatch, language, official, diy, origin) -> None:
    manager, controller = _windows_tray(qapp, tmp_path, monkeypatch, language=language,
                                        build_origin=origin)
    try:
        name = official if origin == "official" else diy
        assert controller.display_name() == name
        controller.set_helper_status(online=True, state_label="助手在线", message="助手在线")
        first, second = controller._tray.toolTip().split("\n")
        assert first == name
        # Usage and the helper's state on the second line, translated; no second product name.
        assert "Codex" in second and "Claude" in second
        assert second.endswith(manager.translate("助手在线"))
        assert manager.translate("BORING 主机自动化助手") not in second
        assert len(controller._tray.toolTip()) <= background_helper.TRAY_TOOLTIP_LIMIT
    finally:
        controller._tray.hide()
        manager.set_language(SIMPLIFIED_CHINESE)


def test_windows_tray_name_matches_the_window_title(qapp, tmp_path, monkeypatch) -> None:
    from controller_config.build_identity import translated_display_name

    _manager, controller = _windows_tray(qapp, tmp_path, monkeypatch, build_origin="custom",
                                         dev_build=True)
    try:
        assert controller.display_name() == translated_display_name(
            background_helper.translate_ui_text, official=False, dev_build=True)
        assert controller.display_name() == "BORING Console Community 开发版"
    finally:
        controller._tray.hide()


@pytest.mark.skip(reason="社区版不附官方应用图标")
def test_windows_tray_uses_the_console_icon_at_every_scale(qapp, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QStyle

    _manager, controller = _windows_tray(qapp, tmp_path, monkeypatch)
    try:
        controller.set_codex_usage_snapshot(CodexUsageSnapshot.unavailable())  # used to swap the icon
        icon = controller._tray.icon()
        sizes = {size.width() for size in icon.availableSizes()}
        assert set(background_helper.TRAY_ICON_SIZES) <= sizes
        generic = qapp.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        assert icon.cacheKey() != generic.cacheKey()
        for size in background_helper.TRAY_ICON_SIZES:
            pixmap = icon.pixmap(size, size)
            assert pixmap.width() == size and not pixmap.toImage().isNull()
        assert not icon.isMask()  # the coloured icon, not the old black "AI 额度" text
    finally:
        controller._tray.hide()


def test_windows_tray_notices_are_titled_with_the_console_name(qapp, tmp_path, monkeypatch) -> None:
    manager, controller = _windows_tray(qapp, tmp_path, monkeypatch, language=ENGLISH,
                                        build_origin="custom")
    shown = []
    monkeypatch.setattr(controller._tray, "showMessage", lambda title, text, *_args: shown.append((title, text)))
    window = QWidget()
    try:
        controller.attach_window(window)
        window.show()
        assert controller.hide_window()
        controller.notify_failure("BORING device disconnected", "Reconnect and read the configuration.")
        assert shown == [
            ("BORING Console Community", manager.translate("助手离线；等待设备连接")),
            ("BORING Console Community", "BORING device disconnected\nReconnect and read the configuration."),
        ]
    finally:
        controller._tray.hide()
        manager.set_language(SIMPLIFIED_CHINESE)


def test_tray_tooltip_keeps_the_name_and_fits_127_characters() -> None:
    text = background_helper.tray_tooltip("BORING Console DIY", "Codex 5h 25% · " * 20)
    assert text.startswith("BORING Console DIY\n")
    assert len(text) == background_helper.TRAY_TOOLTIP_LIMIT and text.endswith("…")
    assert background_helper.tray_tooltip("A", "short") == "A\nshort"
