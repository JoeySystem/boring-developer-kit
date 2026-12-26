"""0.3.2 最终包：一批文案和显示的错（design ticket 第三节 E，-27-03 第三节第 1～7 条、第 22 条）.

Each test names the item it guards; the wording itself lives in ui_text.json.
"""
from __future__ import annotations

import json
import re
from importlib.resources import files
from types import SimpleNamespace

import pytest

from controller_config.models import AppState
from controller_config.text_catalog import TextCatalog

LANGUAGES = ("zh_CN", "en_US", "ja_JP")


@pytest.fixture(scope="module")
def catalog() -> TextCatalog:
    return TextCatalog.load()


@pytest.fixture(scope="module")
def raw() -> dict:
    return json.loads(files("controller_config.translations").joinpath("ui_text.json").read_text(encoding="utf-8"))


# -- 第 2 条：英日界面不露中文 ---------------------------------------------------------

CJK_ONLY = re.compile(r"[一-鿿]")


@pytest.mark.parametrize("source, english", [
    ("Device Key Sequences", "Device Key macros"),
    ("暖白", "Warm White"),
    ("蓝紫", "Indigo"),
    ("千问办公", "Qwen Work"),
    ("BORING／Codex 共用 · 所有 Profile：⌃ Space", "BORING/Codex shared · All profiles: ⌃ Space"),
    ("BORING／Codex 共用 · 所有 Profile：未设置 · 本地待保存",
     "BORING/Codex shared · All profiles: Not set · Not saved yet"),
    ("豆包（已有手动设置）", "Doubao (set manually)"),
    ("↑ 上 · 代码审查", "↑ Up · 代码审查"),        # the prompt's own name stays the person's text
    ("→ 右 · 未设置", "→ Right · Not Set"),
    ("开发设备，未认证", "Development Device · Unverified"),
    ("0.3.2 开发版（lane-b）· 20261128", "0.3.2 Dev (lane-b) · 20261128"),
])
def test_runtime_sentences_follow_the_language(catalog, source, english):
    assert catalog.translate(source, "en_US") == english


def test_the_eleven_preset_colours_have_english_and_japanese(catalog):
    from controller_config.style import tokens
    for name, _value in tokens.LIGHT_PRESETS:
        for language in ("en_US", "ja_JP"):
            assert catalog.translate(name, language) != name or language == "ja_JP" and name in {"白", "黄", "紫"}
    assert catalog.translate("青", "ja_JP") == "シアン"   # 青 in Japanese would read as blue
    assert catalog.translate("蓝", "ja_JP") == "青"


def test_global_voice_card_says_fang_an_not_profile_in_chinese(catalog):
    assert catalog.translate("当前 Profile · BORING：未设置；没有设备级语音覆盖。", "zh_CN") == \
        "当前方案 · BORING：未设置；没有设备级语音设置。"
    english = catalog.translate("当前 Profile · BORING：未设置；没有设备级语音覆盖。", "en_US")
    assert not CJK_ONLY.search(english), english


def test_use_preset_button_is_translated(catalog):
    assert catalog.translate("使用预设：⌃ Space", "ja_JP") == "プリセットを使う：⌃ Space"


def test_prompt_trigger_suffix_is_translated_on_its_own(catalog):
    assert catalog.translate("当前方案按键：", "en_US") == "Current profile keys: "
    assert catalog.translate("、", "en_US") == ", "


# -- 第 3 条：不露技术词 ----------------------------------------------------------------

TECH = re.compile(r"generation|digest|\bACK\b|GET_CONFIG|FW_STATUS|Schema|schema|payload|CAPABILITIES|"
                  r"prompt_storage|manifest|POSIX|observer|under_key_rgb_count|app-server|\bresult\b|"
                  r"\baction_id\b|\bobject\b|product_id|hardware_ids")

SEEN_BY_USERS = [
    "写入期间连接中断；重连后仅按 generation 与 digest 对账，不会重发",
    "未收到写入 ACK，正在通过设备状态对账；不会自动重试写入",
    "配置已激活，并已通过 GET_CONFIG 读回确认",
    "固件维护期间通信失败，重连后将先读取 FW_STATUS 对账",
    "配置已写入但共享配置 Schema 不可用",
    "共享配置 Schema 不可用",
    "设备没有返回有效的配置 generation",
    "设备没有通过 CAPABILITIES 声明 prompt_storage",
    "配置 payload 摘要不匹配，文件内容不完整或已变更",
    "配置文件根节点必须是 object",
    "配置文件 kind 无效",
    "配置文件 product_id 与 BORING 合同不一致",
    "配置文件 Schema 版本不受支持",
    "配置文件 hardware_ids 无效",
    "配置文件缺少完整 config object",
    "配置内外的 product_id 不一致",
    "配置文件 base_generation 无效",
    "配置文件 base_digest 无效",
    "设备图标响应缺少 result",
    "设备没有返回有效的 under_key_rgb_count",
    "manifest entrypoint 必须使用包内 POSIX 相对路径",
    "manifest entrypoint 必须是扩展包内的 .py 相对路径",
    "manifest 声明了不支持的 observer event：",
    ".zip 扩展包路径必须使用 POSIX 分隔符",
    "Codex app-server 返回了无效响应",
    "Codex app-server 响应中缺少 result",
    "Codex app-server 尚未返回可用的额度窗口",
    "扩展 action 没有留下可用响应时间，已回退默认动作",
    "扩展未在时限内接受 action，已回退默认动作",
    "扩展 action 仲裁已取消",
    "请连接设备并选择一个扩展 action。",
    "自动化 steps 必须是数组",
    "自动化步骤 action_id 或 parameters 类型错误",
    "本地脚本记录必须是 object",
]


@pytest.mark.parametrize("language", LANGUAGES)
def test_messages_people_see_carry_no_protocol_words(catalog, language):
    leaks = {key: catalog.translate(key, language) for key in SEEN_BY_USERS
             if TECH.search(catalog.translate(key, language))}
    assert leaks == {}


# -- 第 4 条：语病和说法打架 -------------------------------------------------------------

@pytest.mark.parametrize("language", LANGUAGES)
def test_helper_pause_line_reads_and_translates(catalog, language):
    from controller_config import prompt_device
    source = inspect_pause_sentence(prompt_device)
    text = catalog.translate(source, language)
    assert "正在读取提示词库完成" not in text
    if language == "en_US":
        assert not CJK_ONLY.search(text), text
    if language == "ja_JP":
        assert "读取" not in text, text


def inspect_pause_sentence(module) -> str:
    """The sentence the menu bar shows while the prompt library is read."""
    import inspect
    code = inspect.getsource(module)
    assert '_pause_listener_for_device_operation("读取提示词库")' in code
    return "助手暂时暂停；读取提示词库完成后会自动恢复监听"


def test_conflict_sentence_names_the_buttons(catalog):
    for language in LANGUAGES:
        sentence = catalog.translate("设备配置已变化；已读取最新配置，本地草稿已保留，请选择保留改动或采用设备配置", language)
        assert catalog.translate("用我的改动", language) in sentence
        assert catalog.translate("用设备上的", language) in sentence


def test_errors_call_it_custom_action_and_the_tab_prompt(catalog):
    assert "自定义动作" in catalog.translate("内置自动化加载失败", "zh_CN")
    assert "自动化" not in catalog.translate("自动化 steps 必须是数组", "zh_CN")
    assert "Prompt 页" in catalog.translate("请先在快捷提示词页读取设备提示词，完成后再启用。", "zh_CN")


def test_status_light_tip_matches_the_split_lights_rule(catalog):
    assert "Codex" not in catalog.translate("状态灯由 Codex 自动控制。", "zh_CN")


def test_lighting_page_note_matches_the_split_lights_rule(catalog):
    #：灯光页那句还说「由 Codex 自动控制」，和分灯对不上，三语都改。
    from controller_config.views import preferences_editor
    import inspect
    source = next(line for line in inspect.getsource(preferences_editor).splitlines()
                  if "不带键号的 6 颗是状态灯" in line).split('"')[1]
    assert "自动控制" not in source and "AI 状态灯" in source
    for language in LANGUAGES:
        text = catalog.translate(source, language)
        assert text != source or language == "zh_CN"
        assert "controlled by Codex" not in text and "Codex が自動で制御" not in text
    # 定中英两句，日文保留校对后的原句；
    # 0.3.3 把「Claude 和豆包」改成「桌面 AI」，三语同改。
    assert source == "不带键号的 6 颗是状态灯，显示 Codex 和桌面 AI 的对话状态；想留几颗给 Codex，到 设置 → AI 状态灯 里点选。"
    assert catalog.translate(source, "en_US") == (
        "The 6 unnumbered keys are status lights for Codex and desktop AI conversations. "
        "To keep some for Codex, pick them in Settings → AI status lights.")
    assert catalog.translate(source, "ja_JP") == (
        "番号のない 6 つのキーはステータスライトで、Codex とデスクトップ AI の会話の状態を表示します。"
        "Codex 用にするライトは 設定 → AI ステータスライト で選べます。")


def test_claude_hint_names_the_button_it_really_has(catalog):
    from controller_config import claude_hooks
    for source in (claude_hooks.MISSING_TARGET_WARNING, claude_hooks.ELSEWHERE_NOTE):
        for language in LANGUAGES:
            text = catalog.translate(source, language)
            assert catalog.translate("修复", language) in text
            assert "修复状态灯" not in text and "Repair Status Lights" not in text


# -- 第 5 条：不叫人看没有入口的详情 ------------------------------------------------------

@pytest.mark.parametrize("language", LANGUAGES)
def test_write_failure_does_not_send_people_to_missing_details(catalog, language):
    text = catalog.translate("设备校验未完成，配置尚未保存，请查看详情后重试。", language)
    assert "详情" not in text and "details" not in text and "詳細" not in text


# -- 第 6 条：该显示的显示 ----------------------------------------------------------------

def test_home_image_reset_says_it_worked(qtbot, contract):
    from controller_config.screen_icon_transfer import ScreenIconTransfer
    from controller_config.views.screen_icon_editor import ScreenIconDraft, ScreenIconEditor
    transfer = ScreenIconTransfer(contract, lambda command: None)
    transfer.supported = transfer.writable = True
    editor = ScreenIconEditor(ScreenIconDraft())
    qtbot.addWidget(editor)
    editor.bind_transfer(transfer)
    transfer._operation = "reset"
    transfer.metadata = {"revision": 2, "source": "default", "target": "normal_home", "format": "rgb565_le",
                         "width": 128, "height": 128, "total_bytes": 0}
    transfer._verify()
    assert transfer.verified_reset
    assert not editor.transfer_status.isHidden()
    assert editor.transfer_status.text() == "已恢复默认图标"
    # The next operation starts quiet again.
    transfer._start("read", None)
    assert not transfer.verified_reset


def test_bluetooth_failure_that_knows_the_next_step_says_it_up_front(monkeypatch):
    from PySide6.QtSerialPort import QSerialPort
    from controller_config.protocol.bootstrap import BootstrapKind
    from controller_config.transport import ble
    failures = []

    class Channel:
        opened_once = False
        retryable_connection_error = False

        @staticmethod
        def errorString() -> str:
            return ble.FIRMWARE_LACKS_BLE_CONFIG

    monkeypatch.setattr(ble, "BleChannel", Channel)
    worker = SimpleNamespace(_closing=False, _session=None, _serial=Channel(),
                             disconnected=SimpleNamespace(emit=lambda *a: None),
                             failure=SimpleNamespace(emit=lambda *a: failures.append(a)),
                             close=lambda: None)
    ble.BleWorker._on_serial_error(worker, QSerialPort.ResourceError)
    assert failures == [(BootstrapKind.READ_FAILED, ble.FIRMWARE_LACKS_BLE_CONFIG, ble.FIRMWARE_LACKS_BLE_CONFIG)]


# -- 第 7 条：小毛病 ----------------------------------------------------------------------

def test_doubao_block_cuts_the_busy_sentence_even_without_a_space(qtbot):
    from controller_config.viewmodels import desktop_agents as link_codes
    from controller_config.views.desktop_agent_settings import STATUS_TEXT
    sentence = STATUS_TEXT[link_codes.DEVICE_BUSY]
    assert "）·" in sentence   # the source has no space before the dot
    head = re.split(r"\s*·\s*", sentence, maxsplit=1)[0].strip()
    assert head == "设备暂时不接受灯的状态（只读或忙）"


@pytest.mark.parametrize("state, wanted", [
    (AppState.MULTIPLE_DEVICES, "一次只能连一台"),
    (AppState.AUTHENTICITY_FAILED, "没有通过认证"),
    (AppState.INCOMPATIBLE, "对不上"),
])
def test_no_device_page_second_line_matches_the_first(state, wanted):
    from controller_config.views.connection_progress import REST_DETAIL
    assert wanted in REST_DETAIL[state]
    assert "插入 USB" not in REST_DETAIL[state]


def test_rest_detail_lines_are_translated(catalog):
    from controller_config.views.connection_progress import REST_DETAIL
    for line in REST_DETAIL.values():
        for language in ("en_US", "ja_JP"):
            assert catalog.translate(line, language) != line


# -- 第 22 条：残留键清掉 ------------------------------------------------------------------

def test_residual_keys_are_gone(raw):
    gone = ["设备配置已变化", "保存本地草稿", "导入自动化", "导出自动化", "内置自动化", "LIGHT", "HAPTIC",
            "SCREEN", "EVENTS", "AUTOMATION", "正式版", "删除自动化"]
    assert [key for key in gone if key in raw["messages"]] == []
    # Two stay: 信任状态 is a fragment of the device.trust_detail rule, and 豆包联动 is the
    # label of a dev build, translated inside "0.2.10 开发版（豆包联动）· 日期".
    assert "信任状态" in raw["messages"] and "豆包联动" in raw["messages"]
