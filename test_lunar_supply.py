from lunar_supply import MILL, ORE, PRODUCT, production_run, screen


def test_whole_batches_for_physical_order():
    r = {"outputs": {PRODUCT: 0.48}, "inputs": {ORE: 1.6}}
    assert production_run(r, PRODUCT, 8) == {"batches": 17, "inputs_t": {ORE: 27.2}}


def test_assays_and_current_sun_are_independent():
    modules = [{"kind": m, "mass_t": 1} for m in set(MILL)]
    for m in modules:
        if m["kind"] == "processor":
            m["power_draw_kw"] = 80
        if m["kind"] == "solar_array":
            m["power_gen_kw"] = 100
        if m["kind"] == MILL[0]:
            m["slot_capacity"] = 6
    cat = {
        "modules": modules,
        "recipes": [{"outputs": {PRODUCT: 1}, "energy_multiplier": 1.5}],
        "spot_prices_by_hub": {"port": {"lox": 1}},
        "nodes": [
            {"id": i, "body_id": "moon", "kind": "surface", "flux": f}
            for i, f in [("sun", 0.6), ("dark", 0.05)]
        ],
    }
    result = screen(
        cat,
        {"id": "port", "manufacturing_cost_mult": 1},
        {"cargo_capacity_t": 13.5, "stages": [], "import_cost": 200},
        {"dark": {ORE: 0.12}},
    )
    assert result["slots_free"] == 0
    assert result["lunar_sites"] == {
        "sun": {"ore_assay": None, "full_draw_now": True},
        "dark": {"ore_assay": 0.12, "full_draw_now": False},
    }
