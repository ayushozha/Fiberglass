"""Fiberglass Sun Guard 3 for Space Race game sites."""


def step_site(telem, mem):
    temperature = telem["bus_temp_k"]
    if temperature >= 335.0:
        mem["cooling"] = True
    if temperature <= 325.0:
        mem["cooling"] = False
    generation = telem["solar_gen_kw"] + telem["nuclear_gen_kw"]
    fraction = generation / max(1.0, telem["full_duty_draw_kw"])
    duty = min(1.0, max(0.0, fraction))
    if mem.get("cooling", False) or telem["has_active_fault"] or telem["in_transit"]:
        duty = 0.0
    if telem["in_conjunction"] or telem.get("sel_latched", False):
        duty = 0.0
    commands = {
        "duty_cycle": duty,
        "evade_conjunction": telem["in_conjunction"] or telem["collision_risk_pct"] > 0,
        "edac_scrub": telem["edac_seu_count"] > 0 or telem.get("sel_latched", False),
        "avionics_power_cycle": telem.get("sel_latched", False),
        "auto_repair": False,
    }
    a = telem.get("loop_a_kpa", 0)
    b = telem.get("loop_b_kpa", 0)
    if a > 0 or b > 0:
        if a != b:
            mem["loop"] = 2 if b > a else 1
        commands["coolant_loop"] = mem.get("loop", telem.get("coolant_loop_cmd", 1))
    return commands
