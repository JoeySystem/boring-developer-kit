"""回到首页键: a glass circle at the page's top left, hidden on
the home page, back to the screen the app opens on."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from controller_config.style import tokens
from controller_config.views.mode_page import ModeStage
from controller_config.views.ui.home_key import DIAMETER, HomeButton
from test_session_recovery import session  # noqa: F401

PAGES = ("prompts", "settings", "lighting", "actions", "sequences", "joystick")


def _button(window) -> HomeButton:
    button = window._home_button
    button.finish()
    return button


def _stage(window) -> ModeStage:
    return next(stage for stage in window.findChildren(ModeStage) if stage.isVisible())


def _shown(window) -> bool:
    button = _button(window)
    return button.wanted() and button.isVisible() and button.progress() == 1.0


def _hidden(window) -> bool:
    button = _button(window)
    return not button.wanted() and button.isHidden()


def _click(qtbot, button: HomeButton) -> None:
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rest_centre())


def _ctrl_1(window) -> QShortcut:
    return next(s for s in window.findChildren(QShortcut) if s.key() == QKeySequence("Ctrl+1"))


# -- where it shows ------------------------------------------------------------------

def test_the_home_page_has_no_home_key(session):  # noqa: F811
    window, vm, *_ = session
    assert vm.page == "overview" and not window._mode_overview_open
    assert window._mode_zoom_target() is None
    assert _hidden(window)


def test_it_sits_over_the_rail_on_the_title_row(session, qtbot):  # noqa: F811
    window, vm, *_ = session
    window.resize(960, 640)
    vm.navigate("settings")
    qtbot.wait(50)
    button = _button(window)
    centre = button.mapTo(window, button.rest_centre())
    assert (centre.x(), centre.y()) == (51, 140)
    title = next(label for label in window._content.findChildren(QLabel)
                 if label.objectName() == "settingsWallTitle" and label.isVisible())
    assert abs(title.mapTo(window, title.rect().center()).y() - centre.y()) <= 2


@pytest.mark.parametrize("page", PAGES)
def test_every_other_page_has_it_and_it_takes_you_home(session, qtbot, page):  # noqa: F811
    window, vm, *_ = session
    vm.navigate(page)
    assert vm.page == page and _shown(window)
    assert window._home_button.isEnabled()
    _click(qtbot, window._home_button)
    assert vm.page == "overview" and _hidden(window)


@pytest.mark.parametrize("page", PAGES + ("settings:ai", "settings:system", "settings:updates"))
def test_nothing_on_the_page_sits_under_it(session, qtbot, page):  # noqa: F811
    """方案 B's cost: pages give its corner room. Nothing that can be read or clicked
    may be under the circle, at the smallest window and a larger one."""
    window, vm, *_ = session
    for size in ((960, 640), (1280, 800)):
        window.resize(*size)
        if page.startswith("settings:"):
            window._select_settings_section(page.split(":")[1])
        else:
            vm.navigate(page)
        qtbot.wait(80)
        button = _button(window)
        circle = QRect(button.mapTo(window, QPoint(0, 0)), button.size()).adjusted(4, 0, 0, 0)
        covered = []
        for widget in window._content.findChildren(QWidget):
            if not widget.isVisible() or not isinstance(widget, (QLabel, QAbstractButton)):
                continue
            if isinstance(widget, QLabel) and not widget.text().strip() and widget.pixmap().isNull():
                continue
            rect = QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())
            if rect.intersects(circle):
                covered.append((widget.objectName() or type(widget).__name__, rect.getRect()))
        assert covered == [], (size, covered)


def test_settings_groups_all_have_it(session):  # noqa: F811
    window, vm, *_ = session
    for section in ("device", "ai", "system", "updates"):
        window._select_settings_section(section)
        assert vm.page == "settings" and _shown(window), section


def test_all_screens_shows_it_and_going_home_closes_it(session, qtbot):  # noqa: F811
    window, vm, *_ = session
    window._mode_show_overview(True)
    assert _stage(window).overview_shown() and _shown(window)
    _click(qtbot, window._home_button)
    assert not window._mode_overview_open and not _stage(window).overview_shown()
    assert vm.page == "overview" and _hidden(window)
    window._mode_show_overview(True)
    _stage(window).overview.done.click()     # 完成 still works and hides the key too
    assert _hidden(window)


def test_the_zoomed_knob_shows_it_and_going_home_zooms_out(session, qtbot, monkeypatch):  # noqa: F811
    monkeypatch.setattr("controller_config.views.mode_page.system_reduces_motion", lambda: True)
    window, vm, *_ = session
    window._show_mode_screen(0)
    _stage(window).device.choose("encoder")
    assert window._mode_zoom_target() == "encoder" and _shown(window)
    _click(qtbot, window._home_button)
    assert window._selected_control_id is None and window._mode_zoom_target() is None
    assert _hidden(window)


def test_coming_home_from_settings_lands_on_the_whole_device(session):  # noqa: F811
    """Left 全部方案 open, went to Settings: home is the whole device, not 全部方案 again."""
    window, vm, *_ = session
    window._mode_show_overview(True)
    vm.navigate("settings")
    assert _shown(window)
    window._home_button.click()
    assert vm.page == "overview" and not window._mode_overview_open
    assert not _stage(window).overview_shown() and _hidden(window)


def test_unsaved_edits_that_ask_to_stay_keep_you_there(session, monkeypatch):  # noqa: F811
    window, vm, *_ = session
    vm.navigate("lighting")
    monkeypatch.setattr(window, "_confirm_leave_page", lambda **_: False)
    window._home_button.click()
    assert vm.page == "lighting" and _shown(window)


def test_it_is_off_while_the_tabs_are(session):  # noqa: F811
    window, vm, *_ = session
    vm.navigate("settings")
    window._nav_buttons["overview"].setEnabled(False)
    window._home_button.setEnabled(False)
    _ctrl_1(window).activated.emit()
    assert vm.page == "settings"     # Ctrl/⌘+1 waits too
    window.render(vm.model)          # nothing holds the tabs: both come back
    assert window._nav_buttons["overview"].isEnabled() and window._home_button.isEnabled()


def test_it_stays_on_top_of_a_page_built_after_it(session, qtbot):  # noqa: F811
    window, vm, *_ = session
    vm.navigate("prompts")
    qtbot.wait(20)
    siblings = [child for child in window._page_area.children() if isinstance(child, QWidget)]
    assert siblings[-1] is window._home_button or all(
        not child.isVisible() for child in siblings[siblings.index(window._home_button) + 1:]
        if child.objectName() not in {"saveBanner"})


# -- the keyboard --------------------------------------------------------------------

def test_ctrl_1_goes_home_from_all_screens_and_from_other_pages(session):  # noqa: F811
    window, vm, *_ = session
    window._mode_show_overview(True)
    _ctrl_1(window).activated.emit()          # did nothing here before
    assert not window._mode_overview_open and _hidden(window)
    vm.navigate("prompts")
    _ctrl_1(window).activated.emit()
    assert vm.page == "overview" and _hidden(window)


def test_tab_reaches_it_and_space_or_return_presses_it(session, qtbot):  # noqa: F811
    window, vm, *_ = session
    button = window._home_button
    assert button.focusPolicy() == Qt.FocusPolicy.NoFocus      # hidden: Tab skips it
    for press in (Qt.Key.Key_Space, Qt.Key.Key_Return):
        vm.navigate("settings")
        assert button.focusPolicy() == Qt.FocusPolicy.StrongFocus
        window.activateWindow()
        button.setFocus(Qt.FocusReason.TabFocusReason)
        qtbot.waitUntil(button.hasFocus, timeout=1000)
        qtbot.keyClick(button, press)
        qtbot.waitUntil(lambda: vm.page == "overview", timeout=1000)   # Return: animateClick
        assert _hidden(window)
        # The focus stays in the navigation, on Mode, instead of falling out of the window.
        assert window._nav_buttons["overview"].hasFocus()


# -- how it looks --------------------------------------------------------------------

def _render(widget) -> QImage:
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    widget.render(image, QPoint(0, 0), renderFlags=QWidget.RenderFlag.DrawChildren)
    return image


def _close(colour: QColor, expected: str, slack: int = 40) -> bool:
    target = QColor(expected)
    return all(abs(a - b) <= slack for a, b in zip(colour.getRgb()[:3], target.getRgb()[:3]))


def test_only_an_icon_no_words_and_no_hover_box(session):  # noqa: F811
    window, *_ = session
    button = window._home_button
    assert button.text() == "" and button.toolTip() == ""
    assert button.accessibleName() == "回到首页"
    window._language_manager.set_language("en_US")
    assert button.accessibleName() == "Back to Home"


def test_grey_house_on_glass_and_the_032_orange_ring(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    button = HomeButton(host)
    host.show()
    button.set_shown(True, animate=False)
    centre = button.rest_centre()
    assert button.icon_colour() == QColor(tokens.TEXT_SECONDARY)
    image = _render(button)
    assert _close(image.pixelColor(centre.x() - 8, centre.y()), tokens.TEXT_SECONDARY)   # the disc's edge
    glass = QColor(*tokens.SHELL_CAPSULE_FILL)
    assert image.pixelColor(centre.x() - 15, centre.y()).alpha() == glass.alpha()      # glass, no fill
    button.setFocus()
    qtbot.waitUntil(button.hasFocus, timeout=1000)
    image = _render(button)
    left = centre.x() - DIAMETER // 2
    ring = [image.pixelColor(x, centre.y()) for x in range(left, left + 4)]
    assert any(_close(c, tokens.ACCENT_FOCUS) for c in ring if c.alpha() > 100)
    button.setEnabled(False)
    assert button.icon_colour().alphaF() < 0.6                      # faint while the tabs are off


def test_pressing_shows_the_rails_selected_look_and_springs_back(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    button = HomeButton(host)
    host.show()
    button.set_shown(True, animate=False)
    button.setDown(True)
    button.pressed.emit()
    assert abs(button.scale() - 0.96) < 1e-6
    assert button.icon_colour() == QColor(tokens.SURFACE_BASE)      # dark house
    centre = button.rest_centre()
    assert _close(_render(button).pixelColor(centre.x() - 13, centre.y()), tokens.TEXT_PRIMARY, slack=12)
    button.setDown(False)
    button.released.emit()
    qtbot.waitUntil(lambda: abs(button.scale() - 1.0) < 1e-6, timeout=1000)


def test_it_comes_in_from_the_left_and_fades_out_quickly(session, qtbot):  # noqa: F811
    window, vm, *_ = session
    button = window._home_button
    vm.navigate("settings")
    if button.progress() == 1.0:
        return   # reduce motion: nothing to watch
    assert button.circle_rect().left() < button.rest_centre().x() - DIAMETER // 2
    qtbot.waitUntil(lambda: button.progress() == 1.0, timeout=tokens.MOTION_MEDIUM_MS * 4)
    vm.navigate("overview")
    qtbot.waitUntil(button.isHidden, timeout=tokens.MOTION_INSTANT_MS * 6)
