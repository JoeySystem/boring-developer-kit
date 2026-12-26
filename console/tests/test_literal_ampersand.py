"""English titles with "&" must show the "&" (: "Power-on & controls" lost it).

Buttons, menu items and group titles treat a lone "&" as a keyboard shortcut
marker and hide it; plain labels show it as typed.
"""

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QGroupBox, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from test_session_recovery import session  # noqa: F401 - fixture

from controller_config.i18n import (
    ENGLISH,
    SIMPLIFIED_CHINESE,
    LanguageManager,
    literal_ampersands,
    set_translatable_text,
)


def _manager(qapp, tmp_path, language=ENGLISH):
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    return LanguageManager(qapp, settings=settings, initial_language=language, persist=False)


def test_lone_ampersands_are_doubled_and_doubled_ones_kept():
    assert literal_ampersands("Power-on & controls") == "Power-on && controls"
    assert literal_ampersands("A && B") == "A && B"
    assert literal_ampersands("Lighting, Haptics & Display") == "Lighting, Haptics && Display"
    assert literal_ampersands("设置") == "设置"


def test_translated_button_shows_the_ampersand_and_a_label_shows_it_once(qapp, qtbot, tmp_path):
    manager = _manager(qapp, tmp_path)
    host = QWidget()
    layout = QVBoxLayout(host)
    button = QPushButton("开机与操作说明")
    label = QLabel("开机与操作说明")
    group = QGroupBox("设备与连接")
    layout.addWidget(button)
    layout.addWidget(label)
    layout.addWidget(group)
    qtbot.addWidget(host)

    manager.retranslate_widget_tree(host)
    assert button.text() == "Power-on && controls"
    assert label.text() == "Power-on & controls"
    assert group.title() == "Device && connection"

    # Unchanged on a second pass, and back to Chinese cleanly.
    manager.retranslate_widget_tree(host)
    assert button.text() == "Power-on && controls"
    manager.set_language(SIMPLIFIED_CHINESE)
    manager.retranslate_widget_tree(host)
    assert button.text() == "开机与操作说明"
    assert label.text() == "开机与操作说明"


def test_button_created_with_english_text_is_fixed_when_shown(qapp, qtbot, tmp_path):
    # The no-device page builds this button from an already translated string.
    manager = _manager(qapp, tmp_path)
    button = QPushButton(manager.translate("开机与操作说明"))
    qtbot.addWidget(button)
    button.show()
    qtbot.waitUntil(lambda: button.text() == "Power-on && controls")


def test_set_translatable_text_and_menu_items(qapp, qtbot, tmp_path):
    manager = _manager(qapp, tmp_path)
    button = QPushButton()
    label = QLabel()
    set_translatable_text(button, "灯光与反馈")
    set_translatable_text(label, "灯光与反馈")
    assert button.text() == "Lighting && Feedback"
    assert label.text() == "Lighting & Feedback"

    menu = QMenu()
    action = QAction("配置导入与导出", menu)
    menu.addAction(action)
    qtbot.addWidget(menu)
    manager.retranslate_widget_tree(menu)
    assert action.text() == "Import && Export"


def test_no_device_page_guide_button_in_english(session, qtbot):
    window, *_ = session
    window._language_manager.set_language(ENGLISH)
    button = window._onboarding_home_button(text_entry=True)
    button.setParent(window)
    button.show()
    qtbot.waitUntil(lambda: button.text() == "Power-on && controls")
