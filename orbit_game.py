"""Fiberglass Space Race starter simulator policy. Offline only."""


def step(telem, mem):
    second = telem["stage_idx"] > 0
    empty = telem["stage_fuel_t"] <= 0
    altitude = telem["alt_m"]
    if second:
        # Keep the game vehicle near the middle of the insertion band.
        target = (300000 - altitude) / 150
        angle = max(-48, min(48, (target - telem["v_radial_ms"]) * 0.12 + 18))
    else:
        angle = max(26, 90 - max(0, telem["t"] - 18) * 0.33)
    done = telem["v_tangential_ms"] >= 7800 or (second and empty)
    return {
        "pitch_deg": angle,
        "throttle": 0.0 if done else 1.0,
        "stage_sep": not second and empty,
        "fairing_jettison": altitude > 115000,
    }
