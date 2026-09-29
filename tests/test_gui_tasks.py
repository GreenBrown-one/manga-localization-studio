"""Offscreen tests for the background task runner and the window busy guard."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

try:
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # Minimal Linux containers may not ship libEGL.
    pytest.skip(f"PySide6 runtime is unavailable: {exc}", allow_module_level=True)

from manga_localization_studio.gui.main_window import MainWindow
from manga_localization_studio.gui.tasks import TaskRunner, wait_for_idle
from manga_localization_studio.persistence import ProjectDocument


@pytest.fixture
def runner() -> TaskRunner:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    return TaskRunner()


@pytest.mark.gui
def test_runner_delivers_progress_and_result(runner: TaskRunner) -> None:
    events: list[tuple[int, int, str]] = []
    results: list[object] = []
    busy_states: list[bool] = []
    runner.busy_changed.connect(busy_states.append)

    def work(progress) -> object:
        progress(1, 3, "page_a")
        progress(2, 3, "page_b")
        return "done"

    assert runner.run(
        work,
        on_success=results.append,
        on_failed=lambda error: pytest.fail(f"unexpected failure: {error}"),
        on_progress=lambda index, count, page_id: events.append((index, count, page_id)),
    )
    assert runner.busy
    assert wait_for_idle(runner)

    assert events == [(1, 3, "page_a"), (2, 3, "page_b")]
    assert results == ["done"]
    assert runner.busy is False
    assert busy_states == [True, False]


@pytest.mark.gui
def test_runner_routes_worker_exception(runner: TaskRunner) -> None:
    failures: list[Exception] = []

    def work(progress) -> object:
        raise RuntimeError("boom")

    runner.run(
        work,
        on_success=lambda result: pytest.fail("success must not fire after a failure"),
        on_failed=failures.append,
    )
    assert wait_for_idle(runner)
    assert len(failures) == 1
    assert str(failures[0]) == "boom"
    assert runner.busy is False


@pytest.mark.gui
def test_runner_rejects_concurrent_start(runner: TaskRunner) -> None:
    release = threading.Event()
    started = threading.Event()

    def blocking(progress) -> object:
        started.set()
        release.wait(timeout=10)
        return "first"

    second_rejected = runner.run(
        blocking,
        on_success=lambda result: None,
        on_failed=lambda error: None,
    )
    assert second_rejected
    assert started.wait(timeout=10)
    assert not runner.run(
        lambda progress: "second",
        on_success=lambda result: None,
        on_failed=lambda error: None,
    )
    release.set()
    assert wait_for_idle(runner)


@pytest.mark.gui
def test_runner_cancel_contract(runner: TaskRunner) -> None:
    """The progress callback reports False after cancel, matching the workflow contract."""

    worker_saw: list[bool] = []
    running = threading.Event()
    cancel_done = threading.Event()

    def work(progress) -> object:
        running.set()
        worker_saw.append(progress(1, 2, "page_a"))
        cancel_done.wait(timeout=10)
        worker_saw.append(progress(2, 2, "page_b"))
        return "stopped-early"

    runner.run(
        work,
        on_success=lambda result: None,
        on_failed=lambda error: None,
    )
    assert running.wait(timeout=10)
    deadline = threading.Event()
    while len(worker_saw) < 1 and deadline.wait(timeout=0.05):
        pass
    runner.cancel()
    cancel_done.set()
    assert wait_for_idle(runner)
    assert worker_saw[0] is True
    assert worker_saw[1] is False


@pytest.mark.gui
def test_main_window_disables_ui_and_blocks_close_while_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    monkeypatch.setattr(
        "manga_localization_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: None,
    )
    project_path = tmp_path / "project.json"
    ProjectDocument.create(project_path, "GUI Tasks")
    window = MainWindow(initial_project=project_path)

    release = threading.Event()
    started = threading.Event()

    def blocking(progress) -> object:
        started.set()
        release.wait(timeout=10)
        return None

    window._run_task(
        blocking,
        on_success=lambda result: None,
        error_title="测试任务",
    )
    assert started.wait(timeout=10)
    assert window.tasks.busy
    assert not window.page_list.isEnabled()
    assert not window.save_action.isEnabled()
    assert not window.localization_panel.isEnabled()

    close_event = QCloseEvent()
    window.closeEvent(close_event)
    assert not close_event.isAccepted()  # busy: the window must refuse to close

    release.set()
    assert wait_for_idle(window.tasks)
    assert window.save_action.isEnabled()
    assert window.localization_panel.isEnabled()

    close_event = QCloseEvent()
    window.closeEvent(close_event)
    assert close_event.isAccepted()
