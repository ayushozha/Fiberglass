from pace import fleet, pace


def test_value_scenarios():
    def row(tick, value):
        return {
            "epoch": 9,
            "tick": tick,
            "nev": 100,
            "market": {"public_history": {"peer": {"value": value}}},
        }

    a, b = row(10, 200), row(20, 220)
    assert pace([a, b], "peer", 50) == {
        "from": 10,
        "to": 20,
        "gap": 120,
        "rival_per_tick": 2,
        "our_per_tick": 0,
        "needed_if_flat": 4,
        "needed_if_pace_holds": 6,
    }
    assert pace([a, b | {"epoch": 10}], "peer", 50) is None
    assert pace([a, b], "hidden", 50) is None
    assert pace([a, b], "peer", 20) is None


def test_saturation():
    sector = {"base_price_usd": 500, "tick_world_supply": 40, "demand_capacity": 100}
    bp = {"power_gen_solar_kw": 900, "base_power_draw_kw": 20}
    one = fleet(sector, bp, 8, 1)
    assert one < fleet(sector, bp, 8, 2) < 2 * one
    assert fleet(sector, bp | {"power_gen_solar_kw": 0}, 8, 1) == 0


def test_reprice_only_extra_supply():
    from company import price
    from pace import catch_up, observed_fleet

    s = {"base_price_usd": 480, "tick_world_supply": 60, "demand_capacity": 120}
    s["clearing_price_usd"] = price(s, 0)
    samples = [{"dollars": s["clearing_price_usd"], "sector": s}]
    assert observed_fleet(samples, 1) == round(s["clearing_price_usd"], 2)
    assert observed_fleet(samples, 2) == round(2 * price(s, 1), 2)
    assert catch_up(samples, 500, 5000, 100000)["total_units"] == 2
    assert catch_up(samples, 500, 2, 100000) is None
    assert catch_up([{"dollars": 0, "sector": s}], 1, 500, 1) is None


def test_reinvest_requires_cash_and_payback():
    from company import price
    from pace import reinvest

    sector = {"base_price_usd": 480, "tick_world_supply": 50, "demand_capacity": 110}
    sector["clearing_price_usd"] = price(sector, 0)
    samples = [{"dollars": 500, "sector": sector}]
    assert reinvest(samples, 100, 1000, 1000, 20000, 100)["units"] == 1
    assert reinvest(samples, 100, 100000, 0, 60000, 100)["units"] == 1
    assert reinvest(samples, 200, 25000, 5000, 20000, 100)["units"] == 3
    assert reinvest(samples, 100, 25000, 5000, 20000, 100, 0.2)["units"] == 1


def test_position_follows_cutoff_when_companies_swap():
    from pace import rank_pace

    def sample(tick, a, b):
        return {
            "market": {
                "public_history": {
                    "a": {"value": a},
                    "b": {"value": b},
                    "ours": {"value": tick},
                }
            },
            "tick": tick,
            "epoch": 9,
            "teams": 3,
            "nev": tick,
        }

    first = sample(10, 100, 80)
    last = sample(20, 90, 120)
    result = rank_pace([first, last], 2, 100)
    assert result["cutoff"] == 90 and result["gap"] == 70
    assert result["rival_per_tick"] == 1 and result["our_per_tick"] == 1
    for changed in [{"teams": 4}, {"epoch": 10}, {"tick": 100}]:
        assert rank_pace([first, last | changed], 2, 100) is None
    assert rank_pace([first, last], 4, 100) is None
