"""The "没保存上" banner, top right under the tabs, on every page.

There is no 保存到设备 any more: edits are written by themselves 2 s after the
last one, and the top capsule's dot ring shows it (`controller_config.autosave`).
This banner only comes when a write did not go through; it never opens a
dialog and never takes focus (P8-).

 : the same as the "豆包没有响应"
failure banner — slides in from the right, the orange failure shape on the left,
one line 没保存上, 重试 on the right. It does not go by itself: it stays until
the write goes through or the user closes it (the round ×). Every failure
notice in the Console is to use this one. Final after a look on a real screen.

    FAILED    orange  没保存上                      [重试]       ×
    CONFLICT  orange  设备上的设置在别处改过了      [查看原因]   ×
    UNKNOWN   orange  不确定有没有存进设备          [查看原因]   ×
    HIDDEN    everything else

CONFLICT and UNKNOWN are not in the design (drafted here): there
is nothing to retry, the user chooses in 查看原因 (用我的改动 / 用设备上的, or
确认设备保存结果).

`apply()` takes an `AutosaveStatus` or a `SaveBannerKind`. Signals, one per
button (the banner never runs the flow itself):

    retry_requested     重试      -> `vm.autosave.retry()`
    details_requested   查看原因  -> the dialog with the reason and the actions
                                     of `_write_transaction_card` (CONFLICT: 用我的改动 /
                                     用设备上的 / 重新读取; UNKNOWN: 确认设备保存结果)
    shown_changed(bool) the banner appeared or went away, so the host can re-place it
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from controller_config.autosave import AutosaveState, AutosaveStatus
from controller_config.views.ui.banner import Banner

OBJECT_NAME = "autosaveFailedBanner"
TEXT_NAME = "autosaveFailedText"
RETRY_BUTTON = "retryAutosave"
DETAILS_BUTTON = "configurationWriteDetails"


class SaveBannerKind(str, Enum):
    HIDDEN = "hidden"
    FAILED = "failed"
    CONFLICT = "conflict"
    UNKNOWN = "unknown"


def banner_kind(status: AutosaveStatus) -> SaveBannerKind:
    if status.state is not AutosaveState.FAILED:
        return SaveBannerKind.HIDDEN
    return {"conflict": SaveBannerKind.CONFLICT,
            "unknown": SaveBannerKind.UNKNOWN}.get(status.reason, SaveBannerKind.FAILED)


@dataclass(frozen=True)
class _ButtonSpec:
    text: str
    kind: str          # Button kind: primary / secondary
    name: str          # objectName
    signal: str


@dataclass(frozen=True)
class _Look:
    text: str
    icon: str                  # StatusIcon state
    buttons: tuple[_ButtonSpec, ...] = ()


_DETAILS = _ButtonSpec("查看原因", "secondary", DETAILS_BUTTON, "details_requested")

LOOKS: dict[SaveBannerKind, _Look] = {
    SaveBannerKind.FAILED: _Look("没保存上", "error", (
        _ButtonSpec("重试", "primary", RETRY_BUTTON, "retry_requested"),
    )),
    SaveBannerKind.CONFLICT: _Look("设备上的设置在别处改过了", "error", (_DETAILS,)),
    SaveBannerKind.UNKNOWN: _Look("不确定有没有存进设备", "error", (_DETAILS,)),
}


class SaveBanner(Banner):
    """`SaveBanner()`, then `apply(vm.autosave.status)` whenever it changes."""

    retry_requested = Signal()
    details_requested = Signal()
    shown_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        look = LOOKS[SaveBannerKind.FAILED]
        super().__init__(look.text, state=look.icon, timeout_ms=None, key="autosave-failed",
                         closable=True, object_name=OBJECT_NAME, parent=parent)
        self._text.setObjectName(TEXT_NAME)
        self._kind = SaveBannerKind.HIDDEN
        self._shown = False
        # × closes it for this failure; the next one brings it back.
        self.dismissed.connect(self._closed_by_user)
        self.hide()

    def kind(self) -> SaveBannerKind:
        return self._kind

    def is_shown(self) -> bool:
        """Whether the banner wants to be on screen (also before the host shows)."""
        return self._shown

    def button(self, name: str):
        """The button with objectName `name` in the current state, or None."""
        return next((b for b in self.buttons() if b.objectName() == name), None)

    def apply(self, state: AutosaveStatus | SaveBannerKind | str) -> SaveBannerKind:
        """Show the banner for `state`; returns the kind it settled on."""
        kind = banner_kind(state) if isinstance(state, AutosaveStatus) else SaveBannerKind(state)
        if kind is self._kind:
            return kind
        self._kind = kind
        if kind is SaveBannerKind.HIDDEN:
            self._set_shown(False)
            return kind
        look = LOOKS[kind]
        changing = self._shown and self.isVisible()
        if changing:
            self.begin_change()
        try:
            self.set_text(look.text)
            self.set_state(look.icon, waiting_for="you")
            self.clear_buttons()
            for spec in look.buttons:
                button = self.add_button(spec.text, spec.kind, object_name=spec.name)
                button.clicked.connect(getattr(self, spec.signal))  # signal to signal
        finally:
            if changing:
                self.end_change()
        self._set_shown(True)
        return kind

    def _closed_by_user(self) -> None:
        if self._shown:
            self._shown = False
            self.shown_changed.emit(False)

    def clear_buttons(self) -> None:
        # Unparent first: `deleteLater` alone leaves the old button findable
        # (same object name) until the event loop runs.
        for button in self.buttons():
            button.setParent(None)
        super().clear_buttons()

    def _set_shown(self, shown: bool) -> None:
        if shown == self._shown:
            if shown and not self.isVisible():
                self.setVisible(True)
            return
        self._shown = shown
        if shown:
            self.setVisible(True)
            self.shown_changed.emit(True)   # the host places it first
            self.slide_in()
        else:
            self.shown_changed.emit(False)
            self.slide_out()
