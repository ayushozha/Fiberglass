"""Read the game ledger for a single reversible Orbit Commerce peering trial."""

import json

WINDOW = 20
PRICE = 29
MIN_RATIO = 0.95


def tariff(asset, public):
    return {
        "kind": "set_utility_tariff",
        "assembly_id": asset,
        "tariff": {
            "public_access": public,
            "depot_price_per_t": {},
            "relay_price_per_cmd": PRICE if public else None,
        },
    }


def measure(db, epoch, end):
    rows = db.execute(
        "SELECT tick,body FROM packets WHERE epoch=? AND kind='telemetry_pulse' AND tick BETWEEN ? AND ? ORDER BY tick",
        (epoch, end - WINDOW, end),
    ).fetchall()
    if [t for t, _ in rows] != list(range(end - WINDOW, end + 1)):
        return None

    def amount(row):
        return json.loads(row[1])["data"]["orbital_compute_revenue_usd"]

    return (amount(rows[-1]) - amount(rows[0])) / WINDOW


def rollback(baseline, current, healthy):
    return (
        not healthy
        or current is None
        or baseline <= 0
        or current < baseline * MIN_RATIO
    )


def first_breach(db, epoch, start, end):
    """Catch a missed decline even if prices recovered by the next check."""
    baseline = measure(db, epoch, start - 1)
    if baseline is None:
        raise ValueError("Missing pre-trial baseline")
    for tick in range(start + WINDOW, end + 1):
        current = measure(db, epoch, tick)
        if rollback(baseline, current, True):
            return tick, current
    return None
