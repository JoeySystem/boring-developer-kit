"""默认方案, BORING 模式 and no Doubao card.

The factory screen shows as "默认方案": the one for this computer, or the one the
device is using; the other is kept out of sight and does not count toward the 6.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from controller_config import profile_labels as labels
from controller_config.key8_voice_prompt import FACTORY_PROFILES
from controller_config.protocol.framing import canonical_json_bytes
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.views.mode_page import ModeStage
from test_session_recovery import session  # noqa: F401

FIRMWARE_DEFAULT = (Path(__file__).resolve().parents[2] / "firmware" / "components" / "config_store"
                    / "default_config_matrix12_power_v2.json")


def _factory_profiles() -> list[dict]:
    return copy.deepcopy(json.loads(FIRMWARE_DEFAULT.read_text(encoding="utf-8"))["profiles"])


# -- the rules, without widgets ---------------------------------------------------------

def test_the_factory_names_are_the_key8_banners_and_the_firmwares():
    assert set(labels.FACTORY_DISPLAY_NAMES) == set(FACTORY_PROFILES)
    assert [p["name"] for p in _factory_profiles()] == list(FACTORY_PROFILES)


def test_both_factory_screens_read_default_profile_and_every_card_only_its_mode():
    mac, windows = _factory_profiles()
    assert labels.profile_display_name(mac) == labels.profile_display_name(windows) == "默认方案"
    assert labels.screen_tags(mac) == "BORING 模式"          # no 出厂自带, no Doubao tag
    assert labels.screen_tags({**mac, "name": "我的 Mac"}) == "BORING 模式"
    assert labels.screen_tags(None) == "Codex 模式"


def test_a_renamed_factory_screen_is_the_users_own():
    mac, _windows = _factory_profiles()
    renamed = {**mac, "name": "我的 Mac"}
    assert labels.profile_display_name(renamed) == "我的 Mac"
    assert not labels.is_factory_profile(renamed)


class _Draft:
    def __init__(self, *names):
        self.profiles = [{"id": index, "name": name} for index, name in enumerate(names)]


@pytest.mark.parametrize("platform, active, shown", [
    ("darwin", None, 0), ("win32", None, 1),       # the DMG shows macOS, the exe Windows
    ("darwin", 1, 1), ("win32", 0, 0),             # ... unless the device uses the other
    ("darwin", 2, 0),                              # a screen of the user's own: this computer's
])
def test_one_default_profile_shows(platform, active, shown):
    draft = _Draft("Codex macOS", "Codex Windows", "我的方案")
    assert labels.shown_default_id(draft, platform, active) == shown
    assert labels.hidden_default_ids(draft, platform, active) == {1 - shown}


def test_with_one_factory_screen_left_it_shows_on_either_computer():
    draft = _Draft("我的方案", "Codex Windows")
    assert labels.shown_default_id(draft, "darwin") == 1
    assert labels.hidden_default_ids(draft, "darwin") == set()


# -- 全部方案 and the Mode page ----------------------------------------------------------

def _snapshot(contract, profiles: list[dict]):
    snapshot = _power_v2_snapshot(contract, read_only=False)
    config = copy.deepcopy(snapshot.config)
    config["profiles"] = profiles
    config["active_profile"] = profiles[0]["id"]
    digest = hashlib.sha256(canonical_json_bytes(config)).hexdigest()
    generation = snapshot.config_result["generation"] + 1
    return replace(
        snapshot,
        config_result={**snapshot.config_result, "config": config, "digest": digest, "generation": generation},
        hello_config={**snapshot.hello_config, "digest": digest},
        status={**snapshot.status, "operating_mode": "normal", "active": {"generation": generation, "digest": digest}},
    )


def _open(window, vm, gateway, snapshot):
    gateway.snapshot_ready.emit(snapshot)
    window._select_configuration_mode("normal")
    vm.navigate("overview")
    window._mode_show_overview(True)
    stage = next(s for s in window._content.findChildren(ModeStage) if s.isVisible())
    return stage


def _names(overview):
    from PySide6.QtWidgets import QLabel
    return [card.findChild(QLabel, "modeOverviewName").text() for card in overview.cards]


def test_a_new_device_shows_one_default_profile_and_no_doubao_card(session, contract, qtbot):  # noqa: F811
    window, vm, gateway, *_ = session
    stage = _open(window, vm, gateway, _snapshot(contract, _factory_profiles()))
    overview = stage.overview
    assert _names(overview)[:2] == ["默认方案", "Codex 模式"]
    tags = [card.screen.tags for card in overview.cards if card.screen is not None]
    assert tags == ["BORING 模式", ""]
    assert not [card for card in overview.cards if card.objectName() == "modeOverviewDoubao"]
    own = labels.host_factory_name(sys.platform)
    assert overview.cards[0].screen.key == ("normal", next(p["id"] for p in vm.draft.profiles if p["name"] == own))
    # The device keeps its own names; only the Console shows the plain one.
    assert [p["name"] for p in vm.draft.profiles] == list(FACTORY_PROFILES)
    window._mode_show_overview(False)
    window.render(vm.model)
    bar = next(s for s in window._content.findChildren(ModeStage) if s.isVisible()).bar
    assert bar.state().profile_name == "默认方案"


def test_the_device_using_the_other_computers_set_shows_that_one(session, contract):  # noqa: F811
    window, vm, gateway, *_ = session
    profiles = _factory_profiles()
    other = next(p for p in profiles if p["name"] != labels.host_factory_name(sys.platform))
    snapshot = _snapshot(contract, profiles)
    config = copy.deepcopy(snapshot.config)
    config["active_profile"] = other["id"]
    snapshot = replace(snapshot, config_result={**snapshot.config_result, "config": config})
    stage = _open(window, vm, gateway, snapshot)
    cards = [c for c in stage.overview.cards if c.screen is not None and not c.screen.codex]
    assert [c.screen.key for c in cards] == [("normal", other["id"])]


def _menu(window, monkeypatch, key, *, choose: str = ""):
    """The screen's ··· menu: {objectName: (text, enabled)}; `choose` triggers that one."""
    from controller_config.views.ui.menu import Menu
    seen = {}

    def capture(menu, *_args):
        seen.update({a.objectName(): (a.text(), a.isEnabled()) for a in menu.actions() if a.objectName()})
        chosen = next((a for a in menu.actions() if a.objectName() == choose), None)
        if chosen is not None:
            chosen.trigger()

    monkeypatch.setattr(Menu, "exec", capture)
    from PySide6.QtWidgets import QWidget
    window._mode_screen_menu(key, QWidget())
    return seen


def test_the_default_profiles_menu_switches_to_the_other_computers_keys(session, contract, monkeypatch):  # noqa: F811
    window, vm, gateway, *_ = session
    stage = _open(window, vm, gateway, _snapshot(contract, _factory_profiles()))
    key = stage.overview.cards[0].screen.key
    mac = sys.platform == "darwin"
    gateway.commands.clear()
    actions = _menu(window, monkeypatch, key, choose="switchDefaultKeysAction")
    assert actions["switchDefaultKeysAction"] == ("换成 Windows 按键" if mac else "换成 macOS 按键", True)
    sent = gateway.commands[-1]
    assert (sent.name, sent.payload) == ("SET_PLATFORM", {"platform": "windows_linux" if mac else "macos"})
    assert vm.default_keys_switching
    gateway.command_completed.emit("SET_PLATFORM", {"command": "SET_PLATFORM", "result": {"state": "ACTIVE"}})
    assert not vm.default_keys_switching


def test_a_screen_of_the_users_own_has_no_switch(session, contract, monkeypatch):  # noqa: F811
    window, vm, gateway, *_ = session
    mac, windows = _factory_profiles()
    mac["name"] = "我的方案"
    stage = _open(window, vm, gateway, _snapshot(contract, [mac, windows]))
    key = next(c.screen.key for c in stage.overview.cards if c.screen is not None and c.screen.name == "我的方案")
    assert "switchDefaultKeysAction" not in _menu(window, monkeypatch, key)


@pytest.mark.parametrize("language, normal, codex", [
    ("zh_CN", "BORING 模式", "Codex 模式"),
    ("en_US", "BORING mode", "Codex mode"),
    ("ja_JP", "BORING モード", "Codex モード"),
])
def test_card_mode_line_is_translated(qapp, language, normal, codex):
    #：改名「BORING 模式」后文字表里只有旧的「普通模式」，英日界面还显示中文。
    previous = qapp.property("boringUiLanguage")
    qapp.setProperty("boringUiLanguage", language)
    try:
        assert labels.screen_tags({"id": 1, "name": "x"}) == normal
        assert labels.screen_tags(None) == codex
    finally:
        qapp.setProperty("boringUiLanguage", previous)
