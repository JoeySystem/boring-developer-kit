"""Show or hide a widget that may not be in its window yet.

A widget without a parent that is shown becomes a top-level window of its own until a
layout adopts it. On Windows that is a blank white window with a title bar, drawn for a
moment and gone again: the "白色小弹窗" of, once per page rebuild. macOS never
draws a window that closes before the run loop turns, so it only shows on Windows.

Pages build their widgets first and put them into the window afterwards, so use
set_shown() instead of setVisible() while building.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget


def set_shown(widget: QWidget, shown: bool) -> None:
    """setVisible(shown), except that a widget without a parent never opens a window.

    Without a parent, showing only takes back an earlier hide(): the widget then
    appears with the window it is put into, exactly as if setVisible(True) had been
    called after it was placed. Hiding is always safe and happens at once.
    """
    if shown and widget.parentWidget() is None:
        # Qt marks hide() with this flag; a widget without it is shown with its parent.
        widget.setAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide, False)
        return
    widget.setVisible(shown)
