"""Summarize local results without reading secrets or making network calls."""

import json
import sqlite3
from pathlib import Path

from prospects import material_replies
from revenue import STATE
from sales import OUR, verified


def sales_report(db, folder, state):
    epoch = state["epoch"]
    snapshot = folder / f"epoch{epoch}-pad.json"
    if snapshot.exists():
        pad = json.loads(snapshot.read_text())
        if (
            verified(pad)
            and pad["tick"] <= state["tick"]
            and (not state.get("active") or pad["tick"] > state.get("verified", -1))
        ):
            state.update(active=pad["pad"], verified=pad["tick"])
    messages = [json.loads(p.read_text()) for p in folder.glob(f"sale-{epoch}-*.json")]
    sent = [item for item in messages if item["confirmed"]]
    public = sum(item["to"] == "public" for item in sent)
    incoming = db.execute(
        """SELECT count(*) FROM packets WHERE epoch=? AND kind='dm_received'
        AND json_extract(body,'$.data.recipient_id')=?
        AND json_extract(body,'$.data.sender_id')<>?""",
        (epoch, OUR, OUR),
    ).fetchone()[0]
    return f"Sales | Notices {public} | Private replies {len(sent) - public} | Pending {len(messages) - len(sent)} | All incoming DMs this epoch {incoming}"


def summary(state):
    pad = state.get("active")
    status = "No verified tariff"
    if pad:
        status = f"Last verified rates: ${pad['launch_fee_usd']:,} per launch, ${pad['dish_peering_fee_usd']} per pass at tick {state['verified']}"
    return f"""Fiberglass | simulated USD | epoch {state["epoch"]} | tick {state["tick"]}
{status}
Cash ${state["cash"]:,.2f} | Change since experiment ${state["cash"] - state["baseline"]:,.2f}
Utility revenue since experiment ${state["utility"] - state["start_revenue"]:,.2f}
Net economic value ${state["nev"]:,.2f} | Rank {state["rank"]} | Decision {state["decision"]}"""


def solar_now(db, epoch, folder, window=12):
    """Show current deployment health separately from historical pilot windows."""
    assets = set()
    for path in folder.glob(f"*{epoch}-*deploy.result.json"):
        if path.name in (
            f"pilot{epoch}-deploy.result.json",
            f"scale{epoch}-deploy.result.json",
            f"scale{epoch}-worksdeploy.result.json",
            f"scale{epoch}-commercedeploy.result.json",
            f"scale{epoch}-yarddeploy.result.json",
            f"scale{epoch}-commerce2deploy.result.json",
        ):
            assets.update(
                r["created_id"] for r in json.loads(path.read_text()) if r.get("ok")
            )
    if not assets:
        return None
    rows = db.execute(
        "SELECT tick,body FROM packets WHERE epoch=? AND kind='telemetry_pulse' ORDER BY tick DESC LIMIT ?",
        (epoch, window + 1),
    ).fetchall()
    if not rows:
        return {"status": "missing telemetry"}
    tick, body = rows[0]
    pulse = json.loads(body)["data"]
    sites = {
        a["assembly_id"]: a for a in pulse["assemblies"] if a["assembly_id"] in assets
    }
    result = {
        "tick": tick,
        "health": {k: v["health"] for k, v in sites.items()},
        "faults": sorted(k for k, v in sites.items() if v["has_fault"]),
        "missing": sorted(assets - sites.keys()),
    }
    if len(rows) != window + 1 or any(t != tick - i for i, (t, _) in enumerate(rows)):
        return result | {"status": "incomplete telemetry"}
    gross = (
        pulse["beamed_power_revenue_usd"]
        - json.loads(rows[-1][1])["data"]["beamed_power_revenue_usd"]
    )
    return result | {
        "ticks": window,
        "gross": round(gross, 2),
        "status": "stalled"
        if gross == 0
        else "earning"
        if gross > 0
        else "counter reset",
    }


def recovery_pace(db, epoch, event, window=100, *, through=None):
    """Compare company cash after debt with the match baseline and recent receipts."""
    rows = db.execute(
        "SELECT tick,body FROM packets WHERE epoch=? AND kind='telemetry_pulse' AND tick<=? ORDER BY tick DESC LIMIT ?",
        (
            epoch,
            event["default_match_ticks"] if through is None else through,
            window + 1,
        ),
    ).fetchall()
    if not rows:
        return None
    tick, body = rows[0]
    now = json.loads(body)["data"]
    left = max(0, event["default_match_ticks"] - tick)
    cash = now["cash"] - now["credit_debt"]
    gap = event["starting_cash"] - cash
    result = {
        "tick": tick,
        "net_vs_start": round(-gap, 2),
        "ticks_left": left,
        "needed_per_tick": round(max(gap, 0) / left, 2) if left else None,
    }
    if len(rows) != window + 1 or any(t != tick - i for i, (t, _) in enumerate(rows)):
        return result | {"status": "incomplete telemetry"}
    old = json.loads(rows[-1][1])["data"]
    delta = cash - (old["cash"] - old["credit_debt"])
    power = now["beamed_power_revenue_usd"] - old["beamed_power_revenue_usd"]
    compute = now["orbital_compute_revenue_usd"] - old["orbital_compute_revenue_usd"]
    if min(power, compute) < 0:
        return result | {"status": "counter reset"}
    return result | {
        "ticks": window,
        "power": round(power, 2),
        "compute": round(compute, 2),
        "other_net": round(delta - power - compute, 2),
        "net_per_tick": round(delta / window, 2),
    }


def pilot_window(
    db,
    epoch,
    start,
    asset,
    window=100,
    *,
    through=None,
    counter="beamed_power_revenue_usd",
    target=87000,
):
    """Measure first 100 earning opportunities from the pre-deployment pulse."""
    rows = db.execute(
        "SELECT tick,body FROM packets WHERE epoch=? AND kind='telemetry_pulse' AND tick BETWEEN ? AND ? ORDER BY tick",
        (
            epoch,
            start,
            min(start + window, through) if through is not None else start + window,
        ),
    ).fetchall()
    if not rows or [t for t, _ in rows] != list(range(start, start + len(rows))):
        return {"status": "incomplete telemetry"}
    pulses = [json.loads(body)["data"] for _, body in rows]
    revenue = round(
        pulses[-1][counter] - pulses[0][counter],
        2,
    )
    health = [
        next((a["health"] for a in p["assemblies"] if a["assembly_id"] == asset), None)
        for p in pulses[1:]
    ]
    status = "monitoring"
    if revenue < 0:
        return {"status": "counter reset"}
    if None in health:
        status = "asset unverified"
    elif any(h <= 0.05 for h in health):
        status = "lost"
    elif len(health) == window:
        status = (
            "window complete"
            if target is None
            else ("passed" if revenue >= target else "below target")
        )
    return {
        "status": status,
        "ticks": len(health),
        "revenue": revenue,
        "health": health[-1] if health else None,
    }


def matched_power(db, epoch, prices, start, end):
    """Match actual tick receipts to same-tick market prices, never interpolate gaps."""
    by_tick = {
        x["tick"]: x for x in prices if start < x["tick"] <= end and x["price"] > 0
    }
    cash = dict(
        db.execute(
            "SELECT tick,json_extract(body,'$.data.beamed_power_revenue_usd') FROM packets WHERE epoch=? AND kind='telemetry_pulse' AND tick BETWEEN ? AND ?",
            (epoch, start, end),
        )
    )
    rows = [
        (row["flux"], (cash[t] - cash[t - 1]) / row["price"])
        for t, row in by_tick.items()
        if t in cash and t - 1 in cash
    ]
    return {
        label: {"samples": len(values), "mean_mwh": round(sum(values) / len(values), 5)}
        for label, values in (
            ("zero_flux", [v for f, v in rows if f == 0]),
            ("positive_flux", [v for f, v in rows if f > 0]),
        )
        if values
    }


def price_window(db, epoch, tag, start, results):
    observations = STATE.parent / f"{tag}-prices.jsonl"
    if not observations.exists():
        return {}
    prices = [
        json.loads(line)
        for line in observations.read_text().splitlines(keepends=True)
        if line.endswith("\n")
    ]
    return matched_power(db, epoch, prices, start, start + results.get("ticks", 0))


def incremental_power(first, both, combined):
    """Estimate incremental output assuming the first satellite retained its mean yield."""

    def average(groups):
        return sum(v["mean_mwh"] * v["samples"] for v in groups.values()) / sum(
            v["samples"] for v in groups.values()
        )

    fleet = average(both)
    if fleet <= 0:
        return None
    extra = fleet - average(first)
    return {
        "mwh_per_tick": round(extra, 4),
        "usd_per_tick": round(
            combined["revenue"] / combined["ticks"] * extra / fleet, 2
        ),
        "paired_price_samples": sum(v["samples"] for v in both.values()),
    }


if __name__ == "__main__":
    s = json.loads(STATE.read_text())

    path = Path(__file__).with_name("fiberglass.sqlite3")
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        latest = (
            db.execute(
                "SELECT body FROM checks ORDER BY rowid DESC LIMIT 1",
            ).fetchone()
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='checks'").fetchone()
            else None
        )
        if latest:
            r = json.loads(latest[0])
            if r.get("previous_epoch") == s["epoch"] and r["epoch"] != s["epoch"]:
                s.update(epoch=r["epoch"], tick=r["tick"], active=None)
            if r["epoch"] == s["epoch"] and r["tick"] >= s["tick"] and "nev" in r:
                s.update({k: r[k] for k in ("tick", "rank", "cash", "nev", "utility")})
                s["decision"] = (
                    "review only" if path.with_name("STOP").exists() else r["decision"]
                )
        sales = sales_report(db, STATE.parent, s)
        print(summary(s))
        print(sales)
        print("Material DMs for review", material_replies(db, s["epoch"], OUR)[:5])
        print(
            "Cash recovery",
            recovery_pace(
                db, s["epoch"], json.loads((STATE.parent / "event.json").read_text())
            ),
        )
        current = solar_now(db, s["epoch"], STATE.parent)
        if current:
            print("Solar fleet", current)
        commerce = STATE.parent / f"scale{s['epoch']}-commercedeploy.result.json"
        if commerce.exists():
            first = json.loads(commerce.read_text())[0]
            if first.get("ok"):
                print(
                    "Compute since deployment (first 100 ticks)",
                    pilot_window(
                        db,
                        s["epoch"],
                        first["tick"],
                        first["created_id"],
                        counter="orbital_compute_revenue_usd",
                        target=None,
                    ),
                )
        deployment = STATE.parent / f"pilot{s['epoch']}-deploy.result.json"
        if deployment.exists():
            receipt = json.loads(deployment.read_text())[0]
            if receipt.get("ok"):
                start = receipt["tick"] - 1
                results = pilot_window(db, s["epoch"], start, receipt["created_id"])
                print("First pilot window", results)
                baseline = price_window(db, s["epoch"], "sun", start, results)
                if baseline:
                    print("Observed energy per tick", baseline)
                second = STATE.parent / f"scale{s['epoch']}-deploy.result.json"
                if second.exists():
                    lite = json.loads(second.read_text())[0]
                    if lite.get("ok"):
                        since = lite["tick"] - 1
                        combined = pilot_window(
                            db, s["epoch"], since, lite["created_id"]
                        )
                        if combined["status"] in ("passed", "below target"):
                            combined["status"] = "window complete"
                        print("First combined window", combined)
                        both = price_window(db, s["epoch"], "lite", since, combined)
                        if baseline and both and combined.get("ticks"):
                            print(
                                "Estimated Lite contribution",
                                incremental_power(baseline, both, combined),
                            )
        for seq, tick, body in db.execute(
            "SELECT seq,tick,body FROM packets WHERE epoch=? AND kind='action_receipt' ORDER BY seq DESC LIMIT 5",
            (s["epoch"],),
        ):
            data = json.loads(body)["data"]
            print(
                "Receipt",
                seq,
                "tick",
                tick,
                "ok",
                data["ok"],
                "asset",
                data.get("created_id"),
            )
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='checks'").fetchone():
            result = db.execute(
                "SELECT tick,body FROM checks WHERE epoch=? ORDER BY tick DESC LIMIT 1",
                (s["epoch"],),
            ).fetchone()
            if result:
                latest = json.loads(result[1])
                market = latest.get("market", {})
                history = market.pop("public_history", {})
                if history:
                    market["top_four"] = dict(
                        sorted(
                            history.items(),
                            key=lambda pair: pair[1]["value"],
                            reverse=True,
                        )[:4]
                    )
                print(
                    "Last full round",
                    result[0],
                    json.dumps(latest, indent=2),
                )
