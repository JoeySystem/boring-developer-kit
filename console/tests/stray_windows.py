"""Catch widgets that Console code shows as a window of their own by accident.

A widget without a parent that is shown becomes a top-level window until a layout adopts
it. Windows draws that window: a blank white box with a title bar, for a moment, on every
page rebuild (: 12 times in 4.4 s on the firmware page). macOS and the
offscreen platform draw nothing, so only a test that watches for it can see it.
"""
from __future__ import annotations

import os
import traceback

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QDialog, QMainWindow, QWidget

_SOURCE = os.sep + "controller_config" + os.sep


def is_stray_window(widget: object) -> bool:
    """A plain widget about to show as a titled window: no parent, no window role of its own."""
    return (
        isinstance(widget, QWidget)
        and widget.parentWidget() is None
        and widget.windowType() == Qt.WindowType.Window
        and not isinstance(widget, (QDialog, QMainWindow))
        and not widget.windowFlags() & Qt.WindowType.FramelessWindowHint
    )


class StrayWindowSpy(QObject):
    """Application event filter: records each stray window that Console code shows.

    Only shows that Console code makes count: a test may show a bare widget on purpose.
    """

    def __init__(self) -> None:
        super().__init__()
        self.strays: list[str] = []

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt virtual method
        if event.type() == QEvent.Type.Show and is_stray_window(watched):
            frames = traceback.extract_stack()[:-1]
            if frames and _SOURCE in frames[-1].filename:
                where = " < ".join(
                    f"{os.path.basename(frame.filename)}:{frame.lineno}"
                    for frame in reversed(frames) if _SOURCE in frame.filename
                )
                self.strays.append(f"{type(watched).__name__} {watched.objectName()!r} at {where}")
        return False
