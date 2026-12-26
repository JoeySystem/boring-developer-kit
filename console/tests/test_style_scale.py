"""Guard: card backgrounds, font sizes, font weights and big-block corners stay on the scale.

the designer settled these for the whole Console in the 全界面刻度 answers (单
design ticket, design decision, both batches "都按推荐"):

- one card background #1E1D1A (like a wall tile); a dialog is one step brighter,
  #232220; #1C1B19 is only the window; #242320 / #211F1A are no card background;
- nine font sizes 11·12·13·14·15·16·18·22·28 and three weights 400 / 500 / 600;
- a card's corners are 20 like a tile, the window and a dialog 25, a block inside
  a card or dialog 16 (the Prompt direction cells keep their own).

The values live in style/tokens.py. A value off the scale fails here: change it to
the nearest step, or ask the designer before adding a step. Device renderings
(device_silhouette.py, boring_mist_3d.py) are being redrawn and are left out, as in
test_style_literals.py; so is the connection terminal's monospace point size.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from controller_config.style import tokens

ROOT = Path(__file__).resolve().parents[1] / "src" / "controller_config"
SCALE = (11, 12, 13, 14, 15, 16, 18, 22, 28)
WEIGHTS = (400, 500, 600)
EXEMPT = {"views/device_silhouette.py", "views/boring_mist_3d.py"}
NUMBER = r"(\d+(?:\.\d+)?)"


def _ui_files() -> list[str]:
    files = [*ROOT.glob("views/*.py"), *ROOT.glob("views/ui/*.py"), *ROOT.glob("views/pages/*.py"),
             *ROOT.glob("onboarding/*.py"), *ROOT.glob("style/*.py"),
             ROOT / "appearance.py", ROOT / "background_helper.py"]
    return sorted(name for name in (path.relative_to(ROOT).as_posix() for path in files) if name not in EXEMPT)


def _stylesheets() -> dict[str, str]:
    """Every stylesheet built from the tokens (the device silhouette rules left out)."""
    from controller_config.appearance import V4_STYLE
    from controller_config.onboarding.dialog import STYLE as ONBOARDING_STYLE
    from controller_config.style.sheets import COMPONENT_STYLE, LEGACY_STYLE, PROMPT_PAGE_STYLE
    from controller_config.views.ai_setup import CHOICE_STYLE
    from controller_config.views.settings_wall import WALL_STYLE
    return {
        "LEGACY_STYLE": LEGACY_STYLE, "V4_STYLE": V4_STYLE, "COMPONENT_STYLE": COMPONENT_STYLE,
        "PROMPT_PAGE_STYLE": PROMPT_PAGE_STYLE, "WALL_STYLE": WALL_STYLE,
        "onboarding STYLE": ONBOARDING_STYLE, "ai_setup CHOICE_STYLE": CHOICE_STYLE,
    }


def _rules(sheet: str) -> list[tuple[str, str, str]]:
    """(selector, property, value) for every declaration, in order."""
    sheet = re.sub(r"/\*.*?\*/", "", sheet, flags=re.S)
    rows = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", sheet):
        for declaration in body.split(";"):
            if ":" not in declaration:
                continue
            prop, value = (part.strip() for part in declaration.split(":", 1))
            for selector in selectors.split(","):
                rows.append((" ".join(selector.split()), prop, " ".join(value.split())))
    return rows


# -- tokens -------------------------------------------------------------------

def test_scale_tokens_are_the_agreed_values() -> None:
    assert tokens.FONT_SCALE == SCALE
    assert tokens.FONT_WEIGHTS == WEIGHTS
    assert (tokens.SURFACE_CARD, tokens.DIALOG_SURFACE, tokens.SURFACE_BASE) == ("#1E1D1A", "#232220", "#1C1B19")
    assert tokens.WALL_TILE == tokens.SURFACE_CARD
    assert (tokens.RADIUS_CARD, tokens.RADIUS_WINDOW, tokens.RADIUS_DIALOG, tokens.RADIUS_BLOCK) == (20, 25, 25, 16)


def test_every_font_size_token_is_on_the_scale() -> None:
    sizes = {name: value for name, value in vars(tokens).items()
             if (name.startswith("FONT_") or name.startswith("MENUBAR_FONT_") or name.startswith("PROGRESS_RING_NUMBER_"))
             and isinstance(value, (int, float)) and not isinstance(value, bool)}
    assert sizes, "no font size tokens found"
    off = {name: value for name, value in sizes.items() if value not in SCALE}
    assert not off, f"这些字号变量不在 9 级里：{off}"


def test_small_blocks_and_cards_use_the_block_and_card_radius() -> None:
    from controller_config.appearance import V4_RADIUS
    from controller_config.views import settings_wall
    for name in ("RADIUS_LIST_ROW", "RADIUS_NOTICE", "LANGUAGE_KEY_RADIUS", "RADIUS_DIAGNOSTICS_LOG"):
        assert getattr(tokens, name) == tokens.RADIUS_BLOCK, name
    assert V4_RADIUS == settings_wall.RADIUS == tokens.RADIUS_CARD


# -- built stylesheets ----------------------------------------------------------

@pytest.mark.parametrize("name", list(_stylesheets()))
def test_stylesheet_sizes_and_weights_are_on_the_scale(name: str) -> None:
    rows = _rules(_stylesheets()[name])
    sizes = {(selector, value) for selector, prop, value in rows
             if prop == "font-size" and float(value.removesuffix("px")) not in SCALE}
    weights = {(selector, value) for selector, prop, value in rows
               if prop == "font-weight" and (not value.isdigit() or int(value) not in WEIGHTS)}
    assert not sizes, f"{name} 里有不在 9 级里的字号：{sorted(sizes)}"
    assert not weights, f"{name} 里有 400／500／600 以外的字重：{sorted(weights)}"


def _is_card(selector: str) -> bool:
    last = selector.split()[-1]
    return (re.search(r"QFrame#(card|mappingEditorCard)\b", last) is not None
            or "[cardRole" in last or "[v4Role" in last)


@pytest.mark.parametrize("name", list(_stylesheets()))
def test_cards_have_the_one_card_background_and_corners(name: str) -> None:
    rows = [row for row in _rules(_stylesheets()[name]) if _is_card(row[0])]
    backgrounds = {(selector, value) for selector, prop, value in rows
                   if prop in {"background", "background-color"} and value not in {tokens.SURFACE_CARD, "transparent"}}
    corners = {(selector, value) for selector, prop, value in rows
               if prop == "border-radius" and value != f"{tokens.RADIUS_CARD}px"}
    assert not backgrounds, f"{name} 里卡片底色不是 {tokens.SURFACE_CARD}：{sorted(backgrounds)}"
    assert not corners, f"{name} 里卡片圆角不是 {tokens.RADIUS_CARD}：{sorted(corners)}"


def test_window_frame_keeps_the_window_corners() -> None:
    rows = _rules(_stylesheets()["V4_STYLE"])
    assert ("QFrame#consoleFrame", "border-radius", f"{tokens.RADIUS_WINDOW}px") in rows


# -- source ---------------------------------------------------------------------

SOURCE_SIZE_PATTERNS = (
    re.compile(r"font-size:\s*" + NUMBER + r"px"),                 # a literal in a stylesheet
    re.compile(r"font-size:\s*\{px\(\s*" + NUMBER),                 # Mode page: base size before scaling
    re.compile(r"setPixelSize\(\s*" + NUMBER + r"\s*\)"),
    re.compile(r"\b_(?:demo_)?font\(\s*(?:self,\s*)?" + NUMBER + r"\b"),  # painted text helpers
)
MODE_PAINTED_SIZE = re.compile(r"(?<![\w.])size\s*=\s*" + NUMBER + r"(?:\s+if\s[^,\n]+?\selse\s+" + NUMBER + r")?")


@pytest.mark.parametrize("relative", _ui_files())
def test_source_font_sizes_are_on_the_scale(relative: str) -> None:
    text = (ROOT / relative).read_text(encoding="utf-8")
    off = []
    for pattern in SOURCE_SIZE_PATTERNS:
        off += [match.group(0) for match in pattern.finditer(text) if float(match.group(1)) not in SCALE]
    if relative == "views/mode_page.py":
        for line in text.splitlines():
            if "StatusIcon(" in line or "CHECK_SIZE" in line:
                continue
            for match in MODE_PAINTED_SIZE.finditer(line):
                off += [match.group(0) for value in match.groups() if value and float(value) not in SCALE]
    assert not off, f"{relative} 里有不在 9 级里的字号：{off}"


@pytest.mark.parametrize("relative", _ui_files())
def test_source_font_weights_are_400_500_600(relative: str) -> None:
    text = (ROOT / relative).read_text(encoding="utf-8")
    off = [match.group(0) for match in re.finditer(r"font-weight:\s*(\w+)", text)
           if not match.group(1).isdigit() or int(match.group(1)) not in WEIGHTS]
    off += re.findall(r"Weight\.(?:Bold|ExtraBold|Black|Light|ExtraLight|Thin)\b|setBold\(", text)
    assert not off, f"{relative} 里有 400／500／600 以外的字重：{off}"


def test_no_retired_card_backgrounds_in_ui_code() -> None:
    """#242320 and #211F1A are menus at most, never a card; #221F1B (old focus card) is gone."""
    retired = re.compile(r"#(?:221F1B|211F1A)\b", re.I)
    found = {relative: retired.findall((ROOT / relative).read_text(encoding="utf-8")) for relative in _ui_files()}
    found = {relative: hits for relative, hits in found.items() if hits}
    assert not found, f"已经不用的卡片底色又出现了：{found}"
