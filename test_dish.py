import sqlite3

from dish import utility_trial


def test_trial_uses_only_utility_and_bounds_sparse_history():
    db = sqlite3.connect(":memory:")
    db.execute("create table checks(epoch,tick,body)")
    state = {
        "epoch": 9,
        "trial_tick": 100,
        "trial_start": 80,
        "active": {"dish_peering_fee_usd": 18},
    }

    def sample(t, v):
        db.execute(
            "insert into checks values(9,?,json_object('utility',?,'cash',999999))",
            (t, v),
        )

    sample(85, 40)
    sample(95, 60)
    assert utility_trial(db, state) is None
    sample(110, 116)
    sample(111, 150)
    assert utility_trial(db, state, 10) == {
        "dish_price": 18,
        "start": 101,
        "end": 110,
        "ticks": 10,
        "utility_income": 36,
        "previous_utility_range": [20, 40],
    }
    sample(90, 50)
    assert utility_trial(db, state, 10)["previous_utility_range"] == [30, 30]
    sample(115, 1)
    assert utility_trial(db, state)["status"] == "utility counter reset"
    assert utility_trial(db, state | {"epoch": 8}) is None
