"""Community stand-in for the WorkBuddy link.

The official Console reads WorkBuddy's local database and opens its
conversations to put WorkBuddy tasks on the device's status lights. That
integration is not part of the public kit. This adapter keeps the desktop
Agent hub's interface: it never reports a running app or a conversation, so
the lights stay with the other sources and the settings page shows WorkBuddy
as not running.
"""
from __future__ import annotations

import sys
from typing import Callable

from PySide6.QtCore import QObject, Signal

from controller_config.desktop_agent_hub import Conversation, OpenResult

APP_ID = "workbuddy"
# Same platforms as the official build, so the settings switch keeps its place.
SUPPORTED_PLATFORMS = frozenset({"darwin", "win32"})


class WorkBuddyAdapter(QObject):
    changed = Signal()
    account_changed = Signal(str)

    app_id = APP_ID
    running = False
    account = ""

    @classmethod
    def for_platform(cls, platform: str | None = None, *, parent=None):
        platform = sys.platform if platform is None else platform
        return cls(parent=parent) if platform in SUPPORTED_PLATFORMS else None

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass

    def poll(self) -> None:
        pass

    def problems(self) -> tuple[str, ...]:
        return ()

    def conversations(self) -> list[Conversation]:
        return []

    def mark_viewed(self, _conversation_id: str) -> None:
        pass

    def open(self, conversation_id: str, finished: Callable[[OpenResult], None]) -> None:
        finished(OpenResult(error="not_included"))

    def stats(self) -> dict:
        return {"format": "community", "running": False, "included": False}
