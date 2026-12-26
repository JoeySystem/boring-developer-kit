"""No orange focus ring until the person has touched the window (-26-06 第 5 处, -27-02 图 04).

The ring rule stays design decision: the ACCENT_FOCUS orange on whatever has the keyboard focus,
after a Tab or a click, and it stays after the click. What this adds: focus
Qt or our code hands out on its own — the first tab when the main window
opens, "取消" or the round ✕ when a dialog opens — shows no ring until the
person has pressed a key or the mouse inside that window.

How: an application event filter. While a window is still untouched, focus
that lands on a button-like widget for any reason other than the person's
own (activation, a setFocus() in code) moves to the window itself, which
draws nothing. Enter and Esc keep working (a QDialog answers them with its
default button and reject()), and the first Tab goes to the first control as
before. Text fields keep their caret: a dialog that opens on its name field
still lets the person type straight away.

A window counts as touched from its first key or mouse press; a dialog
starts untouched again each time it is shown.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit, QWidget,
)

TOUCHED_PROPERTY = "focusRingTouched"

_USER_REASONS = {
    Qt.FocusReason.TabFocusReason,
    Qt.FocusReason.BacktabFocusReason,
    Qt.FocusReason.MouseFocusReason,
    Qt.FocusReason.ShortcutFocusReason,
}
_TOUCH_EVENTS = {
    QEvent.Type.KeyPress,
    QEvent.Type.MouseButtonPress,
    QEvent.Type.MouseButtonDblClick,
}
_TEXT_ENTRY = (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)


def window_touched(widget: QWidget) -> bool:
    """True once the person has pressed a key or the mouse in `widget`'s window."""
    return bool(widget.window().property(TOUCHED_PROPERTY))


def _keeps_focus(widget: QWidget) -> bool:
    """Text fields keep handed-out focus: their caret is the point of it."""
    probe: QWidget | None = widget
    while probe is not None and not probe.isWindow():
        if isinstance(probe, _TEXT_ENTRY):
            return True
        probe = probe.parentWidget()
    return False


class FocusIntentFilter(QObject):
    """Install once on the QApplication with install_focus_intent()."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt virtual method
        kind = event.type()
        if not isinstance(watched, QWidget):
            return False
        if kind in _TOUCH_EVENTS:
            watched.window().setProperty(TOUCHED_PROPERTY, True)
            return False
        if kind == QEvent.Type.Show and watched.isWindow() and not event.spontaneous():
            # A dialog shown again is a new opening: untouched until pressed.
            watched.setProperty(TOUCHED_PROPERTY, False)
            return False
        if kind == QEvent.Type.FocusIn:
            return self._hold_back(watched, event)
        return False

    def _hold_back(self, widget: QWidget, event: QEvent) -> bool:
        if event.reason() in _USER_REASONS or widget.isWindow():
            return False
        window = widget.window()
        if window.property(TOUCHED_PROPERTY) or _keeps_focus(widget):
            return False
        if QApplication.focusWidget() is not widget:
            return False   # QDialog's courtesy FocusIn before it is shown: no real focus
        window.setFocus(Qt.FocusReason.OtherFocusReason)
        widget.update()
        return True


_INSTALLED: dict[int, FocusIntentFilter] = {}


def install_focus_intent(app: QApplication) -> FocusIntentFilter | None:
    """Hold back handed-out focus rings in every window of `app`; returns the filter
    (None for a stand-in application object that takes no event filters)."""
    if not isinstance(app, QObject):
        return None
    existing = _INSTALLED.get(id(app))
    if existing is not None:
        return existing
    intent = FocusIntentFilter(app)
    app.installEventFilter(intent)
    _INSTALLED[id(app)] = intent
    return intent


def remove_focus_intent(app: QApplication) -> None:
    intent = _INSTALLED.pop(id(app), None)
    if intent is not None:
        app.removeEventFilter(intent)
