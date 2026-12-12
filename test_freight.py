import pytest

from freight import STARTER, bundle


@pytest.mark.parametrize(
    "change",
    [
        "expired",
        "wrong_node",
        "short",
        "self",
        "overweight",
        "no_launcher",
        "export",
        "ok",
    ],
)
def test_funded_mixed_load(change):
    order = {
        "side": "buy",
        "node_id": "hub",
        "company_id": "peer",
        "commodity": "structural_parts",
        "expires_tick": 9,
        "remaining_qty": 2,
        "escrowed_cash": 100,
        "limit_price": 50,
        "id": "1",
    }
    other = order | {"id": "2", "commodity": "lh2"}
    if change == "expired":
        other["expires_tick"] = 1
    if change == "wrong_node":
        other["node_id"] = "elsewhere"
    if change == "short":
        other["escrowed_cash"] = 1
    book = {"orders": [order, other], "tick": 1, "clearing_fee_bps": 50}
    cat = {
        "tick": 1,
        "spot_prices_by_hub": {"home": {"structural_parts": 1, "lh2": 2, "lox": 0}},
        "economy": {"market": {"bid_ask_spread": 0, "price_elasticity": 0}},
    }
    snap = {
        "company_id": "peer" if change == "self" else "ours",
        "home_spaceport": {"id": "home", "manufacturing_cost_mult": 1},
        "assemblies": {"s": {"blueprint_id": "satellite"}},
        "blueprints": {
            "satellite": {"stages": [], "cargo_capacity_t": 20, "import_cost": 1},
            STARTER: {"stages": [], "cargo_capacity_t": 2, "import_cost": 10},
        },
    }
    if change == "no_launcher":
        del snap["blueprints"][STARTER]
    if change == "export":
        order["commodity"] = "refined_rare"
        cat["spot_prices_by_hub"]["home"]["refined_rare"] = 1
    r = bundle(
        book,
        cat,
        snap,
        "peer",
        "hub",
        {order["commodity"]: 1, "lh2": 2 if change == "overweight" else 1},
    )
    if change == "ok":
        assert r["margin"] == 86.5 and r["eligible"] is False
    else:
        assert r is None
