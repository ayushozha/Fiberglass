"""Fiberglass economics. No network, orders or paid simulations."""

import math

from qualify import HUB

# Space Race ICD, Physics sections on eclipse, compute, market and beaming.
SUNLIT = 0.66
LEO_COUPLING = 0.62
NOMINAL_COMPUTE = 4.5
ELASTICITY = 0.65
FRAME = "frame_orbital"
COMPUTE = "compute_cluster"
BEAM = "solar_power_transmitter"
PARTS = {
    "compute": [COMPUTE, *["solar_array"] * 3, "radiator", "radiator", "battery_bank"],
    "power": [BEAM, BEAM, "radiator", "radiator"],
    "single": [BEAM, "radiator"],
    "enhanced": [BEAM, *["solar_array"] * 4, "radiator", "radiator"],
}
# Projected receipts use half nominal compute utilization. Full utilization is a sensitivity case.
UTILIZATION = 0.5
# Only Earth purchases backed by successful Fiberglass receipts. Export quotes
# are sale prices, even when they appear in the same price table as inputs.
EARTH_INPUTS = frozenset({"lox", "lch4", "lh2", "structural_parts"})
MIX = {"methalox": ("lch4", 0.78), "hydrolox": ("lh2", 0.857)}


def price(sector, units):
    return sector["base_price_usd"] / (
        1
        + ELASTICITY * (sector["tick_world_supply"] + units) / sector["demand_capacity"]
    )


def fuel_budget(bp, prices):
    loads = {"lox": 0}
    for stage in bp["stages"]:
        kind, share = MIX[stage["propellant"]]
        amount = stage["propellant_mass_t"]
        loads["lox"] += share * amount
        loads[kind] = loads.get(kind, 0) + (1 - share) * amount
    # Upper estimate using terminal marginal price rather than average fill.
    return sum(q * prices[k] * 1.07 * math.exp(0.00026 * q) for k, q in loads.items())


def equilibrium(heat, capacity, sink=265):
    """Warm LEO sink, full louvers above 286 K. Ignore cooling by conduction."""
    return (sink**4 + 9.19e9 * heat / capacity) ** 0.25


def earth_buildable(blueprints, modules):
    for design in blueprints.values():
        if design.get("frame") == FRAME and sorted(design["modules"]) == sorted(
            modules
        ):
            return not design["vacuum_only"]
    return None


def observed_rate(name, snapshot):
    return snapshot.get("observed_enhanced_rate") if name == "enhanced" else None


def exports(cat, snapshot, event, *, utilization=UTILIZATION, flux=None):
    port = snapshot["home_spaceport"]
    bp = next(
        b
        for b in snapshot["blueprints"].values()
        if b["id"] == next(iter(snapshot["assemblies"].values()))["blueprint_id"]
    )
    parts = {m["kind"]: m for m in cat["modules"]}
    node = next(n for n in cat["nodes"] if n["id"] == HUB)
    risk = node["collision_risk_pct"] / 100
    sectors = cat["macro_economy"]["sectors"]
    limits = cat["economy"]["company"]
    fuel = fuel_budget(bp, cat["spot_prices_by_hub"][port["id"]])
    choices = []
    for name, modules in PARTS.items():
        items = [parts[m] for m in [FRAME, *modules]]

        def total(field, items=items):
            return sum(i.get(field, 0) for i in items)

        mass = total("mass_t")
        if (
            mass > bp["cargo_capacity_t"]
            or len(modules) > parts[FRAME]["slot_capacity"]
        ):
            continue
        generation = (
            total("power_gen_kw")
            * SUNLIT
            * (node.get("flux", node.get("solar_flux")) if flux is None else flux)
        )
        surplus = generation - total("power_draw_kw")
        actual = observed_rate(name, snapshot)
        if (surplus <= 0 and actual is None) or total("heat_gen_kw") > total(
            "heat_reject_kw"
        ):
            continue
        temperature = equilibrium(total("heat_gen_kw"), total("heat_reject_kw"))
        if temperature > (335 if COMPUTE in modules else 345):
            continue
        if COMPUTE in modules:
            units = NOMINAL_COMPUTE * utilization
            sector = "orbital_compute"
        else:
            units = surplus * event["sim_hours_per_tick"] * LEO_COUPLING / 1000
            sector = "beamed_energy"
        gross = actual if actual is not None else units * price(sectors[sector], units)
        if gross <= 0:
            continue
        cost = (
            total("import_cost")
            * port["manufacturing_cost_mult"]
            * (1 + limits["hull_insurance_premium"])
            + fuel
            + limits["hitl_flight_fee_usd"]
            + limits["hitl_autonomy_fee_usd"]
        )
        # Compare one-time vs repeated loss. Neither risk cadence is assumed true.
        remaining = max(0, event["default_match_ticks"] - cat["tick"])
        life = (1 - risk) * (1 - (1 - risk) ** remaining) / risk if risk else remaining
        choices.append(
            {
                "design": name,
                "rate_source": "pilot mean" if actual is not None else "model",
                "earth_buildable": earth_buildable(snapshot["blueprints"], modules),
                "steady_temp_k": round(temperature, 1),
                "modeled_1000_net": round(1000 * gross - cost, 2),
                "mass_t": round(mass, 2),
                "budget": math.ceil(cost),
                "gross_per_tick": round(gross, 2),
                "payback_ticks": math.ceil(cost / gross),
                "one_time_break_even_ticks": math.ceil(cost / gross / (1 - risk))
                if risk < 1
                else None,
                "recurring_loss_net": round(gross * life - cost, 2),
            }
        )
    return sorted(choices, key=lambda x: x["payback_ticks"])


def screen(buyers, stock, costs, tick):
    # Only inventory already at the buyer's node. Consume each lot at most once.
    available = stock.copy()
    results = []
    for bid in buyers:
        key = bid["node"], bid["commodity"]
        qty = bid["tonnes"]
        if bid["expires"] <= tick + 1 or qty <= 0:
            continue
        if available.get(key, 0) < qty or key not in costs:
            continue
        margin = bid["net_ceiling"] - qty * costs[key]
        if margin <= 0:
            continue
        available[key] -= qty
        results.append(bid | {"margin_ceiling": round(margin, 2)})
    return results


def treasury(snapshot, book, tick):
    # Only use fresh inventory. Old snapshots cannot authorize a sale.
    stock = {}
    costs = {}
    if 0 <= tick - snapshot["tick"] <= 1:
        for node, items in snapshot["inventories"].items():
            for kind, qty in items.items():
                if isinstance(qty, (float, int)) and qty > 0:
                    stock[node, kind] = qty
        for lot in book:
            if lot["tick"] == snapshot["tick"] and lot["unit_cost"] >= 0:
                costs[lot["node"], lot["commodity"]] = lot["unit_cost"]
    return stock, costs


def investment(choices, event, tick, cash):
    remaining = event["default_match_ticks"] - tick
    return [
        p["design"]
        for p in choices
        if p.get("earth_buildable") is True
        and p.get("rate_source") != "pilot mean"
        and p["budget"] <= cash * 0.10
        and p["one_time_break_even_ticks"] is not None
        and p["one_time_break_even_ticks"] * 2 <= remaining
        and p["recurring_loss_net"] >= p["budget"]
    ]


def proposals(deals, cid, tick):
    """Do not assume that a proposed payment has actually been escrowed."""
    rows = []
    for deal in deals:
        terms = deal.get("terms") or {}
        if deal.get("counterparty_id") != cid or deal.get("proposer_id") == cid:
            reason = "direction unverified"
        elif (
            deal.get("status") != "proposed" or deal.get("deadline_tick", 0) <= tick + 1
        ):
            reason = "not open or deadline unknown"
        elif not 0 < deal.get("payment", 0) <= deal.get("escrowed_cash", 0):
            reason = "payment unverified"
        else:
            reason = "check fulfillment cost and ownership"
        rows.append(
            {
                "id": deal.get("id"),
                "kind": terms.get("kind"),
                "payment": deal.get("payment"),
                "decision": reason,
            }
        )
    return rows


def delivery_margins(buyers, catalog, snapshot):
    """Optimistic dedicated-flight ceiling at current asks, excluding market impact."""
    port = snapshot["home_spaceport"]["id"]
    prices = catalog["spot_prices_by_hub"][port]
    ask = 1 + catalog["economy"]["market"]["bid_ask_spread"] / 2
    vehicle = next(iter(snapshot["assemblies"].values()))
    bp = snapshot["blueprints"][vehicle["blueprint_id"]]
    fuel = 0
    for stage in bp["stages"]:
        gas, share = MIX[stage["propellant"]]
        fuel += (
            stage["propellant_mass_t"]
            * ask
            * (share * prices["lox"] + (1 - share) * prices[gas])
        )
    results = []
    for bid in buyers:
        if (
            bid["node"].startswith("earth_")
            or bid["commodity"] not in EARTH_INPUTS
            or bid["commodity"] not in prices
        ):
            continue
        freight = bid["net_ceiling"] - bid["tonnes"] * ask * prices[bid["commodity"]]
        results.append(
            {
                "node": bid["node"],
                "commodity": bid["commodity"],
                "tonnes": bid["tonnes"],
                "expires": bid["expires"],
                "max_delivery_spend": round(freight, 2),
                "full_tank_before_impact": round(fuel, 2),
                "margin_before_vehicle_and_impact": round(freight - fuel, 2),
                "fits_starter_mass": bid["tonnes"] <= bp["cargo_capacity_t"],
            }
        )
    return results
