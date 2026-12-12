"""Offline Space Race lunar supply screen. No purchases or assumed deliveries."""

import json
import sqlite3
from math import ceil

from company import fuel_budget
from fiberglass import ROOT
from fleet import STARTER
from materials_plan import CHIPS, DESTINATION, PRODUCT, funded_sales, plan
from mining import assays
from opportunities import suppliers
from qualify import DATA

MILL = (
    "frame_mobile",
    "extractor",
    "processor",
    "solar_array",
    "solar_array",
    "radiator",
    "battery_bank",
)
ORE = "rare_earths"


def production_run(recipe, target, tonnes):
    batches = ceil(tonnes / recipe["outputs"][target])
    return {
        "batches": batches,
        "inputs_t": {k: round(v * batches, 6) for k, v in recipe["inputs"].items()},
    }


def screen(cat, home, starter, observed):
    parts = {m["kind"]: m for m in cat["modules"]}
    recipe = next(r for r in cat["recipes"] if PRODUCT in r["outputs"])

    def total(key):
        return sum(parts[m].get(key, 0) for m in MILL)

    draw = total("power_draw_kw") + parts["processor"]["power_draw_kw"] * (
        recipe["energy_multiplier"] - 1
    )
    threshold = draw / total("power_gen_kw")
    cost = home["manufacturing_cost_mult"] * (
        starter["import_cost"] + total("import_cost")
    ) + fuel_budget(starter, cat["spot_prices_by_hub"][home["id"]])
    nodes = {}
    for site in cat["nodes"]:
        if site["body_id"] != "moon" or site["kind"] != "surface":
            continue
        ore = observed.get(site["id"], {}).get(ORE)
        nodes[site["id"]] = {
            "ore_assay": ore,
            "full_draw_now": site["flux"] >= threshold,
        }
    return {
        "dry_t": round(total("mass_t"), 2),
        "slots_free": parts[MILL[0]]["slot_capacity"] - len(MILL) + 1,
        "spare_t": round(starter["cargo_capacity_t"] - total("mass_t"), 2),
        "full_draw_flux": round(threshold, 3),
        "kit_and_starter_usd": ceil(cost),
        "lunar_sites": nodes,
        "unverified": [
            "Earth manufacture",
            "delivery to lunar surface",
            "return to leo_freeflyer",
            "operating life",
        ],
    }


def report():
    def read(name):
        return json.loads((DATA / f"{name}.json").read_text())

    cat = read("mcp_get_catalog")
    book = read("mcp_get_orderbook")
    owner = read("mcp_get_company_whoami")
    epoch = read("tariff")["epoch"]
    with sqlite3.connect(f"file:{ROOT}/fiberglass.sqlite3?mode=ro", uri=True) as db:
        site = screen(
            cat, owner["home_spaceport"], read("fleet9-bp")[STARTER], assays(db, epoch)
        )
        trades = suppliers(db, epoch, 0)
    demand = {}
    for product in (ORE, PRODUCT, CHIPS):
        qty = sum(
            o["remaining_qty"]
            for o in book["orders"]
            if o["side"] == "buy" and o["commodity"] == product
        )
        result = funded_sales(book, DESTINATION, owner["company_id"], product, qty)
        volume = sum(b["tonnes"] for b in result["bids"])
        row = {
            "funded_t": volume,
            "net_ceiling": result["net_ceiling_usd"],
            "orders": result["bids"],
        }
        if volume and product != ORE:
            recipe = next(r for r in cat["recipes"] if product in r["outputs"])
            row.update(production_run(recipe, product, volume))
        demand[product] = row
    return {
        "tick": book["tick"],
        "robot": site,
        "demand": demand,
        "observed_sales": [x for x in trades if x["commodity"] in demand],
        "twin_inputs": plan(read("twinlight-verified"), cat["recipes"])["required_t"],
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
