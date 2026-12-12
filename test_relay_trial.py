import json
import sqlite3

from relay_trial import PRICE, WINDOW, measure, rollback, tariff


def test_only_relay_offered():
    action = tariff("station", True)
    assert action["tariff"] == {
        "public_access": True,
        "depot_price_per_t": {},
        "relay_price_per_cmd": PRICE,
    }
    assert not tariff("station", False)["tariff"]["public_access"]
    assert tariff("station", False)["tariff"]["relay_price_per_cmd"] is None


def test_receipt_baseline_and_rollback():
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    for tick in range(WINDOW + 1):
        db.execute(
            "insert into packets values(?,?,?,?)",
            (
                9,
                tick,
                "telemetry_pulse",
                json.dumps({"data": {"orbital_compute_revenue_usd": tick * 500}}),
            ),
        )
    assert measure(db, 9, WINDOW) == 500
    assert measure(db, 8, WINDOW) is None
    assert not rollback(500, 475, True)
    assert rollback(500, 474, True)
    assert rollback(500, 500, False)
    db.execute("delete from packets where tick=1")
    assert rollback(500, measure(db, 9, WINDOW), True)


def test_catches_dip_between_observations():
    from relay_trial import first_breach

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    total = 0
    for tick in range(3 * WINDOW + 2):
        total += 400 if WINDOW + 1 < tick <= 2 * WINDOW + 1 else 500
        db.execute(
            "insert into packets values(?,?,?,?)",
            (
                9,
                tick,
                "telemetry_pulse",
                json.dumps({"data": {"orbital_compute_revenue_usd": total}}),
            ),
        )
    assert measure(db, 9, 3 * WINDOW + 1) == 500
    assert first_breach(db, 9, WINDOW + 1, 3 * WINDOW + 1) == (2 * WINDOW + 1, 400)
