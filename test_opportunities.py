import sqlite3

import pytest

from fiberglass import open_store
from opportunities import capacity, contracts, finances, record, trend


def test_orders():
    order = {
        "company_id": "peer",
        "side": "buy",
        "expires_tick": 11,
        "escrowed_cash": 5,
        "node_id": "home",
        "commodity": "ore",
        "limit_price": 2,
        "remaining_qty": 3,
    }
    orders = [
        order,
        order | {"company_id": "ours"},
        order | {"side": "sell"},
        order | {"remaining_qty": 0},
        order | {"escrowed_cash": 0},
        order | {"expires_tick": 10},
    ]
    bid = {
        "id": "rfp",
        "bid_deadline_tick": 10,
        "release_tick": 0,
        "my_bid": None,
        "payout": 100,
    }
    result = contracts(
        {"rfps": [bid, bid | {"bid_deadline_tick": 11}]},
        {"orders": orders, "clearing_fee_bps": 100},
        {"contracts": []},
        "ours",
        10,
    )
    assert result["buyers"] == [
        {
            "node": "home",
            "commodity": "ore",
            "net_ceiling": 4.95,
            "tonnes": 3,
            "expires": 11,
        }
    ]
    assert result["closed"] == 1 and result["open_bids"] == [("rfp", 100, 11)]


def test_no_launch():
    case = {"tonnes": 10, "passed": 32, "cases": 32}
    result = capacity(
        {"node": "hub", "results": [case, case | {"tonnes": 15, "passed": 31}]},
        {"nodes": [{"id": "hub", "collision_risk_pct": 20}]},
    )
    assert result["best_offline"] == case and not result["launch"]


@pytest.mark.parametrize(
    "epoch,tick,cid", [(8, 100, "ours"), (7, 95, "ours"), (7, 100, "other")]
)
def test_identity(epoch, tick, cid):
    with pytest.raises(ValueError):
        finances(
            {"name": "Fiberglass", "company_id": cid, "connected": True, "tick": 100},
            {"tick": 100},
            {"company": "ours", "epoch": 7},
            epoch,
            tick,
        )


def test_window_replay(tmp_path):
    path = tmp_path / "test.db"
    db = open_store(path)
    db.execute(
        """INSERT INTO packets VALUES(7,1,10,'telemetry_pulse','{"data":{"cash":20}}')"""
    )
    data = {
        "epoch": 7,
        "cash": 35,
        "tick": 130,
        "buyers": [],
        "contracts": 0,
        "open_bids": [],
        "writer_lag": 3,
    }
    assert (
        trend(db, data, {"tick_ms": 2500, "starting_cash": 40}) == "hold earning rate"
    )
    assert data["five_min_change"] == 15 and data["since_start"] == -5
    record(db, data)
    db.close()
    with sqlite3.connect(path) as db:
        assert record(db, data | {"cash": 999}) == data
        assert record(db, data | {"cash": 36, "tick": 131})["delta"] == 1


def test_read_only_epoch():
    from opportunities import monitor_state

    state = {"company": "ours", "epoch": 8, "active": True}
    page = {"company_id": "ours", "stream_latest_seq": 120}
    assert monitor_state(state, 9, page, 120) == {"company": "ours", "epoch": 9}
    assert state["epoch"] == 8
    with pytest.raises(ValueError):
        monitor_state(state, 9, page | {"company_id": "other"}, 120)
    with pytest.raises(ValueError):
        monitor_state(state, 10, page, 100)


def test_market_evidence():
    from opportunities import market_evidence

    b = {
        "leaderboard": [
            {
                "score": {
                    "company_id": "leader",
                    "net_economic_value": 100,
                    "contracts_completed": 2,
                }
            }
        ]
    }
    listing = {"service_kind": "power", "unit_price": 8, "company_id": "leader"}
    x = market_evidence(
        b, [listing, listing | {"unit_price": 3, "company_id": "peer"}], 4, 20
    )
    assert x["minimum_asks"] == {"power": 3} and x["leader_asks"] == {"power": 8}
    assert x["required_gain_per_tick_if_leader_flat"] == 5
    db = sqlite3.connect(":memory:")
    row = {"epoch": 9, "tick": 1, "cash": 10, "market": x}
    assert "new_completions" not in record(db, row)
    updated = x | {"completed_by_company": {"leader": 3}}
    assert record(db, row | {"tick": 2, "market": updated})["new_completions"] == {
        "leader": 1
    }
    assert "new_completions" not in record(db, row | {"epoch": 10, "market": updated})


def test_public_history_omits_redacted_finances():
    from opportunities import market_evidence

    score = {
        "company_id": "rival",
        "net_economic_value": 800,
        "physical_off_earth_assets_value": 120.123,
        "contracts_completed": 2,
        "rfp_wins": 0,
        "earth_orbit_achieved": True,
        "cash": 0,
    }
    result = market_evidence({"leaderboard": [{"score": score}]}, [], 100, 10)
    assert result["public_history"]["rival"] == {
        "value": 800,
        "orbital_assets": 120.12,
        "rfp_wins": 0,
        "contracts": 2,
        "orbit": True,
    }


def test_yard_supply():
    from opportunities import yard_supply

    yard = {
        "node_id": "orbit",
        "assembly_id": "yard",
        "company_id": "other",
        "tariff": {"public_access": True, "shipyard_fee_per_t": 4},
    }
    ask = {
        "node_id": "orbit",
        "company_id": "supplier",
        "side": "sell",
        "expires_tick": 9,
        "remaining_qty": 1,
        "commodity": "chips",
        "limit_price": 2,
    }
    orders = [
        ask,
        ask | {"side": "buy"},
        ask | {"expires_tick": 8},
        ask | {"node_id": "elsewhere"},
        ask | {"company_id": "ours"},
    ]
    assert yard_supply(
        [yard, yard | {"tariff": {"public_access": False, "shipyard_fee_per_t": 1}}],
        orders,
        "ours",
        8,
    ) == {"orbit": {"yard": "yard", "fee_per_t": 4, "asks": {"chips": [[2, 1]]}}}


def test_actual_trades_deduplicate_overlapping_windows(tmp_path):
    import json

    from opportunities import suppliers

    db = open_store(tmp_path / "book.db")
    trade = {
        "id": "t1",
        "seller_id": "supplier",
        "commodity": "rare_earths",
        "tick": 40,
    }
    for tick in (41, 42):
        record(
            db,
            {
                "epoch": 9,
                "tick": tick,
                "recent_trades": [trade, trade | {"id": "old", "tick": 38}],
                "cash": 1,
            },
        )
    record(
        db,
        {"epoch": 8, "tick": 41, "recent_trades": [trade | {"id": "past"}], "cash": 1},
    )
    db.execute(
        "INSERT INTO packets(epoch,tick,kind,seq,body) VALUES(9,40,'order_fill',7,?)",
        (json.dumps({"data": trade}),),
    )
    assert suppliers(db, 9, 40) == [trade]
