"""Offline batch gate. A caller must verify quiet orbit independently before chip work."""

from materials_plan import tonnes
from site_power import step_site


def batch(recipe, module, telem, memory, *, quiet_orbit=False):
    commands = step_site(telem, memory)
    inputs = recipe["inputs"]
    sufficient = all(
        tonnes(telem.get("inv_" + item, 0)) >= tonnes(qty)
        for item, qty in inputs.items()
    )
    if (
        module != recipe["required_module"]
        or not sufficient
        or commands["duty_cycle"] < 1
        or (recipe["vibration_sensitive"] and not quiet_orbit)
    ):
        commands["duty_cycle"] = 0
        return commands
    commands["recipe"] = recipe["id"]
    return commands
