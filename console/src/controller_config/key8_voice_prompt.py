"""Key 8 still the old plain Space: offer the voice gesture once.

Pure: no Qt widgets, easy to test. The banner itself is
`views/key8_voice_banner.py`.

What "old Space" means (checked against firmware, not guessed):
- Before 20261016.01 both factory Profiles ("Codex macOS", "Codex Windows")
  shipped Key 8 as ``{"short_name": "Space", "action": {"type": "key",
  "usage": 44, "modifiers": []}}`` (firmware
  ``default_config_matrix12_v1.json``, still the factory value on the
  Matrix12 V1 board).
- Power V2 firmware has shipped the voice gesture since then
  (``default_config_matrix12_power_v2.json``: click Right Option/Alt + Space,
  double-click Enter). Firmware upgrades keep the saved config, and the
  firmware only migrates its own later factory values (F13/Send, Voice hold),
  never the plain Space: it cannot tell the old default from a Space the user
  chose.
- So: a Power V2 device whose two factory Profiles both still have Key 8 as a
  plain Space with no other action, and no device-wide ``voice_action``
  overriding Key 8. Same rule as the shipping tool
  (firmware-provisioner ``voice_key.py``).

Rules for when to ask:
1. Leaving without pressing a button is not "asked": offer again next time.
2. A failed write is not "asked": it can be retried at once.
3. "Asked" is kept per device serial on this computer.
4. Behind connection and error banners; offered over Bluetooth too.
5. Not while there are unsaved changes; after saving or discarding them.
6. After 保留, the way back is 设置语音输入… on the Key 8 card.
7. After the change, 设置语音输入 opens the existing 设置语音输入… dialog.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from enum import Enum
from typing import Any

from controller_config.voice_presets import FACTORY_KEY8_MAPPING, SPACE

POWER_V2_HARDWARE_ID = "WMP-S3-MATRIX12-POWER-V2"
FACTORY_PROFILES = ("Codex macOS", "Codex Windows")
KEY8 = "key.8"

ASKED_SETTINGS_PREFIX = "ui/key8_voice_prompt"
ANSWER_CHANGED = "changed"   # 改成语音手势, written and read back
ANSWER_KEPT = "kept"         # 保留现在的设置


def _factory_profiles(config: object) -> list[dict] | None:
    """The two factory Profiles in config order, or None when either is missing."""
    if not isinstance(config, dict) or not isinstance(config.get("profiles"), list):
        return None
    found = {}
    for profile in config["profiles"]:
        if isinstance(profile, dict) and profile.get("name") in FACTORY_PROFILES:
            found.setdefault(profile["name"], profile)
    if set(found) != set(FACTORY_PROFILES):
        return None
    return [found[name] for name in FACTORY_PROFILES]


def _key8_mapping(profile: dict) -> dict | None:
    mappings = profile.get("mappings")
    if not isinstance(mappings, list):
        return None
    return next((m for m in mappings if isinstance(m, dict) and m.get("control_id") == KEY8), None)


def is_legacy_space_action(action: object) -> bool:
    """A plain Space and nothing else (empty modifier list or none at all)."""
    if not isinstance(action, dict) or action.get("type") != "key":
        return False
    extra = set(action) - {"type", "usage", "modifiers"}
    return action.get("usage") == SPACE and not action.get("modifiers") and not extra


def key8_is_legacy_space(config: object, hardware_id: str) -> bool:
    """True when this device's Key 8 is still the pre-20261016 factory Space."""
    if hardware_id != POWER_V2_HARDWARE_ID:
        return False   # Matrix12 V1's factory Key 8 *is* Space; nothing to offer
    if not isinstance(config, dict) or config.get("voice_action") is not None:
        return False   # a device-wide voice key already overrides Key 8
    profiles = _factory_profiles(config)
    if profiles is None:
        return False
    for profile in profiles:
        mapping = _key8_mapping(profile)
        if mapping is None or not is_legacy_space_action(mapping.get("action")):
            return False
    return True


def factory_voice_config(config: dict) -> dict:
    """A copy of `config` with Key 8 in both factory Profiles set to the
    firmware factory voice gesture, exactly as the firmware ships it.
    Everything else (other keys, user Profiles, codex_voice) is kept."""
    if config.get("voice_action") is not None:
        raise ValueError("8 号语音键已改为设备级设置，请从设备模型进入语音设置。")
    updated = copy.deepcopy(config)
    profiles = _factory_profiles(updated)
    if profiles is None:
        raise ValueError("设备配置里没有出厂配置方案，不能改按键 8")
    for profile in profiles:
        mappings = profile.get("mappings")
        if not isinstance(mappings, list):
            raise ValueError(f"配置方案「{profile.get('name')}」的按键映射无效")
        index = next((i for i, m in enumerate(mappings)
                      if isinstance(m, dict) and m.get("control_id") == KEY8), None)
        if index is None:
            mappings.append(copy.deepcopy(FACTORY_KEY8_MAPPING))
        else:
            mappings[index] = copy.deepcopy(FACTORY_KEY8_MAPPING)
    return updated


def key8_is_factory_voice(config: object) -> bool:
    """Both factory Profiles' Key 8 are the factory gesture (after a good write)."""
    profiles = _factory_profiles(config)
    return profiles is not None and all(_key8_mapping(p) == FACTORY_KEY8_MAPPING for p in profiles)


# -- "asked" on this computer, per serial --------------------------

def asked_key(serial: str) -> str:
    return f"{ASKED_SETTINGS_PREFIX}/{serial}"


def answer(settings: Any, serial: str) -> str | None:
    """`ANSWER_CHANGED`, `ANSWER_KEPT` or None (never answered on this computer)."""
    if settings is None or not serial:
        return None
    value = settings.value(asked_key(serial), None)
    return value if value in {ANSWER_CHANGED, ANSWER_KEPT} else None


def remember_answer(settings: Any, serial: str, value: str) -> None:
    if value not in {ANSWER_CHANGED, ANSWER_KEPT}:
        raise ValueError(value)
    if settings is None or not serial:
        return
    settings.setValue(asked_key(serial), value)
    settings.sync()


# -- when to offer -----------------------------------------------------------

class Key8PromptState(str, Enum):
    HIDDEN = "hidden"
    OFFER = "offer"       # ① 按键 8 可以改成语音手势…  [保留现在的设置] [改成语音手势]
    WRITING = "writing"   # ② 正在把按键 8 改成语音手势…  (buttons grey, 正在改…)
    CHANGED = "changed"   # ③ 按键 8 已改成语音手势…  [设置语音输入] (x)
    FAILED = "failed"     # ④ 没有改成功，按键 8 还是普通空格  [保留现在的设置] [再试一次]
    KEPT = "kept"         # ⑤ 已保留。以后想改，在 Mode 里点按键 8  (x), hides by itself


@dataclass(frozen=True)
class Key8PromptInputs:
    """Everything the decision needs, already read from the view model."""

    ready: bool             # AppState.READY (USB or Bluetooth alike)
    writable: bool          # snapshot.compatibility["write"] is True
    serial: str
    legacy: bool            # key8_is_legacy_space(...)
    answered: bool          # answer(settings, serial) is not None
    unsaved_changes: bool   # wait until saved or discarded
    device_busy: bool       # a write, firmware update, calibration or re-read under way


def should_offer(inputs: Key8PromptInputs) -> bool:
    """Whether ① may show now. Not offering is never recorded as "asked"."""
    return (inputs.ready and inputs.writable and bool(inputs.serial) and inputs.legacy
            and not inputs.answered and not inputs.unsaved_changes and not inputs.device_busy)
