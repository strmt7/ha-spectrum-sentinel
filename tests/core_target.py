"""Enforce the selected Core compatibility target in every isolated smoke test."""

import os
import sys
from importlib.metadata import version
from pathlib import Path

FLOOR = "2026.12.2"
STABLE = "2026.12.3"


def require_core():
    """Reject version drift, unknown targets and optimized test runs."""
    if not __debug__ or Path(__file__).resolve().parents[1] != Path("/src"):
        raise RuntimeError("Run with assertions in the isolated Core test container")
    expected = os.environ.get("EXPECTED_CORE", FLOOR)
    installed = version("homeassistant")
    if expected not in (FLOOR, STABLE) or installed != expected:
        raise RuntimeError(f"Expected pinned Core {expected}, found {installed}")
    print(f"Verified Home Assistant Core {installed}", file=sys.stderr, flush=True)
