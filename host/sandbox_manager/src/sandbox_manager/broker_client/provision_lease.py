"""An in-memory, same-process lease; never a credential or approval marker on disk.

The Rust peer enforces the deadline, request bound and immutable plan independently.
The lock serializes exchanges and cleanup. Closing the original pipe revokes the lease.
"""
from __future__ import annotations

import atexit
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any

LEASE_SECONDS = 15 * 60
MAX_REPAIRS = 32
LOCK = threading.RLock()

@dataclass
class Lease:
    key: tuple[str, ...]
    pipe: Any
    broker: Any
    session: Any
    resources: ExitStack
    deadline: float
    remaining: int = MAX_REPAIRS
    timer: threading.Timer | None = None

_current: Lease | None = None

def close() -> None:
    global _current
    with LOCK:
        lease, _current = _current, None
        if lease is not None:
            if lease.timer is not None:
                lease.timer.cancel()
            lease.resources.close()

def take(key: tuple[str, ...]) -> Lease | None:
    # Caller holds LOCK across the exchange, so expiry cannot close an active I/O handle.
    lease = _current
    if lease is None:
        return None
    if lease.key != key or time.monotonic() >= lease.deadline or lease.remaining <= 0:
        close()
        return None
    lease.remaining -= 1
    return lease

def keep(lease: Lease) -> None:
    global _current
    close()
    _current = lease
    def expire() -> None:
        with LOCK:
            if _current is lease:
                close()
    lease.timer = threading.Timer(max(0, lease.deadline - time.monotonic()), expire)
    lease.timer.daemon = True
    lease.timer.start()

atexit.register(close)
