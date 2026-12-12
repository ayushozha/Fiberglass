from company import investment, price, proposals, screen, treasury


def test_double_sale_and_unprofitable():
    key = ("earth", "metals")
    bid = {
        "node": "earth",
        "commodity": "metals",
        "tonnes": 3,
        "expires": 20,
        "net_ceiling": 12,
    }
    assert not screen([bid], {key: 3}, {key: 4}, 1)
    assert not screen([bid], {key: 3}, {key: 2}, 19)
    assert not screen([bid], {key: 3}, {}, 1)
    assert screen([bid, bid], {key: 3}, {key: 2}, 1) == [bid | {"margin_ceiling": 6}]


def test_stale_inventory():
    snapshot = {"tick": 10, "inventories": {"earth": {"metals": 4}}}
    assert treasury(snapshot, [], 12) == ({}, {})


def test_investment():
    event = {"default_match_ticks": 2000}
    p = {
        "design": "power",
        "earth_buildable": True,
        "budget": 100,
        "one_time_break_even_ticks": 200,
        "recurring_loss_net": 130,
    }
    assert investment([p], event, 100, 1000) == ["power"]
    for change in (
        {"one_time_break_even_ticks": None},
        {"recurring_loss_net": -1},
        {"budget": 101},
        {"earth_buildable": False},
        {"earth_buildable": None},
    ):
        assert not investment([p | change], event, 100, 1000)
    assert not investment([p], event, 1800, 1000)


def test_macro_impact():
    sector = {"demand_capacity": 10, "base_price_usd": 600, "tick_world_supply": 5}
    assert price(sector, 1) < price(sector, 0) < 600


def test_escrow():
    deal = {
        "counterparty_id": "ours",
        "proposer_id": "peer",
        "payment": 10,
        "deadline_tick": 50,
        "status": "proposed",
    }
    assert proposals([deal], "ours", 10)[0]["decision"] == "payment unverified"
    assert proposals([deal | {"escrowed_cash": 10}], "ours", 10)[0][
        "decision"
    ].startswith("check fulfillment")


def test_dish_no_interpolation():
    import sqlite3

    import pytest

    from dish import window

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE packets(epoch,tick,body,kind)")
    db.executemany(
        "INSERT INTO packets VALUES(8,?,json_object('data',json_object('cash',?)),'telemetry_pulse')",
        [(1, 10), (2, 68), (3, 68), (4, 3068)],
    )
    assert window(db, 8, 2, 2, 29)["pass_equivalents"] == 2
    assert window(db, 8, 2, 3, 29)["pass_equivalents"] is None
    with pytest.raises(ValueError):
        window(db, 8, 2, 4, 29)


def test_thermal_capacity():
    from company import equilibrium

    assert equilibrium(193, 210) > 335
    assert 286 < equilibrium(193, 390) < 335


def test_delivery_ceiling():
    from company import delivery_margins

    bid = {
        "node": "orbit",
        "tonnes": 4,
        "commodity": "structural_parts",
        "net_ceiling": 400,
        "expires": 50,
    }
    cat = {
        "economy": {"market": {"bid_ask_spread": 0.2}},
        "spot_prices_by_hub": {
            "home": {"structural_parts": 80, "refined_rare": 1, "lox": 2, "lch4": 2}
        },
    }
    snap = {
        "home_spaceport": {"id": "home"},
        "assemblies": {"ship": {"blueprint_id": "bp"}},
        "blueprints": {
            "bp": {
                "cargo_capacity_t": 3,
                "stages": [{"propellant": "methalox", "propellant_mass_t": 30}],
            }
        },
    }
    (row,) = delivery_margins(
        [
            bid,
            bid | {"commodity": "refined_rare"},
            bid | {"node": "earth_else"},
            bid | {"commodity": "unknown"},
        ],
        cat,
        snap,
    )
    assert row["max_delivery_spend"] == 48
    assert row["margin_before_vehicle_and_impact"] == -18
    assert not row["fits_starter_mass"]


def test_earth_buildable_matches_exact_parts():
    from company import FRAME, earth_buildable

    bp = {
        "id": {
            "frame": FRAME,
            "modules": ["array", "sink", "array"],
            "vacuum_only": True,
        }
    }
    assert earth_buildable(bp, ["array", "array", "sink"]) is False
    assert earth_buildable(bp, ["array", "sink"]) is None
    bp["id"]["vacuum_only"] = False
    assert earth_buildable(bp, ["array", "array", "sink"]) is True


def test_pilot_mean_applies_only_to_existing_design():
    from company import observed_rate

    snap = {"observed_enhanced_rate": 560}
    assert observed_rate("enhanced", snap) == 560
    assert observed_rate("single", snap) is None
    assert observed_rate("enhanced", {}) is None
    assert not investment(
        [{"design": "enhanced", "earth_buildable": True, "rate_source": "pilot mean"}],
        {"default_match_ticks": 500},
        20,
        10,
    )
