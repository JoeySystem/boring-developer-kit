"""No new screen when the device has no room for it .

The Console keeps to six screens (CONSOLE_MAX_PROFILES; "上限是16k按6套改吧"), fewer if
the device says so, and every entry that makes a screen first measures the screen it
would make against the device's 16 KB. A device that already holds 7 or 8 keeps them.
The other computer's factory screen is out of sight and does not count:
with both factory screens the device may hold 7, of which the Console shows 6.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from controller_config.drafts import CONFIG_TOO_BIG, CONSOLE_MAX_PROFILES, NO_ROOM_FOR_PROFILE, LocalDraft
from controller_config.protocol.framing import canonical_json_bytes
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.views.mode_page import ModeStage
from test_mode_page import _menu_actions
from test_session_recovery import session  # noqa: F401

FACTORY = json.loads((Path(__file__).resolve().parents[2] / "firmware" / "components" / "config_store"
                      / "default_config_matrix12_power_v2.json").read_text(encoding="utf-8"))


def _config(count: int, *, small: bool = False) -> dict:
    """The factory config with `count` screens (copies of the Mac one past the two).
    `small`: every screen has empty keys, as an old device that holds 8 must (8 factory-
    sized screens are 18.4 KB, more than the device's 16 KB)."""
    config = copy.deepcopy(FACTORY)
    base = config["profiles"][0]
    if small:
        base = {**base, "mappings": [{"control_id": m["control_id"], "short_name": "", "action": {"type": "none"}}
                                     for m in base["mappings"]]}
        config["profiles"] = []
    else:
        config["profiles"] = config["profiles"][:min(count, 2)]
    for profile_id in range(len(config["profiles"]), count):
        profile = copy.deepcopy(base)
        profile["id"], profile["name"] = profile_id, f"Screen {profile_id}"
        config["profiles"].append(profile)
    config["active_profile"] = config["profiles"][0]["id"]
    return config


def _snapshot(contract, count: int, *, small: bool = False):
    snapshot = _power_v2_snapshot(contract, read_only=False)
    config = _config(count, small=small)
    digest = hashlib.sha256(canonical_json_bytes(config)).hexdigest()
    generation = snapshot.config_result["generation"] + 1
    return replace(
        snapshot,
        config_result={**snapshot.config_result, "config": config, "digest": digest, "generation": generation},
        hello_config={**snapshot.hello_config, "digest": digest},
        status={**snapshot.status, "operating_mode": "normal", "active": {"generation": generation, "digest": digest}},
    )


def _draft(contract, count: int, *, small: bool = False) -> LocalDraft:
    return LocalDraft.from_snapshot(_snapshot(contract, count, small=small), contract)


# -- the rule ---------------------------------------------------------------------------

def test_the_console_keeps_to_six_screens_or_fewer_if_the_device_says_so(contract):
    draft = _draft(contract, 2)
    # Both factory screens: one shows, the other is out of sight and not counted.
    assert draft.max_profiles == 8 and CONSOLE_MAX_PROFILES == 6 and draft.profile_limit == 7
    draft.rename_profile(1, "我的 Windows")          # now both are the user's own
    assert draft.profile_limit == 6
    draft.max_profiles = 4
    assert draft.profile_limit == 4


def test_six_shown_screens_and_no_seventh(contract):
    draft = _draft(contract, 6)                       # 5 shown + the hidden factory screen
    assert draft.has_room_for(LocalDraft.create_profile)
    draft.create_profile()
    assert len(draft.profiles) == 7
    assert not draft.has_room_for(LocalDraft.create_profile)
    assert not draft.has_room_for(lambda d: d.copy_profile(0))
    with pytest.raises(ValueError, match=NO_ROOM_FOR_PROFILE):
        draft.create_profile()


def test_no_new_screen_when_its_bytes_would_not_fit(contract):
    draft = _draft(contract, 3)
    used = len(canonical_json_bytes(draft.config))
    draft.limits["config_bytes"] = used + 200          # room for 200 more bytes, not a screen
    assert not draft.has_room_for(LocalDraft.create_profile)
    assert not draft.has_room_for(lambda d: d.copy_profile(0))
    draft.limits["config_bytes"] = used + 4000          # a factory-sized screen is about 2.1 KB
    assert draft.has_room_for(lambda d: d.copy_profile(0))


def test_a_device_with_eight_screens_keeps_them_but_gets_no_new_one(contract):
    draft = _draft(contract, 8, small=True)
    assert len(draft.profiles) == 8 and draft.validate(contract) == ()   # read and usable
    assert draft.reorder_profiles(list(reversed([p["id"] for p in draft.profiles])))
    assert draft.validate(contract) == ()
    assert not draft.has_room_for(LocalDraft.create_profile)
    with pytest.raises(ValueError, match=NO_ROOM_FOR_PROFILE):
        draft.copy_profile(0)
    draft.import_config(copy.deepcopy(draft.config), contract)   # its own config imports again


def test_an_import_may_not_bring_more_than_six_shown_screens(contract):
    draft = _draft(contract, 5)
    with pytest.raises(ValueError, match=NO_ROOM_FOR_PROFILE):
        draft.import_config(_config(8, small=True), contract)
    assert len(draft.profiles) == 5
    draft.import_config(_config(7), contract)
    assert len(draft.profiles) == 7


def test_the_write_time_check_says_how_many_bytes_in_plain_words(contract):
    draft = _draft(contract, 2)
    size = len(canonical_json_bytes(draft.config))
    draft.limits["config_bytes"] = size - 1
    errors = draft.validate(contract)
    assert CONFIG_TOO_BIG.format(size=size, limit=size - 1) in errors
    assert "超过" not in " ".join(errors)


# -- the entries in 全部方案 --------------------------------------------------------------

def _overview(window, vm, gateway, snapshot):
    gateway.snapshot_ready.emit(snapshot)
    window._select_configuration_mode("normal")
    vm.navigate("overview")
    window._mode_show_overview(True)
    return next(s for s in window._content.findChildren(ModeStage) if s.isVisible()).overview


def _new_card(overview):
    return next(card for card in overview.cards if card.objectName() == "modeOverviewNew")


def test_with_five_screens_every_entry_can_make_one(session, contract, monkeypatch):  # noqa: F811
    window, vm, gateway, *_ = session
    overview = _overview(window, vm, gateway, _snapshot(contract, 5))
    assert _new_card(overview).isEnabled()
    actions = _menu_actions(window, monkeypatch, lambda: window._mode_new_screen_menu(_new_card(overview)))
    assert actions["createProfileAction"].isEnabled() and actions["saveProfileAsAction"].isEnabled()
    assert "noRoomForProfileNote" not in actions


def test_with_six_screens_every_entry_is_greyed_and_says_why(session, contract, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QLabel
    window, vm, gateway, *_ = session
    overview = _overview(window, vm, gateway, _snapshot(contract, 7))   # 6 shown + the hidden one
    shown = [c for c in overview.cards if c.screen is not None and not c.screen.codex]
    assert len(shown) == 6
    new = _new_card(overview)
    assert not new.isEnabled()
    # the designer's two lines.
    assert [label.text() for label in new.findChildren(QLabel) if label.text()][-2:] == [
        "方案已达上限（6 套）", "要删掉一个才能新建"]
    assert not [c for c in overview.cards if c.objectName() == "modeOverviewDoubao"]
    actions = _menu_actions(window, monkeypatch, lambda: window._mode_new_screen_menu(new))
    assert not actions["createProfileAction"].isEnabled() and not actions["saveProfileAsAction"].isEnabled()
    assert actions["noRoomForProfileNote"].text() == NO_ROOM_FOR_PROFILE
    card = next(c for c in overview.cards if c.screen is not None and not c.screen.codex)
    menu = _menu_actions(window, monkeypatch, card.more.click)
    assert not menu["saveProfileAsAction"].isEnabled()                  # 另存为… on a screen


def test_eight_screens_on_the_device_show_and_offer_no_new_one(session, contract):  # noqa: F811
    window, vm, gateway, *_ = session
    overview = _overview(window, vm, gateway, _snapshot(contract, 8, small=True))
    assert len(vm.draft.profiles) == 8
    assert not _new_card(overview).isEnabled()
