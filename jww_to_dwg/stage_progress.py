from __future__ import annotations

from typing import Callable

from jww_to_dwg.job_control import checkpoint

StageProgressCallback = Callable[[int, int, str], None]


class StageProgressTracker:
    """Fine-grained sub-progress reporter. total=0 means indeterminate animation."""

    def __init__(self, callback: StageProgressCallback | None = None) -> None:
        self._callback = callback
        self._current = 0
        self._total = 1
        self._message = ""

    @property
    def current(self) -> int:
        return self._current

    @property
    def total(self) -> int:
        return self._total

    def set_total(self, total: int) -> None:
        self._total = max(1, int(total))

    def add_steps(self, count: int) -> None:
        extra = max(0, int(count))
        if extra:
            self._total += extra

    def step(self, message: str) -> None:
        checkpoint()
        self._current += 1
        self._message = message
        if self._current > self._total:
            self._total = self._current
        self._emit()

    def indeterminate(self, message: str) -> None:
        checkpoint()
        self._message = message
        if self._callback:
            self._callback(0, 0, message)

    def phase(self, current: int, total: int, message: str) -> None:
        """Show a nested determinate sub-task without advancing the outer step count."""
        checkpoint()
        self._message = message
        if self._callback:
            self._callback(max(0, int(current)), max(1, int(total)), message)

    def clear(self) -> None:
        self._message = ""
        if self._callback:
            self._callback(0, 0, "")

    def _emit(self) -> None:
        if self._callback:
            current = min(self._current, self._total) if self._total > 0 else 0
            self._callback(current, self._total, self._message)
