import pytest

from site_power import step_site

BASE = {
    "bus_temp_k": 310,
    "loop_a_kpa": 250,
    "loop_b_kpa": 250,
    "coolant_loop_cmd": 1,
    "sel_latched": False,
    "solar_gen_kw": 220,
    "nuclear_gen_kw": 0,
    "full_duty_draw_kw": 200,
    "in_conjunction": False,
    "collision_risk_pct": 0.0,
    "edac_seu_count": 0,
    "in_transit": False,
    "has_active_fault": False,
}


@pytest.mark.parametrize(
    ("key", "value", "duty"),
    [
        ("solar_gen_kw", 0, 0),
        ("solar_gen_kw", 100, 0.5),
        ("solar_gen_kw", 250, 1),
        ("has_active_fault", True, 0),
        ("in_transit", True, 0),
        ("in_conjunction", True, 0),
        ("edac_seu_count", 2, 1),
    ],
)
def test_game_site(key, value, duty):
    state = BASE | {key: value}
    r = step_site(state, {})
    assert r["duty_cycle"] == duty
    assert r["evade_conjunction"] == state["in_conjunction"]
    assert r["edac_scrub"] == (state["edac_seu_count"] > 0)
    assert not r["auto_repair"]


def test_recovery():
    mem = {}
    assert [
        step_site(BASE | {"bus_temp_k": temp}, mem)["duty_cycle"]
        for temp in (310, 335, 330, 325)
    ] == [1, 0, 0, 1]


def test_debris_with_clear_communications():
    r = step_site(BASE | {"collision_risk_pct": 0.01}, {})
    assert r["evade_conjunction"] and r["duty_cycle"] == 1


def test_solar_loop_fault_and_restart():
    mem = {}
    fault = BASE | {
        "has_active_fault": True,
        "anomaly_code": "coolant_loop",
        "loop_a_kpa": 0,
        "loop_b_kpa": 250,
    }
    result = step_site(fault, mem)
    assert result["coolant_loop"] == 2 and result["duty_cycle"] == 0
    recovered = step_site(BASE, mem)
    assert recovered["coolant_loop"] == 2 and recovered["duty_cycle"] == 1
    assert "coolant_loop" not in step_site(fault | {"loop_b_kpa": 0}, {})


@pytest.mark.parametrize(
    ("a", "b", "current", "expected"),
    [(0, 250, 1, 2), (250, 0, 2, 1), (250, 250, 2, 2), (210, 250, 1, 2)],
)
def test_backup_loop(a, b, current, expected):
    r = step_site(
        BASE
        | {
            "has_active_fault": True,
            "loop_a_kpa": a,
            "loop_b_kpa": b,
            "coolant_loop_cmd": current,
        },
        {},
    )
    assert r["coolant_loop"] == expected and r["duty_cycle"] == 0
    assert not r["auto_repair"] and "vent" not in r


def test_latched():
    r = step_site(BASE | {"sel_latched": True}, {})
    assert r["edac_scrub"] and r["avionics_power_cycle"] and r["duty_cycle"] == 0
    assert not step_site(BASE, {})["avionics_power_cycle"]
