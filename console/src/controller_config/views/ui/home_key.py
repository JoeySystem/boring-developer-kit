"""回到首页键: a glass circle at the page's top left.

Hidden on the home page (Mode with the whole device: 全部方案 closed, nothing
zoomed). Anywhere else it sits over the settings rail's column, on the settings
title's row, the same spot on every page. Only an icon: a 20 px disc with a small
house knocked out, drawn like the three tabs (NAV_SOLID_ICONS), on the glass of the
navigation capsule and the rail.

States: grey house at rest; cream house and a faint disc on hover; pressed, the
rail's selected look (a cream disc, a dark house), pushed in to 0.96 and back in
短; the orange focus ring while it has the keyboard focus, Tab or a click.
It comes in from the left (8 px, 中, OutCubic) while it fades in, and fades out in
瞬时. Screen readers hear 回到首页; there is no hover box, as on the tabs (the designer
11-20 真屏验收).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker
from PySide6.QtWidgets import QPushButton, QWidget

from controller_config.style import tokens
from controller_config.views.ui import motion
from controller_config.views.ui.focus_ring import paint_focus_ring

DIAMETER = 40
PRESSED_DISC = 32        # the cream disc inside while pressed
ICON_SIZE = 20           # the tabs' icon size
SLIDE = 8                # how far it comes in from the left
PRESSED_SCALE = 0.96


def house_glyph() -> QPainterPath:
    """The disc with a small house (and its door) knocked out, in 24-unit icon space."""
    house = QPainterPath()
    points = ((12, 6.6), (17.6, 11.4), (16.0, 11.4), (16.0, 17.2), (13.3, 17.2), (13.3, 14.0),
              (10.7, 14.0), (10.7, 17.2), (8.0, 17.2), (8.0, 11.4), (6.4, 11.4))
    house.moveTo(*points[0])
    for point in points[1:]:
        house.lineTo(*point)
    house.closeSubpath()
    soft = QPainterPathStroker()          # rounds the house's corners a little
    soft.setWidth(0.6)
    soft.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    disc = QPainterPath()
    disc.addEllipse(QPointF(12, 12), 10, 10)
    return disc.subtracted(house.united(soft.createStroke(house)))


_GLYPH: QPainterPath | None = None


def _glyph() -> QPainterPath:
    global _GLYPH
    if _GLYPH is None:
        _GLYPH = house_glyph()
    return _GLYPH


class HomeButton(QPushButton):
    """Painted, never styled, so Mac and Windows draw it the same."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homeButton")
        self.setFixedSize(DIAMETER + SLIDE, DIAMETER)   # room to slide in from the left
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scale = 1.0
        self._wanted = False
        self._progress = 0.0
        self._release = QVariantAnimation(self)
        self._release.setDuration(motion.SHORT)
        self._release.setEasingCurve(motion.curve_in())
        self._release.valueChanged.connect(self._set_scale)
        self.pressed.connect(lambda: self._set_scale(PRESSED_SCALE))
        self.released.connect(self._spring_back)
        self._fade = QVariantAnimation(self)
        self._fade.setEasingCurve(motion.curve_in())
        self._fade.valueChanged.connect(self._apply)
        self._apply(0.0)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt virtual method
        return QSize(DIAMETER + SLIDE, DIAMETER)

    # -- shown or not ----------------------------------------------------------------

    def wanted(self) -> bool:
        """Shown, or coming in (it is hidden only once it has faded out)."""
        return self._wanted

    def progress(self) -> float:
        return self._progress

    def set_shown(self, shown: bool, *, animate: bool = True) -> None:
        if shown == self._wanted:
            return
        self._wanted = shown
        if not shown and self.hasFocus():
            self.clearFocus()   # no ring left on a key that is going away
        # Tab reaches it as soon as it comes in, and skips it while it goes.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if shown else Qt.FocusPolicy.NoFocus)
        target = 1.0 if shown else 0.0
        self._fade.stop()
        if not animate or motion.reduces_motion() or not self.window().isVisible():
            self._apply(target)
            return
        self._fade.setDuration(motion.MEDIUM if shown else motion.INSTANT)
        self._fade.setStartValue(self._progress)
        self._fade.setEndValue(target)
        self._fade.start()

    def finish(self) -> None:
        """Jump to where a running fade is going (tests, page rebuilds)."""
        if self._fade.state() == QVariantAnimation.State.Running:
            self._fade.stop()
            self._apply(1.0 if self._wanted else 0.0)

    def circle_rect(self) -> QRectF:
        """The circle now: SLIDE further left until it has come in."""
        return QRectF(SLIDE * self._progress, 0, DIAMETER, DIAMETER)

    @staticmethod
    def rest_centre() -> QPoint:
        """The circle's centre once it has come in, in this widget."""
        return QPoint(SLIDE + DIAMETER // 2, DIAMETER // 2)

    def _apply(self, value) -> None:
        self._progress = float(value)
        self.setVisible(self._progress > 0)
        self.update()

    # -- pressing --------------------------------------------------------------------

    def scale(self) -> float:
        return self._scale

    def _set_scale(self, value) -> None:
        self._scale = float(value)
        self.update()

    def _spring_back(self) -> None:
        if motion.reduces_motion():
            self._set_scale(1.0)
            return
        self._release.stop()
        self._release.setStartValue(self._scale)
        self._release.setEndValue(1.0)
        self._release.start()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        # Return and Enter press it as well as Space (a QPushButton outside a dialog ignores them).
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and not event.isAutoRepeat():
            self.animateClick()
            event.accept()
            return
        super().keyPressEvent(event)

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt virtual method
        circle = self.circle_rect()
        offset = QPointF(pos) - circle.center()
        return offset.x() ** 2 + offset.y() ** 2 <= (DIAMETER / 2) ** 2

    # -- drawing ---------------------------------------------------------------------

    def icon_colour(self) -> QColor:
        if not self.isEnabled():
            colour = QColor(tokens.TEXT_TERTIARY)
            colour.setAlphaF(0.5)
            return colour
        if self.isDown():
            return QColor(tokens.SURFACE_BASE)
        if self.underMouse():
            return QColor(tokens.TEXT_PRIMARY)
        return QColor(tokens.TEXT_SECONDARY)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt virtual method
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(self._progress)
        circle = self.circle_rect()
        centre = circle.center()
        painter.translate(centre)
        painter.scale(self._scale, self._scale)
        painter.translate(-centre)
        painter.setPen(QColor(*tokens.SHELL_CAPSULE_EDGE))
        painter.setBrush(QColor(*tokens.SHELL_CAPSULE_FILL))
        painter.drawEllipse(circle.adjusted(0.5, 0.5, -0.5, -0.5))
        if self.isEnabled() and self.isDown():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.TEXT_PRIMARY))
            painter.drawEllipse(centre, PRESSED_DISC / 2, PRESSED_DISC / 2)
        elif self.isEnabled() and self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(*tokens.FIRMWARE_TRACK))   # the tabs' hover
            painter.drawEllipse(circle.adjusted(2, 2, -2, -2))
        painter.save()
        painter.translate(centre.x() - ICON_SIZE / 2, centre.y() - ICON_SIZE / 2)
        painter.scale(ICON_SIZE / 24, ICON_SIZE / 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.icon_colour())
        painter.drawPath(_glyph())
        painter.restore()
        if self.hasFocus():
            painter.setOpacity(1.0)   # the ring never fades with the key coming in
            paint_focus_ring(painter, circle, circle.height() / 2)
        painter.end()
