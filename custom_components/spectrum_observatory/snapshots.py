"""Project cached observations at a single wall and monotonic clock pair."""

from .receiver_paths import describe_paths

VIEWS = ("summary", "power", "survey")


def validate_selection(view, source, sweep_source):
    if view is None:
        return
    if (
        view not in VIEWS
        or (source is not None and view != "power")
        or (sweep_source is not None and view != "survey")
    ):
        raise ValueError("Invalid snapshot view or selector")


def build_snapshot(runtime, now, steady, source=None, sweep_source=None, *, view=None):
    validate_selection(view, source, sweep_source)
    sources = runtime.power.summary(steady)
    if source is None and view in (None, "power"):
        source = next(
            (
                row["id"]
                for state in ("elevated", "candidate", "observing", "learning")
                for row in sources
                if row["state"] == state
            ),
            None,
        )
    local_wifi = runtime._local_wifi(steady)
    relays = runtime.remote_wifi.summary(steady)
    # A clock correction can arrive between collection and this request.
    # Keep the projection read-only. The next check owns any window reset.
    trends = runtime.trends
    data = {
        "at": now,
        "alarm": runtime.power.alarm(steady),
        "feed_enabled": bool(runtime.digest),
        "power_sources": sources,
        **(
            {"power": runtime.power.detail(source, steady)}
            if view in (None, "power")
            else {}
        ),
        "receiver_health": runtime.receiver_health(steady),
        "recent_rises": [
            runtime._rise_summary(record, now, steady)
            for record in runtime.recent_rises
        ],
        "sweep_sources": runtime.sweeps.summary(steady),
        **(
            {"sweep": runtime.sweeps.detail(sweep_source, steady)}
            if view in (None, "survey")
            else {}
        ),
        "wifi_sources": ([local_wifi] if local_wifi is not None else []) + relays,
        "wifi_hardware": runtime.wifi_hardware.snapshot(steady)
        if runtime.wifi_hardware is not None
        else None,
        "wifi_link": runtime.wifi_link.snapshot(steady)
        if runtime.wifi_link is not None
        else None,
        "radio_sources": runtime.radio_telemetry.summary(steady),
        "ble": runtime.ble.snapshot(steady),
        "ble_signal_history": runtime.ble.signal_history(steady),
        "trends": [] if trends and trends[-1]["at"] > now else list(trends),
    }
    if runtime.mesh is None:
        mesh_rows = ({"family": "mesh", "state": "disabled"},)
    else:
        mesh_rows, history = runtime.mesh.snapshot(steady)
        if history:
            data["mesh_history"] = history
    observer = runtime.managed_signals
    signals = observer.summary(steady, now=now) if observer is not None else []
    paths = describe_paths(
        data,
        local_wifi=local_wifi,
        wifi_relays=relays,
        wifi_enabled=runtime.wifi_hardware is not None,
        ble_scanners=runtime.ble.scanner_paths(steady),
        mesh=mesh_rows,
        ha_signals=signals
        or ({"state": "waiting" if observer is not None else "disabled"},),
    )
    if observer is not None and any(row.get("source") for row in signals):
        paths["signal_revision"] = observer.revision
    data["receiver_paths"] = paths
    if view is not None:
        data["view"] = view
    return data
