"""Fiberglass's only game writer. No purchases, debt, flights or paid inference."""

import fcntl
import itertools
import json
import os
import time

import httpx

import orchestrator
from fiberglass import ROOT, TEAM, open_store, read

DATA = ROOT / "data"
STOP = ROOT / "STOP"
STATE = DATA / "tariff.json"
RATES = (40, 35, 30)
DISCOUNT = 24
WINDOW = 100
POLL_SECONDS = 15
MIN_CLEAN = 32
ACTION = "set_earth_pad_tariff"


def tariff(port, rate):
    if rate not in (*RATES, orchestrator.FLOOR, DISCOUNT):
        raise ValueError("Rate outside experiment")
    return {
        "kind": ACTION,
        "spaceport_id": port,
        "public_access": True,
        "launch_fee_usd": 100 * max(rate, min(RATES)),
        "dish_peering_fee_usd": rate,
    }


def decide(state, tick, cash, earned):
    if cash < state["peak"] - 0.01 or earned < state["start_revenue"]:
        return "halt"
    if state.get("pending"):
        return "verify"
    if earned > state["start_revenue"]:
        return "hold"
    if state["step"] < len(RATES) and tick - state["last"] >= WINDOW:
        return "set"
    return "wait"


def write(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE)


def settled(db, epoch, after, pad_id):
    rows = db.execute(
        "SELECT body FROM packets WHERE epoch=? AND tick>? AND kind='action_receipt'",
        (epoch, after),
    ).fetchall()
    if len(rows) != 1:
        return False
    data = json.loads(rows[0][0])["data"]
    return data.get("created_id") == pad_id and data["ok"] is True


def cash_declined(history):
    return any(
        e == prev and c < old - 0.01
        for (e, _, c), (prev, _, old) in itertools.pairwise(history)
    )


def approved(action, company, epoch, tick):
    # A decision record must be reviewed locally and match this exact proposal.
    ballot = DATA / "approved_action.json"
    if not ballot.exists():
        return False
    d = json.loads(ballot.read_text())
    return (
        d.get("votes") == {"Codex": "YES", "Fable 5.2": "YES", "Gemini Carbon": "YES"}
        and d.get("company") == company
        and d.get("epoch") == epoch
        and d.get("action") == action
        and d["tick"] <= tick <= d["valid_until"]
        and d["valid_until"] - d["tick"] <= 12
    )


def stalled(db, epoch, tick, earned):
    old = db.execute(
        "SELECT tick,json_extract(body,'$.utility') FROM checks WHERE epoch=? AND tick<=? ORDER BY tick DESC LIMIT 1",
        (epoch, tick - WINDOW),
    ).fetchone()
    return bool(old and old[1] == earned and old[0] >= tick - 2 * WINDOW)


def cycle(client, db, identity, *, discount=False):
    who = read(client, "whoami")
    cid = who["company_id"]
    if (
        who["name"] != TEAM
        or cid != identity["company_id"]
        or who["home_spaceport_id"] != identity["home_spaceport_id"]
    ):
        raise SystemExit("Company mismatch")
    tick = who["tick"]
    board = client.get("/v1/leaderboard").raise_for_status().json()
    row = next(r for r in board["leaderboard"] if r["score"]["company_id"] == cid)
    earned = row["score"]["utility_revenue"]
    cash = round(who["cash_usd"], 2)
    history = db.execute(
        "SELECT epoch,tick,json_extract(body,'$.data.cash') FROM packets WHERE kind='telemetry_pulse' ORDER BY rowid DESC LIMIT ?",
        (MIN_CLEAN,),
    ).fetchall()
    epoch, latest, _ = history[0]
    if abs(latest - tick) > 2 or abs(board["tick"] - tick) > 2 or not who["connected"]:
        print("Paused for fresh inputs", flush=True)
        return
    if not STATE.exists():
        if len(history) < MIN_CLEAN or any(
            e != epoch or t != latest - i or abs(c - cash) > 0.01
            for i, (e, t, c) in enumerate(history)
        ):
            raise SystemExit("Need stable cash and continuous stream")
        write(
            {
                "company": cid,
                "epoch": epoch,
                "step": 0,
                "peak": cash,
                "baseline": cash,
                "start_revenue": earned,
                "last": tick - WINDOW,
            }
        )
    s = json.loads(STATE.read_text())
    if (
        s["company"] != cid
        or s["epoch"] != epoch
        or tick < s.get("tick", 0)
        or s.get("decision") == "halt"
    ):
        raise SystemExit("Stopped: state changed or prior halt")
    decision = decide(s, tick, cash, earned)
    if cash_declined(history):
        decision = "halt"
    windows = None
    if (
        decision == "hold"
        and not s.get("tested")
        and tick - s["last"] >= 2 * orchestrator.TRIAL
    ):
        windows = orchestrator.pace(
            db, epoch, min(tick, latest), s["active"]["dish_peering_fee_usd"]
        )
    trial = orchestrator.pricing(s, tick, earned, windows)
    if discount and decision == "hold":
        if (
            s.get("discount_sent")
            or s["active"]["dish_peering_fee_usd"] != orchestrator.FLOOR
            or not (ROOT / "STOP_SALES").exists()
            or not stalled(db, epoch, tick, earned)
        ):
            raise SystemExit("Discount preconditions failed")
        trial = DISCOUNT
    if decision == "hold" and trial is not None:
        decision = "set"
    s.update(
        tick=tick,
        cash=cash,
        peak=max(cash, s["peak"]),
        utility=earned,
        rank=row["rank"],
        nev=who["net_economic_value"],
        decision=decision,
    )
    write(s)
    print(tick, cash, earned, decision, flush=True)
    if decision == "halt":
        raise SystemExit("Cash or revenue decreased")
    if decision == "set" and not STOP.exists():
        action = tariff(who["home_spaceport_id"], trial or RATES[s["step"]])
        if not approved(action, cid, epoch, tick):
            raise SystemExit("No fresh unanimous approval")
        key = f"{cid}-{epoch}-pad-{s['step']}"
        if trial is not None:
            key += f"-trial-{trial}"
            s["tested"] = True
            if trial == DISCOUNT:
                s.update(discount_sent=True, trial_start=earned, trial_tick=tick)
        s.update(pending=action, last=tick, key=key, decision="verify")
        write(s)
        result = (
            client.post(
                "/v1/company/actions",
                json={"actions": [action], "idempotency_key": key},
            )
            .raise_for_status()
            .json()
        )
        if result.get("queued") != 1 or not result.get("ok"):
            raise SystemExit("Unconfirmed enqueue")
    elif decision == "verify":
        if tick - s["last"] > 24:
            raise SystemExit("Unverified action. No retry.")
        if not settled(db, epoch, s["last"], identity["pad_id"]):
            return
        # One compact read per rate, never poll telemetry.
        if s.get("read_key") == s["key"]:
            raise SystemExit("Readback already attempted")
        s["read_key"] = s["key"]
        write(s)
        snapshot = read(client, "telemetry")
        pad = snapshot["earth_pads"][who["home_spaceport_id"]]
        if snapshot["dsn_downlink_fee_charged"] or not all(
            pad.get(k) == v for k, v in s["pending"].items() if k != "kind"
        ):
            raise SystemExit("Fee or tariff mismatch")
        s.update(
            active=s.pop("pending"),
            step=min(len(RATES), s["step"] + 1),
            verified=tick,
            decision="wait",
        )
        write(s)


if __name__ == "__main__":
    os.umask(0o077)
    lock = (DATA / "writer.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    identity = json.loads((DATA / "whoami.json").read_text())
    initial = json.loads((DATA / "telemetry.json").read_text())
    if initial["company_id"] != identity["company_id"]:
        raise SystemExit("Wrong pad owner")
    identity["pad_id"] = initial["earth_pads"][identity["home_spaceport_id"]]["pad_id"]
    db = open_store(ROOT / "fiberglass.sqlite3")
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
        timeout=8,
    ) as client:
        while not STOP.exists():
            try:
                cycle(client, db, identity)
                try:
                    orchestrator.run(db, client, json.loads(STATE.read_text()))
                except (KeyError, ValueError, StopIteration, OSError) as err:
                    print("Skipped round", type(err).__name__, flush=True)
            except (httpx.TransportError, httpx.HTTPStatusError) as err:
                print(type(err).__name__, flush=True)
            time.sleep(POLL_SECONDS)
