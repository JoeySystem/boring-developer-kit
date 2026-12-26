"""The number box every Console page uses: the value on the left, a dot bar on the right.

A dot drag bar instead of a spin box: Qt's up and
down arrows go; the box holds a stretch of the three-row dot slider every
Console slider uses, dragged left and right. Because a wide range (a
wait of 10 ms to 5 s) cannot be set exactly by dragging, it stays a real
number box underneath:

- click the number and type it (Return or leaving the box keeps it);
- the up and down keys and the wheel step it, as before;
- clicking anywhere in it, the bar included, focuses it, and a focused box
  keeps the orange focus frame, tokens.ACCENT_FOCUS (: on Mac and Windows, after a mouse
  click as well) until focus moves on.

It *is* a QSpinBox (value(), setRange(), setSuffix(), valueChanged...), so a
page swaps it in by changing the class name only.

A range of more than WIDE_RATIO times (waits, time-outs) is spread unevenly
along the bar: the first part of the bar covers the small values finely, the
end the long ones coarsely (value grows with the cube of the position). A
range too large to drag meaningfully (unbounded integers) shows no bar; the
box then works by typing, keys and the wheel only.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QSpinBox, QWidget

from controller_config.style import tokens
from controller_config.views.ui.dot_slider import PITCH, DotMatrixSlider

WIDE_RATIO = 100            # max / min above this: the bar is spread unevenly
CURVE = 3                   # value ∝ position³ on such a bar
CURVE_STEPS = 1000          # bar positions on an uneven bar
MAX_DRAGGABLE_SPAN = 100_000  # wider than this: no bar, typing only
MIN_BAR_COLUMNS = 6         # narrower than this many columns: hide the bar


class DotNumberField(QSpinBox):
    def __init__(self, parent: QWidget | None = None, *, columns: int = tokens.DOT_FIELD_COLUMNS,
                 **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setProperty("dotField", True)
        # Typed digits are kept on Return or when leaving the box, not one keystroke at a time.
        self.setKeyboardTracking(False)
        self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)
        self._bar = DotMatrixSlider(Qt.Orientation.Horizontal, self, columns=columns)
        self._bar.setObjectName("dotFieldBar")
        # The box owns focus, keys and the wheel; the bar only takes the drag.
        self._bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._bar.installEventFilter(self)
        self._syncing = False
        self._bar.valueChanged.connect(self._bar_moved)
        self.valueChanged.connect(self._sync_bar)
        self._sync_range()

    # -- the bar ----------------------------------------------------------------

    def bar(self) -> DotMatrixSlider:
        return self._bar

    def uneven(self) -> bool:
        """The bar spreads small values out (a range of more than WIDE_RATIO times)."""
        low, high = self.minimum(), self.maximum()
        return low >= 0 and high > WIDE_RATIO * max(low, 1)

    def draggable(self) -> bool:
        return self.maximum() - self.minimum() <= MAX_DRAGGABLE_SPAN

    def value_at(self, position: int) -> int:
        """The value a bar position stands for."""
        low, high = self.minimum(), self.maximum()
        if not self.uneven():
            return position
        fraction = max(0.0, min(1.0, position / CURVE_STEPS))
        raw = low + (high - low) * fraction ** CURVE
        step = max(1, self.singleStep())
        return max(low, min(high, low + round((raw - low) / step) * step))

    def position_of(self, value: int) -> int:
        """The bar position that shows `value`."""
        low, high = self.minimum(), self.maximum()
        if not self.uneven():
            return value
        if high <= low:
            return 0
        fraction = max(0.0, min(1.0, (value - low) / (high - low)))
        return round(CURVE_STEPS * fraction ** (1 / CURVE))

    def _sync_range(self) -> None:
        self._syncing = True
        try:
            if self.uneven():
                self._bar.setRange(0, CURVE_STEPS)
                self._bar.setPageStep(CURVE_STEPS // 10)
            else:
                self._bar.setRange(self.minimum(), self.maximum())
                self._bar.setSingleStep(self.singleStep())
            self._bar.setValue(self.position_of(self.value()))
        finally:
            self._syncing = False
        self._place()

    def _sync_bar(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._bar.setValue(self.position_of(value))
        finally:
            self._syncing = False

    def _bar_moved(self, position: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.setValue(self.value_at(position))
        finally:
            self._syncing = False

    # QSpinBox setters that change what the bar spans or how wide the number is.

    def setRange(self, minimum: int, maximum: int) -> None:  # noqa: N802 - Qt naming
        super().setRange(minimum, maximum)
        self._sync_range()

    def setMinimum(self, minimum: int) -> None:  # noqa: N802 - Qt naming
        super().setMinimum(minimum)
        self._sync_range()

    def setMaximum(self, maximum: int) -> None:  # noqa: N802 - Qt naming
        super().setMaximum(maximum)
        self._sync_range()

    def setSingleStep(self, step: int) -> None:  # noqa: N802 - Qt naming
        super().setSingleStep(step)
        self._sync_range()

    def setSuffix(self, suffix: str) -> None:  # noqa: N802 - Qt naming
        super().setSuffix(suffix)
        self._place()

    def setPrefix(self, prefix: str) -> None:  # noqa: N802 - Qt naming
        super().setPrefix(prefix)
        self._place()

    # -- layout: the number on the left, the bar in the rest -------------------

    def _text_width(self) -> int:
        """Room for the widest value this box can show, with its prefix and suffix."""
        metrics = self.fontMetrics()
        widest = max(len(str(self.minimum())), len(str(self.maximum())))
        # At least room for "-127": boxes stacked in one form start their bars in line.
        return max(tokens.DOT_FIELD_TEXT_MIN,
                   metrics.horizontalAdvance(self.prefix() + "8" * widest + self.suffix()) + 4)

    def _place(self) -> None:
        edit = self.lineEdit()
        if edit is None:
            return
        inner = self.contentsRect()
        pad = tokens.DOT_FIELD_PADDING
        text_right = inner.left() + pad + self._text_width()
        bar_left = text_right + tokens.DOT_FIELD_GAP
        bar_width = inner.right() - pad - bar_left
        hint = self._bar.sizeHint()
        room_columns = int(bar_width // PITCH)
        show_bar = self.draggable() and room_columns >= MIN_BAR_COLUMNS
        self._bar.setVisible(show_bar)
        if show_bar:
            # Right after the number and across the rest of the box (稿子 A); the bar draws
            # as many columns as fit, up to the ones it asked for.
            width = min(bar_width, hint.width())
            self._bar.setMaximumWidth(max(width, self._bar.minimumSizeHint().width()))
            self._bar.setGeometry(QRect(bar_left, inner.top() + (inner.height() - hint.height()) // 2,
                                        width, hint.height()))
            edit.setGeometry(QRect(inner.left() + pad, inner.top(), text_right - inner.left() - pad, inner.height()))
        else:
            edit.setGeometry(QRect(inner.left() + pad, inner.top(), inner.width() - 2 * pad, inner.height()))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().resizeEvent(event)
        self._place()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().showEvent(event)
        self._place()

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() in {QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Polish}:
            self._place()
        return handled

    # -- the bar hands focus and the wheel to the box --------------------------

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt virtual method
        if watched is self._bar:
            if event.type() == QEvent.Type.MouseButtonPress and self.isEnabled():
                self.setFocus(Qt.FocusReason.MouseFocusReason)
            elif event.type() == QEvent.Type.Wheel:
                self.wheelEvent(event)
                return True
        return super().eventFilter(watched, event)
