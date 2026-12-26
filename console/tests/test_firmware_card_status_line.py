"""固件更新页"当前固件"卡的状态行 (design decision A2, 0.3.2 最终包).

The line sits right under the version, like the 设备固件 card in Settings; on an
error an orange triangle goes in front and the words stay grey instead of the
whole line turning orange.
"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QLabel, QWidget

from controller_config.firmware_release import RemoteFirmwareCheck, RemoteFirmwareState
from controller_config.style import tokens
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.viewmodels.main import MainViewModel
from controller_config.views.main_window import MainWindow
from test_firmware_transaction import FirmwareGateway


def _page(qtbot, contract, remote: RemoteFirmwareCheck):
    gateway = FirmwareGateway()
    vm = MainViewModel(gateway, contract)
    gateway.snapshot_ready.emit(_power_v2_snapshot(contract, read_only=False))
    window = MainWindow(vm)
    qtbot.addWidget(window)
    vm._remote_firmware = remote
    vm.navigate("firmware")
    window.show()
    card = window.findChild(QWidget, "firmwareUpdateFocusCard")
    return vm, window, card


def _y(widget, card) -> int:
    return widget.mapTo(card, widget.rect().topLeft()).y()


def test_the_status_line_is_under_the_version(qtbot, contract):
    vm, window, card = _page(qtbot, contract, RemoteFirmwareCheck(
        state=RemoteFirmwareState.CURRENT, message="已是最新官方固件"))
    qtbot.wait(20)
    version = card.findChild(QLabel, "firmwareCurrentVersion")
    message = card.findChild(QLabel, "remoteFirmwareMessage")
    origin = card.findChild(QLabel, "firmwareOrigin")
    assert _y(version, card) < _y(origin, card) < _y(message, card)
    # It comes before the buttons, not at the bottom of the card.
    check = window.findChild(QWidget, "checkRemoteFirmware")
    assert _y(message, card) < _y(check, card)
    assert card.findChild(QWidget, "firmwareMessageFailed") is None
    vm.shutdown()


def test_an_error_puts_a_triangle_in_front_and_keeps_the_words_grey(qtbot, contract):
    vm, window, card = _page(qtbot, contract, RemoteFirmwareCheck(
        state=RemoteFirmwareState.FAILED, message="暂时连不上更新服务"))
    message = card.findChild(QLabel, "remoteFirmwareMessage")
    icon = card.findChild(QWidget, "firmwareMessageFailed")
    assert icon is not None and icon.isVisibleTo(card)
    assert tokens.TEXT_SECONDARY in message.styleSheet()
    assert "#dc9b86" not in message.styleSheet()
    vm.shutdown()
