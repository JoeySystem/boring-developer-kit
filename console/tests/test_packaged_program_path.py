"""Packaged builds must start the real program, not Nuitka's "python" stand-in.

the firmware owner 11-16 (design ticket): the packaged Console wrote Claude Hooks that
ran ``Contents/MacOS/python``, a file Nuitka standalone builds name in
``sys.executable`` but never ship; "修复状态灯" wrote the same path again.
These tests reproduce a packaged environment: ``sys.executable`` points at a
missing file, ``sys.argv[0]`` at the real binary.
"""
from __future__ import annotations

import json
from pathlib import Path
import plistlib
import sys
from types import SimpleNamespace

import pytest

from controller_config import background_helper, claude_hooks, icon_material_check
from controller_config.claude_hooks import ClaudeHookInstallation
from controller_config.claude_status import ClaudeStatusBridge
from controller_config.program_path import program_executable, stale_program_in_bundle


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    macos = tmp_path / "Applications/BORING Console Dev.app/Contents/MacOS"
    macos.mkdir(parents=True)
    program = macos / "console_entry"
    program.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(macos / "python"))  # Nuitka: never shipped
    monkeypatch.setattr(sys, "argv", [str(program)])
    return program


def test_program_path_prefers_the_compiled_binary_over_missing_sys_executable(tmp_path):
    binary_dir = tmp_path / "MacOS"
    binary_dir.mkdir()
    (binary_dir / "console_entry").write_text("", encoding="utf-8")
    compiled = SimpleNamespace(containing_dir=str(binary_dir))
    # Started with a relative argv[0] from another directory.
    assert program_executable(compiled=compiled, argv0="./console_entry",
                              executable=str(binary_dir / "python")) == str(binary_dir / "console_entry")
    # Nothing better exists: keep the old value instead of inventing one.
    assert program_executable(compiled=None, argv0="", executable="/x/python") == "/x/python"


def test_packaged_hook_command_points_at_an_existing_program(packaged, tmp_path):
    args = claude_hooks._launcher_args(tmp_path / "endpoint.json")
    assert args[0] == str(packaged) and Path(args[0]).is_file()
    assert args[1:] == ["--claude-status-hook", str(tmp_path / "endpoint.json")]


def test_packaged_background_and_icon_worker_start_an_existing_program(packaged):
    assert background_helper.background_program_arguments() == (str(packaged), "--background")
    assert icon_material_check.worker_arguments("/tmp/a.png")[0] == str(packaged)


def test_repair_replaces_hooks_written_by_the_broken_package(packaged, tmp_path, monkeypatch):
    monkeypatch.setattr(claude_hooks, "_detect_claude", lambda: (None, None, claude_hooks.NO_CLI_NOTE))
    monkeypatch.setattr(claude_hooks, "_host_platform", lambda: "macos")
    settings = tmp_path / "claude/settings.json"
    settings.parent.mkdir(parents=True)
    user = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}}
    settings.write_text(json.dumps(user), encoding="utf-8")
    installation = ClaudeHookInstallation(settings, tmp_path / "boring/endpoint.json")

    # The 255034b package: argv[0] gave nothing usable, sys.executable won.
    broken = Path(sys.executable)
    monkeypatch.setattr(sys, "argv", [""])
    installation.install()
    assert str(broken) in settings.read_text(encoding="utf-8")
    status = installation.inspect()
    assert status.needs_repair and status.missing_targets == (str(broken),)

    # This package: "修复状态灯" (bridge.repair == install) points at the binary.
    monkeypatch.setattr(sys, "argv", [str(packaged)])
    repaired = installation.install()
    assert repaired.installed and not repaired.needs_repair
    config = json.loads(settings.read_text(encoding="utf-8"))
    rendered = json.dumps(config)
    assert str(broken) not in rendered and str(packaged) in rendered
    boring = [h for groups in config["hooks"].values() for g in groups for h in g["hooks"]
              if claude_hooks._is_boring_handler(h)]
    assert boring and all(h["command"] == str(packaged) for h in boring)
    assert len(boring) == len(repaired.events)  # one per event, none left behind
    assert {"type": "command", "command": "say done"} in [
        h for g in config["hooks"]["Stop"] for h in g["hooks"]]
    assert config["model"] == "opus"


# --- upgrade from packaged 0.2.x heals by itself ---------------

def _broken_hooks(packaged, tmp_path, monkeypatch):
    """Hooks as packaged 0.2.x wrote them: Nuitka's "<MacOS>/python" in this bundle."""
    monkeypatch.setattr(claude_hooks, "_detect_claude", lambda: (None, None, claude_hooks.NO_CLI_NOTE))
    monkeypatch.setattr(claude_hooks, "_host_platform", lambda: "macos")
    installation = ClaudeHookInstallation(tmp_path / "claude/settings.json",
                                          tmp_path / "boring/endpoint.json")
    monkeypatch.setattr(sys, "argv", [""])
    installation.install()
    monkeypatch.setattr(sys, "argv", [str(packaged)])
    return installation


def test_stale_program_only_matches_a_missing_file_in_this_bundle(packaged, tmp_path):
    macos = packaged.parent
    assert stale_program_in_bundle(str(macos / "python"), str(packaged))
    assert not stale_program_in_bundle(str(packaged), str(packaged))  # exists
    other = tmp_path / "Volumes/BORING/BORING Console.app/Contents/MacOS/python"
    assert not stale_program_in_bundle(str(other), str(packaged))  # another copy
    assert not stale_program_in_bundle("python", str(packaged))  # relative: Claude's PATH
    checkout = tmp_path / "checkout/.venv/bin/python"
    checkout.parent.mkdir(parents=True)
    checkout.write_text("", encoding="utf-8")
    # Unpackaged Console never heals anything.
    assert not stale_program_in_bundle(str(checkout.parent / "python3.9"), str(checkout))


def test_console_start_repoints_hooks_left_by_packaged_0_2(qtbot, packaged, tmp_path, monkeypatch):
    installation = _broken_hooks(packaged, tmp_path, monkeypatch)
    status = installation.inspect()
    assert status.needs_repair and installation.heals_silently(status)
    bridge = ClaudeStatusBridge(installation=installation)
    try:
        bridge.start()
        assert bridge.enabled and not bridge.inspection.needs_repair
        config = json.loads(installation.settings_path.read_text(encoding="utf-8"))
        boring = [h for groups in config["hooks"].values() for g in groups for h in g["hooks"]
                  if claude_hooks._is_boring_handler(h)]
        assert boring and all(h["command"] == str(packaged) for h in boring)
    finally:
        bridge.shutdown()


def test_hooks_of_a_moved_or_other_copy_still_wait_for_the_button(qtbot, packaged, tmp_path, monkeypatch):
    monkeypatch.setattr(claude_hooks, "_detect_claude", lambda: (None, None, claude_hooks.NO_CLI_NOTE))
    monkeypatch.setattr(claude_hooks, "_host_platform", lambda: "macos")
    installation = ClaudeHookInstallation(tmp_path / "claude/settings.json",
                                          tmp_path / "boring/endpoint.json")
    old = tmp_path / "Volumes/BORING/BORING Console.app/Contents/MacOS/console_entry"
    old.parent.mkdir(parents=True)
    old.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(old)])
    installation.install()
    old.unlink()  # the DMG copy that installed them is gone
    monkeypatch.setattr(sys, "argv", [str(packaged)])
    status = installation.inspect()
    assert status.needs_repair and not installation.heals_silently(status)
    before = installation.settings_path.read_text(encoding="utf-8")
    bridge = ClaudeStatusBridge(installation=installation)
    try:
        bridge.start()
        assert bridge.inspection.needs_repair  # "修复" stays the user's call
        assert installation.settings_path.read_text(encoding="utf-8") == before
    finally:
        bridge.shutdown()


def _plist(path, program):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps({"Label": path.stem, "ProgramArguments": [program, "--background"],
                                     "RunAtLoad": True}))


def test_login_item_left_by_packaged_0_2_is_rewritten(packaged, tmp_path):
    agents = tmp_path / "LaunchAgents"
    agent = background_helper.MacLaunchAgent(background_helper.background_program_arguments(),
                                             directory=agents)
    _plist(agent.path, str(packaged.parent / "python"))
    assert agent.heal()
    payload = plistlib.loads(agent.path.read_bytes())
    assert payload["ProgramArguments"] == [str(packaged), "--background"]
    assert payload["Label"] == agent.LABEL and payload["RunAtLoad"] is True
    assert not agent.heal()  # already right: nothing written again


@pytest.mark.parametrize("case", ["other_copy", "existing", "missing_plist", "not_a_plist", "diy_label"])
def test_login_item_heal_leaves_everything_else_alone(packaged, tmp_path, case):
    agents = tmp_path / "LaunchAgents"
    official = background_helper.MacLaunchAgent(background_helper.background_program_arguments(),
                                                directory=agents)
    diy = agents / "com.boring.controller-config.diy.prompt-helper.plist"
    if case == "other_copy":
        _plist(official.path, str(tmp_path / "Other/BORING Console.app/Contents/MacOS/python"))
    elif case == "existing":
        elsewhere = tmp_path / "Elsewhere/console_entry"
        elsewhere.parent.mkdir(parents=True)
        elsewhere.write_text("", encoding="utf-8")
        _plist(official.path, str(elsewhere))
    elif case == "not_a_plist":
        agents.mkdir(parents=True)
        official.path.write_text("not a plist", encoding="utf-8")
    elif case == "diy_label":
        _plist(diy, str(packaged.parent / "python"))
    before = {p: p.read_bytes() for p in agents.glob("*")} if agents.exists() else {}
    assert not official.heal()
    after = {p: p.read_bytes() for p in agents.glob("*")} if agents.exists() else {}
    assert after == before
