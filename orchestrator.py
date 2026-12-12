"""Local durable Space Race workers. Only the tariff writer can place actions."""

import itertools

INTERVAL = 12
STALL = 180
TRIAL = 100
FLOOR = 29


def pace(db, epoch, tick, rate):
    # Non-overlapping windows, only same-epoch cash increments consistent with passes.
    rows = db.execute(
        "SELECT tick,json_extract(body,'$.data.cash') FROM packets WHERE epoch=? AND kind='telemetry_pulse' AND tick BETWEEN ? AND ? ORDER BY tick",
        (epoch, tick - 2 * TRIAL, tick),
    ).fetchall()
    if len(rows) != 2 * TRIAL + 1:
        return None
    for (a, x), (b, y) in itertools.pairwise(rows):
        if (
            b != a + 1
            or y < x
            or round((y - x) * 100) % (100 * rate)
            or y - x >= 100 * rate
        ):
            return None
    return round(rows[TRIAL][1] - rows[0][1], 2), round(rows[-1][1] - rows[TRIAL][1], 2)


def pricing(s, tick, earned, windows=None):
    if earned > s.get("utility", 0):
        s["sale_tick"] = tick
    s.setdefault("sale_tick", tick)
    if s.get("pending") or s.get("step") != 3 or earned <= s["start_revenue"]:
        return None
    rate = s["active"]["dish_peering_fee_usd"]
    if (
        rate == 30
        and not s.get("tested")
        and windows
        and windows[0] > 0
        and windows[1] <= 0.75 * windows[0]
    ):
        s.update(
            control_income=windows[1], trial_start=earned, previous_income=windows[0]
        )
        return FLOOR
    if (
        rate == FLOOR
        and "trial_start" in s
        and tick - s["last"] >= TRIAL
        and "trial_income" not in s
    ):
        s["trial_income"] = earned - s["trial_start"]
        if s["trial_income"] * TRIAL <= s["control_income"] * (tick - s["last"]):
            return 30
    if rate == 30 and not s.get("tested") and tick - s["sale_tick"] >= STALL:
        return FLOOR
    if rate == FLOOR and tick - s["last"] >= TRIAL and tick - s["sale_tick"] >= TRIAL:
        return 30


def run(db, client, s):
    from opportunities import run as scan

    if db.execute("SELECT 1 FROM sqlite_master WHERE name='checks'").fetchone():
        prev = db.execute(
            "SELECT max(tick) FROM checks WHERE epoch=?", (s["epoch"],)
        ).fetchone()[0]
        if prev is not None and s["tick"] - prev < INTERVAL:
            return
    r = scan(client, db)
    demand = r["open_bids"] or r["buyers"] or r["contracts"]
    print(
        "round",
        r["tick"],
        "review demand" if demand else "collect tariff",
        r["gap"],
        flush=True,
    )
