"""Exclusive-lock engine (Mutex) — anti-race-condition for Write-Back merges.

Two lock layers:
* in-process: ``threading.Lock`` (thread-level mutual exclusion);
* cross-process: an exclusive lock file created with ``O_CREAT | O_EXCL``
  (portable spin-lock with timeout), so several workers/processes merging
  deltas concurrently can never interleave a read-modify-write.

Every acquisition and contention is journalized with timestamps.
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional


class LockTimeoutError(TimeoutError):
    """Raised when the exclusive lock cannot be acquired within the timeout."""


class MutexEngine:
    def __init__(self, lock_dir: str | os.PathLike, name: str = "writeback", timeout: float = 10.0):
        self.lock_dir = Path(lock_dir)
        self.lock_dir.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.lock_dir / f"{name}.lock"
        self.timeout = timeout
        self._thread_lock = threading.Lock()
        # journal + metrics
        self.journal: list[dict] = []
        self.acquisitions = 0
        self.contentions = 0
        self.max_wait_ms = 0.0

    # ------------------------------------------------------------------ API
    @contextmanager
    def locked(self, timeout: Optional[float] = None) -> Iterator[None]:
        """Acquire the exclusive lock (thread + file), yield, then release."""
        wait_timeout = self.timeout if timeout is None else timeout
        # 1) thread-level lock
        if not self._thread_lock.acquire(timeout=wait_timeout):
            raise LockTimeoutError("thread lock acquisition timed out")
        # 2) cross-process file lock (O_EXCL spin with timeout)
        file_fd: Optional[int] = None
        started = time.perf_counter()
        contended = False
        try:
            deadline = started + wait_timeout
            while True:
                try:
                    file_fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
                    break
                except FileExistsError:
                    contended = True
                    if time.perf_counter() >= deadline:
                        raise LockTimeoutError(
                            f"file lock {self.lock_path} not acquired within {wait_timeout}s"
                        )
                    time.sleep(0.005)
            os.write(file_fd, f"pid={os.getpid()} thread={threading.get_ident()}\n".encode())
            wait_ms = (time.perf_counter() - started) * 1000.0
            self.acquisitions += 1
            if contended:
                self.contentions += 1
            self.max_wait_ms = max(self.max_wait_ms, wait_ms)
            self.journal.append({
                "event": "acquired",
                "thread": threading.get_ident(),
                "pid": os.getpid(),
                "wait_ms": round(wait_ms, 3),
                "ts": time.time(),
            })
            yield
        finally:
            if file_fd is not None:
                try:
                    os.close(file_fd)
                finally:
                    try:
                        os.remove(self.lock_path)
                    except FileNotFoundError:
                        pass
            self.journal.append({
                "event": "released",
                "thread": threading.get_ident(),
                "ts": time.time(),
            })
            self._thread_lock.release()

    # -------------------------------------------------------------- metrics
    def metrics(self) -> dict:
        return {
            "acquisitions": self.acquisitions,
            "contentions": self.contentions,
            "max_wait_ms": round(self.max_wait_ms, 3),
            "journal_entries": len(self.journal),
        }
