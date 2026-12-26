"""The "没保存上" banner and the capsule's ring (design decision B, ticket design ticket).

No 保存到设备: autosave writes by itself; the banner only comes when a write did
not go through, and the top capsule shows the write.
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QPushButton, QWidget

from controller_config.autosave import AutosaveState as A
from controller_config.autosave import AutosaveStatus
from controller_config.style.sheets import application_stylesheet
from controller_config.views.ui import DeviceStatusCapsule, SaveBanner
from controller_config.views.ui import save_banner as save_banner_module
from controller_config.views.ui.save_banner import SaveBannerKind as K
from controller_config.views.ui.save_banner import banner_kind


@pytest.mark.parametrize(("status", "expected"), [
    (AutosaveStatus(A.IDLE), K.HIDDEN),
    (AutosaveStatus(A.PENDING, "debounce"), K.HIDDEN),
    (AutosaveStatus(A.PENDING, "offline"), K.HIDDEN),   # not a failure
    (AutosaveStatus(A.WRITING), K.HIDDEN),
    (AutosaveStatus(A.WRITTEN), K.HIDDEN),
    (AutosaveStatus(A.FAILED, "failed"), K.FAILED),
    (AutosaveStatus(A.FAILED, "conflict"), K.CONFLICT),
    (AutosaveStatus(A.FAILED, "unknown"), K.UNKNOWN),
])
def test_only_a_failed_write_shows_the_banner(status, expected):
    assert banner_kind(status) is expected


def test_every_state_but_hidden_has_a_look():
    assert set(save_banner_module.LOOKS) == set(K) - {K.HIDDEN}


@pytest.fixture
def host(qtbot):
    widget = QWidget()
    widget.setStyleSheet(application_stylesheet())
    widget.resize(900, 300)
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitExposed(widget)
    return widget


@pytest.fixture
def banner(host):
    return SaveBanner(host)


@pytest.mark.parametrize(("kind", "text", "buttons"), [
    (K.FAILED, "没保存上", ["重试"]),            #, 第 4 件
    (K.CONFLICT, "设备上的设置在别处改过了", ["查看原因"]),
    (K.UNKNOWN, "不确定有没有存进设备", ["查看原因"]),
])
def test_each_state_text_and_buttons(banner, kind, text, buttons):
    from controller_config.i18n import translate_ui_text
    banner.apply(kind)
    assert banner.text() == translate_ui_text(text)
    assert [b.text() for b in banner.buttons()] == [translate_ui_text(t) for t in buttons]
    assert banner.is_shown()


def test_retry_and_details_emit_their_signals(banner, qtbot):
    banner.apply(K.FAILED)
    with qtbot.waitSignal(banner.retry_requested, timeout=500):
        banner.button(save_banner_module.RETRY_BUTTON).click()
    banner.apply(K.CONFLICT)
    with qtbot.waitSignal(banner.details_requested, timeout=500):
        banner.button(save_banner_module.DETAILS_BUTTON).click()


def test_does_not_go_by_itself_but_can_be_closed(banner, qtbot):
    banner.apply(K.FAILED)
    qtbot.wait(300)
    assert banner.is_shown()
    with qtbot.waitSignal(banner.shown_changed, timeout=500):
        banner.findChild(QPushButton, "bannerClose").click()
    assert not banner.is_shown()
    banner.apply(K.FAILED)              # the same failure: stays closed
    assert not banner.is_shown()
    banner.apply(AutosaveStatus(A.WRITING))
    banner.apply(K.FAILED)              # the next failure: back again
    assert banner.is_shown()


def test_goes_away_when_the_write_goes_through(banner, qtbot):
    banner.apply(AutosaveStatus(A.FAILED, "failed"))
    assert banner.is_shown()
    with qtbot.waitSignal(banner.shown_changed, timeout=500):
        banner.apply(AutosaveStatus(A.WRITING))
    assert not banner.is_shown()


def test_never_takes_focus(banner):
    banner.apply(K.FAILED)
    assert not banner.hasFocus()


def test_capsule_ring_follows_the_write(host, qtbot, monkeypatch):
    from controller_config.style import tokens
    monkeypatch.setattr(tokens, "AUTOSAVE_WRITTEN_HOLD_MS", 40)
    capsule = DeviceStatusCapsule(host)
    capsule.show()
    ring, check = capsule.save_ring, capsule.save_check
    assert ring.isHidden() and check.isHidden()
    capsule.set_save_status(AutosaveStatus(A.PENDING, "debounce"))
    assert ring.isVisible() and ring.state() == "running" and ring.value() is None   # chasing
    capsule.set_save_status(AutosaveStatus(A.WRITING))
    assert ring.state() == "running"
    capsule.set_save_status(AutosaveStatus(A.FAILED, "failed", "没保存上"))
    assert ring.state() == "failed"   # orange
    # Offline: grey and still, like the no-device page (第 5 件).
    capsule.set_save_status(AutosaveStatus(A.PENDING, "offline"))
    assert ring.state() == "paused" and not ring.is_animating()
    capsule.set_save_status(AutosaveStatus(A.WRITTEN))
    assert check.isVisible() and check.state() == "ok" and ring.isHidden()
    qtbot.waitUntil(check.isHidden, timeout=1000)   # 2.5 s in the app, then it goes
    capsule.set_save_status(AutosaveStatus(A.IDLE))
    assert ring.isHidden() and check.isHidden()
