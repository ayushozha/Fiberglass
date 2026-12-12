"""Read-only Fiberglass asteroid economics using public prices and local assays."""

import json
import math
import os
import sqlite3

import httpx

from company import ELASTICITY, fuel_budget
from fiberglass import ROOT, TEAM
from mining_routes import DATA

PRODUCTS = ("refined_rare", "pgms")
BASE = ("frame_static", "extractor", "processor", "radiator")
ARRAY = "solar_array"
PRICE_STRESS = 0.8
RETURN_LOAD = 10


def proceeds(tons, base, sector):
    return (
        tons
        * base
        / (
            1
            + ELASTICITY
            * (sector["tick_world_supply"] + tons)
            / sector["demand_capacity"]
        )
    )


def threshold(cost, base, sector):
    # Invert the game's rare metals demand curve for a single delivery.
    k = ELASTICITY / sector["demand_capacity"]
    margin = base - cost * k
    return (
        round(
            math.ceil(100 * cost * (1 + k * sector["tick_world_supply"]) / margin)
            / 100,
            2,
        )
        if margin > 0
        else None
    )


def support_cases(tons, base, sector, cost, lift):
    # Hypothetical extra launches, without the price of transfer or return hardware.
    return [
        {
            "extra_lifts": n,
            "remaining_budget": round(
                proceeds(tons, base, sector) - cost - n * lift, 2
            ),
            "break_even_t": threshold(cost + n * lift, base, sector),
        }
        for n in (1, 2)
    ]


def assays(db, epoch):
    out = {}
    for (body,) in db.execute(
        "SELECT body FROM packets WHERE epoch=? AND kind='assay_discovery' ORDER BY seq",
        (epoch,),
    ):
        d = json.loads(body)["data"]
        if d.get("direct_survey"):
            out.setdefault(d["node_id"], {}).update(d["revealed_deposits"])
    return out


def evaluate(cat, manifest, routes, observed):
    home = manifest["home_spaceport"]
    bp = next(b for b in manifest["blueprints"].values() if b.get("stages"))
    prices = cat["spot_prices_by_hub"][home["id"]]
    sector = cat["macro_economy"]["sectors"]["rare_metals"]
    modules = {m["kind"]: m for m in cat["modules"]}
    nodes = {n["id"]: n for n in cat["nodes"]}
    premium = cat["economy"]["company"]["hull_insurance_premium"]
    lift = bp["import_cost"] * home["manufacturing_cost_mult"] + fuel_budget(bp, prices)
    rows = []
    for name, route in routes["routes"].items():
        if not route or route["depart"] <= cat["tick"]:
            continue
        ore = observed.get(name, {})
        orbit = nodes[name]["orbital_elements"]
        flux = 1 / (orbit["a"] * (1 + orbit["e"])) ** 2
        for product in PRODUCTS:
            recipe = next(r for r in cat["recipes"] if product in r["outputs"])
            draw = sum(modules[k]["power_draw_kw"] for k in BASE) + modules[
                "processor"
            ]["power_draw_kw"] * (recipe["energy_multiplier"] - 1)
            panels = math.ceil(draw / (modules[ARRAY]["power_gen_kw"] * flux))
            kit = BASE + (ARRAY,) * panels
            mass = round(sum(modules[k]["mass_t"] for k in kit), 2)
            fits = (
                mass <= bp["cargo_capacity_t"]
                and len(kit) - 1 <= modules[BASE[0]]["slot_capacity"]
            )
            cost = lift + sum(modules[k]["import_cost"] for k in kit) * home[
                "manufacturing_cost_mult"
            ] * (1 + premium)
            base = cat["spot_prices_earth"][product] * PRICE_STRESS
            required = set(recipe["inputs"])
            if recipe["requires_pgm_deposit"]:
                required.add("pgms")
            missing = sorted(k for k in required if ore.get(k, 0) <= 0)
            ceiling = proceeds(RETURN_LOAD, base, sector) - cost
            rows.append(
                {
                    "target": name,
                    "product": product,
                    "missing_assays": missing,
                    "panels": panels,
                    "kit_t": mass,
                    "fits": fits,
                    "launch_and_kit": round(cost, 2),
                    "break_even_before_transport_t": threshold(cost, base, sector),
                    "remaining_budget_at_10t": round(ceiling, 2),
                    "support_cases": support_cases(
                        RETURN_LOAD, base, sector, cost, lift
                    ),
                    "inputs_for_10t": {
                        k: round(v * RETURN_LOAD / recipe["outputs"][product], 2)
                        for k, v in recipe["inputs"].items()
                    },
                    "route": route,
                    "cleared": False,
                }
            )
    return sorted(
        rows,
        key=lambda r: (
            not r["fits"],
            bool(r["missing_assays"]),
            r["route"]["travel_cost_index"],
        ),
    )


def prospects(rows, listings, cid):
    targets = {r["target"] for r in rows}
    return [
        {
            k: ad.get(k)
            for k in (
                "id",
                "service_kind",
                "node_id",
                "destination_node",
                "unit_price",
                "capacity",
            )
        }
        for ad in listings
        if ad["company_id"] != cid
        and ad["capacity"] > 0
        and ad["service_kind"]
        in {
            "survey_intel",
            "haulage",
            "commodity_supply",
            "refining",
            "launch_rideshare",
        }
        and (ad["node_id"] in targets or ad.get("destination_node") in targets)
    ]


def main():
    snapshot = json.loads((DATA / "pilot9-preflight.json").read_text())
    routes = json.loads((DATA / "mining-routes.json").read_text())
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
        timeout=10,
    ) as c:
        who = c.get("/v1/company/whoami").raise_for_status().json()
        cat = c.get("/v1/catalog").raise_for_status().json()
        offers = c.get("/v1/p2p/listings").raise_for_status().json()
    with sqlite3.connect(
        (ROOT / "fiberglass.sqlite3").as_uri() + "?mode=ro", uri=True
    ) as db:
        epoch, tick = db.execute(
            "SELECT epoch,tick FROM packets WHERE kind='telemetry_pulse' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if (
            who["name"] != TEAM
            or who["company_id"] != snapshot["company_id"]
            or not who["connected"]
            or max(abs(tick - x["tick"]) for x in (cat, who, offers)) > 3
        ):
            raise ValueError("Check identity and feed")
        rows = evaluate(cat, snapshot, routes, assays(db, epoch))
    result = {
        "epoch": epoch,
        "tick": tick,
        "route_baseline": routes["tick"],
        "targets": len(rows) // len(PRODUCTS),
        "fit": sum(r["fits"] for r in rows),
        "surveyed_recipes": sum(not r["missing_assays"] for r in rows),
        "local_offers": prospects(rows, offers["listings"], who["company_id"]),
        "rows": rows,
    }
    (DATA / "mining-review.json").write_text(json.dumps(result, indent=2))
    print({k: v for k, v in result.items() if k != "rows"})
    for row in rows[:2]:
        print(row)


if __name__ == "__main__":
    main()
