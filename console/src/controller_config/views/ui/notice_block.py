"""A message inside a dialog or an editor: a rounded block (design decision, A4～A8).

Loose small text beside a dialog's buttons read as something that popped up in
a corner. A message there now sits in a block:

    tone="info"     the grey block of the 蓝牙连接 dialog
    tone="warning"  the dialog draft's orange-triangle box: something went wrong

The block wraps an existing QLabel, so call sites keep setting its text and
showing or hiding it: the block shows and hides with the label.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from controller_config.views.ui.dialog import _WarningMark

TONES = ("info", "warning")


class NoticeBlock(QFrame):
    """`NoticeBlock(label, tone)`; put the block where the label used to go."""

    def __init__(self, label: QLabel, tone: str = "info", parent: QWidget | None = None) -> None:
        super().__init__(parent, objectName="noticeBlock")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(10)
        self._mark = _WarningMark()
        row.addWidget(self._mark, 0, Qt.AlignmentFlag.AlignTop)
        hidden = label.isHidden()
        label.setParent(self)
        label.setWordWrap(True)
        row.addWidget(label, 1)
        self.label = label
        self.set_tone(tone)
        label.setVisible(not hidden)
        self.setVisible(not hidden)
        label.installEventFilter(self)

    def tone(self) -> str:
        return str(self.property("tone"))

    def set_tone(self, tone: str) -> None:
        if tone not in TONES:
            raise ValueError(f"Unknown notice tone: {tone}")
        self._mark.setVisible(tone == "warning")
        if self.property("tone") == tone:
            return
        self.setProperty("tone", tone)
        self.style().unpolish(self)
        self.style().polish(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt virtual method
        if watched is self.label and event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self.setVisible(event.type() == QEvent.Type.ShowToParent)
        return False
