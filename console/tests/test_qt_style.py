"""One Qt style and one font list for snapshots, source runs and both installers."""

import pytest
from PySide6.QtWidgets import QStyleFactory

from test_session_recovery import session  # noqa: F401 - fixture

from controller_config.style import qt_style, tokens


def _families() -> list[str]:
    return [name.strip().strip('"') for name in tokens.FONT_FAMILY.split(",")]


def test_console_style_replaces_a_native_style_with_fusion(qapp):
    other = next((key for key in QStyleFactory.keys() if key.lower() != "fusion"), None)
    if other is not None:
        qapp.setStyle(other)
        assert qapp.style().name() != "fusion"
    assert qt_style.apply_console_look(qapp) is True
    assert qapp.style().name() == "fusion"


def test_missing_fusion_keeps_the_current_style(qapp, monkeypatch, caplog):
    before = qapp.style()
    monkeypatch.setattr(QStyleFactory, "create", staticmethod(lambda _name: None))
    assert qt_style.apply_console_look(qapp) is False
    assert qapp.style() is before
    assert "Fusion unavailable" in caplog.text


def test_test_application_uses_the_console_style(qapp):
    assert qapp.style().name() == "fusion"


def test_font_list_falls_back_to_windows_fonts_before_the_generic_family():
    families = _families()
    assert families[:3] == ["HarmonyOS Sans SC", ".AppleSystemUIFont", "PingFang SC"]
    assert families[3:] == ["Microsoft YaHei UI", "Segoe UI", "sans-serif"]


# -- bundled font ------------------------------------------------

import hashlib  # noqa: E402
from importlib.resources import files  # noqa: E402

from PySide6.QtGui import QFont, QFontDatabase, QFontInfo  # noqa: E402

from controller_config.style import fonts  # noqa: E402

# The licence forbids any change to the font: this is the file from Huawei's
# developer site (HarmonyOS Sans.zip, 2026-06), byte for byte.
HARMONYOS_SANS_SC_SHA256 = "8978e05044e7089ad6a9de38c505c8148305607983487435a916d2610700a7ca"


@pytest.mark.skip(reason="社区版不附 HarmonyOS Sans 字体，用系统字体")
def test_bundled_font_is_the_unmodified_file_with_its_licence():
    assets = files("controller_config.assets")
    font = assets.joinpath("fonts/HarmonyOS_Sans_SC.ttf").read_bytes()
    assert hashlib.sha256(font).hexdigest() == HARMONYOS_SANS_SC_SHA256
    licence = fonts.font_license_text()
    assert licence.startswith("License Notice\nCopyright 2021 Huawei Device Co., Ltd.")
    assert "HarmonyOS Sans Fonts License Agreement" in licence
    assert "\x00" not in licence


@pytest.mark.skip(reason="社区版不附 HarmonyOS Sans 字体，用系统字体")
def test_console_look_registers_the_bundled_font(qapp):
    qt_style.apply_console_look(qapp)
    assert "HarmonyOS Sans SC" in fonts.register_console_fonts()
    assert "HarmonyOS Sans SC" in QFontDatabase.families()
    assert {"Regular", "Medium", "SemiBold"} <= set(QFontDatabase.styles("HarmonyOS Sans SC"))


@pytest.mark.skip(reason="社区版不附 HarmonyOS Sans 字体，用系统字体")
def test_console_font_list_resolves_to_harmonyos(qapp):
    font = QFont()
    font.setFamilies(_families())
    assert QFontInfo(font).family() == "HarmonyOS Sans SC"


@pytest.mark.skip(reason="社区版不附 HarmonyOS Sans 字体，用系统字体")
def test_updates_page_names_the_font_and_opens_its_licence(session, notice_log):
    from PySide6.QtWidgets import QLabel, QPushButton

    window, vm, _gateway, _snapshot, _store = session
    window._settings_section = "updates"
    vm.navigate("settings")
    assert window.findChild(QLabel, "consoleFontNotice").text() == "界面字体：HarmonyOS Sans"
    window.findChild(QPushButton, "consoleFontLicense").click()
    assert notice_log[-1][0] == "HarmonyOS Sans 字体许可"
