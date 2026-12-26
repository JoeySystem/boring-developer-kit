"""Key 8 still the old Space: the banner in the real window.

Runs the demo device with its two factory Profiles' Key 8 set back to the
pre-20261016 plain Space, then walks the five states of key 8 banner v1.1.
"""
from __future__ import annotations

import copy
import json

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from controller_config import key8_voice_prompt as k8
from controller_config.i18n import ENGLISH, JAPANESE, SIMPLIFIED_CHINESE, LanguageManager
from controller_config.automation import AutomationStore
from controller_config.models import AppState
from controller_config.onboarding import ONBOARDING_COMPLETED_KEY
from controller_config.prompt_library import PromptLibraryStore
from controller_config.style import tokens
from controller_config.transactions import ConfigTransactionState
from controller_config.transport import demo
from controller_config.transport.demo import DemoGateway
from controller_config.viewmodels.main import MainViewModel
from controller_config.views import key8_voice_banner as kb
from controller_config.key8_voice_prompt import Key8PromptState as S
from controller_config.views.main_window import MainWindow
from controller_config.views.mode_page import ModeStage
from controller_config.views.ui import banner as banner_module
from controller_config.workflows import WorkflowStore

OLD_SPACE = {"control_id": "key.8", "short_name": "Space",
             "action": {"type": "key", "usage": 44, "modifiers": []}}
SERIAL = "CP01-AABBCCDDEEFF"


def old_space_config(config: dict) -> dict:
    """The demo device's config as a device shipped before 20261016.01:
    both factory Profiles, Key 8 a plain Space."""
    config = copy.deepcopy(config)
    base = config["profiles"][0]
    profiles = []
    for pid, name in enumerate(k8.FACTORY_PROFILES):
        profile = copy.deepcopy(base)
        profile["id"] = pid
        profile["name"] = name
        profile["mappings"] = [m for m in profile["mappings"] if m.get("control_id") != "key.8"]
        profile["mappings"].append(copy.deepcopy(OLD_SPACE))
        profiles.append(profile)
    config["profiles"] = profiles
    config["active_profile"] = 0
    config.pop("voice_action", None)
    return config


def patch_old_space_demo(monkeypatch) -> None:
    original = demo._read

    def read(path):
        value = original(path)
        return old_space_config(value) if path.name.startswith("config-matrix12-power-v2") else value
    monkeypatch.setattr(demo, "_read", read)


def open_window(qtbot, tmp_path, *, language=SIMPLIFIED_CHINESE, settings=None, size=(960, 640)):
    from controller_config.protocol.contract import Contract
    contract = Contract.load()
    gateway = DemoGateway(contract, "ready")
    vm = MainViewModel(
        gateway, contract,
        prompt_library_store=PromptLibraryStore(tmp_path / "prompts"),
        workflow_store=WorkflowStore(tmp_path / "workflows"),
        automation_store=AutomationStore(tmp_path / "automations"),
    )
    if settings is None:
        settings = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        settings.setValue(ONBOARDING_COMPLETED_KEY, True)
    manager = LanguageManager(QApplication.instance(), settings=settings,
                              initial_language=language, persist=False)
    window = MainWindow(vm, language_manager=manager, onboarding_settings=settings)
    qtbot.addWidget(window)
    window.show()
    window.resize(*size)
    vm.start()
    qtbot.waitUntil(lambda: vm.model.state is AppState.READY and vm.draft is not None
                    and window.size().toTuple() == size and window._page_area.isVisible()
                    and any(s.isVisible() for s in window._content.findChildren(ModeStage)), timeout=8000)
    return gateway, vm, window, settings


def key8(window) -> kb.Key8VoiceBanner:
    return window._key8_banner


def wait_state(qtbot, window, state, timeout=3000):
    qtbot.waitUntil(lambda: key8(window).state() is state, timeout=timeout)


def factory_key8_on_device(vm) -> bool:
    return k8.key8_is_factory_voice(vm.model.snapshot.config)


def button(window, name):
    return next(b for b in key8(window).banner().buttons() if b.objectName() == name)


def mode_stage(window) -> ModeStage:
    return next(s for s in window._content.findChildren(ModeStage) if s.isVisible())


@pytest.fixture
def old_space(monkeypatch):
    patch_old_space_demo(monkeypatch)


# -- ① shows ---------------------------------------------------------------------

def test_offer_shows_on_the_right_and_rings_key_8(qtbot, tmp_path, old_space):
    _gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    banner = key8(window).banner()
    assert banner.objectName() == kb.OBJECT_NAME
    assert banner.text() == kb.TEXT[S.OFFER]
    assert isinstance(banner.icon(), kb.MicIcon)
    assert [b.text() for b in banner.buttons()] == [kb.KEEP, kb.CHANGE]
    assert banner._close is None   # no close: leaving is not an answer
    assert banner.height() == banner_module.HEIGHT
    qtbot.waitUntil(lambda: banner.sliding() is None, timeout=2000)
    host = banner.parentWidget()
    assert banner.geometry().right() + 1 <= host.width() - 1
    assert "key.8" in mode_stage(window).device.ringed()
    assert k8.answer(settings, SERIAL) is None   # showing is not asking


def test_no_banner_when_key_8_is_already_voice(qtbot, tmp_path):
    _gateway, vm, window, _settings = open_window(qtbot, tmp_path)   # stock demo: no factory Profiles
    qtbot.wait(300)
    assert key8(window).state() is S.HIDDEN
    assert window._banners.find(kb.BANNER_KEY) is None


# -- ② ③ change ----------------------------------------------------------------------

def test_change_writes_the_factory_gesture_and_reads_it_back(qtbot, tmp_path, old_space):
    _gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    states = []
    key8(window).state_changed.connect(states.append)
    button(window, "key8VoiceChange").click()
    assert key8(window).state() is S.WRITING
    assert key8(window).banner().text() == kb.TEXT[S.WRITING]
    assert [b.text() for b in key8(window).banner().buttons()] == [kb.KEEP, kb.CHANGING]
    assert not any(b.isEnabled() for b in key8(window).banner().buttons())
    wait_state(qtbot, window, S.CHANGED)
    assert states[:2] == ["writing", "changed"]
    assert factory_key8_on_device(vm)
    assert vm.write_transaction.state is ConfigTransactionState.ACTIVE
    assert not vm.draft.is_dirty
    assert k8.answer(settings, SERIAL) == k8.ANSWER_CHANGED
    banner = key8(window).banner()
    assert banner.text() == kb.TEXT[S.CHANGED]
    assert [b.text() for b in banner.buttons()] == [kb.SET_UP_VOICE]
    assert banner._close is not None
    assert "key.8" not in mode_stage(window).device.ringed()


def test_set_up_voice_opens_the_existing_voice_dialog(qtbot, tmp_path, old_space):
    _gateway, vm, window, _settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    button(window, "key8VoiceChange").click()
    wait_state(qtbot, window, S.CHANGED)
    button(window, "key8VoiceSetUp").click()
    qtbot.waitUntil(lambda: window._voice_setup_dialog is not None, timeout=2000)
    assert key8(window).state() is S.HIDDEN
    window._voice_setup_dialog.reject()


def test_close_after_change_is_quiet_and_never_asks_again(qtbot, tmp_path, old_space):
    _gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    button(window, "key8VoiceChange").click()
    wait_state(qtbot, window, S.CHANGED)
    key8(window).banner()._close.click()
    wait_state(qtbot, window, S.HIDDEN)
    key8(window).refresh()
    assert key8(window).state() is S.HIDDEN


# -- ⑤ keep ----------------------------------------------------------------------------

def test_keep_is_remembered_per_serial_and_goes_by_itself(qtbot, tmp_path, old_space, monkeypatch):
    monkeypatch.setattr(tokens, "BANNER_KEY8_KEPT_HIDE_MS", 300)
    _gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    button(window, "key8VoiceKeep").click()
    assert key8(window).state() is S.KEPT
    assert key8(window).banner().text() == kb.TEXT[S.KEPT]
    assert key8(window).banner().buttons() == []
    assert k8.answer(settings, SERIAL) == k8.ANSWER_KEPT
    assert not factory_key8_on_device(vm)   # nothing written
    assert "key.8" not in mode_stage(window).device.ringed()
    wait_state(qtbot, window, S.HIDDEN, timeout=3000)
    # Unplug and plug back in: asked already, so no banner.
    _gateway.disconnected.emit("演示：设备已从 USB 拔出")
    qtbot.waitUntil(lambda: vm.model.state is not AppState.READY, timeout=2000)
    vm.refresh()
    qtbot.waitUntil(lambda: vm.model.state is AppState.READY, timeout=5000)
    qtbot.wait(200)
    assert key8(window).state() is S.HIDDEN


# -- ④ failure -------------------------------------------------------------------------

def test_failed_write_rolls_the_draft_back_and_can_retry(qtbot, tmp_path, old_space, monkeypatch):
    gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    original = gateway.execute_command
    fail = {"left": 1}

    def execute(command):
        if command.name == "VALIDATE_CONFIG" and fail["left"]:
            fail["left"] -= 1
            from controller_config.protocol.bootstrap import BootstrapError, BootstrapKind
            gateway.command_failed.emit("VALIDATE_CONFIG", BootstrapError(
                BootstrapKind.READ_FAILED, "演示设备拒绝候选配置", "test", error_name="VALIDATION_FAILED"))
            return
        original(command)
    monkeypatch.setattr(gateway, "execute_command", execute)

    button(window, "key8VoiceChange").click()
    wait_state(qtbot, window, S.FAILED)
    banner = key8(window).banner()
    assert banner.text() == kb.TEXT[S.FAILED]
    assert [b.text() for b in banner.buttons()] == [kb.KEEP, kb.RETRY]
    assert all(b.isEnabled() for b in banner.buttons())
    assert not vm.draft.is_dirty                                   # rolled back
    assert vm.write_transaction.state is ConfigTransactionState.IDLE   # the bottom bar does not ask too
    assert k8.answer(settings, SERIAL) is None                     # not "asked"
    assert "key.8" in mode_stage(window).device.ringed()
    button(window, "key8VoiceChange").click()                      # 再试一次
    wait_state(qtbot, window, S.CHANGED)
    assert factory_key8_on_device(vm)


# -- when it waits -------------------------------------------------------------------

def test_waits_for_unsaved_changes_and_comes_back(qtbot, tmp_path, old_space):
    _gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    vm.set_mapping(0, "key.1", "Tab", {"type": "key", "usage": 43, "modifiers": []})
    assert vm.draft.is_dirty
    wait_state(qtbot, window, S.HIDDEN)
    assert k8.answer(settings, SERIAL) is None
    vm.discard_draft()
    wait_state(qtbot, window, S.OFFER)


def test_unplugging_takes_the_banner_and_records_nothing(qtbot, tmp_path, old_space):
    gateway, vm, window, settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    gateway.disconnected.emit("演示：设备已从 USB 拔出")
    wait_state(qtbot, window, S.HIDDEN)
    assert k8.answer(settings, SERIAL) is None
    vm.refresh()
    wait_state(qtbot, window, S.OFFER, timeout=5000)   # asks again next time


def test_waits_behind_banners_already_showing(qtbot, tmp_path, old_space):
    _gateway, vm, window, _settings = open_window(qtbot, tmp_path)
    wait_state(qtbot, window, S.OFFER)
    other = window._banners.notify("设备已连接", timeout_ms=None)
    assert window._banners.banners()[0] is other
    assert window._banners.banners()[-1] is key8(window).banner()


# -- 960 x 640, three languages: one line, nothing cut -------------------------------

@pytest.mark.parametrize("language", [SIMPLIFIED_CHINESE, ENGLISH, JAPANESE])
def test_every_state_fits_one_line_at_960(qtbot, tmp_path, old_space, language):
    _gateway, vm, window, _settings = open_window(qtbot, tmp_path, language=language)
    wait_state(qtbot, window, S.OFFER)
    controller = key8(window)
    for state in (S.OFFER, S.WRITING, S.CHANGED, S.FAILED, S.KEPT):
        controller._show(state)
        banner = controller.banner()
        qtbot.waitUntil(lambda: not banner.changing() and banner.sliding() is None, timeout=3000)
        text = banner._text
        assert text.toolTip() == ""                                       # not cut short
        assert text.fontMetrics().horizontalAdvance(text.text()) <= text.width() + 1
        assert banner.height() == banner_module.HEIGHT
        assert banner.x() >= 0, (language, state, banner.width())
        for each in banner.buttons():
            assert each.fontMetrics().horizontalAdvance(each.text()) <= each.width()


def test_view_model_abandon_needs_a_failed_write(qtbot, tmp_path, old_space):
    _gateway, vm, window, _settings = open_window(qtbot, tmp_path)
    with pytest.raises(ValueError):
        vm.abandon_key8_factory_voice(json.loads(json.dumps(vm.draft.config)))


# -- the refusals have English and Japanese too ------------------------------------------

@pytest.mark.parametrize("language", [ENGLISH, JAPANESE])
def test_refusal_messages_follow_the_interface_language(qtbot, tmp_path, old_space, monkeypatch, language):
    import re

    from controller_config.drafts import LocalDraft
    from controller_config.i18n import translate_ui_text
    from controller_config.transactions import ConfigTransaction

    _gateway, vm, _window, _settings = open_window(qtbot, tmp_path, language=language)
    raised = []

    def refusal(call):
        with pytest.raises(ValueError) as info:
            call()
        raised.append(str(info.value))

    refusal(lambda: k8.factory_voice_config({"voice_action": {"type": "key", "usage": 104}}))
    refusal(lambda: k8.factory_voice_config({"profiles": []}))
    refusal(lambda: vm.abandon_key8_factory_voice({}))                    # nothing failed
    vm._write_transaction = ConfigTransaction(state=ConfigTransactionState.FAILED)
    refusal(lambda: vm.abandon_key8_factory_voice({"not": "the draft"}))  # the draft moved on
    vm._write_transaction = ConfigTransaction()
    monkeypatch.setattr(LocalDraft, "is_dirty", property(lambda _self: True))
    refusal(vm.prepare_key8_factory_voice)                               # unsaved changes first
    assert len(set(raised)) == 5
    for message in raised:
        shown = translate_ui_text(message)
        assert shown != message, (language, message)
        if language == ENGLISH:
            assert not re.search(r"[\u4e00-\u9fff]", shown), shown
