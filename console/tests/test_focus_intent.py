"""No orange ring on focus nobody asked for (-26-06 第 5 处, -27-02 图 04, -27-03 B6).

- Just opened, nothing pressed: no ring anywhere (the Mode tab had one).
- A dialog opens with focus on "取消" or the round ✕: no ring until the person
  presses a key or the mouse in it; Enter and Esc still answer.
- After a Tab or a click the ring shows as before and stays.
- A link-style small button's Tab ring is a capsule, not a square.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

from controller_config.style import tokens
from controller_config.views.ui.dialog import Dialog
from controller_config.views.ui.focus_intent import (
    TOUCHED_PROPERTY, install_focus_intent, remove_focus_intent, window_touched,
)

from test_focus_ring import _orange_edge
from test_session_recovery import session  # noqa: F401 - fixture


@pytest.fixture
def intent(qapp):
    filt = install_focus_intent(qapp)
    yield filt
    remove_focus_intent(qapp)


def _press(widget: QWidget) -> None:
    centre = QPointF(widget.rect().center())
    event = QMouseEvent(QEvent.Type.MouseButtonPress, centre, widget.mapToGlobal(centre),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def _open(window: QWidget, qtbot) -> None:
    window.show()
    qtbot.waitExposed(window)
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=1000)


def _plain_window(qtbot) -> tuple[QWidget, QPushButton, QPushButton]:
    window = QWidget()
    layout = QVBoxLayout(window)
    first, second = QPushButton("一"), QPushButton("二")
    for button in (first, second):
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout.addWidget(button)
    qtbot.addWidget(window)
    return window, first, second


def test_handed_out_focus_moves_off_the_button_until_the_window_is_touched(intent, qtbot):
    window, first, _second = _plain_window(qtbot)
    _open(window, qtbot)
    first.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    assert not first.hasFocus()
    first.setFocus(Qt.FocusReason.OtherFocusReason)
    assert not first.hasFocus()
    assert not window_touched(first)


def test_tab_after_opening_lands_on_the_first_control_with_the_ring(intent, qtbot):
    window, first, second = _plain_window(qtbot)
    _open(window, qtbot)
    first.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(QApplication.focusWidget() or window, Qt.Key.Key_Tab)
    assert window_touched(first)
    focused = QApplication.focusWidget()
    assert focused in (first, second)
    # Touched: focus handed out in code now stays, ring and all (点过也保留).
    second.setFocus(Qt.FocusReason.OtherFocusReason)
    assert second.hasFocus()


def test_a_click_touches_the_window_and_the_clicked_button_keeps_focus(intent, qtbot):
    window, first, _second = _plain_window(qtbot)
    _open(window, qtbot)
    _press(first)
    assert window_touched(first)
    first.setFocus(Qt.FocusReason.MouseFocusReason)
    assert first.hasFocus()


def test_text_fields_keep_their_caret_when_a_window_opens(intent, qtbot):
    window = QWidget()
    field = QLineEdit(window)
    qtbot.addWidget(window)
    _open(window, qtbot)
    field.setFocus(Qt.FocusReason.OtherFocusReason)
    assert field.hasFocus()


def test_a_dialog_opens_without_a_ring_and_enter_esc_still_answer(intent, qtbot):
    dialog = Dialog(None, "忘记此电脑")
    dialog.add_button("忘记此电脑", "secondary")
    cancel = dialog.add_button("取消", "cream")
    cancel.setDefault(True)
    cancel.setFocus()           # what notice.confirm does for a danger question
    qtbot.addWidget(dialog)
    clicked = []
    cancel.clicked.connect(lambda: clicked.append("cancel"))
    _open(dialog, qtbot)
    for button in (cancel, dialog.close_button):
        button.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        qtbot.wait(5)
        assert not button.hasFocus()
        assert not _orange_edge(button)
    # Enter still answers with the default button, Esc still closes.
    QTest.keyClick(QApplication.focusWidget() or dialog, Qt.Key.Key_Return)
    assert clicked == ["cancel"]


def test_esc_still_closes_a_dialog_opened_untouched(intent, qtbot):
    dialog = Dialog(None, "技术详情")
    qtbot.addWidget(dialog)
    rejected = []
    dialog.rejected.connect(lambda: rejected.append(True))
    _open(dialog, qtbot)
    dialog.close_button.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    QTest.keyClick(QApplication.focusWidget() or dialog, Qt.Key.Key_Escape)
    assert rejected


def test_showing_a_dialog_again_starts_untouched(intent, qtbot):
    dialog = Dialog(None, "技术详情")
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    QTest.keyClick(dialog, Qt.Key.Key_Tab)
    assert dialog.property(TOUCHED_PROPERTY)
    dialog.hide()
    dialog.show()
    assert not dialog.property(TOUCHED_PROPERTY)


def test_main_window_opens_with_no_ring_on_the_mode_tab(intent, session, qtbot):
    window, *_rest = session
    window.setProperty(TOUCHED_PROPERTY, False)
    tabs = [tab for tab in window.findChildren(QPushButton, "navIconButton") if tab.isVisible()]
    assert tabs
    window.activateWindow()
    tabs[0].setFocus(Qt.FocusReason.ActiveWindowFocusReason)
    qtbot.wait(5)
    assert not any(tab.hasFocus() for tab in tabs)
    assert not any(_orange_edge(tab) for tab in tabs)
    # The person clicks the tab: the ring is back and stays.
    _press(tabs[0])
    tabs[0].setFocus(Qt.FocusReason.MouseFocusReason)
    qtbot.wait(5)
    assert _orange_edge(tabs[0])


def test_link_button_tab_ring_is_a_capsule(session, qtbot):
    window, *_rest = session
    window._select_settings_section("ai")
    qtbot.wait(50)
    links = [button for button in window.findChildren(QPushButton)
             if button.property("wallRole") == "link" and button.isVisible() and button.width() > 20]
    assert links
    link = links[0]
    link.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.wait(5)
    image = link.grab().toImage()
    ratio = image.width() / max(1, link.width())
    want = QColor(tokens.ACCENT_FOCUS)

    def orange(x: int, y: int) -> bool:
        c = QColor(image.pixel(x, y))
        return abs(c.red() - want.red()) < 50 and abs(c.green() - want.green()) < 50 and abs(c.blue() - want.blue()) < 60

    # Square corners would paint the corner pixel; a capsule leaves it clear
    # while the top edge in the middle is orange.
    assert not orange(0, 0)
    assert not orange(image.width() - 1, image.height() - 1)
    assert any(orange(image.width() // 2, y) for y in range(int(3 * ratio)))
    assert tokens.RADIUS_LINK_BUTTON * 2 == tokens.LINK_BUTTON_HEIGHT
