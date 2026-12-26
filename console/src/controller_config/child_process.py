"""Child processes that never show a console window on Windows.

The Windows Console is a GUI program (Nuitka ``--windows-console-mode=disable``),
so a console child started with ``subprocess`` (``claude.exe``, ``cmd.exe``,
PowerShell ...) gets a console window of its own, which flashes on screen for
as long as the child runs. QProcess already starts such children with
CREATE_NO_WINDOW when the parent has no console; ``subprocess`` does not.
"""
from __future__ import annotations

import sys

# winbase.h; subprocess.CREATE_NO_WINDOW exists only on Windows builds of Python.
CREATE_NO_WINDOW = 0x08000000


def no_console_window(platform: str | None = None) -> dict[str, int]:
    """Keyword arguments for subprocess.run / Popen: no console window on Windows."""
    if (platform or sys.platform) == "win32":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}
