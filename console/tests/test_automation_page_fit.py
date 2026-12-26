"""高级自定义 → 脚本与扩展：一排按钮一样高，1280×800 下整页不滚动."""
import pytest
from PySide6.QtWidgets import QPushButton

from controller_config.style import tokens
from controller_config.views.actions import ActionsPage
from controller_config.views.automation import AutomationPage
from test_session_recovery import session  # noqa: F401 - pytest fixture


@pytest.mark.parametrize("language", ["zh_CN", "en_US", "ja_JP"])
def test_script_page_fits_1280_by_800_with_even_buttons(session, qtbot, language):
    window, vm, *_ = session
    window._language_manager.set_language(language)
    try:
        window.resize(1280, 800)
        window.show()
        vm.navigate("actions")
        page = window._content.findChild(ActionsPage)
        page.show_developer_lane(0)
        qtbot.wait(100)
        script = page.findChild(AutomationPage)
        assert script.verticalScrollBar().maximum() == 0
        row = [script._save_button, script._trial, script._test, script._stop, script._delete]
        assert {button.height() for button in row if button.isVisible()} == {tokens.CONTROL_HEIGHT}
        visible = [b for b in script.findChildren(QPushButton) if b.isVisible()]
        assert {b.height() for b in visible} == {tokens.CONTROL_HEIGHT}
    finally:
        window._language_manager.set_language("zh_CN")
