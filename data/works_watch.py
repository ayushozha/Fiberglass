"""Single epoch Sun Works maintenance. Uses the existing receipt writer only at trigger."""

import json
import sqlite3
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent
NODE = "leo_freeflyer"
TAG = "worksrepair"
STOP = DATA / "STOP_WORKS"
ASSET = json.loads((DATA / "scale9-worksdeploy.result.json").read_text())[0][
    "created_id"
]


def eligible(site, parts, earning):
    return (
        site["node_id"] == NODE
        and site["id"] == ASSET
        and 0.05 < site["health"] <= 0.8
        and not site["in_transit"]
        and not site["active_fault"]
        and site["site_autonomy_program_id"] == "edge-39736"
        and parts > 0
        and earning
    )


def watch():
    db = sqlite3.connect(f"file:{DATA.parent}/fiberglass.sqlite3?mode=ro", uri=True)
    last = None
    while not STOP.exists() and not (DATA / f"scale9-{TAG}.json").exists():
        epoch, tick, body = db.execute(
            "select epoch,tick,body from packets where kind='telemetry_pulse' order by rowid desc limit 1"
        ).fetchone()
        if epoch != 9 or tick >= 10080:
            return
        if tick == last:
            time.sleep(1)
            continue
        last = tick
        pulse = json.loads(body)["data"]
        site = next((a for a in pulse["assemblies"] if a["assembly_id"] == ASSET), None)
        if not site or site["node_id"] != NODE or site["health"] < 0.05:
            return
        print(tick, site["health"], pulse["beamed_power_revenue_usd"], flush=True)
        if site["health"] > 0.80 or site["has_fault"]:
            continue
        from scale9 import get, send, state

        _w, _p = state()
        t = get("company/telemetry")
        a = t["assemblies"][ASSET]
        prior = db.execute(
            "select body from packets where epoch=9 and tick=? and kind='telemetry_pulse'",
            (tick - 1,),
        ).fetchone()
        if not prior or abs(t["tick"] - tick) > 1 or STOP.exists():
            return
        earning = (
            pulse["beamed_power_revenue_usd"]
            > json.loads(prior[0])["data"]["beamed_power_revenue_usd"]
        )
        parts = t["inventories"].get(NODE, {}).get("structural_parts", 0)
        if (
            eligible(a, parts, earning)
            and t["blueprints"][a["blueprint_id"]]["fab_rate"] > 0
            and not STOP.exists()
        ):
            send(TAG, [{"kind": "repair_assembly", "assembly_id": ASSET}])
            print(
                "Health after", get("company/telemetry")["assemblies"][ASSET]["health"]
            )
        return


if __name__ == "__main__":
    watch()
