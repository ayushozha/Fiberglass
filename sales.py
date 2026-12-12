"""Epoch-limited Space Race rate notice and opt-in buyer replies."""

import fcntl
import json
import os
import re
import time

import httpx

from fiberglass import ROOT, TEAM, open_store
from prospects import OFFER
from revenue import DATA

EPOCH = 9
OUR = "co-37699"
EXCLUDE = {OUR, "co-36923"}
PORT = "earth_tenerife"
PAD, DISH = 3000, 18
LICENSE_ID = "lst-39996"
LICENSE_PRICE = 5000
LICENSE_TEXT = "Tenerife (gnc-39078). Starter Mk-I ascent. Live orbits flt-39220 (12.2t) and flt-39408 (7.8t). No booster recovery. Propose software_license."
SOFTWARE = re.compile(
    r"(?:wtb|(?:we |i )?(?:need|seeking|looking for|requesting))[: ]+(?:a )?(?:earth )?tenerife starter(?: mk-i)? ascent (?:software|license|gnc)[.!? ]*"
)
LIMIT, GAP, WINDOW = 5, 100, 16
STOP = ROOT / "STOP_SALES"
NOTICE = f"Fiberglass | Tenerife ({PORT}) public launch pad ${PAD}/launch. Ground dish 150 Mbps, ${DISH}/pass. Check current availability and peering limits in-game."
REQUEST = re.compile(
    r"^(?:wtb|(?:we |i )?(?:need|seeking|looking for|requesting))[: ]+((?:a |an )?(?:tenerife |earth tenerife )?(?:launch ?pad|pad|ground dish|dish peering|ground station)(?: access| rental| pass(?:es)?)?(?: at tenerife| in tenerife)?)[.!? ]*$"
)


def buyer(m, tick):
    sender = m["sender_id"]
    if (
        sender in EXCLUDE
        or not re.fullmatch(r"co-\d+", sender)
        or m.get("recipient_id")
        or not 0 <= tick - m["tick"] < WINDOW
    ):
        return None
    topic, body = (m[k].casefold().replace("_", " ").strip() for k in ("topic", "body"))
    if OFFER.search(topic + " " + body) or topic not in {
        "wtb",
        "request",
        "looking for",
        "ground",
        "launch",
        "pad",
        "dish",
        "peering",
        "tenerife",
        "general",
        "software",
        "license",
        "",
    }:
        return None
    if any(
        pattern.fullmatch(text)
        for pattern in (REQUEST, SOFTWARE)
        for text in (body, topic + " " + body)
    ):
        return sender


def select(messages, tick, history):
    if not history:
        return None
    if len(history) > LIMIT or tick - history[-1]["tick"] < GAP:
        return None
    used = {x["to"] for x in history}
    for m in messages:
        target = buyer(m, tick)
        if target and target not in used:
            return target


def verified(snapshot):
    p = snapshot["pad"]
    return (
        snapshot["company_id"] == OUR
        and snapshot["dsn_downlink_fee_charged"] == 0
        and p["spaceport_id"] == PORT
        and p["pad_id"] == f"pad-{OUR}-home"
        and p["public_access"] is True
        and p["launch_fee_usd"] == PAD
        and p["dish_peering_fee_usd"] == DISH
        and p["dish_bandwidth_mbps"] == 150
    )


def cycle(client, db):
    def get(route):
        return client.get("/v1/" + route).raise_for_status().json()

    snap = json.loads((DATA / f"epoch{EPOCH}-pad.json").read_text())
    feed = get("comms")
    who = get("company/whoami")
    tick = who["tick"]
    epoch, last, seq = db.execute(
        "SELECT epoch,tick,seq FROM packets WHERE kind='telemetry_pulse' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    if not (
        verified(snap)
        and epoch == EPOCH
        and tick >= snap["tick"]
        and who["connected"]
        and who["name"] == TEAM
        and who["company_id"] == OUR
        and who["home_spaceport_id"] == PORT
        and abs(seq - who["stream_latest_seq"]) <= 3
        and abs(last - tick) <= 2
        and abs(feed["tick"] - tick) <= 2
    ):
        raise SystemExit("Sales halted: stream or rate check failed")
    files = sorted(DATA.glob(f"sale-{epoch}-*.json"))
    history = [json.loads(p.read_text()) for p in files]
    if any(not item.get("confirmed") for item in history):
        raise SystemExit("Unconfirmed message, manual review required")
    target = select(feed["messages"], tick, history)
    print(
        tick,
        "posts",
        len(feed["messages"]),
        "qualified",
        sum(bool(buyer(m, tick)) for m in feed["messages"]),
        "sent",
        len(history),
        flush=True,
    )
    if not target or STOP.exists():
        return
    with (DATA / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stream = get("company/stream?after_seq=" + str(seq - 1))
        anchor = db.execute(
            "SELECT body FROM packets WHERE epoch=? AND seq=?", (epoch, seq)
        ).fetchone()
        if (
            not anchor
            or json.loads(anchor[0]) not in stream["packets"]
            or stream.get("stream_epoch", epoch) != epoch
            or stream["company_id"] != OUR
            or stream["current_tick"] != tick
            or STOP.exists()
        ):
            return
        if db.execute(
            "SELECT 1 FROM packets WHERE epoch=? AND tick>=? AND kind='action_receipt' AND (json_extract(body,'$.data.summary') LIKE '%tariff%' OR json_extract(body,'$.data.ok')=0)",
            (epoch, snap["tick"]),
        ).fetchone():
            raise SystemExit("Action review required")
        request = next(m for m in feed["messages"] if buyer(m, tick) == target)
        topic, body = (
            request[k].casefold().replace("_", " ").strip() for k in ("topic", "body")
        )
        text = NOTICE
        if SOFTWARE.fullmatch(body) or SOFTWARE.fullmatch(topic + " " + body):
            offers = get("p2p/listings")
            if abs(offers["tick"] - tick) > 1 or not any(
                row["id"] == LICENSE_ID
                and row["company_id"] == OUR
                and row["unit_price"] == LICENSE_PRICE
                and row["service_kind"] == "software_license"
                and row["description"] == LICENSE_TEXT
                for row in offers["listings"]
            ):
                raise SystemExit("License changed, review required")
            text = f"${LICENSE_PRICE} | {LICENSE_TEXT}"
        if STOP.exists():
            return
        key = f"sale-{epoch}-{len(history)}"
        path = DATA / (key + ".json")
        item = {"tick": tick, "to": target, "confirmed": False}
        with path.open("x") as out:
            json.dump(item, out)
        msg = {
            "kind": "send_comms",
            "topic": "Tenerife public rates",
            "body": text,
            "recipient_id": target,
        }
        r = (
            client.post(
                "/v1/company/actions", json={"actions": [msg], "idempotency_key": key}
            )
            .raise_for_status()
            .json()
        )
        if r.get("queued") != 1 or not r.get("ok"):
            raise SystemExit("Queue failed")
        for _ in range(15):
            time.sleep(1)
            rows = db.execute(
                "SELECT body FROM packets WHERE epoch=? AND seq>? AND kind='action_receipt'",
                (epoch, stream["latest_seq"]),
            ).fetchall()
            if len(rows) == 1:
                receipt = json.loads(rows[0][0])["data"]
                if not receipt["ok"] or not re.search(
                    "comms|broadcast|message|sent|dm", receipt["summary"], re.IGNORECASE
                ):
                    break
                item.update(confirmed=True, tick=receipt["tick"])
                path.write_text(json.dumps(item))
                print("Confirmed", item, flush=True)
                return
        raise SystemExit("Review receipt. No retries.")


if __name__ == "__main__":
    os.umask(0o077)
    guard = (DATA / "sales.lock").open("a")
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db = open_store(ROOT / "fiberglass.sqlite3")
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
        timeout=8,
    ) as client:
        while not STOP.exists():
            cycle(client, db)
            time.sleep(15)
