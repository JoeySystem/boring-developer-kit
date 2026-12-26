""" (0.3.0 on Windows): old and new firmware were both "0.3.0-alpha.1"; Console
names every firmware build with its date, written year-month-day:
"0.3.0-alpha.1 · 2026-11-23"."""
from dataclasses import replace

import pytest
from PySide6.QtWidgets import QLabel

from controller_config.firmware_release import (
    RemoteFirmwareCheck, RemoteFirmwareRelease, RemoteFirmwareState, firmware_version_label,
)
from controller_config.i18n import translate_ui_text
from test_session_recovery import session  # noqa: F401


def test_label_keeps_the_date_part_and_drops_the_commit():
    assert firmware_version_label("0.3.0-alpha.1", "20261123.01-g1a2b3c4") == "0.3.0-alpha.1 · 2026-11-23"
    assert firmware_version_label("0.3.0-alpha.1", "20261123.01-g1a2b3c4-dirty") == "0.3.0-alpha.1 · 2026-11-23"
    assert firmware_version_label("0.3.0-alpha.1", "20261123.01") == "0.3.0-alpha.1 · 2026-11-23"
    assert firmware_version_label("0.3.0-alpha.1", "20261123") == "0.3.0-alpha.1 · 2026-11-23"
    assert firmware_version_label("0.3.0-alpha.1", "") == "0.3.0-alpha.1"
    assert firmware_version_label("0.3.0-alpha.1", None) == "0.3.0-alpha.1"
    assert firmware_version_label(None, "20261123.01") == "—"


def test_second_build_of_a_day_is_told_apart_and_odd_ids_stay_as_they_are():
    assert firmware_version_label("0.3.0-alpha.1", "20261123.02-gfeed") == "0.3.0-alpha.1 · 2026-11-23 #2"
    assert firmware_version_label("0.3.0-alpha.1", "custom-dev-001") == "0.3.0-alpha.1 · custom-dev-001"


def _release(build_id="20261123.01-gfeed"):
    return RemoteFirmwareRelease(dict(version="0.3.0-alpha.1", build_id=build_id, size=1024, channel="stable"),
                                 "https://example.test/manifest.json", "https://example.test/fw.bin")


@pytest.mark.parametrize("language", ["zh_CN", "en_US", "ja_JP"])
def test_settings_and_firmware_pages_name_both_builds_with_their_dates(session, qtbot, language):  # noqa: F811
    window, vm, gateway, snapshot, _ = session
    window._language_manager.set_language(language)
    try:
        gateway.snapshot_ready.emit(replace(snapshot, versions={
            **snapshot.versions, "firmware": "0.3.0-alpha.1", "build_id": "20261113.01-gabc"}))
        release = _release()
        vm._set_remote_firmware(RemoteFirmwareCheck(
            state=RemoteFirmwareState.AVAILABLE, release=release,
            message="发现发布版本 0.3.0-alpha.1 · 2026-11-23，可由你决定是否下载"))
        window._select_settings_section("updates")
        window.show()
        overview = window.findChild(QLabel, "firmwareOverviewVersion")
        assert overview.text() == "0.3.0-alpha.1 · 2026-11-13"
        message = window.findChild(QLabel, "firmwareOverviewMessage").text()
        assert "0.3.0-alpha.1 · 2026-11-23" in message
        assert message == translate_ui_text("发现发布版本 0.3.0-alpha.1 · 2026-11-23，可由你决定是否下载")
        vm.navigate("firmware")
        assert window.findChild(QLabel, "firmwareCurrentVersion").text() == "0.3.0-alpha.1 · 2026-11-13"
        assert "0.3.0-alpha.1 · 2026-11-23" in window.findChild(QLabel, "remoteFirmwareReleaseSummary").text()
    finally:
        window._language_manager.set_language("zh_CN")


@pytest.mark.parametrize(("source", "en", "ja"), [
    ("发现发布版本 {v}，可由你决定是否下载", "Version {v} Available to Download", "バージョン {v} を取得できます"),
    ("正在下载发布版本 {v}", "Downloading {v}", "{v} を取得中"),
])
def test_online_firmware_messages_keep_the_whole_label_in_english_and_japanese(
        session, source, en, ja):  # noqa: F811
    window, *_ = session
    label = firmware_version_label("0.3.0-alpha.1", "20261123.01-gfeed")
    try:
        for language, expected in (("en_US", en), ("ja_JP", ja)):
            window._language_manager.set_language(language)
            assert translate_ui_text(source.format(v=label)) == expected.format(v=label)
    finally:
        window._language_manager.set_language("zh_CN")
