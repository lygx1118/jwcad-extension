from __future__ import annotations

import threading
from contextvars import ContextVar


class JobCancelled(Exception):
    """Raised when the user cancels a running batch job."""


class JobControl:
    """Pause / resume / cancel a worker-thread batch job."""

    def __init__(self) -> None:
        self._running = threading.Event()
        self._running.set()
        self._cancel = threading.Event()

    def pause(self) -> None:
        if not self._cancel.is_set():
            self._running.clear()

    def resume(self) -> None:
        self._running.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._running.set()

    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    def is_paused(self) -> bool:
        return not self._running.is_set() and not self._cancel.is_set()

    def checkpoint(self, *, wait_if_paused: bool = True) -> None:
        if self._cancel.is_set():
            raise JobCancelled("用户已取消")
        if wait_if_paused:
            while not self._running.is_set():
                if self._cancel.is_set():
                    raise JobCancelled("用户已取消")
                self._running.wait(timeout=0.2)
        if self._cancel.is_set():
            raise JobCancelled("用户已取消")


_active_job: ContextVar[JobControl | None] = ContextVar("jww_exchange_job", default=None)


def get_active_job() -> JobControl | None:
    return _active_job.get()


def activate_job(job: JobControl | None):
    return _active_job.set(job)


def deactivate_job(token) -> None:
    _active_job.reset(token)


def checkpoint(*, wait_if_paused: bool = True) -> None:
    job = get_active_job()
    if job is not None:
        job.checkpoint(wait_if_paused=wait_if_paused)
