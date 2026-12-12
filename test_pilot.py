import json
import sqlite3

from report import pilot_window


def test_revenue_requires_continuous_asset_evidence():
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    for i in range(101):
        data = {
            "assemblies": [{"assembly_id": "example", "health": 1}],
            "beamed_power_revenue_usd": 500 + i * 870,
        }
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (i, json.dumps({"data": data})),
        )
    assert pilot_window(db, 9, 0, "example") == {
        "status": "passed",
        "revenue": 87000,
        "ticks": 100,
        "health": 1,
    }
    assert pilot_window(db, 9, 0, "example", through=50)["ticks"] == 50
    assert pilot_window(db, 9, 0, "other")["status"] == "asset unverified"
    db.execute("delete from packets where tick=10")
    assert pilot_window(db, 9, 0, "example")["status"] == "incomplete telemetry"


def test_prices_match_contiguous_ticks_only():
    from report import matched_power

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    for tick in (0, 1, 2, 4):
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (tick, json.dumps({"data": {"beamed_power_revenue_usd": tick * 300}})),
        )
    prices = [{"tick": t, "price": 200, "flux": t % 2} for t in (1, 1, 2, 4)]
    results = matched_power(db, 9, prices, 0, 4)
    assert (
        results["zero_flux"]
        == results["positive_flux"]
        == {"samples": 1, "mean_mwh": 1.5}
    )


def test_incremental_output_uses_weighted_quantities():
    from report import incremental_power

    first = {
        "zero": {"mean_mwh": 1, "samples": 3},
        "positive": {"mean_mwh": 3, "samples": 1},
    }
    both = {"zero": {"mean_mwh": 3, "samples": 8}}
    combined = {"revenue": 5000, "ticks": 5}
    assert incremental_power(first, both, combined) == {
        "mwh_per_tick": 1.5,
        "usd_per_tick": 500,
        "paired_price_samples": 8,
    }
    both["zero"]["mean_mwh"] = 0
    assert incremental_power(first, both, combined) is None


def test_solar_now_tracks_faults_after_pilot(tmp_path):
    from report import solar_now

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    (tmp_path / "pilot9-deploy.result.json").write_text(
        json.dumps([{"ok": True, "created_id": "sun"}])
    )
    for t in (150, 151, 152):
        data = {
            "assemblies": [
                {"assembly_id": k, "health": 0.84, "has_fault": k == "lift" or t == 151}
                for k in ("sun", "lift")
            ],
            "beamed_power_revenue_usd": 500 if t < 152 else 900,
        }
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (t, json.dumps({"data": data})),
        )
        r = solar_now(db, 9, tmp_path, 1)
        if t == 150:
            assert r["status"] == "incomplete telemetry"
        if t == 151:
            assert r["status"] == "stalled" and r["faults"] == ["sun"]
    assert r["gross"] == 400 and not r["faults"] and r["health"] == {"sun": 0.84}
    (tmp_path / "scale9-worksdeploy.result.json").write_text(
        json.dumps([{"ok": True, "created_id": "works"}])
    )
    assert solar_now(db, 9, tmp_path, 1)["missing"] == ["works"]
    (tmp_path / "scale9-yarddeploy.result.json").write_text(
        json.dumps(
            [{"ok": True, "created_id": "yard"}, {"ok": False, "created_id": "failed"}]
        )
    )
    assert solar_now(db, 9, tmp_path, 1)["missing"] == ["works", "yard"]
    assert solar_now(db, 10, tmp_path) is None


def test_cash_recovery_excludes_borrowing_and_tracks_costs():
    from report import recovery_pace

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    event = {"starting_cash": 100, "default_match_ticks": 10}
    for t in range(3):
        pulse = {
            "cash": 50 + t * 12,
            "credit_debt": 10 * t,
            "beamed_power_revenue_usd": 3 * t,
            "orbital_compute_revenue_usd": t,
        }
        db.execute(
            "insert into packets values(1,?,'telemetry_pulse',?)",
            (t, json.dumps({"data": pulse})),
        )
    assert recovery_pace(db, 1, event, 2) == {
        "tick": 2,
        "net_vs_start": -46,
        "ticks_left": 8,
        "needed_per_tick": 5.75,
        "ticks": 2,
        "power": 6,
        "compute": 2,
        "other_net": -4,
        "net_per_tick": 2,
    }
    assert recovery_pace(db, 2, event, 2) is None
    db.execute("delete from packets where tick=1")
    assert recovery_pace(db, 1, event, 2)["status"] == "incomplete telemetry"


def test_compute_excludes_solar_and_stops_at_window_end():
    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,kind,body)")
    for tick in range(4):
        p = {
            "assemblies": [{"assembly_id": "hybrid", "health": 1}],
            "orbital_compute_revenue_usd": 20 + tick * 5,
            "beamed_power_revenue_usd": tick * 100,
        }
        db.execute(
            "insert into packets values(9,?,'telemetry_pulse',?)",
            (tick, json.dumps({"data": p})),
        )
    assert pilot_window(
        db, 9, 0, "hybrid", 2, counter="orbital_compute_revenue_usd", target=None
    ) == {"status": "window complete", "ticks": 2, "revenue": 10, "health": 1}
