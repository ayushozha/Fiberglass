"""Compare utility receipts around a tariff change, independently of fleet cash."""

import itertools
import sqlite3

from fiberglass import ROOT


def window(db, epoch, start, n, price):
    rows = db.execute(
        """SELECT tick,json_extract(body,'$.data.cash') FROM packets
          WHERE epoch=? AND kind='telemetry_pulse' AND tick BETWEEN ? AND ? ORDER BY tick""",
        (epoch, start - 1, start + n - 1),
    ).fetchall()
    if n <= 0 or [r[0] for r in rows] != list(range(start - 1, start + n)):
        raise ValueError("Window missing or duplicated cash pulses")
    deltas = [round((rows[i + 1][1] - rows[i][1]) * 100) for i in range(n)]
    return {
        "start": start,
        "end": start + n - 1,
        "income": sum(deltas) / 100,
        "paying_ticks": sum(d > 0 for d in deltas),
        "pass_equivalents": sum(deltas) // (price * 100)
        if all(0 <= d < 300000 and d % (price * 100) == 0 for d in deltas)
        else None,
    }


def utility_trial(db, state, limit=100):
    """Bound the preceding period using monotonic cumulative utility snapshots."""
    epoch = state["epoch"]
    change = state["trial_tick"]
    baseline = state["trial_start"]
    rows = db.execute(
        """SELECT tick,json_extract(body,'$.utility') FROM checks
        WHERE epoch=? AND tick<=? AND json_extract(body,'$.utility') IS NOT NULL
        ORDER BY tick""",
        (epoch, change + limit),
    ).fetchall()
    if not rows or rows[-1][0] <= change:
        return None
    end, total = rows[-1]
    n = end - change
    before = [(t, v) for t, v in rows if t < change]
    after = [(t, v) for t, v in rows if t > change]
    values = [v for _, v in before] + [baseline] + [v for _, v in after]
    if any(b < a for a, b in itertools.pairwise(values)):
        return {"status": "utility counter reset"}
    lower = max((v for t, v in before if t <= change - n), default=None)
    upper = min((v for t, v in before if t >= change - n), default=baseline)
    return {
        "dish_price": state["active"]["dish_peering_fee_usd"],
        "start": change + 1,
        "end": end,
        "ticks": n,
        "utility_income": round(total - baseline, 2),
        "previous_utility_range": [
            round(baseline - upper, 2),
            round(baseline - lower, 2),
        ]
        if lower is not None
        else None,
    }


if __name__ == "__main__":
    import json

    state = json.loads((ROOT / "data/tariff.json").read_text())
    with sqlite3.connect(f"file:{ROOT}/fiberglass.sqlite3?mode=ro", uri=True) as db:
        print("All utility fees during dish trial", utility_trial(db, state))
