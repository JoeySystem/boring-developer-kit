"""A status in the page: a status shape and its words (design decision, A10、A11).

The editors of 高级自定义 put their status under the buttons, at the card's
bottom left. It now sits at the top of the editor with a shape of
状态图形 v1 in front: green check when it works, dashed circle when it has not
been tried, orange triangle when something went wrong.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from controller_config.style import tokens
from controller_config.views.ui.status_icon import StatusIcon


class StatusLine(QWidget):
    """`set_status(text, state)` with a state of StatusIcon: off, busy, wait, ok or error."""

    def __init__(self, label_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, objectName="statusLine")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.icon = StatusIcon("off", size=tokens.CHECK_SIZE)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self.label = QLabel(objectName=label_name)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)

    def text(self) -> str:
        return self.label.text()

    def state(self) -> str:
        return self.icon.state()

    def set_status(self, text: str, state: str) -> None:
        self.icon.set_state(state)
        self.label.setText(text)
        self.setVisible(bool(text))
