""" (0.3.0 on Windows): no console window flashes from a child process."""
from __future__ import annotations

import ast
from pathlib import Path

import controller_config
import controller_config.claude_hooks as claude_hooks
from controller_config.child_process import CREATE_NO_WINDOW, no_console_window

SOURCE = Path(controller_config.__file__).resolve().parent
SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"}


def test_only_windows_asks_for_no_console_window():
    assert CREATE_NO_WINDOW == 0x08000000
    assert no_console_window("win32") == {"creationflags": CREATE_NO_WINDOW}
    assert no_console_window("darwin") == {}
    assert no_console_window("linux") == {}


def test_claude_version_check_starts_claude_without_a_console_window(monkeypatch):
    calls = []

    class Done:
        returncode, stdout = 0, "2.1.3 (Claude Code)"

    def run(command, **kwargs):
        calls.append(kwargs)
        return Done()

    monkeypatch.setattr(claude_hooks.sys, "platform", "win32")
    monkeypatch.setattr(claude_hooks.shutil, "which", lambda _name: r"C:\Users\me\.local\bin\claude.exe")
    monkeypatch.setattr(claude_hooks.subprocess, "run", run)

    assert claude_hooks._detect_claude()[1] == "2.1.3"
    assert calls and calls[0]["creationflags"] == CREATE_NO_WINDOW


def _macos_only(call: ast.Call) -> bool:
    """A command spelled as a macOS system path (/usr/bin/open, osascript ...)."""
    first = call.args[0] if call.args else None
    if isinstance(first, (ast.List, ast.Tuple)) and first.elts:
        first = first.elts[0]
    return isinstance(first, ast.Constant) and str(first.value).startswith(("/usr/bin/", "/bin/"))


def _hides_its_window(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg == "creationflags":
            return True
        if keyword.arg is None and isinstance(keyword.value, ast.Call) and \
                getattr(keyword.value.func, "id", "") == "no_console_window":
            return True
    return False


def test_every_subprocess_started_on_windows_hides_its_console_window():
    """New code that starts a child with subprocess must pass **no_console_window()
    (or its own creationflags), unless the command only exists on macOS."""
    offenders = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and func.attr in SUBPROCESS_CALLS
                    and isinstance(func.value, ast.Name) and func.value.id == "subprocess"):
                continue
            if not (_hides_its_window(node) or _macos_only(node)):
                offenders.append(f"{path.relative_to(SOURCE)}:{node.lineno}")
    assert offenders == []
