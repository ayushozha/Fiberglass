"""Independent sizing from our catalog, external reference VM benchmarks only."""

import json
import sys
from pathlib import Path

from company import exports
from qualify import DATA, benchmark


def review(kit):
    cat, snap, event = (
        json.loads((DATA / name).read_text())
        for name in ("mcp_get_catalog.json", "recovery.json", "event.json")
    )
    routes = exports(cat, snap, event, flux=1)
    masses = {r["mass_t"]: r["design"] for r in routes}
    profile = benchmark(kit, 128, sorted(masses))
    for r in profile["results"]:
        r["design"] = masses[r["tonnes"]]
        print(r, flush=True)
    profile.update(
        origin="external offline benchmark",
        flight_proof=False,
        licensed=False,
        catalog_tick=cat["tick"],
    )
    (DATA / "payload_review.json").write_text(json.dumps(profile))


if __name__ == "__main__":
    review(Path(sys.argv[1]).resolve())
