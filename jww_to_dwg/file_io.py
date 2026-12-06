from __future__ import annotations

import shutil
import time
from pathlib import Path

_FILE_BUSY_WINERROR = 32
_FILE_BUSY_ERRNOS = {13, 16, _FILE_BUSY_WINERROR}


def _is_transient_file_lock_error(exc: BaseException) -> bool:
    if not isinstance(exc, OSError):
        return False
    winerror = getattr(exc, "winerror", None)
    if winerror == _FILE_BUSY_WINERROR:
        return True
    return exc.errno in _FILE_BUSY_ERRNOS


def copy2_with_retry(
    src: str | Path,
    dst: str | Path,
    *,
    retries: int = 8,
    delay_seconds: float = 0.25,
) -> None:
    source = Path(src)
    target = Path(dst)
    last_exc: BaseException | None = None
    attempts = max(int(retries), 1)
    for attempt in range(attempts):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            return
        except BaseException as exc:
            if not _is_transient_file_lock_error(exc):
                raise
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(delay_seconds)
    if last_exc is not None:
        raise last_exc
