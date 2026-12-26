"""Key 8 still the old Space: the pure decision part.

The banner view and its wiring into the main window are not done yet (0.3.1).
"""
from __future__ import annotations

import copy

import pytest

from controller_config import key8_voice_prompt as k8
from controller_config.voice_presets import FACTORY_KEY8_MAPPING

POWER_V2 = "WMP-S3-MATRIX12-POWER-V2"
OLD_SPACE = {"control_id": "key.8", "short_name": "Space",
             "action": {"type": "key", "usage": 44, "modifiers": []}}


def _profile(pid, name, key8=OLD_SPACE):
    mappings = [{"control_id": "key.1", "short_name": "Enter", "action": {"type": "key", "usage": 40}}]
    if key8 is not None:
        mappings.append(copy.deepcopy(key8))
    return {"id": pid, "name": name, "mappings": mappings}


def _config(*profiles, **root):
    profiles = profiles or (_profile(0, "Codex macOS"), _profile(1, "Codex Windows"))
    return {"schema_version": 1, "active_profile": 0, "profiles": list(profiles), **root}


def test_old_factory_space_on_power_v2_is_legacy():
    assert k8.key8_is_legacy_space(_config(), POWER_V2)


def test_space_without_modifier_list_still_counts():
    plain = {"control_id": "key.8", "short_name": "空格", "action": {"type": "key", "usage": 44}}
    assert k8.key8_is_legacy_space(
        _config(_profile(0, "Codex macOS", plain), _profile(1, "Codex Windows", plain)), POWER_V2)


@pytest.mark.parametrize("config,hardware", [
    (_config(), "WMP-S3-MATRIX12-V1"),                                   # V1's factory Key 8 is Space
    (_config(voice_action={"type": "key", "usage": 104}), POWER_V2),     # device-wide voice key wins
    (_config(_profile(0, "Codex macOS"), _profile(1, "Codex Windows", FACTORY_KEY8_MAPPING)), POWER_V2),
    (_config(_profile(0, "Codex macOS"), _profile(1, "My profile")), POWER_V2),   # renamed: not factory
    (_config(_profile(0, "Codex macOS"), _profile(1, "Codex Windows", None)), POWER_V2),
    (_config(_profile(0, "Codex macOS", {**OLD_SPACE, "action": {"type": "key", "usage": 44, "modifiers": [225]}}),
             _profile(1, "Codex Windows")), POWER_V2),                    # Shift+Space was chosen
])
def test_not_legacy(config, hardware):
    assert not k8.key8_is_legacy_space(config, hardware)


def test_factory_voice_config_matches_firmware_and_keeps_the_rest():
    source = _config(_profile(0, "Codex macOS"), _profile(1, "Codex Windows"), _profile(2, "Mine"))
    before = copy.deepcopy(source)
    updated = k8.factory_voice_config(source)
    assert source == before
    for profile in updated["profiles"][:2]:
        assert FACTORY_KEY8_MAPPING in profile["mappings"]
        assert profile["mappings"][0]["control_id"] == "key.1"
    assert updated["profiles"][2] == source["profiles"][2]
    assert FACTORY_KEY8_MAPPING["action"] == {
        "type": "key_gesture", "usage": 44, "modifiers": [230], "double_usage": 40, "double_modifiers": []}
    assert k8.key8_is_factory_voice(updated)
    assert not k8.key8_is_legacy_space(updated, POWER_V2)


def test_factory_voice_config_refuses_device_wide_voice():
    with pytest.raises(ValueError):
        k8.factory_voice_config(_config(voice_action={"type": "key", "usage": 104}))


class _Settings:
    def __init__(self):
        self.values = {}

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):  # noqa: N802 - QSettings name
        self.values[key] = value

    def sync(self):
        pass


def test_answer_is_kept_per_serial():
    settings = _Settings()
    assert k8.answer(settings, "A") is None
    k8.remember_answer(settings, "A", k8.ANSWER_KEPT)
    assert k8.answer(settings, "A") == k8.ANSWER_KEPT
    assert k8.answer(settings, "B") is None
    with pytest.raises(ValueError):
        k8.remember_answer(settings, "A", "dismissed")   # walking away is not an answer


def _inputs(**changes):
    values = dict(ready=True, writable=True, serial="A", legacy=True, answered=False,
                  unsaved_changes=False, device_busy=False)
    values.update(changes)
    return k8.Key8PromptInputs(**values)


def test_should_offer():
    assert k8.should_offer(_inputs())
    for change in ({"ready": False}, {"writable": False}, {"serial": ""}, {"legacy": False},
                   {"answered": True}, {"unsaved_changes": True}, {"device_busy": True}):
        assert not k8.should_offer(_inputs(**change)), change
