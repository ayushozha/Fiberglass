from unittest.mock import Mock

import pytest

import expansion as e


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(e, "STOP", tmp_path / "stop")
    monkeypatch.setattr(e, "ROOT", tmp_path)
    who = {
        "tick": 42,
        "cash_usd": e.ENTRY,
        "home_spaceport": {
            "manufacturing_cost_mult": 1,
            "weather": {"clearance": "clear", "wind_shear_ms": 2},
        },
    }
    assets = [
        {
            "label": name,
            "node_id": e.DEST,
            "has_fault": False,
            "health": 1,
            "assembly_id": name,
            "in_transit": False,
        }
        for name in ("Sun Yard 1", "Orbit Commerce 1", "ship")
    ]
    pulse = {"assemblies": assets, "in_transit_count": 0}
    cat = {
        "tick": 42,
        "macro_economy": {
            "sectors": {
                "orbital_compute": {"clearing_price_usd": 100},
                "beamed_energy": {"clearing_price_usd": 200},
            }
        },
        "nodes": [{"id": e.DEST, "collision_risk_pct": 25}],
        "spot_prices_by_hub": {e.PORT: {"lox": 150, "lch4": 330}},
    }
    bp = {
        e.KIT: {"import_cost": 225000},
        e.LIFT: {
            "import_cost": 200000,
            "stages": [{"propellant": "methalox", "propellant_mass_t": 400}],
        },
    }
    api = Mock()
    api.state.return_value = who, pulse
    api.get.side_effect = lambda route: cat if route == "catalog" else {"contracts": []}
    params = {
        "launch_azimuth_deg": 80,
        "lox_tonnes": 1,
        "lch4_tonnes": 2,
        "lh2_tonnes": 3,
    }
    api.read.side_effect = lambda name: (
        bp
        if name == "compute9-bp"
        else [{"ok": True}]
        if name.endswith("result")
        else {"actions": [params]}
    )

    def receipt(tag, actions):
        return (
            [{"created_id": i, "summary": "ORBIT ACHIEVED"} for i in ("kit", "ship")]
            if tag.endswith("build")
            else [{"created_id": "station", "summary": "ORBIT ACHIEVED"}]
        )

    api.send.side_effect = receipt
    return api, who, pulse, cat, bp


def test_repeat(setup):
    api, *_ = setup
    assert e.execute(api)
    steps = [x.args[0] for x in api.send.call_args_list]
    assert steps == [
        e.TAG + k
        for k in ("build", "bind", "stock", "load", "flight", "deploy", "guard", "idle")
    ]
    assert [x.args[1][0]["assembly_id"] for x in api.send.call_args_list[-2:]] == [
        "station",
        "ship",
    ]


def test_block(setup):
    api, w, p, c, b = setup
    w["cash_usd"] -= 1
    w["home_spaceport"]["weather"]["clearance"] = "scrub"
    p["assemblies"][0]["has_fault"] = True
    c["tick"] -= 4
    c["nodes"][0]["collision_risk_pct"] = 30
    b[e.KIT]["import_cost"] = e.CAP
    for sector in c["macro_economy"]["sectors"].values():
        sector["clearing_price_usd"] -= 1
    assert set(e.assess(w, p, c, b)[1]) == {
        "cash",
        "budget",
        "compute",
        "power",
        "risk",
        "weather",
        "fleet",
        "fresh",
    }
    assert not e.execute(api)
    api.send.assert_not_called()


def test_halt(setup):
    api, _, _, cat, _ = setup
    api.get.side_effect = lambda r: cat if r == "catalog" else {"contracts": [{}]}
    assert not e.execute(api)
    e.STOP.touch()
    with pytest.raises(SystemExit):
        e.execute(api)
    api.send.assert_not_called()


def test_uncertain_receipt(setup):
    api, *_ = setup
    api.send.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        e.execute(api)
    assert api.send.call_count == 1
