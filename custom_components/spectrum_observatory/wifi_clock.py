"""Invalidate Wi-Fi activity across Linux suspend without changing HA time bases."""

import time

# Ignore small clock sampling differences. Never use wall time for this check.
_TOLERANCE_S = 0.1


def _suspend_offset() -> float | None:
    if not hasattr(time, "CLOCK_BOOTTIME"):
        return None
    try:
        before = time.monotonic()
        boot = time.clock_gettime(time.CLOCK_BOOTTIME)
        after = time.monotonic()
    except (OSError, ValueError):
        return None
    # Preemption during sampling can otherwise look like a resume.
    if after - before > _TOLERANCE_S:
        return None
    return boot - (before + after) / 2


class SuspendEpoch:
    """Event-loop owned. Each change permanently invalidates earlier readings."""

    def __init__(self):
        self._offset = None
        self._epoch = 0

    def __call__(self) -> int:
        offset = _suspend_offset()
        if offset is None or self._offset is None:
            changed = offset != self._offset
        else:
            changed = abs(offset - self._offset) > _TOLERANCE_S
        if changed:
            self._offset = offset
            self._epoch += 1
        return self._epoch


suspend_epoch = SuspendEpoch()
