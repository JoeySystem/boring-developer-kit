"""How the Console names and labels the device's screens (design decision, -26-05).

A new device ships two normal-mode screens named "Codex macOS" and "Codex Windows"
next to the device's own Codex mode:

- While a factory screen keeps its factory name the Console calls it "默认方案" (the
  device keeps its own name). Only one of the two shows: the one for this computer
  (the DMG shows macOS, the exe Windows), or the other when the device is using it.
  The hidden one does not count toward the 6 screens (`hidden_default_ids`).
- The line under a card's name says only "BORING 模式"; the locked Codex card is
  "Codex 模式". No 出厂自带, no Doubao tag, no separate Doubao card (Doubao is set
  up in Settings → 设置语音输入).

Pure: no widgets.
"""
from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files

from controller_config.i18n import translate_ui_text as tr

# -- the words ------------------------------------------
DEFAULT_NAME = "默认方案"
FACTORY_DISPLAY_NAMES = {
    "Codex macOS": DEFAULT_NAME,
    "Codex Windows": DEFAULT_NAME,
}
# The factory screen for each computer, and the device's platform key for it.
FACTORY_FOR_PLATFORM = {"darwin": "Codex macOS", "win32": "Codex Windows"}
PLATFORM_KEY = {"Codex macOS": "macos", "Codex Windows": "windows_linux"}
SWITCH_TO = {"Codex macOS": "换成 Windows 按键", "Codex Windows": "换成 macOS 按键"}
MODE_NORMAL = "BORING 模式"
MODE_CODEX = "Codex 模式"


def is_factory_profile(profile: object) -> bool:
    """A factory screen the user has not renamed (the key 8 banner's rule: its name)."""
    return isinstance(profile, dict) and profile.get("name") in FACTORY_DISPLAY_NAMES


@lru_cache(maxsize=1)
def _factory_actions() -> dict[str, dict[str, dict]]:
    resource = files("controller_config.assets").joinpath("factory-profiles-power-v2.json")
    return json.loads(resource.read_text(encoding="utf-8"))["profiles"]


def is_unchanged_factory_profile(profile: object) -> bool:
    """A factory screen with its factory name and every key as it came (key 8 aside:
    it has had several factory versions)."""
    if not is_factory_profile(profile):
        return False
    factory = _factory_actions().get(profile["name"])
    mappings = profile.get("mappings")
    if factory is None or not isinstance(mappings, list):
        return False
    actions = {m.get("control_id"): m.get("action") for m in mappings
               if isinstance(m, dict) and m.get("control_id") != "key.8"}
    return actions == factory


def display_name(name: str) -> str:
    """The name to show: the plain one for an unrenamed factory screen, else the user's own."""
    plain = FACTORY_DISPLAY_NAMES.get(name)
    return tr(plain) if plain is not None else name


def profile_display_name(profile: dict, fallback: str = "Profile") -> str:
    return display_name(str(profile.get("name", fallback)))


def host_factory_name(platform: str) -> str:
    """The factory screen this computer shows: macOS on a Mac, Windows elsewhere."""
    return FACTORY_FOR_PLATFORM.get("darwin" if platform == "darwin" else "win32")


def other_factory_name(name: str) -> str:
    return "Codex Windows" if name == "Codex macOS" else "Codex macOS"


def shown_default_id(draft, platform: str, active_profile_id: object = None) -> int | None:
    """The one factory screen 默认方案 shows: the one the device is using, if it is a
    factory screen; else this computer's; else whichever factory screen is left."""
    factory = [p for p in draft.profiles if is_factory_profile(p)]
    if not factory:
        return None
    for profile in factory:
        if profile.get("id") == active_profile_id:
            return profile.get("id")
    own = host_factory_name(platform)
    return next((p.get("id") for p in factory if p.get("name") == own), factory[0].get("id"))


def hidden_default_ids(draft, platform: str, active_profile_id: object = None) -> set[int]:
    """Factory screens the Console does not show (they do not count toward the 6)."""
    shown = shown_default_id(draft, platform, active_profile_id)
    return {p.get("id") for p in draft.profiles if is_factory_profile(p) and p.get("id") != shown}


def screen_tags(profile: dict | None) -> str:
    """The small line under a card's name: only its device mode.
    `profile` None is the device's Codex mode."""
    return tr(MODE_CODEX) if profile is None else tr(MODE_NORMAL)
