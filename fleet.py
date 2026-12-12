"""Offline screening from the simulator's registered blueprints and MCP snapshots."""

import json
from math import ceil

from company import fuel_budget
from qualify import DATA

STARTER = "bp_starter_lifter_mk1"
PRODUCT = "refined_rare"


def screen(bp, starter, port, prices, hours):
    dry = bp["dry_mass_t"]
    spare = starter["cargo_capacity_t"] - dry
    mult = port["manufacturing_cost_mult"]
    kit = mult * bp["import_cost"]
    cost = kit + mult * starter["import_cost"] + fuel_budget(starter, prices)
    draw = bp["base_power_draw_kw"]
    return {
        "name": bp["name"],
        "earth_buildable": not bp["vacuum_only"],
        "dry_t": dry,
        "spare_t": round(spare, 2),
        "fully_fueled_t": round(dry + bp["propellant_capacity_t"], 2),
        "max_carried_fuel_t": round(min(bp["propellant_capacity_t"], max(0, spare)), 2),
        "battery_ticks": round(bp["battery_capacity_kwh"] / draw / hours, 2)
        if draw
        else None,
        "heat_margin_kw": bp["heat_reject_kw"] - bp["base_heat_gen_kw"],
        "kit_usd": ceil(kit),
        "lift_and_kit_usd": ceil(cost)
        if spare >= 0 and not bp["vacuum_only"]
        else None,
    }


def fees(utilities, node):
    return sorted(
        u["tariff"]["shipyard_fee_per_t"]
        for u in utilities
        if u["node_id"] == node
        and u["tariff"]["public_access"]
        and u["tariff"].get("shipyard_fee_per_t") is not None
    )


def sourcing(book, recipe, route):
    # Earth spot rejected this export at tick 3786. Never assume a catalog quote is stock.
    rows = []
    active = [
        o
        for o in book["orders"]
        if o["commodity"] == PRODUCT
        and o["expires_tick"] > book["tick"]
        and o["remaining_qty"] > 0
    ]
    for bid in active:
        if bid["side"] != "buy" or bid["limit_price"] <= 0:
            continue
        qty = min(bid["remaining_qty"], bid["escrowed_cash"] / bid["limit_price"])
        batches = ceil(qty / recipe["outputs"][PRODUCT])
        if not batches:
            continue
        rows.append(
            {
                "order": bid["id"],
                "node": bid["node_id"],
                "tonnes": qty,
                "net_ceiling": round(
                    qty * bid["limit_price"] * (1 - book["clearing_fee_bps"] / 10000), 2
                ),
                "local_ask_t": sum(
                    o["remaining_qty"]
                    for o in active
                    if o["side"] == "sell"
                    and o["node_id"] == bid["node_id"]
                    and o["company_id"] != bid["company_id"]
                    and o["limit_price"] <= bid["limit_price"]
                ),
                "required_module": recipe["required_module"],
                "nominal_batches": batches,
                "feedstock_t": {
                    k: round(v * batches, 3) for k, v in recipe["inputs"].items()
                },
                "ticks_to_expiry": bid["expires_tick"] - book["tick"],
                "ryugu_return_before_expiry": bool(
                    route
                    and route["depart"] > book["tick"]
                    and route["return"] < bid["expires_tick"]
                ),
            }
        )
    return rows


def report():
    def read(name):
        return json.loads((DATA / f"{name}.json").read_text())

    cat = read("mcp_get_catalog")
    port = read("mcp_get_company_whoami")["home_spaceport"]
    bp = read("fleet9-bp")
    event = read("mcp_get_event_info")
    utilities = read("mcp_get_rfps")["public_utilities"]
    rows = [
        screen(
            b,
            bp[STARTER],
            port,
            cat["spot_prices_by_hub"][port["id"]],
            event["sim_hours_per_tick"],
        )
        for k, b in bp.items()
        if k != STARTER
    ]
    return {
        "tick": cat["tick"],
        "designs": rows,
        "freight": sourcing(
            read("mcp_get_orderbook"),
            next(r for r in cat["recipes"] if PRODUCT in r["outputs"]),
            read("fleet9-routes")["routes"].get("nea_ryugu"),
        ),
        "orbits": {
            n["id"]: {
                "flux": n["flux"],
                "risk_pct": n["collision_risk_pct"],
                "yard_asks": fees(utilities, n["id"]),
            }
            for n in cat["nodes"]
            if n["id"].startswith("leo_")
            or n["id"] in {"geo_ring", "meo_ring", "sso_polar", "sun"}
        },
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
