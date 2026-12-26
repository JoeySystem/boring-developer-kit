"""恢复出厂确认框：已有「取消」，左下角不放圆形叉."""
from test_session_recovery import session  # noqa: F401 - pytest fixture


def test_factory_reset_confirmations_have_no_round_close(session, qtbot, monkeypatch):  # noqa: F811
    # /: both steps already have 取消, so no round ✕ in the corner.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog
    from controller_config.views.ui import dialog as dialog_module
    window, *_ = session
    seen = []

    def look_and_cancel():
        box = QApplication.activeModalWidget()
        seen.append((box.objectName(), box.close_button))
        shot = __import__("os").environ.get("SHOT_OUT")
        if shot and len(seen) == 1:
            box.grab().save(f"{shot}/c10-factory-reset-confirm.png")
        box.reject()

    real_exec = dialog_module.Dialog.exec

    def exec_and_look(self):
        QTimer.singleShot(50, look_and_cancel)
        return real_exec(self)

    monkeypatch.setattr(dialog_module.Dialog, "exec", exec_and_look)
    window._confirm_factory_reset()
    assert seen == [("factoryResetConfirm", None)]

    import controller_config.views.main_window as main_window_module
    calls = []
    monkeypatch.setattr(main_window_module, "confirm", lambda *a, **k: calls.append(k) or False if calls else
                        calls.append(k) or True)
    monkeypatch.setattr(window._view_model, "factory_reset_device", lambda: None)
    window._confirm_factory_reset()
    assert [call.get("close") for call in calls] == ["none", "none"]

