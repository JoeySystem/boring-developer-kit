from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkReply

from controller_config import desktop_update_windows as updater


class Reply(QObject):
    readyRead = Signal()
    finished = Signal()

    def __init__(self, url):
        super().__init__()
        self.data = b""
        self.address = url
        self.aborted = False
        self.code = 200
        self.network_error = QNetworkReply.NetworkError.NoError

    def readAll(self):
        data, self.data = self.data, b""
        return data

    def url(self):
        return QUrl(self.address)

    def attribute(self, _):
        return self.code

    def error(self):
        return self.network_error

    def errorString(self):
        return "connection failed"

    def abort(self):
        self.aborted = True
        self.finished.emit()

    def deliver(self, data):
        self.data = data
        self.readyRead.emit()
        self.finished.emit()


class Network:
    def get(self, request):
        self.request = request
        self.reply = Reply(request.url().toString())
        return self.reply


class Helper:
    """Stands in for the PowerShell helper process."""

    def __init__(self, exit_code=None):
        self.exit_code = exit_code
        self.killed = False

    def poll(self):
        return self.exit_code

    def kill(self):
        self.killed = True
        self.exit_code = 1


def started_helper(events=None, name="launch"):
    """A launcher whose helper writes its started marker at once, like a healthy helper."""
    def launch(path, directory):
        if events is not None:
            events.append(name)
        (path.parent / updater.STARTED_MARKER).write_text("1234")
        return Helper()
    return launch


@pytest.fixture
def update(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "_installed_directory", lambda: tmp_path / "installed")
    monkeypatch.setattr(updater, "_pending_update_path", lambda: tmp_path / "pending.json")
    monkeypatch.setattr(updater.platform, "machine", lambda: "AMD64")
    key = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    instance = updater.WindowsDesktopUpdater({"feed_url": "https://updates.example.com/windows.json", "public_key": public_key}, lambda: True)
    instance._network = Network()
    payload = b"example signed installer contents"
    release = dict(version="99.0.0", url="https://updates.example.com/installer.exe", size=len(payload), arch="x86_64", signature=base64.b64encode(key.sign(payload)).decode())
    yield instance, release, payload
    instance.shutdown()


def available(instance, release):
    instance.check()
    assert instance.status.state == "checking"
    instance._network.reply.deliver(json.dumps(release).encode())
    assert instance.status.state == "available"


def test_background_update_checks_run_hourly(update):
    instance, _, _ = update
    assert instance._periodic.interval() == 60 * 60 * 1000


def ready(qtbot, instance, release, payload):
    available(instance, release)
    instance.download()
    assert instance.status.state == "downloading"
    instance._network.reply.deliver(payload)
    qtbot.waitUntil(lambda: instance.status.state != "verifying")


def test_download_signature_then_install_after_prepare(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    assert instance.status.state == "ready"
    assert instance._installer.read_bytes() == payload
    events = []
    instance.prepare_restart = lambda: events.append("prepare") or True
    monkeypatch.setattr(updater, "_launch_installer", started_helper(events))
    instance.quit_requested.connect(lambda: events.append("quit"))
    instance.install()
    assert events == ["prepare", "launch", "quit"]
    assert instance.status.state == "installing"
    # The version it quit for is on record for the next start's check.
    assert updater.take_unfinished_update("0.0.1") == release["version"]
    # Handoff must retain the verified installer until the external helper runs.
    instance.shutdown()
    assert instance._installer.exists()
    instance._cleanup()


@pytest.mark.parametrize("corruption", ["truncated", "modified", "wrong_key"])
def test_bad_installer_never_becomes_ready(qtbot, update, corruption):
    instance, release, payload = update
    if corruption == "truncated":
        payload = payload[:-1]
    elif corruption == "modified":
        payload = b"X" + payload[1:]
    else:
        instance.config["public_key"] = base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()).decode()
    ready(qtbot, instance, release, payload)
    assert instance.status.state == "failed"
    assert instance._installer is None


@pytest.mark.parametrize("change", [{"url": "http://example.com/app.exe"}, {"arch": "arm64"}, {"signature": "bad"}, {"size": 0}, {"version": "invalid"}])
def test_bad_feed_is_rejected(update, change):
    instance, release, _ = update
    release.update(change)
    instance.check()
    instance._network.reply.deliver(json.dumps(release).encode())
    assert instance.status.state == "failed"


@pytest.mark.parametrize("version", ["0.0.1", updater.__version__])
def test_equal_or_old_versions_not_offered(update, version):
    instance, release, _ = update
    release["version"] = version
    instance.check()
    instance._network.reply.deliver(json.dumps(release).encode())
    assert instance.status.state == "current"


@pytest.mark.parametrize("state", ["checking", "downloading"])
def test_cancel_aborts_and_discards_partial_file(update, state):
    instance, release, payload = update
    if state == "downloading":
        available(instance, release)
        instance.download()
        instance._network.reply.data = payload[:4]
        instance._network.reply.readyRead.emit()
        directory = instance._directory
    else:
        instance.check()
        directory = None
    reply = instance._network.reply
    instance.cancel()
    assert reply.aborted
    assert instance.status.state == ("available" if state == "downloading" else "idle")
    if directory:
        assert not directory.exists()


@pytest.mark.parametrize("failure", ["http", "tls", "redirect", "oversize"])
def test_transport_failure_never_verifies(update, failure):
    instance, release, payload = update
    available(instance, release)
    instance.download()
    reply = instance._network.reply
    if failure == "http":
        reply.code = 404
    elif failure == "tls":
        reply.network_error = QNetworkReply.NetworkError.SslHandshakeFailedError
    elif failure == "redirect":
        reply.address = "http://updates.example.com/installer.exe"
    else:
        payload += b"extra"
    reply.deliver(payload)
    assert instance.status.state == "failed"
    assert instance._installer is None


def test_declined_restart_does_not_launch_or_quit(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    instance.prepare_restart = lambda: False
    monkeypatch.setattr(updater, "_launch_installer", lambda *_: pytest.fail("must not launch"))
    instance.quit_requested.connect(lambda: pytest.fail("must not quit"))
    instance.install()
    assert instance.status.state == "ready"


def test_helper_launch_failure_does_not_quit(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    def fail(*_):
        raise OSError("PowerShell unavailable")
    monkeypatch.setattr(updater, "_launch_installer", fail)
    instance.quit_requested.connect(lambda: pytest.fail("must not quit"))
    instance.install()
    assert instance.status.state == "ready"
    assert "PowerShell unavailable" in instance.status.message


def test_portable_install_disabled(update, monkeypatch):
    instance, _, _ = update
    monkeypatch.setattr(updater, "_installed_directory", lambda: None)
    instance.start()
    assert instance.status.state == "unconfigured"
    assert "安装版" in instance.status.message


def _launch_for_test(tmp_path, monkeypatch, **kwargs):
    installer = tmp_path / "BORING-Console-Setup.exe"
    installer.write_bytes(b"installer")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setattr(updater.subprocess, "DETACHED_PROCESS", 8, raising=False)
    monkeypatch.setattr(updater.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, raising=False)
    monkeypatch.setattr(updater.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    calls = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: calls.append((args, kw)) or Helper())
    directory = Path("C:/Users/Alex's Account/BORING Console")
    helper = updater._launch_installer(installer, directory, **kwargs)
    script = (tmp_path / "apply-update.ps1").read_text(encoding="utf-8-sig")
    return helper, calls, script


def test_helper_preserves_installed_path_and_does_not_kill_processes(tmp_path, monkeypatch):
    helper, calls, script = _launch_for_test(tmp_path, monkeypatch)
    assert isinstance(helper, Helper)
    escaped_directory = str(Path("C:/Users/Alex''s Account/BORING Console"))
    assert escaped_directory in script
    assert f'/DIR="{escaped_directory}"' in script
    assert "Get-Process -Id $OriginalProcess" in script
    assert "Stop-Process" not in script
    assert "/NORESTART" in script and "/NOCLOSEAPPLICATIONS" in script
    # Outside the helper folder, or the script cannot remove that folder when done.
    assert calls[0][1]["cwd"] == str(tmp_path.parent)
    assert f"-WorkingDirectory '{escaped_directory}'" in script
    assert "Set-Location -LiteralPath $env:TEMP" in script
    # Failed installation exits before cleanup, retaining installer/logs for repair.
    assert script.index("exit 1") < script.index("Remove-Item -LiteralPath")
    assert "-Recurse -Force -ErrorAction SilentlyContinue" in script


def test_helper_starts_with_hidden_console_never_detached(tmp_path, monkeypatch):
    # With DETACHED_PROCESS Windows PowerShell 5.1 exits 0 without running the script.
    _, calls, _ = _launch_for_test(tmp_path, monkeypatch)
    args, kwargs = calls[0]
    assert kwargs["creationflags"] == 0x08000000 | 512
    assert not kwargs["creationflags"] & 8
    assert args[0].endswith("powershell.exe")
    assert args[-2:] == ["-File", str(tmp_path / "apply-update.ps1")]
    assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == updater.subprocess.DEVNULL


def test_helper_first_line_writes_started_marker(tmp_path, monkeypatch):
    (tmp_path / updater.STARTED_MARKER).write_text("left by an earlier attempt")
    (tmp_path / updater.ERROR_FILE).write_text("left by an earlier attempt")
    _, _, script = _launch_for_test(tmp_path, monkeypatch)
    first = script.splitlines()[0]
    assert first.startswith("[System.IO.File]::WriteAllText(")
    assert str(tmp_path / updater.STARTED_MARKER) in first
    # A retry must not see the previous attempt's marker as this helper's.
    assert not (tmp_path / updater.STARTED_MARKER).exists()
    assert not (tmp_path / updater.ERROR_FILE).exists()


def test_waiting_for_old_process_timeout_reports_like_failed_install(tmp_path, monkeypatch):
    _, _, script = _launch_for_test(tmp_path, monkeypatch, wait_seconds=7)
    assert "exit 2" not in script
    assert "AddSeconds(7)" in script
    try_block = script[script.index("try {"):script.index("} catch {")]
    # The timeout throws inside try, so it writes update-error.txt and shows the message box.
    assert "Get-Process -Id $OriginalProcess" in try_block and "throw" in try_block
    catch_block = script[script.index("} catch {"):]
    assert updater.ERROR_FILE in catch_block
    assert "MessageBox]::Show(" in catch_block
    assert "boringconcept.com" in catch_block


def test_helper_message_follows_ui_language(tmp_path, monkeypatch):
    monkeypatch.setattr("controller_config.i18n.ui_language", lambda: "en_US")
    _, _, script = _launch_for_test(tmp_path, monkeypatch)
    assert "BORING Console did not finish updating" in script


def test_install_without_started_marker_stays_open_and_offers_retry(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    monkeypatch.setattr(updater, "LAUNCH_HANDSHAKE_SECONDS", 0.3)
    helper = Helper()
    monkeypatch.setattr(updater, "_launch_installer", lambda path, directory: helper)
    instance.quit_requested.connect(lambda: pytest.fail("must not quit before the helper runs"))
    instance.install()
    assert instance.status.state == "installing"
    qtbot.waitUntil(lambda: instance.status.state != "installing", timeout=3000)
    assert instance.status.state == "ready"
    assert instance.status.retry_action == "install"
    assert instance.status.message == updater.LAUNCH_FAILED_MESSAGE
    assert "官网" in instance.status.message
    # A helper that wakes up late must not install over the Console that stayed open.
    assert helper.killed
    assert instance._installer.read_bytes() == payload
    assert updater.take_unfinished_update("0.0.1") == ""


def test_helper_that_exits_without_marker_fails_at_once(qtbot, update, monkeypatch):
    # The 0.3.3 symptom: PowerShell exits 0 and never runs the script.
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    monkeypatch.setattr(updater, "LAUNCH_HANDSHAKE_SECONDS", 30)
    monkeypatch.setattr(updater, "_launch_installer", lambda path, directory: Helper(exit_code=0))
    instance.quit_requested.connect(lambda: pytest.fail("must not quit"))
    instance.install()
    qtbot.waitUntil(lambda: instance.status.state == "ready", timeout=2000)
    assert instance.status.retry_action == "install"


def test_marker_that_appears_late_still_quits(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    monkeypatch.setattr(updater, "_launch_installer", lambda path, directory: Helper())
    quits = []
    instance.quit_requested.connect(lambda: quits.append(True))
    instance.install()
    assert quits == []
    (instance._installer.parent / updater.STARTED_MARKER).write_text("4321")
    qtbot.waitUntil(lambda: quits == [True], timeout=2000)
    assert instance.status.state == "installing"


@pytest.mark.parametrize("record, current, expected", [
    ({"target": "0.3.4"}, "0.3.3", "0.3.4"),
    ({"target": "0.3.4"}, "0.3.4", ""),
    ({"target": "0.3.4"}, "0.3.5", ""),
    ({"target": "not a version"}, "0.3.3", ""),
    ("not json", "0.3.3", ""),
    (None, "0.3.3", ""),
])
def test_unfinished_update_is_reported_once(tmp_path, record, current, expected):
    path = tmp_path / "pending.json"
    if isinstance(record, dict):
        path.write_text(json.dumps(record), encoding="utf-8")
    elif record is not None:
        path.write_text(record, encoding="utf-8")
    assert updater.take_unfinished_update(current, path) == expected
    assert not path.exists()
    assert updater.take_unfinished_update(current, path) == ""


def test_record_pending_update_round_trips(tmp_path):
    path = tmp_path / "nested" / "pending.json"
    updater.record_pending_update("0.3.4", path)
    assert json.loads(path.read_text(encoding="utf-8"))["target"] == "0.3.4"
    assert updater.take_unfinished_update("0.3.3", path) == "0.3.4"


@pytest.mark.parametrize("config", [
    {"feed_url": "http://updates.example.com/feed.json", "public_key": "bad"},
    {"feed_url": "https://updates.example.com/feed.json", "public_key": "bad"},
    {"feed_url": "", "public_key": ""},
])
def test_invalid_configuration_never_requests_network(update, config):
    instance, _, _ = update
    instance.config = config
    instance.start()
    assert instance.status.state == "unconfigured"
    assert not hasattr(instance._network, "reply")


def test_disk_flush_failure_is_reported_without_verification(update):
    instance, release, _ = update
    available(instance, release)
    instance.download()
    instance._file.close()
    class FullDisk:
        def write(self, data):
            return len(data)
        def tell(self):
            return release["size"]
        def close(self):
            raise OSError("disk full")
    instance._file = FullDisk()
    instance._network.reply.deliver(b"")
    assert instance.status.state == "failed"
    assert "disk full" in instance.status.message
    assert instance._verification is None


def test_download_retry_requests_same_release_and_verifies_again(qtbot, update):
    instance, release, payload = update
    available(instance, release)
    instance.download()
    previous = instance._directory
    instance._network.reply.network_error = QNetworkReply.NetworkError.TimeoutError
    instance._network.reply.deliver(payload[:4])
    assert instance.status.retry_action == "download"
    assert not previous.exists()
    instance.retry()
    assert instance._network.request.url().toString() == release["url"]
    instance._network.reply.deliver(payload)
    qtbot.waitUntil(lambda: instance.status.state != "verifying")
    assert instance.status.state == "ready"
    assert instance.status.retry_action == ""


def test_failed_feed_retry_checks_feed_not_installer(update):
    instance, _, _ = update
    instance.check()
    instance._network.reply.code = 503
    instance._network.reply.deliver(b"")
    assert instance.status.retry_action == "check"
    instance.retry()
    assert instance.status.state == "checking"
    assert instance._network.request.url().toString() == instance.config["feed_url"]


def test_install_retry_keeps_verified_package_and_checks_restart_again(qtbot, update, monkeypatch):
    instance, release, payload = update
    ready(qtbot, instance, release, payload)
    installer = instance._installer
    events = []
    instance.prepare_restart = lambda: events.append("prepare") or True
    def fail(*_):
        raise OSError("PowerShell unavailable")
    monkeypatch.setattr(updater, "_launch_installer", fail)
    instance.install()
    assert instance.status.retry_action == "install"
    assert installer.read_bytes() == payload
    def launch(path, directory):
        events.append(path)
        return started_helper()(path, directory)
    monkeypatch.setattr(updater, "_launch_installer", launch)
    instance.retry()
    assert events == ["prepare", "prepare", installer]
    assert instance.status.state == "installing"
    instance._cleanup()
