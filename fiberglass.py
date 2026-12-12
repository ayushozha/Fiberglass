"""Read-only Fiberglass ground station."""

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

TEAM = "Fiberglass"
ROOT = Path(__file__).resolve().parent


def open_store(path):
    db = sqlite3.connect(path)
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS packets (
        epoch INTEGER, seq INTEGER, tick INTEGER, kind TEXT, body TEXT,
        PRIMARY KEY(epoch, seq));
    CREATE TABLE IF NOT EXISTS gaps (
        epoch INTEGER, first_seq INTEGER, last_seq INTEGER,
        PRIMARY KEY(epoch, first_seq));
    """)
    return db


def cursor(db, epoch):
    return db.execute(
        "SELECT coalesce(max(seq),0) FROM packets WHERE epoch=?", (epoch,)
    ).fetchone()[0]


def save(db, epoch, packet):
    seq = packet["seq"]
    with db:
        previous = cursor(db, epoch)
        if seq > previous + 1:
            db.execute(
                "INSERT OR IGNORE INTO gaps VALUES(?,?,?)",
                (epoch, previous + 1, seq - 1),
            )
        db.execute(
            "INSERT OR IGNORE INTO packets VALUES(?,?,?,?,?)",
            (epoch, seq, packet["tick"], packet["kind"], json.dumps(packet)),
        )


def read(client, route, method="GET", **params):
    return (
        client.request(method, "/v1/company/" + route, params=params)
        .raise_for_status()
        .json()
    )


def record(client, db, once):
    who = read(client, "whoami")
    if who["name"] != TEAM:
        raise ValueError("Unexpected company. Check the Fiberglass .env")
    company = who["company_id"]
    page = read(client, "stream", limit=1)
    if page["company_id"] != company:
        raise ValueError("Wrong stream")
    epoch = page.get("stream_epoch")
    start = (
        cursor(db, epoch)
        if epoch is not None
        else max(0, page["min_available_seq"] - 1)
    )
    if start > page["latest_seq"]:
        raise ValueError(
            "Stream rewound within epoch. Archive the database before restarting."
        )
    ticket = read(client, "ws-ticket", "POST")["ticket"]
    base = str(client.base_url).rstrip("/").replace("https://", "wss://")
    with connect(
        f"{base}/ws/company/stream?ticket={ticket}&after_seq={start}", close_timeout=2
    ) as ws:
        hello = json.loads(ws.recv(timeout=15))
        if epoch is None:
            epoch = hello["stream_epoch"]
            if cursor(db, epoch) > hello["latest_seq"]:
                raise ValueError("Stream rewound within epoch")
        if (hello.get("kind"), hello.get("company_id"), hello.get("stream_epoch")) != (
            "hello",
            company,
            epoch,
        ):
            raise ConnectionError("Stream changed")
        while True:
            packet = json.loads(ws.recv(timeout=30))
            if packet.get("kind") == "stream_lagged":
                raise ConnectionError("Stream lagged")
            if "seq" not in packet:
                continue
            save(db, epoch, packet)
            if once or packet["seq"] % 60 == 0:
                print(
                    TEAM,
                    epoch,
                    packet["seq"],
                    packet["tick"],
                    packet["kind"],
                    flush=True,
                )
            if once:
                return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--check-claude", action="store_true")
    args = parser.parse_args()
    if args.check_claude:
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise SystemExit("Missing ANTHROPIC_API_KEY")
        from anthropic import Anthropic

        print("Claude model available:", Anthropic().models.list(limit=1).data[0].id)
        return
    os.umask(0o077)
    db = open_store(ROOT / "fiberglass.sqlite3")
    with httpx.Client(
        base_url=os.environ["SPACERACE_API_URL"],
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]},
        timeout=12,
    ) as client:
        delay = 1
        while True:
            try:
                record(client, db, args.once)
                return
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in (429, 502, 503, 504) or args.once:
                    raise SystemExit(
                        f"API error {error.response.status_code}"
                    ) from None
            except (OSError, WebSocketException, httpx.TransportError) as error:
                if args.once:
                    raise SystemExit(type(error).__name__) from None
                print("Reconnecting", type(error).__name__, flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 10)


if __name__ == "__main__":
    main()
