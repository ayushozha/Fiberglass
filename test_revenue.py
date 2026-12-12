import pytest

from fiberglass import open_store, save
from revenue import ACTION, RATES, WINDOW, decide, settled, tariff

STATE = {"peak": 100, "start_revenue": 0, "last": 20, "step": 1}


@pytest.mark.parametrize(
    ("delta", "cash", "earned", "want"),
    [
        (1, 100, 0, "wait"),
        (WINDOW, 100, 0, "set"),
        (WINDOW, 140, 40, "hold"),
        (WINDOW, 99, 40, "halt"),
    ],
)
def test_decision(delta, cash, earned, want):
    assert decide(STATE, 20 + delta, cash, earned) == want


def test_limits():
    assert decide(dict(STATE, pending=True), 999, 100, 0) == "verify"
    assert decide(dict(STATE, step=len(RATES)), 999, 100, 0) == "wait"
    assert tariff("home", RATES[0])["kind"] == ACTION
    with pytest.raises(ValueError):
        tariff("home", 0)


def test_receipt():
    db = open_store(":memory:")
    for seq in (1, 2):
        save(
            db,
            1,
            {
                "seq": seq,
                "tick": 12,
                "kind": "action_receipt",
                "data": {"ok": True, "created_id": "us"},
            },
        )
        assert settled(db, 1, 11, "us") == (seq == 1)
        assert not settled(db, 1, 11, "them")
        assert not settled(db, 1, 12, "us")


def test_report_counts_only_realized_income():
    from report import summary

    sample = dict(
        STATE,
        epoch=7,
        tick=105,
        baseline=100,
        cash=95,
        utility=0,
        nev=115,
        rank=1,
        decision="halt",
    )
    result = summary(sample)
    assert "experiment $-5.00" in result
    assert "Utility revenue since experiment $0.00" in result


def test_restart_after_submission_never_resends(tmp_path, monkeypatch):
    import json

    import httpx

    import revenue

    state = tmp_path / "state.json"
    monkeypatch.setattr(revenue, "STATE", state)
    monkeypatch.setattr(revenue, "approved", lambda *_: True)
    monkeypatch.setattr(revenue, "STOP", tmp_path / "stop")
    db = open_store(":memory:")
    for t in range(1, 33):
        save(
            db,
            7,
            {"seq": t, "tick": t, "kind": "telemetry_pulse", "data": {"cash": 100}},
        )
    ident = {
        "name": "Fiberglass",
        "company_id": "me",
        "home_spaceport_id": "home",
        "pad_id": "pad",
    }
    calls = []

    def api(req):
        calls.append(req.url.path)
        if req.url.path.endswith("/whoami"):
            body = {
                **ident,
                "connected": True,
                "tick": 33,
                "cash_usd": 100,
                "net_economic_value": 130,
            }
        elif req.url.path.endswith("/leaderboard"):
            body = {
                "tick": 33,
                "leaderboard": [
                    {"rank": 2, "score": {"utility_revenue": 0, "company_id": "me"}}
                ],
            }
        elif req.url.path.endswith("/actions"):
            assert json.loads(req.content)["actions"] == [tariff("home", 40)]
            body = {"queued": 1, "ok": True}
        else:
            assert req.url.path.endswith("/telemetry")
            body = {
                "dsn_downlink_fee_charged": 0,
                "earth_pads": {"home": tariff("home", 40)},
            }
        return httpx.Response(200, json=body)

    with httpx.Client(
        base_url="https://example.org", transport=httpx.MockTransport(api)
    ) as client:
        revenue.cycle(client, db, ident)
        revenue.cycle(client, db, ident)
        save(
            db,
            7,
            {
                "tick": 34,
                "seq": 33,
                "kind": "action_receipt",
                "data": {"ok": True, "created_id": "pad"},
            },
        )
        revenue.cycle(client, db, ident)
        revenue.cycle(client, db, ident)
    assert calls.count("/v1/company/actions") == 1
    assert calls.count("/v1/company/telemetry") == 1
    assert json.loads(state.read_text())["step"] == 1


def test_cash_history_epoch_boundary():
    from revenue import cash_declined

    assert not cash_declined([(8, 101, 90), (7, 110, 100)])
    assert cash_declined([(8, 102, 89), (8, 101, 90)])


def test_unanimity(monkeypatch, tmp_path):
    import json

    import revenue

    monkeypatch.setattr(revenue, "DATA", tmp_path)
    a = tariff("home", 29)
    assert not revenue.approved(a, "us", 8, 11)
    ballot = tmp_path / "approved_action.json"
    votes = {"Codex": "YES", "Gemini Carbon": "YES", "Fable 5.2": "NO"}
    data = {
        "action": a,
        "company": "us",
        "epoch": 8,
        "tick": 10,
        "valid_until": 16,
        "votes": votes,
    }
    ballot.write_text(json.dumps(data))
    assert not revenue.approved(a, "us", 8, 11)
    votes["Fable 5.2"] = "YES"
    ballot.write_text(json.dumps(data))
    assert revenue.approved(a, "us", 8, 11)
    assert not revenue.approved(a, "us", 8, 17)
    assert not revenue.approved(tariff("home", 30), "us", 8, 11)
    assert not revenue.approved(a, "us", 9, 11)


def test_discount_only_after_flat_window():
    from revenue import DISCOUNT, stalled

    db = open_store(":memory:")
    db.execute("CREATE TABLE checks(epoch,tick,body)")
    db.execute("""INSERT INTO checks VALUES(9,100,'{"utility":12}')""")
    assert not stalled(db, 9, 199, 12)
    assert not stalled(db, 8, 200, 12)
    assert not stalled(db, 9, 200, 13)
    assert stalled(db, 9, 200, 12)
    assert not stalled(db, 9, 301, 12)
    assert tariff("home", DISCOUNT)["launch_fee_usd"] == 3000
