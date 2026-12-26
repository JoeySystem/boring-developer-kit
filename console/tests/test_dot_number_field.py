"""The number box with a dot bar (a dot drag bar): no arrows, drag the
bar, click the number to type it, keys and the wheel still step it, a clicked box keeps focus."""
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QSpinBox

from controller_config.style.sheets import application_stylesheet
from controller_config.views.ui.dot_number_field import CURVE_STEPS, DotNumberField


def _field(qtbot, low, high, value, suffix=""):
    field = DotNumberField(objectName="field")
    field.setStyleSheet(application_stylesheet())
    field.setRange(low, high)
    field.setValue(value)
    field.setSuffix(suffix)
    field.resize(420, 40)
    qtbot.addWidget(field)
    field.show()
    qtbot.waitExposed(field)
    return field


def test_it_is_a_spin_box_without_arrows_and_with_a_bar(qtbot):
    field = _field(qtbot, 0, 100, 60, " %")
    assert isinstance(field, QSpinBox)
    assert field.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons
    bar = field.bar()
    assert bar.isVisible() and bar.value() == 60
    # The number sits on the left, the bar to its right, both inside the box.
    assert field.lineEdit().geometry().right() < bar.geometry().left()
    assert field.rect().contains(bar.geometry())


def test_dragging_the_bar_changes_the_value_and_focuses_the_box(qtbot):
    from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget
    holder = QWidget()
    other = QLineEdit(holder)
    field = DotNumberField(holder)
    field.setRange(0, 100)
    field.setSuffix(" %")
    box = QVBoxLayout(holder)
    box.addWidget(other)
    box.addWidget(field)
    holder.resize(420, 100)
    qtbot.addWidget(holder)
    holder.show()
    qtbot.waitExposed(holder)
    other.setFocus()
    assert holder.focusWidget() is other
    bar = field.bar()
    seen = []
    field.valueChanged.connect(seen.append)
    qtbot.mousePress(bar, Qt.MouseButton.LeftButton, pos=QPoint(bar.width() // 2, bar.height() // 2))
    qtbot.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=QPoint(bar.width() // 2, bar.height() // 2))
    assert 40 <= field.value() <= 60 and seen
    # a clicked box takes focus and keeps its orange frame (the offscreen window may
    # not be active, so ask which widget the window gives focus to).
    assert holder.focusWidget() is field


def test_a_wide_range_is_spread_unevenly_so_small_waits_can_be_dragged(qtbot):
    field = _field(qtbot, 10, 5000, 50, " ms")
    assert field.uneven()
    assert field.bar().maximum() == CURVE_STEPS
    # A fifth of the bar is still a short wait; half the bar is well under half the range.
    assert field.value_at(CURVE_STEPS // 5) < 100
    assert field.value_at(CURVE_STEPS // 2) < 1000
    assert field.value_at(CURVE_STEPS) == 5000 and field.value_at(0) == 10
    for value in (10, 50, 333, 5000):
        assert abs(field.value_at(field.position_of(value)) - value) <= 25
    field.bar().setValue(CURVE_STEPS)
    assert field.value() == 5000


def test_typing_keys_and_wheel_still_work(qtbot):
    field = _field(qtbot, 10, 5000, 50, " ms")
    field.setFocus(Qt.FocusReason.MouseFocusReason)
    field.lineEdit().selectAll()
    qtbot.keyClicks(field.lineEdit(), "1250")
    assert field.value() == 50            # kept on Return or when leaving, not per keystroke
    qtbot.keyClick(field.lineEdit(), Qt.Key.Key_Return)
    assert field.value() == 1250
    assert field.bar().value() == field.position_of(1250)
    qtbot.keyClick(field, Qt.Key.Key_Up)
    assert field.value() == 1251
    qtbot.keyClick(field, Qt.Key.Key_Down)
    assert field.value() == 1250
    # The wheel over the bar steps the number too, it does not jump the bar.
    bar = field.bar()
    wheel = QWheelEvent(QPointF(5, 5), QPointF(bar.mapToGlobal(QPoint(5, 5))), QPoint(0, 0), QPoint(0, 120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(bar, wheel)
    assert field.value() == 1251


def test_an_unbounded_number_has_no_bar_and_is_typed(qtbot):
    field = _field(qtbot, -2_147_483_648, 2_147_483_647, 5)
    assert not field.bar().isVisible()
    assert field.lineEdit().width() > 300


def test_a_narrow_box_drops_the_bar_rather_than_squeezing_the_number(qtbot):
    field = _field(qtbot, 1, 3600, 60, " s")
    field.setPrefix("最长运行 ")
    field.resize(150, 40)
    QApplication.processEvents()
    assert not field.bar().isVisible()
    assert field.lineEdit().geometry().right() <= field.width()
