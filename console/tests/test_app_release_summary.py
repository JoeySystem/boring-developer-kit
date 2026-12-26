from __future__ import annotations

import json

import pytest

from controller_config import __version__
from controller_config.app_release_summary import load_app_release_summary
from controller_config.i18n import ENGLISH, JAPANESE, SIMPLIFIED_CHINESE


def test_packaged_release_summary_matches_the_app_and_stays_customer_facing() -> None:
    developer_terms = {
        "api", "build_id", "commit", "git", "manifest", "qt", "thread",
        "接口", "构建编号", "提交记录", "线程",
    }

    for language in (SIMPLIFIED_CHINESE, ENGLISH, JAPANESE):
        summary = load_app_release_summary(language)

        assert summary.version == __version__
        assert 1 <= len(summary.highlights) <= 4
        joined = " ".join(summary.highlights).casefold()
        assert not any(term in joined for term in developer_terms)


def test_release_summary_for_another_version_is_rejected(tmp_path) -> None:
    path = tmp_path / "app-release-summary.json"
    path.write_text(
        json.dumps(
            {
                "version": "0.0.0",
                "highlights": {
                    language: ["Customer-facing improvement"]
                    for language in (SIMPLIFIED_CHINESE, ENGLISH, JAPANESE)
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="does not match"):
        load_app_release_summary(SIMPLIFIED_CHINESE, path)


@pytest.mark.skip(reason="社区版更新摘要不提 WorkBuddy（不含该联动）")
def test_0_3_5_summary_names_this_versions_changes():
    # 0.3.5 (Windows only): WorkBuddy lights on Windows, the light-count status line, and
    # that PCs still on 0.3.2/0.3.3 install by hand once (their updater can't, desktop-updates.md).
    text = " ".join(load_app_release_summary("zh_CN").highlights)
    for words in ("Windows", "WorkBuddy 状态灯", "Settings → AI 状态灯", "蓝、橙、绿、白",
                  "跳到那条对话", "共 6 颗", "0.3.2、0.3.3", "手动安装一次"):
        assert words in text, words
    english = " ".join(load_app_release_summary("en_US").highlights)
    for words in ("WorkBuddy status lights", "Windows", "Settings → AI status lights",
                  "press a lit key", "6 lights", "one-time manual install"):
        assert words in english, words
    japanese = " ".join(load_app_release_summary("ja_JP").highlights)
    for words in ("WorkBuddy ステータスライト", "Windows", "AI ステータスライト", "6 個", "手動でインストール"):
        assert words in japanese, words
