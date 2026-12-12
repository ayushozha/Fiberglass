"""One-time Space Race pilot. Every write has an exclusive journal and a readback."""

import fcntl
import json
import os
import sqlite3
import time

import httpx

from qualify import HUB
from sales import DATA, OUR, PORT, ROOT, TEAM

os.umask(0o077)
lock = (DATA / "writer.lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
db = sqlite3.connect(ROOT / "fiberglass.sqlite3")
client = httpx.Client(
    base_url=os.environ["SPACERACE_API_URL"],
    headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
    timeout=8,
)


def read(name):
    return json.loads((DATA / (name + ".json")).read_text())


def save(name, x):
    with (DATA / (name + ".json")).open("x") as f:
        json.dump(x, f)


def get(route):
    return client.get("/v1/" + route).raise_for_status().json()


def state():
    who = get("company/whoami")
    ep, t, _seq, b = db.execute(
        "select epoch,tick,seq,body from packets where kind='telemetry_pulse' order by rowid desc limit 1"
    ).fetchone()
    assert (
        who["name"] == TEAM
        and who["company_id"] == OUR
        and who["connected"]
        and who["home_spaceport_id"] == PORT
        and ep == 9
        and abs(t - who["tick"]) <= 2
    )
    p = json.loads(b)["data"]
    assert not p["credit_debt"] and not p["command_queue_len"]
    return who, p


def check():
    for _ in range(35):
        who, p = state()
        cat = get("catalog")
        node = next(n for n in cat["nodes"] if n["id"] == HUB)
        w = who["home_spaceport"]["weather"]
        if (
            abs(cat["tick"] - who["tick"]) <= 1
            and node["solar_flux"] > 0
            and w["clearance"] == "clear"
            and w["wind_shear_ms"] <= 10
        ):
            return who, p, cat
        time.sleep(2)
    raise SystemExit("No clear window, no write")


def send(tag, actions):
    w, _p = state()
    stream = get("company/stream?after_seq=" + str(w["stream_latest_seq"] - 1))
    assert stream["company_id"] == OUR and stream.get("stream_epoch", 9) == 9
    seq = stream["latest_seq"]
    key = "scale9-" + tag
    save(key, {"actions": actions, "tick": w["tick"], "cash": w["cash_usd"]})
    r = (
        client.post(
            "/v1/company/actions",
            json={"actions": actions, "idempotency_key": OUR + "-" + key},
        )
        .raise_for_status()
        .json()
    )
    assert r["queued"] == len(actions) and r["ok"]
    for _ in range(24):
        time.sleep(0.7)
        rows = [
            json.loads(b)["data"]
            for (b,) in db.execute(
                "select body from packets where epoch=9 and seq>? and kind='action_receipt' order by seq",
                (seq,),
            )
        ]
        if len(rows) >= len(actions):
            save(key + ".result", rows)
            print(tag, rows, flush=True)
            assert len(rows) == len(actions) and all(x["ok"] for x in rows)
            return rows
    raise SystemExit("Missing receipt, no retry")
