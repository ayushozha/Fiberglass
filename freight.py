"""Read-only screening of mixed cargo for a single external buyer and destination."""

import math

from company import EARTH_INPUTS, fuel_budget
from fleet import STARTER


def bundle(book, cat, snapshot, buyer, node, tonnes):
    port = snapshot["home_spaceport"]
    bp = snapshot["blueprints"].get(STARTER)
    if (
        not bp
        or buyer == snapshot["company_id"]
        or not tonnes
        or not EARTH_INPUTS.issuperset(tonnes)
        or min(tonnes.values()) <= 0
        or sum(tonnes.values()) > bp["cargo_capacity_t"]
    ):
        return None
    prices = cat["spot_prices_by_hub"][port["id"]]
    market = cat["economy"]["market"]
    ask = 1 + market["bid_ask_spread"] / 2
    rows = []
    for product, qty in tonnes.items():
        bids = [
            o
            for o in book["orders"]
            if o["side"] == "buy"
            and o["node_id"] == node
            and o["company_id"] == buyer
            and o["commodity"] == product
            and o["expires_tick"] > max(book["tick"], cat["tick"])
            and o["remaining_qty"] >= qty
            and o["escrowed_cash"] >= qty * o["limit_price"]
        ]
        if not bids or product not in prices:
            return None
        order = max(bids, key=lambda o: o["limit_price"])
        # Conservative final marginal quote for the whole purchase.
        cost = qty * prices[product] * ask * math.exp(qty * market["price_elasticity"])
        net = qty * order["limit_price"] * (1 - book["clearing_fee_bps"] / 10000)
        rows.append(
            {
                "order": order["id"],
                "expires": order["expires_tick"],
                "product": product,
                "tonnes": qty,
                "cost": round(cost, 2),
                "net": round(net, 2),
            }
        )
    vehicle = bp["import_cost"] * port["manufacturing_cost_mult"]
    fuel = fuel_budget(bp, prices)
    cost = vehicle + fuel + sum(row["cost"] for row in rows)
    receipts = sum(row["net"] for row in rows)
    return {
        "tick": book["tick"],
        "orders": rows,
        "tonnes": sum(tonnes.values()),
        "cost": round(cost, 2),
        "net_receipts": receipts,
        "margin": round(receipts - cost, 2),
        "break_even_success": round(cost / receipts, 4),
        "eligible": False,
    }
