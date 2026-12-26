"""Borders are opaque, so capsules and cards have no bright dots.

Qt paints a rounded QSS border as separate arcs and straight pieces that share
their end pixels; a translucent colour comes out brighter there.
"""
from __future__ import annotations

import re

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QPushButton

from controller_config.style import tokens
from controller_config.style.tokens import mix_over, solid_borders

TRANSLUCENT_BORDER = re.compile(r"border[a-z-]*\s*:[^;}]*rgba\(")


def test_mix_over_matches_painting_the_colour_on_the_surface():
    assert mix_over((239, 234, 224, 71), (30, 29, 26)) == "#585651"
    assert mix_over((255, 255, 255, 255), (0, 0, 0)) == "#FFFFFF"
    assert mix_over((255, 255, 255, 0), (12, 34, 56)) == "#0C2238"


def test_solid_borders_uses_the_rules_own_background_then_the_selectors_then_the_card():
    qss = solid_borders(
        "QPushButton { background: #2B2A27; border: 1px solid rgba(239,234,224,26); }"
        "QPushButton:hover { border-color: rgba(239,234,224,52); }"
        "QLabel { background: transparent; border: 1px solid rgba(239,234,224,71); }"
    )
    assert "rgba" not in qss
    assert "border: 1px solid #3F3E3A" in qss            # over its own #2B2A27
    assert "border-color: #53514D" in qss                # :hover, over QPushButton's #2B2A27
    assert f"border: 1px solid {mix_over((239, 234, 224, 71), (0x1E, 0x1D, 0x1A))}" in qss  # over a card


def _sheets():
    from controller_config.appearance import TOGGLE_STYLE
    from controller_config.style.sheets import PROMPT_PAGE_STYLE, application_stylesheet
    from controller_config.views.ai_setup import CHOICE_STYLE
    from controller_config.views.device_silhouette import DEVICE_SILHOUETTE_STYLE
    from controller_config.views.settings_wall import WALL_STYLE
    from controller_config.onboarding.dialog import STYLE as ONBOARDING_STYLE
    return {
        "application": application_stylesheet(), "wall": WALL_STYLE, "silhouette": DEVICE_SILHOUETTE_STYLE,
        "toggle": TOGGLE_STYLE, "prompt page": PROMPT_PAGE_STYLE, "AI setup": CHOICE_STYLE,
        "onboarding": ONBOARDING_STYLE,
    }


@pytest.mark.parametrize("name", list(_sheets()))
def test_no_sheet_sets_a_translucent_border(name):
    assert TRANSLUCENT_BORDER.findall(_sheets()[name]) == []


def test_a_rounded_button_border_has_no_bright_seam(qapp):
    # A capsule like 恢复出厂设置, drawn at Retina scale: the outline's brightest
    # pixel is no brighter than the straight top edge.
    button = QPushButton()
    button.setFixedSize(160, 40)
    button.setStyleSheet(solid_borders(
        f"QPushButton {{ background: transparent; border: 1px solid {tokens.BORDER_STRONG};"
        " border-radius: 20px; }"))
    image = QImage(320, 80, QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(2)
    image.fill(QColor(tokens.SURFACE_CARD))
    button.render(image)
    straight = QColor(image.pixel(160, 0)).red()
    outline = max(QColor(image.pixel(x, y)).red() for y in range(80) for x in list(range(0, 50)) + list(range(270, 320)))
    assert outline <= straight + 2
