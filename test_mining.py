from fiberglass import open_store, save
from mining import assays, proceeds, prospects, threshold
from mining_routes import MIN_STAY, pair


def test_same_delivery_rounding_and_saturation():
    sector = {"tick_world_supply": 10, "demand_capacity": 70}
    q = threshold(500000, 80000, sector)
    assert proceeds(q, 80000, sector) >= 500000 > proceeds(q - 0.01, 80000, sector)
    assert threshold(100000000, 80000, sector) is None


def test_direct_only_and_same_epoch():
    db = open_store(":memory:")
    for e, seq, direct in [(8, 1, True), (9, 2, False), (9, 3, True)]:
        save(
            db,
            e,
            {
                "seq": seq,
                "tick": seq,
                "kind": "assay_discovery",
                "data": {
                    "node_id": str(seq),
                    "direct_survey": direct,
                    "revealed_deposits": {"rare_earths": 0.5},
                },
            },
        )
    assert assays(db, 9) == {"3": {"rare_earths": 0.5}}


def test_round_trip_rejects_too_short_or_late():
    def leg(t, d):
        return {"depart_tick": t, "tof_hours": 10, "dv_total": d}

    start = 20 + MIN_STAY
    assert (
        pair([leg(10, 2)], [leg(start - 1, 1), leg(start + 2, 1)], start + 10, 1)
        is None
    )
    trip = pair([leg(10, 2)], [leg(start - 1, 1), leg(start, 5)], start + 10, 1)
    assert trip["travel_cost_index"] == 7 and trip["stay"] == MIN_STAY


def test_no_phantom_supplier():
    a = {
        "id": "offer",
        "company_id": "seller",
        "node_id": "earth",
        "service_kind": "haulage",
        "capacity": 1,
    }
    b = a | {"destination_node": "asteroid"}
    offers = [
        a,
        b,
        b | {"capacity": 0},
        b | {"company_id": "us"},
        b | {"service_kind": "software_license"},
    ]
    assert len(prospects([{"target": "asteroid"}], offers, "us")) == 1


def test_extra_lifts_reduce_margin():
    from mining import support_cases

    cases = support_cases(
        10, 84000, {"tick_world_supply": 0, "demand_capacity": 220}, 450000, 320000
    )
    assert cases[0]["remaining_budget"] > 0 > cases[1]["remaining_budget"]
    assert cases[0]["break_even_t"] < 10 < cases[1]["break_even_t"]
