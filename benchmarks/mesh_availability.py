"""Reproduce OBS-2 projection cost on either side of the change."""

import json
import resource
import time
import zlib
from statistics import median, quantiles
from types import SimpleNamespace as Obj

from benchmarks.snapshot_fixtures import NOW, STEADY, fixture
from custom_components.spectrum_observatory.mesh_observations import MeshCache
from custom_components.spectrum_observatory.snapshots import build_snapshot


def measure(enabled):
    runtime = fixture("passive")
    nodes = {
        index: Obj(
            available=True,
            endpoints={0: None},
            node_data=Obj(attributes={"0/53/0": 15, "0/53/36": index, "0/54/4": -61}),
        )
        for index in range(256)
    }
    client = Obj(
        connection=Obj(connected=True),
        _nodes=nodes,
        get_nodes=lambda: list(nodes.values()),
    )
    adapter = Obj(matter_client=client)
    bridge = Obj(state="loaded", runtime_data=Obj(adapter=adapter))

    def lookup(domain, **kwargs):
        return [bridge] if enabled and domain in ("matter", "otbr") else []

    cache = MeshCache(Obj(config_entries=Obj(async_entries=lookup)))
    runtime.mesh = cache
    checks, projections = [], []
    for i in range(-39, 200):
        at, steady = NOW + i * 30, STEADY + i * 30
        start = time.perf_counter_ns()
        cache.refresh(at=at, steady=steady)
        mid = time.perf_counter_ns()
        payload = build_snapshot(runtime, at, steady, view="summary")
        data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
        end = time.perf_counter_ns()
        if i >= 0:
            checks.append((mid - start) / 1000)
            projections.append((end - mid) / 1000)
    print("configured" if enabled else "absent", len(data), len(zlib.compress(data)))
    for values in (checks, projections):
        print(round(median(values), 1), round(quantiles(values, n=20)[18], 1))
    print("peak KiB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    measure(False)
    measure(True)
