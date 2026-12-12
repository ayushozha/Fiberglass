"""Compare public economic value growth, without treating it as cash income."""

import json
import sqlite3

from company import LEO_COUPLING, SUNLIT, price
from fiberglass import ROOT

AD_ASTRA = "co-36897"
WINDOW = 100


def pace(rows, rival, end):
    samples = [
        (r, r["market"]["public_history"][rival])
        for r in rows
        if rival in r.get("market", {}).get("public_history", {})
    ]
    return compare(samples, end)


def rank_pace(rows, rank, end):
    """Track the position even when a different company takes it."""
    if rank < 1 or not rows:
        return None
    samples = []
    for row in rows:
        history = row.get("market", {}).get("public_history", {})
        if len(history) < rank or len(history) != row.get("teams"):
            continue
        cutoff = sorted(history.values(), key=lambda item: item["value"], reverse=True)[
            rank - 1
        ]
        samples.append((row, cutoff))
    if not samples or samples[-1][0] is not rows[-1]:
        return None
    result = compare(samples, end)
    if result is None:
        return None
    return {"rank": rank, "cutoff": samples[-1][1]["value"], **result}


def compare(samples, end):
    if len(samples) < 2:
        return None
    start, old = samples[0]
    last, current = samples[-1]
    elapsed = last["tick"] - start["tick"]
    remaining = end - last["tick"]
    if elapsed <= 0 or remaining <= 0 or start["epoch"] != last["epoch"]:
        return None
    growth = (current["value"] - old["value"]) / elapsed
    gap = current["value"] - last["nev"]
    return {
        "from": start["tick"],
        "to": last["tick"],
        "gap": round(gap, 2),
        "rival_per_tick": round(growth, 2),
        "our_per_tick": round((last["nev"] - start["nev"]) / elapsed, 2),
        "needed_if_flat": round(gap / remaining, 2),
        "needed_if_pace_holds": round(growth + gap / remaining, 2),
    }


def fleet(sector, blueprint, hours, count):
    # Optimistic gross for added units at fixed rival supply. No replacement costs.
    surplus = max(
        0, blueprint["power_gen_solar_kw"] * SUNLIT - blueprint["base_power_draw_kw"]
    )
    units = surplus * LEO_COUPLING * hours * count / 1000
    return round(units * price(sector, units), 2)


def observed_fleet(samples, count):
    """Hold competitors' supply fixed. Each sampled price includes our first unit."""
    if count < 1 or not samples:
        raise ValueError("Need observations and at least one unit")
    total = 0
    for sample in samples:
        sector = sample["sector"]
        units = sample["dollars"] / sector["clearing_price_usd"]
        total += units * count * price(sector, units * (count - 1))
    return round(total / len(samples), 2)


def catch_up(samples, target, remaining, replacement):
    """Optimistic simultaneous builds, no downtime. Expense each additional unit in full."""
    if remaining <= 0 or replacement <= 0:
        raise ValueError("Need positive time and cost")
    # A larger fleet cannot help once marginal receipts fall below capital cost.
    previous = 0
    count = 1
    while True:
        gross = observed_fleet(samples, count)
        gain = gross - replacement * (count - 1) / remaining
        if gain >= target:
            return {
                "total_units": count,
                "growth": round(gain, 2),
                "new_cost": round(replacement * (count - 1), 2),
            }
        if count > 1 and gain <= previous:
            return None
        previous = gain
        count += 1


def reinvest(samples, remaining, cash, reserve, cost, interval, relative_output=1):
    """Offline upper case. Ignore failures, delays and asset resale value."""
    if min(remaining, cost, interval, relative_output) <= 0 or reserve < 0:
        raise ValueError("Invalid scenario")
    count = 1
    balance = cash
    rate = observed_fleet(samples, 1)
    for tick in range(0, remaining, interval):
        left = remaining - tick
        next_rate = observed_fleet(samples, 1 + count * relative_output)
        if balance - cost >= reserve and (next_rate - rate) * left > cost:
            balance -= cost
            count += 1
            rate = next_rate
        balance += rate * min(interval, left)
    return {"units": count, "cash_gain": round(balance - cash, 2), "end_gross": rate}


if __name__ == "__main__":
    with sqlite3.connect(
        (ROOT / "fiberglass.sqlite3").as_uri() + "?mode=ro", uri=True
    ) as db:
        epoch, tick = db.execute(
            "select epoch,tick from checks order by rowid desc limit 1"
        ).fetchone()
        rows = [
            json.loads(row[0])
            for row in db.execute(
                "select body from checks where epoch=? and tick>=? order by tick",
                (epoch, tick - WINDOW),
            )
        ]

    data = ROOT / "data"

    def read(name):
        return json.loads((data / f"{name}.json").read_text())

    end = read("event")["default_match_ticks"]
    stats = pace(rows, AD_ASTRA, end)
    for rank in (10, 3):
        print("Leaderboard position", json.dumps(rank_pace(rows, rank, end)))
    print("Ad Astra", json.dumps(stats, indent=2))
    observations = data / f"pilot{epoch}-market-observation.jsonl"
    if stats and observations.exists():
        samples = [
            json.loads(line)
            for line in observations.read_text().splitlines()
            if line.strip()
        ]
        if samples:
            prefix = f"pilot{epoch}-"
            kit = read(prefix + "sun-kit")
            before = read(prefix + "deploy")["before"]
            start_cost = kit["before"] - before
            blueprints = read(prefix + "bp")
            pre = read(prefix + "preflight")
            lifter = next(iter(pre["assemblies"].values()))["blueprint_id"]
            multiplier = pre["home_spaceport"]["manufacturing_cost_mult"]
            replacement = start_cost + blueprints[lifter]["import_cost"] * multiplier
            single = read(prefix + "alternatives.result")[-1]["created_id"]
            enhanced = kit["actions"][0]["blueprint_id"]
            lean = (
                replacement
                - (
                    blueprints[enhanced]["import_cost"]
                    - blueprints[single]["import_cost"]
                )
                * multiplier
            )
            print(
                "Samples",
                len(samples),
                "first pilot cost",
                round(start_cost, 2),
                "sampled gross/tick",
                observed_fleet(samples, 1),
            )
            print(
                "Cash gain needed at recent rival pace",
                round(stats["needed_if_pace_holds"] * (end - tick)),
            )
            print(
                "Hypothetical reinvestment with $1M reserve, 100 tick spacing, no failures or delays"
            )
            for design, cost, ratio in [
                ("Sun Plus", replacement, 1),
                ("Single", lean, 1),
                ("Single", lean, 0.8),
                ("Single", lean, 0.6),
            ]:
                result = reinvest(
                    samples,
                    end - tick,
                    rows[-1]["cash"],
                    1_000_000,
                    cost,
                    WINDOW,
                    ratio,
                )
                print(design, "cost", round(cost), "output share", ratio, result)
