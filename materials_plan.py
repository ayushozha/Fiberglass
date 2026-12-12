"""Read-only Space Race Twin supply screen. Quantities are nominal whole batches, not tick forecasts."""

import json
from collections import Counter
from decimal import Decimal
from math import ceil

from company import BEAM, FRAME, fuel_budget
from fleet import PRODUCT, STARTER
from qualify import DATA

CHIPS = "zero_g_semiconductors"
DESTINATION = "leo_freeflyer"
BOM = {
    "structural_parts": "fab_parts_t",
    "avionics": "fab_avionics_t",
    PRODUCT: "fab_rare_t",
    CHIPS: "fab_semiconductors_t",
}
YARD = (FRAME, "shipyard_core", "processor", "solar_array", "solar_array", "radiator")


def tonnes(qty):
    # Blueprint sums sometimes retain machine rounding, e.g. 0.9000000000000001.
    return Decimal(str(round(qty, 9)))


def plan(bp, recipes, available=None, *, make_avionics=False, smelt=False):
    """Expand downstream requirements first so chips and the final build never share inputs."""
    need = Counter({k: tonnes(bp[v]) for k, v in BOM.items()})
    if available:
        need.subtract({k: tonnes(v) for k, v in available.items()})
    steps = []
    products = [CHIPS]
    if make_avionics:
        products.append("avionics")
    products.append(PRODUCT)
    if smelt:
        products.append("silicon")
    for product in products:
        if need[product] <= 0:
            continue
        recipe = next(r for r in recipes if product in r["outputs"])
        batches = ceil(need[product] / tonnes(recipe["outputs"][product]))
        for k, v in recipe["inputs"].items():
            need[k] += batches * tonnes(v)
        for k, v in recipe["outputs"].items():
            need[k] -= batches * tonnes(v)
        steps.append(
            {
                "recipe": recipe["id"],
                "module": recipe["required_module"],
                "batches": batches,
                "quiet_orbit": recipe["vibration_sensitive"],
            }
        )
    return {
        "steps": steps[::-1],
        "required_t": {k: float(v) for k, v in need.items() if v > 0},
        "surplus_t": {k: float(-v) for k, v in need.items() if v < 0},
    }


def offers(book, node, owner, requirements):
    """Ask-side coverage only. Partial stock is never priced as a complete purchase."""
    gaps = {}
    cost = 0
    for product, qty in requirements.items():
        rows = sorted(
            (
                o
                for o in book["orders"]
                if o["side"] == "sell"
                and o["company_id"] != owner
                and o["node_id"] == node
                and o["commodity"] == product
                and o["expires_tick"] > book["tick"]
            ),
            key=lambda o: o["limit_price"],
        )
        for row in rows:
            take = min(qty, row["remaining_qty"])
            qty -= take
            cost += row["limit_price"] * take
        if qty > 1e-9:
            gaps[product] = round(qty, 9)
    return {"uncovered_t": gaps, "covered_ask_usd_before_fees": round(cost, 2)}


def funded_sales(book, node, owner, product, quantity):
    """Maximum current proceeds, before production/transport. Ignore unfunded chat quotes."""
    left = quantity
    net = 0
    fills = []
    for order in sorted(book["orders"], key=lambda o: -o["limit_price"]):
        if (
            order["side"] != "buy"
            or order["commodity"] != product
            or order["node_id"] != node
            or order["company_id"] == owner
            or order["expires_tick"] <= book["tick"]
            or order["limit_price"] <= 0
        ):
            continue
        take = min(
            left,
            order["remaining_qty"],
            order.get("escrowed_cash", 0) / order["limit_price"],
        )
        if take <= 0:
            continue
        net += take * order["limit_price"] * (1 - book["clearing_fee_bps"] / 10000)
        left -= take
        fills.append(
            {
                "id": order["id"],
                "tonnes": round(take, 6),
                "expires": order["expires_tick"],
            }
        )
    return {
        "bids": fills,
        "unmatched_t": round(left, 6),
        "net_ceiling_usd": round(net, 2),
    }


def yard_routes(bp, recipes, book, owner):
    """Compare delivered supply to full chip inputs without using repair stock."""
    direct = {k: bp[BOM[k]] for k in (PRODUCT, CHIPS)}
    recipe = next(r for r in recipes if CHIPS in r["outputs"])
    batches = ceil(tonnes(direct[CHIPS]) / tonnes(recipe["outputs"][CHIPS]))
    make = Counter({PRODUCT: tonnes(direct[PRODUCT])})
    for k, v in recipe["inputs"].items():
        make[k] += batches * tonnes(v)
    routes = {"finished": direct, "shipyard": {k: float(v) for k, v in make.items()}}
    return {name: offers(book, DESTINATION, owner, qty) for name, qty in routes.items()}


def report():
    def read(name):
        return json.loads((DATA / f"{name}.json").read_text())

    bp = read("fleet9-bp")
    twin = next(b for b in bp.values() if b["modules"].count(BEAM) == 2)
    cat = read("mcp_get_catalog")
    me = read("mcp_get_company_whoami")
    home = me["home_spaceport"]
    book = read("mcp_get_orderbook")
    recipes = cat["recipes"]
    modules = {m["kind"]: m for m in cat["modules"]}
    starter = bp[STARTER]
    mult = home["manufacturing_cost_mult"]
    launch = starter["import_cost"] * mult + fuel_budget(
        starter, cat["spot_prices_by_hub"][home["id"]]
    )
    mass = sum(modules[m]["mass_t"] for m in YARD)
    kit_cost = sum(modules[m]["import_cost"] for m in YARD) * mult
    mill = read("mill-verified")
    paths = {}
    for design in [twin, read("twinlight-verified")]:
        variants = {}
        for label, options in [
            ("buy_inputs", {}),
            ("make_avionics", {"make_avionics": True}),
            ("smelt_and_make_avionics", {"make_avionics": True, "smelt": True}),
        ]:
            path = plan(design, recipes, **options)
            path.update(offers(book, DESTINATION, me["company_id"], path["required_t"]))
            variants[label] = path
        bom = {k: design[v] for k, v in BOM.items()}
        paths[design["name"]] = {
            "bom_t": bom,
            "direct_purchase": offers(book, DESTINATION, me["company_id"], bom),
            "manufacture": variants,
        }
    routes = read("fleet9-routes")["routes"]
    tick = max(cat["tick"], book["tick"], me["tick"])
    timing = sorted(
        (r["return"], node, r["depart"])
        for node, r in routes.items()
        if r and r["depart"] > tick
    )
    return {
        "tick": tick,
        "book_tick": book["tick"],
        "node": DESTINATION,
        "stock_assumption": "Unverified. No inventory or repair spares credited.",
        "targets": paths,
        "sales_if_available": {
            k: funded_sales(book, DESTINATION, me["company_id"], k, twin[BOM[k]])
            for k in (PRODUCT, CHIPS)
        },
        "separate_mill": {
            "id": mill["id"],
            "earth_buildable": not mill["vacuum_only"],
            "mass_t": mill["dry_mass_t"],
            "starter_margin_t": round(
                starter["cargo_capacity_t"] - mill["dry_mass_t"], 2
            ),
            "kit_and_lift_estimate_usd": ceil(mill["import_cost"] * mult + launch),
            "requires": "orbital shipyard, undisturbed microgravity, ore and silicon",
        },
        "unregistered_yard": {
            "modules": YARD,
            "mass_t": round(mass, 2),
            "starter_margin_t": round(starter["cargo_capacity_t"] - mass, 2),
            "kit_usd": round(kit_cost, 2),
            "kit_and_lift_estimate_usd": ceil(kit_cost + launch),
            "exclusions": "feedstock, mining, transfer, losses and tests",
        },
        "earliest_cached_asteroid_return": (
            {"node": timing[0][1], "depart": timing[0][2], "return": timing[0][0]}
            if timing
            else None
        ),
        "timing_limit": "Earth timing only. No verified ore, transport, processor throughput or orbital delivery.",
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
