"""Offline Space Race round-trip comparison. Never sends game actions."""

import json
import math
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
STEP = 60
MIN_STAY = 60
LEAD = 120
MAX_LEG = 3000


def pair(outward, inward, end, hours):
    def arrival(r):
        return r["depart_tick"] + round(r["tof_hours"] / hours)

    back = sorted(
        (r for r in inward if arrival(r) <= end), key=lambda r: -r["depart_tick"]
    )
    i = 0
    best = None
    ret = None
    for out in sorted(outward, key=arrival, reverse=True):
        while i < len(back) and back[i]["depart_tick"] >= arrival(out) + MIN_STAY:
            if ret is None or back[i]["dv_total"] < ret["dv_total"]:
                ret = back[i]
            i += 1
        if ret is None:
            continue
        score = out["dv_total"] + ret["dv_total"]
        if best is None or score < best["travel_cost_index"]:
            best = {
                "depart": out["depart_tick"],
                "arrive": arrival(out),
                "stay": ret["depart_tick"] - arrival(out),
                "return": arrival(ret),
                "travel_cost_index": score,
            }
    if best:
        best["travel_cost_index"] = round(best["travel_cost_index"], 2)
    return best


def scan(cat, event, kit):
    sys.path.insert(0, str(kit))
    from astrokit.catalog import prepare_catalog
    from astrokit.transfer import SIM_HOURS_PER_TICK, porkchop

    hours = event["sim_hours_per_tick"]
    if not math.isclose(hours, SIM_HOURS_PER_TICK):
        raise ValueError("Time mismatch")
    nodes = prepare_catalog(cat)["nodes"]
    end = event["default_match_ticks"]
    departures = range(cat["tick"] + LEAD, end - STEP, STEP)
    durations = [
        hours * n for n in range(STEP, min(MAX_LEG, end - cat["tick"]) + 1, STEP)
    ]
    rows = {}
    for node in cat["nodes"]:
        name = node["id"]
        if not name.startswith(("nea_", "belt_", "trojan_")):
            continue
        try:
            out = porkchop(nodes, "earth", name, departures, durations)[1]
            back = porkchop(nodes, name, "earth", departures, durations)[1]
            rows[name] = pair(out, back, end, hours)
        except ValueError:
            rows[name] = None
    return {"tick": cat["tick"], "step": STEP, "min_stay": MIN_STAY, "routes": rows}


if __name__ == "__main__":
    result = scan(
        json.loads((DATA / "mining-catalog.json").read_text()),
        json.loads((DATA / "event.json").read_text()),
        Path(sys.argv[1]).resolve(),
    )
    (DATA / "mining-routes.json").write_text(json.dumps(result, indent=2))
    print(result)
