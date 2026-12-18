"""Shared measurement constraints, independent of Core and receiver hardware."""

import re
from collections import OrderedDict

DOMAIN = "spectrum_observatory"
MAX_SOURCES = 8
POWER_UNITS = ("dBm", "dBFS", "dB relative")
SOURCE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}\Z")


class RetiredSources:
    """Bound replay history for one feed across slot reuse and clock steps."""

    def __init__(self):
        self._times: OrderedDict[str, float] = OrderedDict()
        self._through = float("-inf")

    def __len__(self):
        return len(self._times)

    def cutoff(self, source: str) -> float:
        """Only for absent sources. Active slots have their own latest time."""
        return max(self._through, self._times.get(source, self._through))

    def replace(self, incoming: str, outgoing: str, measured_at: float) -> None:
        """Commit a validated replacement without retaining payloads."""
        self._times.pop(incoming, None)
        self._times[outgoing] = measured_at
        if len(self._times) > MAX_SOURCES:
            # After a clock rollback the oldest evicted timestamp can again
            # be admissible. Keep a conservative floor when dropping its ID.
            _, at = self._times.popitem(last=False)
            self._through = max(self._through, at)


def bounded_number(value, low, high, name):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Invalid {name}")
    return float(value)


def remaining_lifetime(lifetime, received_at, measured_at):
    """Translate wall-clock age at admission into a monotonic time budget."""
    return lifetime - max(0.0, received_at - measured_at)
