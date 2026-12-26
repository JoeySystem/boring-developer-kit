"""The Settings tab shows the smallest dot ring while an update downloads (进度条点阵样式 v1)."""
from controller_config.views.ui import ProgressRing
from test_session_recovery import session  # noqa: F401


def test_settings_tab_ring_follows_the_download(session):  # noqa: F811
    window, _vm, _gateway, _snapshot, _store = session
    tab = window._nav_buttons["settings"]
    tab.set_update_notice(desktop="downloading", progress=40, detail="正在下载 40%")
    ring = tab.findChild(ProgressRing, "settingsDownloadRing")
    assert ring is not None and not ring.isHidden()
    assert ring.value() == 40
    assert "40%" in tab.accessibleDescription()  # no hover box on the tabs (the designer 11-20)
    assert tab.toolTip() == ""
    tab.set_update_notice(desktop="downloading", progress=-1)
    assert ring.value() is None  # size unknown: the dots go round
    tab.set_update_notice(desktop="ready")
    assert ring.isHidden()


def test_downloading_does_not_fill_the_tab_but_a_new_version_does(session, qtbot):  # noqa: F811
    # /: while downloading only the ring shows, the tab is not filled
    # orange; 有新版本 still turns the tab orange.
    from PySide6.QtGui import QColor
    from controller_config.appearance import V4_TOKENS

    window, _vm, _gateway, _snapshot, _store = session
    window.resize(1280, 800)
    window.show()
    tab = window._nav_buttons["settings"]
    orange = QColor(V4_TOKENS["control"])

    def top_middle():
        qtbot.wait(20)
        image = tab.grab().toImage()
        return image.pixelColor(image.width() // 2, int(4 * image.devicePixelRatio()))

    tab.set_update_notice(desktop="available", detail="有新版本")
    assert top_middle().name() == orange.name()
    tab.set_update_notice(desktop="downloading", progress=40, detail="正在下载 40%")
    assert top_middle().name() != orange.name()
    shot = __import__("os").environ.get("SHOT_OUT")
    if shot:
        window.grab().copy(0, 0, window.width(), 100).save(f"{shot}/c3-downloading-tab.png")
    tab.set_update_notice(desktop="", detail="")
