"""no blank white window flashes while a page is rebuilt (Windows 11).

Clicking 检查在线更新 rebuilt the firmware page twice per check (checking, then the
result); each rebuild showed 「手动安装」 and 「高级选项」 before they were in the window, so
Windows drew each as a titled white window for a moment. The lighting page did the same
with its tile icons and titles. These tests watch every show and fail on such a window.
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from controller_config.firmware_release import RemoteFirmwareState
from controller_config.viewmodels.main import MainViewModel
from controller_config.views.main_window import MainWindow
from controller_config.views.preferences_editor import PreferencesEditor
from controller_config.views.ui.visibility import set_shown
from stray_windows import StrayWindowSpy, is_stray_window
from test_firmware_release import (  # noqa: F401 - the autouse fixtures sign the demo firmware
    FakeReleaseSource, RecordingDemoGateway, _bundle, _release, _resign,
    official_demo_release, trust_test_signing_key,
)
from test_session_recovery import session  # noqa: F401 - fixture


@pytest.fixture
def spy(qapp):
    watcher = StrayWindowSpy()
    qapp.installEventFilter(watcher)
    yield watcher
    qapp.removeEventFilter(watcher)


class _Shows(StrayWindowSpy):
    """Every stray show, whoever makes it (the unit tests call set_shown themselves)."""

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt virtual method
        if event.type() == event.Type.Show and is_stray_window(watched):
            self.strays.append(watched.objectName())
        return False


@pytest.fixture
def shows(qapp):
    watcher = _Shows()
    qapp.installEventFilter(watcher)
    yield watcher.strays
    qapp.removeEventFilter(watcher)


def test_set_shown_without_a_parent_opens_no_window_and_shows_once_placed(qtbot, shows):
    host = QWidget(objectName="host")
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    fresh, hidden_then_shown, hidden = (QLabel(objectName=name) for name in ("fresh", "again", "hidden"))
    hidden_then_shown.hide()
    for label, shown in ((fresh, True), (hidden_then_shown, True), (hidden, False)):
        set_shown(label, shown)
        layout.addWidget(label)

    assert shows == []                     # not one window of its own
    host.show()
    QApplication.processEvents()
    assert fresh.isVisible() and hidden_then_shown.isVisible()
    assert hidden.isHidden() and not hidden.isVisible()


def test_set_shown_on_a_placed_widget_is_set_visible(qtbot, shows):
    host = QWidget(objectName="host")
    qtbot.addWidget(host)
    label = QLabel(objectName="placed")
    QVBoxLayout(host).addWidget(label)
    host.show()
    set_shown(label, False)
    assert label.isHidden()
    set_shown(label, True)
    assert label.isVisible()
    assert shows == ["host"]               # the host is a window on purpose; the label never


def test_a_shown_widget_without_a_parent_is_what_the_spy_catches(qtbot, shows):
    """The spy itself: plain setVisible(True) before placing is exactly the window."""
    label = QLabel(objectName="early")
    qtbot.addWidget(label)
    label.setVisible(True)
    assert shows == ["early"]


def _current_release(contract, view_model):
    bundle = _bundle(contract, build_id=view_model.model.snapshot.versions["build_id"])
    bundle.manifest["version"] = view_model.model.snapshot.versions["firmware"]
    return _release(_resign(bundle))


def test_checking_online_firmware_opens_no_window(qtbot, contract, spy):
    source = FakeReleaseSource()
    view_model = MainViewModel(RecordingDemoGateway(contract, "ready"), contract,
                               firmware_release_source=source)
    window = MainWindow(view_model)
    qtbot.addWidget(window)
    window.show()
    view_model.start()
    qtbot.waitUntil(lambda: view_model.model.snapshot is not None, timeout=1000)
    view_model.navigate("firmware")
    release = _current_release(contract, view_model)
    source.release_found.emit(release)
    qtbot.waitUntil(lambda: window.findChild(QPushButton, "checkRemoteFirmware") is not None, timeout=5000)
    assert view_model.remote_firmware.state is RemoteFirmwareState.CURRENT

    for _ in range(3):   # the designer's video: several checks in a row, each a rebuild or two
        window.findChild(QPushButton, "checkRemoteFirmware").click()
        assert view_model.remote_firmware.state is RemoteFirmwareState.CHECKING
        source.release_found.emit(release)
        qtbot.waitUntil(lambda: view_model.remote_firmware.state is RemoteFirmwareState.CURRENT)
        qtbot.waitUntil(lambda: window.findChild(QPushButton, "checkRemoteFirmware") is not None)

    assert len(source.snapshots) >= 3
    assert spy.strays == []


def test_opening_the_lighting_page_opens_no_window(session, qtbot, spy):
    window, view_model, _gateway, _snapshot, _store = session
    window.show()
    view_model.navigate("lighting")
    qtbot.waitUntil(lambda: window.findChild(PreferencesEditor) is not None, timeout=5000)
    view_model.navigate("overview")
    qtbot.wait(50)
    view_model.navigate("lighting")
    qtbot.wait(50)
    assert spy.strays == []
