import pytest
from PySide6.QtWidgets import QLineEdit, QPushButton, QWidget

from controller_config.models import AppState, ScreenModel
from controller_config.viewmodels.main import MainViewModel
from controller_config.views.main_window import MainWindow
from test_connection_terminal import ready_model
from test_viewmodel import FakeGateway


def test_connection_steps_reuse_preview_and_keep_protocol_details_collapsed(qtbot, contract):
    vm = MainViewModel(FakeGateway(), contract)
    window = MainWindow(vm)
    qtbot.addWidget(window)
    window.show()
    try:
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        progress = window._connection_progress
        canvas = progress.canvas
        stage = progress.stage
        assert progress.isVisible()
        assert progress.title.text() == '连接中'
        assert window._device_auth_summary.text() == '连接中'
        assert progress.hint.text() == '正在寻找设备'
        # Pre-rendered device clip (design decision 乙): the key-light chase loops while scanning.
        assert canvas is None and stage.current == 'search-loop.webp'
        # The clip lights the whole window behind the title bar and the three tabs (-13 第 4 条).
        assert stage.parent() is window._console_frame and stage.isVisible()
        assert stage.geometry() == window._console_frame.rect()
        assert stage.geometry().contains(window._top_navigation.geometry())
        for command in ('HELLO', 'AUTH_CHALLENGE', 'GET_CONFIG'):
            window.render(ScreenModel(AppState.CONNECTING, '正在读取：' + command))
            assert window._connection_progress is progress
            assert progress.canvas is canvas
            # Found at once: the search round finishes first, the found clip waits for it (design decision A1).
            assert stage.current == 'search-loop.webp' and stage.waiting
            assert progress.title.text() == '连接中'
            assert not window._connection_message.isVisible()
            assert not window._connection_details.isVisible()
        window.resize(800, 600)
        qtbot.wait(30)
        assert window.rect().contains(progress.hint.mapTo(window, progress.hint.rect().center()))
        window._connection_details_toggle.click()
        assert 'loading configuration' in window._connection_details.toPlainText()
        window.render(ScreenModel(AppState.AUTHENTICITY_FAILED, '认证失败', '检查设备身份'))
        # No device configuration yet: the same page stops instead of the old card
        # (没连设备页 方案 A). The line under the device says what happened.
        assert progress.isVisible() and stage.isVisible() and progress.resting
        assert not window._page_area.isVisible()
        assert window.findChild(QPushButton, 'connectDeviceButton').isEnabled()
        assert progress.hint.text() == '认证失败'
        assert not window._connection_message.isVisible()
    finally:
        vm.shutdown()


def test_reconnect_fades_into_same_editor_and_preserves_unsaved_name(qtbot, contract):
    gateway = FakeGateway()
    vm = MainViewModel(gateway, contract)
    window = MainWindow(vm)
    window._reduce_motion = False
    qtbot.addWidget(window)
    window.show()
    try:
        model = ready_model(contract)
        gateway.snapshot_ready.emit(model.snapshot)
        # The lit keys fade out (0.26 s, 0.3.2 第二轮), the found clip's ending plays
        # (about 1.6 s), then the fade to the page.
        qtbot.waitUntil(lambda: window._connection_transition_model is None
                        and window._connection_fade_target is None, timeout=4000)
        window._select_configuration_mode('normal')
        window._select_control('key.9')
        editor = window.findChild(QLineEdit, 'mappingShortNameEditor')
        original_name = editor.text()
        editor.setText('保留我的编辑')
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：GET_CONFIG', snapshot=model.snapshot))
        # Reconnecting to a device seen before keeps the page: the Mode page greys and its
        # bar shows the connecting steps; no 3D "连接中" page (design decision).
        progress = window._connection_progress
        assert progress is None or not progress.isVisible()
        assert window._page_area.isVisible()
        assert window.findChild(QLineEdit, 'mappingShortNameEditor') is editor
        window.render(vm.model)
        qtbot.waitUntil(lambda: window._connection_fade_target is None, timeout=1200)
        assert window._page_area.isVisible()
        assert window._page_area.graphicsEffect() is None
        assert window.findChild(QLineEdit, 'mappingShortNameEditor') is editor
        assert editor.text() == '保留我的编辑'
        editor.setText(original_name)
        window.render(vm.model)
    finally:
        window._cancel_connection_transition()
        current_editor = window.findChild(QLineEdit, 'mappingShortNameEditor')
        if current_editor is not None and 'original_name' in locals():
            current_editor.setText(original_name)
        vm.discard_draft()
        vm.shutdown()


def test_connection_fade_is_interrupted_by_failure_and_new_attempt(qtbot, contract):
    vm = MainViewModel(FakeGateway(), contract)
    window = MainWindow(vm)
    window._reduce_motion = False
    qtbot.addWidget(window)
    window.show()
    try:
        for state in (AppState.SCANNING, AppState.DISCONNECTED):
            window.render(ScreenModel(AppState.CONNECTING))
            window.render(ready_model(contract))
            assert window._connection_transition_model is not None
            window.render(ScreenModel(state, '连接已中断'))
            assert window._connection_transition_model is None
            assert window._connection_fade_target is None
            qtbot.wait(350)
            # Disconnected before anything was read: the page stays, stopped (方案 A).
            assert window._connection_progress.isVisible()
            assert window._connection_progress.resting == (state is not AppState.SCANNING)
    finally:
        vm.shutdown()


def test_connection_completion_skips_motion_when_requested(qtbot, contract):
    vm = MainViewModel(FakeGateway(), contract)
    window = MainWindow(vm)
    window._reduce_motion = True
    qtbot.addWidget(window)
    window.show()
    try:
        window.render(ScreenModel(AppState.CONNECTING))
        window.render(ready_model(contract))
        assert not window._connection_progress.isVisible()
        assert window._page_area.isVisible()
        assert window._connection_fade_target is None
    finally:
        vm.shutdown()


# --- Found clip ending before the Mode page (design ticket 第 2 条) ---------------------

def _first_connection(qtbot, contract, *, reduce_motion=False):
    vm = MainViewModel(FakeGateway(), contract)
    window = MainWindow(vm)
    window._reduce_motion = reduce_motion
    qtbot.addWidget(window)
    window.show()
    window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
    progress = window._connection_progress
    progress._reduce_motion = reduce_motion
    return vm, window, progress


def _on_mode_page(window):
    return (not window._connection_progress.isVisible() and window._page_area.isVisible()
            and window._connection_transition_model is None and window._connection_fade_target is None)


def test_found_ending_plays_once_then_mode_page(qtbot, contract):
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：GET_CONFIG'))
        found = progress.stage._movies['found.webp']
        starts = []
        found.started.connect(lambda: starts.append(1))
        ready = ready_model(contract)
        window.render(ready)
        # Connected, but the ending still plays: the page waits for it.
        assert window._connection_finale_waiting
        assert progress.isVisible() and not window._page_area.isVisible()
        assert progress.title.text() == '已连接'
        window.render(ready)  # more READY updates during the ending: kept, no restart
        qtbot.waitUntil(lambda: progress.stage.is_settled, timeout=4500)
        assert starts == [1]   # started once after the search round, never started over
        assert found.currentFrameNumber() == found.frameCount() - 1
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=1200)
        assert not window._connection_finale_guard.isActive()
    finally:
        vm.shutdown()


def test_connected_straight_from_scanning_still_plays_the_ending(qtbot, contract):
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        assert progress.stage.current == 'search-loop.webp'
        window.render(ready_model(contract))
        assert progress.stage.current == 'search-loop.webp' and progress.stage.waiting
        assert window._connection_finale_waiting
        qtbot.waitUntil(lambda: progress.stage.current == 'found.webp', timeout=2500)
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=4000)
    finally:
        vm.shutdown()


def test_fast_connection_still_shows_one_full_search_round(qtbot, contract):
    """Connected within a second, the six keys still each
    light once (one round, 1.56 s), the found clip starts on a round's last frame, plays
    to its end, then the Mode page."""
    from PySide6.QtCore import QElapsedTimer
    from controller_config.views.connection_progress import SEARCH_ROUND_FRAMES
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        clock = QElapsedTimer(); clock.start()
        search = progress.stage._movies['search-loop.webp']
        found = progress.stage._movies['found.webp']
        at_switch = []
        found.started.connect(lambda: at_switch.append((clock.elapsed(), search.currentFrameNumber())))
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        window.render(ready_model(contract))      # connected well inside a second
        # The guard covers the rest of the round plus the found clip.
        assert window._connection_finale_guard.interval() >= progress.stage.clip_ms('found.webp') + 800
        qtbot.waitUntil(lambda: bool(at_switch), timeout=2500)
        elapsed, frame = at_switch[0]
        assert elapsed >= 1400                                  # a whole round was shown
        assert (frame + 1) % SEARCH_ROUND_FRAMES == 0            # and it ended on a round's last frame
        qtbot.waitUntil(lambda: progress.stage.is_settled, timeout=2500)
        assert not _on_mode_page(window)                         # the found clip plays to its end first
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=1200)
    finally:
        vm.shutdown()


def test_slow_connection_does_not_wait_longer(qtbot, contract):
    """Searching already took more than a round: the found clip starts at the next round end."""
    from controller_config.views.connection_progress import SEARCH_ROUND_FRAMES
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        qtbot.wait(1800)                                         # more than one round of searching
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        assert progress.stage.frames_until_queued() < SEARCH_ROUND_FRAMES
        qtbot.waitUntil(lambda: progress.stage.current == 'found.webp', timeout=1700)
    finally:
        vm.shutdown()


def test_ending_already_held_fades_without_waiting(qtbot, contract):
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：GET_CONFIG'))
        qtbot.waitUntil(lambda: progress.stage.is_settled, timeout=4500)
        window.render(ready_model(contract))
        assert not window._connection_finale_waiting
        assert window._connection_fade_target is progress
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=1200)
    finally:
        vm.shutdown()


def test_failure_cancel_or_disconnect_during_ending_never_sticks(qtbot, contract):
    for state in (AppState.AUTHENTICITY_FAILED, AppState.DISCONNECTED, AppState.SCANNING):
        vm, window, progress = _first_connection(qtbot, contract)
        try:
            window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
            window.render(ready_model(contract))
            assert window._connection_finale_waiting
            window.render(ScreenModel(state, '连接已中断'))
            assert not window._connection_finale_waiting
            assert not window._connection_finale_guard.isActive()
            assert window._connection_transition_model is None
            # A late "ending finished" from the old clip must not fade anything.
            progress.settled.emit()
            assert window._connection_fade_target is None
            # A failure with no configuration read yet stops the same page (没连设备页 方案 A).
            assert progress.isVisible() and not window._page_area.isVisible()
            assert progress.resting == (state is not AppState.SCANNING)
            if progress.resting:
                qtbot.waitUntil(lambda: progress.stage.rest == 1.0, timeout=1000)
                assert progress.stage.current == 'found.webp' and not progress.stage.is_settled
        finally:
            vm.shutdown()


def test_stalled_ending_is_handed_over_by_the_guard(qtbot, contract, monkeypatch):
    import controller_config.views.main_window as main_window_module
    from controller_config.views.connection_progress import ConnectionProgress
    monkeypatch.setattr(main_window_module, 'CONNECTION_FINALE_GUARD_MS', 200)
    monkeypatch.setattr(ConnectionProgress, 'finale_ms', lambda self: 0)
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        window.render(ready_model(contract))
        progress.stage.stop()   # decoder stalls / window minimised: no "settled" ever comes
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=2000)
    finally:
        vm.shutdown()


def test_closing_during_ending_leaves_the_connection_page(qtbot, contract):
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        window.render(ready_model(contract))
        assert window._connection_finale_waiting
        window._cancel_connection_transition()
        assert not window._connection_finale_guard.isActive()
        progress.settled.emit()
        assert window._connection_fade_target is None
    finally:
        vm.shutdown()


def test_reduced_motion_in_the_clip_hands_over_at_once(qtbot, contract):
    vm, window, progress = _first_connection(qtbot, contract)
    progress._reduce_motion = True
    try:
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        window.render(ready_model(contract))
        assert not window._connection_finale_waiting
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=1200)
    finally:
        vm.shutdown()


def test_live_3d_fallback_does_not_wait_for_a_clip(qtbot, contract, monkeypatch):
    from controller_config.views import connection_progress
    monkeypatch.setattr(connection_progress.ClipStage, 'load', lambda self, name: False)
    vm, window, progress = _first_connection(qtbot, contract)
    try:
        assert progress.canvas is not None
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        window.render(ready_model(contract))
        assert not window._connection_finale_waiting
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=1200)
    finally:
        vm.shutdown()


# --- Small versions in the two dialogs (design ticket 第 2.2 条) -------------------------

def test_dialog_clip_waits_for_its_asset_then_plays_it(qtbot, monkeypatch):
    from controller_config.views import connection_progress as cp
    # Both small versions are rendered now (real-assembly model): the dialogs play them.
    assert cp.clip_exists(cp.BLE_HELP_CLIP) and cp.clip_exists(cp.AI_SETUP_CLIP)
    assert not cp.clip_exists('not-rendered.webp')
    assert cp.dialog_clip('not-rendered.webp', 320) is None
    real_path = cp._clip_path
    monkeypatch.setattr(cp, 'clip_exists', lambda name: True)
    monkeypatch.setattr(cp, '_clip_path', lambda name: real_path(cp.FOUND_CLIP))
    clip = cp.dialog_clip(cp.BLE_HELP_CLIP, 320)
    qtbot.addWidget(clip)
    assert isinstance(clip, cp.ClipStage) and clip.size().width() == 320
    assert clip.current == cp.BLE_HELP_CLIP


# --- No device: the same page, stopped (没连设备页 方案 A "用 A") ----------------

from controller_config.models import PortCandidate  # noqa: E402

pytestmark = pytest.mark.skip(reason="社区版不含 3D 连接动画片段")

REST_CASES = [
    # state, line under the device, note below it, button, official-recovery note, ring
    (AppState.NO_DEVICE, '尚未连接 BORING 设备', '插入 USB，或先在系统蓝牙设置中连接设备。', '连接设备', False, 'paused'),
    (AppState.DISCONNECTED, '设备连接已断开', '插入 USB，或先在系统蓝牙设置中连接设备。', '连接设备', False, 'paused'),
    (AppState.READ_FAILED, '配置未能读取', '读取超时', '重新连接并读取配置', False, 'failed'),
    # The second line says what fits the first one, not "insert USB" every time (-27-03 第三节第 7 条).
    (AppState.AUTHENTICITY_FAILED, '无法验证 BORING 设备身份', '这台设备没有通过认证。可以重新连接一次；仍不行请看下面的说明。',
     '重新连接', True, 'failed'),
    (AppState.INCOMPATIBLE, '这台设备与当前 BORING 控制台不兼容', '设备固件和这版软件对不上。可以重新连接一次；仍不行请看下面的说明。',
     '连接设备', True, 'failed'),
    (AppState.FIRMWARE_UPDATE_REQUIRED, '需要先更新固件', '请使用 USB 连接设备。', '连接 USB 后重新扫描', False, 'failed'),
]


def _rest_window(qtbot, contract, monkeypatch):
    vm = MainViewModel(FakeGateway(), contract)
    calls = []
    monkeypatch.setattr(vm, 'refresh', lambda: calls.append('refresh'))
    monkeypatch.setattr(vm, 'connect_candidate', lambda port: calls.append(port))
    window = MainWindow(vm)
    qtbot.addWidget(window)
    window.show()
    return vm, window, calls


def test_every_no_device_state_stops_the_connection_page_with_all_its_buttons(qtbot, contract, monkeypatch):
    vm, window, calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        progress = window._connection_progress
        for state, line, note, button, recovery, ring in REST_CASES:
            message = '读取超时' if state is AppState.READ_FAILED else line
            window.render(ScreenModel(state, message, '技术原因'))
            qtbot.waitUntil(lambda: progress.resting, timeout=2500)   # right after the search: one round first (M-01)
            assert window._connection_progress is progress and progress.isVisible() and progress.resting
            assert not window._page_area.isVisible()
            assert window.findChild(QWidget, 'devicePreviewPage') is None   # no old card anywhere
            assert progress.hint.text() == line
            assert progress.detail.isVisible() and progress.detail.text() == note
            assert progress.retry.isVisible() and progress.retry.isEnabled() and progress.retry.text() == button
            assert progress.recovery.isVisible() is recovery
            assert progress.ring._state == ring
            # The old card's book icon comes along as the 开机与操作说明 button.
            assert progress.guide is not None and progress.guide.isVisible()
            assert progress.guide.objectName() == 'openOnboardingGuide'
            # The header keeps 连接详情 only; its line moved under the device. Plain "no
            # device" has nothing in it but the scan log: no 连接详情 there (-27-03 第三节第 7 条).
            assert not window._connection_message.isVisible()
            assert window._connection_details_toggle.isVisible() is (state is not AppState.NO_DEVICE)
            assert not progress.candidates.isVisible() and not progress.pick.isVisible()
            assert progress.stage.current == 'found.webp'
        progress.retry.click()
        assert calls == ['refresh']
    finally:
        vm.shutdown()


def test_several_devices_are_picked_under_the_device(qtbot, contract, monkeypatch):
    vm, window, calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        two = (PortCandidate('/dev/cu.a', 'BORING', serial_number='A1B2C3D4'),
               PortCandidate('/dev/cu.b', 'BORING', serial_number='E5F6A7B8'))
        window.render(ScreenModel(AppState.MULTIPLE_DEVICES, '找到 2 台 BORING 设备，请选择一台', candidates=two))
        progress = window._connection_progress
        qtbot.waitUntil(lambda: progress.resting, timeout=2500)       # the opening search finishes its round (M-01)
        assert progress.resting and progress.candidates.isVisible() and progress.pick.isVisible()
        assert progress.candidates.count() == 2
        assert progress.pick.property('buttonRole') == 'primary'
        assert progress.retry.property('buttonRole') == 'secondary'
        assert not window._connection_candidates.isVisible() and not window._connect_selected.isVisible()
        progress.candidates.setCurrentIndex(1)
        progress.pick.click()
        progress.retry.click()
        assert calls == ['/dev/cu.b', 'refresh']
    finally:
        vm.shutdown()


def test_prompt_and_settings_keep_their_own_pages_without_a_device(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        vm._set(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))   # navigating re-renders vm.model
        assert window._connection_progress.isVisible()
        for page in ('prompts', 'settings'):
            window._navigate(page)
            assert not window._connection_progress.isVisible() and window._page_area.isVisible()
            assert window._connection_message.isVisible()
        window._navigate('overview')
        assert window._connection_progress.isVisible() and window._connection_progress.resting
    finally:
        vm.shutdown()


def test_stopped_page_starts_again_and_plays_the_ending_when_the_device_comes(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    window._reduce_motion = False
    try:
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        progress = window._connection_progress
        progress._reduce_motion = False
        # Opening the Console starts with a search: the first "no device" waits a round (M-01).
        qtbot.waitUntil(lambda: progress.stage.rest == 1.0, timeout=3000)
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        assert not progress.resting and not progress.retry.isVisible()
        assert progress.stage.current == 'search-loop.webp'
        qtbot.waitUntil(lambda: progress.stage.rest == 0.0, timeout=1000)
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        assert not progress.resting and progress.holding_rest            # held: the search round goes on (M-01)
        window.render(ScreenModel(AppState.CONNECTING, '正在读取：HELLO'))
        assert not progress.resting and not progress.holding_rest        # the device came: the held page is dropped
        qtbot.waitUntil(lambda: progress.stage.current == 'found.webp', timeout=2500)
        window.render(ready_model(contract))
        qtbot.waitUntil(lambda: _on_mode_page(window), timeout=4000)
    finally:
        window._cancel_connection_transition()
        vm.shutdown()


def test_reduced_motion_stops_without_moving(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        progress = window._connection_progress
        progress._reduce_motion = True
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        assert not progress.resting                                      # still says 正在寻找设备 for a round (M-01)
        qtbot.waitUntil(lambda: progress.resting, timeout=2500)
        assert progress.stage.rest == 1.0   # then at once, no 0.26 s move
    finally:
        vm.shutdown()


def test_stopped_page_buttons_share_one_shape_and_show_whole_device_names(qtbot, contract, monkeypatch):
    # 真屏: "这一共四个按钮，有三种不同的形状啊" — one height, one capsule.
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.resize(960, 640)
        two = (PortCandidate('/dev/cu.usbmodem1101', 'BORING', serial_number='A1B2C3D4'),
               PortCandidate('/dev/cu.usbmodem1201', 'BORING', serial_number='E5F6A7B8'))
        window.render(ScreenModel(AppState.MULTIPLE_DEVICES, '找到 2 台 BORING 设备，请选择一台', candidates=two))
        progress = window._connection_progress
        qtbot.wait(50)
        row = [progress.candidates, progress.pick, progress.retry, progress.guide]
        assert len({widget.height() for widget in row}) == 1
        # Nothing of the row falls outside the narrowest window.
        for widget in row:
            box = widget.rect().translated(widget.mapTo(window, widget.rect().topLeft()))
            assert window.rect().contains(box), widget.objectName()
        # The device name is shown whole (port and serial tail tell two devices apart).
        metrics = progress.candidates.fontMetrics()
        assert progress.candidates.width() > metrics.horizontalAdvance(progress.candidates.currentText())
    finally:
        vm.shutdown()


# --- M-01: pressing 连接设备 with no device must not flash ----

def test_no_device_right_after_pressing_connect_keeps_searching_one_round(qtbot, contract, monkeypatch):
    from PySide6.QtCore import QElapsedTimer
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    window._reduce_motion = False
    try:
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        progress = window._connection_progress
        progress._reduce_motion = False
        # Opening the Console starts with a search: the first "no device" waits a round (M-01).
        qtbot.waitUntil(lambda: progress.stage.rest == 1.0, timeout=3000)
        clock = QElapsedTimer(); clock.start()
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))       # 连接设备 pressed
        window.render(ScreenModel(AppState.NO_DEVICE, '未找到 BORING 设备'))  # nothing there, a moment later
        # The searching page stays: no buttons, the loop goes on, the capsule still says 连接中.
        assert not progress.resting and progress.holding_rest and not progress.retry.isVisible()
        assert progress.hint.text() == '正在寻找设备' and progress.stage.current == 'search-loop.webp'
        assert window._device_auth_summary.text() == '连接中'
        qtbot.waitUntil(lambda: progress.resting, timeout=2500)
        assert clock.elapsed() >= 1400                                   # a whole round was shown
        # Then it turns into the stopped page in place: same widget, buttons back, words updated.
        assert window._connection_progress is progress and progress.retry.isVisible()
        assert progress.hint.text() == '未找到 BORING 设备'
        assert window._device_auth_summary.text() != '连接中'
    finally:
        vm.shutdown()


def test_no_device_after_a_whole_round_stops_at_once(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        progress = window._connection_progress
        qtbot.wait(1700)
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        assert progress.resting and not progress.holding_rest
    finally:
        vm.shutdown()


def test_reduced_motion_also_waits_a_round_before_no_device(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        progress = window._connection_progress
        progress._reduce_motion = True
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        assert not progress.resting                                      # no flash of words and buttons either
        qtbot.waitUntil(lambda: progress.resting, timeout=2500)
        assert progress.stage.rest == 1.0
    finally:
        vm.shutdown()


def test_leaving_the_page_drops_a_held_no_device(qtbot, contract, monkeypatch):
    vm, window, _calls = _rest_window(qtbot, contract, monkeypatch)
    try:
        window.render(ScreenModel(AppState.SCANNING, '扫描设备'))
        progress = window._connection_progress
        window.render(ScreenModel(AppState.NO_DEVICE, '尚未连接 BORING 设备'))
        assert progress.holding_rest
        progress.hide()
        assert not progress.holding_rest
        qtbot.wait(1800)
        assert not progress.resting                                      # nothing comes back later
    finally:
        vm.shutdown()


def test_the_lit_keys_fade_out_before_the_found_clip_plays(qtbot):
    """The search loop's last frame, three keys lit,
    fades out over the found clip's first frame (same angle, keys dark) in the stopped
    page's 0.26 s, the found clip holding that frame meanwhile; never one dark frame."""
    from PySide6.QtGui import QMovie
    from controller_config.style import tokens
    from controller_config.views import connection_progress as cp
    stage = cp.ClipStage()
    qtbot.addWidget(stage)
    stage.resize(288, 192)
    stage.show()
    assert stage.load(cp.SEARCH_CLIP) and stage.load(cp.FOUND_CLIP)
    stage.play(cp.SEARCH_CLIP, loop=True)
    qtbot.wait(100)
    stage.play_after_round(cp.FOUND_CLIP)
    qtbot.waitUntil(lambda: stage.current == cp.FOUND_CLIP, timeout=3000)
    found = stage._movies[cp.FOUND_CLIP]
    assert stage._fade_from is not None and stage._fade < 1.0         # the lit frame is still there, fading
    assert found.state() is QMovie.MovieState.Paused and found.currentFrameNumber() == 0
    assert stage._rest_motion.duration() == tokens.CONNECTION_REST_MS
    fades = [stage._fade]
    for _ in range(6):
        qtbot.wait(30)
        fades.append(stage._fade)
    assert fades == sorted(fades)                                      # only ever dimmer, no jump back
    qtbot.waitUntil(lambda: found.state() is QMovie.MovieState.Running, timeout=1000)
    assert stage._fade_from is None                                    # faded out, then it plays
