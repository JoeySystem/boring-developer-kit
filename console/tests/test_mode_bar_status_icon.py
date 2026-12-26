"""The dashed 没连上设备 circle in the Mode bar is drawn whole at every window size
(its right and bottom were cut off)."""
from __future__ import annotations

import pytest
from PySide6.QtGui import QColor, QImage

from controller_config.views.mode_page import BarState, ModeBottomBar
from controller_config.views.ui.status_icon import StatusIcon


@pytest.mark.parametrize("scale", [0.7, 0.85, 1.0, 1.3])
def test_the_bar_icons_are_redrawn_at_the_bar_scale(qtbot, scale):
    bar = ModeBottomBar()
    qtbot.addWidget(bar)
    bar.set_scale(scale)
    bar.set_state(BarState(right="offline", text="没连上设备，连上以后自动写入"))
    for icon in (bar.status, bar.edit_icon):
        assert icon.width() == icon.height() == round(16 * scale)
        assert icon.sizeHint().width() == icon.width()   # it draws at the size it has


def test_a_squeezed_icon_still_draws_inside_its_box(qtbot):
    icon = StatusIcon("off", size=16)
    qtbot.addWidget(icon)
    icon.setFixedSize(12, 12)
    image = QImage(12, 12, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    icon.render(image)
    right = [QColor(image.pixel(11, y)).alpha() for y in range(12)]
    bottom = [QColor(image.pixel(x, 11)).alpha() for x in range(12)]
    left = [QColor(image.pixel(0, y)).alpha() for y in range(12)]
    # The circle reaches its own edges evenly instead of running off to the right and bottom.
    assert max(right) <= max(left) + 40 and max(bottom) <= max(left) + 40
