"""Run the reference planner against synthetic adapters, with no hardware I/O."""

import json
from dataclasses import replace

from .planner import Band, Grant, Intent, Mode, Offer, RouteKey, State, WakeEffect, plan


def main():
    now = 1_000
    band = Band(2_436_000_000, 2_438_000_000)
    antenna = RouteKey("example-rx", "capture", "rx-port", 1)
    bridge = RouteKey("example-bridge", "cache", "shared-radio", 1)
    sleeping = Offer(
        antenna,
        Mode.RECEIVE,
        "fixed-power",
        State.SUSPENDED,
        now,
        2_000,
        (band,),
        2_000_000,
        WakeEffect.RX_SAFE,
    )
    cached = Offer(bridge, Mode.OBSERVE, "ble-ads", State.READY, now, 2_000)
    wanted = Intent(Mode.RECEIVE, "fixed-power", 750, band, True, True)
    allowed = Grant(
        antenna, Mode.RECEIVE, "fixed-power", band, 1_000, 4_000, True, True
    )
    cases = (
        (
            "cache-already-available",
            (cached,),
            Intent(Mode.OBSERVE, "ble-ads", 100),
            (),
        ),
        ("dedicated-rx-approved", (sleeping,), wanted, (allowed,)),
        ("ungranted-sleeping-rx", (sleeping,), wanted, ()),
        (
            "hardware-blocked",
            (replace(sleeping, state=State.HARD_BLOCKED),),
            wanted,
            (allowed,),
        ),
        ("cached-ads-not-spectrum", (cached,), wanted, ()),
    )
    result = []
    for label, offers, intent, grants in cases:
        decision = plan(offers, intent, grants, now_ms=now)
        result.append(
            {
                "scenario": label,
                "proposed_steps": list(decision.choice.steps)
                if decision.choice
                else [],
                "reasons": [item.reason for item in decision.rejected],
            }
        )
    print(
        json.dumps(
            {"mode": "synthetic_dry_run", "hardware_actions": 0, "results": result},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
