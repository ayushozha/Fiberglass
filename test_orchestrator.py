import orchestrator as o
from revenue import tariff


def test_pricing():
    state = {
        "step": 3,
        "start_revenue": 0,
        "utility": 10,
        "active": {"dish_peering_fee_usd": 30},
    }
    assert o.pricing(state, 1, 10) is None
    assert o.pricing(state, 181, 20) is None
    state.update(utility=20)
    assert o.pricing(state, 361, 20) == 29
    state.update(tested=True, last=361, active={"dish_peering_fee_usd": 29})
    assert o.pricing(state, 460, 20) is None
    assert o.pricing(state, 461, 20) == 30
    state["active"]["dish_peering_fee_usd"] = 30
    assert o.pricing(state, 701, 20) is None


def test_trial_keeps_launch_price():
    assert tariff("home", 29)["launch_fee_usd"] == 3000


def test_resume_scan(monkeypatch):
    import sqlite3

    import opportunities

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE checks(epoch INTEGER,tick INTEGER)")
    db.execute("INSERT INTO checks VALUES(7,100)")
    calls = []

    def scan(client, store):
        calls.append(store)
        return {"open_bids": [], "buyers": [], "contracts": 0, "tick": 112, "gap": 3}

    monkeypatch.setattr(opportunities, "run", scan)
    o.run(db, None, {"epoch": 7, "tick": 111})
    assert not calls
    o.run(db, None, {"epoch": 7, "tick": 112})
    assert calls == [db]


def test_decline_trial():
    s = {
        "step": 3,
        "last": 10,
        "start_revenue": 0,
        "active": {"dish_peering_fee_usd": 30},
    }
    assert o.pricing(s, 220, 1200, (600, 500)) is None
    assert o.pricing(s, 220, 1200, (600, 420)) == 29
    s.update(last=220, active={"dish_peering_fee_usd": 29}, tested=True)
    assert o.pricing(s.copy(), 320, 1606) == 30
    assert o.pricing(s.copy(), 320, 1635) is None


def test_pace():
    import sqlite3

    db = sqlite3.connect(":memory:")
    db.execute("create table packets(epoch,tick,body,kind)")
    db.executemany(
        "insert into packets values(8,?,json_object('data',json_object('cash',?)),'telemetry_pulse')",
        [(t, t * 30) for t in range(201)],
    )
    assert o.pace(db, 8, 200, 30) == (3000, 3000)
    assert o.pace(db, 7, 200, 30) is None
    db.execute("delete from packets where tick=45")
    assert o.pace(db, 8, 200, 30) is None
