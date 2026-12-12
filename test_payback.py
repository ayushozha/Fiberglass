import json
import sqlite3

import pytest

from payback import evaluate, payback, stress


def test_strict_profit_and_decline():
    assert payback(100, 200, 3, 0) == 3
    assert payback(100, 200, 2, 0) is None
    assert payback(100, 175, 10, 0.5) == 4
    assert payback(100, 200, 100, 0.5) is None
    assert payback(0, -1, 0, 0) == 0
    assert payback(0, 1, 10, 0) is None
    with pytest.raises(ValueError):
        payback(100, 50, 3, 1)


def test_incomplete_window():
    assert stress({"status": "incomplete telemetry"}, 0, 10) is None


def test_pilot_window_excludes_later_expansion_and_nonrecurring_cash():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE packets(epoch,tick,kind,body)")
    event = {"starting_cash": 10000, "default_match_ticks": 1000}
    for i in range(202):
        data = {
            "cash": 1000 + i * 20,
            "credit_debt": 0,
            "beamed_power_revenue_usd": 2 * i,
            "orbital_compute_revenue_usd": max(0, i - 100) * 4 if i <= 200 else 9000,
        }
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (i, json.dumps({"data": data})),
        )
    r = evaluate(db, 9, event, 100, 20)
    assert r["sample_end_tick"] == 200
    assert r["fleet_per_tick"] == 6
    assert r["estimated_added_per_tick"] == 4
    assert r["pilot_ticks_to_repay_from_launch"]["flat"] == 6
    assert r["company_ticks_to_profit"]["flat"] is None
    db.execute("delete from packets where tick=123")
    assert evaluate(db, 9, event, 100, 20) is None


def test_station_expansion_subtracts_preexisting_compute():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE packets(epoch,tick,kind,body)")
    event = {"starting_cash": 10000, "default_match_ticks": 1000}
    for t in range(201):
        data = {
            "cash": 1000 + 10 * t,
            "credit_debt": 0,
            "beamed_power_revenue_usd": 2 * t + 3 * max(0, t - 100),
            "orbital_compute_revenue_usd": 5 * t,
        }
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (t, json.dumps({"data": data})),
        )
    r = evaluate(db, 9, event, 100, 300)
    assert r["estimated_added_per_tick"] == 3
    assert r["pilot_ticks_to_repay_from_launch"]["flat"] == 101
    db.execute("delete from packets where tick=100")
    assert evaluate(db, 9, event, 100, 300) is None
