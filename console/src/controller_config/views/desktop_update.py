"""Non-modal update controls and the local workspace handoff across restart.

No strip at the bottom of the window any more: nothing appears in the window's
bottom corners. Where each reminder went:

    有新版本 / 下载中 / 检查失败   the Settings tab, and the 电脑软件 card in
                                  设置 → 更新: its status line (an orange triangle
                                  on a failure), its corner pill (检查应用更新 /
                                  下载更新 / 取消下载 / 重新检查 / 重启并更新) and
                                  稍后提醒 next to the line
    准备好了                       the card's pill turns into the orange 重启并更新;
                                  away from 设置 → 更新 a banner slides in on the right
    更新后留了草稿                 a banner on the right that stays: 恢复草稿, and
                                  导出保留的工作区… in its ··· menu
    恢复完                         a green-check banner that goes by itself
    重启被拦下                     a dialog with the reason; its main button does
                                  the concrete next step

macOS (Sparkle) and Windows report through the same `UpdateStatus`, so both move.
"""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlparse
from xml.etree import ElementTree

from PySide6.QtCore import QObject, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton

from controller_config.views.ui import notice
from controller_config.build_identity import BuildIdentity
from controller_config.desktop_update import UpdateStatus, default_desktop_update_source
from controller_config import __version__
from controller_config.update_reminders import UpdateReminders
from controller_config.i18n import SKIP_TRANSLATION_PROPERTY
from controller_config.models import AppState
from controller_config.update_recovery import UpdateRecoveryStore
from controller_config.transactions import ConfigTransactionState
from controller_config.views.actions import ActionsPage
from controller_config.views.workflows import WorkflowPage
from controller_config.views.automation import AutomationEditingState, AutomationPage
from controller_config.views.preferences_editor import PreferencesEditor
from controller_config.style import tokens
from controller_config.views.ui.banner import Banner
from controller_config.views.ui.visibility import set_shown
from controller_config.views.ui.menu import Menu
from controller_config.views.ui.progress_ring import ProgressRing
from controller_config.views.ui.status_icon import StatusIcon

# The card's corner pill and the controls next to its status line (main_window builds them).
CARD = 'desktopUpdateCard'
CARD_ACTION = 'checkDesktopUpdate'
CARD_SNOOZE = 'snoozeDesktopUpdate'
CARD_MESSAGE = 'desktopUpdateInlineMessage'
CARD_PROGRESS = 'desktopUpdateInlineProgress'
CARD_FAILED = 'desktopUpdateInlineFailed'
READY_BANNER = 'desktopUpdateReadyBanner'
RECOVERY_BANNER = 'desktopUpdateRecoveryBanner'
DONE_BANNER = 'desktopUpdateRecoveredBanner'
LAUNCH_FAILED_BANNER = 'desktopUpdateLaunchFailedBanner'
UNFINISHED_BANNER = 'desktopUpdateUnfinishedBanner'
# Windows: where a hand install comes from when the in-app update cannot finish.
OFFICIAL_DOWNLOAD_PAGE = 'https://boringconcept.com/guide/#download'

NETWORK_REASON = '暂时连不上更新服务，请检查网络后重试。'
# Windows says "检查更新失败：<the system's English reason>"; checking and downloading
# fail for want of a network, so those get our sentence instead.
_NETWORK_HEADS = {'检查更新失败', '更新下载失败'}


def _has_cjk(text: str) -> bool:
    return any('\u4e00' <= ch <= '\u9fff' for ch in text)


def friendly_reason(message: str) -> str:
    """Our own words for a failure: Sparkle and the network stack report in
    English ("The request timed out."); a Chinese sentence keeps only its
    Chinese part ("无法保存安装包：[Errno 28] …" → "无法保存安装包")."""
    message = (message or '').strip()
    if not message:
        return ''
    if not _has_cjk(message):
        return NETWORK_REASON
    head, sep, tail = message.partition('：')
    if sep and not _has_cjk(tail):
        return NETWORK_REASON if head in _NETWORK_HEADS else head
    return message


def _official_download_source(platform: str | None = None) -> dict:
    try:
        config = default_desktop_update_source()
    except (OSError, UnicodeError, ValueError, TypeError):
        return {}
    platform_key = {'darwin': 'macos', 'win32': 'windows'}.get(
        platform or sys.platform
    )
    sources = config.get('official_download_sources', {}) if isinstance(config, dict) else {}
    selected = sources.get(platform_key, {}) if isinstance(sources, dict) else {}
    return selected if isinstance(selected, dict) else {}


def _official_download_feed_url(source: dict) -> str:
    feed_url = str(source.get('feed_url', '')).strip()
    parsed_feed = urlparse(feed_url)
    if parsed_feed.scheme != 'https' or not parsed_feed.hostname:
        raise ValueError('官方下载源尚未配置。')
    return feed_url


def _resolve_official_download_url(source: dict, payload: bytes) -> str:
    if source.get('format') == 'sparkle':
        root = ElementTree.fromstring(payload)
        enclosure = root.find('.//enclosure')
        package_url = enclosure.get('url', '') if enclosure is not None else ''
    elif source.get('format') == 'json':
        document = json.loads(payload)
        package_url = document.get('url', '') if isinstance(document, dict) else ''
    else:
        raise ValueError('官方下载源格式不可用。')
    parsed_package = urlparse(package_url)
    if (
        parsed_package.scheme != 'https'
        or not parsed_package.hostname
        or parsed_package.username
        or parsed_package.password
    ):
        raise ValueError('官方下载地址不可用。')
    return package_url


def _download_percent(status) -> int | None:
    """0..100 while the size is known; None ("还不知道多久") otherwise and while verifying."""
    if status.state == 'downloading' and status.total > 0:
        return min(100, max(0, int(status.received * 100 / status.total)))
    return None


class DesktopUpdateUi(QObject):
    def __init__(
        self,
        window,
        *,
        build_identity: BuildIdentity,
        store=None,
        confirm_official_switch=None,
        official_url_resolver=None,
        official_network=None,
        url_opener=None,
        open_failure_notifier=None,
        unfinished_update=None,
    ):
        super().__init__(window)
        self.window = window
        self.vm = window._view_model
        self.build_identity = build_identity
        self.store = store or UpdateRecoveryStore()
        self._confirm_official_switch = (
            confirm_official_switch or self._confirm_official_switch_dialog
        )
        self._official_url_resolver = official_url_resolver
        self._official_network = official_network
        self._official_download_reply = None
        self._url_opener = url_opener or QDesktopServices.openUrl
        self._open_failure_notifier = (
            open_failure_notifier or self._show_official_download_failure
        )
        self.official_download_source = _official_download_source()
        self.updater = None
        self.status = UpdateStatus()
        self.restart_prepared = False
        self._restoring = False
        self._pending = None
        self._recovery_message = ''
        self._recovery_error = False
        self.reminders = UpdateReminders()
        self.reminders.clear_target('app', __version__)
        self._manual_pending = False
        self._manual_result = None
        self._user_operation = False
        self._text = ''
        self._line_visible = False
        self._action_text = '检查应用更新'
        self._action_role = 'secondary'
        self._action_enabled = True
        self._action_visible = True
        self._snooze_visible = False
        self._failed = False
        self._ready_banner: Banner | None = None
        self._recovery_banner: Banner | None = None
        self._ready_banner_closed = False
        self._launch_failed_banner: Banner | None = None
        self._launch_failed_banner_closed = False
        if unfinished_update is None and sys.platform == 'win32':
            from controller_config.desktop_update_windows import take_unfinished_update
            unfinished_update = take_unfinished_update
        self._unfinished_update = unfinished_update
        self._restart_wait = QTimer(self)
        self._restart_wait.setInterval(500)
        self._restart_wait.timeout.connect(self._restart_when_free)
        self._restart_wait_left = 0
        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(60000)
        self._reminder_timer.timeout.connect(lambda: self.show_status(self.status))
        self._restore_signal_connected = False
        self.vm.changed.connect(self.refresh_location)
        window._language_manager.language_changed.connect(lambda *_: self.show_status(self.status))
        try:
            self._pending = self.store.load()
            if self._pending:
                self._recovery_message = '已保留更新前的草稿；连接原设备后恢复。'
                self.vm.changed.connect(self._schedule_restore)
                window._connection_fade.finished.connect(self._schedule_restore)
                self._restore_signal_connected = True
        except (OSError, ValueError) as exc:
            self._recovery_error = True
            self._recovery_message = f'更新草稿暂无法恢复：{exc}'
        self.show_status(self.status)
        if self._pending:
            QTimer.singleShot(0, self.restore_if_ready)
        if self._unfinished_update is not None:
            QTimer.singleShot(0, self._report_unfinished_update)

    def attach(self, updater):
        self.updater = updater
        updater.changed.connect(self.show_status)

    def check(self):
        if self.updater is not None:
            if self.status.state in {'checking', 'downloading', 'verifying', 'ready', 'installing'}:
                if self.status.state == 'checking':
                    self._manual_pending = True
                self.show_status(self.status, force=True)
                return
            self._manual_pending = True
            self.updater.check()
            self.show_status(getattr(self.updater, 'status', self.status), force=True)

    def show_status(self, status, *, force=False):
        signature = (status.state, status.version, status.message, status.retry_action)
        if status.state == 'checking':
            self._manual_result = None
            self._user_operation = False
        elif self._manual_pending and not force and status.state in {
            'current', 'failed', 'available', 'unconfigured', 'custom', 'dev', 'unavailable'
        }:
            # Sparkle starts asynchronously; repainting the old status after
            # check() returns is not the response to this manual request.
            self._manual_result = signature
            self._manual_pending = False
        manual = self._manual_pending or self._manual_result == signature
        if status.state in {'idle', 'current', 'available'}:
            self._user_operation = False
        self.status = status
        if self.restart_prepared and status.state in {'failed', 'ready', 'available', 'idle', 'current'}:
            self.restart_prepared = False
            self.window.setEnabled(True)
        tr = self.window._language_manager.translate
        texts = {
            'unconfigured': '此安装包尚未配置在线更新。',
            'custom': '自定义版本不使用官方软件自动更新。',
            'dev': '开发版不检查、不下载软件更新。',
            'unavailable': '构建信息不可用，已停用软件更新。',
            'idle': '检查应用更新', 'checking': '正在检查应用更新…',
            'current': '软件：当前已是最新版本', 'available': '有新版本 {version}',
            'downloading': '正在下载 {version}，可继续使用',
            'verifying': '正在验证并准备更新…', 'ready': '更新已准备好，重启后生效',
            'installing': '正在重启并更新…', 'failed': '更新未完成，可稍后重试',
        }
        source = texts.get(status.state, '应用更新')
        if status.state == 'unconfigured' and status.message:
            source = status.message or source
        text = tr(source)
        if status.state in {'available', 'downloading'}:
            text = text.format(version=status.version)
        if status.state == 'downloading' and status.total > 0:
            text += f'  {status.received / 1048576:.1f} / {status.total / 1048576:.1f} MB'
        failed = status.state == 'failed' or bool(status.retry_action)
        if failed:
            reason = tr(friendly_reason(status.message))
            text = tr('更新未完成')
            if reason:
                text += '\n' + reason
        self._text = text
        self._failed = failed
        action_text = {'available': '下载更新', 'ready': '重启并更新',
                       'downloading': '取消下载', 'failed': '重新检查'}.get(status.state, '检查应用更新')
        if status.retry_action:
            action_text = {'download': '重试下载', 'install': '重试安装', 'check': '重新检查'}[status.retry_action]
        self._action_text = action_text
        self._action_role = 'primary' if status.state == 'ready' else 'secondary'
        self._action_visible = status.state not in {'verifying', 'installing'}
        self._action_enabled = status.state != 'checking'
        if status.state == 'current':
            self.reminders.clear_target('app', __version__)
        paused = self.reminders.is_snoozed('app', status.version)
        reminder_waiting = status.state == 'available' and paused
        if reminder_waiting and not self._reminder_timer.isActive():
            self._reminder_timer.start()
        elif not reminder_waiting and self._reminder_timer.isActive():
            self._reminder_timer.stop()
        self._snooze_visible = status.state == 'available' and not paused
        visible = force or manual
        visible = visible or status.state in {'downloading', 'verifying', 'ready', 'installing'}
        visible = visible or (status.state == 'available' and (not paused or manual or force))
        visible = visible or (status.state in {'failed', 'unconfigured'} and self._user_operation)
        self._line_visible = visible
        notice = status.state in {'downloading', 'verifying', 'ready', 'installing'}
        notice = notice or (status.state == 'available' and (not paused or manual or force))
        detail = text
        if status.state == 'available':
            detail += '\n' + tr('进入更新页下载；准备完成后，由你决定何时重启。')
        if status.state == 'downloading' and status.total > 0:
            detail += f' {int(status.received * 100 / status.total)}%'
        navigation_progress = None
        if status.state == 'downloading':
            navigation_progress = (
                min(100, max(0, int(status.received * 100 / status.total)))
                if status.total > 0 else -1
            )
        self.window._nav_buttons['settings'].set_update_notice(
            desktop=status.state if notice else '', detail=detail,
            progress=navigation_progress,
        )
        if status.state != 'ready':
            self._ready_banner_closed = False
        self._refresh_card()
        self.refresh_location()
        self._refresh_recovery_banner()
        if status.state == 'available' and paused and not manual and not force and self.updater is not None:
            # Release Sparkle's active offer so its scheduler can find later
            # versions. Windows cancel is a no-op at the available stage.
            self.updater.cancel()

    # -- what the window shows -------------------------------------------------

    @property
    def text(self) -> str:
        """The 电脑软件 card's status line (also when the card is not built)."""
        return self._text

    @property
    def action_text(self) -> str:
        """The card's corner pill, in the current language."""
        return self.window._language_manager.translate(self._action_text)

    def populate_card(self, *, message: QLabel, ring: ProgressRing | None = None,
                      action: QPushButton | None = None, snooze: QPushButton | None = None,
                      failed: StatusIcon | None = None) -> None:
        """Fill the 设置 → 更新 "电脑软件" card's parts from the current status."""
        tr = self.window._language_manager.translate
        message.setText(self._text)
        message.setToolTip(self._text)
        # set_shown: the settings card fills these before they are in the window.
        set_shown(message, self._line_visible)
        if ring is not None:
            ring.set_value(_download_percent(self.status))
            set_shown(ring, self._line_visible and self.status.state in {'downloading', 'verifying'})
        if failed is not None:
            set_shown(failed, self._line_visible and self._failed)
        if action is not None:
            action.setText(tr(self._action_text))
            set_shown(action, self._action_visible)
            action.setEnabled(self._action_enabled)
            # The settings card's pill is styled by wallRole (primary = the orange one, plain
            # otherwise); other buttons go by role (: 重启并更新 stayed outlined).
            key, value = 'role', self._action_role
            if action.property('wallRole') is not None:
                key, value = 'wallRole', 'primary' if self._action_role == 'primary' else 'plain'
            if action.property(key) != value:
                action.setProperty(key, value)
                action.style().unpolish(action)
                action.style().polish(action)
        if snooze is not None:
            snooze.setText(tr('稍后提醒'))
            snooze.setToolTip(tr('同一版本 24 小时内不再主动提醒，仍可手动检查。'))
            set_shown(snooze, self._snooze_visible)

    def _refresh_card(self) -> None:
        w = self.window
        for message in w.findChildren(QLabel, CARD_MESSAGE):
            card = message.parentWidget()
            while card is not None and card.objectName() != CARD:
                card = card.parentWidget()
            card = card or message.parentWidget()
            self.populate_card(
                message=message,
                ring=next(iter(card.findChildren(ProgressRing, CARD_PROGRESS)), None),
                action=next(iter(card.findChildren(QPushButton, CARD_ACTION)), None),
                snooze=next(iter(card.findChildren(QPushButton, CARD_SNOOZE)), None),
                failed=next(iter(card.findChildren(StatusIcon, CARD_FAILED)), None),
            )

    def card_action(self) -> None:
        """The card's corner pill: check, download, cancel, retry or restart."""
        if self.updater is not None and self.status.state == 'downloading':
            self.updater.cancel()
        else:
            self.activate()

    def _on_updates_page(self) -> bool:
        return (self.vm.page == 'settings'
                and getattr(self.window, '_settings_section', '') in {'system', 'updates'})

    def refresh_location(self, *_):
        """准备好了: away from 设置 → 更新 a banner on the right says so."""
        want = (self.status.state == 'ready' and not self.status.retry_action
                and not self._ready_banner_closed
                and not self._on_updates_page() and not self.restart_prepared)
        banners = getattr(self.window, '_banners', None)
        if banners is None:
            return
        self._refresh_launch_failed_banner()
        if want and self._ready_banner is None:
            banner = Banner('更新已准备好', state='wait', closable=True, key=READY_BANNER,
                            object_name=READY_BANNER)
            restart = banner.add_button('重启并更新', 'primary', object_name='restartDesktopUpdate')
            restart.clicked.connect(self.activate)
            banner.dismissed.connect(lambda b=banner: self._ready_banner_gone(b, closed=True))
            self._ready_banner = banners.show(banner)
        elif not want and self._ready_banner is not None:
            banner, self._ready_banner = self._ready_banner, None
            banner.dismiss()

    def _refresh_launch_failed_banner(self) -> None:
        """The updater did not start: say so wherever the user is, with 重试安装 and the website."""
        banners = getattr(self.window, '_banners', None)
        if banners is None:
            return
        failed = self.status.state == 'ready' and self.status.retry_action == 'install'
        if not failed:
            self._launch_failed_banner_closed = False
        want = failed and not self._launch_failed_banner_closed
        if want and self._launch_failed_banner is None:
            banner = Banner('无法启动更新程序', state='error', closable=True, key=LAUNCH_FAILED_BANNER,
                            object_name=LAUNCH_FAILED_BANNER)
            retry = banner.add_button('重试安装', 'primary', object_name='retryDesktopUpdateInstall')
            retry.clicked.connect(self.activate)
            website = banner.add_button('官网下载', 'secondary', object_name='openDesktopUpdateWebsite')
            website.clicked.connect(self.open_official_download_page)
            banner.dismissed.connect(lambda b=banner: self._launch_failed_banner_gone(b))
            self._launch_failed_banner = banners.show(banner)
        elif not want and self._launch_failed_banner is not None:
            banner, self._launch_failed_banner = self._launch_failed_banner, None
            banner.dismiss()

    def _launch_failed_banner_gone(self, banner) -> None:
        if banner is self._launch_failed_banner:
            # Closed by the user: stays closed until this failure is over (the card still says it).
            self._launch_failed_banner = None
            self._launch_failed_banner_closed = True

    def open_official_download_page(self) -> None:
        self._url_opener(QUrl(OFFICIAL_DOWNLOAD_PAGE))

    def _report_unfinished_update(self) -> None:
        """Windows: the last in-app update quit for a version that is not the one running now."""
        try:
            target = self._unfinished_update()
        except Exception:
            return
        banners = getattr(self.window, '_banners', None)
        if not target or banners is None:
            return
        banner = Banner('更新没有装上，请从官网下载安装', state='error', closable=True,
                        key=UNFINISHED_BANNER, object_name=UNFINISHED_BANNER)
        website = banner.add_button('官网下载', 'primary', object_name='openUnfinishedUpdateWebsite')
        website.clicked.connect(self.open_official_download_page)
        banners.show(banner)

    def _ready_banner_gone(self, banner, *, closed: bool) -> None:
        if banner is self._ready_banner:
            self._ready_banner = None
            self._ready_banner_closed = closed

    def _refresh_recovery_banner(self) -> None:
        """更新后留了草稿: a banner on the right that stays until it is dealt with."""
        banners = getattr(self.window, '_banners', None)
        if banners is None:
            return
        want = bool(self._pending) or self._recovery_error
        if not want:
            if self._recovery_banner is not None:
                banner, self._recovery_banner = self._recovery_banner, None
                banner.dismiss()
            return
        text = self._recovery_message or '已保留更新前的草稿；连接原设备后恢复。'
        state = 'error' if self._recovery_error else 'wait'
        banner = self._recovery_banner
        if banner is not None and banner.text() == self.window._language_manager.translate(text):
            return
        banner = Banner(text, state=state, closable=True, key=RECOVERY_BANNER, object_name=RECOVERY_BANNER)
        if self._pending:
            restore = banner.add_button('恢复草稿', 'primary', object_name='restoreUpdateWorkspace')
            restore.clicked.connect(self.restore_if_ready)
        more = banner.add_button('···', 'secondary', object_name='updateWorkspaceMore')
        more.setAccessibleName(self.window._language_manager.translate('更多'))
        more.clicked.connect(lambda _checked=False, button=more: self._recovery_menu(button))
        banner.dismissed.connect(lambda b=banner: self._recovery_banner_gone(b))
        self._recovery_banner = banners.show(banner)

    def _recovery_banner_gone(self, banner) -> None:
        if banner is self._recovery_banner:
            self._recovery_banner = None

    def _recovery_menu(self, button: QPushButton) -> None:
        menu = Menu(button)
        export = menu.addAction(self.window._language_manager.translate('导出保留的工作区…'),
                                self.export_saved_workspace)
        export.setObjectName('exportUpdateWorkspace')
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    def _show_done(self, text: str) -> None:
        """恢复完: a green check that goes by itself ('s hold)."""
        banners = getattr(self.window, '_banners', None)
        if banners is not None:
            banners.show(Banner(text, state='ok', closable=True, key=DONE_BANNER, object_name=DONE_BANNER,
                                timeout_ms=tokens.AUTOSAVE_WRITTEN_HOLD_MS))

    def switch_to_official(self) -> bool:
        """Open the official installer page without changing this DIY session."""

        if self.build_identity.allows_official_updates or self.build_identity.is_dev_build:
            return False
        message = self.window._language_manager.translate(
            '官方版不包含你的自定义修改。DIY 程序、源码和数据会保留；需要的配置或扩展可另行导入。'
        )
        if not self._confirm_official_switch(message):
            return False
        opened = False
        try:
            if self._official_url_resolver is not None:
                package_url = self._official_url_resolver(
                    self.official_download_source
                )
                opened = bool(self._url_opener(QUrl(package_url)))
            else:
                if self._official_download_reply is not None:
                    return False
                feed_url = _official_download_feed_url(
                    self.official_download_source
                )
                if self._official_network is None:
                    self._official_network = QNetworkAccessManager(self)
                reply = self._official_network.get(
                    QNetworkRequest(QUrl(feed_url))
                )
                self._official_download_reply = reply
                reply.finished.connect(
                    lambda current=reply: self._finish_official_download_lookup(
                        current
                    )
                )
                return True
        except (
            ElementTree.ParseError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            opened = False
        if not opened:
            self._open_failure_notifier(
                self.window._language_manager.translate(
                    '暂时无法获取官方安装包，请重试。'
                )
            )
            return False
        return True

    def _finish_official_download_lookup(self, reply) -> None:
        if reply is not self._official_download_reply:
            return
        self._official_download_reply = None
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                raise OSError(reply.errorString())
            package_url = _resolve_official_download_url(
                self.official_download_source,
                bytes(reply.readAll()),
            )
            if not self._url_opener(QUrl(package_url)):
                raise OSError('browser rejected the download URL')
        except (
            ElementTree.ParseError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            self._open_failure_notifier(
                self.window._language_manager.translate(
                    '暂时无法获取官方安装包，请重试。'
                )
            )
        finally:
            reply.deleteLater()

    def _confirm_official_switch_dialog(self, message: str) -> bool:
        return notice.choose(
            self.window, '切换到官方版本', message,
            [('cancel', '取消'), ('open', '下载官方版本')],
            default='open', escape='cancel',
        ) == 'open'

    def _show_official_download_failure(self, message: str) -> None:
        notice.notify(
            self.window,
            self.window._language_manager.translate('切换到官方版本'),
            message,
        )

    def populate_inline_status(self, label: QLabel) -> None:
        self.populate_card(message=label)

    def populate_inline_progress(self, ring: ProgressRing) -> None:
        """The small ring beside the status line in the Settings "电脑软件" card."""
        ring.set_value(_download_percent(self.status))
        ring.setVisible(self._line_visible and self.status.state in {'downloading', 'verifying'})

    def snooze_update(self):
        if self.status.state != 'available':
            return
        self.reminders.snooze('app', self.status.version)
        self._manual_result = None
        self._manual_pending = False
        self.show_status(self.status)

    def export_saved_workspace(self):
        path, _ = QFileDialog.getSaveFileName(
            self.window, self.window._language_manager.translate('导出保留的工作区'),
            'BORING-update-workspace.json', 'JSON (*.json)',
        )
        if not path:
            return
        try:
            if Path(path).resolve() == self.store.path.resolve():
                raise ValueError('请选择其他文件位置，以保留导出的工作区。')
            shutil.copyfile(self.store.path, path)
            self.store.clear()
        except (OSError, ValueError) as exc:
            self._recovery_message = f'导出未完成，原工作区仍保留：{exc}'
        else:
            self._pending = None
            self._disconnect_restore_signal()
            self._recovery_error = False
            self._recovery_message = ''
            self._show_done('工作区已导出；停止自动恢复，可以继续更新。')
        self.show_status(self.status)

    def activate_navigation(self):
        self.window._select_settings_section('updates')
        if self.vm.page == 'settings':
            self.show_status(self.status, force=True)

    def activate(self):
        if self.updater is None:
            return
        if self.status.retry_action:
            self._user_operation = True
            self.updater.retry()
        elif self.status.state == 'available':
            self._user_operation = True
            self.updater.download()
        elif self.status.state == 'ready':
            self._user_operation = True
            self.updater.install()
        else:
            self.check()

    def _confirm_ready_update_quit(self) -> str:
        return notice.choose(
            self.window, "更新已下载",
            "软件更新已准备好。退出前可以直接安装，无需下次重新下载。",
            [("cancel", "取消"), ("discard", "放弃本次更新并退出"), ("install", "退出并安装更新")],
            default="install", escape="cancel",
        )

    def handle_close_request(self) -> bool:
        """Resolve a staged update before a real application quit.

        Returning False keeps the current close event from racing Sparkle's
        installer-triggered quit or from discarding the staged package.
        """
        if self.status.state != "ready" or self.updater is None:
            return True
        choice = self._confirm_ready_update_quit()
        if choice == "install":
            self.updater.install()
            return False
        if choice == "discard":
            self.updater.cancel()
            return True
        return False

    def blocked_reason(self):
        vm = self.vm
        if vm.host_tasks.running:
            return '自定义动作正在运行，请完成或停止后再重启更新。'
        workflow = self.window.findChild(WorkflowPage)
        if workflow is not None and workflow._test_timer.isActive():
            return '自定义动作即将试运行，请先取消试运行，再重启更新。'
        if vm.normal_agent.busy:
            return '状态灯按键设置正在保存或读回，请稍后操作'
        if vm.normal_agent.pending_drafts():
            return '请先应用状态灯按键设置并确认读回，再重启更新。'
        if vm.ble_name.busy:
            return '蓝牙名称正在保存或读回，请稍后操作'
        if self._pending or self._recovery_error:
            return '更新前的草稿尚未恢复，请先连接原设备处理保留的草稿。'
        if any(d is not vm.draft for d in vm.pending_dirty_workspaces()):
            return '其他设备或旧配置仍有本地草稿，请先切回处理，再重启更新。'
        if vm.screen_icon.busy or vm.screen_glyphs.busy:
            return '素材传输或读回尚未结束，请完成后再重启更新。'
        if vm.calibration.blocks_editing or vm.firmware_update.blocks_editing:
            return '设备维护尚未结束，请完成后再重启更新。'
        if vm.write_transaction.blocks_device_operations or vm.write_transaction.state is ConfigTransactionState.UNKNOWN:
            return '设备写入或对账尚未完成，请完成后再重启更新。'
        if vm.prompt_device.status.is_busy:
            return '提示词设备操作尚未结束，请完成后再重启更新。'
        if any(d.is_dirty for d in (*self.window._screen_icon_drafts.values(), *self.window._screen_glyph_drafts.values())):
            return '素材裁剪尚未应用，请先完成或取消素材编辑，再重启更新。'
        return ''

    def capture_workspace(self):
        w = self.window
        state = {'page': self.vm.page, 'control': w._selected_control_id,
                 'macro_id': w._sequences_page.selected_macro_id, 'settings_section': w._settings_section,
                 'update_target_version': self.status.version}
        card = w._current_mapping_card()
        mapping = w._current_mapping_editing_state()
        if card is not None and mapping is None and not card.property("officialReadOnly"):
            raise ValueError('请先完成当前快捷键输入，再重启更新。')
        if card is None:
            mapping = w._pending_mapping_editing_state
        draft = self.vm.draft
        if mapping is not None and draft is not None and mapping.device_identity == (draft.serial, draft.hardware_id):
            state['mapping'] = asdict(mapping)
        preferences_page = w._cached_preferences_page
        prefs = (preferences_page.findChild(PreferencesEditor)
                 if preferences_page is not None and self.vm.draft is not None
                 and preferences_page.property('draftIdentity') == id(self.vm.draft)
                 and not preferences_page.property('discardEdits') else None)
        if prefs is not None:
            state['preferences'] = prefs.values()
        macro = w._sequences_page.editing_state()
        if macro is not None:
            state['macro'] = list(macro)
        prompt = w._prompt_editor
        if prompt is not None and prompt.editing_state() is not None:
            state['prompt'] = asdict(prompt.editing_state())
        actions = w.findChild(ActionsPage)
        if actions is not None and actions.device_serial == self.vm.automation_host.serial:
            state['workflow'] = asdict(actions._workflow_page.editing_state())
            state['actions_section'] = actions._stack.currentIndex()
            if actions._developer is not None:
                state['developer_lane'] = actions._developer._stack.currentIndex()
        script = w.findChild(AutomationPage)
        if script is not None and script.device_serial == self.vm.automation_host.serial:
            state['automation'] = asdict(script.editing_state())
            state['automation_control'] = script._control.currentData()
        return state

    def prepare_restart(self):
        reason = self.blocked_reason()
        if reason:
            self.explain_block(reason)
            return False
        if not self.window._confirm_discard_ble_names():
            return False
        reason = self.blocked_reason()
        if reason:
            self.explain_block(reason)
            return False
        try:
            workspace = self.capture_workspace()
        except ValueError as exc:
            self.explain_block(str(exc))
            return False
        try:
            self.store.save(self.vm.model.snapshot, self.vm.draft, workspace)
        except (OSError, ValueError, TypeError) as exc:
            notice.notify(self.window, self.window._language_manager.translate('暂时不能重启更新'),
                          self.window._language_manager.translate(f'无法保留草稿，已取消重启：{exc}'))
            return False
        self.restart_prepared = True
        self.vm.stop_lighting_preview(clear_candidate=True)
        # Actual shutdown belongs to closeEvent/aboutToQuit; installer launch may fail.
        self.window.setEnabled(False)
        return True

    # -- 重启被拦下: say why, and offer the concrete next step ------------

    _WAIT = '完成后自动重启'

    def _block_step(self, reason: str):
        """(main button, what it does) for a blocked restart."""
        w, vm = self.window, self.vm
        go_actions = lambda: vm.navigate('actions')   # noqa: E731
        steps = {
            '自定义动作正在运行，请完成或停止后再重启更新。': ('去自定义动作', go_actions),
            '自定义动作即将试运行，请先取消试运行，再重启更新。': ('去取消试运行', go_actions),
            '请先应用状态灯按键设置并确认读回，再重启更新。': ('去状态灯设置', lambda: w._select_settings_section('ai')),
            '更新前的草稿尚未恢复，请先连接原设备处理保留的草稿。': ('恢复草稿', self.restore_if_ready),
            '其他设备或旧配置仍有本地草稿，请先切回处理，再重启更新。': ('去 Mode 页', lambda: vm.navigate('overview')),
            '设备维护尚未结束，请完成后再重启更新。': (
                '去看看', lambda: w._navigate('firmware' if vm.firmware_update.blocks_editing else 'joystick')),
            '素材裁剪尚未应用，请先完成或取消素材编辑，再重启更新。': (
                '去完成素材编辑', lambda: w._select_settings_section('device')),
            '请先完成当前快捷键输入，再重启更新。': ('去完成快捷键输入', lambda: vm.navigate('overview')),
        }
        if reason in steps:
            return steps[reason]
        # Saving, reading back or sending: it ends by itself, so restart when it has.
        return (self._WAIT, self._wait_then_restart)

    def explain_block(self, reason: str) -> None:
        tr = self.window._language_manager.translate
        label, step = self._block_step(reason)
        choice = notice.choose(
            self.window, tr('暂时不能重启更新'), tr(reason),
            [('cancel', tr('取消')), ('go', tr(label))], default='go', escape='cancel',
        )
        if choice == 'go':
            step()

    def _wait_then_restart(self) -> None:
        self._restart_wait_left = 240     # 2 minutes of 0.5 s looks
        self._restart_wait.start()

    def _restart_when_free(self) -> None:
        self._restart_wait_left -= 1
        if self.status.state != 'ready' and not self.status.retry_action == 'install':
            self._restart_wait.stop()
            return
        if self.blocked_reason():
            if self._restart_wait_left <= 0:
                self._restart_wait.stop()
            return
        self._restart_wait.stop()
        self.activate()

    def has_new_editor_input(self):
        w, draft = self.window, self.vm.draft
        if w._mapping_editor_has_uncommitted_changes():
            return True
        workflow = w.findChild(WorkflowPage)
        if workflow is not None and workflow._dirty:
            return True
        script = w.findChild(AutomationPage)
        if script is not None and script.device_serial == self.vm.automation_host.serial:
            saved = script._definition(script._selected_id)
            expected = (AutomationEditingState(saved.automation_id, saved.name, saved.trigger_prompt_id,
                        saved.script_path, saved.enabled, saved.timeout_ms) if saved else
                        AutomationEditingState(None, "", None, "", False))
            if script.editing_state() != expected:
                return True
        prompt = w._prompt_editor
        if prompt is not None and prompt.has_unsaved_fields():
            return True
        preferences_page = w._cached_preferences_page
        prefs = (preferences_page.findChild(PreferencesEditor)
                 if preferences_page is not None and self.vm.draft is not None
                 and preferences_page.property('draftIdentity') == id(self.vm.draft)
                 and not preferences_page.property('discardEdits') else None)
        if prefs is not None and draft is not None and prefs.values() != (
            draft.config['lighting'], draft.config['haptic'], draft.config['display']
        ):
            return True
        macro = w._sequences_page.editing_state()
        if macro is not None and draft is not None:
            saved = draft.macro(w._sequences_page.selected_macro_id)
            if macro[0] != saved.get('name', '') or macro[1] != saved.get('steps', []):
                return True
        return any(d.is_dirty for d in (*w._screen_icon_drafts.values(), *w._screen_glyph_drafts.values()))

    def restore_if_ready(self):
        if not self._pending or self._restoring or self.restart_prepared:
            return
        # The connection transition defers page rendering. Restore after its
        # finished signal, before consuming or deleting any saved editor inputs.
        if self.window._connection_transition_model is not None:
            return
        # Recovery must not replace edits entered after the new process opened.
        if self.has_new_editor_input():
            self._recovery_message = '当前有新输入，请先保存或取消，再恢复更新前的草稿。'
            self._refresh_recovery_banner()
            return
        if self._pending.get('device') is not None and self.vm.model.state not in {AppState.READY, AppState.READ_ONLY}:
            return
        self._restoring = True
        try:
            if not self.store.apply(self.vm, self._pending):
                self._recovery_message = self.store.last_error or '连接原设备后恢复更新前的草稿。'
                self._refresh_recovery_banner()
                return
            state = self._pending.get('workspace', {})
            w = self.window
            w._selected_control_id = state.get('control')
            w._sequences_page.selected_macro_id = state.get('macro_id')
            w._settings_section = state.get('settings_section', 'general')
            target_page = state.get('page', 'overview')
            # Cached editors can contain edits even while the user is on Settings.
            # Restore each in its own page before returning to the original page.
            for page, fields in (
                ('actions', ('automation', 'automation_control', 'workflow', 'actions_section', 'developer_lane')),
                ('lighting', ('preferences',)), ('sequences', ('macro',)),
                ('prompts', ('prompt',)), ('overview', ('mapping',)),
            ):
                payload = {key: state[key] for key in fields if key in state}
                if not payload:
                    continue
                w._update_workspace_restore = payload
                self.vm.navigate(page)
                if w._update_workspace_restore:
                    w.render(self.vm.model)
                if w._update_workspace_restore:
                    raise ValueError('编辑器尚未就绪，草稿仍保留。')
            self.vm.navigate(target_page)
            self.store.clear()
            self._pending = None
            self._disconnect_restore_signal()
            target_version = state.get('update_target_version')
            # A green check that goes by itself; nothing is left behind (the old line
            # stayed under every page). Whether it is on the device is the
            # top capsule's job.
            self._recovery_message = ''
            if target_version == __version__:
                self._show_done('更新完成，已恢复编辑现场')
            elif target_version:
                self._show_done('仍在运行原版本，已恢复编辑现场；可重新尝试更新')
            else:
                self._show_done('已恢复更新前的本地草稿')
            self._refresh_recovery_banner()
        except (OSError, ValueError, TypeError) as exc:
            self._recovery_message = f'草稿保留在本地，暂无法恢复：{exc}'
            self._refresh_recovery_banner()
        finally:
            self._restoring = False

    def _schedule_restore(self, *_args) -> None:
        QTimer.singleShot(0, self.restore_if_ready)

    def _disconnect_restore_signal(self) -> None:
        if not self._restore_signal_connected:
            return
        try:
            self.vm.changed.disconnect(self._schedule_restore)
            self.window._connection_fade.finished.disconnect(self._schedule_restore)
        except (RuntimeError, TypeError):
            pass
        self._restore_signal_connected = False
