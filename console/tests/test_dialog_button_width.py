"""No button in a dialog is pulled across the dialog (the firmware owner, 0.3.2, Windows and Mac).

Every button inside a dialog is as wide as its text plus padding (B v0.4: at
least 88 wide, 18 side padding). The check opens each dialog, shows every
hidden part too (buttons that appear only after picking a picture, on an
error, or on a later step), and fails on any button wider than its own size
hint: that only happens when a layout stretches it.
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout, QWidget

from controller_config.views.ui import Button, Dialog, LARGE, MEDIUM, SegmentedControl
from controller_config.views.ui.dialog import PADDING, trailing_buttons

from test_session_recovery import session  # noqa: F401 - fixture

# Designed as two cards side by side in the first-run guide, not buttons.
CHOICE_CARDS = {"guideUSB", "guideBluetooth"}
SLACK = 2


def _show_everything(dialog: QDialog) -> None:
    for widget in dialog.findChildren(QWidget):
        if not widget.isWindow() and not widget.isVisibleTo(dialog):
            widget.setVisible(True)
    if isinstance(dialog, Dialog):
        dialog.fit()
    dialog.layout().activate()


def stretched_buttons(dialog: QDialog, qtbot) -> list[str]:
    if not dialog.isVisible():
        dialog.show()
    _show_everything(dialog)
    qtbot.wait(20)
    found = []
    for button in dialog.findChildren(QPushButton):
        if (not button.isVisibleTo(dialog) or button.objectName() in CHOICE_CARDS
                or isinstance(button.parentWidget(), SegmentedControl)):
            continue
        natural = max(button.sizeHint().width(), button.minimumSizeHint().width(), button.minimumWidth())
        if button.width() > natural + SLACK:
            found.append(f"{button.objectName() or type(button).__name__} {button.text()!r}: "
                         f"{button.width()} wide, text needs {natural}")
    return found


def _dialog_with(content: QWidget, qtbot, *, width: int = LARGE) -> Dialog:
    dialog = Dialog(None, "检查", width=width)
    dialog.body_layout().addWidget(content)
    qtbot.addWidget(dialog)
    return dialog


def test_the_check_catches_a_button_left_in_a_column(qtbot):
    column = QWidget()
    layout = QVBoxLayout(column)
    layout.addWidget(Button("选择首页图片", "primary", object_name="stretched"))
    layout.addLayout(trailing_buttons(Button("取消", object_name="fine")))
    found = stretched_buttons(_dialog_with(column, qtbot), qtbot)
    assert len(found) == 1 and found[0].startswith("stretched ")


def test_screen_icon_dialog_buttons_fit_their_text_at_the_right(qtbot):
    from controller_config.views.screen_icon_editor import ScreenIconDraft, ScreenIconEditor

    editor = ScreenIconEditor(ScreenIconDraft(), device_supported=True)
    dialog = _dialog_with(editor, qtbot)
    assert stretched_buttons(dialog, qtbot) == []
    # The picture button the firmware owner saw as a bar: now its own width, in the closing row.
    button = editor.import_button
    inner = LARGE - 2 * PADDING
    assert button.width() < inner / 2
    # 应用到设备 is the primary one, so it comes last, at the right edge.
    write, reset = editor.device_buttons["screenIconWrite"], editor.device_buttons["screenIconReset"]
    assert button.x() < reset.x() < write.x()
    assert abs(write.mapTo(editor, write.rect().topRight()).x() + 1 - editor.width()) <= SLACK


def test_screen_glyph_editor_buttons_fit_their_text(qtbot):
    from controller_config.views.screen_glyph_editor import ScreenGlyphEditor

    assert stretched_buttons(_dialog_with(ScreenGlyphEditor({}), qtbot), qtbot) == []


def test_voice_recovery_choices_fit_their_text(qtbot):
    from controller_config.views.voice_recovery import VoiceRecoveryPanel

    panel = VoiceRecoveryPanel(toggle_name="toggle", options_name="options", button_prefix="repair_")
    assert stretched_buttons(_dialog_with(panel, qtbot), qtbot) == []


def test_diagnosis_prompt_kinds_fit_their_text(qtbot):
    from controller_config.views.ui.diagnosis_prompt import DiagnosisPromptDialog

    dialog = DiagnosisPromptDialog(None, lambda: "")
    qtbot.addWidget(dialog)
    assert stretched_buttons(dialog, qtbot) == []
    assert dialog.width() == MEDIUM


@pytest.fixture
def checked_dialogs(monkeypatch, qtbot):
    """Dialogs that would block in exec() are checked while open, then closed
    (their openers delete them right after exec returns)."""
    found: dict[str, list[str]] = {}

    def check_instead(dialog, *_args):
        found[dialog.objectName()] = stretched_buttons(dialog, qtbot)
        dialog.hide()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", check_instead)
    return found


def test_window_dialogs_have_no_stretched_buttons(session, checked_dialogs, qtbot):
    window, vm, _gateway, snapshot, _store = session
    window._open_ble_name_editor()
    window._show_ble_slots(snapshot, vm.model.state)
    window._show_ai_setup()
    dialog = window._ai_setup_dialog
    checked_dialogs[dialog.objectName()] = stretched_buttons(dialog, qtbot)
    dialog.hide()
    assert checked_dialogs == {"settingsCardDialog": [], "bleSlotsDialog": [], "aiSetupDialog": []}


def _same_row_as_close(dialog: Dialog, buttons) -> bool:
    close = dialog.close_button
    centre = close.mapTo(dialog, close.rect().center()).y()
    return all(abs(button.mapTo(dialog, button.rect().center()).y() - centre) <= SLACK
               and button.mapTo(dialog, button.rect().topLeft()).x() > close.x() + close.width()
               for button in buttons)


def test_screen_icon_actions_share_the_row_with_the_close_button(qtbot):
    # ✕ on the left, the dialog's buttons on the right of one row.
    from controller_config.views.screen_icon_editor import ScreenIconDraft, ScreenIconEditor

    editor = ScreenIconEditor(ScreenIconDraft(), device_supported=True)
    dialog = _dialog_with(editor, qtbot)
    dialog.adopt_row(editor.dialog_buttons)
    dialog.show()
    _show_everything(dialog)
    qtbot.wait(20)
    buttons = [editor.import_button, *editor.device_buttons.values()]
    assert _same_row_as_close(dialog, buttons)
    assert editor.dialog_buttons.parentWidget() is dialog
    assert stretched_buttons(dialog, qtbot) == []


def test_ble_name_actions_share_the_row_with_the_close_button(session, monkeypatch, qtbot):
    window, *_rest = session
    seen = []

    def check(dialog, *_args):
        dialog.show()
        qtbot.wait(20)
        editor = dialog.findChild(QWidget, "bleNameEditor")
        seen.append(_same_row_as_close(dialog, [editor.save_button]))
        dialog.hide()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", check)
    window._open_ble_name_editor()
    assert seen == [True]


def test_a_short_button_is_88_wide_and_40_high_in_every_kind(qtbot):
    # QSS min-width is the content box: 88 there made "取消" 126 wide (0.3.2 第二轮, 图 09).
    from controller_config.style import tokens
    from controller_config.style.sheets import application_stylesheet
    holder = QWidget()
    holder.setStyleSheet(application_stylesheet())
    qtbot.addWidget(holder)
    for kind in ("primary", "secondary", "cream"):
        button = Button("取消", kind, parent=holder)
        button.ensurePolished()
        hint = button.sizeHint()
        assert (hint.width(), hint.height()) == (tokens.BUTTON_MIN_WIDTH, tokens.CONTROL_HEIGHT), kind
    small = Button("取消", "secondary", size="small", parent=holder)
    small.ensurePolished()
    assert small.sizeHint().height() == tokens.CONTROL_HEIGHT_SMALL


def test_the_bluetooth_alias_and_forget_dialogs_have_the_close_and_buttons_on_one_row(qtbot, monkeypatch,
                                                                                       contract, tmp_path):
    from controller_config.models import AppState
    from controller_config.style import tokens
    from controller_config.transport.demo import _power_v2_snapshot
    from controller_config.viewmodels.main import MainViewModel
    from controller_config.views.ble_connections import BleConnectionsDialog
    from PySide6.QtCore import QSettings
    from test_viewmodel import FakeGateway
    gateway = FakeGateway()
    vm = MainViewModel(gateway, contract)
    snapshot = _power_v2_snapshot(contract, read_only=False)
    gateway.snapshot_ready.emit(snapshot)
    ble = BleConnectionsDialog(vm, snapshot, AppState.READY,
                               settings=QSettings(str(tmp_path / "c.ini"), QSettings.Format.IniFormat))
    qtbot.addWidget(ble)
    seen = {}

    def check(dialog, *_args):
        dialog.show()
        qtbot.wait(20)
        buttons = [b for b in dialog.findChildren(Button) if b.isVisible()]
        seen[dialog.objectName()] = (dialog.close_button is not None and _same_row_as_close(dialog, buttons),
                                     [b.width() for b in buttons], stretched_buttons(dialog, qtbot))
        dialog.hide()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", check)
    slot = next(iter(ble._rows))
    ble._ask_alias(slot)
    ble._forget(slot)
    for name in ("bleAliasDialog", "bleForgetConfirm"):
        same_row, widths, stretched = seen[name]
        assert same_row and stretched == [], name
        assert min(widths) == tokens.BUTTON_MIN_WIDTH, name     # 取消 is 88, not 126
    vm.shutdown()
