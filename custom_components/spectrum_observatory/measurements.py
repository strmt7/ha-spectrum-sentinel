"""Shared measurement constraints, independent of Core and receiver hardware."""

import re

DOMAIN = "spectrum_observatory"
MAX_SOURCES = 8
POWER_UNITS = ("dBm", "dBFS", "dB relative")
SOURCE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}\Z")


def bounded_number(value, low, high, name):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Invalid {name}")
    return float(value)


def remaining_lifetime(lifetime, received_at, measured_at):
    """Translate wall-clock age at admission into a monotonic time budget."""
    return lifetime - max(0.0, received_at - measured_at)
