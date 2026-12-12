import pytest

from materials_plan import CHIPS, PRODUCT, plan
from production import batch
from test_materials_plan import RECIPES, TWIN
from test_site_power import BASE


@pytest.mark.parametrize(
    "change",
    [
        {"inv_rare_earths": 1.59},
        {"solar_gen_kw": 20},
        {"bus_temp_k": 350},
        {"has_active_fault": True},
        {"in_transit": True},
    ],
)
def test_unready(change):
    cmd = batch(RECIPES[1], "processor", BASE | {"inv_rare_earths": 1.6} | change, {})
    assert cmd["duty_cycle"] == 0 and "recipe" not in cmd


def test_chip_conditions():
    t = BASE | {"inv_refined_rare": 0.35, "inv_silicon": 0.9}
    assert "recipe" not in batch(RECIPES[0], "shipyard_core", t, {})
    assert "recipe" not in batch(RECIPES[0], "processor", t, {}, quiet_orbit=True)


def test_nominal_chips_and_rare():
    stock = {"rare_earths": 6.4, "silicon": 1.8}
    for step in plan(TWIN, RECIPES)["steps"]:
        r = next(r for r in RECIPES if r["id"] == step["recipe"])
        for _ in range(step["batches"]):
            t = BASE | {"inv_" + k: v for k, v in stock.items()}
            assert (
                batch(r, step["module"], t, {}, quiet_orbit=True)["recipe"] == r["id"]
            )
            for k, v in r["inputs"].items():
                stock[k] -= v
            for k, v in r["outputs"].items():
                stock[k] = stock.get(k, 0) + v
    assert stock[CHIPS] == pytest.approx(1.1)
    assert stock[PRODUCT] == pytest.approx(1.22)
