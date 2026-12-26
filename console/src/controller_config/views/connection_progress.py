"""Visible connection feedback; observes transport state without driving it.

While the Console looks for the device it plays the Blender-rendered device
animation (design decision, 乙 键灯跑马, the designer 11-23 "黑色配色的可以定稿"): the
six lit keys chase in orange on a loop. Once the device is found and the
Console is reading it, the "found" clip plays once — the camera settles to the
top view, the lit keys come on one after another, the round screen shows the
firmware's BORING page — and holds its last frame. The main window waits for
that ending (``settled``) before it fades to the Mode page. Both clips are pre-rendered animated WebP files under
assets/connect_3d (scripts in design-assets/blender-connect). If the WebP
image plugin is missing the page falls back to the live 3D model.

With no device, or when the first read went wrong, the same page stays (没连设备页 方案 A,
 "用 A"): the picture stops on the found clip's first frame — same angle,
every key dark — dims and moves a little up; the ring stops, grey while waiting for a
device and orange when something went wrong; the line below says what happened and the
buttons that used to sit on the old "连接设备" card come along underneath. The page never
drives the connection: its buttons only emit signals the main window connects.
"""
from importlib.resources import as_file, files

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QLinearGradient, QMovie, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QComboBox, QLabel, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from controller_config.accessibility import system_reduces_motion
from controller_config.i18n import set_translatable_text
from controller_config.models import AppState, ScreenModel
from controller_config.style import tokens
from controller_config.views.ui import motion

_CLIPS = files("controller_config.assets").joinpath("connect_3d")
SEARCH_CLIP = "search-loop.webp"
FOUND_CLIP = "found.webp"
# One round of the search clip: the six lit keys each come on once (0.26 s apart at 25 fps).
# Even when the device connects within a second, at least
# one full round plays, and the found clip starts on a round's last frame, before the Mode page.
SEARCH_ROUND_FRAMES = 39
SEARCH_ROUND_MS = 1560
# M-01: "no device" coming back within a moment of
# pressing 连接设备 used to flash the searching page for one frame. The searching page now
# stays for one round too, then turns into the stopped page in place.
# Small versions for the two dialogs that show the device (design ticket 第 2.2 条).
# Not rendered yet: until a file with this name is in assets/connect_3d the dialogs
# keep their live 3D model. Drop the file in and the dialog plays it (loop) instead.
BLE_HELP_CLIP = "ble-help.webp"
AI_SETUP_CLIP = "ai-setup.webp"

# States the page shows while there is no device configuration to show (the old
# "连接设备" card's states). The ring turns orange for the ones where something went wrong.
REST_STATES = frozenset({
    AppState.NO_DEVICE, AppState.DISCONNECTED, AppState.MULTIPLE_DEVICES,
    AppState.READ_FAILED, AppState.AUTHENTICITY_FAILED, AppState.INCOMPATIBLE,
    AppState.FIRMWARE_UPDATE_REQUIRED, AppState.FIRMWARE_MAINTENANCE,
})
REST_FAILED_STATES = frozenset({
    AppState.READ_FAILED, AppState.AUTHENTICITY_FAILED,
    AppState.INCOMPATIBLE, AppState.FIRMWARE_UPDATE_REQUIRED,
})


def _clip_path(name: str) -> str:
    with as_file(_CLIPS.joinpath(name)) as path:
        return str(path)


def clip_exists(name: str) -> bool:
    with as_file(_CLIPS.joinpath(name)) as path:
        return Path(path).is_file()


# The no-device page's second line where the first one is not "no device": several
# devices, a device that failed its check, or firmware this app cannot talk to.
REST_DETAIL = {
    AppState.MULTIPLE_DEVICES: "一次只能连一台：先拔掉其他 BORING 设备，或在系统蓝牙设置中断开多余的那台。",
    AppState.AUTHENTICITY_FAILED: "这台设备没有通过认证。可以重新连接一次；仍不行请看下面的说明。",
    AppState.INCOMPATIBLE: "设备固件和这版软件对不上。可以重新连接一次；仍不行请看下面的说明。",
}


class ClipStage(QWidget):
    """Draws the current frame of a QMovie scaled to the widget, centred.

    ``cover`` fills the widget and crops (the full-page connection view);
    ``contain`` shows the whole frame (small dialog versions).
    """

    settled = Signal()  # a play-once clip reached its last frame and holds it

    def __init__(self, parent=None, *, fit: str = "cover"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._fit = max if fit == "cover" else min
        self._movie: QMovie | None = None
        self._movies: dict[str, QMovie] = {}
        self._once = False
        self._played = 0                 # frames shown since the current loop started
        self._queued: str | None = None  # play-once clip waiting for the end of a search round
        self._round_end = None           # callback waiting for the end of the first search round
        self.current = ""
        self.is_settled = False
        self.opacity = 1.0
        self.corner_radius = lambda: 0.0   # rounded window corners when drawn behind the whole window
        # Stopped (no device): 0 = the full picture, 1 = smaller, higher and dimmed.
        self.rest = 0.0
        self._rest_from = self._rest_to = 0.0
        self._fade_from: QPixmap | None = None   # the picture before a stop/start, fading out
        self._fade = 1.0
        self._after_fade: QMovie | None = None   # the found clip, paused until the lit keys are out
        self._rest_motion = QVariantAnimation(self)
        self._rest_motion.setStartValue(0.0)
        self._rest_motion.setEndValue(1.0)
        self._rest_motion.setDuration(tokens.CONNECTION_REST_MS)
        self._rest_motion.setEasingCurve(motion.curve_swap())
        self._rest_motion.valueChanged.connect(self._rest_step)
        self._rest_motion.finished.connect(self._rest_done)

    def load(self, name: str) -> bool:
        movie = QMovie(_clip_path(name), parent=self)
        # Decode frame by frame: caching every 1152x768 frame costs about 600 MB for
        # the two clips; decoding on the fly stays near 100 MB and still jumps to frames.
        movie.setCacheMode(QMovie.CacheMode.CacheNone)
        if not movie.isValid():
            return False
        movie.frameChanged.connect(lambda _frame, m=movie: self._frame(m))
        self._movies[name] = movie
        return True

    def play(self, name: str, *, loop: bool, still: bool = False) -> None:
        movie = self._movies.get(name)
        if movie is None:
            return
        if self._movie is not None and self._movie is not movie:
            self._movie.stop()
        if movie is self._movie and not loop and not still and not self.is_settled \
                and movie.state() is QMovie.MovieState.Running:
            return  # already playing this ending: never start it over
        movie.stop()
        self._queued = None
        self._round_end = None
        self._movie, self.current = movie, name
        self._once, self.is_settled = not loop, False
        self._played = 0
        if still:
            # Reduced motion: no loop, no camera move; show the clip's last frame.
            movie.jumpToFrame(max(0, movie.frameCount() - 1))
            self.update()
            return
        if not loop:
            movie.finished.connect(self._hold_last, Qt.ConnectionType.UniqueConnection)
        movie.start()

    def _hold_last(self) -> None:
        movie = self.sender()
        if isinstance(movie, QMovie) and movie is self._movie:
            movie.jumpToFrame(max(0, movie.frameCount() - 1))
            self._settle()

    def play_after_round(self, name: str) -> None:
        """Play ``name`` once, but only after the search loop has shown a whole round and
        reached the end of one. Plays at once when nothing is looping."""
        if self._queued == name or (self.current == name and self._once):
            return   # already waiting for it, or already playing / holding it
        if self._movie is None or self._once or self._movie.state() is not QMovie.MovieState.Running:
            self.play(name, loop=False)
            return
        self._queued = name
        self._check_queue(self._movie)

    @property
    def waiting(self) -> bool:
        return self._queued is not None

    def frames_until_queued(self) -> int:
        """Search frames still to show before the queued clip starts (0 when none queued)."""
        if self._queued is None or self._movie is None:
            return 0
        cur, k = self._movie.currentFrameNumber(), 0
        while not (self._played + k >= SEARCH_ROUND_FRAMES and (cur + k + 1) % SEARCH_ROUND_FRAMES == 0):
            k += 1
        return k

    def clip_ms(self, name: str) -> int:
        movie = self._movies.get(name)
        return 0 if movie is None else movie.frameCount() * max(1, movie.nextFrameDelay() or 40)

    def after_round(self, callback) -> bool:
        """Call ``callback`` once the search loop has shown a whole round and reached the
        end of one. False (nothing waits) when no search loop is running."""
        if self._movie is None or self._once or self._movie.state() is not QMovie.MovieState.Running:
            return False
        self._round_end = callback
        self._check_queue(self._movie)
        return True

    def cancel_round_end(self) -> None:
        self._round_end = None

    def _check_queue(self, movie: QMovie) -> None:
        if (self._queued is None and self._round_end is None) or movie is not self._movie or self._once:
            return
        if self._played >= SEARCH_ROUND_FRAMES and (movie.currentFrameNumber() + 1) % SEARCH_ROUND_FRAMES == 0:
            if self._round_end is not None:
                callback, self._round_end = self._round_end, None
                QTimer.singleShot(0, callback)
            if self._queued is not None:
                name = self._queued
                QTimer.singleShot(0, lambda n=name: self._queued == n and self._play_fading(n))

    def _play_fading(self, name: str) -> None:
        """Start ``name`` after the search loop's last frame has faded out over its first
        frame, the same 0.26 s as the stopped page (0.3.2 第二轮 第 4 件): the found clip
        opens on the same angle with every key dark, so only the lit keys dim, instead of
        all going dark in one frame. It holds that first frame while they do (the camera
        moving under the fade would show the device twice), then plays."""
        previous = self._current_pixmap()
        self.play(name, loop=False)
        movie = self._movie
        if previous is None or movie is None:
            return
        movie.setPaused(True)
        movie.jumpToFrame(0)
        self._after_fade = movie          # _rest_done starts it
        self._move_rest(self.rest, previous, animate=True)

    def _frame(self, movie: QMovie) -> None:
        if movie is self._movie:
            if not self._once:
                self._played += 1
                self._check_queue(movie)
            if self._once and movie.currentFrameNumber() >= movie.frameCount() - 1:
                movie.setPaused(True)        # hold the settled top view, keys lit, screen on
                self._settle()
            self.update()

    def _settle(self) -> None:
        self.update()
        if self._once and not self.is_settled:
            self.is_settled = True
            self.settled.emit()

    def stop(self) -> None:
        self._queued = None
        self._round_end = None
        if self._movie is not None:
            self._movie.stop()

    # -- stopped (no device) ------------------------------------------------------

    def rest_on(self, name: str, *, animate: bool) -> None:
        """Stop on the first frame of ``name`` (found clip: same angle, keys dark), dimmed."""
        movie = self._movies.get(name)
        if movie is None:
            return
        previous = self._current_pixmap()
        if self._movie is not None:
            self._movie.stop()
        movie.stop()
        self._movie, self.current = movie, name
        self._once, self.is_settled = False, False
        movie.jumpToFrame(0)
        self._move_rest(1.0, previous, animate)

    def rest_off(self, *, animate: bool) -> None:
        """Back to the full picture; the stopped frame fades out over whatever plays next."""
        if self.rest == 0.0 and self._rest_motion.state() is not QVariantAnimation.State.Running:
            return
        self._move_rest(0.0, self._current_pixmap(), animate)

    def _current_pixmap(self) -> QPixmap | None:
        if self._movie is None:
            return None
        frame = self._movie.currentPixmap()
        return None if frame.isNull() else QPixmap(frame)

    def _move_rest(self, target: float, previous: QPixmap | None, animate: bool) -> None:
        self._rest_motion.stop()
        self._rest_from, self._rest_to = self.rest, target
        if not animate:
            self.rest, self._fade_from, self._fade = target, None, 1.0
            self.update()
            return
        self._fade_from, self._fade = previous, 0.0
        self._rest_motion.start()

    def _rest_step(self, value) -> None:
        step = float(value)
        self.rest = self._rest_from + (self._rest_to - self._rest_from) * step
        self._fade = step
        self.update()

    def _rest_done(self) -> None:
        self.rest, self._fade_from, self._fade = self._rest_to, None, 1.0
        movie, self._after_fade = self._after_fade, None
        if movie is not None and movie is self._movie and movie.state() is QMovie.MovieState.Paused:
            movie.setPaused(False)     # the lit keys are out: the found clip plays
        self.update()

    def _frame_rect(self, frame: QPixmap) -> QRectF:
        scale = self._fit(self.width() / frame.width(), self.height() / frame.height())
        scale *= 1.0 - tokens.CONNECTION_REST_SHRINK * self.rest
        w, h = frame.width() * scale, frame.height() * scale
        lift = tokens.CONNECTION_REST_LIFT * self.rest * self.height() / 640
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2 - lift, w, h)

    def _soften_edges(self, painter: QPainter, rect: QRectF) -> None:
        """A smaller picture than the window: fade its four edges into the window colour."""
        band = tokens.CONNECTION_REST_EDGE * self.height() / 640 * min(1.0, self.rest * 4)
        if band <= 0:
            return
        solid = QColor(tokens.SURFACE_BASE)
        clear = QColor(solid)
        clear.setAlpha(0)
        edges = (
            (rect.left(), rect.top(), rect.left() + band, rect.top(), QRectF(rect.left(), rect.top(), band, rect.height())),
            (rect.right(), rect.top(), rect.right() - band, rect.top(),
             QRectF(rect.right() - band, rect.top(), band, rect.height())),
            (rect.left(), rect.top(), rect.left(), rect.top() + band, QRectF(rect.left(), rect.top(), rect.width(), band)),
            (rect.left(), rect.bottom(), rect.left(), rect.bottom() - band,
             QRectF(rect.left(), rect.bottom() - band, rect.width(), band)),
        )
        for x1, y1, x2, y2, area in edges:
            gradient = QLinearGradient(x1, y1, x2, y2)
            gradient.setColorAt(0, solid)
            gradient.setColorAt(1, clear)
            painter.fillRect(area, gradient)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        if self._movie is None:
            return
        frame = self._movie.currentPixmap()
        if frame.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.opacity)
        radius = float(self.corner_radius())
        if radius > 0:
            edge = QPainterPath()
            edge.addRoundedRect(QRectF(self.rect()), radius, radius)
            painter.setClipPath(edge)
        if self.rest > 0:
            painter.fillRect(self.rect(), QColor(tokens.SURFACE_BASE))
        rect = self._frame_rect(frame)
        painter.drawPixmap(rect, frame, QRectF(frame.rect()))
        if self._fade_from is not None and self._fade < 1.0:
            painter.setOpacity(self.opacity * (1.0 - self._fade))
            painter.drawPixmap(self._frame_rect(self._fade_from), self._fade_from,
                               QRectF(self._fade_from.rect()))
            painter.setOpacity(self.opacity)
        if self.rest > 0:
            self._soften_edges(painter, rect)
            dim = QColor(tokens.SURFACE_BASE)
            dim.setAlphaF(tokens.CONNECTION_REST_DIM * self.rest)
            painter.fillRect(self.rect(), dim)
        painter.end()


def dialog_clip(name: str, side: int, parent=None) -> QWidget | None:
    """The small pre-rendered device for a dialog, or None while it is not rendered."""
    if not clip_exists(name):
        return None
    stage = ClipStage(parent, fit="contain")
    if not stage.load(name):
        stage.deleteLater()
        return None
    stage.setObjectName("dialogDeviceClip")
    stage.setFixedSize(side, side)
    stage.play(name, loop=True, still=system_reduces_motion())
    return stage


class ConnectionProgress(QWidget):
    # The found clip's ending finished (or there is none to wait for after finish_found).
    settled = Signal()
    rest_shown = Signal(object)   # the held "no device" page came in after the search round (M-01)
    # Stopped (no device): the buttons that came over from the old "连接设备" card.
    retry_requested = Signal()
    candidate_requested = Signal(object)   # the port of the device picked in the list

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("connectionProgress")
        self.setFocusPolicy(Qt.NoFocus)
        self._reduce_motion = system_reduces_motion()
        self.stage = ClipStage(self)
        self.canvas = None
        self._clips = self.stage.load(SEARCH_CLIP) and self.stage.load(FOUND_CLIP)
        self.stage.settled.connect(self.settled)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 12, 24, 28)
        layout.setSpacing(10)
        layout.addStretch(1)
        if not self._clips:
            # No WebP plugin: keep the live 3D model that was here before.
            from controller_config.views.device_silhouette import DeviceModelCanvas
            self.canvas = DeviceModelCanvas(None, {}, None, self)
            self.canvas.set_connection_preview(True)
            layout.addWidget(self.canvas, 0, Qt.AlignHCenter)
        # The big orange "连接中" title is gone from the design (the clip and the line
        # below say it); the label stays hidden because the main window still writes
        # "已连接" into it when the connection completes.
        self.title = QLabel(objectName="connectionProgressTitle")
        self.title.hide()
        self.hint = QLabel(objectName="connectionProgressHint")
        self.hint.setAlignment(Qt.AlignCenter)
        # One line: wrapped, the stopped page's longer lines broke after a few characters.
        self.hint.setWordWrap(False)
        # A small ring of dots before the line (the 18 ring the
        # Settings tab already uses, design decision): chasing while it looks for the device,
        # all lit once it is found.
        from controller_config.views.ui.progress_ring import ProgressRing
        self.ring = ProgressRing(18, self, number=False)
        self.ring.setObjectName("connectionProgressRing")
        status = QHBoxLayout()
        status.setSpacing(8)
        status.addStretch(1)
        status.addWidget(self.ring, 0, Qt.AlignVCenter)
        status.addWidget(self.hint, 0, Qt.AlignVCenter)
        status.addStretch(1)
        layout.addLayout(status)
        # Stopped (no device): what to do, the official-recovery note, and the buttons.
        self.detail = QLabel(objectName="connectionRestDetail")
        self.detail.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.detail, 0, Qt.AlignHCenter)
        self.recovery = QLabel(objectName="firmwareRecoveryGuidance")
        self.recovery.setAlignment(Qt.AlignCenter)
        self.recovery.setWordWrap(True)
        self.recovery.setFixedWidth(tokens.CONNECTION_REST_TEXT_WIDTH)
        layout.addWidget(self.recovery, 0, Qt.AlignHCenter)
        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(10)
        self._buttons.addStretch(1)
        self.candidates = QComboBox(objectName="connectionRestCandidates")
        # The whole name (port and serial tail) tells two devices apart: never cut it.
        self.candidates.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.pick = QPushButton(objectName="connectionRestPick")
        set_translatable_text(self.pick, "读取所选设备")
        self.pick.setProperty("buttonRole", "primary")
        self.pick.clicked.connect(lambda: self.candidate_requested.emit(self.candidates.currentData()))
        self.retry = QPushButton(objectName="connectDeviceButton")
        self.retry.setProperty("buttonRole", "primary")
        self.retry.clicked.connect(self.retry_requested)
        self.retry.setMinimumWidth(tokens.CONNECTION_REST_BUTTON_MIN)
        for widget in (self.candidates, self.pick, self.retry):
            self._buttons.addWidget(widget)
        self._buttons.addStretch(1)
        self._button_gap = QWidget(self)
        self._button_gap.setFixedHeight(6)
        layout.addWidget(self._button_gap)
        layout.addLayout(self._buttons)
        self.guide: QWidget | None = None
        self._rest_widgets = [self.detail, self.recovery, self.candidates, self.pick, self.retry,
                              self._button_gap]
        for widget in self._rest_widgets:
            widget.hide()
        self.resting = False
        self._state = None
        self._pending_rest: ScreenModel | None = None
        self._rest_hold_armed = False
        self._search_clock = QElapsedTimer()
        self._rest_timer = QTimer(self)
        self._rest_timer.setSingleShot(True)
        self._rest_timer.timeout.connect(self._release_rest)

    def add_guide(self, button: QWidget) -> None:
        """The "开机与操作说明" button (the old card's book icon), next to the retry button."""
        self.guide = button
        self._buttons.insertWidget(self._buttons.count() - 1, button)
        self._rest_widgets.append(button)
        button.setVisible(self.resting)

    def show_rest(self, model: ScreenModel) -> None:
        """No device, or the first read went wrong: stop the picture and say what happened.

        Right after the searching page came up (pressing 连接设备, or opening the Console)
        the stopped page waits until one search round has played (M-01), then comes in place.
        """
        if self._hold_rest(model):
            return
        self._apply_rest(model)

    def _hold_rest(self, model: ScreenModel) -> bool:
        if self.resting or self._state is not AppState.SCANNING or not self.isVisible():
            return False
        if self._search_clock.isValid() and self._search_clock.elapsed() >= SEARCH_ROUND_MS and not self._rest_hold_armed:
            return False                                  # searched a whole round already: stop now
        self._pending_rest = model
        if self._rest_hold_armed:
            return True                                   # already waiting: keep the latest words
        self._rest_hold_armed = True
        if self._clips and not self._reduce_motion and self.stage.after_round(self._release_rest):
            return True
        remaining = SEARCH_ROUND_MS - self._search_clock.elapsed() if self._search_clock.isValid() else 0
        if remaining <= 0:
            self._rest_hold_armed = False
            self._pending_rest = None
            return False
        self._rest_timer.start(remaining)
        return True

    def _release_rest(self) -> None:
        model, self._pending_rest = self._pending_rest, None
        self._rest_hold_armed = False
        self._rest_timer.stop()
        if model is not None and self._state is AppState.SCANNING and not self.resting:
            self._apply_rest(model)
            self.rest_shown.emit(model)

    def _drop_rest_hold(self) -> None:
        self._pending_rest = None
        self._rest_hold_armed = False
        self._rest_timer.stop()
        self.stage.cancel_round_end()

    @property
    def holding_rest(self) -> bool:
        return self._pending_rest is not None

    def _apply_rest(self, model: ScreenModel) -> None:
        from controller_config.views.pages.state import RECOVERY_HINT_STATES
        state = model.state
        set_translatable_text(self.hint, "配置未能读取" if state is AppState.READ_FAILED
                              else model.message or "尚未连接 BORING 设备")
        set_translatable_text(self.detail, model.message if state is AppState.READ_FAILED
                              else "请使用 USB 连接设备。" if state is AppState.FIRMWARE_UPDATE_REQUIRED
                              else REST_DETAIL.get(state, "插入 USB，或先在系统蓝牙设置中连接设备。"))
        set_translatable_text(self.retry, "连接 USB 后重新扫描" if state is AppState.FIRMWARE_UPDATE_REQUIRED
                              else "重新连接并读取配置" if state is AppState.READ_FAILED
                              else "重新连接" if state is AppState.AUTHENTICITY_FAILED
                              else "连接设备")
        recovery = state in RECOVERY_HINT_STATES
        if recovery:
            set_translatable_text(
                self.recovery,
                "旧固件无法认证或不支持固件维护时，需要官方 USB 恢复工具或售后协助。请记录设备序列号与技术详情；重复连接不会补齐这些能力。")
            self.recovery.setFixedHeight(self.recovery.heightForWidth(tokens.CONNECTION_REST_TEXT_WIDTH))
        multiple = state is AppState.MULTIPLE_DEVICES
        self._fill_candidates(model.candidates if multiple else ())
        # With several devices "读取所选设备" leads; the rescan button steps back.
        role = "secondary" if multiple else "primary"
        if self.retry.property("buttonRole") != role:
            self.retry.setProperty("buttonRole", role)
            self.retry.style().unpolish(self.retry)
            self.retry.style().polish(self.retry)
        self.resting = True
        for widget in self._rest_widgets:
            widget.show()
        self.recovery.setVisible(recovery)
        self.candidates.setVisible(multiple)
        self.pick.setVisible(multiple)
        self.ring.set_value(100)
        self.ring.set_state("failed" if state in REST_FAILED_STATES else "paused")
        if state is self._state:
            return
        entering = self._state not in REST_STATES
        self._state = state
        if self._clips and entering:
            self.stage.rest_on(FOUND_CLIP, animate=not self._reduce_motion and self.isVisible())

    def _fill_candidates(self, candidates) -> None:
        wanted = [(item.display_name, item.port_name) for item in candidates]
        current = [(self.candidates.itemText(index), self.candidates.itemData(index))
                   for index in range(self.candidates.count())]
        if wanted == current:
            return
        selected = self.candidates.currentData()
        self.candidates.clear()
        for name, port in wanted:
            self.candidates.addItem(name, port)
        index = self.candidates.findData(selected)
        if index >= 0:
            self.candidates.setCurrentIndex(index)

    def _leave_rest(self) -> None:
        if not self.resting:
            return
        self.resting = False
        for widget in self._rest_widgets:
            widget.hide()
        self.stage.rest_off(animate=not self._reduce_motion and self.isVisible())

    def observe(self, state):
        if state is not AppState.SCANNING or self._state is not AppState.SCANNING:
            self._drop_rest_hold()     # found something, or a new search: the old "no device" is stale
        if state is AppState.SCANNING and (self._state is not AppState.SCANNING or self.resting):
            self._search_clock.start()
        self._leave_rest()
        set_translatable_text(self.title, "连接中")
        set_translatable_text(self.hint, "正在寻找设备" if state is AppState.SCANNING
                              else "连接完成后自动进入")
        if state is self._state:
            return
        self._state = state
        if state is AppState.SCANNING:
            self.ring.set_value(None)
            self.ring.set_state("running")
        else:
            self.ring.set_state("done")
        if not self._clips:
            return
        if state is AppState.SCANNING:
            if self._reduce_motion:
                self.stage.play(SEARCH_CLIP, loop=True, still=True)
            else:
                self.stage.play(SEARCH_CLIP, loop=True)
        elif self._reduce_motion:
            self.stage.play(FOUND_CLIP, loop=False, still=True)
        else:
            # Found: the device is there and being read. Let the search round finish
            # (design decision A1), then play the found clip once and hold its last frame.
            self.stage.play_after_round(FOUND_CLIP)

    def finish_found(self) -> bool:
        """The device is connected: let the found clip end before the Mode page.

        Returns True when ``settled`` will follow (the ending is still to play),
        False when there is nothing to wait for: live 3D fallback, reduced motion,
        hidden, or the ending already played and is holding its last frame.
        """
        self._leave_rest()   # straight from the stopped page (no "connecting" in between)
        if not self._clips or self._reduce_motion or not self.isVisible():
            return False
        if self.stage.current == FOUND_CLIP and self.stage.is_settled:
            return False
        # Connected straight from scanning: finish the search round, then the ending.
        # Already waiting for it or playing it: keep going.
        self.stage.play_after_round(FOUND_CLIP)
        self._state = AppState.CONNECTING
        return True

    def finale_ms(self) -> int:
        """How long the rest of the search round plus the found clip still take (ms)."""
        if not self._clips:
            return 0
        # The search frames still to come, the lit keys fading out, then the found clip.
        fade = tokens.CONNECTION_REST_MS if self.stage.waiting else 0
        return self.stage.frames_until_queued() * 40 + fade + self.stage.clip_ms(FOUND_CLIP)

    def set_backdrop(self, host: QWidget, corner_radius=None) -> None:
        """Draw the clip behind the whole of ``host`` (the window frame, title bar and
        tabs included) instead of only this page, so the device light reaches the top
        of the window (: 页面上方三个页签也要打到光). The clips are
        rendered as whole-window frames (960×640 window → 1152×768 frame), so the
        settled top view lands where the Mode page draws the device."""
        self.stage.setParent(host)
        if corner_radius is not None:
            self.stage.corner_radius = corner_radius
        self._backdrop = host
        host.installEventFilter(self)
        self._place_stage()
        self.stage.setVisible(self.isVisible())

    def set_opacity(self, opacity: float) -> None:
        """Fade the clip with the page (the clip is not inside this widget's effect)."""
        self.stage.opacity = opacity
        self.stage.update()

    def _place_stage(self) -> None:
        host = getattr(self, "_backdrop", None)
        self.stage.setGeometry(host.rect() if host is not None else self.rect())
        self.stage.lower()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt virtual method
        if watched is getattr(self, "_backdrop", None) and event.type() == QEvent.Type.Resize:
            self._place_stage()
        return False

    def showEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().showEvent(event)
        self.stage.opacity = 1.0
        self.stage.show()
        self._place_stage()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt virtual method
        super().hideEvent(event)
        self._drop_rest_hold()
        self.stage.stop()
        if getattr(self, "_backdrop", None) is not None:
            self.stage.hide()
        self._state = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_stage()
        if self.canvas is not None:
            side = max(140, min(460, self.width() - 48, self.height() - 138))
            if self.canvas.width() != side:
                self.canvas.setFixedSize(side, side)
