"""Background job helper: run backend calls off the GUI thread.

Signals are owned by an object created in the GUI thread, so emissions from
the worker thread are delivered safely (queued) to GUI slots.
"""

from __future__ import annotations

import sys
import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class JobSignals(QObject):
    done = Signal(object)
    failed = Signal(str)
    token = Signal(str)
    event = Signal(str, object)   # (kind, payload) for progress updates


class Job(QRunnable):
    """Runs ``fn(signals, stop_event, *args)`` in the global thread pool."""

    def __init__(self, fn: Callable[..., Any], *args: Any) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.fn, self.args = fn, args
        self.signals = JobSignals()
        self.stop = threading.Event()

    def run(self) -> None:  # noqa: D401 - Qt API
        try:
            try:
                result = self.fn(self.signals, self.stop, *self.args)
            except Exception as exc:  # noqa: BLE001 - reported to the UI
                if sys.stderr is not None:  # windowed builds may have no stderr
                    traceback.print_exc()
                self.signals.failed.emit(str(exc) or type(exc).__name__)
                return
            self.signals.done.emit(result)
        except RuntimeError:
            pass  # the window was closed while this job was finishing; nothing left to update


class JobRunner:
    """Keeps jobs alive until they finish and offers a simple start() API."""

    def __init__(self) -> None:
        self.pool = QThreadPool.globalInstance()
        self._jobs: set[Job] = set()

    def start(self, fn, *args, on_done=None, on_failed=None, on_token=None, on_event=None) -> Job:
        job = Job(fn, *args)
        self._jobs.add(job)
        if on_done:
            job.signals.done.connect(on_done)
        if on_failed:
            job.signals.failed.connect(on_failed)
        if on_token:
            job.signals.token.connect(on_token)
        if on_event:
            job.signals.event.connect(on_event)
        job.signals.done.connect(lambda *_: self._jobs.discard(job))
        job.signals.failed.connect(lambda *_: self._jobs.discard(job))
        self.pool.start(job)
        return job

    def stop_all(self) -> None:
        for job in list(self._jobs):
            job.stop.set()

    def wait(self, ms: int = 5000) -> bool:
        return self.pool.waitForDone(ms)
