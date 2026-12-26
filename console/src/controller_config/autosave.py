"""Autosave: write the draft to the device 2 s after the last edit.

Four rules for writing on its own, brought back with the removal of the save button:
there is no "保存到设备" any more.

1. Write 2 s after the last edit; do not write when nothing changed.
2. One write at a time. Edits made while a copy is being written are kept and
   go out as one more copy, the latest, when it is done.
3. Generation mismatch: read the device again, tell the user, do not
   overwrite (`failed` / `conflict`, the user chooses).
4. A failed write keeps the edits and can be retried. The same content is
   not retried by itself: only "重试", a new edit, or reconnecting.

Reconnecting: the bar says "没连上设备，连上以后自动写入",
so after a reconnect the edits go out by themselves. The write waits
RECONNECT_SETTLE_MS for the reconnect's own reads (name, status-light keys,
icons, prompt events) to start and end, and a write that still fails gets one
more try by itself before "没保存上 · 重试" shows.

This class only decides *when*. Validation, the write, waiting for
activation and the readback are `MainViewModel.prepare_device_write`'s chain,
unchanged. The six status-light keys (`normal_agent`) save on their own
command; they share the queue: only one of the two writes at a time.

`status` is what the top capsule shows (the dot ring, the designer's):

    idle      nothing that is not in the device
    pending   edits not written yet: 2 s countdown, or waiting (reason)
    writing   being written, activated, read back
    written   in the device and read back the same; only then
    failed    not saved; the edits are still here

reason: pending  debounce | offline | readonly | busy
        writing  "" | waiting_release (a key is held, the device waits)
        failed   failed | conflict | unknown
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Callable

from PySide6.QtCore import QObject, QTimer, Signal

from controller_config.models import AppState
from controller_config.protocol.framing import canonical_json_bytes
from controller_config.transactions import ConfigTransactionState

if TYPE_CHECKING:
    from controller_config.viewmodels.main import MainViewModel

DEBOUNCE_MS = 2000
RECONNECT_SETTLE_MS = 1000
RECONNECT_TRIES = 2          # the write after a reconnect, and one more by itself


class AutosaveState(str, Enum):
    IDLE = "idle"
    PENDING = "pending"
    WRITING = "writing"
    WRITTEN = "written"
    FAILED = "failed"


@dataclass(frozen=True)
class AutosaveStatus:
    state: AutosaveState = AutosaveState.IDLE
    reason: str = ""
    message: str = ""
    since: float = 0.0   # time.monotonic() when this state began, for the animation

    def same_as(self, other: "AutosaveStatus") -> bool:
        return (self.state, self.reason, self.message) == (other.state, other.reason, other.message)


def config_digest(config: dict) -> str:
    return hashlib.sha256(canonical_json_bytes(config)).hexdigest()


_WRITING_STATES = {
    ConfigTransactionState.VALIDATING,
    ConfigTransactionState.AWAITING_CONFIRMATION,
    ConfigTransactionState.WRITING,
    ConfigTransactionState.PENDING,
    ConfigTransactionState.VERIFYING,
}


class ConfigAutosave(QObject):
    """`vm.autosave`: `note_edit()` after each edit, `flush()` to write now,
    `retry()` for the banner; `status` / `status_changed` for the capsule."""

    status_changed = Signal(object)

    def __init__(self, vm: "MainViewModel", *, clock: Callable[[], float] = time.monotonic,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._vm = vm
        self._clock = clock
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._pump)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(RECONNECT_SETTLE_MS)
        self._settle.timeout.connect(self._settled)
        self._reconnect_tries = 0
        self._from_settle = False     # the write going out now is the reconnect's
        self._editor_hook: Callable[[], bool] | None = None
        self._editor_dirty = False
        self._committing = False
        self._pumping = False
        self._failed_digest = ""        # this content failed: not again by itself
        self._agent_failed: str | None = None
        self._error = ""
        self._in_flight = False         # a config write (ours or a guide's) is under way
        self._agent_ours = False
        self._wrote = False             # ... and it finished, read back the same
        self._was_ready = False
        self._link_lost = False
        self._waiting = False           # could not start (busy, offline): try on the next change
        self._status = AutosaveStatus(since=clock())
        vm.changed.connect(self._on_changed)
        vm.normal_agent.changed.connect(self._on_changed)

    # -- what the window calls ---------------------------------------------------

    @property
    def status(self) -> AutosaveStatus:
        return self._status

    @property
    def counting_down(self) -> bool:
        return self._timer.isActive()

    def set_editor_hook(self, hook: Callable[[], bool] | None) -> None:
        """`hook()` moves edits still in an open editor (a key card) into the
        draft; it returns False when the editor is not ready (recording a
        shortcut, an invalid value), and the write waits for the next edit."""
        self._editor_hook = hook

    def note_edit(self, *, editor: bool = False) -> None:
        """Something changed: restart the 2 s. `editor=True`: the change is
        still in an editor, not in the draft yet."""
        if self._committing:
            return
        if editor:
            self._editor_dirty = True
        self._failed_digest = ""
        self._agent_failed = None
        self._error = ""
        self._wrote = False
        self._timer.start()
        self._refresh_status()

    def editor_closed(self) -> None:
        """The open editor went away (its edits were kept or dropped)."""
        self._editor_dirty = False
        self._refresh_status()

    def write_after_current(self) -> None:
        """A guide wants the draft written now while a copy is still being
        written: send it right after that one, without the 2 s."""
        self._timer.stop()
        self._waiting = True
        self._refresh_status()

    def shutdown(self) -> None:
        """The console is closing: nothing more from here."""
        self._timer.stop()
        self._settle.stop()
        self._editor_hook = None
        self._waiting = False

    def cancel_countdown(self) -> None:
        """Someone else writes the draft right now (a guide)."""
        self._timer.stop()

    def flush(self) -> None:
        """Write now, without the 2 s (closing, 启用到设备, the guides)."""
        self._timer.stop()
        self._settle.stop()
        self._pump()

    def retry(self) -> None:
        """The banner's 重试: try the same content once more."""
        self._failed_digest = ""
        self._agent_failed = None
        self._error = ""
        self.flush()

    @property
    def has_unwritten(self) -> bool:
        """There are edits that are not in the device yet."""
        vm = self._vm
        draft = vm.draft
        agent = vm.normal_agent
        return bool(self._timer.isActive() or self._editor_dirty
                    or (draft is not None and draft.is_dirty)
                    or (agent.connected and agent.loaded and agent.dirty))

    # -- the queue ---------------------------------------------------------------

    def _on_changed(self, *_args) -> None:
        vm = self._vm
        ready = vm.model.state is AppState.READY
        if ready and not self._was_ready:
            # Reconnected: what failed because the link went away gets one more go,
            # and edits made while offline go out once the reconnect has settled.
            self._failed_digest = ""
            self._agent_failed = None
            self._error = ""
            self._waiting = True
            if self.has_unwritten:
                self._reconnect_tries = RECONNECT_TRIES
                self._settle.start()
        elif not ready:
            self._settle.stop()
            self._reconnect_tries = 0
            self._from_settle = False
        self._was_ready = ready
        transaction = vm.write_transaction
        if transaction.state in _WRITING_STATES:
            self._in_flight = True
        if self._in_flight and not ready:
            self._link_lost = True   # the link went away mid-write
        if (self._in_flight and transaction.state not in _WRITING_STATES
                and transaction.state is not ConfigTransactionState.UNKNOWN):
            self._in_flight = False
            link_lost, self._link_lost = self._link_lost, False
            self._waiting = True   # edits made meanwhile go out next
            from_settle, self._from_settle = self._from_settle, False
            if transaction.state is ConfigTransactionState.ACTIVE:
                self._wrote = True
                self._reconnect_tries = 0
            elif transaction.state is ConfigTransactionState.FAILED and not link_lost:
                if from_settle and self._reconnect_tries > 1:
                    # The write right after a reconnect: once more by itself, after a pause.
                    self._reconnect_tries -= 1
                    self._settle.start()
                else:
                    # (The link went away mid-write: reconnecting tries once more instead.)
                    self._failed_digest = transaction.candidate_digest or self._draft_digest()
                    self._error = transaction.message
            elif transaction.state is ConfigTransactionState.CONFLICT:
                vm.request_device_config_refresh()   # read again; never overwrite
        agent = vm.normal_agent
        if self._agent_ours and not agent.busy:
            self._agent_ours = False
            if agent.dirty and not agent.uncertain:
                self._agent_failed = agent.draft
                self._error = agent.message
            elif not agent.dirty:
                self._wrote = True
            self._waiting = True
        if self._waiting and not self._timer.isActive() and not self._pumping:
            self._pump()
        else:
            self._refresh_status()

    def _settled(self) -> None:
        self._from_settle = True
        self._waiting = True
        if not self._timer.isActive() and not self._pumping:
            self._pump()

    def _draft_digest(self) -> str:
        draft = self._vm.draft
        return config_digest(draft.config) if draft is not None else ""

    def _pump(self) -> None:
        if self._pumping:
            return
        self._pumping = True
        try:
            self._start_next_write()
        finally:
            self._pumping = False
        self._refresh_status()

    def _start_next_write(self) -> None:
        vm = self._vm
        self._waiting = False
        transaction = vm.write_transaction
        if self._timer.isActive():
            return
        if self._settle.isActive():
            self._waiting = True   # just reconnected: after the reconnect's own reads
            return
        if (transaction.is_busy or vm.normal_agent.busy
                or transaction.state is ConfigTransactionState.UNKNOWN):
            self._waiting = True
            return
        if transaction.state in {ConfigTransactionState.CONFLICT, ConfigTransactionState.AWAITING_CONFIRMATION}:
            return   # the user decides (conflict) or a guide confirms by itself
        if self._editor_dirty and self._editor_hook is not None:
            self._committing = True
            try:
                ready = self._editor_hook()
            finally:
                self._committing = False
            if not ready:
                return
        self._editor_dirty = False
        if vm.autosave_block_reason()[0]:
            self._waiting = True
            return
        draft = vm.draft
        if draft is not None and draft.is_dirty:
            digest = config_digest(draft.config)
            if digest == self._failed_digest:
                return
            try:
                vm.prepare_device_write(confirm_after_validation=True)
            except ValueError as exc:
                self._failed_digest = digest
                self._error = str(exc)
                return
            if vm.write_transaction.state is ConfigTransactionState.CONFLICT:
                vm.request_device_config_refresh()   # the base is old: read again, never overwrite
            return
        agent = vm.normal_agent
        if agent.connected and agent.supported and agent.loaded and agent.dirty and not agent.uncertain:
            if agent.draft == self._agent_failed:
                return
            if vm.normal_agent_write_block_reason():
                self._waiting = True
                return
            try:
                self._agent_ours = True
                agent.save()
            except ValueError as exc:
                self._agent_ours = False
                self._agent_failed = agent.draft
                self._error = str(exc)

    # -- what the capsule shows ----------------------------------------------------

    def _compute(self) -> tuple[AutosaveState, str, str]:
        vm = self._vm
        transaction = vm.write_transaction
        agent = vm.normal_agent
        if transaction.state in _WRITING_STATES or (self._agent_ours and agent.busy):
            snapshot = vm.model.snapshot
            held = (transaction.state is ConfigTransactionState.PENDING and snapshot is not None
                    and snapshot.status.get("inputs_neutral") is False)
            return (AutosaveState.WRITING, "waiting_release" if held else "",
                    "松开按键后写入" if held else "正在写入设备")
        if transaction.state is ConfigTransactionState.UNKNOWN:
            return AutosaveState.FAILED, "unknown", "不确定有没有存进设备"
        if transaction.state is ConfigTransactionState.CONFLICT:
            return AutosaveState.FAILED, "conflict", "设备上的设置在别处改过了"
        draft = vm.draft
        draft_dirty = draft is not None and draft.is_dirty
        agent_dirty = agent.connected and agent.loaded and agent.dirty
        if not (self._editor_dirty or draft_dirty or agent_dirty):   # changed back: nothing to write
            return (AutosaveState.WRITTEN if self._wrote else AutosaveState.IDLE), "", ""
        reason, message = vm.autosave_block_reason()
        if reason in {"offline", "readonly"}:
            return AutosaveState.PENDING, reason, message
        if self._timer.isActive() or self._editor_dirty:
            return AutosaveState.PENDING, "debounce", "停手 2 秒后写入设备"
        if self._settle.isActive():
            return AutosaveState.PENDING, "busy", "设备正忙，忙完自动写入"
        if ((draft_dirty and self._failed_digest and config_digest(draft.config) == self._failed_digest)
                or (agent_dirty and self._agent_failed is not None and agent.draft == self._agent_failed)):
            return AutosaveState.FAILED, "failed", self._error or "没保存上"
        if reason:
            return AutosaveState.PENDING, reason, message
        return AutosaveState.PENDING, "debounce", "停手 2 秒后写入设备"

    def _refresh_status(self) -> None:
        state, reason, message = self._compute()
        status = AutosaveStatus(state, reason, message, self._clock())
        if status.same_as(self._status):
            return
        self._status = status
        self.status_changed.emit(status)
