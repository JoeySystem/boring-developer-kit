from __future__ import annotations

import faulthandler
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from controller_config.protocol.contract import Contract
from controller_config.qt_bootstrap import prepare_qt_platform_plugins


# Tests draw off screen unless a run asks for real windows (QT_QPA_PLATFORM=cocoa): a
# window on the firmware owner's main screen gets in the way of his work.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
prepare_qt_platform_plugins()


def _secondary_screen():
    """The first screen that is not the main one; None with one screen, off screen, or
    with BORING_TEST_SCREEN=primary (windows then stay where Qt puts them)."""
    from PySide6.QtGui import QGuiApplication
    if os.environ.get("BORING_TEST_SCREEN") == "primary" or QGuiApplication.platformName() == "offscreen":
        return None
    primary = QGuiApplication.primaryScreen()
    # QScreen wrappers are not kept unique: compare by name.
    return next((screen for screen in QGuiApplication.screens() if screen.name() != primary.name()), None)


def _keep_windows_off_the_main_screen(app) -> None:
    """With real windows and two screens, every top-level window that shows up on the main
    screen moves to the other one, at the same place relative to the screen."""
    if getattr(app, "_boring_screen_mover", None) is not None or _secondary_screen() is None:
        return
    from PySide6.QtCore import QEvent, QObject, QPoint, Qt
    from PySide6.QtGui import QGuiApplication

    class Mover(QObject):
        def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt virtual method
            # Polish comes before a window's first show, before Qt centres it on the main
            # screen; Show catches a window moved there later.
            if (event.type() in (QEvent.Type.Polish, QEvent.Type.Show)
                    and getattr(watched, "isWindow", lambda: False)()
                    and watched.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog)):
                target, primary = _secondary_screen(), QGuiApplication.primaryScreen()
                # Where its middle is, not watched.screen(): that is stale until the
                # native window exists.
                under = QGuiApplication.screenAt(watched.geometry().center())
                if target is not None and (under is None or under.name() == primary.name()):
                    there = target.availableGeometry()
                    if watched.testAttribute(Qt.WidgetAttribute.WA_Moved):
                        offset = watched.pos() - primary.availableGeometry().topLeft()
                    else:   # Qt would centre it: centre it on the other screen
                        offset = QPoint((there.width() - watched.width()) // 2,
                                        (there.height() - watched.height()) // 2)
                    x = min(max(offset.x(), 0), max(0, there.width() - watched.width()))
                    y = min(max(offset.y(), 0), max(0, there.height() - watched.height()))
                    watched.move(there.topLeft() + QPoint(x, y))
            return False

    app._boring_screen_mover = Mover(app)
    app.installEventFilter(app._boring_screen_mover)


def _skip_window_restore_prompt() -> None:
    """After a Python crash or a forced stop, macOS asks on the next launch whether to
    reopen its windows (NSAlert, runModal). Tests that reach the real menu bar or the
    Cocoa app hung on that question with nobody to answer it. The same as launching
    with `-ApplePersistenceIgnoreState YES`: set in this process's argument domain
    before any NSApplication exists, gone when it exits; no user or system defaults
    are written."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSArgumentDomain, NSUserDefaults
    except ImportError:          # no PyObjC: nothing native runs either
        return
    defaults = NSUserDefaults.standardUserDefaults()
    arguments = dict(defaults.volatileDomainForName_(NSArgumentDomain) or {})
    arguments["ApplePersistenceIgnoreState"] = True
    defaults.removeVolatileDomainForName_(NSArgumentDomain)
    defaults.setVolatileDomain_forName_(arguments, NSArgumentDomain)


_skip_window_restore_prompt()

NATIVE_TEST_TIMEOUT_S = float(os.environ.get("BORING_NATIVE_TEST_TIMEOUT", "60"))   # seconds


@pytest.fixture
def native_watchdog(request):
    """For tests that touch the real menu bar or Cocoa app: a system dialog (or anything
    else) that blocks the main thread ends the run after NATIVE_TEST_TIMEOUT_S with the
    reason and every thread's stack, instead of waiting forever. The main thread may be
    inside AppKit's modal loop, where no Python runs, so the watchdog thread exits the
    process itself."""
    def give_up() -> None:
        capture = request.config.pluginmanager.getplugin("capturemanager")
        if capture is not None:   # pytest holds stderr during the test; give it back first
            try:
                capture.suspend_global_capture(in_=False)
            except Exception:   # noqa: BLE001 - leaving matters more than the note
                pass
        sys.stderr.write(
            f"\n{request.node.nodeid} did not finish in {NATIVE_TEST_TIMEOUT_S} s. A macOS dialog "
            "(for example 'reopen windows after a crash') may be waiting on screen; close it and "
            "run the test again.\n")
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        sys.stderr.flush()
        os._exit(3)

    timer = threading.Timer(NATIVE_TEST_TIMEOUT_S, give_up)
    timer.daemon = True
    timer.start()
    yield
    timer.cancel()


@pytest.fixture(scope="session")
def qapp(qapp):
    """pytest-qt's application, with the same Qt style and bundled font as the shipped Console."""
    from controller_config.style.qt_style import apply_console_look
    apply_console_look(qapp)
    _keep_windows_off_the_main_screen(qapp)
    return qapp


@pytest.fixture(autouse=True)
def isolated_console_settings(tmp_path):
    """Language and setup choices must not leak between tests or into user prefs."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from controller_config.i18n import LanguageManager, SIMPLIFIED_CHINESE

    previous_format = QSettings.defaultFormat()
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path / "settings"))
    application = QApplication.instance()
    if isinstance(application, QApplication):
        # Tests that build their own QApplication instead of using qapp.
        from controller_config.style.qt_style import apply_console_look
        from controller_config.style.fonts import register_console_fonts
        register_console_fonts()
        if application.style().name() != "fusion":
            apply_console_look(application)
        _keep_windows_off_the_main_screen(application)
    language = (LanguageManager(application, initial_language=SIMPLIFIED_CHINESE, persist=False)
                if application is not None else None)
    yield
    QSettings.setDefaultFormat(previous_format)


@pytest.fixture(scope="session")
def protocol_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "protocol"


@pytest.fixture(scope="session")
def contract(protocol_dir: Path) -> Contract:
    return Contract.load(protocol_dir)


@pytest.fixture(scope="session")
def load_fixture(protocol_dir: Path):
    def load(name: str) -> dict[str, Any]:
        with (protocol_dir / "fixtures" / name).open("r", encoding="utf-8") as handle:
            value = json.load(handle)
        assert isinstance(value, dict)
        return value

    return load


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "allow_stray_windows: the test shows a bare widget through Console code on purpose "
        "(see stray_windows_guard)",
    )


@pytest.fixture(autouse=True)
def stray_windows_guard(request):
    """Console code never shows a widget as a window of its own by accident.

    Windows draws such a widget as a blank white window with a title bar until a layout
    adopts it (12 flashes in 4.4 s on the firmware page). Offscreen and
    macOS draw nothing, so every test watches for it; use views.ui.visibility.set_shown
    while building a page.
    """
    from PySide6.QtWidgets import QApplication
    from stray_windows import StrayWindowSpy

    app = QApplication.instance()
    if app is None or request.node.get_closest_marker("allow_stray_windows"):
        yield
        return
    spy = StrayWindowSpy()
    app.installEventFilter(spy)
    yield
    app.removeEventFilter(spy)
    if spy.strays:
        pytest.fail("shown as a window of its own before it was in the window ("
                    "use set_shown):\n" + "\n".join(spy.strays))


@pytest.fixture(autouse=True)
def isolated_firmware_release_history(monkeypatch, tmp_path):
    # Newly remembered test releases must never enter the user's application settings.
    from PySide6.QtCore import QSettings
    import controller_config.firmware_origin as origin
    monkeypatch.setattr(origin, 'QSettings', lambda *_: QSettings(
        str(tmp_path / 'firmware-history.ini'), QSettings.IniFormat))


@pytest.fixture(autouse=True)
def notice_log(monkeypatch):
    """Messages in the dialog shell never block a test: each one is recorded
    (title and text) and closed as if the user pressed Esc. A test that needs
    an answer replaces notice.ask / notice.choose itself."""
    from controller_config.views.ui import notice

    log: list[tuple[str, str]] = []

    def record(dialog):
        texts = [label.text() for label in dialog.findChildren(type(dialog.title_label))
                 if label.objectName() == "boringNoticeText"]
        log.append((dialog.title_label.text(), texts[0] if texts else ""))
        return 0

    monkeypatch.setattr(notice, "_run", record)
    return log
