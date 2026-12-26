"""Every Console pop-up menu is the rounded Menu.

Qt's own QMenu is a square black block; views/ui/menu.py draws the agreed card.
Only the system menu of the menu bar / tray (background_helper.py) keeps Qt's.
"""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from controller_config.style import tokens
from controller_config.views.ui.menu import DANGER_PROPERTY, Menu

from test_ble_connections import panel  # noqa: F401 - fixture

VIEWS = Path(__file__).resolve().parents[1] / "src" / "controller_config"


def test_no_view_builds_a_plain_qt_menu():
    plain = []
    for path in VIEWS.rglob("*.py"):
        if path.name in {"background_helper.py", "menu.py"}:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\bQMenu\(", line):
                plain.append(f"{path.relative_to(VIEWS)}:{number}")
    assert plain == []


def test_the_bluetooth_more_menu_is_rounded_and_forget_is_a_danger_item(panel, monkeypatch):  # noqa: F811
    from controller_config.views import ble_connections

    dialog, *_rest = panel
    shown = []

    class RecordingMenu(Menu):   # PySide6 ignores exec patched on the class itself
        def exec(self, *_args):
            shown.append(self)

    monkeypatch.setattr(ble_connections, "Menu", RecordingMenu)
    slot = next(iter(dialog._rows))
    dialog._show_more(slot)
    assert len(shown) == 1
    texts = {action.text(): action for action in shown[0].actions() if not action.isSeparator()}
    assert not texts["备注名称…"].property(DANGER_PROPERTY)
    assert texts["忘记此电脑…"].property(DANGER_PROPERTY) is True


def test_the_rounded_menu_keeps_keyboard_use_and_puts_its_card_at_the_point(qtbot):
    menu = Menu()
    picked = []
    menu.addAction("第一项", lambda: picked.append(1))
    menu.addAction("第二项", lambda: picked.append(2))
    sub = menu.addMenu("更多")
    sub.addAction("子菜单项", lambda: picked.append(3))
    assert isinstance(sub, Menu)
    point = QPoint(200, 160)
    menu.popup(point)
    qtbot.waitUntil(menu.isVisible)
    card = menu.mapToGlobal(menu.card_rect().topLeft())
    assert abs(card.x() - point.x()) <= 1 and abs(card.y() - point.y()) <= 1
    QTest.keyClick(menu, Qt.Key.Key_Down)
    QTest.keyClick(menu, Qt.Key.Key_Down)
    QTest.keyClick(menu, Qt.Key.Key_Return)
    assert picked == [2]
    menu.popup(point)
    qtbot.waitUntil(menu.isVisible)
    QTest.keyClick(menu, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not menu.isVisible())
    assert tokens.MENU_SHADOW_LEFT > 0   # the card sits inside a shadow margin
