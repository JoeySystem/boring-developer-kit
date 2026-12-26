"""One focus ring on Mac and Windows: orange #FF9A52, after Tab or a click.

a click leaves the ring too: the clicked button and the clicked top tab keep it.
Every button on the main pages is focused in turn and must show the orange.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QPushButton

from controller_config.style import tokens

from test_session_recovery import session  # noqa: F401 - fixture


def _orange_edge(button: QPushButton) -> bool:
    image = button.grab().toImage()
    want = QColor(tokens.ACCENT_FOCUS)
    edge = [(x, y) for y in range(image.height()) for x in (0, 1, 2, image.width() - 3, image.width() - 2, image.width() - 1)]
    edge += [(x, y) for x in range(image.width()) for y in (0, 1, 2, image.height() - 3, image.height() - 2, image.height() - 1)]
    for x, y in edge:
        colour = QColor(image.pixel(x, y))
        if abs(colour.red() - want.red()) < 40 and abs(colour.green() - want.green()) < 40 and abs(colour.blue() - want.blue()) < 50:
            return True
    return False


def _buttons_without_ring(window, qtbot) -> list[str]:
    missing = []
    for button in window.findChildren(QPushButton):
        if (not button.isVisible() or not button.isEnabled() or button.width() < 8
                or button.focusPolicy() == Qt.FocusPolicy.NoFocus):
            continue
        button.setFocus(Qt.FocusReason.MouseFocusReason)
        qtbot.wait(5)
        if button.hasFocus() and not _orange_edge(button):
            missing.append(f"{button.objectName() or type(button).__name__} {button.text()!r}")
    return sorted(set(missing))


@pytest.mark.parametrize("section", ["device", "ai", "system", "updates"])
def test_every_clicked_button_on_the_settings_wall_keeps_the_orange_ring(session, qtbot, section):
    window, *_rest = session
    window._select_settings_section(section)
    qtbot.wait(50)
    assert _buttons_without_ring(window, qtbot) == []


def test_the_clicked_top_tab_keeps_the_orange_ring(session, qtbot):
    window, *_rest = session
    tabs = [tab for tab in window.findChildren(QPushButton, "navIconButton") if tab.isVisible()]
    assert tabs
    for tab in tabs:
        tab.setFocus(Qt.FocusReason.MouseFocusReason)
        qtbot.wait(5)
        assert _orange_edge(tab), tab.text()


# -- after a Tab: only the orange ring, no square frame of Fusion's (0.3.2 第二轮 第 2 件) --

def _bluish(button: QPushButton) -> int:
    image = button.grab().toImage()
    return sum(1 for y in range(image.height()) for x in range(image.width())
               if (lambda c: c.blue() > c.red() + 25 and c.blue() > 60)(QColor(image.pixel(x, y))))


def _tab_through(root, qtbot, steps: int = 40) -> dict[str, tuple[int, bool]]:
    """Press Tab `steps` times in `root`; every button it stops on: (bluish pixels, orange ring)."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    root.activateWindow()
    qtbot.wait(20)
    seen = {}
    for _ in range(steps):
        QTest.keyClick(QApplication.focusWidget() or root, Qt.Key.Key_Tab)
        widget = QApplication.focusWidget()
        if isinstance(widget, QPushButton) and widget.isVisible() and widget.width() >= 8:
            qtbot.wait(5)
            seen[f"{widget.objectName() or type(widget).__name__} {widget.text()!r}"] = (
                _bluish(widget), _orange_edge(widget))
    return seen


def test_tab_leaves_only_the_orange_ring_on_the_bluetooth_dialog(qtbot, contract, tmp_path):
    from controller_config.models import AppState
    from controller_config.transport.demo import _power_v2_snapshot
    from controller_config.viewmodels.main import MainViewModel
    from controller_config.views.ble_connections import BleConnectionsDialog
    from PySide6.QtCore import QSettings
    from test_viewmodel import FakeGateway
    gateway = FakeGateway()
    vm = MainViewModel(gateway, contract)
    snapshot = _power_v2_snapshot(contract, read_only=False)
    gateway.snapshot_ready.emit(snapshot)
    dialog = BleConnectionsDialog(vm, snapshot, AppState.READY,
                                  settings=QSettings(str(tmp_path / "c.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(dialog)
    dialog.show()
    seen = _tab_through(dialog, qtbot, steps=12)
    assert any("bleConnectionHelp" in name for name in seen)        # 如何用设备切换, the button in 图 10
    assert {name: value for name, value in seen.items() if value[0] or not value[1]} == {}
    dialog.reject()
    vm.shutdown()


def test_tab_leaves_only_the_orange_ring_across_the_settings_wall(session, qtbot):
    window, *_rest = session
    window._select_settings_section("device")
    qtbot.wait(50)
    seen = _tab_through(window, qtbot)
    assert seen
    assert {name: value for name, value in seen.items() if value[0] or not value[1]} == {}
