"""断开时右侧横幅让开「设备连接已断开 · 重新连接 · 连接详情」那一行."""
import os

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QPushButton, QWidget

from controller_config.views.ui.banner import Banner
from test_session_recovery import session  # noqa: F401 - pytest fixture


def _rect(widget, host):
    return QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())


def test_banners_start_under_the_floating_reconnect_row(session, qtbot):
    window, vm, gateway, _snapshot, _store = session
    window.resize(1280, 800)
    window.show()
    vm.navigate("overview")
    qtbot.wait(30)
    window._banners.show(Banner("更新已准备好", state="ok", key="probeReady"))
    window._banners.show(Banner("已换成 Mac 按键", state="ok", key="probeKeys"))
    gateway.disconnected.emit("unplugged")
    qtbot.wait(50)
    area = window.findChild(QWidget, "connectionArea")
    retry = window.findChild(QPushButton, "connectionRetry")
    assert area.parentWidget() is window._page_area and area.isVisible() and retry.isVisible()
    row = _rect(area, window)
    banners = window._banners.visible_banners()
    assert banners
    for banner in banners:
        assert not _rect(banner, window).intersects(row), (banner.text(), _rect(banner, window), row)
    out = os.environ.get("SHOT_OUT")
    if out:
        qtbot.wait(400)   # let the banners finish sliding in
        window.grab().save(os.path.join(out, "c5-disconnected-banners.png"))

    # Connected again: the row is gone and the banners go back up.
    gateway.snapshot_ready.emit(_snapshot)
    qtbot.wait(50)
    assert area.isHidden()
    tops = [_rect(banner, window).top() for banner in window._banners.visible_banners()]
    assert tops and min(tops) < row.bottom()
