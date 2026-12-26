"""换成 Windows 按键 / 换成 macOS 按键 on 默认方案: SET_PLATFORM, guarded."""
from __future__ import annotations

from dataclasses import replace

import pytest

from controller_config.protocol.bootstrap import COMMAND_DROPPED, BootstrapError, BootstrapKind
from controller_config.transport.demo import _power_v2_snapshot
from controller_config.viewmodels.main import MainViewModel
from test_write_transaction import FakeWriteGateway
from test_session_recovery import session  # noqa: F401


@pytest.fixture
def connected(qtbot, contract):
    gateway = FakeWriteGateway()
    vm = MainViewModel(gateway, contract)
    snapshot = _power_v2_snapshot(contract, read_only=False)
    gateway.snapshot_ready.emit(snapshot)
    gateway.commands.clear()
    yield vm, gateway, snapshot
    vm.shutdown()


def test_it_sends_set_platform_once_and_waits_for_the_answer(connected):
    vm, gateway, _snapshot = connected
    vm.switch_default_keys("windows_linux")
    assert [(c.name, c.message_type, c.payload) for c in gateway.commands] == [
        ("SET_PLATFORM", 0x14, {"platform": "windows_linux"})]
    with pytest.raises(ValueError, match="正在换按键"):
        vm.switch_default_keys("macos")
    gateway.command_completed.emit("SET_PLATFORM", {"command": "SET_PLATFORM", "result": {"state": "PENDING_ACTIVATION"}})
    assert not vm.default_keys_switching


def test_a_refusal_says_so_and_a_dropped_command_is_quiet(connected):
    vm, gateway, _snapshot = connected
    seen = []
    vm.default_keys_failed.connect(seen.append)
    vm.switch_default_keys("macos")
    gateway.command_failed.emit("SET_PLATFORM", BootstrapError(
        BootstrapKind.READ_FAILED, "x", "STORAGE_FAILURE: matching built-in Profile is unavailable",
        error_name="STORAGE_FAILURE"))
    assert seen == ["STORAGE_FAILURE: matching built-in Profile is unavailable"]
    vm.switch_default_keys("macos")
    gateway.command_failed.emit("SET_PLATFORM", BootstrapError(BootstrapKind.READ_FAILED, "x", "", error_name=COMMAND_DROPPED))
    assert len(seen) == 1 and not vm.default_keys_switching


def test_not_with_edits_still_to_write(connected):
    vm, gateway, snapshot = connected
    vm.rename_profile(snapshot.active_profile_id, "还没写进去")
    with pytest.raises(ValueError, match="还有改动没写进设备"):
        vm.switch_default_keys("windows_linux")
    assert not [c for c in gateway.commands if c.name == "SET_PLATFORM"]


def test_not_on_firmware_without_platform_selection(connected):
    vm, gateway, snapshot = connected
    features = {**snapshot.capabilities["features"], "platform_selection": False}
    vm._model = replace(vm.model, snapshot=replace(snapshot, capabilities={**snapshot.capabilities, "features": features}))
    with pytest.raises(ValueError, match="请先更新固件"):
        vm.switch_default_keys("windows_linux")
    with pytest.raises(ValueError):
        vm.switch_default_keys("linux")


# -- 连上时自动换成这台电脑的按键 ----------------

import copy  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import controller_config.viewmodels.main as vm_module  # noqa: E402
from controller_config.protocol.device_auth import DeviceTrustState  # noqa: E402
from controller_config.protocol.framing import canonical_json_bytes  # noqa: E402
from controller_config.transactions import ConfigTransaction, ConfigTransactionState  # noqa: E402

FIRMWARE_DEFAULT = (Path(__file__).resolve().parents[2] / "firmware" / "components" / "config_store"
                    / "default_config_matrix12_power_v2.json")
ASSET = Path(vm_module.__file__).resolve().parents[1] / "assets" / "factory-profiles-power-v2.json"


def test_the_shipped_factory_key_maps_are_the_firmwares():
    firmware = json.loads(FIRMWARE_DEFAULT.read_text(encoding="utf-8"))["profiles"]
    shipped = json.loads(ASSET.read_text(encoding="utf-8"))["profiles"]
    assert shipped == {p["name"]: {m["control_id"]: m["action"] for m in p["mappings"] if m["control_id"] != "key.8"}
                       for p in firmware}


def _factory_snapshot(contract, active_name: str, *, edit=None, authenticated=True):
    snapshot = _power_v2_snapshot(contract, read_only=False)
    config = copy.deepcopy(snapshot.config)
    config["profiles"] = copy.deepcopy(json.loads(FIRMWARE_DEFAULT.read_text(encoding="utf-8"))["profiles"])
    if edit is not None:
        edit(config["profiles"])
    config["active_profile"] = next(p["id"] for p in config["profiles"] if p["name"] == active_name
                                    or p["name"].startswith(active_name))
    digest = hashlib.sha256(canonical_json_bytes(config)).hexdigest()
    generation = snapshot.config_result["generation"] + 1
    trust = replace(snapshot.trust, state=DeviceTrustState.AUTHENTICATED if authenticated else snapshot.trust.state)
    # The fake gateway does not answer the connection's BLE_NAME_GET; that is not this test.
    features = {**snapshot.capabilities["features"], "ble_name": False}
    return replace(snapshot, trust=trust, capabilities={**snapshot.capabilities, "features": features},
                   config_result={**snapshot.config_result, "config": config, "digest": digest, "generation": generation},
                   hello_config={**snapshot.hello_config, "digest": digest},
                   status={**snapshot.status, "active": {"generation": generation, "digest": digest}})


@pytest.fixture
def fresh(qtbot, contract, monkeypatch):
    monkeypatch.setattr(vm_module, "DEFAULT_KEYS_SETTLE_MS", 20)
    monkeypatch.setattr(vm_module, "DEFAULT_KEYS_LOOKS", 3)
    gateway = FakeWriteGateway()
    vm = MainViewModel(gateway, contract)
    switched = []
    vm.default_keys_switched.connect(switched.append)
    yield vm, gateway, switched
    vm.shutdown()


def _platform_commands(gateway):
    return [c.payload["platform"] for c in gateway.commands if c.name == "SET_PLATFORM"]


@pytest.mark.parametrize("host, device_on, target", [
    ("darwin", "Codex Windows", "macos"),       # the DMG on the Windows set
    ("win32", "Codex macOS", "windows_linux"),  # the exe on the macOS set
])
def test_the_other_computers_untouched_set_is_switched_once_and_said(fresh, contract, qtbot, monkeypatch,
                                                                    host, device_on, target):
    vm, gateway, switched = fresh
    monkeypatch.setattr(vm_module, "sys", SimpleNamespace(platform=host))
    gateway.snapshot_ready.emit(_factory_snapshot(contract, device_on))
    assert _platform_commands(gateway) == []          # not before the connection's own reads
    qtbot.waitUntil(lambda: _platform_commands(gateway) == [target], timeout=1000)
    gateway.command_completed.emit("SET_PLATFORM", {"command": "SET_PLATFORM", "result": {"state": "ACTIVE"}})
    assert switched == [target]
    gateway.snapshot_ready.emit(_factory_snapshot(contract, device_on))   # read again in the same connection
    qtbot.wait(100)
    assert _platform_commands(gateway) == [target]    # once per connection


def test_the_window_says_it_with_a_green_check(session, monkeypatch):  # noqa: F811
    window, vm, *_ = session
    window._show_default_keys_switched("macos")
    banner = window._banners.find("defaultKeysSwitched")
    assert banner is not None and banner.text() == "已换成 Mac 按键" and banner._timeout_ms
    window._show_default_keys_switched("windows_linux")
    assert window._banners.find("defaultKeysSwitched").text() == "已换成 Windows 按键"


@pytest.mark.parametrize("case", ["renamed", "key changed", "own set", "not authenticated"])
def test_a_set_that_is_the_users_or_already_right_is_left_alone(fresh, contract, qtbot, monkeypatch, case):
    vm, gateway, switched = fresh
    monkeypatch.setattr(vm_module, "sys", SimpleNamespace(platform="darwin"))
    edit, active, authenticated = None, "Codex Windows", True
    if case == "renamed":
        def edit(profiles):
            profiles[1]["name"] = "Codex Windows 我的"
        active = "Codex Windows 我的"
    elif case == "key changed":
        def edit(profiles):
            next(m for m in profiles[1]["mappings"] if m["control_id"] == "key.12")["action"] = {"type": "key", "usage": 4}
    elif case == "own set":
        active = "Codex macOS"
    else:
        authenticated = False
    gateway.snapshot_ready.emit(_factory_snapshot(contract, active, edit=edit, authenticated=authenticated))
    qtbot.wait(150)
    assert _platform_commands(gateway) == [] and switched == []


def test_after_the_user_switched_by_hand_it_does_not_switch_back(fresh, contract, qtbot, monkeypatch):
    vm, gateway, switched = fresh
    monkeypatch.setattr(vm_module, "sys", SimpleNamespace(platform="darwin"))
    gateway.snapshot_ready.emit(_factory_snapshot(contract, "Codex macOS"))
    qtbot.wait(60)
    vm.switch_default_keys("windows_linux")            # 换成 Windows 按键 from the ··· menu
    gateway.command_completed.emit("SET_PLATFORM", {"command": "SET_PLATFORM", "result": {"state": "ACTIVE"}})
    gateway.snapshot_ready.emit(_factory_snapshot(contract, "Codex Windows"))   # read back
    qtbot.wait(150)
    assert _platform_commands(gateway) == ["windows_linux"] and switched == []
    # A new connection is a new start.
    gateway.disconnected.emit("unplugged")
    gateway.snapshot_ready.emit(_factory_snapshot(contract, "Codex Windows"))
    qtbot.waitUntil(lambda: _platform_commands(gateway)[-1:] == ["macos"], timeout=1000)


def test_not_while_a_write_is_under_way(fresh, contract, qtbot, monkeypatch):
    vm, gateway, switched = fresh
    monkeypatch.setattr(vm_module, "sys", SimpleNamespace(platform="darwin"))
    gateway.snapshot_ready.emit(_factory_snapshot(contract, "Codex Windows"))
    vm._write_transaction = ConfigTransaction(ConfigTransactionState.WRITING)
    qtbot.wait(150)                                    # every look finds it busy
    assert _platform_commands(gateway) == []
    vm._write_transaction = ConfigTransaction()


def test_not_in_firmware_maintenance_or_read_only(fresh, contract, qtbot, monkeypatch):
    vm, gateway, switched = fresh
    monkeypatch.setattr(vm_module, "sys", SimpleNamespace(platform="darwin"))
    snapshot = _factory_snapshot(contract, "Codex Windows")
    gateway.snapshot_ready.emit(replace(snapshot, compatibility={**snapshot.compatibility, "write": False}))
    qtbot.wait(150)
    assert _platform_commands(gateway) == []
