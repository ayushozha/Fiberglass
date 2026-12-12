"""Read-only agents for the five-minute heartbeat. No game writes."""

import fcntl
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx

from company import delivery_margins, exports, investment, proposals, screen, treasury
from fiberglass import ROOT, TEAM, open_store
from materials_plan import yard_routes
from prospects import funnel, material_replies, signals
from report import pilot_window
from revenue import DATA, STATE


def yard_supply(utilities, orders, cid, tick):
    # Quotes only. Recheck local stock, capacity and cash before commissioning.
    yards = {}
    for u in utilities:
        tariff = u["tariff"]
        fee = tariff.get("shipyard_fee_per_t")
        if not tariff["public_access"] or fee is None or u["company_id"] == cid:
            continue
        node = u["node_id"]
        if node not in yards or fee < yards[node]["fee_per_t"]:
            yards[node] = {"yard": u["assembly_id"], "fee_per_t": fee, "asks": {}}
    for o in orders:
        if (
            o["side"] != "sell"
            or o["node_id"] not in yards
            or o["company_id"] == cid
            or o["expires_tick"] <= tick
            or o["remaining_qty"] <= 0
        ):
            continue
        asks = yards[o["node_id"]]["asks"]
        asks.setdefault(o["commodity"], []).append(
            [o["limit_price"], o["remaining_qty"]]
        )
    return yards


def contracts(rfps, book, deals, cid, tick):
    bids = [
        r
        for r in rfps["rfps"]
        if r["release_tick"] <= tick < r["bid_deadline_tick"] and not r["my_bid"]
    ]
    buyers = [
        o
        for o in book["orders"]
        if o["company_id"] != cid
        and o["side"] == "buy"
        and o["expires_tick"] > tick
        and o["escrowed_cash"] > 0
        and o["remaining_qty"] > 0
    ]
    net = 1 - book["clearing_fee_bps"] / 10000
    return {
        "recent_trades": book.get("recent_trades", []),
        "yard_supply": yard_supply(
            rfps.get("public_utilities", []), book["orders"], cid, tick
        ),
        "tenders": [
            {
                key: r.get(key)
                for key in (
                    "id",
                    "bid_count",
                    "kind",
                    "target_node",
                    "commodity",
                    "quantity",
                    "deadline_tick",
                    "bid_deadline_tick",
                    "payout",
                )
            }
            for r in bids
        ],
        "open_bids": [(r["id"], r["payout"], r["bid_deadline_tick"]) for r in bids],
        "bilateral": proposals(deals["contracts"], cid, tick),
        "consortiums": len(rfps.get("consortiums", [])),
        "bonds_at_ceiling": {r["id"]: round(0.1 * r["payout"], 2) for r in bids},
        "closed": sum(r["bid_deadline_tick"] <= tick for r in rfps["rfps"]),
        "buyers": sorted(
            [
                {
                    "node": o["node_id"],
                    "commodity": o["commodity"],
                    "tonnes": o["remaining_qty"],
                    "net_ceiling": round(
                        min(o["escrowed_cash"], o["limit_price"] * o["remaining_qty"])
                        * net,
                        2,
                    ),
                    "expires": o["expires_tick"],
                }
                for o in buyers
            ],
            key=lambda offer: -offer["net_ceiling"],
        ),
        "orders": len(book["orders"]),
        "contracts": len(deals["contracts"]),
    }


def capacity(profile, catalog):
    risk = next(
        n["collision_risk_pct"] for n in catalog["nodes"] if n["id"] == profile["node"]
    )
    good = [
        r
        for r in profile["results"]
        if r["passed"] == r["cases"] and r["cases"] >= 32 and r["tonnes"] > 0
    ]
    return {
        "best_offline": max(good, key=lambda r: r["tonnes"], default=None),
        "collision_pct": round(risk, 2),
        "launch": False,
    }


def finances(who, board, state, epoch, latest):
    tick = who["tick"]
    if (
        who["name"] != TEAM
        or who["company_id"] != state["company"]
        or epoch != state["epoch"]
        or not who["connected"]
        or max(abs(latest - tick), abs(board["tick"] - tick)) > 2
    ):
        raise ValueError("Identity, epoch or stream mismatch")
    rows = board["leaderboard"]
    me = next(r for r in rows if r["score"]["company_id"] == who["company_id"])
    value = me["score"]["net_economic_value"]
    higher = [
        r["score"]["net_economic_value"] - value
        for r in rows
        if r["score"]["net_economic_value"] > value
    ]
    return {
        "epoch": epoch,
        "tick": tick,
        "rank": me["rank"],
        "teams": len(rows),
        "nev": round(value, 2),
        "debt": me["score"]["credit_debt"],
        "downlink_cost": me["score"]["dsn_downlink_cost"],
        "compute_income": me["score"]["orbital_compute_revenue_usd"],
        "power_income": me["score"]["beamed_power_revenue_usd"],
        "cash": round(who["cash_usd"], 2),
        "utility": me["score"]["utility_revenue"],
        "gap": round(min(higher, default=0), 2),
        "leader_gap": round(max(higher, default=0), 2),
        "stream_lag": tick - latest,
        "peer_utility": {
            r["score"]["company_id"]: r["score"]["utility_revenue"]
            for r in rows
            if r["score"]["utility_revenue"] > 0
        },
    }


def market_evidence(board, listings, remaining, gap):
    # Public completions do not identify the service sold or amount paid.
    scores = [r["score"] for r in board["leaderboard"]]
    leader = max(scores, key=lambda r: r["net_economic_value"])
    asks = {}
    for row in listings:
        kind = row["service_kind"]
        asks[kind] = min(asks.get(kind, row["unit_price"]), row["unit_price"])
    return {
        "leader": leader["company_id"],
        "leader_value": leader["net_economic_value"],
        "leader_asks": {
            row["service_kind"]: row["unit_price"]
            for row in listings
            if row["company_id"] == leader["company_id"]
        },
        "minimum_asks": asks,
        "public_history": {
            r["company_id"]: {
                "value": round(r["net_economic_value"], 2),
                "orbital_assets": round(r["physical_off_earth_assets_value"], 2),
                "rfp_wins": r["rfp_wins"],
                "contracts": r["contracts_completed"],
                "orbit": r["earth_orbit_achieved"],
            }
            for r in scores
            if "physical_off_earth_assets_value" in r
        },
        "completed_by_company": {
            r["company_id"]: r["contracts_completed"]
            for r in scores
            if r["contracts_completed"]
        },
        "required_gain_per_tick_if_leader_flat": round(gap / remaining, 2)
        if remaining > 0
        else None,
    }


def suppliers(db, epoch, since):
    """Overlapping book snapshots and our own receipts may report the same fill."""
    rows = db.execute(
        """
        SELECT trade FROM (
          SELECT fills.value AS trade FROM checks c, json_each(c.body,'$.recent_trades') fills
          WHERE c.epoch=? AND c.tick>=?
          UNION ALL
          SELECT json_extract(body,'$.data') FROM packets
          WHERE epoch=? AND tick>=? AND kind='order_fill'
        ) WHERE json_extract(trade,'$.tick')>=?
    """,
        (epoch, since, epoch, since, since),
    )
    fills = {}
    for (row,) in rows:
        item = json.loads(row)
        fills[item["id"]] = item
    return sorted(fills.values(), key=lambda x: x["tick"], reverse=True)


def record(db, result):
    db.execute(
        "CREATE TABLE IF NOT EXISTS checks(epoch INTEGER,tick INTEGER,body TEXT,PRIMARY KEY(epoch,tick))"
    )
    with db:
        keys = result["epoch"], result["tick"]
        old = db.execute(
            "SELECT body FROM checks WHERE epoch=? AND tick<? ORDER BY tick DESC LIMIT 1",
            keys,
        ).fetchone()
        if old:
            prev = json.loads(old[0])
            if "market" in result and "market" in prev:
                old_counts = prev["market"]["completed_by_company"]
                result["new_completions"] = {
                    cid: n - old_counts.get(cid, 0)
                    for cid, n in result["market"]["completed_by_company"].items()
                    if n > old_counts.get(cid, 0)
                }
            result.update(
                delta=round(result["cash"] - prev["cash"], 2),
                elapsed_ticks=result["tick"] - prev["tick"],
            )
        db.execute(
            "INSERT OR IGNORE INTO checks VALUES(?,?,?)", (*keys, json.dumps(result))
        )
        return json.loads(
            db.execute(
                "SELECT body FROM checks WHERE epoch=? AND tick=?", keys
            ).fetchone()[0]
        )


def trend(db, result, event):
    window = round(300000 / event["tick_ms"])
    prior = db.execute(
        "SELECT json_extract(body,'$.data.cash') FROM packets WHERE epoch=? AND tick=? AND kind='telemetry_pulse'",
        (result["epoch"], result["tick"] - window),
    ).fetchone()
    delta = round(result["cash"] - prior[0], 2) if prior else None
    result.update(
        five_min_change=delta,
        since_start=round(result["cash"] - event["starting_cash"], 2),
    )
    if delta is None or result.get("stream_lag", result.get("writer_lag", 0)) > 12:
        return "verify feed"
    if delta < 0:
        return "inspect loss"
    if result["buyers"] or result["open_bids"] or result["contracts"]:
        return "check fulfillment and margin before committing"
    return "hold earning rate" if delta else "review pricing and competing offers"


def monitor_state(state, epoch, page, seq):
    if (
        page["company_id"] != state["company"]
        or abs(page["stream_latest_seq"] - seq) > 2
    ):
        raise ValueError("Unverified stream")
    return {"company": state["company"], "epoch": epoch}


def run(client, db):
    def fetch(route):
        return client.get("/v1/" + route).raise_for_status().json()

    state = json.loads(STATE.read_text())

    def market():
        offers, orders, deals = map(
            fetch, ["rfps", "market/orderbook", "p2p/contracts"]
        )
        tick = max(x["tick"] for x in (offers, orders, deals))
        return contracts(offers, orders, deals, state["company"], tick), tick, orders

    event = json.loads((DATA / "event.json").read_text())
    snapshot = json.loads((DATA / "recovery.json").read_text())
    if snapshot["company_id"] != state["company"]:
        raise ValueError("Wrong recovery data")
    with ThreadPoolExecutor(5) as pool:
        demand = pool.submit(market)
        catalog = pool.submit(fetch, "catalog")
        feed = pool.submit(fetch, "comms")
        listings = pool.submit(fetch, "p2p/listings")
        board = pool.submit(fetch, "leaderboard")
        who = fetch("company/whoami")
        epoch, latest, seq = db.execute(
            "SELECT epoch,tick,seq FROM packets WHERE kind='telemetry_pulse' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        # Restrict live manufacturing evidence to the current stream epoch.
        catalog_file = DATA / f"pilot{epoch}-bp.json"
        if catalog_file.exists():
            snapshot["blueprints"].update(json.loads(catalog_file.read_text()))
        context = state
        if epoch != state["epoch"]:
            context = monitor_state(state, epoch, who, seq)
        result = finances(who, board.result(), context, epoch, latest)
        opportunities, tick, book = demand.result()
        if abs(tick - result["tick"]) > 3:
            raise ValueError("Stale market")
        cat = catalog.result()
        for bp in snapshot["blueprints"].values():
            if bp.get("modules", []).count("solar_power_transmitter") == 2:
                result["twin_supply"] = yard_routes(
                    bp, cat["recipes"], book, state["company"]
                )
                break
        deployment = DATA / f"pilot{epoch}-deploy.result.json"
        if deployment.exists():
            receipt = json.loads(deployment.read_text())[0]
            if receipt.get("ok"):
                pilot = pilot_window(
                    db,
                    epoch,
                    receipt["tick"] - 1,
                    receipt["created_id"],
                    through=result["tick"],
                )
                result["solar_pilot"] = pilot
                if pilot.get("ticks") and pilot["status"] in (
                    "monitoring",
                    "passed",
                    "below target",
                ):
                    snapshot["observed_enhanced_rate"] = (
                        pilot["revenue"] / pilot["ticks"]
                    )
        result["delivery_margins"] = delivery_margins(
            opportunities["buyers"], cat, snapshot
        )
        offers = listings.result()
        if max(abs(v["tick"] - result["tick"]) for v in (cat, offers)) > 3:
            raise ValueError("Stale commercial data")
        result["offer_types"] = dict(
            Counter(item["service_kind"] for item in offers["listings"])
        )
        result["material_replies"] = material_replies(db, epoch, state["company"])
        result["sales"] = signals(feed.result(), offers, state["company"])
        result["service_listings"] = len(offers["listings"])
        result["market"] = market_evidence(
            board.result(),
            offers["listings"],
            event["default_match_ticks"] - result["tick"],
            result["leader_gap"],
        )
        # Reference costs only. Never restore inventory or order authority after a reset.
        result["reference_at_normal_flux"] = exports(
            cat, snapshot, event, flux=1, utilization=1
        )
        result["half_compute_reference"] = next(
            (
                x["gross_per_tick"]
                for x in exports(cat, snapshot, event, flux=1)
                if x["design"] == "compute"
            ),
            None,
        )
        flight = pool.submit(
            capacity, json.loads((DATA / "benchmark.json").read_text()), cat
        )
        if epoch != state["epoch"]:
            result.update(opportunities | flight.result())
            result["decision"] = "review only, prior epoch tariff unverified"
            result["previous_epoch"] = state["epoch"]
            trend(db, result, event)
            stored = record(db, result)
            stored["recent_requests"] = funnel(db, epoch, result["tick"])
            return stored
        projects = pool.submit(exports, cat, snapshot, event)
        lots = DATA / "cost_basis.json"
        stock, costs = treasury(
            snapshot, json.loads(lots.read_text()) if lots.exists() else [], tick
        )
        result.update(opportunities | flight.result())
        result["stock_backed"] = screen(result["buyers"], stock, costs, tick)
        result["exports"] = projects.result()
        result["trial_income"] = round(
            result["utility"] - state.get("trial_start", result["utility"]), 2
        )
        result["trial_ticks"] = result["tick"] - state["last"]
        result["control_income"] = state.get("control_income")
        result["investment_candidates"] = investment(
            result["exports"], event, tick, result["cash"]
        )
    result["decision"] = trend(db, result, event)
    stored = record(db, result)
    stored["recent_requests"] = funnel(db, epoch, result["tick"])
    return stored


if __name__ == "__main__":
    os.umask(0o077)
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
        transport=httpx.HTTPTransport(retries=2),
        timeout=10,
    ) as client:
        store = open_store(ROOT / "fiberglass.sqlite3")
        if "--watch" not in sys.argv:
            print(json.dumps(run(client, store)))
        else:
            lock = (DATA / "monitor.lock").open("a")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while not (ROOT / "STOP_MONITOR").exists():
                try:
                    r = run(client, store)
                    print(
                        r["tick"],
                        r["rank"],
                        r["cash"],
                        r["decision"],
                        len(r["recent_requests"]),
                        "material DMs",
                        len(r.get("material_replies", [])),
                        flush=True,
                    )
                except (httpx.HTTPError, ValueError, KeyError, StopIteration) as err:
                    print("scan skipped", type(err).__name__, flush=True)
                time.sleep(30)
