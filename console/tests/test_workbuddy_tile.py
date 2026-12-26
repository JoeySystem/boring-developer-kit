"""WorkBuddy 状态灯那一格：Mac、Windows 上「AI 状态灯」多一行放它，别的系统不放；
拨开先弹启用说明，点「启用」记下、以后不再弹，点「取消」不记。不碰真实的 ~/.workbuddy。
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMessageBox

import controller_config.views.main_window as main_window_module
from controller_config.views.settings_wall import DoubaoTile, SettingsWall, WorkBuddyTile

from notice_helpers import answer_questions
from test_session_recovery import session  # noqa: F401 - pytest fixture
from test_settings_wall import _current


def _no_real_workbuddy(vm):
    vm.desktop_agents._workbuddy_factory = lambda _parent: None


def test_mac_ai_wall_has_a_third_row_with_workbuddy(session, monkeypatch):  # noqa: F811
    window, vm, _gateway, _snapshot, _store = session
    _no_real_workbuddy(vm)
    monkeypatch.setattr(main_window_module, "workbuddy_supported_here", lambda: True)
    window._select_settings_section("ai")
    wall = _current(window).findChild(SettingsWall)
    tile = _current(window).findChild(WorkBuddyTile)
    assert wall.rows == 3 and tile is not None
    assert _current(window).findChild(DoubaoTile) is not None
    assert tile.state.label.text()   # says 未开启 until switched on


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_ai_wall_has_workbuddy_on_mac_and_windows(session, monkeypatch, platform):  # noqa: F811
    from controller_config.viewmodels.desktop_agents import workbuddy_supported_here
    window, vm, _gateway, _snapshot, _store = session
    _no_real_workbuddy(vm)
    monkeypatch.setattr(main_window_module, "workbuddy_supported_here",
                        lambda: workbuddy_supported_here(platform))
    window._select_settings_section("ai")
    assert _current(window).findChild(SettingsWall).rows == 3
    assert _current(window).findChild(WorkBuddyTile) is not None


def test_other_platforms_keep_two_rows_and_no_workbuddy(session, monkeypatch):  # noqa: F811
    window, vm, _gateway, _snapshot, _store = session
    _no_real_workbuddy(vm)
    monkeypatch.setattr(main_window_module, "workbuddy_supported_here", lambda: False)
    window._select_settings_section("ai")
    assert _current(window).findChild(SettingsWall).rows == 2
    assert _current(window).findChild(WorkBuddyTile) is None


def test_workbuddy_asks_until_the_user_agrees_then_never_again(session, monkeypatch):  # noqa: F811
    window, vm, _gateway, _snapshot, _store = session
    _no_real_workbuddy(vm)
    monkeypatch.setattr(main_window_module, "workbuddy_supported_here", lambda: True)
    link = vm.desktop_agents
    window._select_settings_section("ai")
    tile = _current(window).findChild(WorkBuddyTile)
    asked = []

    def reply(button):
        def answer(_parent, title, text, *_a, **_k):
            asked.append(title)
            return button
        return answer

    answer_questions(monkeypatch, reply(QMessageBox.StandardButton.Cancel))
    tile.enabled.click()
    assert asked == [WorkBuddyTile.CONSENT_TITLE] and link.workbuddy_enabled is False
    assert link.workbuddy_needs_consent() and not tile.enabled.isChecked()

    answer_questions(monkeypatch, reply(QMessageBox.StandardButton.Yes))
    tile.enabled.click()
    assert len(asked) == 2 and link.workbuddy_enabled is True
    assert not link.workbuddy_needs_consent()
    assert link.needs_consent()          # Doubao's own answer is untouched

    tile.enabled.click()                 # off: no question
    answer_questions(monkeypatch, lambda *_a, **_k: pytest.fail("点过启用不该再弹"))
    tile.enabled.click()
    assert link.workbuddy_enabled is True and len(asked) == 2


@pytest.mark.parametrize("language", ["zh_CN", "en_US", "ja_JP"])
def test_lamps_note_is_never_cut_with_three_rows_at_the_smallest_window(session, monkeypatch, qtbot, language):  # noqa: F811
    """第三行把格子挤到 MIN_UNIT，日文说明要 4 行，
    上下被截。 不滚动，所以放不下时图例和说明降一档字号、间距收紧；中英文照旧 12 号。"""
    from controller_config.style import tokens
    from controller_config.views.settings_wall import LampsTile

    window, vm, _gateway, _snapshot, _store = session
    _no_real_workbuddy(vm)
    monkeypatch.setattr(main_window_module, "workbuddy_supported_here", lambda: True)
    window._language_manager.set_language(language)
    window.resize(960, 640)
    window._select_settings_section("ai")
    qtbot.wait(300)
    tile = _current(window).findChild(LampsTile)
    note, legend = tile.note, tile.legend
    assert note.height() >= note.heightForWidth(note.width())
    assert legend.height() >= legend.heightForWidth(legend.width())
    assert note.geometry().top() >= legend.geometry().bottom()
    assert note.geometry().bottom() < tile.height() - tile.box.contentsMargins().bottom() + 1
    expected = tokens.FONT_MICRO if language == "ja_JP" else tokens.FONT_CAPTION
    assert note.font().pixelSize() == expected
