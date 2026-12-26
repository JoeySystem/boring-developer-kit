"""Key 8 still the old plain Space: the one banner that offers the voice gesture.

The look is drawn with the shared
`views/ui/banner.py` pill: one line, on the right under the tabs, the same
place on all three pages. While it asks, the Mode page rings Key 8 in orange.

    ① 按键 8 可以改成语音手势：单击说话，双击发送     [保留现在的设置] [改成语音手势]
    ② 正在把按键 8 改成语音手势…                     [保留现在的设置] [正在改…]   (grey)
    ③ 按键 8 已改成语音手势：单击说话，双击发送     [设置语音输入] (x)
    ④ 没有改成功，按键 8 还是普通空格               [保留现在的设置] [再试一次]
    ⑤ 已保留。以后想改，在 Mode 里点按键 8          (x), goes by itself

What decides when, and what "asked" means, is `key8_voice_prompt.py` (the firmware owner's
rules, design decision). This file only follows the device and the write:

- ① shows when `should_offer` says so, behind connection and error banners.
  It has no close of its own: leaving (unplugging, quitting) is not an answer,
  so the next connection asks again. It steps aside while there are unsaved
  changes or the device is busy, and comes back after.
- 改成语音手势 writes through the normal validate -> write -> read back. Only a
  read back that shows the factory gesture counts as ③ (and as "asked").
- A failed write puts the draft back as it was (so nothing of ours waits to be
  saved) and shows ④; that is not "asked", 再试一次 goes again at once.
  A conflict (the device changed meanwhile) is left to the usual conflict
  handling and the banner steps aside; "not sure it saved" keeps ② until the
  device answers.
- 保留现在的设置 is "asked" (⑤); the way back is 设置语音输入… on the Key 8 card.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from controller_config import key8_voice_prompt as prompt
from controller_config.key8_voice_prompt import Key8PromptInputs, Key8PromptState as S
from controller_config.models import AppState
from controller_config.style import tokens
from controller_config.transactions import ConfigTransactionState
from controller_config.views.ui.banner import ICON_SIZE, Banner, BannerStack

BANNER_KEY = "key8-voice"
OBJECT_NAME = "key8VoiceBanner"

# The five sentences and the buttons (EN / JA in ui_text.json).
TEXT = {
    S.OFFER: "按键 8 可以改成语音手势：单击说话，双击发送",
    S.WRITING: "正在把按键 8 改成语音手势…",
    S.CHANGED: "按键 8 已改成语音手势：单击说话，双击发送",
    S.FAILED: "没有改成功，按键 8 还是普通空格",
    S.KEPT: "已保留。以后想改，在 Mode 里点按键 8",
}
KEEP = "保留现在的设置"
CHANGE = "改成语音手势"
CHANGING = "正在改…"
RETRY = "再试一次"
SET_UP_VOICE = "设置语音输入"

RINGED = {S.OFFER, S.WRITING, S.FAILED}   # Key 8 ringed on the Mode page while it asks


class MicIcon(QWidget):
    """A line microphone, the banner's own icon in ① ②."""

    def __init__(self, parent: QWidget | None = None, *, size: int = ICON_SIZE) -> None:
        super().__init__(parent)
        self.setObjectName("key8VoiceMic")
        self._size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt virtual method
        return QSize(self._size, self._size)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt virtual method
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        unit = self._size / 20.0
        c = QPointF(self._size / 2, self._size / 2)
        colour = QColor(tokens.TEXT_PRIMARY)
        painter.setPen(QPen(colour, 1.5 * unit, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(c.x() - 3 * unit, c.y() - 8 * unit, 6 * unit, 10.5 * unit),
                                3 * unit, 3 * unit)
        painter.drawArc(QRectF(c.x() - 6 * unit, c.y() - 4.5 * unit, 12 * unit, 10 * unit), 200 * 16, 140 * 16)
        painter.drawLine(QPointF(c.x(), c.y() + 5.5 * unit), QPointF(c.x(), c.y() + 8 * unit))
        painter.end()


class Key8VoiceBanner(QObject):
    """Follows the device and the write; shows the banner in `stack`.

    `open_voice_setup()`: the existing 设置语音输入… for Key 8.
    `has_unsaved()`: anything not saved yet on the Mode page (the draft, an open card).
    `settings`: where "asked" is kept (QSettings-like), per serial.
    """

    ring_changed = Signal(bool)   # ring Key 8 on the Mode page
    state_changed = Signal(str)

    def __init__(self, stack: BannerStack, view_model, settings, *,
                 open_voice_setup: Callable[[], None],
                 has_unsaved: Callable[[], bool] = lambda: False,
                 parent: QObject | None = None) -> None:
        super().__init__(parent or stack)
        self._stack = stack
        self._vm = view_model
        self._settings = settings
        self._open_voice_setup = open_voice_setup
        self._has_unsaved = has_unsaved
        self._state = S.HIDDEN
        self._serial = ""
        self._candidate: dict | None = None   # what we asked the device to take
        self._banner: Banner | None = None
        self._ringed = False
        self._busy = False   # re-entry guard: our own write emits `changed` on the way

    # -- reading ------------------------------------------------------------------

    def state(self) -> S:
        return self._state

    def banner(self) -> Banner | None:
        return self._banner

    def ringed(self) -> bool:
        return self._ringed

    # -- following the device ------------------------------------------------------

    def refresh(self, *_args) -> None:
        """Call whenever the view model changes (the window's render does)."""
        if self._busy:
            return
        model = self._vm.model
        snapshot = model.snapshot
        connected = snapshot is not None and model.state in {AppState.READY, AppState.READ_ONLY}
        serial = str(snapshot.identity.get("serial", "")) if snapshot is not None else ""
        if not connected or (self._serial and serial != self._serial):
            # Unplugged, gone or another device: the banner goes with it, nothing recorded.
            if self._state is not S.HIDDEN:
                self._hide()
            if not connected:
                return
        if self._state is S.WRITING:
            self._follow_write()
            return
        if self._state in {S.CHANGED, S.KEPT}:
            return   # answered: stays until closed / goes by itself
        if self._can_offer():
            if self._state is S.HIDDEN:
                self._serial = serial
                self._show(S.OFFER)
        elif self._state in {S.OFFER, S.FAILED}:
            self._hide()   # unsaved changes, busy, or no longer the old Space: back later if still so

    def _inputs(self) -> Key8PromptInputs:
        model = self._vm.model
        snapshot = model.snapshot
        serial = str(snapshot.identity.get("serial", "")) if snapshot is not None else ""
        draft = self._vm.draft
        busy = (self._vm.write_transaction.blocks_device_operations
                or self._vm.write_transaction.state is ConfigTransactionState.CONFLICT
                or self._vm.firmware_update.blocks_editing
                or self._vm.calibration.blocks_editing)
        return Key8PromptInputs(
            ready=model.state is AppState.READY and snapshot is not None,
            writable=snapshot is not None and snapshot.compatibility.get("write") is True,
            serial=serial,
            legacy=snapshot is not None and prompt.key8_is_legacy_space(
                snapshot.config, str(snapshot.identity.get("hardware_id", ""))),
            answered=prompt.answer(self._settings, serial) is not None,
            unsaved_changes=bool(draft is not None and draft.is_dirty) or bool(self._has_unsaved()),
            device_busy=busy,
        )

    def _can_offer(self) -> bool:
        return prompt.should_offer(self._inputs())

    def _follow_write(self) -> None:
        transaction = self._vm.write_transaction
        snapshot = self._vm.model.snapshot
        state = transaction.state
        if (state is ConfigTransactionState.ACTIVE and snapshot is not None
                and transaction.candidate_config == self._candidate
                and prompt.key8_is_factory_voice(snapshot.config)):
            # Read back: the device has the factory gesture now (③, and "asked").
            prompt.remember_answer(self._settings, self._serial, prompt.ANSWER_CHANGED)
            self._candidate = None
            self._show(S.CHANGED)
        elif state is ConfigTransactionState.FAILED:
            self._roll_back()
            self._show(S.FAILED)
        elif state is ConfigTransactionState.CONFLICT:
            # The device changed under us: the usual conflict handling takes it from here.
            self._candidate = None
            self._hide()
        # VALIDATING ... VERIFYING, UNKNOWN, or ACTIVE before the read back lands: stay at ②.

    def _roll_back(self) -> None:
        candidate, self._candidate = self._candidate, None
        if candidate is None:
            return
        self._busy = True
        try:
            self._vm.abandon_key8_factory_voice(candidate)
        except ValueError:
            pass   # the draft moved on already; leave it to the page
        finally:
            self._busy = False

    # -- answering -----------------------------------------------------------------

    def _keep(self) -> None:
        if self._state not in {S.OFFER, S.FAILED} or not self._serial:
            return
        prompt.remember_answer(self._settings, self._serial, prompt.ANSWER_KEPT)
        self._show(S.KEPT)

    def _change(self) -> None:
        if self._state not in {S.OFFER, S.FAILED}:
            return
        self._busy = True
        try:
            self._candidate = self._vm.prepare_key8_factory_voice()
        except ValueError:
            self._candidate = None
            self._busy = False
            self._show(S.FAILED)
            return
        self._busy = False
        self._show(S.WRITING)
        self._follow_write()   # an instant answer (tests, a refusal) lands here

    # -- drawing -------------------------------------------------------------------

    def _show(self, state: S) -> None:
        previous = self._state
        self._state = state
        banner = self._banner
        fresh = banner is None
        if fresh:
            banner = Banner(TEXT[state], state=None, icon=MicIcon(), key=BANNER_KEY, object_name=OBJECT_NAME)
            banner.dismissed.connect(lambda b=banner: self._dismissed(b))
            self._banner = banner
        else:
            banner.begin_change()
            banner.set_text(TEXT[state])
        if state in {S.OFFER, S.WRITING}:
            if not isinstance(banner.icon(), MicIcon):
                banner.set_icon(MicIcon())
        else:
            banner.set_state("ok" if state in {S.CHANGED, S.KEPT} else "error")
        banner.clear_buttons()
        if state in {S.OFFER, S.WRITING, S.FAILED}:
            keep = banner.add_button(KEEP, object_name="key8VoiceKeep")
            keep.clicked.connect(self._keep)
            label = {S.OFFER: CHANGE, S.WRITING: CHANGING, S.FAILED: RETRY}[state]
            go = banner.add_button(label, "primary", object_name="key8VoiceChange")
            go.clicked.connect(self._change)
            banner.set_buttons_enabled(state is not S.WRITING)
        elif state is S.CHANGED:
            voice = banner.add_button(SET_UP_VOICE, object_name="key8VoiceSetUp")
            voice.clicked.connect(self._set_up_voice)
        banner.set_closable(state in {S.CHANGED, S.KEPT})
        banner.set_timeout(tokens.BANNER_KEY8_KEPT_HIDE_MS if state is S.KEPT else None)
        if fresh:
            self._stack.show(banner, behind=True)
        else:
            banner.end_change()
        self._set_ring(state in RINGED)
        if state is not previous:
            self.state_changed.emit(state.value)

    def _hide(self) -> None:
        banner, self._banner = self._banner, None
        self._state = S.HIDDEN
        self._serial = ""
        self._candidate = None
        if banner is not None:
            banner.dismiss()   # `_dismissed` ignores it: it is no longer ours
        self._set_ring(False)
        self.state_changed.emit(S.HIDDEN.value)

    def _dismissed(self, banner: Banner) -> None:
        if banner is not self._banner:
            return
        # Only ③ and ⑤ can be closed or go by themselves; both are answered already.
        self._banner = None
        self._state = S.HIDDEN
        self._set_ring(False)
        self.state_changed.emit(S.HIDDEN.value)

    def _set_up_voice(self) -> None:
        if self._banner is not None:
            self._banner.dismiss()
        self._open_voice_setup()

    def _set_ring(self, on: bool) -> None:
        if on != self._ringed:
            self._ringed = on
            self.ring_changed.emit(on)
