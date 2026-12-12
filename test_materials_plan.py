from materials_plan import CHIPS, PRODUCT, offers, plan


def recipe(product, quantity, inputs, module, **byproducts):
    return {
        "id": product,
        "required_module": module,
        "inputs": inputs,
        "outputs": {product: quantity, **byproducts},
        "vibration_sensitive": product == CHIPS,
    }


RECIPES = [
    recipe(CHIPS, 0.55, {PRODUCT: 0.35, "silicon": 0.9}, "shipyard_core"),
    recipe(PRODUCT, 0.48, {"rare_earths": 1.6}, "processor", metals=0.3),
    recipe(
        "avionics", 0.65, {"metals": 0.3, PRODUCT: 0.35, "silicon": 0.8}, "fabricator"
    ),
    recipe("silicon", 0.55, {"regolith": 3.2}, "processor", metals=1.1),
]
TWIN = {
    "fab_parts_t": 9.9,
    "fab_avionics_t": 2.21,
    "fab_rare_t": 0.8,
    "fab_semiconductors_t": 0.9,
}


def test_rare_for_chips_is_additional_to_final_build():
    path = plan(TWIN, RECIPES)
    assert [(s["module"], s["batches"]) for s in path["steps"]] == [
        ("processor", 4),
        ("shipyard_core", 2),
    ]
    assert path["steps"][-1]["quiet_orbit"]
    assert path["required_t"] == {
        "structural_parts": 9.9,
        "avionics": 2.21,
        "silicon": 1.8,
        "rare_earths": 6.4,
    }
    assert path["surplus_t"] == {PRODUCT: 0.42, CHIPS: 0.2, "metals": 1.2}


def test_available_inventory_avoids_duplicate_production():
    path = plan(TWIN, RECIPES, {PRODUCT: 0.8, CHIPS: 0.9, "structural_parts": 1.1})
    assert path["steps"] == []
    assert path["required_t"] == {"structural_parts": 8.8, "avionics": 2.21}
    partial = plan(TWIN, RECIPES, {CHIPS: 0.35, PRODUCT: 0.67})
    assert [s["batches"] for s in partial["steps"]] == [1, 1]


def test_refining_byproducts_cover_avionics_metals():
    path = plan(TWIN, RECIPES, make_avionics=True, smelt=True)
    assert path["required_t"] == {
        "structural_parts": 9.9,
        "rare_earths": 11.2,
        "regolith": 32,
    }
    assert [s["batches"] for s in path["steps"]] == [10, 7, 4, 2]


def test_offers_exclude_expired_own_remote_and_bids():
    base = {
        "commodity": CHIPS,
        "company_id": "peer",
        "side": "sell",
        "expires_tick": 12,
        "node_id": "leo",
        "remaining_qty": 0.1,
        "limit_price": 5,
    }
    rows = [
        base,
        {**base, "limit_price": 2},
        {**base, "expires_tick": 11},
        {**base, "node_id": "earth"},
        {**base, "side": "buy"},
        {**base, "company_id": "own"},
    ]
    book = {"tick": 11, "orders": rows}
    assert offers(book, "leo", "own", {CHIPS: 0.3})["uncovered_t"] == {CHIPS: 0.1}
    assert (
        offers(book, "leo", "own", {CHIPS: 0.1})["covered_ask_usd_before_fees"] == 0.2
    )


def test_funded_demand_respects_escrow_and_remaining_stock():
    from materials_plan import funded_sales

    bid = {
        "id": "one",
        "side": "buy",
        "company_id": "other",
        "node_id": "orbit",
        "limit_price": 100,
        "commodity": PRODUCT,
        "remaining_qty": 3,
        "escrowed_cash": 70,
        "expires_tick": 5,
    }
    book = {
        "tick": 4,
        "clearing_fee_bps": 50,
        "orders": [
            bid,
            {**bid, "company_id": "owner"},
            {**bid, "expires_tick": 4},
            {**bid, "node_id": "other"},
        ],
    }
    result = funded_sales(book, "orbit", "owner", PRODUCT, 1)
    assert result["unmatched_t"] == 0.3
    assert result["net_ceiling_usd"] == 69.65
    assert not funded_sales(book, "orbit", "owner", CHIPS, 1)["bids"]


def test_shipyard_routes_require_local_asks():
    from materials_plan import DESTINATION, yard_routes

    ask = {
        "side": "sell",
        "node_id": DESTINATION,
        "company_id": "supplier",
        "commodity": PRODUCT,
        "limit_price": 10,
        "remaining_qty": 1.5,
        "expires_tick": 15,
    }
    silicon = ask | {"commodity": "silicon", "remaining_qty": 1.8}
    book = {
        "orders": [ask, silicon | {"side": "buy"}, silicon | {"node_id": "elsewhere"}],
        "tick": 12,
    }
    routes = yard_routes(TWIN, RECIPES, book, "us")
    assert routes["finished"]["uncovered_t"] == {CHIPS: 0.9}
    assert routes["shipyard"]["uncovered_t"] == {"silicon": 1.8}
    book["orders"].append(silicon)
    assert yard_routes(TWIN, RECIPES, book, "us")["shipyard"]["uncovered_t"] == {}
