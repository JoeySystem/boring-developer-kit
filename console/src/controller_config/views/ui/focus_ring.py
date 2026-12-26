"""The focus ring self-drawn buttons paint.

One ring everywhere, on Mac and Windows: 1.5 px ACCENT_FOCUS (the orange),
just inside the button's outline, while the button has the keyboard focus,
whether Tab or a click put it there. Buttons drawn by the stylesheets get the
same ring from their `:focus` rules.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from controller_config.style import tokens

FOCUS_RING_WIDTH = 1.5


def paint_focus_ring(painter: QPainter, rect: QRectF, radius: float) -> None:
    """Draw the ring inside `rect`, whose corners have `radius`."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(tokens.ACCENT_FOCUS), FOCUS_RING_WIDTH))
    inset = FOCUS_RING_WIDTH / 2 + 0.25
    painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                            max(0.0, radius - inset), max(0.0, radius - inset))
    painter.restore()
