"""Pre-rendered device pictures for dialogs (design decision: the dialogs use the rebuilt model too).

- DeviceClip: a looping Blender clip, e.g. 「如何用设备切换」 where key 3 is held and key 8
  is tapped, both lit orange (assets/connect_3d/ble-help.webp).
- DeviceTopStill: the rebuilt model seen from straight above (assets/connect_3d/device-top.png)
  with the highlight ring and the short names drawn live on top, so 「设置常用 AI」 can still
  show whatever the person picked. Where each control sits on the picture comes from
  device-top.json, written by the same Blender script (design-assets/blender-connect/dialog_assets.py).

Both report ``available()``; callers fall back to the live 3D DeviceModelCanvas when the
picture or the WebP image plugin is missing.
"""
from __future__ import annotations

import json
from importlib.resources import as_file, files

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QMovie, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from controller_config.style import tokens

_DIR = files("controller_config.assets").joinpath("connect_3d")


def _path(name: str) -> str:
    with as_file(_DIR.joinpath(name)) as path:
        return str(path)


def _fit(widget: QWidget, w: float, h: float) -> QRectF:
    scale = min(widget.width() / w, widget.height() / h)
    return QRectF((widget.width() - w * scale) / 2, (widget.height() - h * scale) / 2, w * scale, h * scale)


class DeviceClip(QWidget):
    """Plays one pre-rendered clip on a loop, contained in the widget."""

    def __init__(self, name: str, highlighted: tuple[str, ...] = (), parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("deviceClip")
        self._highlighted = tuple(highlighted)
        self._movie = QMovie(_path(name), parent=self)
        self._movie.setCacheMode(QMovie.CacheMode.CacheAll)
        self._movie.frameChanged.connect(lambda _f: self.update())

    def available(self) -> bool:
        return self._movie.isValid()

    def key_visual_states(self) -> dict[str, dict[str, bool]]:
        return {control: {"selected": True} for control in self._highlighted}

    def showEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().showEvent(event)
        self._movie.start()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().hideEvent(event)
        self._movie.stop()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        frame = self._movie.currentPixmap()
        if frame.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(_fit(self, frame.width(), frame.height()), frame, QRectF(frame.rect()))
        painter.end()


class DeviceTopStill(QWidget):
    """The rebuilt device from above, with the selected control ringed and short names on the keys."""

    def __init__(self, selected: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("deviceTopStill")
        self._picture = QPixmap(_path("device-top.png"))
        try:
            with open(_path("device-top.json"), encoding="utf-8") as handle:
                data = json.load(handle)
            self._size = float(data["size"])
            self._controls = {k: QRectF(*v) for k, v in data["controls"].items()}
        except (OSError, ValueError, KeyError):
            self._size, self._controls = 0.0, {}
        self._selected = {selected} if selected else set()
        self._labels: dict[str, str] = {}

    def available(self) -> bool:
        return not self._picture.isNull() and bool(self._controls)

    def set_highlighted_controls(self, controls) -> None:
        self._selected = set(controls); self.update()

    def set_control_labels(self, labels: dict[str, str]) -> None:
        shown: dict[str, str] = {}
        for control, text in labels.items():
            spot = control if control in self._controls else control.split(".")[0]
            if spot in self._controls and spot not in shown and text:
                shown[spot] = text
        self._labels = shown; self.update()

    def key_visual_states(self) -> dict[str, dict[str, bool]]:
        return {control: {"selected": control in self._selected} for control in self._controls}

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        if not self.available():
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = _fit(self, self._picture.width(), self._picture.height())
        painter.drawPixmap(area, self._picture, QRectF(self._picture.rect()))
        k = area.width() / self._size

        def place(rect: QRectF) -> QRectF:
            return QRectF(area.left() + rect.left() * k, area.top() + rect.top() * k, rect.width() * k, rect.height() * k)

        font = QFont(self.font())
        for control, text in self._labels.items():
            rect = place(self._controls[control])
            if not control.startswith("key."):
                continue           # names only fit on the key caps
            font.setPixelSize(max(7, round(rect.height() * 0.22)))
            painter.setFont(font)
            painter.setPen(QColor(tokens.SURFACE_BASE))
            painter.drawText(rect.adjusted(2, 2, -2, -2), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
        pen = QPen(QColor(tokens.ACCENT)); pen.setWidthF(max(1.5, 2.0 * k))
        painter.setPen(pen); painter.setBrush(Qt.BrushStyle.NoBrush)
        for control in self._selected:
            if control in self._controls:
                rect = place(self._controls[control]).adjusted(-2.5 * k, -2.5 * k, 2.5 * k, 2.5 * k)
                radius = rect.width() / 2 if not control.startswith("key.") else 3.5 * k
                painter.drawRoundedRect(rect, radius, radius)
        painter.end()
