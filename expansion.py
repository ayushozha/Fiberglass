"""One conditional Orbit Commerce repeat in the Space Race simulator, epoch 9."""

import fcntl
import json
import math
import os
import sqlite3
import time

from company import fuel_budget
from fiberglass import ROOT
from sales import DATA, PORT

RESERVE = 2_100_000
CAP = 560_000
ENTRY = RESERVE + CAP
STOP = ROOT / "STOP_EXPANSION"
DEST = "leo_freeflyer"
LABEL = "Orbit Commerce 2"
KIT = "bp-40676"
LIFT = "bp_starter_lifter_mk1"
TAG = "commerce2"


def assess(who, pulse, cat, bp):
    market = cat["macro_economy"]["sectors"]
    node = next(x for x in cat["nodes"] if x["id"] == DEST)
    port = who["home_spaceport"]
    weather = port["weather"]
    build = sum(
        math.ceil(bp[k]["import_cost"] * port["manufacturing_cost_mult"])
        for k in (KIT, LIFT)
    )
    budget = build + math.ceil(fuel_budget(bp[LIFT], cat["spot_prices_by_hub"][PORT]))
    assets = {x["label"]: x for x in pulse["assemblies"]}
    ok = all(
        label in assets
        and assets[label]["node_id"] == DEST
        and not assets[label]["has_fault"]
        and assets[label]["health"] >= 0.8
        for label in ("Sun Yard 1", "Orbit Commerce 1")
    )
    checks = {
        "cash": who["cash_usd"] >= ENTRY,
        "budget": budget <= CAP,
        "compute": market["orbital_compute"]["clearing_price_usd"] >= 100,
        "power": market["beamed_energy"]["clearing_price_usd"] >= 200,
        "risk": node["collision_risk_pct"] < 30,
        "weather": weather["clearance"] == "clear" and weather["wind_shear_ms"] <= 10,
        "fleet": ok and LABEL not in assets and not pulse["in_transit_count"],
        "fresh": abs(cat["tick"] - who["tick"]) <= 1,
    }
    return budget, [k for k, v in checks.items() if not v]


def check_stop():
    if STOP.exists() or (ROOT / "STOP_PILOT").exists():
        raise SystemExit("Expansion stopped")


def execute(api):
    def issue(step, *actions):
        check_stop()
        return api.send(TAG + step, list(actions))

    def ready():
        check_stop()
        who, pulse = api.state()
        cat = api.get("catalog")
        cost, holds = assess(who, pulse, cat, api.read("compute9-bp"))
        print(who["tick"], "estimated upper cost", cost, "holds", holds, flush=True)
        return not holds and not api.get("p2p/contracts")["contracts"]

    if not ready():
        return False
    if not all(
        api.read("scale9-" + step + ".result")[0]["ok"]
        for step in ("yarddeploy", "yardguard", "commerceguard", "commerceidle")
    ):
        raise SystemExit("Missing proof")
    kit, vehicle = issue(
        "build",
        {
            "kind": "build_assembly",
            "node_id": PORT,
            "blueprint_id": KIT,
            "packed": True,
            "insured": False,
            "label": LABEL,
        },
        {
            "kind": "build_assembly",
            "node_id": PORT,
            "blueprint_id": LIFT,
            "packed": False,
            "insured": False,
            "label": "Commerce Lift 2",
        },
    )
    ship = vehicle["created_id"]
    issue(
        "bind",
        {
            "kind": "bind_flight_software",
            "assembly_id": ship,
            "program_id": "gnc-39078",
            "phase": "ascent",
        },
    )
    who, pulse = api.state()
    cat = api.get("catalog")
    bp = api.read("compute9-bp")
    cost, holds = assess(who, pulse, cat, bp)
    if (
        cost > CAP
        or set(holds) - {"cash", "weather"}
        or api.get("p2p/contracts")["contracts"]
        or who["cash_usd"] - fuel_budget(bp[LIFT], cat["spot_prices_by_hub"][PORT])
        < RESERVE
    ):
        raise SystemExit("Reprice before proceeding")
    amounts = {
        k: api.read("scale9-commerceload")["actions"][0][k + "_tonnes"]
        for k in ("lox", "lch4", "lh2")
    }
    issue(
        "stock",
        *(
            {"kind": "spot_trade", "node_id": PORT, "commodity": k, "delta_tonnes": q}
            for k, q in amounts.items()
        ),
    )
    issue(
        "load",
        dict(
            kind="refuel_assembly",
            assembly_id=ship,
            **{k + "_tonnes": q for k, q in amounts.items()},
        ),
    )
    for _ in range(30):
        check_stop()
        who, pulse = api.state()
        _, holds = assess(who, pulse, api.get("catalog"), bp)
        if (
            who["cash_usd"] >= RESERVE
            and set(holds) <= {"cash", "budget"}
            and not api.get("p2p/contracts")["contracts"]
        ):
            break
        time.sleep(2)
    else:
        raise SystemExit("Review loaded vehicle")
    flight = issue(
        "flight",
        {
            "kind": "launch_transit",
            "assembly_id": ship,
            "destination_node": DEST,
            "kits": [kit["created_id"]],
            "launch_azimuth_deg": api.read("scale9-commerceflight")["actions"][0][
                "launch_azimuth_deg"
            ],
            "weather_override": False,
        },
    )
    if "ORBIT ACHIEVED" not in flight[0]["summary"]:
        raise SystemExit("No orbit confirmation")
    for _ in range(24):
        _, pulse = api.state()
        if any(
            x["assembly_id"] == ship and x["node_id"] == DEST and not x["in_transit"]
            for x in pulse["assemblies"]
        ):
            break
        time.sleep(1)
    else:
        raise SystemExit("Arrival unconfirmed")
    station = issue(
        "deploy", {"kind": "deploy_kit", "kit_id": kit["created_id"], "label": LABEL}
    )[0]["created_id"]
    for step, target, program in (
        ("guard", station, "edge-39736"),
        ("idle", ship, "edge-39963"),
    ):
        issue(
            step,
            {
                "kind": "bind_site_autonomy",
                "assembly_id": target,
                "program_id": program,
            },
        )
    return True


if __name__ == "__main__":
    os.umask(0o077)
    with (
        (DATA / "expansion.lock").open("a") as lock,
        sqlite3.connect(f"file:{ROOT}/fiberglass.sqlite3?mode=ro", uri=True) as db,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while not list(DATA.glob("scale9-commerce2*.json")):
            check_stop()
            epoch, tick, body = db.execute(
                "select epoch,tick,body from packets where kind='telemetry_pulse' order by rowid desc limit 1"
            ).fetchone()
            if epoch != 9 or tick >= 6000:
                break
            cash = json.loads(body)["data"]["cash"]
            print(tick, "cash needed", max(0, round(ENTRY - cash, 2)), flush=True)
            if cash >= ENTRY:
                try:
                    from data import scale9
                except BlockingIOError:
                    time.sleep(10)
                    continue
                fcntl.flock(scale9.lock, fcntl.LOCK_EX)
                try:
                    if list(DATA.glob("scale9-commerce2*.json")) or execute(scale9):
                        break
                finally:
                    fcntl.flock(scale9.lock, fcntl.LOCK_UN)
            time.sleep(15)
