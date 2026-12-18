"""Explicit receiver expectations, independent of the strength of any RF signal."""

from .measurements import MAX_SOURCES, SOURCE_ID

EXPECTED_RECEIVERS = "expected_receivers"
STARTUP_GRACE_S = 15


class ReceiverListError(ValueError):
    """Expose a translation key without echoing submitted receiver text."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def parse_receiver_ids(value: str) -> tuple[str, ...]:
    """Parse the option without renaming, case-folding, or silently deduping IDs."""
    if not isinstance(value, str) or len(value) > MAX_SOURCES * 40:
        raise ReceiverListError("invalid_receivers")
    if not value.strip():
        return ()
    ids = tuple(part.strip() for part in value.split(","))
    if len(ids) > MAX_SOURCES:
        raise ReceiverListError("too_many_receivers")
    if "" in ids:
        raise ReceiverListError("empty_receiver_id")
    if not all(SOURCE_ID.fullmatch(uid) for uid in ids):
        raise ReceiverListError("invalid_receiver_id")
    if len(set(ids)) != len(ids):
        raise ReceiverListError("duplicate_receiver_id")
    return ids


class ReceiverWatch:
    """Health of expected fixed-band feeds, measured on the monotonic clock."""

    def __init__(self, expected, *, started, grace=STARTUP_GRACE_S):
        self.expected = tuple(expected)
        self.startup_until = started + grace

    def snapshot(self, power, now, *, enabled):
        rows = []
        for uid in self.expected:
            tracker = power.status(uid, now) if enabled else None
            if tracker is not None:
                rows.append(tracker)
            else:
                state = (
                    ("waiting" if now < self.startup_until else "missing")
                    if enabled
                    else "disabled"
                )
                rows.append(
                    {
                        "id": uid,
                        "state": state,
                        "measured_at": None,
                        "report_interval_s": None,
                    }
                )
        flags = {row["state"] for row in rows}
        if not self.expected:
            state, fault = "not_configured", None
        elif not enabled:
            state, fault = "disabled", None
        elif flags.intersection({"stale", "missing"}):
            state, fault = "fault", True
        elif "waiting" in flags:
            state, fault = "waiting", None
        else:
            state, fault = "reporting", False
        return {
            "state": state,
            "fault": fault,
            "expected": len(rows),
            "reporting": sum(row["state"] == "reporting" for row in rows),
            "receivers": rows,
        }

    def deadline(self, power, now, *, enabled):
        if not enabled or not self.expected:
            return None
        candidates = [power.next_expiry(now, self.expected)]
        if now < self.startup_until and any(
            power.status(uid, now) is None for uid in self.expected
        ):
            candidates.append(self.startup_until)
        return min(
            (candidate for candidate in candidates if candidate is not None),
            default=None,
        )
