"""Background execution for long-running workflow operations.

Pairing, registration, detection, OCR, translation and rendering can block
for seconds to minutes. Running them on the GUI thread froze the window and
forced re-entrant ``QApplication.processEvents()`` calls. This module runs
those callables on a single-slot ``QThreadPool`` and reports progress,
results and failures through queued signal connections, so every widget
interaction stays on the GUI thread.

Workers receive a progress callback with the same ``(index, count, page_id)
-> bool`` contract as the workflow layer; returning ``False`` asks the
workflow to stop before the next unit of work. A worker must only touch
plain Python objects (the project document, adapters) and must not create
widgets or read them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

ProgressCallback = Callable[[int, int, str], bool]
TaskWork = Callable[[ProgressCallback], Any]
SuccessCallback = Callable[[Any], None]
FailureCallback = Callable[[Exception], None]
ProgressHandler = Callable[[int, int, str], None]


class TaskSignals(QObject):
    """Emitted from the worker thread; Qt queues delivery to the owner."""

    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(object)


class BackgroundTask(QRunnable):
    def __init__(self, work: TaskWork, signals: TaskSignals, cancel: threading.Event) -> None:
        super().__init__()
        self._work = work
        self._signals = signals
        self._cancel = cancel

    def run(self) -> None:  # noqa: N802 - Qt naming
        try:
            result = self._work(self._progress)
        except Exception as exc:  # noqa: BLE001 - reported on the GUI thread
            self._signals.failed.emit(exc)
        else:
            self._signals.finished.emit(result)

    def _progress(self, index: int, count: int, page_id: str) -> bool:
        self._signals.progress.emit(index, count, page_id)
        return not self._cancel.is_set()


class TaskRunner(QObject):
    """Executes one workflow task at a time and reports back on the GUI thread.

    ``run`` returns ``False`` without starting when a task is already
    running, which is the re-entrancy guard for every workflow action.
    """

    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._cancel = threading.Event()
        self._signals: TaskSignals | None = None
        self._on_success: SuccessCallback | None = None
        self._on_failed: FailureCallback | None = None
        self._on_progress: ProgressHandler | None = None
        self._busy = False

    @property
    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        self._cancel.set()

    def run(
        self,
        work: TaskWork,
        *,
        on_success: SuccessCallback,
        on_failed: FailureCallback,
        on_progress: ProgressHandler | None = None,
    ) -> bool:
        if self._busy:
            return False
        self._busy = True
        self._cancel.clear()
        self._on_success = on_success
        self._on_failed = on_failed
        self._on_progress = on_progress
        self._signals = TaskSignals(self)
        self._signals.progress.connect(self._handle_progress)
        self._signals.finished.connect(self._handle_finished)
        self._signals.failed.connect(self._handle_failed)
        self._pool.start(BackgroundTask(work, self._signals, self._cancel))
        self.busy_changed.emit(True)
        return True

    @Slot(int, int, str)
    def _handle_progress(self, index: int, count: int, page_id: str) -> None:
        if self._on_progress is not None:
            self._on_progress(index, count, page_id)

    @Slot(object)
    def _handle_finished(self, result: object) -> None:
        callback, self._on_success = self._on_success, None
        self._finish()
        if callback is not None:
            callback(result)

    @Slot(object)
    def _handle_failed(self, error: object) -> None:
        callback, self._on_failed = self._on_failed, None
        self._finish()
        if callback is not None:
            if isinstance(error, Exception):
                callback(error)
            else:  # A base exception or stray object; keep the contract typed.
                callback(RuntimeError(str(error)))

    def _finish(self) -> None:
        self._on_progress = None
        if self._signals is not None:
            self._signals.deleteLater()
            self._signals = None
        self._busy = False
        self.busy_changed.emit(False)


def wait_for_idle(runner: TaskRunner, timeout_ms: int = 10000) -> bool:
    """Spin the event loop until ``runner`` is idle; a helper for offscreen tests."""

    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if not runner.busy:
            return True
        time.sleep(0.01)
    return False
