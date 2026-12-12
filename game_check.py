"""Replay Fiberglass's own game policy against a local reference simulator."""

import json
import sys
from pathlib import Path

from qualify import DATA, HUB


def setup(root):
    sys.path.insert(0, str(root.resolve()))
    import astrokit
    from astrokit import flight2d as sim

    snapshot = json.loads((DATA / "recovery.json").read_text())
    port = snapshot["home_spaceport"]
    node = next(
        n
        for n in json.loads((DATA / "catalog.json").read_text())["nodes"]
        if n["id"] == HUB
    )
    course = astrokit.corridor_azimuth(
        port["lat_deg"],
        port["min_azimuth_deg"],
        port["max_azimuth_deg"],
        node["orbital_elements"]["inc_deg"],
        alt_km=400,
    )
    opts = {
        "lat_deg": port["lat_deg"],
        "az_deg": course["az_deg"],
        "elevation_m": port["elevation_m"],
        "target_alt_m": 400000,
        "live_wind_shear_ms": port["weather"]["wind_shear_ms"],
    }
    bp = next(iter(snapshot["blueprints"].values()))
    return sim, bp, opts


def replay(root, count):
    import hashlib
    from collections import Counter

    from company import exports

    sim, bp, opts = setup(root)
    source = Path(__file__).with_name("orbit_game.py").read_bytes()
    step = sim.load_vm_script(source.decode())
    catalog, snapshot, event = [
        json.loads((DATA / name).read_text())
        for name in ("mcp_get_catalog.json", "recovery.json", "event.json")
    ]
    cases = sim.dispersion_cases(count)
    report = {
        "sha256": hashlib.sha256(source).hexdigest(),
        "offline": True,
        "results": [],
    }
    for design in exports(catalog, snapshot, event, flux=1):
        v = sim.build_vehicle(bp["stages"], bp["fairing"], design["mass_t"])
        excess = (
            bp["dry_mass_t"]
            - sum(s["dry_mass_t"] for s in v["stages"])
            - v["fairing"]["mass_t"]
        )
        for stage in (None, 0, 1):
            import copy

            vehicle = copy.deepcopy(v)
            if stage is not None:
                vehicle["stages"][stage]["dry_mass_t"] += excess
            passed, runs = sim.sweep(step, vehicle, cases, **opts)
            row = {
                "design": design["design"],
                "mass_t": design["mass_t"],
                "extra_mass_stage": stage,
                "cases": count,
                "passed": passed,
                "outcomes": dict(Counter(r["outcome"] for r in runs)),
            }
            print(row, flush=True)
            report["results"].append(row)
    (DATA / f"own-{count}.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    replay(Path(sys.argv[1]), int(sys.argv[2]))
