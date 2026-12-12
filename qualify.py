"""Offline game benchmark against a local install of the team's simulator."""

import json
import sys
from pathlib import Path

from fiberglass import ROOT

DATA = ROOT / "data"
HUB = "leo_return"


def benchmark(kit, cases=32, payloads=None):
    sys.path.insert(0, str(kit))
    import astrokit
    from astrokit import flight2d

    snapshot = json.loads((DATA / "telemetry.json").read_text())
    bp = next(iter(snapshot["blueprints"].values()))
    port = snapshot["home_spaceport"]
    node = next(
        n
        for n in json.loads((DATA / "catalog.json").read_text())["nodes"]
        if n["id"] == HUB
    )
    orbit = node["orbital_elements"]
    height = orbit["a"] - 6378
    course = astrokit.corridor_azimuth(
        port["lat_deg"],
        port["min_azimuth_deg"],
        port["max_azimuth_deg"],
        orbit["inc_deg"],
        alt_km=height,
    )
    results = []
    for filename, loads in [
        ("ascent.py", [13.5, 10, 0]),
        ("ascent_starter_10t.py", [13.5, 10, 9]),
        ("ascent_starter_0t.py", [0]),
        ("ascent_peg.py", [13.5, 10, 5]),
    ]:
        step = flight2d.load_vm_script(str(kit / "flight_sw" / filename))
        for tonnes in loads if payloads is None else payloads:
            if tonnes > bp["cargo_capacity_t"]:
                continue
            vehicle = flight2d.build_vehicle(bp["stages"], bp["fairing"], tonnes)
            count, _ = flight2d.sweep(
                step,
                vehicle,
                flight2d.dispersion_cases(cases),
                lat_deg=port["lat_deg"],
                az_deg=course["az_deg"],
                target_alt_m=height * 1000,
                elevation_m=port["elevation_m"],
                live_wind_shear_ms=port["weather"]["wind_shear_ms"],
            )
            results.append(
                {"profile": filename, "tonnes": tonnes, "passed": count, "cases": cases}
            )
    return {"blueprint": bp["id"], "node": node["id"], "results": results}


if __name__ == "__main__":
    profile = benchmark(Path(sys.argv[1]).resolve())
    print(profile)
    (DATA / "benchmark.json").write_text(json.dumps(profile))
