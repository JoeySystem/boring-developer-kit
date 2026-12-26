from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from PySide6.QtCore import QTimer, Qt, QSettings
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QPushButton, QMessageBox
from shiboken6 import isValid

from controller_config.background_helper import PromptBackgroundController
from controller_config.protocol.bootstrap import StatusSession
from controller_config.protocol.framing import Frame, RESPONSE_FLAG
from controller_config.transport.qt_serial import SerialWorker

from controller_config.transport.demo import DemoGateway
from controller_config.viewmodels.main import MainViewModel
from controller_config.views.main_window import MainWindow
from controller_config.views.mode_page import ModeStage
from notice_helpers import pick


def test_profile_menu_survives_codex_traffic_counter_update(qtbot, contract):
    model = MainViewModel(DemoGateway(contract, "ready"), contract)
    window = MainWindow(model)
    qtbot.addWidget(window)
    window.show()
    model.start()
    qtbot.waitUntil(lambda: model.draft is not None)
    # A first connection lets the found clip's ending play (about 1.6 s) first.
    qtbot.waitUntil(lambda: window._connection_transition_model is None, timeout=4000)  # the connect ending, 0.26 s longer since the lit keys fade (0.3.2)
    qtbot.wait(400)
    # The set's name chip on the Mode page's bottom bar opens 全部方案 (Mode页 定稿 v1, 10);
    # each screen's ··· opens that screen's menu.
    stage = next(stage for stage in window.findChildren(ModeStage) if stage.isVisible())
    qtbot.mouseClick(stage.bar.profile, Qt.LeftButton)
    stage = next(stage for stage in window.findChildren(ModeStage) if stage.isVisible())
    assert stage.overview_shown()
    button = next(card.more for card in stage.overview.cards if card.more is not None)
    opened = []
    observed = []

    def catch_menu():
        opened.append(QApplication.activePopupWidget())

    def update_traffic():
        status = deepcopy(model.model.snapshot.status)
        status.setdefault("codex_micro", {})["rx_output_reports"] = 109
        model._on_status_updated(status)

    def inspect_menu():
        menu = opened[0] if opened else None
        observed.append(menu is not None and isValid(menu) and menu.objectName() == "modeScreenMenu"
                        and menu.isVisible())
        if menu is not None and isValid(menu):
            menu.close()

    QTimer.singleShot(30, catch_menu)
    QTimer.singleShot(60, update_traffic)
    QTimer.singleShot(150, inspect_menu)
    qtbot.mouseClick(button, Qt.LeftButton)
    qtbot.waitUntil(lambda: bool(observed))
    assert observed == [True]
    assert model.model.snapshot.status["codex_micro"]["rx_output_reports"] == 109
    assert any(stage.overview_shown() for stage in window.findChildren(ModeStage) if stage.isVisible())


def test_native_quit_action_uses_draft_cancel_and_discard(qtbot, qapp, contract, tmp_path, monkeypatch):
    model = MainViewModel(DemoGateway(contract, "ready"), contract)
    background = PromptBackgroundController(qapp, shutdown=model.shutdown,
        settings=QSettings(str(tmp_path / "ui.ini"), QSettings.IniFormat), platform="linux")
    window = MainWindow(model, background_controller=background)
    background.attach_window(window)
    qtbot.addWidget(window)
    window.show()
    model.start()
    qtbot.waitUntil(lambda: model.draft is not None)
    model.create_profile()
    # The edit could not be written (failed, offline): quitting asks as before.
    # Waiting for a write in flight: test_autosave_ui.
    monkeypatch.setattr(window, "_autosave_must_finish", lambda: False)
    quits = []
    prompts = []
    monkeypatch.setattr(qapp, "quit", lambda: quits.append(True))
    decision = ["cancel"]
    prompts = pick(monkeypatch, lambda _title, _text, _keys: decision[0])
    action = window.findChild(QAction, "quitApplicationAction")
    try:
        assert action is not None
        assert action.menuRole() == QAction.QuitRole
        assert action.shortcut() == QKeySequence(QKeySequence.Quit)
        action.trigger()
        assert prompts and model.draft.is_dirty
        assert not quits and not background.quitting
        decision[0] = "discard"
        action.trigger()
        assert quits == [True]
        assert background.quitting
        assert not model.draft.is_dirty
    finally:
        model.discard_draft()


def test_status_timeout_retries_once_then_accepts_reply(contract, load_fixture):
    sent, done, errors = [], [], []
    session = StatusSession(contract=contract, send=lambda cmd, rid: sent.append((cmd, rid)),
        completed=done.append, failed=errors.append, request_id=7)
    session.start()
    session.timeout()
    assert not errors and not session.finished
    assert len(sent) == 2
    payload = load_fixture("status-matrix12-power-v2-v1.json")
    session.accept(Frame(1, 0, 0x7E, RESPONSE_FLAG, 7, json.dumps(payload).encode()))
    assert len(done) == 1 and not errors
    session.timeout()
    assert len(sent) == 2


def test_status_timeout_does_not_retry_forever(contract):
    sent, errors = [], []
    session = StatusSession(contract=contract, send=lambda cmd, rid: sent.append(rid),
        completed=lambda _: None, failed=errors.append, request_id=8)
    session.start()
    session.timeout()
    assert not errors
    session.timeout()
    assert session.finished and len(errors) == 1 and sent == [8, 8]


@pytest.mark.parametrize("field,value", [("active_slot", 2), ("ble_connected", True), ("slots", [{"slot": 1, "paired": True}])])
def test_visible_bluetooth_changes_still_refresh_page(qtbot, contract, field, value):
    model = MainViewModel(DemoGateway(contract, "ready"), contract)
    model.start()
    qtbot.waitUntil(lambda: model.draft is not None)
    updates = []
    model.changed.connect(updates.append)
    status = deepcopy(model.model.snapshot.status)
    status.setdefault("codex_micro", {})[field] = value
    model._on_status_updated(status)
    assert len(updates) == 1


def test_status_retry_keeps_port_and_queued_write_until_reply(qtbot, contract, load_fixture, monkeypatch):
    from controller_config.protocol.bootstrap import Command
    worker = SerialWorker(contract)
    worker._serial = SimpleNamespace(isOpen=lambda: True)
    sent, failures, closed = [], [], []
    worker.failure.connect(lambda *args: failures.append(args))
    monkeypatch.setattr(worker, "close", lambda: closed.append(True))
    monkeypatch.setattr(worker, "_send_command", lambda cmd, rid: sent.append((cmd, rid)))
    worker._poll_status()
    rid = sent[0][1]
    worker.execute_command(Command("SET_CONFIG", 0x12, {}))
    worker._on_request_timeout()
    assert not failures and not closed
    assert [cmd.name for cmd, _ in sent] == ["GET_STATUS", "GET_STATUS"]
    payload = load_fixture("status-matrix12-power-v2-v1.json")
    worker._session.accept(Frame(1, 0, 0x7E, RESPONSE_FLAG, rid, json.dumps(payload).encode()))
    assert sent[-1][0].name == "SET_CONFIG"
    assert not failures and not closed


def test_status_invalid_reply_is_not_retried(contract):
    sent, errors = [], []
    session = StatusSession(contract=contract, send=lambda cmd, rid: sent.append(rid),
        completed=lambda _: None, failed=errors.append, request_id=9)
    session.start()
    session.accept(Frame(1, 0, 0x7E, RESPONSE_FLAG, 9, b'{}'))
    assert errors and session.finished
    session.timeout()
    assert sent == [9]
