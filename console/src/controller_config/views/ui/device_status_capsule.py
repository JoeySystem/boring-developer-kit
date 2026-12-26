"""The device status capsule at the right of the top bar (the designer, 顶条认证标 整条顶条 v1 定稿).

One small capsule with a status shape and one sentence in the interface
language; no bracketed English codes. Height 32, corner 16, a 1 px edge in the
tab capsule's colour, no fill; inside 8 left, 13 right, shape 16, gap 7, text
13 semibold.

    verified      green check            已认证              cream text
    dev           cream dashed circle    开发设备 · 未认证    grey text
    untrusted     orange triangle        BORING 身份未确认    cream text
    no_device     grey dashed circle     未连接              grey text
    disconnected  grey dashed circle     已断开              grey text
    connecting    spinner                连接中              grey text
    read_failed   grey dashed circle     配置未读取          grey text   (the firmware owner 11-19: grey dashed circle, as 未连接)

Which one when is the main window's logic (`_refresh_device_summary`); the
capsule only shows it. It shows, it does not react to clicks (spec).
“仅固件维护” is not a capsule state: it sits at the top of the firmware page and
the capsule keeps showing 已认证 / 开发设备 (the firmware owner 11-19, design ticket B).

The write to the device (design decision B, no 保存到设备): `set_save_status(status)`
with `vm.autosave.status` puts the 18 dot ring (the one on the no-device page,
design decision) left of the status shape. Minimal version; the motion is
still to be finished:

    pending (debounce, busy)    ring chasing      an edit is about to be written
    pending (offline, readonly) ring grey, still  waiting for the device, like the
                                                  no-device page (第 5 件)
    writing                     ring chasing      being written and read back
    written                     green check       read back the same; goes after 2.5 s
    failed                      ring orange       not saved (the banner says more)
    idle                        nothing
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from controller_config.autosave import AutosaveState, AutosaveStatus
from controller_config.i18n import set_translatable_text, translate_ui_text
from controller_config.style import tokens
from controller_config.views.ui.progress_ring import ProgressRing
from controller_config.views.ui.status_icon import StatusIcon

HEIGHT = 32
LEFT_PADDING = 8
RIGHT_PADDING = 13
SHAPE = 16
GAP = 7

# kind -> (StatusIcon state, cream shape, text, cream text)
LOOKS = {
    "verified": ("ok", False, "已认证", True),
    "dev": ("off", True, "开发设备 · 未认证", False),
    "untrusted": ("error", False, "BORING 身份未确认", True),
    "no_device": ("off", False, "未连接", False),
    "disconnected": ("off", False, "已断开", False),
    "connecting": ("busy", False, "连接中", False),
    "read_failed": ("off", False, "配置未读取", False),
}


class DeviceStatusCapsule(QFrame):
    """`DeviceStatusCapsule()`, then `set_status(kind)`; kinds are the keys of LOOKS."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("deviceStatusCapsule")
        self.setFixedHeight(HEIGHT)
        row = QHBoxLayout(self)
        row.setContentsMargins(LEFT_PADDING, 0, RIGHT_PADDING, 0)
        row.setSpacing(GAP)
        self.save_ring = ProgressRing(18, number=False)
        self.save_ring.setObjectName("autosaveRing")
        self.save_ring.hide()
        row.addWidget(self.save_ring, 0, Qt.AlignmentFlag.AlignVCenter)
        self.save_check = StatusIcon("ok", size=SHAPE)
        self.save_check.setObjectName("autosaveWritten")
        self.save_check.hide()
        row.addWidget(self.save_check, 0, Qt.AlignmentFlag.AlignVCenter)
        self._save_state = AutosaveState.IDLE
        self._written_timer = QTimer(self)
        self._written_timer.setSingleShot(True)
        self._written_timer.setInterval(tokens.AUTOSAVE_WRITTEN_HOLD_MS)
        self._written_timer.timeout.connect(self.save_check.hide)
        self.icon = StatusIcon("off", size=SHAPE)
        self.icon.setObjectName("deviceStatusIcon")
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.label = QLabel(objectName="deviceAuthSummary")
        row.addWidget(self.label, 0, Qt.AlignmentFlag.AlignVCenter)
        self._kind = ""
        self.set_status("no_device")

    def kind(self) -> str:
        return self._kind

    def set_status(self, kind: str) -> None:
        state, cream_shape, text, cream_text = LOOKS[kind]
        self._kind = kind
        self.icon.set_state(state, waiting_for="device")
        self.icon.set_cream(cream_shape)
        set_translatable_text(self.label, text)
        self.label.setProperty("cream", cream_text)
        self.label.style().unpolish(self.label)
        self.label.style().polish(self.label)

    def save_state(self) -> AutosaveState:
        return self._save_state

    def set_save_status(self, status: AutosaveStatus) -> None:
        self._save_state = status.state
        self._written_timer.stop()
        message = translate_ui_text(status.message or "已写进设备")
        for widget in (self.save_ring, self.save_check):
            widget.setToolTip(message)
            widget.setAccessibleName(message)
        written = status.state is AutosaveState.WRITTEN
        self.save_check.setVisible(written)
        self.save_ring.setVisible(status.state not in {AutosaveState.IDLE, AutosaveState.WRITTEN})
        if written:
            self.save_check.pop()
            self._written_timer.start()
        elif status.state is AutosaveState.FAILED:
            self.save_ring.set_value(100)
            self.save_ring.set_state("failed")
        elif status.state is AutosaveState.PENDING and status.reason in {"offline", "readonly"}:
            self.save_ring.set_value(100)
            self.save_ring.set_state("paused")   # grey, still: waiting for the device
        elif self.save_ring.isVisible():
            self.save_ring.set_value(None)
            self.save_ring.set_state("running")

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt virtual method
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(*tokens.SHELL_CAPSULE_EDGE), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        painter.drawRoundedRect(rect, radius, radius)
