"""Verify the frozen public Matter projection and exercise either cache model."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence/matter-replay"
TREE = "5e465cda25bcc78c1ab705e561f1becdffa08580"
PATHS = (
    "0/53/0",
    "0/53/36",
    "0/53/38",
    "0/53/54",
    "0/54/3",
    "0/54/4",
    "0/54/5",
    "0/54/6",
    "0/55/2",
)
VERSION_PATH = "0/54/2"
ROLE_PATH = "0/53/1"


def project(directory, paths=PATHS):
    """Authenticate the complete Core nodes tree before parsing any input."""
    files = sorted(directory.iterdir(), key=lambda f: f.name)
    if len(files) != 137:
        raise ValueError("Expected the complete pinned directory of 137 files")
    tree = bytearray()
    inputs = []
    for f in files:
        if f.is_symlink() or not f.is_file() or f.suffix != ".json":
            raise ValueError("Expected regular JSON files")
        with f.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Unexpected fixture size")
        inputs.append(raw)
        tree.extend(
            b"100644 "
            + f.name.encode()
            + b"\0"
            + hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).digest()
        )
    if hashlib.sha1(f"tree {len(tree)}\0".encode() + tree).hexdigest() != TREE:
        raise ValueError("Core Git tree mismatch")
    groups = Counter()
    for raw in inputs:
        node = json.loads(raw)
        attrs = node["attributes"]
        selected = {k: attrs[k] for k in paths if k in attrs}
        groups[json.dumps([node["available"], selected], sort_keys=True)] += 1
    return [
        {"count": count, "available": available, "attributes": attrs}
        for key, count in sorted(groups.items())
        for available, attrs in [json.loads(key)]
    ]


def expected(attrs):
    """Single-endpoint oracle for the in-domain public samples, including zeros."""
    rows = []
    channel, cca, busy, fcs, wifi, rssi, lost, received, packets = (
        attrs.get(path) for path in PATHS
    )
    if any(v is not None for v in (channel, cca, busy, fcs)):
        row = dict(
            family="matter_thread",
            state="reported",
            channels=() if channel is None else (channel,),
            cca_reports=int(cca is not None),
        )
        if channel is not None:
            row["channel_reports"] = 1
            if (role := attrs.get(ROLE_PATH)) is not None:
                assert role in (2, 3, 4, 5)
                row["thread_roles"] = ((role, 1),)
        if cca is not None:
            row["cca_errors"] = (cca, cca)
        if busy is not None:
            row["busy_reports"] = 1
            row["busy_errors"] = (busy, busy)
        if fcs is not None:
            row["fcs_reports"] = 1
            row["fcs_errors"] = (fcs, fcs)
        rows.append(row)
    if any(v is not None for v in (wifi, rssi, lost, received)):
        row = dict(family="matter_wifi", state="reported")
        if wifi is not None:
            row["channel_reports"] = 1
            row["channels"] = (wifi,)
            if attrs.get(VERSION_PATH) is not None:
                assert attrs[VERSION_PATH] == 3
                row["wifi_versions"] = ((3, 1),)
        if rssi is not None:
            row["rssi_reports"] = 1
            row["rssi_dbm"] = (rssi, rssi)
            if wifi is not None:
                row["channel_rssi_dbm"] = ((wifi, 1, rssi, rssi),)
        if lost is not None:
            row["beacons_lost_reports"] = 1
            row["beacons_lost"] = (lost, lost)
        if received is not None:
            row["beacons_received_reports"] = 1
            row["beacons_received"] = (received, received)
        rows.append(row)
    if packets is not None:
        rows.append(dict(family="matter_ethernet", state="reported", wired_reports=1))
    return tuple(rows) or (dict(family="matter", state="no_data"),)


def replay(read, combined):
    raw = (EVIDENCE / "profiles.json").read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "6d8d807718688a8d057cf13a2b6a091f13df3dcb4aa9c5eb0aebf9f4c1ce7e29"
    )
    profiles = json.loads(raw)
    assert len(profiles) == 52
    _check_profiles(profiles, read, combined, extended=False)
    raw = (EVIDENCE / "profiles-with-version.json").read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "669a82df83f7071df9cefe2b170f747a375b11671081b1585cb0bccd0d456fa8"
    )
    profiles = json.loads(raw)
    assert len(profiles) == 53
    _check_profiles(profiles, read, combined, extended=True)

    raw = (EVIDENCE / "profiles-with-roles.json").read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "de8a88aa843b2a047eba1a63236b1591f9c152328b2c98686353cd5c84dcb3d8"
    )
    profiles = json.loads(raw)
    assert len(profiles) == 58
    _check_profiles(profiles, read, combined, extended=True, roles=True)


def _check_profiles(profiles, read, combined, *, extended, roles=False):
    # Each public file becomes one synthetic node. These counts describe the
    # pinned examples only. Repeated profiles must retain their multiplicity.
    nodes = [
        (dict(p["attributes"]), p["available"])
        for p in profiles
        for _ in range(p["count"])
    ]
    thread, wifi, ethernet = combined(nodes)
    assert (
        thread["channel_reports"],
        thread["cca_reports"],
        thread["busy_reports"],
        thread["fcs_reports"],
    ) == (42, 30, 30, 30)
    assert (
        wifi["channel_reports"],
        wifi["rssi_reports"],
        wifi["beacons_lost_reports"],
    ) == (26, 26, 1)
    assert thread["channel_nodes"] == ((11, 2), (15, 8), (20, 1), (25, 31))
    assert wifi["channel_nodes"] == ((1, 5), (3, 1), (6, 11), (10, 1), (11, 8))
    assert wifi["channel_rssi_dbm"] == (
        (1, 5, -73, -36),
        (3, 1, -56, -56),
        (6, 11, -88, -45),
        (10, 1, -85, -85),
        (11, 8, -66, -41),
    )
    assert "beacons_received_reports" not in wifi
    if roles:
        assert thread["thread_roles"] == ((2, 18), (3, 1), (4, 7), (5, 16))
    else:
        assert "thread_roles" not in thread
    if extended:
        assert wifi["wifi_versions"] == ((3, 26),)
        assert (
            sum(
                p["count"]
                for p in profiles
                if p["available"] and p["attributes"].get(VERSION_PATH) == 3
            )
            == 34
        )
    else:
        assert "wifi_versions" not in wifi
    assert ethernet["wired_reports"] == 14
    totals = Counter()
    for profile in profiles:
        attrs = profile["attributes"]
        available = profile["available"]
        target = expected(attrs if available else {})
        rows = read(dict(attrs), available)
        assert rows == target, (rows, target)
        totals[tuple(row["family"] for row in rows)] += profile["count"]
    assert totals == {
        ("matter",): 61,
        ("matter_thread",): 41,
        ("matter_wifi",): 21,
        ("matter_thread", "matter_ethernet"): 6,
        ("matter_wifi", "matter_ethernet"): 5,
        ("matter_ethernet",): 3,
    }, totals


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass the pinned Home Assistant Core fixtures/nodes directory")
    if project(Path(sys.argv[1])) != json.loads(
        (EVIDENCE / "profiles.json").read_bytes()
    ):
        raise SystemExit("Projection differs from the checked-in profiles")
    if project(Path(sys.argv[1]), (*PATHS, VERSION_PATH)) != json.loads(
        (EVIDENCE / "profiles-with-version.json").read_bytes()
    ):
        raise SystemExit("Wi-Fi version projection differs from pinned inputs")
    if project(Path(sys.argv[1]), (*PATHS, VERSION_PATH, ROLE_PATH)) != json.loads(
        (EVIDENCE / "profiles-with-roles.json").read_bytes()
    ):
        raise SystemExit("Thread role projection differs from pinned inputs")
    print("Verified 137 inputs and three projections")
