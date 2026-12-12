"""Read-only fleet cash sensitivity, using consecutive Space Race receipts."""

import json
import math
import sqlite3

from fiberglass import ROOT
from pace import WINDOW
from report import recovery_pace

DATA = ROOT / "data"
# Stress assumptions, not estimates of hazard probabilities.
SCENARIOS = (("flat", 1, 0), ("moderate", 0.75, 0.00025), ("severe", 0.5, 0.0005))


def payback(rate, gap, remaining, wear):
    """First tick with cumulative cash strictly above the gap, no salvage credit."""
    if gap < 0:
        return 0
    if rate <= 0 or remaining <= 0:
        return None
    if not 0 <= wear < 1:
        raise ValueError("Invalid decay rate")
    if wear == 0:
        ticks = math.floor(gap / rate) + 1
    elif gap * wear >= rate:
        return None
    else:
        ticks = math.floor(math.log1p(-gap * wear / rate) / math.log1p(-wear)) + 1
    return ticks if ticks <= remaining else None


def stress(recent, earlier_fleet, investment):
    if not recent or "net_per_tick" not in recent:
        return None
    ticks = recent["ticks"]
    # Retain costs but do not extrapolate one-off positive cash flows.
    fleet = (recent["power"] + recent["compute"] + min(0, recent["other_net"])) / ticks
    incremental = (recent["power"] + recent["compute"]) / ticks - earlier_fleet
    gap = -recent["net_vs_start"]
    return {
        "sample_end_tick": recent["tick"],
        "sample_ticks": ticks,
        "fleet_per_tick": round(fleet, 2),
        "estimated_added_per_tick": round(incremental, 2),
        "company_ticks_to_profit": {
            name: payback(fleet * retention, gap, recent["ticks_left"], wear)
            for name, retention, wear in SCENARIOS
        },
        "pilot_ticks_to_repay_from_launch": {
            name: payback(
                incremental * retention, investment, recent["ticks_left"] + ticks, wear
            )
            for name, retention, wear in SCENARIOS
        },
    }


def evaluate(db, epoch, event, start, investment):
    latest = db.execute(
        "SELECT max(tick) FROM packets WHERE epoch=? AND kind='telemetry_pulse'",
        (epoch,),
    ).fetchone()[0]
    if latest is None or latest <= start:
        return None
    prior = recovery_pace(db, epoch, event, WINDOW, through=start)
    if not prior or prior["tick"] != start or "ticks" not in prior:
        return None
    earlier = (prior["power"] + prior["compute"]) / WINDOW
    recent = recovery_pace(
        db, epoch, event, min(WINDOW, latest - start), through=start + WINDOW
    )
    return stress(recent, earlier, investment)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("investment", type=float)
    parser.add_argument(
        "--deployment", choices=("commerce", "yard", "commerce2"), default="commerce"
    )
    args = parser.parse_args()
    with sqlite3.connect(f"file:{ROOT}/fiberglass.sqlite3?mode=ro", uri=True) as db:
        epoch = db.execute(
            "select epoch from packets where kind='telemetry_pulse' order by rowid desc limit 1"
        ).fetchone()[0]
        receipt = json.loads(
            (DATA / f"scale{epoch}-{args.deployment}deploy.result.json").read_text()
        )[0]
        if receipt["ok"]:
            print(
                json.dumps(
                    evaluate(
                        db,
                        epoch,
                        json.loads((DATA / "event.json").read_text()),
                        receipt["tick"],
                        args.investment,
                    ),
                    indent=2,
                )
            )
