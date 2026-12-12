from fleet import fees, screen


def test_dry_fit_does_not_imply_full_tank():
    b = {
        "name": "robot",
        "dry_mass_t": 10,
        "propellant_capacity_t": 14,
        "import_cost": 100,
        "vacuum_only": False,
        "base_power_draw_kw": 5,
        "battery_capacity_kwh": 80,
        "heat_reject_kw": 80,
        "base_heat_gen_kw": 30,
    }

    def run():
        return screen(
            b,
            {"cargo_capacity_t": 13, "import_cost": 200, "stages": []},
            {"manufacturing_cost_mult": 1},
            {"lox": 1},
            8,
        )

    row = run()
    assert row["max_carried_fuel_t"] == 3 and row["fully_fueled_t"] == 24
    assert row["battery_ticks"] == 2 and row["lift_and_kit_usd"] == 300
    b["vacuum_only"] = True
    assert run()["lift_and_kit_usd"] is None
    b.update(vacuum_only=False, dry_mass_t=14)
    assert run()["lift_and_kit_usd"] is None


def test_only_public_local_rates():
    listings = [
        {
            "node_id": node,
            "tariff": {"public_access": public, "shipyard_fee_per_t": fee},
        }
        for node, public, fee in [
            ("a", True, 3),
            ("b", True, 2),
            ("a", False, 1),
            ("a", True, None),
        ]
    ]
    assert fees(listings, "a") == [3]


def test_freight_limited_by_escrow_and_deadline():
    from fleet import PRODUCT, sourcing

    bid = {
        "company_id": "buyer",
        "node_id": "leo",
        "side": "buy",
        "commodity": PRODUCT,
        "limit_price": 100,
        "remaining_qty": 8,
        "escrowed_cash": 250,
        "expires_tick": 30,
        "id": "test",
    }
    ask = {**bid, "company_id": "seller", "side": "sell"}
    book = {
        "tick": 10,
        "clearing_fee_bps": 50,
        "orders": [
            bid,
            ask,
            {**ask, "node_id": "elsewhere"},
            {**ask, "expires_tick": 10},
        ],
    }
    recipe = {
        "outputs": {PRODUCT: 0.48},
        "inputs": {"ore": 1.6},
        "required_module": "processor",
    }
    (row,) = sourcing(book, recipe, {"depart": 11, "return": 31})
    assert row["net_ceiling"] == 248.75
    assert row["local_ask_t"] == 8
    assert row["feedstock_t"] == {"ore": 9.6}
    assert not row["ryugu_return_before_expiry"]
